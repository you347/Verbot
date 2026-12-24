/**
 * 本文件用途：TTS 播报的全局状态与唯一播放器（P4-D / T44 播报下沉）。
 * 依据契约：
 *   - contracts/ws/events.md §5.6 —— tts_request 字段 agent_id / text / session_id / scene
 *   - contracts/openapi/python-voice.yaml —— POST /api/v1/voice/tts（合成入口，前端直连 Python）
 *   - database/schema.sql / java-api.yaml —— user_settings.tts_enabled / tts_volume
 * 主要责任：
 *   1. 持有播报开关、音量、播放中、当前播放文本、最近一次播报请求与最近一次错误；
 *   2. 唯一音频元素与唯一播放链路：Agent 主动播报与页面内「朗读这段」共用 speak()；
 *   3. 打断规则：同一时刻只播一条，新请求直接打断上一条（不排队、不积压），
 *      并用请求序号让在途合成的旧请求失效，避免「慢返回的旧音频盖掉新音频」。
 * 说明：
 *   - WS 订阅不在这里，由 AppLayout 单点订阅后调用 handle_request()（避免双播）。
 *   - 音频走 `new Audio()` 而非组件内 <audio>：离开 /voice 后播放器仍存活。
 */
import { computed, ref, watch } from 'vue'
import { defineStore } from 'pinia'
import { reportWakeTtsPlaying, synthesizeSpeech } from '@/api/voice'
import { useAuthStore } from '@/stores/auth'
import { claim_tts_playback, tts_event_fingerprint } from '@/utils/ttsClaim'
import type { TtsRequestEventData } from '@/ws/client'

/** 缺省值：与 Voice.vue / Profile.vue 现有默认值保持一致 */
const DEFAULT_ENABLED = true
const DEFAULT_VOLUME = 60

/** 音量归一到 0-100 的整数 */
function clamp_volume(value: number): number {
  if (!Number.isFinite(value)) return DEFAULT_VOLUME
  return Math.min(100, Math.max(0, Math.round(value)))
}

/** 从业务异常对象中提取 code / message（不打印内部细节，避免信息泄漏） */
function read_api_error(err: unknown): { code?: number; message?: string } {
  if (err && typeof err === 'object') {
    const e = err as { code?: number; message?: string }
    return { code: e.code, message: e.message }
  }
  return {}
}

/** 音频格式 → MIME（与 api/voice.ts 的 audio_format 取值一致） */
function audio_mime(fmt: string): string {
  if (fmt === 'mp3') return 'audio/mp3'
  if (fmt === 'wav') return 'audio/wav'
  if (fmt === 'opus') return 'audio/ogg'
  return 'audio/wav'
}

/** 音量回写去抖窗口（毫秒）：连续拖动/连按只发最后一条 PUT */
const VOLUME_WRITE_DEBOUNCE_MS = 150

/** onended 未触发时的兜底上限；正常播放会在 loadedmetadata 后按 duration+余量收口 */
const PLAYBACK_FALLBACK_MAX_MS = 5 * 60 * 1000
/** 播放结束兜底余量：避免 ended 与计时器同帧竞争 */
const PLAYBACK_END_MARGIN_MS = 400

export const useTtsStore = defineStore('tts', () => {
  const auth = useAuthStore()

  /* ---------------------------------- state --------------------------------- */
  /** 播报开关（真源 user_settings.tts_enabled） */
  const enabled = ref(DEFAULT_ENABLED)
  /** 播报音量 0-100（真源 user_settings.tts_volume） */
  const volume = ref(DEFAULT_VOLUME)
  /** 是否正在播报 */
  const playing = ref(false)
  /** 当前正在播放的文本（供页面显示） */
  const current_text = ref<string | null>(null)
  /** 最近一次收到的播报请求（无论开关是否打开都记录） */
  const last_request = ref<TtsRequestEventData | null>(null)
  /** 最近一次失败原因（必须可见，不得静默） */
  const last_error = ref<string | null>(null)

  /** 唯一音频元素：懒创建，脱离组件生命周期 */
  let audio_player: HTMLAudioElement | null = null
  /** 请求序号：自增即打断，旧序号的合成结果一律丢弃 */
  let request_seq = 0
  /** 在途的本地回写计数：>0 时不接受 auth.settings 回显，避免旧响应把本地值回滚 */
  let pending_enabled_writes = 0
  let pending_volume_writes = 0
  /** 音量回写去抖句柄 */
  let volume_timer: ReturnType<typeof setTimeout> | null = null
  /** 当前播放 Promise 的兜底收口（onended 未回调时也必须 settle） */
  let playback_timer: ReturnType<typeof setTimeout> | null = null
  let settle_playback: (() => void) | null = null

  /* --------------------------------- getters -------------------------------- */
  /** 播放器音量（0-1） */
  const volume_ratio = computed(() => clamp_volume(volume.value) / 100)

  /* --------------------------------- actions -------------------------------- */

  /** 把设置应用到本地状态与正在播放的音频 */
  function apply_settings(next_enabled: boolean, next_volume: number): void {
    enabled.value = next_enabled
    apply_volume(next_volume)
  }

  /** 音量落到本地状态与正在播放的音频（立即生效，不等服务端） */
  function apply_volume(next_volume: number): void {
    volume.value = clamp_volume(next_volume)
    if (audio_player) audio_player.volume = volume_ratio.value
  }

  /** 初始化：以 user_settings 为准（缺省沿用 Voice/Profile 的 true / 60） */
  async function init(): Promise<void> {
    if (!auth.settings) await auth.fetchSettings().catch(() => undefined)
    apply_settings(
      auth.settings?.tts_enabled ?? DEFAULT_ENABLED,
      auth.settings?.tts_volume ?? DEFAULT_VOLUME
    )
  }

  /** 停止播放（保留开关与音量，不清最近请求） */
  function stop(): void {
    request_seq++
    if (playback_timer !== null) {
      clearTimeout(playback_timer)
      playback_timer = null
    }
    // 旧播放 Promise 必须 settle，否则 speak() 的 await 会永久挂起
    if (settle_playback) {
      const settle = settle_playback
      settle_playback = null
      settle()
    }
    if (audio_player) {
      audio_player.onended = null
      audio_player.onerror = null
      audio_player.onloadedmetadata = null
      audio_player.pause()
      audio_player.removeAttribute('src')
      audio_player.load()
    }
    playing.value = false
    current_text.value = null
  }

  /** 登录切换 / 登出：停止播放并回到缺省状态（不回写服务端） */
  function reset(): void {
    if (volume_timer !== null) {
      clearTimeout(volume_timer)
      volume_timer = null
    }
    stop()
    last_request.value = null
    last_error.value = null
    apply_settings(DEFAULT_ENABLED, DEFAULT_VOLUME)
  }

  /** 页面内开关：立即生效并回写 user_settings */
  function set_enabled(value: boolean): void {
    enabled.value = value
    if (!value) stop()
    pending_enabled_writes++
    void auth
      .updateSettings({ tts_enabled: value })
      .catch(() => undefined)
      .finally(() => {
        pending_enabled_writes = Math.max(0, pending_enabled_writes - 1)
      })
  }

  /** 把当前音量回写 user_settings（去抖：连续拖动只发最后一条） */
  function flush_volume(): void {
    pending_volume_writes++
    void auth
      .updateSettings({ tts_volume: volume.value })
      .catch(() => undefined)
      .finally(() => {
        pending_volume_writes = Math.max(0, pending_volume_writes - 1)
      })
  }

  /** 页面内音量：立即作用到当前音频，回写去抖后发出 */
  function set_volume(value: number): void {
    apply_volume(value)
    if (volume_timer !== null) clearTimeout(volume_timer)
    volume_timer = setTimeout(() => {
      volume_timer = null
      flush_volume()
    }, VOLUME_WRITE_DEBOUNCE_MS)
  }

  /**
   * 播放一段已合成的音频。
   * 调用前调用方已 `stop()`（打断上一条），这里只负责注入 src 与音量。
   *
   * onended 是正常收口；但复用同一个 Audio 元素时，部分 WebView/浏览器会在
   * `removeAttribute('src') + load()` 后漏掉 ended。因此加两层兜底：
   * 1) loadedmetadata 后按 duration + 余量定时收口；
   * 2) metadata 不可用时用 5 分钟上限兜底。
   * stop() 也会主动 settle 当前 Promise，保证 speak() 的 await 不会永久挂起。
   */
  function play_audio(base64: string, fmt: string, seq: number): Promise<void> {
    return new Promise((resolve, reject) => {
      if (!audio_player) audio_player = new Audio()
      const player = audio_player
      let settled = false

      function cleanup(): void {
        if (playback_timer !== null) {
          clearTimeout(playback_timer)
          playback_timer = null
        }
        if (settle_playback === finish) settle_playback = null
        player.onended = null
        player.onerror = null
        player.onloadedmetadata = null
      }

      function finish(): void {
        if (settled) return
        settled = true
        cleanup()
        resolve()
      }

      function fail(err: Error): void {
        if (settled) return
        settled = true
        cleanup()
        reject(err)
      }

      settle_playback = finish
      // 先挂上限兜底：即使 loadedmetadata 不触发也不会永久 pending
      playback_timer = setTimeout(finish, PLAYBACK_FALLBACK_MAX_MS)

      player.onloadedmetadata = () => {
        if (settled) return
        const duration = player.duration
        if (!Number.isFinite(duration) || duration <= 0) return
        if (playback_timer !== null) clearTimeout(playback_timer)
        playback_timer = setTimeout(finish, duration * 1000 + PLAYBACK_END_MARGIN_MS)
      }
      player.onended = finish
      player.onerror = () => fail(new Error('audio play failed'))

      player.src = `data:${audio_mime(fmt)};base64,${base64}`
      player.volume = volume_ratio.value

      let task: Promise<void> | undefined
      try {
        task = player.play()
      } catch (err) {
        fail(err instanceof Error ? err : new Error('audio play failed'))
        return
      }
      if (!task) return
      task.catch((err: unknown) => {
        // 已被更新的请求打断：不算失败
        if (seq !== request_seq) {
          finish()
          return
        }
        fail(err instanceof Error ? err : new Error('audio play failed'))
      })
    })
  }

  /**
   * 合成并播放：Agent 主动播报与页面内「朗读这段」共用。
   * 返回是否真的播放完成（失败已弹可见提示，不伪造成功）。
   */
  async function speak(text: string, session_id?: string | null): Promise<boolean> {
    const content = text.trim()
    if (!content) return false
    stop()
    const seq = ++request_seq
    playing.value = true
    current_text.value = content
    last_error.value = null
    try {
      const response = await synthesizeSpeech({
        text: content,
        session_id: session_id ?? null
      })
      // 合成期间来了更新的请求：直接丢弃这条，不抢播
      if (seq !== request_seq) return false
      await play_audio(response.audio_base64, response.audio_format, seq)
      return seq === request_seq
    } catch (err) {
      if (seq !== request_seq) return false
      const { code, message } = read_api_error(err)
      const name = (err as { name?: string } | null)?.name
      const tip =
        name === 'NotAllowedError'
          ? '浏览器拦截了自动播放：请先点击页面任意位置再试一次'
          : code === 401 || code === 40101
            ? '登录已失效，请重新登录后再使用语音播报'
            : '语音播报失败：' + (message || 'TTS 服务暂不可用')
      last_error.value = tip
      ElMessage.error(tip)
      return false
    } finally {
      if (seq === request_seq) {
        playing.value = false
        current_text.value = null
      }
    }
  }

  /** 消费 ws 的 tts_request：总开关关闭或对应场景关闭时只记录请求、不合成不播放 */
  async function handle_request(data: TtsRequestEventData): Promise<void> {
    last_request.value = data
    if (!enabled.value) return
    // P4.5/T44-R1：旧后端不传 scene 时不拦截；只在明确 false 时跳过该场景。
    if (data.scene && auth.settings?.tts_scenes?.[data.scene] === false) return
    // 跨页面/标签页去重：同一用户多个页面同时收到同一 tts_request 时只播一次。
    // 典型场景：主窗口 + 语音页/宠物窗口同时在线，或开发期 HMR 残留旧订阅。
    const fingerprint = tts_event_fingerprint(
      data.agent_id,
      data.session_id,
      data.scene,
      data.text
    )
    if (!(await claim_tts_playback(fingerprint))) return
    await speak(data.text, data.session_id)
  }

  // 设置真源变化（个人中心改开关/音量、登出清空 settings）时同步本地状态。
  // 本地正在回写时不接受回显：并发 PUT 响应顺序不保证，旧响应会把本地新值回滚。
  // 全局 TTS 回声抑制：播报开始/结束时上报给 Python 守护（写 Redis tts_playing），
  // 让本地 KWS / ASR 唤醒在扬声器播报期间不误触发。尽力而为、绝不打断播报。
  let last_wake_tts_report: boolean | null = null
  watch(playing, (is_playing) => {
    if (last_wake_tts_report === is_playing) return
    last_wake_tts_report = is_playing
    void reportWakeTtsPlaying({
      playing: is_playing,
      text: is_playing ? current_text.value || null : null,
      duration_ms: is_playing ? null : 0
    }).catch(() => {
      last_wake_tts_report = null
    })
  })

  watch(
    () => auth.settings,
    (next) => {
      if (!next) {
        reset()
        return
      }
      if (pending_enabled_writes === 0) enabled.value = next.tts_enabled
      if (pending_volume_writes === 0 && volume_timer === null) {
        apply_volume(next.tts_volume)
      }
    }
  )

  return {
    // state
    enabled,
    volume,
    playing,
    current_text,
    last_request,
    last_error,
    // getters
    volume_ratio,
    // actions
    init,
    stop,
    reset,
    set_enabled,
    set_volume,
    speak,
    handle_request
  }
})
