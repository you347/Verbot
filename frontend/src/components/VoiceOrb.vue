<script setup lang="ts">
/**
 * 本文件用途：全局「加速球」语音浮窗（浏览器内浮动组件）。
 * 依据契约：
 *   - ADR D14「桌面语音助手为前端内置功能页，不新增独立前端工程」——故本组件是**页面内浮窗**，
 *     不引入 Electron/Tauri；真·桌面级浮窗（脱离浏览器、系统置顶、全局热键）见
 *     doc/电子规划/p4/待实现-桌面浮窗语音助手.md（需 ADR 决策，P4 候选）；
 *   - ADR D31（音频采集在浏览器侧）、D26（16kHz/单声道/16bit）；
 *   - contracts/openapi/python-voice.yaml（ASR/TTS，JWT 鉴权，直连 :8000）；
 *   - contracts/openapi/java-api.yaml（POST /api/v1/tasks 创建任务）。
 * 主要责任：
 *   1. 可拖拽的浮球，位置与展开态持久化到 localStorage；
 *   2. 按住说话 → ASR → 文本；也可直接输入文字；
 *   3. 「执行」把文本作为任务提交给 Java（默认取首个 Agent 与其工作区）。
 * 边界说明：
 *   - 仅用于**简单操作**（说一句 → 建任务 → 给入口）；完整语音体验仍在 views/Voice.vue；
 *   - 不伪造结果：麦克风/ASR/建任务失败一律给出可见提示，不静默吞错。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import { useAgentStore } from '@/stores/agent'
import { getAgent } from '@/api/agent'
import { createTask } from '@/api/task'
import { recognizeSpeech } from '@/api/voice'
import {
  blob_to_wav_16k_mono,
  encode_base64,
  MAX_RECORDING_MS,
  MAX_UPLOAD_BYTES,
  TARGET_SAMPLE_RATE
} from '@/utils/audio'

const router = useRouter()
const agent_store = useAgentStore()

/** localStorage 键：浮球位置 / 展开态 */
const POS_KEY = 'verbot_voice_orb_pos'
const OPEN_KEY = 'verbot_voice_orb_open'

/** 浮球直径与视口边距（px） */
const ORB_SIZE = 56
const EDGE_GAP = 16

const pos = ref({ left: 0, top: 0 })
const expanded = ref(false)
const recording = ref(false)
const recognizing = ref(false)
const submitting = ref(false)
const text = ref('')
const input_type = ref<'text' | 'voice'>('text')
const error_text = ref('')
const last_task_id = ref<number | null>(null)

/* --------------------------- 位置：持久化与拖拽 --------------------------- */

function clamp(p: { left: number; top: number }): { left: number; top: number } {
  const max_left = Math.max(EDGE_GAP, window.innerWidth - ORB_SIZE - EDGE_GAP)
  const max_top = Math.max(EDGE_GAP, window.innerHeight - ORB_SIZE - EDGE_GAP)
  return {
    left: Math.min(Math.max(EDGE_GAP, p.left), max_left),
    top: Math.min(Math.max(EDGE_GAP, p.top), max_top)
  }
}

function default_pos(): { left: number; top: number } {
  return clamp({
    left: window.innerWidth - ORB_SIZE - 24,
    top: window.innerHeight - ORB_SIZE - 96
  })
}

function load_state(): void {
  try {
    const raw = localStorage.getItem(POS_KEY)
    const parsed = raw ? (JSON.parse(raw) as { left?: number; top?: number }) : null
    pos.value =
      parsed && typeof parsed.left === 'number' && typeof parsed.top === 'number'
        ? clamp({ left: parsed.left, top: parsed.top })
        : default_pos()
  } catch {
    pos.value = default_pos()
  }
  expanded.value = localStorage.getItem(OPEN_KEY) === '1'
}

function save_pos(): void {
  try {
    localStorage.setItem(POS_KEY, JSON.stringify(pos.value))
  } catch {
    /* 隐私模式下 localStorage 可能不可用，忽略即可（位置不持久化不影响功能） */
  }
}

function save_open(): void {
  try {
    localStorage.setItem(OPEN_KEY, expanded.value ? '1' : '0')
  } catch {
    /* 同上 */
  }
}

let drag_origin = { x: 0, y: 0, left: 0, top: 0 }
let drag_moved = false

function on_pointer_down(e: PointerEvent): void {
  if (e.button !== 0) return
  drag_moved = false
  drag_origin = { x: e.clientX, y: e.clientY, left: pos.value.left, top: pos.value.top }
  window.addEventListener('pointermove', on_pointer_move)
  window.addEventListener('pointerup', on_pointer_up)
}

function on_pointer_move(e: PointerEvent): void {
  const dx = e.clientX - drag_origin.x
  const dy = e.clientY - drag_origin.y
  if (!drag_moved && Math.abs(dx) < 4 && Math.abs(dy) < 4) return
  drag_moved = true
  pos.value = clamp({ left: drag_origin.left + dx, top: drag_origin.top + dy })
}

function on_pointer_up(): void {
  window.removeEventListener('pointermove', on_pointer_move)
  window.removeEventListener('pointerup', on_pointer_up)
  if (drag_moved) {
    save_pos()
    return
  }
  // 未移动视为点击：切换展开态
  expanded.value = !expanded.value
  save_open()
}

function on_resize(): void {
  pos.value = clamp(pos.value)
}

/** 浮球在右半屏时面板朝左展开，否则朝右展开（避免溢出视口） */
const panel_on_left = computed(() => pos.value.left + ORB_SIZE / 2 > window.innerWidth / 2)

const orb_style = computed(() => ({ left: `${pos.value.left}px`, top: `${pos.value.top}px` }))

/* ------------------------------- 录音与识别 ------------------------------- */

let media_recorder: MediaRecorder | null = null
let chunks: Blob[] = []
let record_timer: number | null = null

function read_err(err: unknown): string {
  if (err && typeof err === 'object') {
    const e = err as { code?: number; message?: string }
    if (e.message) return e.message
  }
  return err instanceof Error ? err.message : String(err)
}

async function start_record(): Promise<void> {
  if (recording.value || recognizing.value) return
  error_text.value = ''
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
    chunks = []
    const rec = new MediaRecorder(stream)
    rec.ondataavailable = (ev: BlobEvent) => {
      if (ev.data.size > 0) chunks.push(ev.data)
    }
    media_recorder = rec
    rec.start()
    recording.value = true
    input_type.value = 'voice'
    // 时长上限兜底（60s）
    record_timer = window.setTimeout(() => void finish_record(), MAX_RECORDING_MS)
  } catch (e) {
    recording.value = false
    error_text.value = `无法访问麦克风：${read_err(e)}`
  }
}

/** 结束录音并取回音频 Blob（MediaRecorder 的 onstop 是异步的，用 Promise 包一层） */
function stop_recorder(): Promise<Blob | null> {
  return new Promise((resolve) => {
    const rec = media_recorder
    if (!rec) {
      resolve(null)
      return
    }
    rec.onstop = () => {
      rec.stream.getTracks().forEach((t) => t.stop())
      media_recorder = null
      resolve(new Blob(chunks, { type: rec.mimeType || 'audio/webm' }))
    }
    try {
      rec.stop()
    } catch {
      media_recorder = null
      resolve(null)
    }
  })
}

async function finish_record(): Promise<void> {
  if (!recording.value) return
  recording.value = false
  if (record_timer !== null) {
    window.clearTimeout(record_timer)
    record_timer = null
  }
  const blob = await stop_recorder()
  if (!blob || blob.size === 0) {
    error_text.value = '未录到音频，请重试'
    return
  }
  recognizing.value = true
  try {
    const wav = await blob_to_wav_16k_mono(blob)
    if (wav.size > MAX_UPLOAD_BYTES) {
      error_text.value = '录音超过 5MB 上限，请缩短时长'
      return
    }
    const audio_base64 = await encode_base64(wav)
    const res = await recognizeSpeech({
      audio_base64,
      audio_format: 'wav',
      sample_rate: TARGET_SAMPLE_RATE
    })
    if (!res.text || !res.text.trim()) {
      error_text.value = '未识别到内容，请再说一次'
      return
    }
    text.value = res.text.trim()
    input_type.value = 'voice'
  } catch (e) {
    error_text.value = `语音识别失败：${read_err(e)}`
  } finally {
    recognizing.value = false
  }
}

/* -------------------------------- 提交任务 -------------------------------- */

async function handle_submit(): Promise<void> {
  const content = text.value.trim()
  if (!content) {
    ElMessage.warning('请先说话或输入内容')
    return
  }
  submitting.value = true
  error_text.value = ''
  try {
    if (!agent_store.agents.length) {
      await agent_store.fetchAgents()
    }
    const agent = agent_store.agents[0]
    if (!agent) {
      error_text.value = '还没有 Agent，请先到「智能体管理」创建一个'
      return
    }
    // 列表项不含 workspace_path，需取详情（POST /tasks 要求 workspace_path 非空）
    const detail = await getAgent(agent.id)
    const task = await createTask({
      agent_id: agent.id,
      input_text: content,
      input_type: input_type.value,
      command_mode: 'goal',
      workspace_path: detail.workspace_path || ''
    })
    last_task_id.value = task.task_id
    text.value = ''
    ElMessage.success(`已交给「${agent.name}」，任务 #${task.task_id}`)
  } catch (e) {
    error_text.value = `提交失败：${read_err(e)}`
  } finally {
    submitting.value = false
  }
}

function go(path: string): void {
  expanded.value = false
  save_open()
  void router.push(path)
}

function on_keydown(e: KeyboardEvent): void {
  if (e.key === 'Escape' && expanded.value) {
    expanded.value = false
    save_open()
  }
}

onMounted(() => {
  load_state()
  window.addEventListener('resize', on_resize)
  window.addEventListener('keydown', on_keydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', on_resize)
  window.removeEventListener('keydown', on_keydown)
  window.removeEventListener('pointermove', on_pointer_move)
  window.removeEventListener('pointerup', on_pointer_up)
  if (record_timer !== null) window.clearTimeout(record_timer)
  if (media_recorder) {
    try {
      media_recorder.stream.getTracks().forEach((t) => t.stop())
    } catch {
      /* 卸载阶段忽略 */
    }
  }
})
</script>

<template>
  <div class="voice-orb" :style="orb_style">
    <!-- 浮球本体：可拖拽，单击展开/收起 -->
    <button
      class="voice-orb__ball"
      :class="{ 'is-open': expanded, 'is-recording': recording }"
      type="button"
      aria-label="语音助手浮窗"
      title="点击打开语音助手（可拖动）"
      @pointerdown="on_pointer_down"
    >
      <span class="voice-orb__glow" aria-hidden="true" />
      <img class="voice-orb__face" src="/live2d/hutao/portrait.png" alt="" aria-hidden="true" />
      <span class="voice-orb__badge" aria-hidden="true">
        <svg viewBox="0 0 24 24">
          <path
            d="M12 3.5a2.6 2.6 0 0 1 2.6 2.6v5.2a2.6 2.6 0 0 1-5.2 0V6.1A2.6 2.6 0 0 1 12 3.5Zm6.2 7.6a.9.9 0 1 0-1.8 0 4.4 4.4 0 1 1-8.8 0 .9.9 0 1 0-1.8 0 6.2 6.2 0 0 0 5.3 6.1v2.3H9.3a.9.9 0 1 0 0 1.8h5.4a.9.9 0 1 0 0-1.8h-1.8v-2.3a6.2 6.2 0 0 0 5.3-6.1Z"
          />
        </svg>
      </span>
      <span v-if="recording" class="voice-orb__pulse" aria-hidden="true" />
    </button>

    <!-- 展开面板 -->
    <Transition name="orb-panel">
      <section
        v-if="expanded"
        class="voice-orb__panel glass-panel"
        :class="{ 'is-left': panel_on_left }"
        role="dialog"
        aria-label="语音助手快捷操作"
      >
        <header class="voice-orb__head">
          <strong>语音助手</strong>
          <button class="voice-orb__link" type="button" @click="go('/voice')">打开完整页</button>
        </header>

        <p class="voice-orb__hint">
          按住说话，或直接输入；点「执行」把它交给 Agent。
        </p>

        <textarea
          v-model="text"
          class="voice-orb__input"
          rows="3"
          placeholder="说点什么，或在这里输入…"
          :disabled="recognizing || submitting"
        />

        <div class="voice-orb__actions">
          <button
            class="voice-orb__ptt"
            :class="{ 'is-recording': recording }"
            type="button"
            :disabled="recognizing || submitting"
            @pointerdown.prevent="start_record"
            @pointerup.prevent="finish_record"
            @pointerleave="recording && finish_record()"
          >
            {{ recording ? '松开发送…' : recognizing ? '识别中…' : '按住说话' }}
          </button>
          <button
            class="voice-orb__submit"
            type="button"
            :disabled="submitting || recognizing || !text.trim()"
            @click="handle_submit"
          >
            {{ submitting ? '提交中…' : '执行' }}
          </button>
        </div>

        <p v-if="error_text" class="voice-orb__error">{{ error_text }}</p>

        <p v-if="last_task_id !== null" class="voice-orb__ok">
          任务 #{{ last_task_id }} 已创建
          <button class="voice-orb__link" type="button" @click="go('/tasks')">查看任务</button>
        </p>

        <footer class="voice-orb__foot">
          <button class="voice-orb__link" type="button" @click="go('/tasks')">任务中心</button>
          <button class="voice-orb__link" type="button" @click="go('/messages')">消息</button>
          <button class="voice-orb__link" type="button" @click="go('/agents')">智能体</button>
        </footer>
      </section>
    </Transition>
  </div>
</template>

<style scoped>
.voice-orb {
  position: fixed;
  z-index: 2000;
  width: 56px;
  height: 56px;
}

.voice-orb__ball {
  position: relative;
  width: 56px;
  height: 56px;
  border-radius: 50%;
  border: 1px solid var(--border);
  background: var(--surface-elevated);
  box-shadow: var(--shadow-lg);
  display: grid;
  place-items: center;
  cursor: grab;
  padding: 0;
  touch-action: none;
  transition:
    transform var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out),
    box-shadow var(--dur-fast) var(--ease-out);
}
.voice-orb__ball:active {
  cursor: grabbing;
  transform: translateY(1px);
}
.voice-orb__ball:hover,
.voice-orb__ball.is-open {
  border-color: var(--accent);
  transform: scale(1.05);
}
.voice-orb__ball.is-recording {
  border-color: var(--st-error);
}
.voice-orb__ball:focus-visible {
  box-shadow: var(--shadow-lg), 0 0 0 3px color-mix(in srgb, var(--accent) 40%, transparent);
}

.voice-orb__glow {
  position: absolute;
  inset: -6px;
  border-radius: 50%;
  background: radial-gradient(circle, var(--accent-tint), transparent 70%);
  opacity: 0.7;
  pointer-events: none;
}

.voice-orb__face {
  width: 100%;
  height: 100%;
  border-radius: 50%;
  object-fit: cover;
  object-position: 50% 20%;
  display: block;
  pointer-events: none;
  user-select: none;
  -webkit-user-drag: none;
}

/* 右下角的小麦克风徽标：形象是「人」，徽标负责说明她是语音入口 */
.voice-orb__badge {
  position: absolute;
  right: -2px;
  bottom: -2px;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--surface-elevated);
  border: 1px solid var(--border);
  display: grid;
  place-items: center;
  pointer-events: none;
}
.voice-orb__badge svg {
  width: 12px;
  height: 12px;
  fill: var(--accent);
}
.voice-orb__ball.is-recording .voice-orb__badge svg {
  fill: var(--st-error);
}

/* 录音波纹：走 --st-error 的 tint 档，透明度压低，避免抢形象本身 */
.voice-orb__pulse {
  position: absolute;
  inset: -4px;
  border-radius: var(--radius-pill, 999px);
  border: 1px solid color-mix(in srgb, var(--st-error) 38%, transparent);
  background: var(--st-error-tint);
  animation: orb-pulse 1.4s var(--ease-out) infinite;
  pointer-events: none;
}
@keyframes orb-pulse {
  0% {
    transform: scale(0.92);
    opacity: 0.55;
  }
  100% {
    transform: scale(1.3);
    opacity: 0;
  }
}

.voice-orb__panel {
  position: absolute;
  bottom: 68px;
  right: 0;
  width: 304px;
  padding: var(--sp-4);
  display: flex;
  flex-direction: column;
  gap: var(--sp-3);
}
.voice-orb__panel.is-left {
  right: 0;
}
.voice-orb__panel:not(.is-left) {
  right: auto;
  left: 0;
}

.voice-orb__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  color: var(--text);
  font-size: var(--fs-base);
}

.voice-orb__hint {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--text-2);
  line-height: var(--lh-base);
}

.voice-orb__input {
  width: 100%;
  box-sizing: border-box;
  resize: vertical;
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  background: var(--surface-2);
  color: var(--text);
  font-family: inherit;
  font-size: var(--fs-sm);
  line-height: var(--lh-base);
  transition:
    border-color var(--dur-fast) var(--ease-out),
    box-shadow var(--dur-fast) var(--ease-out);
}
.voice-orb__input:focus {
  outline: none;
  border-color: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 40%, transparent);
}

.voice-orb__actions {
  display: flex;
  gap: var(--sp-2);
}

.voice-orb__ptt,
.voice-orb__submit {
  flex: 1;
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border);
  font-size: var(--fs-sm);
  cursor: pointer;
  transition:
    border-color var(--dur-fast) var(--ease-out),
    background var(--dur-fast) var(--ease-out),
    transform var(--dur-fast) var(--ease-out),
    opacity var(--dur-fast) var(--ease-out);
}
.voice-orb__ptt {
  background: var(--surface-2);
  color: var(--text);
  user-select: none;
  touch-action: none;
}
.voice-orb__ptt.is-recording {
  border-color: var(--st-error);
  background: var(--st-error-tint);
  color: var(--st-error);
}
.voice-orb__submit {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--text-inverse);
  font-weight: var(--fw-semibold);
}
.voice-orb__ptt:active:not(:disabled),
.voice-orb__submit:active:not(:disabled) {
  transform: translateY(1px);
}
.voice-orb__ptt:disabled,
.voice-orb__submit:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.voice-orb__error {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--st-error);
  line-height: var(--lh-base);
}

.voice-orb__ok {
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--st-done);
}

.voice-orb__foot {
  display: flex;
  gap: var(--sp-3);
  padding-top: var(--sp-2);
  border-top: 1px solid var(--border);
}

.voice-orb__link {
  background: none;
  border: none;
  padding: 0;
  font-size: var(--fs-xs);
  color: var(--accent-text);
  cursor: pointer;
}
.voice-orb__link:hover {
  text-decoration: underline;
}

.orb-panel-enter-active,
.orb-panel-leave-active {
  transition:
    opacity var(--dur-fast) var(--ease-out),
    transform var(--dur-fast) var(--ease-out);
}
.orb-panel-enter-from,
.orb-panel-leave-to {
  opacity: 0;
  transform: translateY(6px);
}

@media (prefers-reduced-motion: reduce) {
  .voice-orb__pulse {
    animation: none;
    opacity: 0.4;
  }
  .voice-orb__ball,
  .orb-panel-enter-active,
  .orb-panel-leave-active {
    transition: none;
  }
}
</style>
