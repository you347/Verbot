/**
 * 本文件用途：Composer 输入框的内联听写（push-to-talk）流式状态机。
 * 依据：
 *   - doc/电子规划/agent-system-design-review.md §9.2 —— 听写插入光标处 / 有选区替换 / 不自动发送 / 不跳页；
 *     §9.3 —— 统一 16kHz 单声道；§9 失败口径 —— 权限 / 无设备 / 后端不可用 / 空结果一律回 idle；
 *   - contracts/ws/events.md §5.7 —— 流式语音 WebSocket（PCM 分片上行、asr_partial / asr_final / asr_error）；
 *   - doc/电子规划/p4/cards/PET-4-DICTATION.md 动作 1 / 2 / 8。
 * 主要责任：
 *   1. 采集链路：getUserMedia → create_pcm_streamer() → WebSocket 实时上行 PCM 分片；
 *   2. 听写中把真实 partial 写进 `partial`（只读预览，不碰输入框草稿）；
 *   3. 停止时发 commit 并等待 asr_final，拿到整轮文本后一次性通过 on_final 交付；
 *   4. 取消 / 断线 / 超时 / 60 秒上限都能释放麦克风并复位 idle；
 *   5. 每个 Composer 实例一份状态（不做全局单例），组件卸载时自动 cancel 释放麦克风。
 * 说明：
 *   不再使用整段录音与 POST /api/v1/voice/asr；识别失败也不自动回退整段 HTTP。
 */

import { computed, onScopeDispose, ref } from 'vue'

import {
  MAX_RECORDING_MS,
  create_pcm_streamer,
  type PcmStreamer
} from '@/utils/audio'
import { createVoiceStream, type VoiceStreamSession } from '@/utils/voiceStream'

/** 听写相位。注意：`error` 只是瞬时相，失败终态一律复位 `idle`（评审 §9 失败口径）。 */
export type DictationPhase = 'idle' | 'recording' | 'uploading' | 'error'

/** useDictation 的可选行为 */
export interface DictationOptions {
  /** 识别语言（保留字段；流式通道当前由服务端决定识别语言） */
  language?: string
  /** 拿到整轮识别文本后的回调。手动停录与到点自动停录都走这一条路径，保证只有一处交付 */
  on_final?: (text: string) => void
}

/** 停止后等待终稿的宽限时间：超时用已收到的 partial 收口，避免永久等待 */
const FINISH_TIMEOUT_MS = 4000

/** getUserMedia 失败 → 用户能看懂的一句话（权限 / 无设备 / 被占用） */
function describe_media_error(error: unknown): string {
  const name = (error as { name?: string } | null)?.name ?? ''
  if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') {
    return '未获得麦克风权限'
  }
  if (name === 'NotFoundError' || name === 'DevicesNotFoundError' || name === 'OverconstrainedError') {
    return '未检测到麦克风'
  }
  if (name === 'NotReadableError' || name === 'TrackStartError') {
    return '麦克风被其他程序占用'
  }
  return '未获得麦克风权限'
}

/**
 * 建立一份听写状态机。
 * 重要：**不要**在模块作用域缓存它的返回值 —— 每个 Composer 实例各建一份，
 * 否则两个输入条会互相抢麦克风与相位。
 */
export function useDictation(options: DictationOptions = {}) {
  /** 当前相位 */
  const phase = ref<DictationPhase>('idle')
  /** 灰字预览：真实流式临时文本（已定稿句 + 当前句 partial） */
  const partial = ref('')
  /** 失败原因（轻量 inline 文案，不弹 alert / confirm） */
  const error = ref('')
  /** 实时麦克风电平（0–1，平滑后）；只服务录音光效，不参与识别 */
  const level = ref(0)

  /** 是否正在占用麦克风或等待识别（供 UI 判断是否显示「识别中」） */
  const is_active = computed(() => phase.value === 'recording' || phase.value === 'uploading')

  /** 每轮听写的令牌：旧轮次的异步回调据此自我作废，避免取消后又把文字插回来 */
  let run_id = 0
  /** start() 是否还停在 getUserMedia / 连接等待期（尚未进入 recording），用于拦截重复起录 */
  let starting = false
  let stream: MediaStream | null = null
  let active_session: VoiceStreamSession | null = null
  let pcm_streamer: PcmStreamer | null = null
  let auto_stop_timer: ReturnType<typeof setTimeout> | null = null
  /** 本轮已收到的终稿（服务端 VAD 可能断出多句） */
  let finalized_text = ''
  /** 当前句已累积的 partial */
  let current_partial = ''

  /* ------------------------- 录音电平（纯视觉） ------------------------- */
  let meter_ctx: AudioContext | null = null
  let meter_source: MediaStreamAudioSourceNode | null = null
  let meter_raf = 0
  let meter_last = 0

  /** 停止电平采样并释放 AudioContext（幂等；失败不影响录音主链路） */
  function stop_meter(): void {
    if (meter_raf !== 0) {
      cancelAnimationFrame(meter_raf)
      meter_raf = 0
    }
    if (meter_source) {
      try {
        meter_source.disconnect()
      } catch {
        // 已断开则忽略
      }
      meter_source = null
    }
    if (meter_ctx) {
      const ctx = meter_ctx
      meter_ctx = null
      void ctx.close().catch(() => undefined)
    }
    meter_last = 0
    level.value = 0
  }

  /**
   * 从同一路 MediaStream 采样 RMS，平滑成 0–1 电平。
   * 不连 destination（不回放），~30fps 采样；AnalyserNode 不可用时静默降级。
   */
  function start_meter(media: MediaStream): void {
    stop_meter()
    try {
      const Ctx = window.AudioContext
      if (!Ctx) return
      const ctx = new Ctx()
      const analyser = ctx.createAnalyser()
      analyser.fftSize = 512
      const source = ctx.createMediaStreamSource(media)
      source.connect(analyser)
      void ctx.resume().catch(() => undefined)
      const buffer = new Uint8Array(analyser.fftSize)
      const tick = (time: number): void => {
        meter_raf = requestAnimationFrame(tick)
        if (time - meter_last < 33) return
        meter_last = time
        analyser.getByteTimeDomainData(buffer)
        let sum = 0
        for (let index = 0; index < buffer.length; index += 1) {
          const delta = (buffer[index] - 128) / 128
          sum += delta * delta
        }
        const rms = Math.sqrt(sum / buffer.length)
        const target = Math.min(1, rms * 4)
        level.value += (target - level.value) * 0.25
      }
      meter_ctx = ctx
      meter_source = source
      meter_raf = requestAnimationFrame(tick)
    } catch {
      // 音频分析失败只影响光效，不影响听写
      stop_meter()
    }
  }

  function clear_auto_stop(): void {
    if (auto_stop_timer !== null) {
      clearTimeout(auto_stop_timer)
      auto_stop_timer = null
    }
  }

  /** 释放麦克风、电平与定时器（幂等；不关 WebSocket 与 PCM 采集，由调用方分别处理） */
  function release_media(): void {
    stop_meter()
    clear_auto_stop()
    if (stream) {
      for (const track of stream.getTracks()) track.stop()
      stream = null
    }
  }

  /** 停止 PCM 采集（幂等，等待音频上下文关闭） */
  async function stop_streamer(): Promise<void> {
    const pcm = pcm_streamer
    pcm_streamer = null
    if (!pcm) return
    try {
      await pcm.stop()
    } catch {
      /* 已停止则忽略 */
    }
  }

  /** 释放本轮全部资源（PCM 采集、WebSocket、麦克风、电平、定时器） */
  function teardown(): void {
    clear_auto_stop()
    const pcm = pcm_streamer
    pcm_streamer = null
    if (pcm) void pcm.stop().catch(() => undefined)
    const session = active_session
    active_session = null
    if (session) session.close()
    release_media()
  }

  /**
   * 失败统一出口：写文案 → 瞬时落 error → 立即复位 idle。
   * `error` 不是可驻留状态（否则输入条会卡在错误态），故不在这一相上停留。
   */
  function fail(message: string): void {
    error.value = message
    partial.value = ''
    phase.value = 'error'
    phase.value = 'idle'
  }

  /** 识别过程中的异常出口：先作废本轮令牌并释放资源，再展示错误 */
  function abort_with_error(message: string): void {
    run_id += 1
    teardown()
    finalized_text = ''
    current_partial = ''
    fail(message)
  }

  /** 开录。失败只写 error 并回 idle，不抛异常给调用方（调用方在点击回调里，抛出去就是 unhandled） */
  async function start(): Promise<void> {
    // 启动中再次触发（如连续两次点击）直接忽略：否则会重开第二条流，把上一轮作废成断录
    if (starting || phase.value === 'recording' || phase.value === 'uploading') return
    starting = true
    error.value = ''
    partial.value = ''
    const current = ++run_id
    finalized_text = ''
    current_partial = ''

    try {
      if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
        fail('当前环境不支持麦克风录音')
        return
      }

      let media: MediaStream
      try {
        media = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }
        })
      } catch (err) {
        if (current !== run_id) return
        fail(describe_media_error(err))
        return
      }
      // 等待授权期间被 cancel / 重新开录：立刻归还麦克风，不进入录音态
      if (current !== run_id) {
        for (const track of media.getTracks()) track.stop()
        return
      }
      stream = media

      const session = createVoiceStream({
        on_partial: (_delta, full) => {
          if (current !== run_id) return
          current_partial = full
          partial.value = finalized_text + current_partial
        },
        on_final: (text) => {
          if (current !== run_id) return
          const piece = text.trim()
          if (piece) finalized_text += piece
          current_partial = ''
          partial.value = finalized_text
        },
        on_error: (message) => {
          if (current !== run_id) return
          abort_with_error(`语音识别失败：${message}`)
        },
        on_remote_close: () => {
          if (current !== run_id) return
          abort_with_error('语音服务连接已断开，请重试')
        }
      })
      active_session = session

      const connected = await session.connect()
      if (current !== run_id) {
        session.close()
        if (active_session === session) active_session = null
        return
      }
      if (!connected.ok) {
        session.close()
        if (active_session === session) active_session = null
        release_media()
        fail(connected.error || '无法连接语音服务（请确认 Python 服务已启动）')
        return
      }

      try {
        const streamer = await create_pcm_streamer(media, (frame) => {
          if (current !== run_id) return
          if (active_session === session) session.send_frame(frame)
        })
        if (current !== run_id) {
          try {
            await streamer.stop()
          } catch {
            /* 已停止则忽略 */
          }
          return
        }
        pcm_streamer = streamer
      } catch {
        if (current !== run_id) return
        session.close()
        if (active_session === session) active_session = null
        release_media()
        fail('录音启动失败，请重试')
        return
      }

      phase.value = 'recording'
      start_meter(media)
      // 到点自动停：既守住 60s 上限，也保证相位不会永远停在 recording
      auto_stop_timer = setTimeout(() => {
        auto_stop_timer = null
        void stop()
      }, MAX_RECORDING_MS)
    } finally {
      starting = false
    }
  }

  /**
   * 停止听写并等待终稿：停 PCM → 释放麦克风 → commit → 等 asr_final。
   * 等待超时 / 断线时用已收到的文本收口；任何失败都回 idle，绝不滞留 uploading。
   */
  async function stop(): Promise<void> {
    if (phase.value !== 'recording') return
    const current = run_id
    const session = active_session
    clear_auto_stop()
    phase.value = 'uploading'

    // 先停采集与麦克风，再发 commit 等终稿
    await stop_streamer()
    release_media()

    const result = session ? await session.finish(FINISH_TIMEOUT_MS) : 'closed'
    if (current !== run_id) return
    active_session = null

    // 终稿到齐时用已累积的终稿；超时 / 断线时把当前句 partial 一并收口，避免丢字
    let text = finalized_text
    if (result !== 'final') text += current_partial
    text = text.trim()
    finalized_text = ''
    current_partial = ''
    if (!text) {
      fail('没有录到声音，请再说一次')
      return
    }
    partial.value = ''
    error.value = ''
    phase.value = 'idle'
    options.on_final?.(text)
  }

  /**
   * 取消本轮听写：停表、放麦克风、关连接、清灰字，不产生任何文本。
   * 正在飞的异步回调由 run_id 作废，落地时直接返回（也不写 error）。
   */
  function cancel(): void {
    run_id += 1
    teardown()
    finalized_text = ''
    current_partial = ''
    partial.value = ''
    error.value = ''
    phase.value = 'idle'
  }

  // 组件卸载：释放麦克风与连接，避免指示灯长亮与后台幽灵录音
  onScopeDispose(() => {
    cancel()
  })

  /** 稳定 getter：给 React 岛每帧采样，避免 Vue 响应式重渲染 */
  const level_getter = (): number => level.value

  return { phase, partial, error, is_active, level, level_getter, start, stop, cancel }
}
