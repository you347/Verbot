<script setup lang="ts">
/**
 * 第二右栏（洞察）：右缘把手可拖宽，状态持久化。
 *
 * 内容全部来自真实数据：
 *   - 健康与连接：Java 代理的 Python/Kwey/DayMind 状态；
 *   - 待办与错误：会话任务状态计数（点击跳到对应任务）；
 *   - 关键指标：当前任务 token/步骤、会话轮次、产物数；
 *   - 快捷操作：打开右栏标签/新建任务/资源管理器；
 *   - 生态：Kwey/DayMind 状态、派发表单、派发记录与笔记详情、DayMind 今日任务。
 * 无数据/不可达时明确显示，不伪造成功。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  dispatchIntegration,
  getIntegrationStatus,
  getKweyNote,
  listDayMindTasks,
  listDispatches,
  type DayMindTasksData,
  type DispatchItem,
  type DispatchTarget,
  type IntegrationStatusData
} from '@/api/integration'
import type {
  WorkbenchStep,
  WorkbenchTaskCard,
  WorkbenchTaskHeader
} from './types'

const props = withDefaults(
  defineProps<{
    visible: boolean
    task?: WorkbenchTaskHeader | null
    session_tasks?: WorkbenchTaskCard[]
    steps?: WorkbenchStep[]
    workspace_path?: string
    agent_id?: number | null
    outputs_count?: number
    round_count?: number
  }>(),
  {
    task: null,
    session_tasks: () => [],
    steps: () => [],
    workspace_path: '',
    agent_id: null,
    outputs_count: 0,
    round_count: 0
  }
)

const emit = defineEmits<{
  open: []
  close: []
  'new-task': []
  'select-task': [task_id: number]
  'open-tab': [kind: 'task' | 'files' | 'browser' | 'sidechat' | 'changes' | 'terminal' | 'sites']
  'open-workspace': []
}>()

/* ------------------------------ 宽度 / 拖拽 ------------------------------ */

const WIDTH_KEY = 'verbot.insights.width'

function read_width(): number {
  try {
    const raw = Number(localStorage.getItem(WIDTH_KEY))
    if (Number.isFinite(raw) && raw >= 260 && raw <= 560) return raw
  } catch {
    /* 隐私模式：用默认宽度 */
  }
  return 320
}

const width = ref(read_width())
const dragging = ref(false)

function clamp_width(value: number): number {
  return Math.max(260, Math.min(560, value))
}

function on_drag_move(event: MouseEvent): void {
  width.value = clamp_width(window.innerWidth - event.clientX)
}

function stop_drag(): void {
  if (!dragging.value) return
  dragging.value = false
  document.removeEventListener('mousemove', on_drag_move)
  document.removeEventListener('mouseup', stop_drag)
  try {
    localStorage.setItem(WIDTH_KEY, String(width.value))
  } catch {
    /* 只失去持久化 */
  }
}

function start_drag(event: MouseEvent): void {
  event.preventDefault()
  dragging.value = true
  document.addEventListener('mousemove', on_drag_move)
  document.addEventListener('mouseup', stop_drag)
}

/* ------------------------------ 健康与连接 ------------------------------ */

const status = ref<IntegrationStatusData | null>(null)
const status_loading = ref(false)
const status_error = ref('')

async function refresh_status(): Promise<void> {
  if (status_loading.value) return
  status_loading.value = true
  status_error.value = ''
  try {
    status.value = await getIntegrationStatus()
  } catch (e) {
    status_error.value = e instanceof Error ? e.message : '状态读取失败'
  } finally {
    status_loading.value = false
  }
}

function state_of(target: { configured: boolean; reachable: boolean } | null | undefined): string {
  if (!target) return 'unknown'
  if (!target.configured) return 'warn'
  return target.reachable ? 'ok' : 'down'
}

function state_label(target: { configured: boolean; reachable: boolean } | null | undefined): string {
  if (!target) return '未知'
  if (!target.configured) return '未配置'
  return target.reachable ? '正常' : '不可达'
}

const checked_label = computed(() => {
  const raw = status.value?.checked_at
  if (!raw) return ''
  const date = new Date(raw)
  return Number.isNaN(date.getTime())
    ? raw
    : date.toLocaleTimeString('zh-CN', { hour12: false })
})

/* ------------------------------ 待办与错误 ------------------------------ */

const RUNNING = ['created', 'planning', 'executing', 'retrying', 'paused']
const WAITING = ['planning', 'waiting_input']
const FAILED = ['error', 'failed']

interface TodoRow {
  key: string
  label: string
  count: number
  tone: string
  task_id: number | null
}

const todo_rows = computed<TodoRow[]>(() => {
  const waiting = props.session_tasks.filter((task) => WAITING.includes(String(task.status)))
  const failed = props.session_tasks.filter((task) => FAILED.includes(String(task.status)))
  const running = props.session_tasks.filter((task) => RUNNING.includes(String(task.status)))
  const done = props.session_tasks.filter((task) => String(task.status) === 'done')
  return [
    {
      key: 'waiting',
      label: '等待你的确认',
      count: waiting.length,
      tone: 'waiting',
      task_id: waiting[0]?.id ?? null
    },
    {
      key: 'failed',
      label: '失败任务',
      count: failed.length,
      tone: 'error',
      task_id: failed[0]?.id ?? null
    },
    {
      key: 'running',
      label: '运行中',
      count: running.length,
      tone: 'running',
      task_id: running[0]?.id ?? null
    },
    {
      key: 'done',
      label: '已完成',
      count: done.length,
      tone: 'done',
      task_id: done[0]?.id ?? null
    }
  ]
})

const attention_count = computed(
  () => todo_rows.value.filter((row) => row.tone !== 'done').reduce((sum, row) => sum + row.count, 0)
)

/* ------------------------------ 关键指标 ------------------------------ */

function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

const budget_limit = computed(() => Number(props.task?.token_budget ?? 0))
const tokens_used = computed(() => Number(props.task?.tokens_used ?? 0))
const budget_pct = computed(() => {
  if (budget_limit.value <= 0) return 0
  return Math.min(100, Math.round((tokens_used.value / budget_limit.value) * 100))
})
const steps_done = computed(
  () => props.steps.filter((step) => ['done', 'skipped'].includes(String(step.status))).length
)

/* ------------------------------ 生态 / 派发 ------------------------------ */

const daymind = ref<DayMindTasksData | null>(null)
const dispatches = ref<DispatchItem[]>([])
const dispatch_loading = ref(false)
const dispatch_error = ref('')
const target = ref<DispatchTarget>('daymind')
const dispatch_title = ref('')
const dispatch_content = ref('')
const dispatching = ref(false)
const note_open = ref(false)
const note_loading = ref(false)
const note_path = ref('')
const note_content = ref('')
const note_error = ref('')

const task_dispatches = computed(() =>
  props.task ? dispatches.value.filter((item) => item.task_id === props.task?.id) : dispatches.value
)

const today = new Date().toISOString().slice(0, 10)
const today_tasks = computed(() =>
  (daymind.value?.tasks ?? []).filter((task) => task.date === today)
)

async function refresh_ecosystem(): Promise<void> {
  const results = await Promise.allSettled([listDayMindTasks(), listDispatches(props.task?.id ?? null)])
  const [daymind_result, dispatch_result] = results
  if (daymind_result.status === 'fulfilled') {
    daymind.value = daymind_result.value
  }
  if (dispatch_result.status === 'fulfilled') {
    dispatches.value = dispatch_result.value
    dispatch_error.value = ''
  } else {
    dispatch_error.value =
      dispatch_result.reason instanceof Error
        ? dispatch_result.reason.message
        : '派发记录读取失败'
  }
}

async function submit_dispatch(): Promise<void> {
  if (!props.task || dispatching.value) return
  const title = dispatch_title.value.trim() || props.task.title || '未命名任务'
  dispatching.value = true
  dispatch_loading.value = true
  try {
    const item = await dispatchIntegration({
      task_id: props.task.id,
      target: target.value,
      title,
      content: dispatch_content.value.trim()
    })
    dispatches.value = [item, ...dispatches.value]
    if (item.status === 'failed') {
      ElMessage.warning(item.detail || '派发失败')
    } else {
      ElMessage.success(item.detail || '已派发')
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '派发失败')
  } finally {
    dispatching.value = false
    dispatch_loading.value = false
  }
}

async function open_note(item: DispatchItem): Promise<void> {
  if (!item.external_ref) return
  note_open.value = true
  note_loading.value = true
  note_error.value = ''
  note_path.value = item.external_ref
  note_content.value = ''
  try {
    const data = await getKweyNote(item.external_ref)
    if (!data.ok) {
      note_error.value = data.detail || '笔记读取失败'
    } else {
      note_content.value = data.note?.content ?? ''
    }
  } catch (e) {
    note_error.value = e instanceof Error ? e.message : '笔记读取失败'
  } finally {
    note_loading.value = false
  }
}

function dispatch_tone(status: string): string {
  if (status === 'completed') return 'done'
  if (status === 'failed') return 'error'
  if (status === 'pending') return 'waiting'
  return 'neutral'
}

function fmt_time(value: string | null | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleTimeString('zh-CN', { hour12: false, hour: '2-digit', minute: '2-digit' })
}

/* ------------------------------ 轮询 ------------------------------ */

let status_timer: ReturnType<typeof setInterval> | null = null
let eco_timer: ReturnType<typeof setInterval> | null = null

function stop_timers(): void {
  if (status_timer) {
    clearInterval(status_timer)
    status_timer = null
  }
  if (eco_timer) {
    clearInterval(eco_timer)
    eco_timer = null
  }
}

function start_timers(): void {
  stop_timers()
  void refresh_status()
  void refresh_ecosystem()
  status_timer = setInterval(refresh_status, 30_000)
  eco_timer = setInterval(refresh_ecosystem, 8000)
}

watch(
  () => props.visible,
  (visible) => {
    if (visible) {
      start_timers()
    } else {
      stop_timers()
    }
  },
  { immediate: true }
)

watch(
  () => props.task?.id ?? null,
  () => {
    dispatch_title.value = props.task?.title ?? ''
    dispatch_content.value = props.task?.result_summary ?? ''
    if (props.visible) void refresh_ecosystem()
  },
  { immediate: true }
)

onMounted(() => {
  if (props.visible) start_timers()
})

onBeforeUnmount(() => {
  stop_timers()
  document.removeEventListener('mousemove', on_drag_move)
  document.removeEventListener('mouseup', stop_drag)
})
</script>

<template>
  <button v-if="!visible" type="button" class="ri-strip" title="打开洞察侧栏" @click="emit('open')">
    <span class="ri-strip__text">洞察</span>
    <span v-if="attention_count > 0" class="ri-strip__dot" aria-hidden="true" />
  </button>

  <aside v-else class="ri" :style="{ width: `${width}px` }">
    <div
      class="ri__handle"
      :class="{ 'is-dragging': dragging }"
      role="separator"
      aria-label="拖动调整洞察侧栏宽度"
      @mousedown="start_drag"
    />

    <header class="ri__head">
      <span class="ri__title">洞察</span>
      <span v-if="checked_label" class="ri__checked">{{ checked_label }}</span>
      <button type="button" class="ri__icon" title="刷新" :disabled="status_loading" @click="refresh_status(); refresh_ecosystem()">
        ⟳
      </button>
      <button type="button" class="ri__icon" title="收起" @click="emit('close')">×</button>
    </header>

    <div class="ri__scroll">
      <!-- 健康与连接 -->
      <section class="ri__sect">
        <h3 class="ri__sect-title">健康与连接</h3>
        <p v-if="status_error" class="ri__error">{{ status_error }}</p>
        <ul class="ri__health">
          <li>
            <i class="ri__dot" :data-state="state_of(status?.python)" />
            <span class="ri__health-name">工作台服务</span>
            <span class="ri__health-state">{{ state_label(status?.python) }}</span>
            <span class="ri__health-detail" :title="status?.python.detail">{{ status?.python.detail }}</span>
          </li>
          <li>
            <i class="ri__dot" :data-state="state_of(status?.kwey)" />
            <span class="ri__health-name">Kwey</span>
            <span class="ri__health-state">{{ state_label(status?.kwey) }}</span>
            <span class="ri__health-detail" :title="status?.kwey.detail">{{ status?.kwey.detail }}</span>
          </li>
          <li>
            <i class="ri__dot" :data-state="state_of(status?.daymind)" />
            <span class="ri__health-name">DayMind</span>
            <span class="ri__health-state">{{ state_label(status?.daymind) }}</span>
            <span class="ri__health-detail" :title="status?.daymind.detail">{{ status?.daymind.detail }}</span>
          </li>
        </ul>
      </section>

      <!-- 待办与错误 -->
      <section class="ri__sect">
        <h3 class="ri__sect-title">待办与错误</h3>
        <div class="ri__todos">
          <button
            v-for="row in todo_rows"
            :key="row.key"
            type="button"
            class="ri__todo"
            :data-tone="row.tone"
            :disabled="row.task_id == null"
            @click="row.task_id != null && emit('select-task', row.task_id)"
          >
            <span class="ri__todo-count">{{ row.count }}</span>
            <span class="ri__todo-label">{{ row.label }}</span>
          </button>
        </div>
      </section>

      <!-- 关键指标 -->
      <section class="ri__sect">
        <h3 class="ri__sect-title">关键指标</h3>
        <dl class="ri__metrics">
          <div>
            <dt>Token</dt>
            <dd>
              {{ fmt_tokens(tokens_used) }}
              <span v-if="budget_limit > 0" class="ri__muted">/ {{ fmt_tokens(budget_limit) }}（{{ budget_pct }}%）</span>
              <span v-else class="ri__muted">未设预算</span>
            </dd>
          </div>
          <div>
            <dt>步骤</dt>
            <dd>{{ steps_done }} / {{ steps.length }}</dd>
          </div>
          <div>
            <dt>轮次</dt>
            <dd>{{ round_count }}</dd>
          </div>
          <div>
            <dt>产物</dt>
            <dd>{{ outputs_count }}</dd>
          </div>
        </dl>
      </section>

      <!-- 快捷操作 -->
      <section class="ri__sect">
        <h3 class="ri__sect-title">快捷操作</h3>
        <div class="ri__quick">
          <button type="button" class="ri__quick-btn" @click="emit('new-task')">新建任务</button>
          <button type="button" class="ri__quick-btn" @click="emit('open-tab', 'task')">任务摘要</button>
          <button type="button" class="ri__quick-btn" @click="emit('open-tab', 'files')">文件</button>
          <button type="button" class="ri__quick-btn" @click="emit('open-tab', 'changes')">代码变更</button>
          <button type="button" class="ri__quick-btn" @click="emit('open-tab', 'terminal')">终端</button>
          <button type="button" class="ri__quick-btn" @click="emit('open-tab', 'sites')">部署站点</button>
          <button type="button" class="ri__quick-btn" @click="emit('open-tab', 'sidechat')">侧边对话</button>
          <button type="button" class="ri__quick-btn" @click="emit('open-workspace')">资源管理器</button>
        </div>
      </section>

      <!-- 生态派发 -->
      <section class="ri__sect">
        <h3 class="ri__sect-title">
          生态派发
          <span class="ri__muted">Kwey / DayMind</span>
        </h3>
        <div v-if="!task" class="ri__muted">选择一个任务后可派发。</div>
        <template v-else>
          <div class="ri__dispatch-form">
            <div class="ri__targets" role="radiogroup" aria-label="派发目标">
              <button
                type="button"
                class="ri__target"
                :class="{ 'is-active': target === 'daymind' }"
                @click="target = 'daymind'"
              >DayMind 日程</button>
              <button
                type="button"
                class="ri__target"
                :class="{ 'is-active': target === 'kwey' }"
                @click="target = 'kwey'"
              >Kwey 笔记</button>
            </div>
            <input v-model="dispatch_title" class="ri__input" type="text" maxlength="80" placeholder="派发标题" />
            <textarea
              v-model="dispatch_content"
              class="ri__textarea"
              rows="3"
              maxlength="4000"
              placeholder="附加说明（默认填任务结论）"
            />
            <button type="button" class="ri__primary" :disabled="dispatching" @click="submit_dispatch">
              {{ dispatching ? '派发中…' : `派发到 ${target === 'kwey' ? 'Kwey' : 'DayMind'}` }}
            </button>
          </div>

          <p v-if="dispatch_error" class="ri__error">{{ dispatch_error }}</p>
          <ul v-if="task_dispatches.length" class="ri__dispatch-list">
            <li v-for="item in task_dispatches" :key="item.id" class="ri__dispatch">
              <div class="ri__dispatch-head">
                <span class="ri__dispatch-target">{{ item.target === 'kwey' ? 'Kwey' : 'DayMind' }}</span>
                <span class="ri__dispatch-title" :title="item.title">{{ item.title }}</span>
                <span class="ri__badge" :data-tone="dispatch_tone(item.status)">{{ item.status }}</span>
                <span class="ri__muted">{{ fmt_time(item.created_at) }}</span>
              </div>
              <p v-if="item.detail" class="ri__dispatch-detail">{{ item.detail }}</p>
              <div v-if="item.external_ref" class="ri__dispatch-actions">
                <button
                  v-if="item.target === 'kwey'"
                  type="button"
                  class="ri__link"
                  @click="open_note(item)"
                >查看笔记</button>
                <span v-else class="ri__muted">DayMind ID：{{ item.external_ref }}</span>
              </div>
            </li>
          </ul>
          <p v-else class="ri__muted">本次会话还没有派发记录。</p>

          <div v-if="note_open" class="ri__note">
            <div class="ri__note-head">
              <span class="ri__note-path" :title="note_path">{{ note_path }}</span>
              <button type="button" class="ri__link" @click="note_open = false">收起</button>
            </div>
            <p v-if="note_loading" class="ri__muted">读取中…</p>
            <p v-else-if="note_error" class="ri__error">{{ note_error }}</p>
            <pre v-else class="ri__note-body">{{ note_content }}</pre>
          </div>
        </template>
      </section>

      <!-- DayMind 今日 -->
      <section class="ri__sect">
        <h3 class="ri__sect-title">
          今日日程
          <span class="ri__muted">DayMind</span>
        </h3>
        <p v-if="!status?.daymind.configured" class="ri__muted">未配置 DAYMIND_API_KEY。</p>
        <p v-else-if="!today_tasks.length" class="ri__muted">今天没有日程。</p>
        <ul v-else class="ri__daymind">
          <li v-for="item in today_tasks" :key="item.id">
            <span class="ri__daymind-time">{{ item.time }}</span>
            <span class="ri__daymind-title" :class="{ 'is-done': item.completed }">{{ item.title }}</span>
            <span v-if="item.completed" class="ri__badge" data-tone="done">完成</span>
          </li>
        </ul>
      </section>
    </div>
  </aside>
</template>

<style scoped>
.ri {
  position: relative;
  flex: none;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface, #262626);
}

.ri__handle {
  position: absolute;
  left: -3px;
  top: 0;
  bottom: 0;
  width: 6px;
  cursor: col-resize;
  z-index: 5;
}

.ri__handle:hover,
.ri__handle.is-dragging {
  background: var(--accent, #4f7cff);
  opacity: 0.55;
}

.ri__head {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  height: var(--topbar-h, 52px);
  padding: 0 8px 0 12px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.ri__title {
  flex: none;
  font-size: 13px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.ri__checked {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.ri__icon {
  flex: none;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  font-family: inherit;
  font-size: 14px;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}

.ri__icon:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.ri__scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 8px 10px 20px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.ri__sect {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.ri__sect-title {
  margin: 0;
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.02em;
  color: var(--text-3, #9b9b9b);
}

.ri__muted {
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.ri__error {
  margin: 0;
  font-size: 11px;
  color: var(--st-error, #ff5a47);
}

/* 健康 */
.ri__health {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.ri__health li {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  font-size: 12px;
}

.ri__dot {
  flex: none;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--text-3, #9b9b9b);
}

.ri__dot[data-state='ok'] {
  background: var(--st-running, #2fd08a);
}

.ri__dot[data-state='warn'] {
  background: var(--st-waiting, #e3a72f);
}

.ri__dot[data-state='down'] {
  background: var(--st-error, #ff5a47);
}

.ri__health-name {
  flex: none;
  width: 76px;
  color: var(--text-2, #b4b4b4);
}

.ri__health-state {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.ri__health-detail {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
  text-align: right;
  opacity: 0.8;
}

/* 待办 */
.ri__todos {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
}

.ri__todo {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 7px 9px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 7px;
  background: transparent;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
}

.ri__todo:disabled {
  cursor: default;
  opacity: 0.65;
}

.ri__todo:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.06));
}

.ri__todo-count {
  flex: none;
  font-size: 16px;
  font-weight: 600;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}

.ri__todo[data-tone='waiting'] .ri__todo-count {
  color: var(--st-waiting, #e3a72f);
}

.ri__todo[data-tone='error'] .ri__todo-count {
  color: var(--st-error, #ff5a47);
}

.ri__todo[data-tone='running'] .ri__todo-count {
  color: var(--st-running, #2fd08a);
}

.ri__todo-label {
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

/* 指标 */
.ri__metrics {
  margin: 0;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px;
}

.ri__metrics > div {
  padding: 6px 8px;
  border-radius: 7px;
  background: var(--surface-2, #2b2b2b);
}

.ri__metrics dt {
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.ri__metrics dd {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}

/* 快捷 */
.ri__quick {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.ri__quick-btn {
  height: 26px;
  padding: 0 9px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 999px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.ri__quick-btn:hover {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.18));
  color: var(--text, #ececec);
  background: var(--surface-hover, rgba(255, 255, 255, 0.06));
}

/* 派发 */
.ri__dispatch-form {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.ri__targets {
  display: flex;
  gap: 4px;
}

.ri__target {
  flex: 1;
  height: 26px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 6px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}

.ri__target.is-active {
  border-color: var(--accent, #4f7cff);
  background: var(--accent-tint, rgba(79, 124, 255, 0.14));
  color: var(--text, #ececec);
}

.ri__input,
.ri__textarea {
  width: 100%;
  box-sizing: border-box;
  padding: 6px 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 6px;
  background: var(--bg, #212121);
  font-family: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
  outline: none;
}

.ri__input {
  height: 28px;
}

.ri__textarea {
  resize: vertical;
  line-height: 1.6;
}

.ri__input:focus,
.ri__textarea:focus {
  border-color: var(--accent, #4f7cff);
}

.ri__primary {
  height: 28px;
  border: 0;
  border-radius: 6px;
  background: var(--accent, #4f7cff);
  font-family: inherit;
  font-size: 12px;
  color: #fff;
  cursor: pointer;
}

.ri__primary:disabled {
  opacity: 0.5;
  cursor: default;
}

.ri__dispatch-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.ri__dispatch {
  padding: 6px 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.08));
  border-radius: 7px;
  background: var(--surface-2, #2b2b2b);
}

.ri__dispatch-head {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.ri__dispatch-target {
  flex: none;
  font-size: 10px;
  font-weight: 600;
  color: var(--accent, #4f7cff);
}

.ri__dispatch-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
}

.ri__badge {
  flex: none;
  padding: 0 5px;
  border-radius: 4px;
  background: var(--surface-3, #303030);
  font-size: 10px;
  line-height: 16px;
  color: var(--text-3, #9b9b9b);
}

.ri__badge[data-tone='done'] {
  background: var(--st-running-tint, rgba(47, 208, 138, 0.15));
  color: var(--st-running, #2fd08a);
}

.ri__badge[data-tone='waiting'] {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}

.ri__badge[data-tone='error'] {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  color: var(--st-error, #ff5a47);
}

.ri__dispatch-detail {
  margin: 3px 0 0;
  font-size: 10px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}

.ri__dispatch-actions {
  margin-top: 3px;
}

.ri__link {
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--accent, #4f7cff);
  cursor: pointer;
}

.ri__note {
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 7px;
  overflow: hidden;
}

.ri__note-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 5px 8px;
  background: var(--surface-2, #2b2b2b);
}

.ri__note-path {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-family: var(--font-mono, Consolas, monospace);
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.ri__note-body {
  margin: 0;
  max-height: 220px;
  overflow: auto;
  padding: 8px;
  font-family: var(--font-mono, Consolas, monospace);
  font-size: 11px;
  line-height: 1.6;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  word-break: break-word;
}

/* DayMind */
.ri__daymind {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.ri__daymind li {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 11px;
}

.ri__daymind-time {
  flex: none;
  width: 36px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.ri__daymind-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--text-2, #b4b4b4);
}

.ri__daymind-title.is-done {
  text-decoration: line-through;
  opacity: 0.55;
}

/* 收起后的右缘把手 */
.ri-strip {
  flex: none;
  width: 18px;
  border: 0;
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface, #262626);
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 8px 0;
}

.ri-strip:hover {
  background: var(--surface-2, #2b2b2b);
  color: var(--text, #ececec);
}

.ri-strip__text {
  writing-mode: vertical-rl;
  letter-spacing: 0.2em;
  font-size: 11px;
}

.ri-strip__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-waiting, #e3a72f);
}
</style>
