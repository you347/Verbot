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
 *   1. push-to-talk 按住说话：PCM 分片实时上行 → WebSocket 流式 ASR（边说边出字，松键 commit 收终稿）；
 *   2. Web Audio API AnalyserNode 实时驱动 24 根条形频谱（灵动效果）；
 *   3. 通过受保护的 src/ws/client.ts 订阅 agent_status / task_progress / notification，
 *      展示 Agent 五态、任务进度与最近通知；
 *      tts_request 由 AppLayout 全局单点订阅（stores/tts.ts 播放），本页不再订阅，避免双播；
 *   4. 播报开关与音量与个人中心设置（user_settings）同源；
 *   5. 「电脑监听 / 机器监听」模式切换（机器监听 P5 启用，当前置灰禁用）。
 * 说明：
 *   ASR/TTS 经 frontend/src/api/voice.ts 的独立客户端**直连 Python :8000**
 *   （ADR §5 铁律 2「实时链路不绕 Java」；仅复用 api/request.ts 的 JWT 读取与 401 清理语义，
 *   响应为裸 VoiceAsr/TtsResponse、不套 {code,message,data}）；
 *   全部失败路径给出可见提示，不伪造识别 / 播报结果（P1落地设计 §3.3/§3.4）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import {
  wsClient,
  type WsConnectionState,
  type AgentStatusEventData,
  type TaskProgressEventData,
  type NotificationEventData
} from '@/ws/client'
import { getAgent, type AgentStatus } from '@/api/agent'
import { useAgentStore } from '@/stores/agent'
import { useTtsStore } from '@/stores/tts'
import { createTask, executeTask } from '@/api/task'
import {
  ackWakeItem,
  claimWakeItem,
  fetchWakeHealth,
  fetchWakePending,
  fetchWakeUtterance,
  reportWakePresence,
  setWakeMode,
  type WakeHealth,
  type WakeCaptureTelemetry,
  type WakePresencePayload,
  type WakeUtterance,
} from '@/api/voice'
import { MAX_RECORDING_MS, create_pcm_streamer, type PcmStreamer } from '@/utils/audio'
import { createVoiceStream, type VoiceStreamSession } from '@/utils/voiceStream'
import { buildWakeAckPlan, shouldConsumeWakeOnPage } from '@/utils/wakeArbitration'
import StatusDot from '@/components/StatusDot.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import VoiceAvatar from '@/components/VoiceAvatar.vue'
import SwitchHost from '@/components/ui/SwitchHost.vue'

/* ------------------------------- 采集参数（P1落地设计 §3.2 / D26） ------------------------------- */

/** 停止后等待终稿的宽限时间（毫秒）：超时用已收到的 partial 收口 */
const STREAM_FINISH_TIMEOUT_MS = 4000

/* ------------------------------- state ------------------------------- */

/** 监听模式：电脑监听（P0-P4）/ 机器监听（P5 硬件，当前禁用） */
const mode = ref<'computer' | 'machine'>('computer')
/** 录音中（PCM 实时采集 + 流式识别） */
const recording = ref(false)
/** 流式会话「当前句」预览（由 asr_partial 增量按 seq 累积） */
const partial_text = ref('')
/** 识别收尾中（松键后等待终稿） */
const recognizing = ref(false)
/** 识别文本（ASR 回填的真实结果） */
const recognized_text = ref('')
/** 展示文本（识别结果 + 当前句预览，可被用户手动改写） */
const display_text = ref('')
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
/** 播报开关 / 音量 / 播放中 / 最近一次请求：统一由全局 store 持有（离开本页仍可播报） */
const tts_store = useTtsStore()
const {
  enabled: tts_enabled,
  volume: tts_volume,
  playing: tts_playing,
  last_request: last_tts
} = storeToRefs(tts_store)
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

let audio_stream: MediaStream | null = null
let audio_context: AudioContext | null = null
let analyser: AnalyserNode | null = null
let waveform_animation_id: number | null = null
let pulse_animation_id: number | null = null
let max_duration_timer: ReturnType<typeof setTimeout> | null = null
/** 流式语音会话与 PCM 采集句柄（非响应式） */
let voice_stream: VoiceStreamSession | null = null
let pcm_streamer: PcmStreamer | null = null
/** 轮次令牌：取消 / 新一轮开始后旧回调自动失效，避免串轮 */
let round_seq = 0
/** 用户手动编辑过识别文本后，停止自动展示覆盖 */
let manual_edited = false

/* ------------------------------- 工具函数 ------------------------------- */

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

/** 停止 PCM 采集（幂等，等待音频上下文关闭） */
async function stop_pcm_streamer(): Promise<void> {
  const pcm = pcm_streamer
  pcm_streamer = null
  if (!pcm) return
  try {
    await pcm.stop()
  } catch {
    /* 已停止则忽略 */
  }
}

/** 关闭当前流式会话（幂等） */
function close_voice_stream(): void {
  const session = voice_stream
  voice_stream = null
  if (session) session.close()
}

/** 展示文本同步：用户手动编辑过就不再自动覆盖 */
function sync_display_text(): void {
  if (manual_edited) return
  display_text.value = recognized_text.value + partial_text.value
}

/** 用户手动编辑识别文本：停止后续自动覆盖 */
function on_manual_edit(): void {
  manual_edited = true
}

/** 异常中断本轮：释放采集与连接，复位录音态（旧轮次回调失效） */
function abort_round(round: number): void {
  if (round !== round_seq) return
  round_seq += 1
  clear_max_duration_timer()
  if (pcm_streamer) {
    const pcm = pcm_streamer
    pcm_streamer = null
    void pcm.stop().catch(() => undefined)
  }
  close_voice_stream()
  stop_pulse_loop()
  stop_waveform_loop()
  start_idle_waveform()
  recording.value = false
  recognizing.value = false
  partial_text.value = ''
  cleanup_audio_input()
}

/** 取消当前录音（卸载 / 异常）：停采集、关连接、清临时文本，旧回调失效 */
function cancel_recording(): void {
  round_seq += 1
  clear_max_duration_timer()
  if (pcm_streamer) {
    const pcm = pcm_streamer
    pcm_streamer = null
    void pcm.stop().catch(() => undefined)
  }
  close_voice_stream()
  stop_waveform_loop()
  stop_pulse_loop()
  recording.value = false
  recognizing.value = false
  partial_text.value = ''
}

async function start_recording() {
  if (recording.value || recognizing.value) return
  if (mode.value === 'machine') {
    ElMessage.warning('机器监听属于 P5 硬件阶段，当前请使用电脑监听')
    return
  }
  // 每轮开始重置上一轮文字与连接，避免串文本
  const round = ++round_seq
  partial_text.value = ''
  recognized_text.value = ''
  display_text.value = ''
  manual_edited = false
  close_voice_stream()
  await stop_pcm_streamer()
  cleanup_audio_input()

  try {
    audio_stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        sampleRate: 16000,
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
      },
    })
  } catch (err) {
    if (round !== round_seq) return
    ElMessage.error('无法访问麦克风：' + (err as Error).message)
    flash_avatar_error()
    return
  }
  if (round !== round_seq) {
    audio_stream?.getTracks().forEach((t) => t.stop())
    audio_stream = null
    return
  }

  const session = createVoiceStream({
    on_partial: (_delta, full) => {
      if (round !== round_seq) return
      partial_text.value = full
      sync_display_text()
    },
    on_final: (text) => {
      if (round !== round_seq) return
      const piece = text.trim()
      if (piece) recognized_text.value = (recognized_text.value + piece).trim()
      partial_text.value = ''
      sync_display_text()
    },
    on_error: (message) => {
      if (round !== round_seq) return
      ElMessage.error('语音识别失败：' + message)
      flash_avatar_error()
      abort_round(round)
    },
    on_remote_close: () => {
      if (round !== round_seq) return
      ElMessage.error('语音识别连接已断开，请重试')
      flash_avatar_error()
      abort_round(round)
    },
  })
  voice_stream = session
  const connected = await session.connect()
  if (round !== round_seq) {
    session.close()
    if (voice_stream === session) voice_stream = null
    return
  }
  if (!connected.ok) {
    session.close()
    if (voice_stream === session) voice_stream = null
    cleanup_audio_input()
    ElMessage.error(connected.error || '无法连接语音服务（请确认 Python 服务已启动）')
    flash_avatar_error()
    return
  }

  // 波形沿用独立 analyser（与 PCM 采集共用同一路 MediaStream）
  audio_context = new AudioContext()
  analyser = audio_context.createAnalyser()
  analyser.fftSize = 256
  const source = audio_context.createMediaStreamSource(audio_stream)
  source.connect(analyser)

  try {
    const streamer = await create_pcm_streamer(audio_stream, (frame) => {
      if (round !== round_seq) return
      if (voice_stream === session) session.send_frame(frame)
    })
    if (round !== round_seq) {
      await streamer.stop().catch(() => undefined)
      return
    }
    pcm_streamer = streamer
  } catch (err) {
    session.close()
    if (voice_stream === session) voice_stream = null
    cleanup_audio_input()
    ElMessage.error('流式采集初始化失败：' + (err as Error).message)
    flash_avatar_error()
    return
  }

  recording.value = true
  stop_waveform_loop()
  start_active_waveform()
  start_pulse_loop()

  // 录音 60 秒上限：到点自动停止并提示
  clear_max_duration_timer()
  max_duration_timer = setTimeout(() => {
    if (recording.value) {
      ElMessage.warning('录音已达 60 秒上限，已自动停止上传')
      void stop_recording()
    }
  }, MAX_RECORDING_MS)
}

async function stop_recording(): Promise<void> {
  if (!recording.value) return
  const round = round_seq
  clear_max_duration_timer()
  recording.value = false
  recognizing.value = true
  stop_pulse_loop()
  stop_waveform_loop()
  start_idle_waveform()

  // 先停 PCM 采集，再释放麦克风与波形上下文
  await stop_pcm_streamer()
  cleanup_audio_input()

  const session = voice_stream
  voice_stream = null
  const result = session ? await session.finish(STREAM_FINISH_TIMEOUT_MS) : 'closed'
  if (round !== round_seq) return

  // 超时 / 断线时把当前句 partial 落地，避免内容丢失
  if (result !== 'final' && partial_text.value) {
    recognized_text.value = (recognized_text.value + partial_text.value).trim()
    partial_text.value = ''
  }
  sync_display_text()
  recognizing.value = false
}



/* 播报链路已下沉到 stores/tts.ts：Agent 主动播报由 AppLayout 单点订阅，
   本页只负责「朗读这段」，与全局播报共用同一条合成/播放实现。 */

/** 手动朗读框里的文本：不依赖 tts_request，可用来先听一遍再提交 */
async function speak_current_text(): Promise<void> {
  const text = display_text.value.trim()
  if (!text) {
    ElMessage.warning('没有可朗读的文本')
    return
  }
  const ok = await tts_store.speak(text)
  // 失败提示由 store 统一弹出（不静默），这里只让形象进入异常表情
  if (!ok) flash_avatar_error()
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
async function submit_task(): Promise<number | null> {
  const content = display_text.value.trim()
  if (!content) {
    ElMessage.warning('文本为空，请先说话或手动输入')
    return null
  }
  if (!selected_agent_id.value) {
    ElMessage.warning('请先选择要执行的 Agent')
    return null
  }
  submitting_task.value = true
  try {
    if (!submit_workspace.value) {
      const detail = await getAgent(selected_agent_id.value)
      submit_workspace.value = detail.workspace_path || ''
    }
    if (!submit_workspace.value) {
      ElMessage.error('该 Agent 没有配置工作区，请先到「智能体管理」里设置')
      return null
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
    return created.task_id
  } catch {
    // 409（Agent 并发上限）等由 request.ts 统一提示，不再重复弹窗
    flash_avatar_error()
    return null
  } finally {
    submitting_task.value = false
  }
}

function handle_tts_toggle(value: string | number | boolean) {
  // 开关与音量都写进全局 store：立即生效、立即回写 user_settings
  tts_store.set_enabled(Boolean(value))
}

function handle_tts_volume_change(value: number | number[]) {
  const v = Array.isArray(value) ? (value[0] ?? 60) : value
  tts_store.set_volume(v)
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

/** 按压说话提示文案（按住 / 录音中 / 收尾中） */
const capture_hint = computed(() => {
  if (recording.value) return '正在聆听并实时识别…'
  if (recognizing.value) return '正在完成识别…'
  return '按住说话，识别结果实时显示'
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
/** 指令队列轮询间隔：1.5 秒 */
const WAKE_POLL_MS = 1500
/** 前端 presence 心跳间隔（服务端 TTL 12 秒，5 秒一跳足够稳健） */
const WAKE_PRESENCE_MS = 5000
/** 收音遥测拉取间隔（毫秒）：1s 一次保证开始/结束状态及时上屏 */
const WAKE_CAPTURE_POLL_MS = 1000
/** 收音倒计时本地平滑刷新节拍（毫秒） */
const WAKE_TICK_MS = 200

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
/** presence 心跳定时器与在途标记 */
let wake_presence_timer: ReturnType<typeof setInterval> | null = null
let wake_presence_sending = false
/** 本页正在处理的 request_id（防轮询重叠重复认领） */
const inflight_wake_ids = new Set<string>()
/** 链路诊断与唤醒模式 */
const wake_health = ref<WakeHealth | null>(null)
const wake_health_loading = ref(false)
const wake_mode = ref<'asr_fallback' | 'local_kws' | 'disabled'>('asr_fallback')
const wake_mode_changing = ref(false)

/* ------------------- 唤醒收音动画与倒计时（实时遥测驱动） ------------------- */

/** 最近一次收到 capture 遥测的本地时间戳（ms），用于两次拉取之间平滑推算 */
const capture_received_at_ms = ref(0)
/** 本地时钟心跳：驱动进度条与剩余秒数平滑走动 */
const capture_tick_ms = ref(Date.now())
let wake_capture_timer: ReturnType<typeof setInterval> | null = null
let wake_capture_last_poll = 0

interface CaptureView {
  active: boolean
  stage: string
  maxS: number
  silenceS: number
  elapsedS: number
  remainingS: number
  progressPct: number
  silenceLeftS: number | null
  startedClock: string
  partialText: string
  inSpeech: boolean
  statusText: string
  subText: string
}

const capture_view = computed<CaptureView>(() => {
  const cap: WakeCaptureTelemetry = wake_health.value?.capture || wake_health.value?.daemon?.capture || { active: false }
  const maxS = Math.max(1, Number(cap.max_s || wake_health.value?.config?.utterance_max_s || 12))
  const silenceS = Math.max(0.2, Number(cap.silence_s || wake_health.value?.config?.utterance_silence_s || 0.9))
  const keywords = (wake_health.value?.config?.keywords || []).join(' / ') || '你好沃博特'
  const stage = String(cap.stage || wake_health.value?.daemon?.stage || 'passive_listening')

  if (!cap.active || !cap.started_at) {
    return {
      active: false,
      stage: 'passive_listening',
      maxS,
      silenceS,
      elapsedS: 0,
      remainingS: maxS,
      progressPct: 0,
      silenceLeftS: null,
      startedClock: '',
      partialText: '',
      inSpeech: false,
      statusText: `待唤醒 · 说「${keywords}」后自动开始录音`,
      subText: `单轮最长 ${Math.round(maxS)} 秒 · 说完停顿约 ${silenceS} 秒自动结束`,
    }
  }

  // 在两次 1s 拉取之间按本地时钟平滑推算已录秒数
  const driftS = capture_received_at_ms.value > 0 ? Math.max(0, (capture_tick_ms.value - capture_received_at_ms.value) / 1000) : 0
  const baseElapsed = Number(cap.elapsed_s ?? Math.max(0, capture_tick_ms.value / 1000 - Number(cap.started_at)))
  const elapsedS = Math.min(maxS, Math.max(0, baseElapsed + driftS))
  const remainingS = Math.max(0, maxS - elapsedS)
  const partialTxt = String(cap.partial_text || '')
  let silenceLeftS: number | null = null
  if (partialTxt && cap.silence_remaining_s !== null && cap.silence_remaining_s !== undefined) {
    silenceLeftS = Math.max(0, Number(cap.silence_remaining_s) - driftS)
  }
  const startedDate = new Date(Number(cap.started_at) * 1000)
  const startedClock = startedDate.toLocaleTimeString('zh-CN', { hour12: false })
  const inSpeech = Boolean(cap.in_speech) || (partialTxt.length > 0 && (silenceLeftS === null || silenceLeftS > silenceS - 0.5))

  let statusText = '已唤醒 · 正在收音（请直接说出指令）'
  if (partialTxt) statusText = inSpeech ? '正在收音 · 正在识别指令' : '正在收音 · 听到停顿，准备收口'

  let subText = `已录 ${elapsedS.toFixed(1)} 秒，最长还可录 ${remainingS.toFixed(1)} 秒`
  if (silenceLeftS !== null) {
    subText = `停顿 ${silenceLeftS.toFixed(1)} 秒后自动提交（最长还剩 ${remainingS.toFixed(1)} 秒）`
  }

  return {
    active: true,
    stage,
    maxS,
    silenceS,
    elapsedS,
    remainingS,
    progressPct: Math.min(100, (elapsedS / maxS) * 100),
    silenceLeftS,
    startedClock,
    partialText: partialTxt,
    inSpeech,
    statusText,
    subText,
  }
})

function start_wake_capture_loop(): void {
  stop_wake_capture_loop()
  capture_tick_ms.value = Date.now()
  wake_capture_last_poll = 0
  wake_capture_timer = setInterval(() => {
    capture_tick_ms.value = Date.now()
    const now = capture_tick_ms.value
    if (now - wake_capture_last_poll >= WAKE_CAPTURE_POLL_MS) {
      wake_capture_last_poll = now
      void refresh_wake_health().then(() => {
        capture_received_at_ms.value = Date.now()
      })
    }
  }, WAKE_TICK_MS)
}

function stop_wake_capture_loop(): void {
  if (wake_capture_timer !== null) {
    clearInterval(wake_capture_timer)
    wake_capture_timer = null
  }
}
/** 前端目前能看到的麦克风占用说明（诊断卡片） */
const mic_diag_label = computed(() => {
  if (recording.value) return '按压说话占用中'
  if (recognizing.value) return '语音识别收尾中'
  return '页面麦克风空闲（守护独立采集）'
})

/** 唤醒块的状态提示：只在真实开关状态与真实最近指令上做判断 */
const wake_hint = computed(() => {
  if (!wake_listen.value) {
    return '页面在线但未勾选唤醒消费：守护听到的唤醒指令将交由 Java 直接建任务兜底。'
  }
  if (recording.value || recognizing.value) {
    return '正在按压说话，页面消费暂停并通知守护改走 Java 兜底（避免两路同时识别）。'
  }
  if (last_wake.value) {
    const at = new Date(last_wake.value.at * 1000).toLocaleTimeString()
    return `唤醒监听中 · 最近一条指令（${at}）：${last_wake.value.text}`
  }
  return '唤醒监听中：本页在线可见时指令投递到本页认领处理，离开/隐藏页面自动转 Java 兜底。'
})

function load_wake_prefs(): void {
  try {
    const stored = localStorage.getItem(WAKE_LISTEN_KEY)
    // 首次进入页面默认开启轮询；用户显式关闭后尊重旧值。
    wake_listen.value = stored === null ? true : stored === '1'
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

function current_wake_presence(): WakePresencePayload {
  return {
    listening: wake_listen.value,
    visible: typeof document === 'undefined' ? true : document.visibilityState === 'visible',
    voice_page_open: true,
    wake_autosubmit: wake_autosubmit.value,
    busy: recording.value || recognizing.value,
    active_agent_id: selected_agent_id.value || null,
    workspace_path: submit_workspace.value || null,
  }
}

async function send_wake_presence(extra: Partial<WakePresencePayload> = {}): Promise<void> {
  if (wake_presence_sending) return
  wake_presence_sending = true
  try {
    await reportWakePresence({ ...current_wake_presence(), ...extra })
  } catch {
    // Python 服务暂不可达：守护不在线时也无需投递，心跳下一拍继续重试
  } finally {
    wake_presence_sending = false
  }
}

function start_wake_presence_loop(): void {
  if (wake_presence_timer !== null) clearInterval(wake_presence_timer)
  void send_wake_presence()
  void refresh_wake_health()
  wake_presence_timer = setInterval(() => {
    void send_wake_presence()
    void refresh_wake_health()
  }, WAKE_PRESENCE_MS)
}

function stop_wake_presence_loop(): void {
  if (wake_presence_timer !== null) {
    clearInterval(wake_presence_timer)
    wake_presence_timer = null
  }
}

function apply_wake_text(text: string): void {
  manual_edited = false
  partial_text.value = ''
  recognized_text.value = text
  display_text.value = text
}

async function poll_wake(): Promise<void> {
  if (!wake_listen.value) return
  // C3：页面不可见时不动
  const pageVisible = typeof document === 'undefined' || document.visibilityState === 'visible'
  if (!shouldConsumeWakeOnPage({
    listening: wake_listen.value,
    voicePageOpen: true,
    visible: pageVisible,
    busy: recording.value || recognizing.value,
  })) return
  // C5：按压说话 / 识别中一律暂停，避免浏览器麦克风与守护进程两路同时识别
  if (recording.value || recognizing.value) return
  if (wake_polling) return
  wake_polling = true
  try {
    // 1) 兼容旧通道（无页面/回退链路 publish_utterance 写的 last 记录）
    const utterance = await fetchWakeUtterance(wake_since)
    if (utterance) {
      wake_since = utterance.at
      if (utterance.at >= wake_session_started_at) {
        const legacyText = (utterance.text ?? '').trim()
        if (legacyText && !recording.value && !recognizing.value) {
          last_wake.value = utterance
          apply_wake_text(legacyText)
          ElMessage.info(`语音唤醒：「${legacyText}」`)
          if (wake_autosubmit.value) await submit_task()
        }
      }
    }

    // 2) 新共享队列：页面在线且就绪时守护只写队列，前端原子 claim 与 Java 兜底互斥
    const pending = await fetchWakePending()
    for (const item of (pending.items || []).slice(0, 3)) {
      if (item.state !== 'pending') continue
      if (inflight_wake_ids.has(item.request_id)) continue
      if (recording.value || recognizing.value) break
      inflight_wake_ids.add(item.request_id)
      try {
        const claim = await claimWakeItem(item.request_id)
        if (!claim.claimed) continue
        const text = (item.text || '').trim()
        if (!text) {
          await ackWakeItem({ request_id: item.request_id, ok: false })
          continue
        }
        apply_wake_text(text)
        last_wake.value = { text, matched: item.matched || 'wake', at: Math.round(item.at || Date.now() / 1000) }
        ElMessage.info(`语音唤醒：「${text}」`)
        const taskId = wake_autosubmit.value ? await submit_task() : null
        // 建单失败传 ok=false：立即释放给守护触发 Java 兜底，绝不把指令卡死在页面上
        await ackWakeItem({
          request_id: item.request_id,
          ...buildWakeAckPlan(wake_autosubmit.value, taskId),
        })
      } catch {
        await ackWakeItem({ request_id: item.request_id, ok: false }).catch(() => undefined)
      } finally {
        inflight_wake_ids.delete(item.request_id)
      }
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
  // 显式开关同步守护常听 Redis 开关（避免开关显示开、守护却关着）
  void send_wake_presence({ wake_enabled: wake_listen.value })
  void refresh_wake_health()
}

function handle_wake_autosubmit_change(value: string | number | boolean): void {
  wake_autosubmit.value = Boolean(value)
  persist_wake_prefs()
  void send_wake_presence()
}

async function refresh_wake_health(): Promise<void> {
  if (wake_health_loading.value) return
  wake_health_loading.value = true
  try {
    const h = await fetchWakeHealth()
    wake_health.value = h
    capture_received_at_ms.value = Date.now()
    const m = h.config?.wake_mode
    if (m === 'local_kws' || m === 'asr_fallback' || m === 'disabled') wake_mode.value = m
  } catch {
    // 诊断拉取失败保留上次数据，不伪造「正常」
  } finally {
    wake_health_loading.value = false
  }
}

async function handle_wake_mode_change(value: string): Promise<void> {
  if (value !== 'asr_fallback' && value !== 'local_kws' && value !== 'disabled') return
  wake_mode_changing.value = true
  try {
    const res = await setWakeMode(value)
    wake_mode.value = value
    ElMessage.success(`唤醒模式已切换为 ${res.mode}（守护 2 秒内生效）`)
  } catch {
    ElMessage.warning('切换唤醒模式失败：请确认 Python 服务可用')
    void refresh_wake_health()
  } finally {
    wake_mode_changing.value = false
  }
}

/** 页面可见性变化：立即同步 presence（隐藏时立刻让守护转 Java 兜底），可见时补拉 */
function on_visibility_change(): void {
  void send_wake_presence()
  if (!wake_listen.value) return
  if (document.visibilityState !== 'visible') return
  void poll_wake()
}

/* ------------------------------- 生命周期 ------------------------------- */

onMounted(async () => {
  // tts_request 的订阅在 AppLayout（全局唯一），本页不再订阅，避免双播
  wsClient.on<AgentStatusEventData>('agent_status', handle_agent_status)
  wsClient.on<TaskProgressEventData>('task_progress', handle_task_progress)
  wsClient.on<NotificationEventData>('notification', handle_notification)
  wsClient.onStateChange(on_ws_state_change)
  ws_state.value = wsClient.currentState
  // 播报开关/音量以 user_settings 为准（store 幂等初始化）
  await tts_store.init()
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
  start_wake_presence_loop()
  start_wake_capture_loop()
  if (wake_listen.value) start_wake_poll()
})

onBeforeUnmount(() => {
  document.removeEventListener('visibilitychange', on_visibility_change)
  stop_wake_poll()
  stop_wake_presence_loop()
  stop_wake_capture_loop()
  // 离开 /voice：立刻告知守护前端不再在线消费，后续唤醒直接走 Java 兜底
  void reportWakePresence({
    listening: false,
    visible: false,
    voice_page_open: false,
    wake_autosubmit: false,
  }).catch(() => undefined)
  wsClient.off<AgentStatusEventData>('agent_status', handle_agent_status)
  wsClient.off<TaskProgressEventData>('task_progress', handle_task_progress)
  wsClient.off<NotificationEventData>('notification', handle_notification)
  cancel_recording()
  stop_waveform_loop()
  stop_pulse_loop()
  clear_max_duration_timer()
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
        <p class="voice__hint">{{ capture_hint }}</p>
      </section>

      <!-- 识别与播报设置 -->
      <section class="verbot-card voice__panel">
        <h3 class="voice__section-title">识别文本</h3>
        <el-input
          v-model="display_text"
          type="textarea"
          :rows="5"
          placeholder="识别结果将实时显示在此处，可直接修改错别字"
          @input="on_manual_edit"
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
          <SwitchHost :model-value="tts_enabled" @update:model-value="handle_tts_toggle" />
        </div>
        <div class="voice__setting-row">
          <span>播报音量</span>
          <el-slider
            :model-value="tts_volume"
            :min="0"
            :max="100"
            class="voice__slider"
            @update:model-value="handle_tts_volume_change"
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
          <SwitchHost :model-value="wake_listen" @update:model-value="handle_wake_listen_change" />
        </div>
        <div class="voice__setting-row">
          <span>唤醒后自动提交</span>
          <SwitchHost
            :model-value="wake_autosubmit"
            :disabled="!wake_listen"
            @update:model-value="handle_wake_autosubmit_change"
          />
        </div>
        <p class="voice__hint">{{ wake_hint }}</p>

        <!-- 唤醒收音可视化：什么时候开始录制、录了多久、还剩多久一目了然 -->
        <div
          class="voice-wake-capture"
          :class="{
            'voice-wake-capture--active': capture_view.active,
            'voice-wake-capture--speaking': capture_view.active && capture_view.inSpeech,
          }"
          :data-stage="capture_view.stage"
        >
          <div class="voice-wake-capture__head">
            <span class="voice-wake-capture__status">
              <span class="voice-wake-capture__dot" />
              {{ capture_view.statusText }}
            </span>
            <span class="voice-wake-capture__timer">
              <template v-if="capture_view.active">
                {{ capture_view.elapsedS.toFixed(1) }}s / {{ Math.round(capture_view.maxS) }}s
              </template>
              <template v-else>最长 {{ Math.round(capture_view.maxS) }}s</template>
            </span>
          </div>

          <template v-if="capture_view.active">
            <div class="voice-wake-capture__body">
              <div class="voice-wake-capture__eq" aria-hidden="true">
                <span v-for="i in 9" :key="i" :style="{ animationDelay: `${(i % 5) * 0.11}s` }" />
              </div>
              <div class="voice-wake-capture__meta">
                <span>开始录制：{{ capture_view.startedClock }}</span>
                <span>剩余 {{ capture_view.remainingS.toFixed(1) }}s</span>
              </div>
            </div>
            <div class="voice-wake-capture__track">
              <div
                class="voice-wake-capture__bar"
                :style="{ width: `${capture_view.progressPct}%` }"
              />
            </div>
            <p class="voice-wake-capture__sub">{{ capture_view.subText }}</p>
            <p v-if="capture_view.partialText" class="voice-wake-capture__text">
              {{ capture_view.partialText }}
            </p>
            <p v-else class="voice-wake-capture__sub">唤醒已确认，麦克风正在采集你的指令……</p>
          </template>

          <p v-else class="voice-wake-capture__sub">{{ capture_view.subText }}（停顿 {{ capture_view.silenceS }}s 收口）</p>
        </div>

        <div class="voice__setting-row">
          <span>唤醒引擎</span>
          <el-select
            :model-value="wake_mode"
            size="small"
            style="width: 210px"
            :loading="wake_mode_changing"
            @change="handle_wake_mode_change"
          >
            <el-option label="本地 KWS（离线·低功耗）" value="local_kws" />
            <el-option label="ASR 关键词（兼容回退）" value="asr_fallback" />
            <el-option label="关闭唤醒（不监听）" value="disabled" />
          </el-select>
        </div>

        <div class="voice__wake-diag">
          <div class="voice__wake-diag-head">
            <span class="voice__hint">链路诊断</span>
            <el-button size="small" text :loading="wake_health_loading" @click="refresh_wake_health">
              刷新状态
            </el-button>
          </div>
          <template v-if="wake_health">
            <p class="voice__hint">
              守护：{{ wake_health.daemon?.state_label || wake_health.state }} · 阶段
              {{ wake_health.daemon?.stage || 'passive_listening' }} · VAD {{ wake_health.config?.require_vad ? '开' : '关' }} ·
              关键词 {{ (wake_health.config?.keywords || []).join(' / ') || '你好沃博特' }}
            </p>
            <p class="voice__hint">麦克风：{{ mic_diag_label }} · 待认领队列 {{ wake_health.queue_pending }} 条</p>
            <p class="voice__hint">
              指标：KWS {{ wake_health.metrics?.kws_detected ?? 0 }} · ASR兜底 {{ wake_health.metrics?.asr_fallback_used ?? 0 }} ·
              VAD起 {{ wake_health.metrics?.vad_started ?? 0 }} · 漏唤醒 {{ wake_health.metrics?.missed_wake ?? 0 }} ·
              回声过滤 {{ wake_health.metrics?.echo_filtered ?? 0 }}
            </p>
          </template>
          <p v-else class="voice__hint">尚未获取到守护诊断信息（Python 服务可能未启动）。</p>
        </div>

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

.voice__wake-diag {
  margin-top: var(--sp-3);
  padding: var(--sp-2) var(--sp-3);
  border: 1px solid var(--border-color, rgba(0, 0, 0, 0.08));
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.voice__wake-diag-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.voice-wake-capture {
  margin: var(--sp-2) 0 var(--sp-3);
  padding: var(--sp-3);
  border-radius: var(--radius-md, 10px);
  border: 1px solid var(--border-color, rgba(0, 0, 0, 0.08));
  background: var(--surface-2, rgba(0, 0, 0, 0.03));
  display: flex;
  flex-direction: column;
  gap: 8px;
  transition:
    border-color 0.25s ease,
    background 0.25s ease,
    box-shadow 0.25s ease;
}

.voice-wake-capture--active {
  border-color: color-mix(in srgb, var(--st-error, #e5484d) 55%, transparent);
  background: color-mix(in srgb, var(--st-error, #e5484d) 7%, transparent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--st-error, #e5484d) 12%, transparent);
}

.voice-wake-capture__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.voice-wake-capture__status {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: var(--fs-sm, 13px);
  font-weight: 600;
  color: var(--text-1);
}

.voice-wake-capture__dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--st-idle, #9ca3af);
  flex-shrink: 0;
}

.voice-wake-capture--active .voice-wake-capture__dot {
  background: var(--st-error, #e5484d);
  animation: wake-rec-dot 1.2s ease-in-out infinite;
}

.voice-wake-capture__timer {
  font-variant-numeric: tabular-nums;
  font-size: var(--fs-xs, 12px);
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  background: color-mix(in srgb, var(--st-idle, #9ca3af) 14%, transparent);
  color: var(--text-2);
}

.voice-wake-capture--active .voice-wake-capture__timer {
  background: color-mix(in srgb, var(--st-error, #e5484d) 16%, transparent);
  color: var(--st-error, #e5484d);
}

.voice-wake-capture__body {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.voice-wake-capture__eq {
  display: flex;
  align-items: center;
  gap: 3px;
  height: 28px;
}

.voice-wake-capture__eq span {
  width: 4px;
  height: 8px;
  border-radius: 2px;
  background: color-mix(in srgb, var(--st-error, #e5484d) 55%, transparent);
  animation: wake-eq-calm 1.8s ease-in-out infinite;
}

.voice-wake-capture--speaking .voice-wake-capture__eq span {
  background: var(--st-error, #e5484d);
  animation: wake-eq-live 0.72s ease-in-out infinite;
}

.voice-wake-capture__meta {
  flex: 1;
  display: flex;
  justify-content: space-between;
  font-size: var(--fs-xs, 12px);
  color: var(--text-2);
  font-variant-numeric: tabular-nums;
}

.voice-wake-capture__track {
  height: 6px;
  width: 100%;
  border-radius: 3px;
  background: color-mix(in srgb, var(--st-error, #e5484d) 14%, transparent);
  overflow: hidden;
}

.voice-wake-capture__bar {
  height: 100%;
  border-radius: 3px;
  background: var(--st-error, #e5484d);
  transition: width 0.2s linear;
}

.voice-wake-capture__sub {
  margin: 0;
  font-size: var(--fs-xs, 12px);
  color: var(--text-2);
}

.voice-wake-capture__text {
  margin: 0;
  padding: 6px 8px;
  border-radius: 6px;
  background: color-mix(in srgb, var(--accent, #4f46e5) 10%, transparent);
  color: var(--text-1);
  font-size: var(--fs-sm, 13px);
  font-weight: 600;
  word-break: break-all;
}

@keyframes wake-rec-dot {
  0%,
  100% {
    opacity: 1;
    box-shadow: 0 0 0 0 color-mix(in srgb, var(--st-error, #e5484d) 45%, transparent);
  }
  50% {
    opacity: 0.55;
    box-shadow: 0 0 0 6px color-mix(in srgb, var(--st-error, #e5484d) 0%, transparent);
  }
}

@keyframes wake-eq-calm {
  0%,
  100% {
    height: 6px;
  }
  50% {
    height: 13px;
  }
}

@keyframes wake-eq-live {
  0%,
  100% {
    height: 7px;
  }
  50% {
    height: 26px;
  }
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
