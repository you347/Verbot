<script setup lang="ts">
/**
 * 本文件用途：桌面语音助手页（按键说话、实时波形、识别文本、播报开关、模式切换）。
 * 依据契约：
 *   - scaffold_spec.md §9 Voice（机器监听为 P5）与 §8（ASR/TTS 走 DashScope）
 *   - contracts/ws/events.md §5.6（tts_request 播报请求）
 *   - scaffold_spec.md §1（拓扑铁律：Vue → Java(:8080) → Python(:8000)）
 * 主要责任：
 *   1. push-to-talk 按住说话：MediaRecorder 录音 → base64 → 调 voice API（Java 转发）；
 *   2. Web Audio API AnalyserNode 实时驱动 24 根条形频谱（灵动效果）；
 *   3. 订阅 tts_request 事件，调 TTS 合成并播放，失败时用浏览器原生 SpeechSynthesis 兜底；
 *   4. 播报开关与音量与个人中心设置同源；
 *   5. 「电脑监听 / 机器监听」模式切换（机器监听 P5 启用，当前禁用）。
 * 阶段说明（诚实标注）：
 *   Java 端 voice 转发接口 P1 阶段尚未补齐，调用会失败；UI 在失败时优雅降级，
 *   提示「链路对接中」，不伪造识别结果（scaffold_spec.md §11）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { wsClient, type WsConnectionState, type TtsRequestEventData } from '@/ws/client'
import { useAuthStore } from '@/stores/auth'
import { recognizeSpeech, synthesizeSpeech } from '@/api/voice'

const auth = useAuthStore()

/* ------------------------------- state ------------------------------- */

/** 监听模式：电脑监听（P0-P4）/ 机器监听（P5 硬件） */
const mode = ref<'computer' | 'machine'>('computer')
/** 录音中（MediaRecorder 真实采集） */
const recording = ref(false)
/** ASR 调用中（录音已结束、识别未返回） */
const recognizing = ref(false)
/** 识别文本（ASR 回填的真实结果） */
const recognized_text = ref('')
/** 打字机效果展示文本（逐字渲染） */
const display_text = ref('')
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

/* ------------------------------- 音频上下文 ------------------------------- */

let mediaRecorder: MediaRecorder | null = null
let audio_stream: MediaStream | null = null
let audio_context: AudioContext | null = null
let analyser: AnalyserNode | null = null
let waveform_animation_id: number | null = null
let pulse_animation_id: number | null = null
let recorded_chunks: Blob[] = []
const audio_player = ref<HTMLAudioElement | null>(null)

/* ------------------------------- 工具函数 ------------------------------- */

function encode_base64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => {
      const result = reader.result as string
      // data:audio/webm;base64,xxxx → 取 base64 部分
      const base64 = result.includes(',') ? result.split(',')[1] : result
      resolve(base64)
    }
    reader.onerror = reject
    reader.readAsDataURL(blob)
  })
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
    waveform_animation_id = requestAnimationFrame(tick)
  }
  tick()
}

function start_idle_waveform() {
  const tick = () => {
    const t = Date.now() / 1000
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
        sampleRate: 16000,
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
      },
    })
  } catch (err) {
    ElMessage.error('无法访问麦克风：' + (err as Error).message)
    return
  }

  audio_context = new AudioContext()
  analyser = audio_context.createAnalyser()
  analyser.fftSize = 256
  const source = audio_context.createMediaStreamSource(audio_stream)
  source.connect(analyser)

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
}

function stop_recording(): Promise<void> {
  return new Promise((resolve) => {
    if (!mediaRecorder || mediaRecorder.state === 'inactive') {
      recording.value = false
      stop_pulse_loop()
      stop_waveform_loop()
      start_idle_waveform()
      resolve()
      return
    }
    mediaRecorder.onstop = async () => {
      recording.value = false
      stop_pulse_loop()
      stop_waveform_loop()
      start_idle_waveform()
      cleanup_audio_input()

      if (recorded_chunks.length === 0) {
        resolve()
        return
      }
      const blob = new Blob(recorded_chunks, { type: mediaRecorder?.mimeType || 'audio/webm' })
      await send_asr(blob)
      resolve()
    }
    mediaRecorder.stop()
  })
}

async function send_asr(blob: Blob) {
  recognizing.value = true
  display_text.value = ''
  try {
    const base64 = await encode_base64(blob)
    const fmt = blob.type.includes('webm') ? 'opus' : 'pcm'
    const response = await recognizeSpeech({
      audio_base64: base64,
      audio_format: fmt,
      sample_rate: 16000,
    })
    recognized_text.value = response.text
    typewriter_text(response.text)
  } catch (err) {
    recognized_text.value = ''
    ElMessage.warning('语音识别链路对接中（Java 转发接口待补）')
    // 不打印 err 详情，避免泄露可能的内部错误
    void err
  } finally {
    recognizing.value = false
  }
}

function typewriter_text(text: string) {
  display_text.value = ''
  let i = 0
  const tick = () => {
    if (i >= text.length) return
    display_text.value += text[i]
    i++
    setTimeout(tick, 30)
  }
  tick()
}

async function handle_tts_request(data: TtsRequestEventData) {
  last_tts.value = data
  if (!tts_enabled.value) return

  tts_playing.value = true
  try {
    const response = await synthesizeSpeech({
      text: data.text,
      session_id: data.session_id,
    })
    await play_audio(response.audio_base64, response.audio_format)
  } catch {
    // 兜底：浏览器原生 SpeechSynthesis（P1 临时方案，标注非真实 TTS）
    if ('speechSynthesis' in window) {
      const utter = new SpeechSynthesisUtterance(data.text)
      utter.lang = 'zh-CN'
      utter.volume = tts_volume.value / 100
      window.speechSynthesis.speak(utter)
    } else {
      ElMessage.warning('播报链路对接中（TTS 服务未就绪）')
    }
  } finally {
    tts_playing.value = false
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

const ws_state_text = computed(() => {
  switch (ws_state.value) {
    case 'open': return '在线'
    case 'connecting': return '连接中'
    case 'reconnecting': return '重连中'
    case 'closed': return '离线'
    default: return '空闲'
  }
})

const ws_state_color = computed(() => {
  switch (ws_state.value) {
    case 'open': return '#22c55e'
    case 'connecting':
    case 'reconnecting': return '#f59e0b'
    case 'closed': return '#94a3b8'
    default: return '#64748b'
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

/* ------------------------------- 生命周期 ------------------------------- */

onMounted(async () => {
  wsClient.on<TtsRequestEventData>('tts_request', handle_tts_request)
  wsClient.onStateChange(on_ws_state_change)
  ws_state.value = wsClient.currentState
  await auth.fetchSettings().catch(() => undefined)
  tts_enabled.value = auth.settings?.tts_enabled ?? true
  tts_volume.value = auth.settings?.tts_volume ?? 60
  start_idle_waveform()
})

onBeforeUnmount(() => {
  wsClient.off<TtsRequestEventData>('tts_request', handle_tts_request)
  stop_waveform_loop()
  stop_pulse_loop()
  if (recording.value) {
    stop_recording()
  }
  cleanup_audio_input()
})

watch(() => wsClient.currentState, (s) => { ws_state.value = s })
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
          按住说话 → 实时频谱 → 流式 ASR → 下达指令；Agent 状态变化时按设置播报
        </p>
      </div>
    </div>

    <div class="voice__body">
      <!-- 采集区 -->
      <section class="verbot-card voice__capture">
        <h3 class="voice__section-title">语音输入</h3>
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
          {{ recording ? '正在采集音频…松开按钮后调用 ASR' : recognizing ? '识别中，请稍候…' : '按住按钮说话，松开后自动识别' }}
        </p>
      </section>

      <!-- 识别与播报设置 -->
      <section class="verbot-card voice__panel">
        <h3 class="voice__section-title">识别文本</h3>
        <el-input
          v-model="display_text"
          type="textarea"
          :rows="5"
          readonly
          placeholder="识别结果将逐字显示在此处（ASR 链路对接 Java 转发后回填）"
        />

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
          <el-radio-button value="machine">机器监听（P5）</el-radio-button>
        </el-radio-group>

        <div v-if="last_tts" class="voice__last-tts">
          <el-tag size="small" effect="plain">最近播报请求</el-tag>
          <span class="voice__last-tts-text">{{ last_tts.text }}</span>
        </div>
        <p v-else class="voice__hint">尚未收到 tts_request 播报请求。</p>
      </section>
    </div>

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
  gap: 6px;
  margin-left: 12px;
  font-size: 13px;
  font-weight: 500;
  color: var(--state-color, #64748b);
  vertical-align: middle;
}

.voice-state__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--state-color, #64748b);
  box-shadow: 0 0 8px var(--state-color, #64748b);
  animation: voice-state-breathe 2s ease-in-out infinite;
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
  gap: var(--verbot-space-lg);
  align-items: start;
}

.voice__section-title {
  margin: 0 0 var(--verbot-space-md);
  font-size: 15px;
  font-weight: 600;
  display: flex;
  align-items: center;
  gap: 8px;
}

.voice__capture {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--verbot-space-md);
}

.voice__waveform {
  display: flex;
  align-items: center;
  gap: 4px;
  height: 90px;
  width: 100%;
  justify-content: center;
  background: var(--verbot-color-bg);
  border-radius: var(--verbot-radius-md);
  padding: 12px;
  transition: background 0.3s ease;
}

.voice__waveform--active {
  background: linear-gradient(180deg, rgba(239, 68, 68, 0.08), rgba(239, 68, 68, 0.02));
}

.voice__bar {
  width: 6px;
  border-radius: 3px;
  background: #c7ccd8;
  transition: height 60ms linear, background 0.3s ease;
}

.voice__waveform--active .voice__bar {
  background: var(--verbot-color-primary);
}

.voice__talk {
  width: 240px;
  height: 56px;
  font-size: 15px;
  font-weight: 600;
  transition: transform 0.15s ease, box-shadow 0.15s ease;
  user-select: none;
}

.voice__talk--recording {
  background: #ef4444 !important;
  border-color: #ef4444 !important;
}

.voice__talk-icon {
  display: inline-block;
  margin-right: 6px;
  font-size: 14px;
  line-height: 1;
}

.voice__hint {
  margin: 0;
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
  text-align: center;
  min-height: 18px;
}

.voice__setting-row {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-md);
  margin-bottom: var(--verbot-space-sm);
}

.voice__slider {
  flex: 1;
  margin-left: var(--verbot-space-md);
}

/* 播报指示灯 */
.voice__indicator {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #cbd5e1;
  transition: background 0.3s ease;
}

.voice__indicator--playing {
  background: #22c55e;
  box-shadow: 0 0 12px #22c55e;
  animation: voice-indicator-pulse 1.4s ease-in-out infinite;
}

@keyframes voice-indicator-pulse {
  0%, 100% { opacity: 0.5; transform: scale(0.85); }
  50% { opacity: 1; transform: scale(1.1); }
}

.voice__last-tts {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
  margin-top: var(--verbot-space-md);
}

.voice__last-tts-text {
  font-size: 13px;
  word-break: break-all;
}

@media (max-width: 1080px) {
  .voice__body {
    grid-template-columns: 1fr;
  }
}
</style>
