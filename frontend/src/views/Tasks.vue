<script setup lang="ts">
/**
 * 本文件用途：任务详情页（/tasks/:task_id）—— 侧栏每个会话行都直链到这里。
 *
 * 背景（2026-10-28 任务中心下线）：
 *   - `/tasks` 列表路由已移除，列表改由侧栏按 session 聚合（01 的 AppSidebar）；
 *   - 本页只负责「一条任务的详情」，不再是列表 + 抽屉；
 *   - 「多 Agent 并发状态」面板已迁到工作台（Dashboard），「拆解执行」入口保留在本页顶部。
 *
 * 依据契约：
 *   - contracts/openapi/java-api.yaml 第七节 task（详情 / 停止 / 重试 / 输入回复 / 拆解）
 *   - contracts/ws/events.md 5.2 / 5.3（进度、实时消息）
 * 真实性约束：
 *   - 步骤 / 状态 / 预算 / 工具参数与结果全部来自真实接口；
 *   - 停止两个瞬间：请求已发出 → 独立详情确认 status=cancelled → 已安全停止；
 *   - 预算耗尽直接读 budget_exceeded，不被折叠、不被摘要替代。
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import StatusBadge from '@/components/StatusBadge.vue'
import SessionTopBar from '@/components/workbench/SessionTopBar.vue'
import ToolCallCard from '@/components/workbench/ToolCallCard.vue'
import type { WorkbenchStep, WorkbenchTaskHeader } from '@/components/workbench/types'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import type { SubtaskSpec } from '@/api/task'
import {
  superviseTask,
  stopTask as stopTask_api,
  submitTaskInput,
  retryTask,
  stageGroup,
  stageLabel
} from '@/api/task'
import { ApiError } from '@/api/request'
import { format_datetime, bar_width } from '@/utils/format'
import { useImeEnter } from '@/composables/useImeEnter'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()
const task_store = useTaskStore()

/** 页内可见的加载失败信息（不静默吞掉） */
const error_message = ref('')
/** 详情加载态 */
const loading_detail = ref(false)
/** 用户对等待输入任务的回复内容 */
const reply_text = ref('')
/** 中文选字安全（回复框） */
const ime = useImeEnter()

const agent_options = computed(() =>
  agent_store.agents.map((agent) => ({ label: agent.name, value: agent.id }))
)

/** 任务状态中文标签（八态；不能直接用 Agent 五态标签） */
const TASK_STATUS_LABEL: Record<string, string> = {
  created: '已创建',
  planning: '规划中',
  executing: '执行中',
  waiting_input: '等待输入',
  retrying: '重试中',
  done: '已完成',
  error: '失败',
  cancelled: '已停止'
}
const STEP_STATUS_LABEL: Record<string, string> = {
  pending: '待开始',
  executing: '执行中',
  running: '执行中',
  done: '已完成',
  error: '失败',
  failed: '失败',
  skipped: '已跳过'
}
function task_status_label(status: string): string {
  return TASK_STATUS_LABEL[String(status)] ?? String(status)
}
function step_status_label(status: string): string {
  return STEP_STATUS_LABEL[String(status)] ?? String(status)
}

/** 当前任务 */
const current_task = computed(() => task_store.current_task)

/** 会话头（真实 TaskDetail → WorkbenchTaskHeader） */
const detail_header = computed<WorkbenchTaskHeader | null>(() => {
  const task = current_task.value
  if (!task) return null
  return {
    id: task.id,
    title: task.title,
    status: String(task.status),
    command_mode: String(task.command_mode),
    workspace_path: task.workspace_path,
    agent_name: agent_store.agentNameMap[task.agent_id] ?? '',
    model_name: '',
    skills: [],
    started_at: task.started_at ?? null,
    completed_at: task.completed_at ?? null,
    error_message: task.error_message ?? null,
    result_summary: task.result_summary ?? null,
    retry_count: task.retry_count ?? 0,
    token_budget: task.token_budget ?? null,
    tokens_used: task.tokens_used ?? null,
    budget_exceeded: task.budget_exceeded === true,
    plan_steps: task.plan_steps ?? null
  }
})

/** 详情步骤（真实 TaskDetail.steps；input_params / output_result 直接透传） */
const detail_steps = computed<WorkbenchStep[]>(() =>
  (current_task.value?.steps ?? []).map((s) => ({
    id: s.id,
    step_order: s.step_order,
    parent_step_id: s.parent_step_id ?? null,
    description: s.description,
    step_type: s.step_type ?? null,
    tool_used: s.tool_used,
    tags: s.tags ?? null,
    status: String(s.status),
    duration_ms: s.duration_ms,
    input_params: s.input_params ?? null,
    output_result: s.output_result ?? null
  }))
)

/* ------------------------------ 停止（两个瞬间） ----------------------------- */
type StopPhase = 'idle' | 'requested' | 'stopped' | 'failed'
const stop_phase = ref<StopPhase>('idle')
const stop_error = ref('')
let stop_timer: ReturnType<typeof setInterval> | null = null
let stop_tries = 0
const STOP_INTERVAL_MS = 900
const STOP_MAX_TRIES = 20

function stop_confirm_poll(): void {
  if (stop_timer !== null) {
    clearInterval(stop_timer)
    stop_timer = null
  }
  stop_tries = 0
}

/**
 * 停止确认：每 900ms 拉一次真实详情，看到 status=cancelled 才切「已安全停止」。
 * 首次确认留出一个可感知的「请求已发出」瞬间；状态完全由服务端返回决定。
 */
function start_stop_confirm(task_id: number): void {
  stop_confirm_poll()
  stop_timer = setInterval(async () => {
    stop_tries += 1
    try {
      await task_store.fetchTaskDetail(task_id)
    } catch {
      // 单次失败继续下个周期确认
    }
    const status = String(task_store.current_task?.status ?? '')
    if (status === 'cancelled') {
      stop_phase.value = 'stopped'
      stop_confirm_poll()
      void load_tasks()
      return
    }
    if (status === 'done' || status === 'error' || stop_tries >= STOP_MAX_TRIES) {
      stop_confirm_poll()
    }
  }, STOP_INTERVAL_MS)
}

async function handle_detail_stop(): Promise<void> {
  const task = current_task.value
  if (!task || stop_phase.value === 'requested') return
  stop_phase.value = 'requested'
  stop_error.value = ''
  try {
    await stopTask_api(task.id)
    start_stop_confirm(task.id)
  } catch (error) {
    stop_phase.value = 'failed'
    stop_error.value = error instanceof Error ? error.message : '停止请求失败'
  }
}

async function handle_detail_retry(): Promise<void> {
  const task = current_task.value
  if (!task) return
  stop_phase.value = 'idle'
  stop_error.value = ''
  await task_store.retryTask(task.id).catch(() => undefined)
  void load_tasks()
}

const RUNNING_STATUSES = ['created', 'planning', 'executing', 'waiting_input', 'retrying']
const can_stop = computed(() => {
  const task = current_task.value
  return !!task && !budget_stopped.value && RUNNING_STATUSES.includes(String(task.status))
})
const can_retry = computed(() => {
  const task = current_task.value
  return !!task && !budget_stopped.value && ['error', 'cancelled', 'done'].includes(String(task.status))
})

/** 预算进度：只在该任务真的设了预算时显示 */
const budget_pct = computed(() => {
  const limit = current_task.value?.token_budget ?? 0
  if (!limit || limit <= 0) return 0
  const used = current_task.value?.tokens_used ?? 0
  return Math.min(100, Math.round((used / limit) * 100))
})
const budget_tone = computed(() => {
  if (budget_pct.value >= 100) return 'is-over'
  if (budget_pct.value >= 80) return 'is-warn'
  return ''
})

/** 预算叫停：只看 budget_exceeded，不看 status（引擎可能落成 waiting_input 或 error） */
const budget_stopped = computed(() => current_task.value?.budget_exceeded === true)

/** 真正等用户说话：waiting_input 且不是预算叫停 */
const waiting_input = computed(
  () => current_task.value?.status === 'waiting_input' && !budget_stopped.value
)

/* ------------------------- 阶段（V6：只读后端派生值） ------------------------- */

/** 当前任务阶段；缺失为 null（旧后端），模板据此不显示徽标 */
const task_stage = computed(() => current_task.value?.stage ?? null)

/** person/answer：与等待输入同源，复用现有回复框（不改提交逻辑） */
const person_answer = computed(() => task_stage.value === 'person/answer' && !budget_stopped.value)

/** person/recovery：执行进程失联，提供「重新执行」（复用 retry 接口） */
const needs_recovery = computed(
  () => task_stage.value === 'person/recovery' && !budget_stopped.value
)
const recovery_submitting = ref(false)
const recovery_error = ref('')

async function handle_recovery(): Promise<void> {
  const task = current_task.value
  if (!task || recovery_submitting.value) return
  recovery_submitting.value = true
  recovery_error.value = ''
  try {
    await retryTask(task.id)
    ElMessage.success('已发起重新执行')
    await task_store.fetchTaskDetail(task.id)
    void load_tasks()
  } catch (error) {
    recovery_error.value = error instanceof Error ? error.message : '重新执行失败'
    ElMessage.error(recovery_error.value)
  } finally {
    recovery_submitting.value = false
  }
}

/** token 读数：过万折成 k */
function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

/** 计划区是否展开（默认展开：计划是"过程可见"的一半） */
const plan_open = ref(true)

/* ------------------------------ 同会话上下条 ------------------------------ */

/** 上一条 / 下一条：在同一会话里移动（按 session_id 过滤；旧数据无 session 则退回全量） */
const sibling_tasks = computed(() => {
  const sid = current_task.value?.session_id ?? null
  const all = task_store.tasks
  if (!sid) return all
  return all.filter((t) => t.session_id === sid)
})

function step_task(delta: number): void {
  const list = sibling_tasks.value
  if (!list.length) return
  const current_id = current_task.value?.id
  const index = list.findIndex((t) => t.id === current_id)
  const next = list[(index + delta + list.length) % list.length]
  if (next && next.id !== current_id) {
    void router.push({ name: 'task_detail', params: { task_id: next.id } })
  }
}
const has_siblings = computed(() => sibling_tasks.value.length > 1)

/* ------------------------------ 生命周期 ------------------------------ */

onMounted(async () => {
  await Promise.allSettled([
    task_store.fetchTasks({ page: 1, size: 50 }),
    agent_store.fetchAgents().catch(() => undefined)
  ])
  await load_detail()
  window.addEventListener('keydown', on_page_key)
})

onUnmounted(() => {
  window.removeEventListener('keydown', on_page_key)
  stop_confirm_poll()
})

/** 加载任务列表（仅供上下条与拆解使用；失败不阻塞详情） */
async function load_tasks(): Promise<void> {
  await task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
}

/** 拉取当前路由的任务详情 */
async function load_detail(): Promise<void> {
  const id = Number(route.params.task_id)
  if (!Number.isFinite(id) || id <= 0) {
    error_message.value = '无效的任务 ID'
    return
  }
  loading_detail.value = true
  error_message.value = ''
  stop_confirm_poll()
  stop_phase.value = 'idle'
  stop_error.value = ''
  try {
    await task_store.fetchTaskDetail(id)
  } catch (error) {
    error_message.value = error instanceof Error ? error.message : '加载任务详情失败'
  } finally {
    loading_detail.value = false
  }
}

// 上下条会改路由参数，组件复用时不重挂，需监听参数
watch(
  () => route.params.task_id,
  () => {
    void load_detail()
  }
)

/** Esc 返回工作台（输入框里不抢 Esc） */
function on_page_key(event: KeyboardEvent): void {
  if (event.key !== 'Escape') return
  const el = event.target as HTMLElement | null
  if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable)) return
  event.preventDefault()
  go_dashboard()
}

function go_dashboard(): void {
  void router.push({ name: 'dashboard', query: { task: String(route.params.task_id) } })
}

/* -------------------------------------------------------------------------- */
/* 多 Agent 拆解（原任务列表的入口迁移到详情页，能力不丢）                      */
/* -------------------------------------------------------------------------- */

const supervise_visible = ref(false)
const supervise_parent_id = ref<number | null>(null)
const supervise_submitting = ref(false)
const supervise_rows = ref<{ agent_id: number | null; description: string }[]>([])

function open_supervise(task_id: number): void {
  supervise_parent_id.value = task_id
  supervise_rows.value = [
    { agent_id: null, description: '' },
    { agent_id: null, description: '' }
  ]
  supervise_visible.value = true
}

function add_supervise_row(): void {
  supervise_rows.value.push({ agent_id: null, description: '' })
}

function remove_supervise_row(index: number): void {
  if (supervise_rows.value.length <= 2) {
    ElMessage.warning('至少保留 2 个子任务')
    return
  }
  supervise_rows.value.splice(index, 1)
}

async function handle_supervise(): Promise<void> {
  const parent_id = supervise_parent_id.value
  if (!parent_id) return
  const rows = supervise_rows.value.filter(
    (row) => row.agent_id !== null && row.description.trim().length > 0
  )
  if (rows.length < 2) {
    ElMessage.warning('至少填写 2 个完整的子任务（执行 Agent + 描述）')
    return
  }
  supervise_submitting.value = true
  try {
    const subtasks: SubtaskSpec[] = rows.map((row) => ({
      agent_id: row.agent_id as number,
      description: row.description.trim()
    }))
    const result = await superviseTask(parent_id, { subtasks })
    supervise_visible.value = false
    ElMessage.success(`已拆解为 ${result.subtasks.length} 个子任务，并行执行中（进度见工作台「多 Agent 并发状态」）`)
    await load_tasks()
    await task_store.fetchTaskDetail(parent_id)
  } catch {
    // 失败由 request.ts 统一提示
  } finally {
    supervise_submitting.value = false
  }
}

/** 提交等待输入回复（仅 waiting_input 且非预算叫停） */
async function handle_reply(): Promise<void> {
  const task = current_task.value
  const content = reply_text.value.trim()
  if (!task || !content) return
  try {
    await submitTaskInput(task.id, { content, input_type: 'text' }, { silent: true })
    reply_text.value = ''
    ElMessage.success('已回复，等待 Agent 继续执行')
    await task_store.fetchTaskDetail(task.id).catch(() => undefined)
    void load_tasks()
  } catch (error) {
    const code = error instanceof ApiError ? error.code : -1
    if (code === 40001 || code === 40401 || code === 400 || code === 404) {
      // 挂起的运行上下文已不在：提示「已无法续写」并刷新详情，不重试
      ElMessage.warning('该任务已无法续写')
      await task_store.fetchTaskDetail(task.id).catch(() => undefined)
    } else {
      ElMessage.error(error instanceof Error ? error.message : '回复失败')
    }
  }
}

/** 中文选字安全：回复框的 Enter 只在真正想提交时才算提交 */
function on_reply_keydown(event: Event | KeyboardEvent): void {
  if (!(event instanceof KeyboardEvent)) return
  if (event.key !== 'Enter' || ime.is_ime_busy(event)) return
  void handle_reply()
}
</script>

<template>
  <div class="task-page">
    <!-- 页头：返回工作台 / 同会话上下条 / 拆解 -->
    <header class="task-page__bar">
      <div class="bar__left">
        <button type="button" class="bar__back" @click="go_dashboard">← 工作台</button>
        <span class="bar__title">任务详情</span>
        <span v-if="current_task" class="bar__id">№ {{ current_task.id }}</span>
      </div>
      <div class="bar__acts">
        <button
          type="button"
          class="bar__btn"
          :disabled="!has_siblings"
          title="同一会话的上一条"
          aria-label="同一会话的上一条"
          @click="step_task(-1)"
        >
          ↑
        </button>
        <button
          type="button"
          class="bar__btn"
          :disabled="!has_siblings"
          title="同一会话的下一条"
          aria-label="同一会话的下一条"
          @click="step_task(1)"
        >
          ↓
        </button>
        <button
          v-if="current_task"
          type="button"
          class="bar__btn bar__btn--wide"
          title="把该任务拆成多个子任务并行执行"
          @click="open_supervise(current_task.id)"
        >
          拆解执行
        </button>
      </div>
    </header>

    <div v-if="error_message" class="task-page__error">
      <span>加载失败：{{ error_message }}</span>
      <button type="button" @click="load_detail">重试</button>
    </div>

    <div v-if="loading_detail" class="task-page__state">加载任务详情中…</div>
    <div v-else-if="!current_task" class="task-page__empty">
      <p>任务不存在，或已被删除。</p>
      <button type="button" @click="router.push({ name: 'dashboard' })">回到工作台</button>
    </div>

    <template v-else>
      <!-- 52px 会话顶栏：八态 + 停止双态 + 重试 -->
      <SessionTopBar
        :header="detail_header"
        :stop_phase="stop_phase"
        :stop_error="stop_error"
        :can_stop="can_stop"
        :can_retry="can_retry"
        :live_step_order="
          task_store.live_progress?.task_id === current_task.id
            ? task_store.live_progress.step_order
            : null
        "
        :total_steps="current_task.steps.length"
        :show_tracker="false"
        :show_menu="false"
        @stop="handle_detail_stop"
        @retry="handle_detail_retry"
      />

      <div class="task-page__body">
        <!-- 当前状态（任务态标签，不只靠颜色） -->
        <div class="status-row">
          <StatusBadge :status="current_task.status" :label="task_status_label(current_task.status)" />
          <span
            v-if="task_stage"
            class="stage-badge"
            :class="`stage-badge--${stageGroup(task_stage)}`"
          >
            {{ stageLabel(task_stage) }}
          </span>
          <span class="status-row__mode">{{ current_task.command_mode === 'plan' ? '计划优先' : '自主完成' }}</span>
          <span v-if="current_task.retry_count" class="status-row__muted">已重试 {{ current_task.retry_count }} 次</span>
        </div>

        <!-- 字段栏 -->
        <div class="fields">
          <div class="field field--wide">
            <span>工作区</span>
            <b :title="current_task.workspace_path || '未设置'">{{ current_task.workspace_path || '未设置' }}</b>
          </div>
          <div class="field">
            <span>步骤</span>
            <b>{{ current_task.steps.length }}</b>
          </div>
          <div class="field">
            <span>开始</span>
            <b>{{ format_datetime(current_task.started_at, '—') }}</b>
          </div>
          <div class="field">
            <span>完成</span>
            <b>{{ format_datetime(current_task.completed_at, '—') }}</b>
          </div>
        </div>

        <!-- 预算：设了才显示；budget_exceeded 直接读字段 -->
        <div v-if="current_task.token_budget" class="budget">
          <div class="budget__head">
            <span>token 预算</span>
            <b>
              {{ fmt_tokens(current_task.tokens_used) }} / {{ fmt_tokens(current_task.token_budget) }}
              <span class="budget__pct">{{ budget_pct }}%</span>
            </b>
          </div>
          <div class="budget__bar">
            <i :class="budget_tone" :style="{ width: `${budget_pct}%` }" />
          </div>
          <p v-if="current_task.budget_exceeded === true" class="budget__over">预算已用尽，无法在此续跑</p>
          <p v-else-if="budget_pct >= 80 && budget_pct < 100" class="budget__warn">
            已用超过 80%，接近上限。
          </p>
        </div>

        <!-- 实时进度：真实 WS progress -->
        <div
          v-if="task_store.live_progress && task_store.live_progress.task_id === current_task.id"
          class="live"
        >
          <div class="live__head">
            <span>执行进度</span>
            <b>{{ task_store.live_progress.progress }}%</b>
          </div>
          <div class="live__bar">
            <i :style="{ width: bar_width(task_store.live_progress.progress) }" />
          </div>
        </div>

        <!-- 计划（已确认） -->
        <div v-if="current_task.plan_steps?.length" class="plan-block">
          <button type="button" class="sect-head" @click="plan_open = !plan_open">
            <span>计划（已确认）</span>
            <span class="sect-head__right">
              <span>{{ current_task.plan_steps.length }} 步</span>
              <span class="sect-head__caret">{{ plan_open ? '−' : '+' }}</span>
            </span>
          </button>
          <div v-show="plan_open" class="plan-block__body">
            <div
              v-for="(p, i) in current_task.plan_steps"
              :key="`plan-${p.order}-${i}`"
              class="plan-step"
            >
              <span class="plan-step__no">{{ String(i + 1).padStart(2, '0') }}</span>
              <div class="plan-step__body">
                <div class="plan-step__desc">{{ p.description }}</div>
                <div class="plan-step__meta">
                  <span v-if="p.tool && p.tool !== 'none'" class="tag">{{ p.tool }}</span>
                  <span class="muted">计划 {{ p.order }} / {{ current_task.plan_steps.length }}</span>
                </div>
              </div>
            </div>
          </div>
        </div>

        <!-- 执行步骤：工具调用用 L3 卡片，非工具步骤用细行 -->
        <div class="steps">
          <div class="sect-head">
            <span>{{ current_task.plan_steps?.length ? '实际执行' : '执行步骤' }}</span>
            <span class="sect-head__right">{{ current_task.steps.length }} 步</span>
          </div>

          <template v-for="step in detail_steps" :key="step.id">
            <ToolCallCard
              v-if="step.tool_used && step.tool_used !== 'none'"
              :tool="step.tool_used"
              :description="step.description"
              :status="step.status"
              :duration_ms="step.duration_ms"
              :step_order="step.step_order"
              :total_steps="detail_steps.length"
              :tags="step.tags"
              :input_params="step.input_params"
              :output_result="step.output_result"
              :progress="
                task_store.live_progress?.task_id === current_task.id &&
                task_store.live_progress.step_order === step.step_order
                  ? task_store.live_progress.progress
                  : null
              "
            />
            <div v-else class="step-row">
              <div class="step-row__body">
                <div class="step-row__desc">{{ step.description }}</div>
                <div class="step-row__meta">
                  <span class="muted">步骤 {{ step.step_order }} / {{ detail_steps.length }}</span>
                  <span v-if="step.duration_ms" class="muted">{{ Math.round(step.duration_ms / 1000) }}s</span>
                </div>
              </div>
              <StatusBadge :status="step.status" :label="step_status_label(step.status)" />
            </div>
          </template>

          <div v-if="!current_task.steps.length" class="steps__empty">
            {{
              current_task.plan_steps?.length
                ? '计划已确认，等待执行。'
                : '计划尚未生成。plan 模式下将推送计划审核事件，请留意确认弹窗。'
            }}
          </div>
        </div>

        <div v-if="current_task.result_summary" class="result">
          <span class="result__label">结果摘要</span>
          <p>{{ current_task.result_summary }}</p>
        </div>

        <div v-if="current_task.error_message" class="failure">
          <span class="failure__label">错误信息</span>
          <p>{{ current_task.error_message }}</p>
        </div>

        <!-- person/recovery：执行进程失联，按 stage 提供「重新执行」（复用 retry 接口） -->
        <div v-if="needs_recovery" class="recovery">
          <div class="recovery__body">
            <span class="recovery__label">待重新执行</span>
            <p class="recovery__text">
              执行进程已中断（stage=person/recovery），可重新执行本轮任务。
            </p>
            <p v-if="recovery_error" class="recovery__error">{{ recovery_error }}</p>
          </div>
          <button
            type="button"
            class="recovery__act"
            :disabled="recovery_submitting"
            @click="handle_recovery"
          >
            {{ recovery_submitting ? '提交中…' : '重新执行' }}
          </button>
        </div>

        <!-- 预算叫停：没有挂起的图，回复无处可去，给明确的下一步 -->
        <div v-if="budget_stopped" class="budget-stop">
          <div class="budget-stop__head">
            <p>预算已用尽</p>
            <button type="button" @click="router.push('/usage')">去调预算</button>
          </div>
          <p v-if="current_task.result_summary" class="budget-stop__summary">
            {{ current_task.result_summary }}
          </p>
          <p v-else class="budget-stop__summary budget-stop__summary--muted">
            本次执行已停止，任务结果以上方记录为准。
          </p>
        </div>

        <!-- Agent 等待输入（或 stage=person/answer，且不是预算叫停）时提交回复 -->
        <div
          v-else-if="waiting_input || person_answer"
          class="reply"
          @compositionend="ime.on_composition_end"
        >
          <el-input v-model="reply_text" placeholder="Agent 正在等待你的输入…" @keydown="on_reply_keydown" />
          <el-button type="primary" @click="handle_reply">回复</el-button>
        </div>

        <!-- 会话出处：同一 session 的其它轮次可直接切换（侧栏行的同一聚合口径） -->
        <p class="sess">
          会话 <span class="mono">{{ current_task.session_id || '—' }}</span>
          <span v-if="has_siblings" class="sess__hint">同一会话共 {{ sibling_tasks.length }} 轮，用 ↑ ↓ 切换</span>
          <span v-else class="sess__hint">当前会话仅此一轮</span>
        </p>
      </div>
    </template>

    <!-- 多 Agent 拆解弹窗（原任务列表入口，保留） -->
    <el-dialog v-model="supervise_visible" title="拆解执行 · 多 Agent 并行" width="700px">
      <p class="supervise__hint">
        父任务 #{{ supervise_parent_id }} 将拆为多个子任务，由不同 Agent
        <b>并行执行</b>，完成后由管理者汇总。进度见工作台「多 Agent 并发状态」。
      </p>
      <div v-for="(row, index) in supervise_rows" :key="index" class="supervise__row">
        <span class="supervise__index">{{ index + 1 }}</span>
        <el-select v-model="row.agent_id" placeholder="执行 Agent" style="width: 170px">
          <el-option
            v-for="option in agent_options"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
        <el-input v-model="row.description" placeholder="子任务描述，如：统计工作区文件数量" />
        <el-button text type="danger" @click="remove_supervise_row(index)">删除</el-button>
      </div>
      <el-button text type="primary" @click="add_supervise_row">＋ 添加子任务</el-button>
      <template #footer>
        <el-button @click="supervise_visible = false">取消</el-button>
        <el-button type="primary" :loading="supervise_submitting" @click="handle_supervise">
          开始并行执行
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* ============ 页面骨架：单列详情，不再有列表与抽屉 ============ */
.task-page {
  max-width: 980px;
  margin: 0 auto;
  padding: 16px 24px 40px;
}

.task-page__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding-bottom: 12px;
}
.bar__left {
  display: flex;
  align-items: baseline;
  gap: 12px;
  min-width: 0;
}
.bar__back {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}
.bar__back:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.bar__title {
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}
.bar__id {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.bar__acts {
  display: flex;
  align-items: center;
  gap: 6px;
}
.bar__btn {
  height: 30px;
  min-width: 30px;
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}
.bar__btn--wide {
  padding: 0 12px;
}
.bar__btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.bar__btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.task-page__error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
  padding: 8px 12px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  font-size: 12px;
  color: var(--st-error, #ff5a47);
}
.task-page__error button {
  flex: none;
  height: 26px;
  padding: 0 10px;
  border: 1px solid currentColor;
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font: inherit;
  color: inherit;
  cursor: pointer;
}
.task-page__state {
  padding: 48px 0;
  text-align: center;
  font-size: 14px;
  color: var(--text-3, #9b9b9b);
}
.task-page__empty {
  padding: 64px 0;
  text-align: center;
  color: var(--text-2, #b4b4b4);
}
.task-page__empty p {
  margin: 0 0 12px;
  font-size: 14px;
}
.task-page__empty button {
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font: inherit;
  font-size: 13px;
  color: var(--text, #ececec);
  cursor: pointer;
}

.task-page__body {
  padding-top: 8px;
}

/* ============ 状态行 ============ */
.status-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 0 4px;
  flex-wrap: wrap;
}
.status-row__mode {
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  font-size: 12px;
  line-height: 20px;
  color: var(--text-2, #b4b4b4);
}
.status-row__muted {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 阶段徽标（V6：只读后端 stage；缺失不渲染） */
.stage-badge {
  flex: none;
  padding: 1px 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2, #2b2b2b);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-3, #9b9b9b);
}
.stage-badge--person {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}
.stage-badge--working {
  background: var(--st-running-tint, rgba(47, 208, 138, 0.15));
  color: var(--st-running, #2fd08a);
}
.stage-badge--ended {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}
.stage-badge--idle {
  background: var(--st-idle-tint, rgba(102, 124, 141, 0.16));
  color: var(--st-idle, #667c8d);
}

/* person/recovery：重新执行 */
.recovery {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: var(--radius-lg, 12px);
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  border: 1px solid color-mix(in srgb, var(--st-waiting, #e3a72f) 38%, transparent);
}
.recovery__body {
  min-width: 0;
}
.recovery__label {
  font-size: 12px;
  font-weight: 600;
  color: var(--st-waiting, #e3a72f);
}
.recovery__text {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text, #ececec);
}
.recovery__error {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--st-error, #ff5a47);
  overflow-wrap: anywhere;
}
.recovery__act {
  flex: none;
  height: 28px;
  padding: 0 12px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
  cursor: pointer;
}
.recovery__act:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.recovery__act:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

/* 字段栏：两列 */
.fields {
  display: grid;
  grid-template-columns: 1fr 1fr 1fr;
  gap: 8px 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.field--wide {
  grid-column: 1 / -1;
}
.field {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  min-width: 0;
}
.field span {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.field b {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  font-weight: 500;
  color: var(--text, #ececec);
}

/* 预算 */
.budget {
  padding: 12px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.budget__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.budget__head b {
  font-weight: 500;
  color: var(--text-2, #b4b4b4);
  font-variant-numeric: tabular-nums;
}
.budget__pct {
  margin-left: 4px;
  color: var(--text-3, #9b9b9b);
}
.budget__bar {
  height: 4px;
  margin-top: 6px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.budget__bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--accent, #ececec);
}
.budget__bar i.is-warn {
  background: var(--st-waiting, #e3a72f);
}
.budget__bar i.is-over {
  background: var(--st-error, #ff5a47);
}
.budget__warn {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--st-waiting, #e3a72f);
}
.budget__over {
  margin: 6px 0 0;
  font-size: 12px;
  font-weight: 500;
  color: var(--st-error, #ff5a47);
}

/* 实时进度 */
.live {
  padding: 12px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.live__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.live__head b {
  color: var(--text-2, #b4b4b4);
  font-weight: 500;
}
.live__bar {
  height: 4px;
  margin-top: 6px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.live__bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--accent, #ececec);
  transition: width 200ms ease;
}

/* 分区标题 */
.sect-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: 12px 0 8px;
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
  text-align: left;
}
.sect-head__right {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-weight: 400;
}
.sect-head__caret {
  font-size: 14px;
  color: var(--text-3, #9b9b9b);
}

/* 计划 */
.plan-block {
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  padding-bottom: 8px;
}
.plan-block__body {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.plan-step {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  gap: 8px;
  padding: 6px 0;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.plan-step:first-child {
  border-top: none;
}
.plan-step__no {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.plan-step__desc {
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-2, #b4b4b4);
}
.plan-step__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 3px;
}
.tag {
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.muted {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 步骤 */
.steps {
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  padding-bottom: 12px;
}
.step-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  background: var(--surface, #262626);
}
.step-row__body {
  min-width: 0;
}
.step-row__desc {
  font-size: 13px;
  line-height: 1.5;
  color: var(--text, #ececec);
}
.step-row__meta {
  display: flex;
  gap: 10px;
  margin-top: 3px;
}
.steps__empty {
  padding: 10px 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}

/* 结果 / 错误 */
.result,
.failure {
  margin-top: 12px;
  padding: 10px 12px;
  border-radius: var(--radius-lg, 12px);
}
.result {
  background: var(--surface, #262626);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.result__label,
.failure__label {
  display: block;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}
.result p,
.failure p {
  margin: 4px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.failure {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  border: 1px solid color-mix(in srgb, var(--st-error, #ff5a47) 38%, transparent);
}
.failure__label,
.failure p {
  color: var(--st-error, #ff5a47);
}

.budget-stop {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: var(--radius-lg, 12px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  border: 1px solid color-mix(in srgb, var(--st-error, #ff5a47) 38%, transparent);
  font-size: 13px;
  color: var(--text, #ececec);
}
.budget-stop__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.budget-stop__head p {
  margin: 0;
  font-weight: 600;
  color: var(--st-error, #ff5a47);
}
.budget-stop__summary {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 140px;
  overflow-y: auto;
}
.budget-stop__summary--muted {
  color: var(--text-3, #9b9b9b);
}
.budget-stop button {
  flex: none;
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
  cursor: pointer;
}

.reply {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.reply :deep(.el-input) {
  flex: 1;
}

/* 会话出处 */
.sess {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  margin: 20px 0 0;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.sess .mono {
  font-family: var(--font-mono);
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}
.sess__hint {
  color: var(--text-3, #9b9b9b);
}

.supervise__hint {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}
.supervise__row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.supervise__index {
  width: 20px;
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

@media (max-width: 640px) {
  .task-page {
    padding: 12px 12px 32px;
  }
  .fields {
    grid-template-columns: 1fr 1fr;
  }
  .bar__title {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .live__bar i,
  .sect-head,
  .reply :deep(.el-button) {
    transition: none;
  }
}
</style>
