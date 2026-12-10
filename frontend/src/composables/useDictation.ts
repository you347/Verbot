/**
 * 本文件用途：Composer 输入框的内联听写（push-to-talk）状态机。
 * 依据：
 *   - doc/电子规划/agent-system-design-review.md §9.2 —— 听写插入光标处 / 有选区替换 / 不自动发送 / 不跳页；
 *     §9.3 —— 统一 16kHz 单声道；§9 失败口径 —— 权限 / 无设备 / 后端不可用 / 空结果一律回 idle；
 *   - doc/电子规划/agent-system-design-review.md §11.1 / §11.5 —— 输入框永不禁用，绝不停在 uploading；
 *   - doc/电子规划/p4/cards/PET-4-DICTATION.md 动作 1 / 2 / 8；
 *   - contracts/openapi/python-voice.yaml（VoiceAsrRequest：audio_base64 / audio_format / sample_rate / language / session_id）。
 * 主要责任：
 *   1. 采集链路**完全复用** utils/audio.ts（getUserMedia → MediaRecorder → blob_to_wav_16k_mono → encode_base64）；
 *   2. 对外只暴露 phase / partial / error 与 start / stop / cancel，不碰输入框、不发消息、不跳路由；
 *   3. 四类失败一律复位 idle，任何路径都不允许停在 uploading；
 *   4. 每个 Composer 实例一份状态（不做全局单例），组件卸载时自动 cancel 释放麦克风。
 * 已知限制（已在 PET-4 报告登记，非本卡可解）：
 *   recognizeSpeech 是整段非流式接口，没有临时转写回流，故 `partial` 只承载
 *   「正在听写 / 识别中」的状态提示，不是真正的流式 ghost 文本；等后端提供流式 ASR 再替换。
 */

import { computed, onScopeDispose, ref } from 'vue'

import { recognizeSpeech } from '@/api/voice'
import {
  MAX_RECORDING_MS,
  MAX_UPLOAD_BYTES,
  TARGET_SAMPLE_RATE,
  blob_to_wav_16k_mono,
  encode_base64
} from '@/utils/audio'

/** 听写相位。注意：`error` 只是瞬时相，失败终态一律复位 `idle`（评审 §9 失败口径）。 */
export type DictationPhase = 'idle' | 'recording' | 'uploading' | 'error'

/** useDictation 的可选行为 */
export interface DictationOptions {
  /** 识别语言（默认 zh，字段同 python-voice.yaml 的 language） */
  language?: string
  /** 拿到识别文本后的回调。手动停录与到点自动停录都走这一条路径，保证只有一处交付 */
  on_final?: (text: string) => void
}

/** MediaRecorder 的候选容器：浏览器逐个探测，取第一个支持的 */
const MIME_CANDIDATES = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/mp4']

/** 识别请求的本地超时：后端卡住时也必须离开 uploading，不能一直转圈 */
const RECOGNIZE_TIMEOUT_MS = 65_000

/** 本地超时哨兵（与 axios 的 ECONNABORTED 区分，便于给出「服务不可用」文案） */
class DictationTimeoutError extends Error {
  constructor() {
    super('dictation recognize timeout')
    this.name = 'DictationTimeoutError'
  }
}

/** 给任意 Promise 套一个本地超时 */
function with_timeout<T>(task: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new DictationTimeoutError()), ms)
    task.then(
      (value) => {
        clearTimeout(timer)
        resolve(value)
      },
      (error) => {
        clearTimeout(timer)
        reject(error)
      }
    )
  })
}

/** 与 Voice.vue 同口径的 session_id（一次识别一个） */
function new_session_id(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  return `voice-${Date.now()}`
}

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

/** ASR 失败 → 用户能看懂的一句话（后端不可用 / 鉴权 / 超限 / 其他） */
function describe_asr_error(error: unknown): string {
  if (error instanceof DictationTimeoutError) {
    return '语音服务不可用'
  }
  const e = error as { code?: string; response?: { status?: number } } | null
  const status = e?.response?.status
  if (status === 401) return '登录状态已失效，请重新登录后再听写'
  if (status === 413) return '录音超过上传上限（≤5MB / ≤60 秒），请缩短后重试'
  if (!status || e?.code === 'ERR_NETWORK' || e?.code === 'ECONNABORTED' || e?.code === 'ETIMEDOUT') {
    return '语音服务不可用'
  }
  return `语音识别失败（HTTP ${status}），请稍后重试`
}

/**
 * 建立一份听写状态机。
 * 重要：**不要**在模块作用域缓存它的返回值 —— 每个 Composer 实例各建一份，
 * 否则两个输入条会互相抢麦克风与相位。
 */
export function useDictation(options: DictationOptions = {}) {
  /** 当前相位 */
  const phase = ref<DictationPhase>('idle')
  /** 灰字提示（听写中 / 识别中）；真正的临时转写要等后端流式 ASR */
  const partial = ref('')
  /** 失败原因（轻量 inline 文案，不弹 alert / confirm） */
  const error = ref('')
  /** 实时麦克风电平（0–1，平滑后）；只服务录音光效，不参与识别 */
  const level = ref(0)

  /** 是否正在占用麦克风或等待识别（供 UI 判断是否显示「识别中」） */
  const is_active = computed(() => phase.value === 'recording' || phase.value === 'uploading')

  /** 每轮听写的令牌：旧轮次的异步回调据此自我作废，避免取消后又把文字插回来 */
  let run_id = 0
  /** start() 是否还停在 getUserMedia 等待期（尚未进入 recording），用于拦截重复起录 */
  let starting = false
  let stream: MediaStream | null = null
  let recorder: MediaRecorder | null = null
  let chunks: Blob[] = []
  let auto_stop_timer: ReturnType<typeof setTimeout> | null = null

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

  /** 释放麦克风与所有定时器（幂等） */
  function release(): void {
    stop_meter()
    if (auto_stop_timer !== null) {
      clearTimeout(auto_stop_timer)
      auto_stop_timer = null
    }
    if (stream) {
      for (const track of stream.getTracks()) track.stop()
      stream = null
    }
    recorder = null
    chunks = []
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

  /** 开录。失败只写 error 并回 idle，不抛异常给调用方（调用方在点击回调里，抛出去就是 unhandled） */
  async function start(): Promise<void> {
    // 启动中再次触发（如连续两次点击）直接忽略：否则会重开第二条录音流，把上一轮作废成断录
    if (starting || phase.value === 'recording' || phase.value === 'uploading') return
    starting = true
    error.value = ''
    partial.value = ''
    const current = ++run_id

    try {
      if (typeof navigator === 'undefined' || !navigator.mediaDevices?.getUserMedia) {
        fail('当前环境不支持麦克风录音')
        return
      }
      if (typeof MediaRecorder === 'undefined') {
        fail('当前浏览器不支持录音')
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
      chunks = []
      const mime = MIME_CANDIDATES.find((candidate) => MediaRecorder.isTypeSupported(candidate))
      try {
        recorder = mime ? new MediaRecorder(media, { mimeType: mime }) : new MediaRecorder(media)
      } catch {
        release()
        fail('录音初始化失败，请检查麦克风')
        return
      }

      recorder.ondataavailable = (event: BlobEvent) => {
        if (event.data && event.data.size > 0) chunks.push(event.data)
      }
      recorder.onerror = () => {
        release()
        fail('录音过程出错，请重试')
      }

      try {
        recorder.start()
      } catch {
        release()
        fail('录音启动失败，请重试')
        return
      }

      phase.value = 'recording'
      start_meter(media)
      partial.value = '正在听写… 说完再点一次麦克风结束，Esc 取消'
      // 到点自动停：既守住 60s 上限，也保证相位不会永远停在 recording
      auto_stop_timer = setTimeout(() => {
        auto_stop_timer = null
        void stop()
      }, MAX_RECORDING_MS)
    } finally {
      starting = false
    }
  }

  /** 停止并转写。音频解码 / 编码 / 识别全链路失败都回 idle，绝不滞留 uploading */
  async function stop(): Promise<void> {
    if (phase.value !== 'recording' || !recorder) return
    if (auto_stop_timer !== null) {
      clearTimeout(auto_stop_timer)
      auto_stop_timer = null
    }
    const current = run_id
    const active = recorder
    phase.value = 'uploading'
    partial.value = '识别中…'

    // 收尾拿 Blob：stop() 之后 onstop 才派发最后一块数据
    const blob = await new Promise<Blob | null>((resolve) => {
      const settle = (): void => {
        resolve(chunks.length ? new Blob(chunks, { type: active.mimeType || 'audio/webm' }) : null)
      }
      active.onstop = settle
      try {
        if (active.state === 'inactive') settle()
        else active.stop()
      } catch {
        settle()
      }
    })
    release()
    if (current !== run_id) return
    if (!blob || blob.size === 0) {
      fail('没有录到声音，请再说一次')
      return
    }

    let wav: Blob
    try {
      wav = await blob_to_wav_16k_mono(blob)
    } catch {
      if (current !== run_id) return
      fail('音频处理失败：无法解析录音，请重试')
      return
    }
    if (current !== run_id) return
    if (wav.size > MAX_UPLOAD_BYTES) {
      fail('录音超过上传上限（≤5MB / ≤60 秒），请缩短后重试')
      return
    }

    let base64: string
    try {
      base64 = await encode_base64(wav)
    } catch {
      if (current !== run_id) return
      fail('音频编码失败，请重试')
      return
    }
    if (current !== run_id) return

    try {
      const response = await with_timeout(
        recognizeSpeech({
          audio_base64: base64,
          audio_format: 'wav',
          sample_rate: TARGET_SAMPLE_RATE,
          language: options.language ?? 'zh',
          session_id: new_session_id()
        }),
        RECOGNIZE_TIMEOUT_MS
      )
      if (current !== run_id) return
      const text = typeof response?.text === 'string' ? response.text.trim() : ''
      // 静音 / 极短录音被识别成空文本：按空结果提示，不插入空字符串（也不打断输入框）
      if (!text) {
        fail('没有录到声音，请再说一次')
        return
      }
      partial.value = ''
      error.value = ''
      phase.value = 'idle'
      options.on_final?.(text)
    } catch (err) {
      if (current !== run_id) return
      fail(describe_asr_error(err))
    }
  }

  /**
   * 取消本轮听写：停表、放麦克风、清灰字，不产生任何文本。
   * 正在飞的识别请求由 run_id 作废，回调落地时直接返回（也不写 error）。
   */
  function cancel(): void {
    run_id += 1
    const active = recorder
    if (active && active.state !== 'inactive') {
      try {
        active.onstop = null
        active.stop()
      } catch {
        // 已停止则忽略
      }
    }
    release()
    partial.value = ''
    error.value = ''
    phase.value = 'idle'
  }

  // 组件卸载：释放麦克风，避免指示灯长亮与后台幽灵录音
  onScopeDispose(() => {
    cancel()
  })

  /** 稳定 getter：给 React 岛每帧采样，避免 Vue 响应式重渲染 */
  const level_getter = (): number => level.value

  return { phase, partial, error, is_active, level, level_getter, start, stop, cancel }
}