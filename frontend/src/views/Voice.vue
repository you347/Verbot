<script setup lang="ts">
/**
 * 本文件用途：桌面语音助手页（按键说话、实时波形、识别文本、实时状态展示、播报）。
 * 依据契约：
 *   - doc/电子规划/p1/P1落地设计.md §8（前端 P1 范围：push-to-talk、16kHz 单声道采集、
 *     波形、播报开关、模式切换仅 UI 预留）、§3.1（voice 接口 JWT 鉴权）、
 *     §3.2（音频参数：上行 16kHz 单声道 16bit，上限 ≤5MB/≤60s 超限 413）
 *   - contracts/ws/events.md §5（六类事件；§5.6 tts_request 字段 agent_id/text/session_id）
 *   - contracts/openapi/python-voice.yaml（/api/v1/voice/asr、/tts 的请求/响应字段）
 * 主要责任：
 *   1. push-to-talk 按住说话：MediaRecorder 录音 → 重采样 16kHz 单声道 → WAV → base64 → ASR；
 *   2. Web Audio API AnalyserNode 实时驱动 24 根条形频谱（灵动效果）；
 *   3. 通过受保护的 src/ws/client.ts 订阅 agent_status / task_progress / notification / tts_request，
 *      展示 Agent 五态、任务进度与最近通知；tts_request 触发 TTS 合成并播放；
 *   4. 播报开关与音量与个人中心设置（user_settings）同源；
 *   5. 「电脑监听 / 机器监听」模式切换（机器监听 P5 启用，当前置灰禁用）。
 * 说明：
 *   ASR/TTS 经 frontend/src/api/voice.ts 的独立客户端**直连 Python :8000**
 *   （ADR §5 铁律 2「实时链路不绕 Java」；仅复用 api/request.ts 的 JWT 读取与 401 清理语义，
 *   响应为裸 VoiceAsr/TtsResponse、不套 {code,message,data}）；
 *   全部失败路径给出可见提示，不伪造识别 / 播报结果（P1落地设计 §3.3/§3.4）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  wsClient,
  type WsConnectionState,
  type TtsRequestEventData,
  type AgentStatusEventData,
  type TaskProgressEventData,
  type NotificationEventData
} from '@/ws/client'
import { getAgent, type AgentStatus } from '@/api/agent'
import { useAuthStore } from '@/stores/auth'
import { useAgentStore } from '@/stores/agent'
import { createTask, executeTask } from '@/api/task'
import { fetchWakeUtterance, recognizeSpeech, synthesizeSpeech, type WakeUtterance } from '@/api/voice'
import { getToken } from '@/api/request'
import { create_pcm_streamer, type PcmStreamer } from '@/utils/audio'
import StatusDot from '@/components/StatusDot.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import VoiceAvatar from '@/components/VoiceAvatar.vue'

const auth = useAuthStore()

/* ------------------------------- 采集参数（P1落地设计 §3.2 / D26） ------------------------------- */

/** 上行采样率：16kHz（D26） */
const TARGET_SAMPLE_RATE = 16000
/** 单次上传上限 5MB（§3.2，超限服务端返回 413） */
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024
/** 单次录音上限 60 秒（§3.2，超限服务端返回 413） */
const MAX_RECORDING_MS = 60_000

/**
 * P2 流式语音 WebSocket 基址（直连 Python :8000，**不经 Java**，ADR §5 铁律 2）。
 * 与 `api/voice.ts` 的 PY_BASE_URL 同源，只是把 http(s) 换成 ws(s)。
 */
const PY_WS_BASE = (import.meta.env.VITE_PY_BASE_URL || 'http://localhost:8000').replace(
  /^http/,
  'ws'
)
/** 流式语音端点路径（契约 contracts/ws/events.md §5.7） */
const STREAM_WS_PATH = '/ws/voice_stream'
/** 松键后等待终稿的宽限时间（毫秒） */
const STREAM_COMMIT_GRACE_MS = 300

/* ------------------------------- state ------------------------------- */

/** 监听模式：电脑监听（P0-P4）/ 机器监听（P5 硬件，当前禁用） */
const mode = ref<'computer' | 'machine'>('computer')
/** 录音中（MediaRecorder 真实采集） */
const recording = ref(false)
/** 流式识别开关（P2，契约 §5.7）：开启后边走边传、边说边出字；关闭则用整段上传兜底 */
const streaming_enabled = ref(false)
/** 流式会话「当前句」预览（由 asr_partial 增量按 seq 累积） */
const partial_text = ref('')
/** 流式通道状态 */
const stream_state = ref<'idle' | 'connecting' | 'open' | 'closed'>('idle')
/** ASR 调用中（录音已结束、识别未返回） */
const recognizing = ref(false)
/** 识别文本（ASR 回填的真实结果） */
const recognized_text = ref('')
/** 打字机效果展示文本（逐字渲染，可被用户手动改写） */
const display_text = ref('')
/** 打字机定时器句柄：用户开始手动编辑时立即取消，避免把改动冲掉 */
let typewriter_timer: ReturnType<typeof setTimeout> | null = null
/** Agent 列表（「提交执行」的目标选择） */
const agent_store = useAgentStore()
/** 选中的 Agent id */
const selected_agent_id = ref<number | null>(null)
/** 选中 Agent 的工作区（POST /tasks 要求非空，选 Agent 时自动带出） */
const submit_workspace = ref('')
/** 提交执行中 */
const submitting_task = ref(false)
/** 最近一次成功创建的任务 id（成功后给出跳转入口） */
const last_created_task_id = ref<number | null>(null)
/** 播报开关与音量（与个人中心设置同源） */
const tts_enabled = ref(true)
const tts_volume = ref(60)
/** 最近一次收到的播报请求 */
const last_tts = ref<TtsRequestEventData | null>(null)
/** TTS 播报中 */
const tts_playing = ref(false)
/** WebSocket 连接状态（用于标题旁指示灯） */
const ws_state = ref<WsConnectionState>('idle')
/** 24 根条形的实时高度（px） */
const bar_heights = ref<number[]>(Array.from({ length: 24 }, () => 10))
/** 录音按钮的呼吸光圈强度（0-1，由动画驱动） */
const pulse_intensity = ref(0)
/** 麦克风实时能量（0-1，RMS 归一化后驱动形象的口型/光晕，不是识别结果） */
const mic_level = ref(0)
/** 形象短暂进入「异常」表情的截止时间戳（毫秒） */
const avatar_error_until = ref(0)

/* --------------------------- 实时状态（经 ws/client.ts 订阅） --------------------------- */

/** Agent 实时状态视图（agent_id -> 最新快照，合并 agent_status 与 task_progress） */
interface RealtimeAgentView {
  agent_id: number
  agent_name: string
  status: AgentStatus | string
  task_id: number | null
  message: string
  progress: number
}

/** Agent 实时状态表（agent_status 五态 + task_progress 进度） */
const realtime_agents = ref<Record<number, RealtimeAgentView>>({})
/** 最近收到的通知（notification 事件，最多保留 5 条） */
const recent_notifications = ref<NotificationEventData[]>([])

/** Agent 实时状态数组视图，便于模板遍历（busy 优先、其余按 id 排序） */
const realtime_agent_list = computed<RealtimeAgentView[]>(() => {
  const list = Object.values(realtime_agents.value)
  return list.sort((a, b) => {
    const rank = (s: string) => (s === 'running' || s === 'waiting_input' ? 0 : 1)
    const diff = rank(String(a.status)) - rank(String(b.status))
    return diff !== 0 ? diff : a.agent_id - b.agent_id
  })
})

/* ------------------------------- 音频上下文 ------------------------------- */

let mediaRecorder: MediaRecorder | null = null
let audio_stream: MediaStream | null = null
let audio_context: AudioContext | null = null
let analyser: AnalyserNode | null = null
let waveform_animation_id: number | null = null
let pulse_animation_id: number | null = null
let max_duration_timer: ReturnType<typeof setTimeout> | null = null
let recorded_chunks: Blob[] = []
/** P2 流式语音：WebSocket 句柄与 PCM 采集句柄（非响应式） */
let stream_ws: WebSocket | null = null
let pcm_streamer: PcmStreamer | null = null
const audio_player = ref<HTMLAudioElement | null>(null)

/* ------------------------------- 工具函数 ------------------------------- */

function encode_base64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = reader.result as string
      // data:audio/xxx;base64,xxxx → 取 base64 部分
      const base64 = result.includes(',') ? result.split(',')[1] : result
      resolve(base64)
    }
    reader.onerror = reject
    reader.readAsDataURL(blob)
  })
}

/** 把 Float32 采样编码为 16bit 单声道 WAV（PCM） */
function encode_wav_pcm16(samples: Float32Array, sample_rate: number): Blob {
  const bytes_per_sample = 2
  const data_size = samples.length * bytes_per_sample
  const buffer = new ArrayBuffer(44 + data_size)
  const view = new DataView(buffer)
  const write_str = (offset: number, s: string) => {
    for (let i = 0; i < s.length; i++) view.setUint8(offset + i, s.charCodeAt(i))
  }
  write_str(0, 'RIFF')
  view.setUint32(4, 36 + data_size, true)
  write_str(8, 'WAVE')
  write_str(12, 'fmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true) // PCM
  view.setUint16(22, 1, true) // 单声道
  view.setUint32(24, sample_rate, true)
  view.setUint32(28, sample_rate * bytes_per_sample, true) // byte rate
  view.setUint16(32, bytes_per_sample, true) // block align
  view.setUint16(34, 16, true) // bits per sample
  write_str(36, 'data')
  view.setUint32(40, data_size, true)
  let offset = 44
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]))
    view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true)
    offset += 2
  }
  return new Blob([view], { type: 'audio/wav' })
}

/**
 * 把 MediaRecorder 录制的音频解码后重采样为 16kHz 单声道 16bit WAV（§3.2 / D26）。
 * 步骤：decodeAudioData → 下混为单声道 → 线性插值重采样到 16kHz → WAV PCM16。
 */
async function blob_to_wav_16k_mono(blob: Blob): Promise<Blob> {
  const array_buffer = await blob.arrayBuffer()
  const decode_context = new AudioContext()
  let decoded: AudioBuffer
  try {
    decoded = await decode_context.decodeAudioData(array_buffer.slice(0))
  } finally {
    decode_context.close().catch(() => undefined)
  }

  const channels = decoded.numberOfChannels
  const length = decoded.length
  const mono = new Float32Array(length)
  for (let c = 0; c < channels; c++) {
    const data = decoded.getChannelData(c)
    for (let i = 0; i < length; i++) mono[i] += data[i]
  }
  if (channels > 1) {
    for (let i = 0; i < length; i++) mono[i] /= channels
  }

  const src_rate = decoded.sampleRate
  const ratio = src_rate / TARGET_SAMPLE_RATE
  const out_len = Math.max(1, Math.round(length / ratio))
  const resampled = new Float32Array(out_len)
  for (let i = 0; i < out_len; i++) {
    const pos = i * ratio
    const i0 = Math.floor(pos)
    const i1 = Math.min(length - 1, i0 + 1)
    const frac = pos - i0
    resampled[i] = mono[i0] * (1 - frac) + mono[i1] * frac
  }
  return encode_wav_pcm16(resampled, TARGET_SAMPLE_RATE)
}

/** 从业务异常对象中提取 code / message（不打印内部细节，避免信息泄漏） */
function read_api_error(err: unknown): { code?: number; message?: string } {
  if (err && typeof err === 'object') {
    const e = err as { code?: number; message?: string }
    return { code: e.code, message: e.message }
  }
  return {}
}

function stop_waveform_loop() {
  if (waveform_animation_id !== null) {
    cancelAnimationFrame(waveform_animation_id)
    waveform_animation_id = null
  }
}

function start_active_waveform() {
  if (!analyser) return
  const buffer = new Uint8Array(analyser.frequencyBinCount)
  const time_domain = new Uint8Array(analyser.fftSize)
  const step = Math.max(1, Math.floor(buffer.length / 24))
  const tick = () => {
    if (!analyser) return
    analyser.getByteFrequencyData(buffer)
    const heights: number[] = []
    for (let i = 0; i < 24; i++) {
      let sum = 0
      for (let j = i * step; j < (i + 1) * step && j < buffer.length; j++) {
        sum += buffer[j]
      }
      const avg = sum / step
      // 8-58px 高度
      heights.push(Math.max(8, Math.min(58, 8 + (avg / 255) * 50)))
    }
    bar_heights.value = heights

    // 同一帧顺手取时域 RMS：驱动形象口型，比频域均值更贴近「说话有多响」
    analyser.getByteTimeDomainData(time_domain)
    let energy = 0
    for (let i = 0; i < time_domain.length; i++) {
      const v = (time_domain[i] - 128) / 128
      energy += v * v
    }
    mic_level.value = Math.min(1, Math.sqrt(energy / time_domain.length) * 5)

    waveform_animation_id = requestAnimationFrame(tick)
  }
  tick()
}

function start_idle_waveform() {
  const tick = () => {
    const t = Date.now() / 1000
    // 停止采集后能量归零：口型不该停在最后一口的张合上
    mic_level.value = mic_level.value > 0.01 ? mic_level.value - 0.08 : 0
    const heights: number[] = []
    for (let i = 0; i < 24; i++) {
      const phase = (i / 24) * Math.PI * 2
      // 缓慢呼吸 + 中心强、两侧弱
      const center_weight = 1 - Math.abs((i - 11.5) / 12)
      const amp = 4 + Math.sin(t * 1.6 + phase) * 4 * Math.max(0.3, center_weight)
      heights.push(Math.max(8, Math.min(20, 12 + amp)))
    }
    bar_heights.value = heights
    waveform_animation_id = requestAnimationFrame(tick)
  }
  tick()
}

function start_pulse_loop() {
  const tick = () => {
    const t = Date.now() / 1000
    // 0-1 之间呼吸
    pulse_intensity.value = (Math.sin(t * 2.2) + 1) / 2
    pulse_animation_id = requestAnimationFrame(tick)
  }
  tick()
}

function stop_pulse_loop() {
  if (pulse_animation_id !== null) {
    cancelAnimationFrame(pulse_animation_id)
    pulse_animation_id = null
  }
  pulse_intensity.value = 0
}

function clear_max_duration_timer() {
  if (max_duration_timer !== null) {
    clearTimeout(max_duration_timer)
    max_duration_timer = null
  }
}

function cleanup_audio_input() {
  if (audio_stream) {
    audio_stream.getTracks().forEach((t) => t.stop())
    audio_stream = null
  }
  if (audio_context) {
    audio_context.close().catch(() => undefined)
    audio_context = null
  }
  analyser = null
}

async function start_recording() {
  if (recording.value) return
  if (mode.value === 'machine') {
    ElMessage.warning('机器监听属于 P5 硬件阶段，当前请使用电脑监听')
    return
  }
  try {
    audio_stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        sampleRate: TARGET_SAMPLE_RATE,
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
      },
    })
  } catch (err) {
    ElMessage.error('无法访问麦克风：' + (err as Error).message)
    flash_avatar_error()
    return
  }

  audio_context = new AudioContext()
  analyser = audio_context.createAnalyser()
  analyser.fftSize = 256
  const source = audio_context.createMediaStreamSource(audio_stream)
  source.connect(analyser)

  // ---- P2 流式模式：边走边传 PCM，静音由服务端 VAD 自动断句（契约 §5.7）----
  if (streaming_enabled.value) {
    if (!(await start_streaming())) {
      cleanup_audio_input()
      return
    }
    recording.value = true
    stop_waveform_loop()
    start_active_waveform()
    start_pulse_loop()
    clear_max_duration_timer()
    max_duration_timer = setTimeout(() => {
      if (recording.value) {
        ElMessage.warning('录音已达 60 秒上限，已自动停止上传')
        void stop_recording()
      }
    }, MAX_RECORDING_MS)
    return
  }

  const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
    ? 'audio/webm;codecs=opus'
    : 'audio/webm'
  try {
    mediaRecorder = new MediaRecorder(audio_stream, { mimeType: mime })
  } catch {
    mediaRecorder = new MediaRecorder(audio_stream)
  }
  recorded_chunks = []
  mediaRecorder.ondataavailable = (e) => {
    if (e.data.size > 0) recorded_chunks.push(e.data)
  }
  mediaRecorder.start()

  recording.value = true
  stop_waveform_loop()
  start_active_waveform()
  start_pulse_loop()

  // 录音 60 秒上限：到点自动停止并提示（§3.2 上限，超限应得 413）
  clear_max_duration_timer()
  max_duration_timer = setTimeout(() => {
    if (recording.value) {
      ElMessage.warning('录音已达 60 秒上限，已自动停止上传')
      void stop_recording()
    }
  }, MAX_RECORDING_MS)
}

function stop_recording(): Promise<void> {
  clear_max_duration_timer()

  // ---- P2 流式模式：松键 commit → 收终稿 → 关闭会话 ----
  if (streaming_enabled.value && stream_ws) {
    return stop_streaming().then(() => {
      recording.value = false
      stop_pulse_loop()
      stop_waveform_loop()
      start_idle_waveform()
      cleanup_audio_input()
    })
  }

  return new Promise((resolve) => {
    if (!mediaRecorder || mediaRecorder.state === 'inactive') {
      recording.value = false
      stop_pulse_loop()
      stop_waveform_loop()
      start_idle_waveform()
      resolve()
      return
    }
    const recorder = mediaRecorder
    recorder.onstop = async () => {
      recording.value = false
      stop_pulse_loop()
      stop_waveform_loop()
      start_idle_waveform()
      cleanup_audio_input()

      if (recorded_chunks.length === 0) {
        resolve()
        return
      }
      const blob = new Blob(recorded_chunks, { type: recorder.mimeType || 'audio/webm' })
      await send_asr(blob)
      resolve()
    }
    recorder.stop()
  })
}

/* ----------------------- P2 流式识别（契约 §5.7 / D31） ----------------------- */

/** 关闭流式 WebSocket（幂等；先摘回调避免误触发） */
function close_stream_ws(): void {
  const ws = stream_ws
  stream_ws = null
  stream_state.value = 'idle'
  if (!ws) return
  ws.onmessage = null
  ws.onerror = null
  ws.onclose = null
  try {
    ws.close()
  } catch {
    /* 已关闭则忽略 */
  }
}

/** 处理下行事件：asr_partial / asr_final / asr_error（契约 §5.7.2）。 */
function handle_stream_event(event: MessageEvent): void {
  let payload: { type?: string; data?: Record<string, unknown> }
  try {
    payload = JSON.parse(String(event.data))
  } catch {
    return
  }
  const data = (payload.data ?? {}) as { text?: string; message?: string }

  switch (payload.type) {
    case 'asr_partial':
      // 契约：partial 为**增量文本**，按 seq 顺序拼接（服务端只发前缀扩展的增量）
      partial_text.value += data.text ?? ''
      display_text.value = recognized_text.value + partial_text.value
      break
    case 'asr_final':
      // 契约：final 为「该句」终稿 → 追加到已识别文本，并清空当前句预览
      if (data.text) {
        recognized_text.value = (recognized_text.value + data.text).trim()
      }
      partial_text.value = ''
      display_text.value = recognized_text.value
      break
    case 'asr_error':
      ElMessage.error('流式识别失败：' + (data.message || '请稍后重试'))
      break
    default:
      break
  }
}

/** 建立流式会话；返回是否就绪。 */
async function open_stream_ws(): Promise<boolean> {
  const token = getToken()
  if (!token) {
    ElMessage.error('登录已失效，请重新登录后再使用语音识别')
    return false
  }
  stream_state.value = 'connecting'
  const session_id =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID()
      : `voice-${Date.now()}`
  const url =
    `${PY_WS_BASE}${STREAM_WS_PATH}?token=${encodeURIComponent(token)}` +
    `&session_id=${encodeURIComponent(session_id)}`

  const ws = new WebSocket(url)
  stream_ws = ws
  const opened = await new Promise<boolean>((resolve) => {
    const timer = setTimeout(() => resolve(false), 8000)
    ws.onopen = () => {
      clearTimeout(timer)
      resolve(true)
    }
    ws.onerror = () => {
      clearTimeout(timer)
      resolve(false)
    }
    ws.onclose = () => {
      clearTimeout(timer)
      resolve(false)
    }
  })
  if (!opened) {
    ElMessage.error('无法连接流式语音服务（请确认 Python 服务已启动）')
    close_stream_ws()
    return false
  }
  stream_state.value = 'open'
  ws.onmessage = handle_stream_event
  ws.onclose = () => {
    stream_state.value = 'closed'
  }
  return true
}

/** 启动流式采集：建立 WS + 把麦克风 PCM 分片实时上行。 */
async function start_streaming(): Promise<boolean> {
  if (!(await open_stream_ws())) return false
  if (!audio_stream) return false
  try {
    pcm_streamer = await create_pcm_streamer(audio_stream, (frame) => {
      if (stream_ws && stream_ws.readyState === WebSocket.OPEN) {
        stream_ws.send(frame)
      }
    })
  } catch (err) {
    ElMessage.error('流式采集初始化失败：' + (err as Error).message)
    close_stream_ws()
    return false
  }
  return true
}

/** 结束流式采集：松键 commit → 宽限收终稿 → close（契约 §5.7.1）。 */
async function stop_streaming(): Promise<void> {
  if (pcm_streamer) {
    await pcm_streamer.stop()
    pcm_streamer = null
  }
  const ws = stream_ws
  if (ws && ws.readyState === WebSocket.OPEN) {
    try {
      ws.send(JSON.stringify({ type: 'commit' })) // push-to-talk 兜底
      await new Promise((resolve) => setTimeout(resolve, STREAM_COMMIT_GRACE_MS))
      ws.send(JSON.stringify({ type: 'close' }))
    } catch {
      /* 连接已断则忽略 */
    }
  }
  // 终稿未及时到达时把当前句预览落地，避免用户看到的内容丢失
  if (partial_text.value) {
    recognized_text.value = (recognized_text.value + partial_text.value).trim()
    partial_text.value = ''
  }
  display_text.value = recognized_text.value
  close_stream_ws()
}

async function send_asr(blob: Blob) {
  recognizing.value = true
  display_text.value = ''
  try {
    // 重采样为 16kHz 单声道 16bit WAV（§3.2 / D26）
    let wav: Blob
    try {
      wav = await blob_to_wav_16k_mono(blob)
    } catch {
      ElMessage.error('音频处理失败：无法解析录音，请重试')
      return
    }
    if (wav.size > MAX_UPLOAD_BYTES) {
      ElMessage.error('音频超过上传上限（≤5MB / ≤60 秒），请缩短录音后重试')
      return
    }
    const base64 = await encode_base64(wav)
    const session_id =
      typeof crypto !== 'undefined' && 'randomUUID' in crypto
        ? crypto.randomUUID()
        : `voice-${Date.now()}`
    const response = await recognizeSpeech({
      audio_base64: base64,
      audio_format: 'wav',
      sample_rate: TARGET_SAMPLE_RATE,
      session_id,
    })
    if (typeof response.text !== 'string') {
      // 契约要求 200 直接返回 VoiceAsrResponse（裸响应）；形状异常给出可见提示，不静默、不伪造
      recognized_text.value = ''
      ElMessage.error('语音识别返回格式异常，请稍后重试')
      return
    }
    recognized_text.value = response.text
    typewriter_text(response.text)
  } catch (err) {
    recognized_text.value = ''
    const { code, message } = read_api_error(err)
    if (code === 401 || code === 40101) {
      ElMessage.error('登录已失效，请重新登录后再使用语音识别')
    } else if (code === 40001 || code === 413) {
      ElMessage.error('音频超过上传上限（≤5MB / ≤60 秒），请缩短录音后重试')
    } else {
      ElMessage.error('语音识别失败：' + (message || '请稍后重试'))
    }
    flash_avatar_error()
  } finally {
    recognizing.value = false
  }
}

/** 取消打字机动画：用户一旦手动改字就必须停，否则下一个 tick 会把改动覆盖掉 */
function stop_typewriter(): void {
  if (typewriter_timer !== null) {
    clearTimeout(typewriter_timer)
    typewriter_timer = null
  }
}

function typewriter_text(text: string) {
  stop_typewriter()
  display_text.value = ''
  let i = 0
  const tick = () => {
    if (i >= text.length) {
      typewriter_timer = null
      return
    }
    display_text.value += text[i]
    i++
    typewriter_timer = setTimeout(tick, 30)
  }
  tick()
}

/** 合成并播放一段文本：Agent 主动播报与手动「朗读这段」共用同一条链路 */
async function speak(text: string, session_id?: string | null): Promise<void> {
  tts_playing.value = true
  try {
    const response = await synthesizeSpeech({
      text,
      session_id: session_id ?? null,
    })
    await play_audio(response.audio_base64, response.audio_format)
  } catch (err) {
    // TTS 失败必须可见（§8：不使用静音/占位冒充真实 TTS）
    const { code, message } = read_api_error(err)
    if (code === 401 || code === 40101) {
      ElMessage.error('登录已失效，请重新登录后再使用语音播报')
    } else {
      ElMessage.error('语音播报失败：' + (message || 'TTS 服务暂不可用'))
    }
    flash_avatar_error()
  } finally {
    tts_playing.value = false
  }
}

async function handle_tts_request(data: TtsRequestEventData) {
  last_tts.value = data
  if (!tts_enabled.value) return
  await speak(data.text, data.session_id)
}

/** 手动朗读框里的文本：不依赖 tts_request，可用来先听一遍再提交 */
async function speak_current_text(): Promise<void> {
  const text = display_text.value.trim()
  if (!text) {
    ElMessage.warning('没有可朗读的文本')
    return
  }
  await speak(text)
}

/* ------------------------- 提交执行（语音 → 任务） ------------------------- */

/** 选中 Agent 后带出其工作区：POST /tasks 要求 workspace_path 非空 */
async function handle_agent_change(agent_id: number): Promise<void> {
  submit_workspace.value = ''
  if (!agent_id) return
  try {
    const detail = await getAgent(agent_id)
    submit_workspace.value = detail.workspace_path || ''
  } catch {
    // 具体错误由 request.ts 统一提示，这里只保证不会拿错工作区
    submit_workspace.value = ''
  }
}

/** 把（可能已被用户改过的）识别文本创建成任务并立即下发执行 */
async function submit_task(): Promise<void> {
  const content = display_text.value.trim()
  if (!content) {
    ElMessage.warning('文本为空，请先说话或手动输入')
    return
  }
  if (!selected_agent_id.value) {
    ElMessage.warning('请先选择要执行的 Agent')
    return
  }
  submitting_task.value = true
  try {
    if (!submit_workspace.value) {
      const detail = await getAgent(selected_agent_id.value)
      submit_workspace.value = detail.workspace_path || ''
    }
    if (!submit_workspace.value) {
      ElMessage.error('该 Agent 没有配置工作区，请先到「智能体管理」里设置')
      return
    }
    const created = await createTask({
      agent_id: selected_agent_id.value,
      input_text: content,
      input_type: 'voice',
      command_mode: 'goal',
      workspace_path: submit_workspace.value,
    })
    last_created_task_id.value = created.task_id
    // 创建不等于执行：与任务页一致，再显式下发一次执行指令
    await executeTask(created.task_id)
    ElMessage.success(`已创建任务 #${created.task_id} 并下发执行`)
  } catch {
    // 409（Agent 并发上限）等由 request.ts 统一提示，不再重复弹窗
    flash_avatar_error()
  } finally {
    submitting_task.value = false
  }
}

function play_audio(base64: string, fmt: string): Promise<void> {
  return new Promise((resolve, reject) => {
    if (!audio_player.value) {
      reject(new Error('audio player not ready'))
      return
    }
    const mime =
      fmt === 'mp3' ? 'audio/mp3'
      : fmt === 'wav' ? 'audio/wav'
      : fmt === 'opus' ? 'audio/ogg'
      : 'audio/wav'
    audio_player.value.src = `data:${mime};base64,${base64}`
    audio_player.value.volume = tts_volume.value / 100
    audio_player.value.onended = () => resolve()
    audio_player.value.onerror = () => reject(new Error('audio play failed'))
    audio_player.value.play().catch(reject)
  })
}

function handle_tts_toggle(value: string | number | boolean) {
  const enabled = Boolean(value)
  tts_enabled.value = enabled
  auth.updateSettings({ tts_enabled: enabled }).catch(() => undefined)
}

function handle_tts_volume_change(value: number | number[]) {
  const v = Array.isArray(value) ? (value[0] ?? 60) : value
  tts_volume.value = v
  if (audio_player.value) audio_player.value.volume = v / 100
  auth.updateSettings({ tts_volume: v }).catch(() => undefined)
}

function handle_mode_change(value: string | number | boolean | undefined) {
  if (value === 'machine') {
    mode.value = 'computer'
    ElMessage.warning('机器监听属于 P5 硬件阶段（ESP32 + Mosquitto），当前请使用电脑监听')
  }
}

function on_ws_state_change(state: WsConnectionState) {
  ws_state.value = state
}

/* --------------------------- WebSocket 事件处理（经受保护的 ws/client.ts） --------------------------- */

/** 消费 agent_status：更新 Agent 五态（events.md 5.1） */
function handle_agent_status(data: AgentStatusEventData) {
  const prev = realtime_agents.value[data.agent_id]
  realtime_agents.value = {
    ...realtime_agents.value,
    [data.agent_id]: {
      agent_id: data.agent_id,
      agent_name: data.agent_name,
      status: data.status,
      task_id: data.task_id,
      message: data.message,
      progress: prev?.progress ?? 0,
    },
  }
}

/** 消费 task_progress：更新对应 Agent 的进度与当前步骤（events.md 5.2） */
function handle_task_progress(data: TaskProgressEventData) {
  const prev = realtime_agents.value[data.agent_id]
  realtime_agents.value = {
    ...realtime_agents.value,
    [data.agent_id]: {
      agent_id: data.agent_id,
      agent_name: prev?.agent_name ?? `Agent ${data.agent_id}`,
      status: prev?.status ?? 'running',
      task_id: data.task_id,
      message: data.step_description,
      progress: data.progress,
    },
  }
}

/** 消费 notification：保留最近 5 条提示（events.md 5.4） */
function handle_notification(data: NotificationEventData) {
  recent_notifications.value = [data, ...recent_notifications.value].slice(0, 5)
}

const ws_state_text = computed(() => {
  switch (ws_state.value) {
    case 'open': return '在线'
    case 'connecting': return '连接中'
    case 'reconnecting': return '重连中'
    case 'closed': return '离线'
    default: return '空闲'
  }
})

/* 状态色走令牌不走字面量：写死 hex 的话浅色主题拿到的是一版深色配色，
   白底上"在线"只剩 2.2:1。语义仍按全局约定（绿=运行 黄=等待 灰=空闲）。 */
const ws_state_color = computed(() => {
  switch (ws_state.value) {
    case 'open': return 'var(--st-running)'
    case 'connecting':
    case 'reconnecting': return 'var(--st-waiting)'
    case 'closed':
    default: return 'var(--st-idle)'
  }
})

/** 流式通道状态文案（P2，契约 §5.7） */
const stream_state_text = computed(() => {
  switch (stream_state.value) {
    case 'connecting': return '流式通道连接中…'
    case 'open': return '流式通道已就绪：按住说话，边说边出字；静音自动断句'
    case 'closed': return '流式通道已断开：可重试，或关闭流式改用整段识别'
    default: return '按住说话；开启后边录边传，静音由服务端 VAD 自动断句'
  }
})

const recording_button_style = computed(() => {
  if (!recording.value) return {}
  const spread = 8 + pulse_intensity.value * 14
  const alpha = 0.35 + pulse_intensity.value * 0.25
  return {
    boxShadow: `0 0 0 ${spread}px rgba(239, 68, 68, ${alpha})`,
    transform: `scale(${1 + pulse_intensity.value * 0.04})`,
  }
})

/* ------------------------------- 形象状态 ------------------------------- */

/** 形象当前状态：待机 / 聆听 / 思考（识别中）/ 播报 / 异常 */
const avatar_state = ref<'idle' | 'listening' | 'thinking' | 'speaking' | 'error'>('idle')
let avatar_error_timer: ReturnType<typeof setTimeout> | null = null

/** 让形象短暂进入「异常」表情（失败必须可见，不静默） */
function flash_avatar_error() {
  avatar_state.value = 'error'
  if (avatar_error_timer) clearTimeout(avatar_error_timer)
  avatar_error_timer = setTimeout(() => {
    avatar_error_timer = null
    sync_avatar_state()
  }, 2600)
}

function sync_avatar_state() {
  if (avatar_error_timer) return
  avatar_state.value = recording.value
    ? 'listening'
    : recognizing.value
      ? 'thinking'
      : tts_playing.value
        ? 'speaking'
        : 'idle'
}

watch([recording, recognizing, tts_playing], sync_avatar_state)

const avatar_state_text = computed(
  () =>
    ({
      idle: '待机 · 按住说话开始',
      listening: '聆听中 · 说完松开',
      thinking: '识别中 · 正在转写',
      speaking: '播报中 · 正在朗读',
      error: '出错了 · 见下方提示',
    })[avatar_state.value]
)

/* ------------------- 全局唤醒（唤醒守护进程 → 页面回落） ------------------- */

/** localStorage 键：唤醒监听开关 */
const WAKE_LISTEN_KEY = 'verbot_voice_wake_listen'
/** localStorage 键：唤醒后自动提交开关 */
const WAKE_AUTOSUBMIT_KEY = 'verbot_voice_wake_autosubmit'
/** 轮询间隔：2 秒 */
const WAKE_POLL_MS = 2000

/** 唤醒监听开关（默认关） */
const wake_listen = ref(false)
/** 唤醒后自动提交（默认关，仅当监听开启时可点） */
const wake_autosubmit = ref(false)
/** 最近一条已消费的唤醒指令（驱动状态提示） */
const last_wake = ref<WakeUtterance | null>(null)
/** 下次请求的 since（epoch 秒）：用上次的 at 回填，服务端据此去重；初次为 0 */
let wake_since = 0
/** 本次轮询会话的起点：早于它的指令视为历史遗留，只推进 since 不落文本 */
let wake_session_started_at = 0
/** 轮询定时器（关闭开关 / 卸载时必须清掉） */
let wake_timer: ReturnType<typeof setInterval> | null = null
/** 请求在途标记：避免慢请求与 2 秒节拍叠加 */
let wake_polling = false

/** 唤醒块的状态提示：只在真实开关状态与真实最近指令上做判断 */
const wake_hint = computed(() => {
  if (!wake_listen.value) {
    return '开启后每 2 秒向唤醒守护进程取一次指令；关闭即停止轮询。'
  }
  if (recording.value || recognizing.value) {
    return '正在按压说话，唤醒轮询已暂停（避免两路同时识别、重复提交）。'
  }
  if (last_wake.value) {
    const at = new Date(last_wake.value.at * 1000).toLocaleTimeString()
    return `唤醒监听中 · 最近一条指令（${at}）：${last_wake.value.text}`
  }
  return '唤醒监听中：说「你好，沃博特，…」即可把指令填进上方「识别文本」。'
})

function load_wake_prefs(): void {
  try {
    wake_listen.value = localStorage.getItem(WAKE_LISTEN_KEY) === '1'
    wake_autosubmit.value = localStorage.getItem(WAKE_AUTOSUBMIT_KEY) === '1'
  } catch {
    // 隐私模式读写不了 storage：本页仍可用，只是不记忆偏好
    wake_listen.value = false
    wake_autosubmit.value = false
  }
  // 自动提交依附于监听开关：监听没开时它没有意义
  if (!wake_listen.value) wake_autosubmit.value = false
}

function persist_wake_prefs(): void {
  try {
    localStorage.setItem(WAKE_LISTEN_KEY, wake_listen.value ? '1' : '0')
    localStorage.setItem(WAKE_AUTOSUBMIT_KEY, wake_autosubmit.value ? '1' : '0')
  } catch {
    /* 存不了就不存，不伪造持久化成功 */
  }
}

function start_wake_poll(): void {
  stop_wake_poll()
  if (!wake_listen.value) return
  wake_session_started_at = Math.floor(Date.now() / 1000)
  wake_timer = setInterval(() => {
    void poll_wake()
  }, WAKE_POLL_MS)
  // 立即拉一次，避免开开关后还要空等一整个节拍
  void poll_wake()
}

function stop_wake_poll(): void {
  if (wake_timer !== null) {
    clearInterval(wake_timer)
    wake_timer = null
  }
}

async function poll_wake(): Promise<void> {
  if (!wake_listen.value) return
  // C3：页面不可见时不动
  if (typeof document !== 'undefined' && document.visibilityState !== 'visible') return
  // C5：按压说话 / 识别中一律暂停，避免浏览器麦克风与守护进程两路同时识别
  if (recording.value || recognizing.value) return
  if (wake_polling) return
  wake_polling = true
  try {
    const utterance = await fetchWakeUtterance(wake_since)
    if (!utterance) return
    // C5：请求在途期间用户开始录音 → 丢弃本轮结果
    if (recording.value || recognizing.value) return

    wake_since = utterance.at
    // 冷启动不把历史遗留的指令当成刚唤醒的：只推进 since
    if (utterance.at < wake_session_started_at) return

    const text = (utterance.text ?? '').trim()
    // C4：空文本 / 纯空白直接忽略（since 已推进，不会反复重试同一条）
    if (!text) return

    last_wake.value = utterance
    // 覆盖而非追加：唤醒指令是新的意图，不跟上一段残留拼接
    stop_typewriter()
    recognized_text.value = text
    display_text.value = text

    ElMessage.info(`语音唤醒：「${text}」`)
    if (wake_autosubmit.value) {
      await submit_task()
    }
  } catch {
    // 轮询失败不打扰用户：守护进程可能没起，下一拍继续试
  } finally {
    wake_polling = false
  }
}

function handle_wake_listen_change(value: string | number | boolean): void {
  wake_listen.value = Boolean(value)
  if (!wake_listen.value) {
    // 监听关闭时自动提交失去意义，一并复位，避免下次开启时静默自动提交
    wake_autosubmit.value = false
    wake_since = 0
    stop_wake_poll()
  } else {
    wake_since = 0
    start_wake_poll()
  }
  persist_wake_prefs()
}

function handle_wake_autosubmit_change(value: string | number | boolean): void {
  wake_autosubmit.value = Boolean(value)
  persist_wake_prefs()
}

/** 页面重新可见时立刻补拉一次，不必等下一拍 */
function on_visibility_change(): void {
  if (!wake_listen.value) return
  if (document.visibilityState !== 'visible') return
  void poll_wake()
}

/* ------------------------------- 生命周期 ------------------------------- */

onMounted(async () => {
  wsClient.on<TtsRequestEventData>('tts_request', handle_tts_request)
  wsClient.on<AgentStatusEventData>('agent_status', handle_agent_status)
  wsClient.on<TaskProgressEventData>('task_progress', handle_task_progress)
  wsClient.on<NotificationEventData>('notification', handle_notification)
  wsClient.onStateChange(on_ws_state_change)
  ws_state.value = wsClient.currentState
  await auth.fetchSettings().catch(() => undefined)
  tts_enabled.value = auth.settings?.tts_enabled ?? true
  tts_volume.value = auth.settings?.tts_volume ?? 60
  // 提交执行需要 Agent 列表：默认选中第一个，省得每次手动挑
  await agent_store.fetchAgents().catch(() => undefined)
  const first_agent = agent_store.agents[0]
  if (first_agent) {
    selected_agent_id.value = first_agent.id
    await handle_agent_change(first_agent.id)
  }
  start_idle_waveform()
  // 全局唤醒：恢复上次偏好；上次若开着，进页面就开始轮询
  load_wake_prefs()
  document.addEventListener('visibilitychange', on_visibility_change)
  if (wake_listen.value) start_wake_poll()
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', on_visibility_change)
  stop_wake_poll()
  wsClient.off<TtsRequestEventData>('tts_request', handle_tts_request)
  wsClient.off<AgentStatusEventData>('agent_status', handle_agent_status)
  wsClient.off<TaskProgressEventData>('task_progress', handle_task_progress)
  wsClient.off<NotificationEventData>('notification', handle_notification)
  stop_typewriter()
  stop_waveform_loop()
  stop_pulse_loop()
  clear_max_duration_timer()
  if (recording.value) {
    stop_recording()
  }
  close_stream_ws()
  cleanup_audio_input()
})
</script>

<template>
  <div class="verbot-page voice-page">
    <div class="verbot-page__header voice-header">
      <div>
        <h2 class="verbot-page__title">
          桌面语音助手
          <span class="voice-state" :style="{ '--state-color': ws_state_color }">
            <span class="voice-state__dot" />
            <span class="voice-state__text">{{ ws_state_text }}</span>
          </span>
        </h2>
        <p class="verbot-page__subtitle">
          按住说话 → 实时频谱 → ASR 识别 → Agent 执行；实时状态经 WebSocket 展示，状态变化时按设置播报
        </p>
      </div>
    </div>

    <div class="voice__body">
      <!-- 采集区 -->
      <section class="verbot-card voice__capture">
        <div class="voice__capture-head">
          <h3 class="voice__section-title">语音输入</h3>
          <span class="voice__stage-tag" :data-state="avatar_state">{{ avatar_state_text }}</span>
        </div>
        <div class="voice__stage">
          <VoiceAvatar :state="avatar_state" :level="mic_level" />
        </div>
        <div class="voice__waveform" :class="{ 'voice__waveform--active': recording }">
          <span
            v-for="(h, i) in bar_heights"
            :key="i"
            class="voice__bar"
            :style="{ height: h + 'px' }"
          />
        </div>
        <el-button
          class="voice__talk"
          :class="{ 'voice__talk--recording': recording }"
          :style="recording_button_style"
          size="large"
          :type="recording ? 'danger' : 'primary'"
          :loading="recognizing"
          @mousedown.prevent="start_recording"
          @mouseup="stop_recording"
          @mouseleave="recording && stop_recording()"
          @touchstart.prevent="start_recording"
          @touchend="stop_recording"
        >
          <span class="voice__talk-icon">
            {{ recording ? '■' : '●' }}
          </span>
          {{ recording ? '松开识别' : recognizing ? '识别中…' : '按住说话' }}
        </el-button>
        <p class="voice__hint">
          {{ recording ? '正在采集音频…松开按钮后重采样为 16kHz 并调用 ASR' : recognizing ? '识别中，请稍候…' : '按住按钮说话（上限 60 秒 / 5MB），松开后自动识别' }}
        </p>

        <!-- P2 流式识别开关（契约 contracts/ws/events.md §5.7） -->
        <div class="voice__setting-row">
          <span>流式识别（边说边出字）</span>
          <el-switch v-model="streaming_enabled" :disabled="recording" />
        </div>
        <p v-if="streaming_enabled" class="voice__hint">{{ stream_state_text }}</p>
      </section>

      <!-- 识别与播报设置 -->
      <section class="verbot-card voice__panel">
        <h3 class="voice__section-title">识别文本</h3>
        <el-input
          v-model="display_text"
          type="textarea"
          :rows="5"
          placeholder="识别结果将逐字显示在此处，可直接修改错别字"
          @input="stop_typewriter"
        />
        <p class="voice__hint">识别结果可直接编辑，改完点下方「提交执行」交给 Agent。</p>
        <!-- 流式模式下的「当前句」实时预览（asr_partial 累积）：
             最后 8 个字是"还在落定"的尾巴，糊着；前面的已经认全了。 -->
        <p v-if="partial_text" class="voice__hint">
          当前句：{{ partial_text.slice(0, -8) }}<span class="tail-settling">{{ partial_text.slice(-8) }}</span>
        </p>

        <el-divider />

        <h3 class="voice__section-title">提交执行</h3>
        <div class="voice__setting-row">
          <span>执行 Agent</span>
          <el-select
            v-model="selected_agent_id"
            class="voice__agent-select"
            placeholder="选择 Agent"
            :loading="agent_store.loading"
            @change="handle_agent_change"
          >
            <el-option
              v-for="agent in agent_store.agents"
              :key="agent.id"
              :label="agent.name"
              :value="agent.id"
            />
          </el-select>
        </div>
        <p class="voice__hint">
          {{ submit_workspace ? `工作区：${submit_workspace}` : '选择 Agent 后会自动带出它的工作区' }}
        </p>
        <div class="voice__submit-actions">
          <el-button :disabled="!display_text.trim()" :loading="tts_playing" @click="speak_current_text">
            朗读这段
          </el-button>
          <el-button
            type="primary"
            :loading="submitting_task"
            :disabled="!display_text.trim() || !selected_agent_id"
            @click="submit_task"
          >
            提交执行
          </el-button>
        </div>
        <p v-if="last_created_task_id" class="voice__hint">
          已创建任务 #{{ last_created_task_id }}，
          <RouterLink :to="{ name: 'task_detail', params: { task_id: last_created_task_id } }">
            查看详情
          </RouterLink>
        </p>

        <el-divider />

        <h3 class="voice__section-title">
          播报设置
          <span
            class="voice__indicator"
            :class="{ 'voice__indicator--playing': tts_playing }"
            :title="tts_playing ? '播报中' : '静默'"
          />
        </h3>
        <div class="voice__setting-row">
          <span>语音播报</span>
          <el-switch :model-value="tts_enabled" @change="handle_tts_toggle" />
        </div>
        <div class="voice__setting-row">
          <span>播报音量</span>
          <el-slider
            :model-value="tts_volume"
            :min="0"
            :max="100"
            class="voice__slider"
            @change="handle_tts_volume_change"
          />
        </div>

        <el-divider />

        <h3 class="voice__section-title">监听模式</h3>
        <el-radio-group v-model="mode" @change="handle_mode_change">
          <el-radio-button value="computer">电脑监听</el-radio-button>
          <el-radio-button value="machine" disabled>机器监听（P5）</el-radio-button>
        </el-radio-group>

        <el-divider />

        <!-- 全局唤醒：唤醒守护进程识别到的指令在这里回落成「识别文本」 -->
        <h3 class="voice__section-title">
          全局唤醒
          <span
            class="voice__indicator"
            :class="{ 'voice__indicator--playing': wake_listen }"
            :title="wake_listen ? '唤醒监听中' : '未开启'"
          />
        </h3>
        <div class="voice__setting-row">
          <span>唤醒监听<template v-if="wake_listen">（唤醒监听中）</template></span>
          <el-switch :model-value="wake_listen" @change="handle_wake_listen_change" />
        </div>
        <div class="voice__setting-row">
          <span>唤醒后自动提交</span>
          <el-switch
            :model-value="wake_autosubmit"
            :disabled="!wake_listen"
            @change="handle_wake_autosubmit_change"
          />
        </div>
        <p class="voice__hint">{{ wake_hint }}</p>

        <div v-if="last_tts" class="voice__last-tts">
          <el-tag size="small" effect="plain">最近播报请求</el-tag>
          <span class="voice__last-tts-text">{{ last_tts.text }}</span>
        </div>
        <p v-else class="voice__hint">尚未收到 tts_request 播报请求。</p>
      </section>
    </div>

    <!-- 实时状态（经 ws/client.ts 订阅 agent_status / task_progress / notification） -->
    <section class="verbot-card voice__realtime">
      <div class="voice__realtime-col">
        <h3 class="voice__section-title">Agent 实时状态</h3>
        <div v-if="realtime_agent_list.length" class="voice__agents">
          <div v-for="agent in realtime_agent_list" :key="agent.agent_id" class="voice__agent">
            <div class="voice__agent-head">
              <StatusDot :status="agent.status" show_text />
              <span class="voice__agent-name">{{ agent.agent_name }}</span>
              <el-tag v-if="agent.task_id" size="small" effect="plain">任务 #{{ agent.task_id }}</el-tag>
            </div>
            <p class="voice__agent-msg">{{ agent.message || '—' }}</p>
            <ProgressBar :progress="agent.progress" :status="String(agent.status)" />
          </div>
        </div>
        <p v-else class="voice__hint">尚未收到 agent_status / task_progress 事件。</p>
      </div>

      <div class="voice__realtime-col">
        <h3 class="voice__section-title">最近通知</h3>
        <ul v-if="recent_notifications.length" class="voice__notices">
          <li
            v-for="(notice, i) in recent_notifications"
            :key="i"
            class="voice__notice"
          >
            <el-tag
              size="small"
              effect="plain"
              :type="notice.priority === 'high' ? 'danger' : 'info'"
            >
              {{ notice.notification_type }}
            </el-tag>
            <span class="voice__notice-title">{{ notice.title }}</span>
            <span class="voice__notice-content">{{ notice.content }}</span>
          </li>
        </ul>
        <p v-else class="voice__hint">尚未收到 notification 事件。</p>
      </div>
    </section>

    <!-- 隐藏的音频播放器，TTS 播报时由 play_audio 注入 src -->
    <audio ref="audio_player" preload="auto" />
  </div>
</template>

<style scoped>
.voice-page {
  position: relative;
}

.voice-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

/* 标题旁的实时连接状态指示灯 */
.voice-state {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-2);
  margin-left: var(--sp-3);
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--state-color, var(--st-idle));
  vertical-align: middle;
}

.voice-state__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--state-color, var(--st-idle));
  box-shadow: 0 0 8px var(--state-color, var(--st-idle));
  animation: voice-state-breathe 2s var(--ease-in-out) infinite;
}

.voice-state__text {
  letter-spacing: 0.5px;
}

@keyframes voice-state-breathe {
  0%, 100% { opacity: 0.55; }
  50% { opacity: 1; }
}

.voice__body {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--sp-6);
  align-items: start;
}

.voice__section-title {
  margin: 0 0 var(--sp-3);
  font-size: 13px;
  font-weight: 600;
  color: var(--text-3, #9b9b9b);
  letter-spacing: 0.01em;
  display: flex;
  align-items: center;
  gap: var(--sp-2);
}

.voice__capture {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-4);
}

.voice__capture-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  width: 100%;
}

.voice__capture-head .voice__section-title {
  margin: 0;
}

/* 形象区：立绘本身就是「语音助手」，状态标签跟着表情一起变。
   高度 420px / 响应式 300px 是已验收的取景参数，只换外框不动尺寸。 */
.voice__stage {
  width: 100%;
  height: 420px;
  border-radius: var(--radius-lg, 12px);
  overflow: hidden;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface, #262626);
}

.voice__stage-tag {
  --tag-color: var(--st-idle);
  display: inline-flex;
  align-items: center;
  padding: 2px var(--sp-3);
  border-radius: var(--radius-pill, 999px);
  border: 1px solid color-mix(in srgb, var(--tag-color) 45%, transparent);
  background: color-mix(in srgb, var(--tag-color) 12%, transparent);
  color: var(--tag-color);
  font-size: var(--fs-xs);
  white-space: nowrap;
  transition:
    color var(--dur-mid) var(--ease-out),
    border-color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out);
}

.voice__stage-tag[data-state='listening'],
.voice__stage-tag[data-state='error'] {
  --tag-color: var(--st-error);
}
.voice__stage-tag[data-state='thinking'] {
  --tag-color: var(--st-waiting);
}
.voice__stage-tag[data-state='speaking'] {
  --tag-color: var(--st-running);
}

.voice__waveform {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
  height: 64px;
  width: 100%;
  justify-content: center;
  background: var(--surface-2);
  border-radius: var(--radius-md);
  padding: var(--sp-3);
  transition: background var(--dur-mid) var(--ease-out);
}

.voice__waveform--active {
  background: linear-gradient(
    180deg,
    color-mix(in srgb, var(--st-error) 8%, transparent),
    color-mix(in srgb, var(--st-error) 2%, transparent)
  );
}

.voice__bar {
  width: 6px;
  border-radius: 3px;
  background: var(--border-strong);
  transition:
    height 60ms linear,
    background var(--dur-mid) var(--ease-out);
}

.voice__waveform--active .voice__bar {
  background: var(--accent);
}

.voice__talk {
  width: 240px;
  height: 56px;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  transition:
    transform var(--dur-fast) var(--ease-out),
    box-shadow var(--dur-fast) var(--ease-out);
  user-select: none;
}

.voice__talk--recording {
  background: var(--st-error) !important;
  border-color: var(--st-error) !important;
}

.voice__talk-icon {
  display: inline-block;
  margin-right: var(--sp-2);
  font-size: var(--fs-base);
  line-height: 1;
}

.voice__hint {
  margin: 0;
  color: var(--text-2);
  font-size: var(--fs-xs);
  text-align: center;
  min-height: 18px;
}

.voice__setting-row {
  display: flex;
  align-items: center;
  gap: var(--sp-4);
  margin-bottom: var(--sp-2);
}

.voice__slider {
  flex: 1;
  margin-left: var(--sp-4);
}

/* 执行 Agent 选择（提交执行区） */
.voice__agent-select {
  width: 220px;
}

/* 控件密度：次级按钮统一 36px / --radius-md；「按住说话」是主交互，保留 240×56 体量 */
.voice__panel :deep(.el-button),
.voice__submit-actions :deep(.el-button),
.voice__realtime :deep(.el-button) {
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

.voice__agent-select :deep(.el-select__wrapper),
.voice__setting-row :deep(.el-select__wrapper) {
  min-height: 36px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

.voice__setting-row :deep(.el-slider) {
  --el-slider-height: 4px;
}

/* 卡片是静态容器：去掉全局 .verbot-card 的投影与 hover 抬升，保持扁平 */
.voice-page .voice__capture,
.voice-page .voice__panel,
.voice-page .voice__realtime {
  box-shadow: none;
}

.voice-page .voice__capture:hover,
.voice-page .voice__panel:hover,
.voice-page .voice__realtime:hover {
  box-shadow: none;
  transform: none;
}

/* 朗读 / 提交执行 按钮排 */
.voice__submit-actions {
  display: flex;
  gap: var(--sp-3);
  margin-top: var(--sp-3);
}

/* 播报指示灯 */
.voice__indicator {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: var(--st-idle);
  transition: background var(--dur-mid) var(--ease-out);
}

.voice__indicator--playing {
  background: var(--st-running);
  box-shadow: 0 0 12px var(--st-running);
  animation: voice-indicator-pulse 1.4s var(--ease-in-out) infinite;
}

@keyframes voice-indicator-pulse {
  0%, 100% { opacity: 0.5; transform: scale(0.85); }
  50% { opacity: 1; transform: scale(1.1); }
}

.voice__last-tts {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  margin-top: var(--sp-4);
}

.voice__last-tts-text {
  font-size: var(--fs-sm);
  word-break: break-all;
}

/* 实时状态区（Agent 五态 + 进度 + 通知） */
.voice__realtime {
  margin-top: var(--sp-6);
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--sp-6);
  align-items: start;
}

.voice__realtime-col {
  min-width: 0;
}

.voice__agents {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
}

.voice__agent {
  padding: var(--sp-2) var(--sp-4);
  border-radius: var(--radius-md, 8px);
  /* 父级 .verbot-card 已是 --surface，Agent 状态格沿色阶走一档 */
  background: var(--surface-2);
  border: 1px solid var(--border);
}

.voice__agent-head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  margin-bottom: var(--sp-2);
}

.voice__agent-name {
  font-size: var(--fs-base);
  font-weight: var(--fw-semibold);
}

.voice__agent-msg {
  margin: 0 0 var(--sp-2);
  font-size: var(--fs-xs);
  color: var(--text-2);
  word-break: break-all;
}

.voice__notices {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.voice__notice {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  font-size: var(--fs-sm);
  min-width: 0;
}

.voice__notice-title {
  font-weight: var(--fw-semibold);
  flex: 0 0 auto;
}

.voice__notice-content {
  color: var(--text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

@media (max-width: 1080px) {
  .voice__body,
  .voice__realtime {
    grid-template-columns: 1fr;
  }
  .voice__stage {
    height: 300px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .voice-state__dot,
  .voice__indicator--playing {
    animation: none;
  }
  .voice__talk,
  .voice__bar {
    transition: none;
  }
}
</style>