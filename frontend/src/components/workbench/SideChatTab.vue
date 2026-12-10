<script setup lang="ts">
/**
 * 侧边对话标签：不打断主会话的快速问答。
 *
 * 实现：新开一个真实会话（sendSessionMessage 会自动建任务并执行），
 * 本标签独立轮询该会话消息与任务状态，不写入主会话 store。
 * 说明：该会话会出现在左侧会话列表（真实数据，不隐藏）。
 */
import { computed, onBeforeUnmount, ref } from 'vue'
import { getTask, sendSessionMessage } from '@/api/task'
import { listSessionMessages } from '@/api/session'
import type { ConversationMessage } from '@/api/task'

const props = defineProps<{
  agent_id: number | null
  workspace_path: string
}>()

interface SideMessage {
  role: string
  content: string
  created_at: string
}

function uuid(): string {
  const c = globalThis.crypto
  if (c && typeof c.randomUUID === 'function') return c.randomUUID()
  return `side-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

const session_id = ref(`side-${uuid()}`)
const task_id = ref<number | null>(null)
const messages = ref<SideMessage[]>([])
const input = ref('')
const busy = ref(false)
const error = ref('')
const run_status = ref('')
let timer: ReturnType<typeof setInterval> | null = null
let deadline = 0

const running = computed(() =>
  ['created', 'planning', 'executing', 'retrying', 'waiting_input', 'paused'].includes(
    run_status.value
  )
)

const can_send = computed(
  () => !busy.value && !running.value && input.value.trim().length > 0 && props.agent_id != null
)

function stop_poll(): void {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

function apply_messages(items: ConversationMessage[]): void {
  messages.value = items
    .filter((m) => ['user', 'assistant', 'system'].includes(String(m.role)))
    .map((m) => ({
      role: String(m.role),
      content: String(m.content ?? ''),
      created_at: m.created_at
    }))
}

async function refresh(): Promise<void> {
  if (task_id.value == null) return
  try {
    const [session, task] = await Promise.all([
      listSessionMessages(session_id.value, { limit: 100 }),
      getTask(task_id.value)
    ])
    apply_messages(session.items ?? [])
    run_status.value = String(task.status ?? '')
    if (['done', 'error', 'cancelled', 'failed'].includes(run_status.value)) {
      stop_poll()
    }
  } catch {
    // 轮询失败保持现状，不伪造消息
  }
  if (Date.now() > deadline) {
    stop_poll()
  }
}

function start_poll(): void {
  stop_poll()
  deadline = Date.now() + 120_000
  timer = setInterval(refresh, 1500)
  void refresh()
}

async function send(): Promise<void> {
  const text = input.value.trim()
  if (!text || props.agent_id == null) return
  if (running.value) {
    error.value = '侧边任务仍在执行，请稍候'
    return
  }
  error.value = ''
  input.value = ''
  busy.value = true
  messages.value.push({
    role: 'user',
    content: text,
    created_at: new Date().toISOString()
  })
  try {
    const data = await sendSessionMessage(session_id.value, {
      content: text,
      input_type: 'text',
      agent_id: props.agent_id,
      command_mode: 'goal',
      workspace_path: props.workspace_path || '',
      permission_mode: 'workspace_write',
      attachments: null
    })
    task_id.value = data.task_id
    run_status.value = data.status
    start_poll()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '发送失败'
  } finally {
    busy.value = false
  }
}

onBeforeUnmount(stop_poll)
</script>

<template>
  <div class="sc">
    <div class="sc__bar">
      <span class="sc__title">侧边对话</span>
      <span class="sc__hint">独立会话，不打断主任务</span>
      <span v-if="run_status" class="sc__status" :data-running="running">{{ run_status }}</span>
    </div>

    <div class="sc__stream">
      <p v-if="!messages.length" class="sc__empty">
        问一些不影响主任务的问题；首次发送时会自动创建独立会话。
      </p>
      <div
        v-for="(message, index) in messages"
        :key="`${message.role}-${index}-${message.created_at}`"
        class="sc__msg"
        :class="`sc__msg--${message.role}`"
      >
        <div class="sc__bubble">{{ message.content }}</div>
      </div>
      <p v-if="running" class="sc__thinking">思考中…</p>
    </div>

    <div v-if="error" class="sc__error">{{ error }}</div>
    <div class="sc__composer">
      <textarea
        v-model="input"
        class="sc__input"
        rows="2"
        placeholder="输入问题，Enter 发送，Shift+Enter 换行"
        :disabled="busy"
        @keydown.enter.exact.prevent="send"
      />
      <button type="button" class="sc__send" :disabled="!can_send" @click="send">
        {{ busy ? '发送中…' : '发送' }}
      </button>
    </div>
    <p v-if="agent_id == null" class="sc__error">请先在主会话里选择执行 Agent。</p>
  </div>
</template>

<style scoped>
.sc {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.sc__bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.sc__title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.sc__hint {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.sc__status {
  flex: none;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--surface-3, #303030);
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.sc__status[data-running='true'] {
  background: var(--st-running-tint, rgba(47, 208, 138, 0.15));
  color: var(--st-running, #2fd08a);
}

.sc__stream {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  overflow-y: auto;
  padding: 10px;
}

.sc__empty {
  margin: auto 0;
  padding: 20px 12px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}

.sc__msg {
  display: flex;
}

.sc__msg--user {
  justify-content: flex-end;
}

.sc__bubble {
  max-width: 88%;
  padding: 7px 10px;
  border-radius: 10px;
  font-size: 12px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--text, #ececec);
  background: var(--surface-2, #2b2b2b);
}

.sc__msg--user .sc__bubble {
  background: var(--accent-tint, rgba(79, 124, 255, 0.16));
}

.sc__msg--system .sc__bubble {
  color: var(--text-3, #9b9b9b);
  background: transparent;
  font-size: 11px;
}

.sc__thinking {
  margin: 0;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.sc__error {
  margin: 0;
  padding: 6px 10px;
  font-size: 11px;
  color: var(--st-error, #ff5a47);
}

.sc__composer {
  flex: none;
  display: flex;
  align-items: flex-end;
  gap: 6px;
  padding: 8px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.sc__input {
  flex: 1;
  min-width: 0;
  min-height: 48px;
  max-height: 140px;
  padding: 7px 9px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 8px;
  background: var(--surface-2, #2b2b2b);
  font-family: inherit;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text, #ececec);
  resize: vertical;
  outline: none;
}

.sc__input:focus {
  border-color: var(--accent, #4f7cff);
}

.sc__send {
  flex: none;
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: 8px;
  background: var(--accent, #4f7cff);
  font-family: inherit;
  font-size: 12px;
  color: #fff;
  cursor: pointer;
}

.sc__send:disabled {
  opacity: 0.45;
  cursor: default;
}
</style>
