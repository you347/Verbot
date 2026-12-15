<script setup lang="ts">
/**
 * 本文件用途：SE-5 右侧非模态任务详情抽屉（query `?task=` 驱动，刷新可恢复）。
 * 依据：SE-5 卡动作 3 —— 可 pin、Esc 关闭、overlay 不挤主布局宽度、
 *       steps/logs 懒加载（打开才拉，summary 态不预取）。
 * 边界：不改主容器 width / 不设全屏遮罩；z-index 低于既有 scrim(79) 与 PET 浮窗；
 *       数据只走既有 GET /tasks/{id}，不新增 IPC/依赖。
 * 能力保全（任务详情整页下线后）：原 /tasks/:id 页独有的「拆解执行 / 重新执行(person/recovery) /
 *       重试 / 等待输入回复 / token 预算」迁到本抽屉，按抽屉自己的 detail 操作，不与中栏当前任务抢状态。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { useRouter } from 'vue-router'
import {
  confirmTeamPlan,
  decomposeTask,
  getTask,
  proposeTeamPlan,
  retryTask,
  startTeamRun,
  submitTaskInput,
  superviseTask,
  stageGroup,
  stageLabel,
  type SubtaskSpec,
  type TaskDecomposeSubtask,
  type TaskDetail,
  type TaskStep,
  type TeamPlanConfirmMember,
  type TeamPlanMember,
  type TeamPlanV1,
  type TeamPlanWriteScope
} from '@/api/task'
import {
  createTeamTemplate,
  getTeamTemplate,
  listTeamTemplates,
  markTeamTemplateUsed,
  type TeamTemplateItem
} from '@/api/teamTemplate'
import { ApiError } from '@/api/request'
import { isRetryableJobState, isTerminalJobState, jobStateLabel, type JobPublic } from '@/api/job'
import { useAgentStore } from '@/stores/agent'
import { useEventTraceStore } from '@/stores/eventTrace'
import { useJobStore } from '@/stores/job'
import { useImeEnter } from '@/composables/useImeEnter'
import { status_meta } from '@/utils/status'
import JobOutput from './JobOutput.vue'
import SwitchHost from '@/components/ui/SwitchHost.vue'
import {
  normalize_verification,
  verification_index_from_events,
  verification_view,
  type VerificationRef,
  type VerificationView
} from './verification'

const props = defineProps<{ task_id: number | null }>()
const emit = defineEmits<{ close: [] }>()

const router = useRouter()
const agent_store = useAgentStore()
const ime = useImeEnter()

const detail = ref<TaskDetail | null>(null)
const loading = ref(false)
const error = ref('')
/** 自动拆解失败原因（持久展示；切换任务时清空） */
const decompose_error = ref('')
const pinned = ref(false)
const cache = new Map<number, TaskDetail>()

/* ------------- H3B-F：后台任务（独立 JobStore；仅按 task_id 拉取/引用） ------------- */

const job_store = useJobStore()
/** 当前展开输出的 Job ID（null=未展开；切换任务时收起） */
const job_output_id = ref<string | null>(null)
/** 人工重试会创建新 Job 并重复副作用，确认文案与 JobOutput 保持一致 */
const JOB_RETRY_CONFIRM_MESSAGE =
  '将创建新后台任务并重新执行，可能重复副作用。原 Job 保持不变，确定继续？'

/** 本任务的后台 Job（created_at DESC；不含其它任务） */
const task_jobs = computed(() => job_store.jobsForTask(props.task_id))
const job_task_error = computed(() => job_store.taskErrorOf(props.task_id))

function fmt_bytes(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (!Number.isFinite(n) || n <= 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}

function toggle_job_output(job_id: string): void {
  job_output_id.value = job_output_id.value === job_id ? null : job_id
}

/** 取消按钮文案（awaiting 确认时明确「等待确认」，不冒充已停止） */
function job_cancel_label(job: JobPublic): string {
  const view = job_store.cancelViewOf(job.job_id)
  switch (view?.state) {
    case 'requesting':
      return '提交中…'
    case 'cancel_requested':
      return '等待确认'
    case 'cancelled':
      return '已停止'
    case 'cancel_failed':
      return '重试取消'
    default:
      return job.state === 'cancel_requested' ? '等待确认' : '取消'
  }
}

function job_cancel_disabled(job: JobPublic): boolean {
  if (isTerminalJobState(job.state) || job.state === 'cancel_requested') return true
  const view = job_store.cancelViewOf(job.job_id)
  return view?.state === 'requesting' || view?.state === 'cancel_requested'
}

/** 仅服务端确认 cancelled 才显示「已安全停止」 */
function job_safe_stopped(job: JobPublic): boolean {
  return job_store.isCancelConfirmed(job.job_id)
}

function job_cancel_pending(job: JobPublic): boolean {
  const view = job_store.cancelViewOf(job.job_id)
  return view?.state === 'cancel_requested'
}

function job_cancel_error(job: JobPublic): string {
  const view = job_store.cancelViewOf(job.job_id)
  return view?.state === 'cancel_failed' ? view.error || '取消未确认' : ''
}

async function handle_job_cancel(job: JobPublic): Promise<void> {
  if (job_cancel_disabled(job)) return
  await job_store.cancelJob(job.job_id)
}

/** 仅 failed/timed_out 展示；确认重复副作用后由 Store 单飞提交 */
async function handle_job_retry(job: JobPublic): Promise<void> {
  if (!isRetryableJobState(job.state) || job_store.isJobRetrying(job.job_id)) return
  try {
    await ElMessageBox.confirm(JOB_RETRY_CONFIRM_MESSAGE, '确认重试后台任务', {
      confirmButtonText: '确认重试',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  const result = await job_store.retryJob(job.job_id)
  if (result) {
    job_output_id.value = result.job.job_id
    ElMessage.success(`已创建新后台任务（重试层数 ${result.retry_depth}）`)
  }
}

const meta = computed(() => status_meta(detail.value?.status ?? ''))

const steps = computed<TaskStep[]>(() =>
  [...(detail.value?.steps ?? [])].sort((a, b) => a.step_order - b.step_order)
)

/* ------------- R-11：写后校验证据（既有 canonical 事件，只读；不改任务状态） ------------- */

const event_trace = useEventTraceStore()
const trace_state = computed(() => event_trace.state_of(props.task_id))
const verification_by_step = computed(() =>
  verification_index_from_events(trace_state.value.events)
)

/**
 * 抽屉打开/切换任务时确保事件已发起加载（store 自带 loading/冷却守卫，重复调用无副作用）。
 * 事件接口不可用时 store 静默降级，本抽屉仍正常展示 TaskDetail（证据区不渲染）。
 */
watch(
  () => props.task_id,
  (id) => {
    job_output_id.value = null
    if (id != null) {
      void event_trace.load(id)
      // H3B-F：抽屉打开/切换任务时按 task_id 拉取后台任务（Job 不进 TaskStore）
      void job_store.fetchJobs(id)
    }
  },
  { immediate: true }
)

/** 校验视图：优先 canonical 事件（按 step_order），回退 TaskStep.verification；无则 null */
const verification_views = computed(() => {
  const map = new Map<number, VerificationView>()
  for (const step of steps.value) {
    const raw =
      verification_by_step.value.get(step.step_order) ??
      normalize_verification(step.verification)
    const view = verification_view(raw)
    if (view) map.set(step.step_order, view)
  }
  return map
})

function verification_of(step: TaskStep): VerificationView | null {
  return verification_views.value.get(step.step_order) ?? null
}
function verify_label(step: TaskStep): string {
  return verification_of(step)?.label ?? ''
}
function verify_tone(step: TaskStep): string {
  return verification_of(step)?.tone ?? 'neutral'
}
function verify_reason(step: TaskStep): string {
  return verification_of(step)?.reason ?? ''
}
function verify_refs(step: TaskStep): VerificationRef[] {
  return verification_of(step)?.refs ?? []
}
function verify_blocks(step: TaskStep): boolean {
  return verification_of(step)?.blocks_completion === true
}

/* ------------- R-02：计划 vs 实际（只读 task_plan_steps 对账，不塞 JobStore） ------------- */

/** 已落库计划（打算怎么做） */
const plan_steps = computed(() => detail.value?.plan_steps ?? [])
/** 对账（实际做到哪；null=尚未对账，不伪造） */
const plan_progress = computed(() => detail.value?.plan_progress ?? null)

/** 按 order 索引对账行；extra 行没有计划 order 时不会覆盖计划步骤 */
const plan_status_by_order = computed(() => {
  const map = new Map<number, { status: string; evidence_step_order?: number | null }>()
  for (const row of plan_progress.value?.steps ?? []) {
    const order = Number(row.order)
    if (!Number.isFinite(order) || order <= 0) continue
    if (row.status === 'extra') continue
    map.set(order, row)
  }
  return map
})

/** 计划步骤 + 实际状态（无对账行时 status=pending，但上方会标明「尚未对账」） */
const plan_rows = computed(() =>
  plan_steps.value.map((step, index) => {
    const order = Number(step.order ?? index + 1)
    const progress = plan_status_by_order.value.get(order)
    return {
      order,
      description: step.description,
      tool: step.tool ?? 'none',
      status: progress?.status ?? 'pending',
      evidence_step_order: progress?.evidence_step_order ?? null
    }
  })
)

/** 计划外的实际步骤（extra，尽力匹配，不伪造映射） */
const extra_rows = computed(() =>
  (plan_progress.value?.steps ?? []).filter((row) => row.status === 'extra')
)

/** 进度按实际状态计算（done/skipped/failed），不用计划步数（V-7） */
const plan_percent = computed(() => Number(plan_progress.value?.percent ?? 0))
const plan_settled = computed(() => {
  const p = plan_progress.value
  return p ? p.done + p.skipped + p.failed : 0
})

function fmt_time(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString('zh-CN', { hour12: false })
}

function fmt_duration(ms: number | null | undefined): string {
  const n = Number(ms ?? 0)
  if (!Number.isFinite(n) || n <= 0) return ''
  return n >= 1000 ? `${(n / 1000).toFixed(1)}s` : `${Math.round(n)}ms`
}

function error_text(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

watch(
  () => props.task_id,
  async (id) => {
    decompose_error.value = ''
    if (id == null) {
      detail.value = null
      error.value = ''
      loading.value = false
      return
    }
    const cached = cache.get(id)
    if (cached) {
      detail.value = cached
      error.value = ''
      return
    }
    loading.value = true
    error.value = ''
    try {
      const data = await getTask(id)
      cache.set(id, data)
      if (props.task_id === id) detail.value = data
    } catch (err: unknown) {
      if (props.task_id === id) {
        detail.value = null
        error.value = error_text(err)
      }
    } finally {
      if (props.task_id === id) loading.value = false
    }
  },
  { immediate: true }
)

/* ------------- 能力保全：按抽屉自己的 detail 操作（不与中栏当前任务抢状态） ------------- */

const agent_options = computed(() =>
  agent_store.agents.map((a) => ({ label: a.name, value: a.id }))
)

const RUNNING_STATUSES = ['created', 'planning', 'executing', 'waiting_input', 'retrying', 'paused']
const budget_stopped = computed(() => detail.value?.budget_exceeded === true)
const task_stage = computed(() => detail.value?.stage ?? null)
/** 终态可重试；预算叫停不提供重试（没有改预算的接口，点了也没用） */
const can_retry = computed(
  () =>
    !!detail.value &&
    !budget_stopped.value &&
    ['error', 'cancelled', 'done'].includes(String(detail.value.status))
)
/** person/recovery：执行进程失联，提供「重新执行」（复用 retry 接口） */
const needs_recovery = computed(
  () => task_stage.value === 'person/recovery' && !budget_stopped.value
)
/** person/answer：与等待输入同源，复用回复框 */
const person_answer = computed(
  () => task_stage.value === 'person/answer' && !budget_stopped.value
)
const waiting_input = computed(
  () => detail.value?.status === 'waiting_input' && !budget_stopped.value
)
/** 只有顶层任务可拆解（子任务不再二次拆分） */
const can_supervise = computed(() => !!detail.value && detail.value.parent_task_id == null)
/** 是否仍在执行（决定重试/拆解之外要不要提示「执行中」） */
const is_running = computed(
  () => !!detail.value && RUNNING_STATUSES.includes(String(detail.value.status))
    && String(detail.value.status) !== 'paused'
)

const budget_pct = computed(() => {
  const limit = detail.value?.token_budget ?? 0
  if (!limit || limit <= 0) return 0
  const used = detail.value?.tokens_used ?? 0
  return Math.min(100, Math.round((used / limit) * 100))
})
const budget_tone = computed(() => {
  if (budget_pct.value >= 100) return 'is-over'
  if (budget_pct.value >= 80) return 'is-warn'
  return ''
})

function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

/** 动作后刷新抽屉自己的详情（同步 cache，避免下次打开读到旧态） */
async function refresh_detail(): Promise<void> {
  const id = props.task_id
  if (id == null) return
  try {
    const data = await getTask(id)
    cache.set(id, data)
    if (props.task_id === id) detail.value = data
  } catch {
    // 刷新失败保留旧详情，不吞掉已成功的动作提示
  }
}

/* 重试 / 重新执行（person/recovery 复用 retry 接口） */
const rerun_submitting = ref(false)
const rerun_error = ref('')
async function handle_rerun(): Promise<void> {
  const task = detail.value
  if (!task || rerun_submitting.value) return
  rerun_submitting.value = true
  rerun_error.value = ''
  try {
    await retryTask(task.id)
    ElMessage.success(needs_recovery.value ? '已发起重新执行' : '已发起重试')
    await refresh_detail()
  } catch (err) {
    rerun_error.value = error_text(err)
    ElMessage.error(rerun_error.value)
  } finally {
    rerun_submitting.value = false
  }
}

/* 等待输入 / person/answer 回复 */
const reply_text = ref('')
const reply_submitting = ref(false)
async function handle_reply(): Promise<void> {
  const task = detail.value
  const content = reply_text.value.trim()
  if (!task || !content || reply_submitting.value) return
  reply_submitting.value = true
  try {
    await submitTaskInput(task.id, { content, input_type: 'text' }, { silent: true })
    reply_text.value = ''
    ElMessage.success('已回复，等待 Agent 继续执行')
    await refresh_detail()
  } catch (err) {
    const code = err instanceof ApiError ? err.code : -1
    if (code === 40001 || code === 40401 || code === 400 || code === 404) {
      // 挂起的运行上下文已不在：提示「已无法续写」并刷新详情，不重试
      ElMessage.warning('该任务已无法续写')
      await refresh_detail()
    } else {
      ElMessage.error(error_text(err))
    }
  } finally {
    reply_submitting.value = false
  }
}
/** 中文选字安全：回复框 Enter 只在真正想提交时才算提交 */
function on_reply_keydown(event: Event | KeyboardEvent): void {
  if (!(event instanceof KeyboardEvent)) return
  if (event.key !== 'Enter' || ime.is_ime_busy(event)) return
  void handle_reply()
}

/** 拆解弹窗行：agent_id/description/depends_on 是执行参数；reason 仅展示自动拆解理由 */
interface SuperviseRow {
  agent_id: number | null
  description: string
  depends_on: number[]
  reason: string
}

/** 空行（手工填写 / 自动拆解失败回退共用） */
function blank_supervise_row(): SuperviseRow {
  return { agent_id: null, description: '', depends_on: [], reason: '' }
}

/** 过滤完整行，并给出「原下标 → 提交下标」映射（用于过滤/删行后的依赖重映射） */
function valid_rows_from(source: SuperviseRow[]): {
  rows: SuperviseRow[]
  index_map: Map<number, number>
} {
  const rows: SuperviseRow[] = []
  const index_map = new Map<number, number>()
  source.forEach((row, index) => {
    if (row.agent_id !== null && row.description.trim().length > 0) {
      index_map.set(index, rows.length)
      rows.push(row)
    }
  })
  return { rows, index_map }
}

function collect_valid_rows(): { rows: SuperviseRow[]; index_map: Map<number, number> } {
  return valid_rows_from(supervise_rows.value)
}

/**
 * 依赖只保留「前序有效行」，天然无环。
 * index_map 为空时按当前下标处理（手工编辑）；自动拆解/过滤后必须传映射。
 */
function remap_dependencies(
  row: SuperviseRow,
  row_index: number,
  index_map?: Map<number, number>
): number[] {
  const mapped = row.depends_on
    .map((dep) => (index_map ? index_map.get(dep) : dep))
    .filter((dep): dep is number => dep !== undefined && Number.isInteger(dep) && dep >= 0 && dep < row_index)
  return Array.from(new Set(mapped))
}

/* 拆解执行 · 多 Agent 并行（原任务详情整页独有能力，迁到抽屉） */
const supervise_visible = ref(false)
const supervise_submitting = ref(false)
const supervise_rows = ref<SuperviseRow[]>([])
function open_supervise(): void {
  if (!detail.value) return
  if (agent_store.agents.length === 0) {
    void agent_store.fetchAgents({ page: 1, size: 100 }).catch(() => undefined)
  }
  supervise_rows.value = [blank_supervise_row(), blank_supervise_row()]
  supervise_visible.value = true
}
function add_supervise_row(): void {
  supervise_rows.value.push(blank_supervise_row())
}
function remove_supervise_row(index: number): void {
  if (supervise_rows.value.length <= 2) {
    ElMessage.warning('至少保留 2 个子任务')
    return
  }
  supervise_rows.value.splice(index, 1)
  // 删行后：指向被删行的依赖丢弃，指向其后行的依赖下标前移，且只保留前序依赖
  supervise_rows.value.forEach((row, current) => {
    row.depends_on = Array.from(
      new Set(
        row.depends_on
          .filter((dep) => dep !== index)
          .map((dep) => (dep > index ? dep - 1 : dep))
      )
    ).filter((dep) => Number.isInteger(dep) && dep >= 0 && dep < current)
  })
}
async function handle_supervise(): Promise<void> {
  const parent = detail.value
  if (!parent) return
  const { rows, index_map } = collect_valid_rows()
  if (rows.length < 2) {
    ElMessage.warning('至少填写 2 个完整的子任务（执行 Agent + 描述）')
    return
  }
  supervise_submitting.value = true
  try {
    const subtasks: SubtaskSpec[] = rows.map((row, index) => {
      const depends_on = remap_dependencies(row, index, index_map)
      const spec: SubtaskSpec = {
        agent_id: row.agent_id as number,
        description: row.description.trim()
      }
      if (depends_on.length) spec.depends_on = depends_on
      return spec
    })
    const result = await superviseTask(parent.id, { subtasks })
    supervise_visible.value = false
    ElMessage.success(
      `已拆解为 ${result.subtasks.length} 个子任务，并行执行中（进度见工作台「多 Agent 并发状态」）`
    )
    await refresh_detail()
  } catch {
    // 失败由 request.ts 统一提示
  } finally {
    supervise_submitting.value = false
  }
}

/* 自动拆解 · Stage A（WB-7A）：只生成候选方案，用户确认后才走 supervise */
const decompose_loading = ref(false)

/** 依赖下标展示（UI 用 1 起编号，仅作方案摘要） */
function depends_label(row: SuperviseRow): string {
  return row.depends_on.map((index) => `#${index + 1}`).join('、')
}

/** 自动拆解失败：回退到手工填写（已打开弹窗时不覆盖用户正在编辑的行） */
function fallback_to_manual(): void {
  if (!supervise_visible.value) {
    supervise_rows.value = [blank_supervise_row(), blank_supervise_row()]
    supervise_visible.value = true
  }
}

async function handle_decompose(): Promise<void> {
  const task = detail.value
  if (!task || decompose_loading.value) return
  decompose_loading.value = true
  decompose_error.value = ''
  try {
    if (agent_store.agents.length === 0) {
      // 目录只影响下拉框可读性；拉取失败不阻塞（后端仍按库内目录生成）
      await agent_store.fetchAgents({ page: 1, size: 100 }).catch(() => undefined)
    }
    const data = await decomposeTask(task.id, { max_subtasks: 3 })
    // 抽屉已切换到其它任务时丢弃结果，避免把方案填到错误任务上
    if (props.task_id !== task.id || detail.value?.id !== task.id) return
    const rows: SuperviseRow[] = (data.subtasks ?? []).map((item: TaskDecomposeSubtask) => ({
      agent_id: typeof item.agent_id === 'number' ? item.agent_id : null,
      description: String(item.description ?? '').trim(),
      depends_on: Array.isArray(item.depends_on)
        ? item.depends_on.filter((index) => Number.isInteger(index) && index >= 0)
        : [],
      reason: String(item.reason ?? '').trim()
    }))
    // LLM 的 depends_on 是原始下标：按过滤后的行重映射，且只保留前序依赖（保证无环）
    const { rows: usable, index_map } = valid_rows_from(rows)
    if (usable.length < 2) {
      throw new Error('返回的方案不足 2 个完整子任务')
    }
    usable.forEach((row, index) => {
      row.depends_on = remap_dependencies(row, index, index_map)
    })
    supervise_rows.value = usable
    supervise_visible.value = true
    ElMessage.success(`已生成 ${usable.length} 个子任务方案；可编辑，确认后才开始并行执行`)
  } catch (err) {
    if (props.task_id !== task.id) return
    const message = error_text(err)
    decompose_error.value = message
    const tip = message.startsWith('自动拆解') ? message : `自动拆解失败：${message}`
    ElMessage.error(`${tip}。已回退手工填写，可重试或直接编辑。`)
    fallback_to_manual()
  } finally {
    decompose_loading.value = false
  }
}

function go_usage(): void {
  void router.push('/usage')
}

/* -------------------------------------------------------------------------- */
/* 团队方案（WB-14 Stage C1）：入口仅 VITE_TEAM_ENABLED === 'true' 显示          */
/* -------------------------------------------------------------------------- */

/** 只读环境变量（不改 env.d.ts 冻结类型；本卡白名单仅 task.ts/TaskDrawer.vue） */
const team_flag = (import.meta.env as unknown as Record<string, string | undefined>)
  .VITE_TEAM_ENABLED
const team_enabled = team_flag === 'true'

/** 团队成员编辑行（与 team_plan_v1.members 字段一一对应） */
interface TeamPlanRow {
  key: string
  role: string
  agent_id: number | null
  description: string
  depends_on: string[]
  budget: number
  tool_allowlist_text: string
  permission_mode: string
  isolation: string
  write_scope: TeamPlanWriteScope | null
  critical: boolean
}

/** team_plan_v1 → 可编辑成员行（提议结果与模板加载共用同一映射，避免两套字段口径） */
function team_rows_from_plan(plan: TeamPlanV1): TeamPlanRow[] {
  return (plan.members ?? []).map((member) => ({
    key: String(member.key ?? ''),
    role: String(member.role ?? ''),
    agent_id: typeof member.agent_id === 'number' ? member.agent_id : null,
    description: String(member.description ?? ''),
    depends_on: Array.isArray(member.depends_on) ? [...member.depends_on] : [],
    budget: typeof member.budget === 'number' && member.budget > 0 ? member.budget : 0,
    tool_allowlist_text: Array.isArray(member.tool_allowlist)
      ? member.tool_allowlist.join(', ')
      : '',
    permission_mode: typeof member.permission_mode === 'string' ? member.permission_mode : '',
    isolation: typeof member.isolation === 'string' && member.isolation ? member.isolation : 'shared',
    write_scope: (member.write_scope as TeamPlanWriteScope | null) ?? null,
    critical: member.critical === true
  }))
}

const team_visible = ref(false)
const team_loading = ref(false)
const team_submitting = ref(false)
const team_error = ref('')
const team_instruction = ref('')
const team_brief = ref('')
const team_remaining_budget = ref<number | null>(null)
const team_rows = ref<TeamPlanRow[]>([])
const team_confirmed = ref<TeamPlanConfirmMember[] | null>(null)
const team_running = ref(false)
const team_run_state = ref('')

/* 团队模板（WB-19）：保存/加载只填预览，确认仍走既有 confirmTeamPlan */
const team_templates = ref<TeamTemplateItem[]>([])
const team_templates_loading = ref(false)
const team_template_id = ref<number | null>(null)
const team_template_name = ref('')
const team_template_description = ref('')
const team_template_saving = ref(false)
const team_template_loading = ref(false)

function open_team_plan(): void {
  if (!detail.value) return
  if (agent_store.agents.length === 0) {
    void agent_store.fetchAgents({ page: 1, size: 100 }).catch(() => undefined)
  }
  team_visible.value = true
  team_confirmed.value = null
  team_run_state.value = ''
  team_error.value = ''
  void load_team_templates()
  void handle_team_propose()
}

/** 提议（零副作用）：生成 2~4 名成员草案，失败保留弹窗可重试/手工调整 */
async function handle_team_propose(): Promise<void> {
  const task = detail.value
  if (!task || team_loading.value || team_submitting.value) return
  team_loading.value = true
  team_error.value = ''
  try {
    const data = await proposeTeamPlan(task.id, {
      instruction: team_instruction.value.trim() || null
    })
    // 抽屉已切换到其它任务时丢弃结果，避免把方案填到错误任务上
    if (props.task_id !== task.id || detail.value?.id !== task.id) return
    team_remaining_budget.value = data.remaining_budget ?? null
    team_confirmed.value = null
    team_run_state.value = ''
    team_brief.value = String(data.team_plan.brief ?? '')
    const rows: TeamPlanRow[] = team_rows_from_plan(data.team_plan)
    if (rows.length < 2) {
      throw new Error('返回的团队方案不足 2 名成员')
    }
    team_rows.value = rows
  } catch (err) {
    if (props.task_id !== task.id) return
    team_error.value = error_text(err)
  } finally {
    team_loading.value = false
  }
}

/** 依赖候选：仅其它成员 key（AI 生成 + 用户编辑后仍交给 Java 权威校验） */
function team_dep_options(row: TeamPlanRow): string[] {
  return team_rows.value.filter((item) => item.key !== row.key).map((item) => item.key)
}

function parse_tool_list(text: string): string[] {
  return Array.from(
    new Set(
      text
        .split(/[,，\s]+/)
        .map((item) => item.trim())
        .filter((item) => item.length > 0)
    )
  )
}

function team_payload_members(): TeamPlanMember[] {
  return team_rows.value.map((row) => ({
    key: row.key,
    role: row.role.trim(),
    agent_id: row.agent_id as number,
    description: row.description.trim(),
    depends_on: row.depends_on,
    budget: row.budget,
    tool_allowlist: parse_tool_list(row.tool_allowlist_text),
    permission_mode: row.permission_mode || null,
    isolation: row.isolation,
    write_scope: row.write_scope,
    critical: row.critical
  }))
}

/** 确认（一次事务建成员）：仅此处调 confirmTeamPlan；同一方案重放幂等 */
async function handle_team_confirm(): Promise<void> {
  const task = detail.value
  if (!task || team_submitting.value) return
  if (team_rows.value.length < 2) {
    ElMessage.warning('至少保留 2 名成员')
    return
  }
  if (
    team_rows.value.some(
      (row) => row.agent_id === null || !row.role.trim() || !row.description.trim() || row.budget <= 0
    )
  ) {
    ElMessage.warning('请补全每名成员的 Agent / 角色 / 描述与正预算')
    return
  }
  team_submitting.value = true
  team_error.value = ''
  try {
    const result = await confirmTeamPlan(task.id, {
      team_plan: {
        version: 'team_plan_v1',
        brief: team_brief.value.trim(),
        members: team_payload_members()
      }
    })
    if (props.task_id !== task.id) return
    team_confirmed.value = result.members
    ElMessage.success(
      result.replayed
        ? '团队方案此前已确认（重放，未重复创建）'
        : `已创建 ${result.members.length} 名团队成员，等待团队执行`
    )
    await refresh_detail()
  } catch (err) {
    if (props.task_id !== task.id) return
    team_error.value = error_text(err)
  } finally {
    team_submitting.value = false
  }
}

/** 确认后启动团队执行（WB-15）：只调度已建成员 run，不新建实体；幂等 */
async function handle_team_start(): Promise<void> {
  const task = detail.value
  if (!task || team_running.value) return
  if (!team_confirmed.value || team_confirmed.value.length === 0) {
    ElMessage.warning('请先确认组建团队')
    return
  }
  team_running.value = true
  team_error.value = ''
  try {
    const result = await startTeamRun(task.id)
    if (props.task_id !== task.id) return
    team_run_state.value = String(result.team_run_state || '')
    ElMessage.success(
      result.idempotent ? '团队已在执行中' : '团队执行已启动，进度见「多 Agent 并发状态」'
    )
    await refresh_detail()
  } catch (err) {
    if (props.task_id !== task.id) return
    team_error.value = error_text(err)
  } finally {
    team_running.value = false
  }
}

/* -------------------------------------------------------------------------- */
/* 团队模板（WB-19）：保存已确认方案 / 从模板加载到预览，确认仍走既有 confirm      */
/* -------------------------------------------------------------------------- */

/** 拉取个人模板列表（owner-only；失败静默，不阻塞组建团队主流程） */
async function load_team_templates(): Promise<void> {
  if (!team_enabled) return
  team_templates_loading.value = true
  try {
    const page = await listTeamTemplates({ page: 1, size: 20 })
    team_templates.value = Array.isArray(page.records) ? page.records : []
  } catch {
    // 辅助数据：保留上次列表，不把模板错误混入团队方案错误
  } finally {
    team_templates_loading.value = false
  }
}

/** 确认成功后保存为个人模板（服务端读该任务 team_plan 快照，不提交 plan） */
async function handle_team_save_template(): Promise<void> {
  const task = detail.value
  if (!task || team_template_saving.value) return
  if (!team_confirmed.value || team_confirmed.value.length === 0) {
    ElMessage.warning('请先确认组建团队')
    return
  }
  const name = team_template_name.value.trim()
  if (!name) {
    ElMessage.warning('请填写模板名称')
    return
  }
  team_template_saving.value = true
  team_error.value = ''
  try {
    const result = await createTeamTemplate({
      task_id: task.id,
      name,
      description: team_template_description.value.trim() || null
    })
    if (props.task_id !== task.id) return
    team_template_name.value = ''
    team_template_description.value = ''
    ElMessage.success(`模板「${result.name}」已保存`)
    await load_team_templates()
  } catch (err) {
    if (props.task_id !== task.id) return
    team_error.value = error_text(err)
  } finally {
    team_template_saving.value = false
  }
}

/**
 * 从模板加载：只填入成员/预算/依赖/brief 到预览（可编辑），不确认、不执行。
 * 用户仍需点击「确认组建（创建子任务）」走既有 confirmTeamPlan。
 */
async function handle_team_load_template(template_id: number): Promise<void> {
  const task = detail.value
  if (!task || team_template_loading.value) return
  team_template_loading.value = true
  team_error.value = ''
  try {
    const result = await getTeamTemplate(template_id)
    if (props.task_id !== task.id) return
    const rows = team_rows_from_plan(result.plan)
    if (rows.length < 2) {
      throw new Error('模板计划不足 2 名成员')
    }
    team_template_id.value = result.id
    team_brief.value = String(result.plan.brief ?? result.brief ?? '')
    team_rows.value = rows
    team_confirmed.value = null
    team_run_state.value = ''
    ElMessage.success('已加载模板，请检查/编辑后确认组建')
    // 使用计数仅统计；失败不影响已加载的预览
    void markTeamTemplateUsed(template_id)
      .then(() => load_team_templates())
      .catch(() => undefined)
  } catch (err) {
    if (props.task_id !== task.id) return
    team_error.value = error_text(err)
  } finally {
    team_template_loading.value = false
  }
}

function on_keydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || props.task_id == null) return
  if (event.defaultPrevented) return
  emit('close')
}

onMounted(() => window.addEventListener('keydown', on_keydown))
onBeforeUnmount(() => window.removeEventListener('keydown', on_keydown))
</script>

<template>
  <Teleport to="body">
    <aside
      v-if="task_id != null"
      class="se-drawer"
      :class="{ 'is-pinned': pinned }"
      data-se-drawer
      role="dialog"
      aria-modal="false"
      aria-label="任务详情抽屉"
    >
      <header class="se-drawer__head">
        <div class="se-drawer__title">
          任务详情
          <span class="se-drawer__id">#{{ task_id }}</span>
        </div>
        <div class="se-drawer__acts">
          <button
            type="button"
            class="se-drawer__icon"
            :aria-pressed="pinned"
            :title="pinned ? '取消固定' : '固定抽屉'"
            @click="pinned = !pinned"
          >{{ pinned ? '📌' : '📍' }}</button>
          <button type="button" class="se-drawer__icon" aria-label="关闭任务详情" @click="emit('close')">✕</button>
        </div>
      </header>

      <div class="se-drawer__body">
        <div v-if="loading" class="se-drawer__state">加载任务详情中…</div>
        <div v-else-if="error" class="se-drawer__state is-error">加载失败：{{ error }}</div>
        <template v-else-if="detail">
          <div class="se-drawer__summary">
            <div class="se-drawer__line se-drawer__line--title">{{ detail.title }}</div>
            <div class="se-drawer__meta">
              <span
                class="se-drawer__status"
                :style="{ color: meta.color, background: meta.tint }"
              >{{ meta.label }}</span>
              <span
                v-if="task_stage"
                class="se-drawer__stage"
                :class="`se-drawer__stage--${stageGroup(task_stage)}`"
              >{{ stageLabel(task_stage) }}</span>
              <span v-if="is_running" class="se-drawer__running">执行中</span>
              <span v-if="detail.started_at">开始 {{ fmt_time(detail.started_at) }}</span>
              <span v-if="detail.completed_at">结束 {{ fmt_time(detail.completed_at) }}</span>
            </div>
            <p v-if="detail.result_summary" class="se-drawer__result">{{ detail.result_summary }}</p>
            <p v-if="detail.error_message" class="se-drawer__error">{{ detail.error_message }}</p>
          </div>

          <!-- 能力保全：原 /tasks/:id 整页独有动作迁到抽屉，按抽屉自己的 detail 操作 -->
          <div
            v-if="can_supervise || can_retry || needs_recovery"
            class="se-drawer__actions"
            data-se-drawer-actions
          >
            <button
              v-if="can_supervise"
              type="button"
              class="se-drawer__act"
              title="把该任务拆成多个子任务并行执行"
              @click="open_supervise"
            >拆解执行</button>
            <button
              v-if="can_supervise"
              type="button"
              class="se-drawer__act"
              :class="{ 'is-loading': decompose_loading }"
              :disabled="decompose_loading"
              title="由 Leader 模型生成 2~4 个子任务方案，确认后才执行"
              data-wb7a-decompose
              @click="handle_decompose"
            >{{ decompose_loading ? '自动拆解中…' : '自动拆解' }}</button>
            <button
              v-if="can_supervise && team_enabled"
              type="button"
              class="se-drawer__act"
              title="由 Leader 提议 2~4 名成员，预览确认后创建团队子任务"
              data-wb14-team-plan
              @click="open_team_plan"
            >组建团队</button>
            <button
              v-if="can_retry || needs_recovery"
              type="button"
              class="se-drawer__act se-drawer__act--primary"
              :disabled="rerun_submitting"
              @click="handle_rerun"
            >{{ rerun_submitting ? '提交中…' : (needs_recovery ? '重新执行' : '重试') }}</button>
          </div>

          <!-- 自动拆解失败：持久展示原因，弹窗已回退为手工填写 -->
          <p v-if="decompose_error" class="se-drawer__error" data-wb7a-decompose-error>
            {{ decompose_error }}
          </p>

          <!-- person/recovery：执行进程失联说明（动作按钮在上方动作条） -->
          <div v-if="needs_recovery" class="se-drawer__recovery">
            <p class="se-drawer__recovery-text">
              执行进程已中断（stage=person/recovery），可重新执行本轮任务。
            </p>
            <p v-if="rerun_error" class="se-drawer__error">{{ rerun_error }}</p>
          </div>

          <!-- token 预算：设了才显示；budget_exceeded 直接读字段 -->
          <div v-if="detail.token_budget" class="se-drawer__budget">
            <div class="se-drawer__budget-head">
              <span>token 预算</span>
              <b>
                {{ fmt_tokens(detail.tokens_used) }} / {{ fmt_tokens(detail.token_budget) }}
                <span class="se-drawer__budget-pct">{{ budget_pct }}%</span>
              </b>
            </div>
            <div class="se-drawer__budget-bar">
              <i :class="budget_tone" :style="{ width: `${budget_pct}%` }" />
            </div>
            <p v-if="budget_stopped" class="se-drawer__budget-over">预算已用尽，无法在此续跑</p>
            <p v-else-if="budget_pct >= 80 && budget_pct < 100" class="se-drawer__budget-warn">
              已用超过 80%，接近上限。
            </p>
          </div>

          <!-- 预算叫停：没有挂起的图，回复无处可去，给明确的下一步 -->
          <div v-if="budget_stopped" class="se-drawer__budget-stop">
            <p>预算已用尽，本次执行已停止，结果以上方记录为准。</p>
            <button type="button" class="se-drawer__act" @click="go_usage">去调预算</button>
          </div>

          <!-- 等待输入 / person/answer（且非预算叫停）：复用回复框，中文选字安全 -->
          <div
            v-else-if="waiting_input || person_answer"
            class="se-drawer__reply"
            @compositionend="ime.on_composition_end"
          >
            <el-input
              v-model="reply_text"
              placeholder="Agent 正在等待你的输入…"
              @keydown="on_reply_keydown"
            />
            <el-button type="primary" :loading="reply_submitting" @click="handle_reply">回复</el-button>
          </div>

          <!-- H3B-F：后台任务（独立 JobStore；仅按 task_id 引用，不并入 TaskStore） -->
          <section class="se-drawer__section" data-h3b-jobs>
            <h3 class="se-drawer__section-title">后台任务（{{ task_jobs.length }}）</h3>
            <p v-if="job_task_error" class="se-drawer__error" data-h3b-jobs-error>
              后台任务加载失败：{{ job_task_error }}
            </p>
            <p v-if="!task_jobs.length && !job_task_error" class="se-drawer__state">暂无后台任务。</p>
            <ul v-if="task_jobs.length" class="se-drawer__jobs">
              <li
                v-for="job in task_jobs"
                :key="job.job_id"
                class="se-drawer__job"
                :data-h3b-job="job.job_id"
              >
                <div class="se-drawer__job-row">
                  <button
                    type="button"
                    class="se-drawer__job-main"
                    :aria-expanded="job_output_id === job.job_id"
                    @click="toggle_job_output(job.job_id)"
                  >
                    <span class="se-drawer__job-tool">{{ job.tool || '后台任务' }}</span>
                    <span class="se-drawer__job-state" :class="`is-${job.state}`">
                      {{ jobStateLabel(job.state) }}
                    </span>
                    <span
                      v-if="job.retry_of_job_id"
                      class="se-drawer__job-retry-origin"
                      data-h3b-job-retry-origin
                    >
                      重试层数 {{ job.retry_depth ?? 0 }} · 来源 Job {{ job.retry_of_job_id }}
                    </span>
                    <span class="se-drawer__job-bytes">
                      stdout {{ fmt_bytes(job.stdout_bytes) }} · stderr {{ fmt_bytes(job.stderr_bytes) }}
                    </span>
                    <span v-if="job.exit_code != null" class="se-drawer__job-exit">
                      exit {{ job.exit_code }}
                    </span>
                    <span v-if="job.error_code" class="se-drawer__job-code">{{ job.error_code }}</span>
                  </button>
                  <button
                    v-if="!isTerminalJobState(job.state)"
                    type="button"
                    class="se-drawer__job-cancel"
                    :disabled="job_cancel_disabled(job)"
                    data-h3b-job-cancel
                    @click="handle_job_cancel(job)"
                  >{{ job_cancel_label(job) }}</button>
                  <button
                    v-if="isRetryableJobState(job.state)"
                    type="button"
                    class="se-drawer__job-retry"
                    :disabled="job_store.isJobRetrying(job.job_id)"
                    data-h3b-job-retry
                    @click="handle_job_retry(job)"
                  >{{ job_store.isJobRetrying(job.job_id) ? '提交中…' : '重试' }}</button>
                </div>
                <p v-if="job_safe_stopped(job)" class="se-drawer__job-safe" data-h3b-job-safe>
                  已安全停止（服务端已确认 cancelled）
                </p>
                <p
                  v-else-if="job_cancel_pending(job)"
                  class="se-drawer__job-pending"
                  data-h3b-job-pending
                >
                  取消请求已提交，等待服务端确认停止（未确认前不代表已安全停止）
                </p>
                <p
                  v-else-if="job_cancel_error(job)"
                  class="se-drawer__job-cancel-error"
                  data-h3b-job-cancel-error
                >
                  取消未确认：{{ job_cancel_error(job) }}
                </p>
                <p
                  v-if="job_store.retryErrorOf(job.job_id)"
                  class="se-drawer__job-retry-error"
                  data-h3b-job-retry-error
                >
                  {{ job_store.retryErrorOf(job.job_id) }}
                </p>
                <JobOutput v-if="job_output_id === job.job_id" :job_id="job.job_id" />
              </li>
            </ul>
          </section>

          <section v-if="plan_steps.length" class="se-drawer__section" data-r02-plan-vs-actual>
            <h3 class="se-drawer__section-title">
              计划 vs 实际（{{ plan_progress ? `${plan_settled} / ${plan_progress.total}` : '尚未对账' }}）
            </h3>
            <div v-if="plan_progress" class="se-drawer__plan-bar" data-r02-plan-progress>
              <i :style="{ width: `${plan_percent}%` }" />
            </div>
            <p v-if="plan_progress" class="se-drawer__plan-meta">
              done {{ plan_progress.done }} · skipped {{ plan_progress.skipped }} ·
              failed {{ plan_progress.failed }} · pending {{ plan_progress.pending }}
              <template v-if="plan_progress.extra"> · extra {{ plan_progress.extra }}</template>
              · {{ plan_percent }}%
            </p>
            <p v-else class="se-drawer__state">
              计划尚未对账：以下只展示计划内容，不伪造执行状态。
            </p>
            <ol class="se-drawer__plan-steps">
              <li v-for="row in plan_rows" :key="`plan-${row.order}`" class="se-drawer__plan-row">
                <span class="se-drawer__step-order">{{ row.order }}</span>
                <span class="se-drawer__step-desc">{{ row.description }}</span>
                <span v-if="row.tool" class="se-drawer__step-tool">{{ row.tool }}</span>
                <span class="se-drawer__step-status" :class="`is-${row.status}`">{{ row.status }}</span>
                <span v-if="row.evidence_step_order" class="se-drawer__step-time">
                  #{{ row.evidence_step_order }}
                </span>
              </li>
            </ol>
            <div v-if="extra_rows.length" class="se-drawer__plan-extra" data-r02-plan-extra>
              <p class="se-drawer__plan-extra-title">计划外实际步骤（{{ extra_rows.length }}）</p>
              <ul>
                <li v-for="(row, i) in extra_rows" :key="`extra-${i}`">
                  <span class="se-drawer__step-desc">{{ row.description }}</span>
                  <span v-if="row.tool" class="se-drawer__step-tool">{{ row.tool }}</span>
                </li>
              </ul>
            </div>
          </section>

          <section class="se-drawer__section">
            <h3 class="se-drawer__section-title">执行步骤（{{ steps.length }}）</h3>
            <p v-if="!steps.length" class="se-drawer__state">暂无步骤记录。</p>
            <ol v-else class="se-drawer__steps">
              <li v-for="step in steps" :key="step.id" class="se-drawer__step">
                <details>
                  <summary class="se-drawer__step-sum">
                    <span class="se-drawer__step-order">{{ step.step_order }}</span>
                    <span class="se-drawer__step-desc">{{ step.description }}</span>
                    <span v-if="step.tool_used" class="se-drawer__step-tool">{{ step.tool_used }}</span>
                    <span class="se-drawer__step-status" :class="`is-${step.status}`">{{ step.status }}</span>
                    <!-- R-11：写后校验状态（失败/未验证沿用既有状态色；无校验事件不渲染） -->
                    <span
                      v-if="verification_of(step)"
                      class="se-drawer__verify-chip"
                      :class="`is-${verify_tone(step)}`"
                      data-r11-step-verify
                    >校验 · {{ verify_label(step) }}</span>
                    <span v-if="step.duration_ms" class="se-drawer__step-time">{{ fmt_duration(step.duration_ms) }}</span>
                  </summary>
                  <div class="se-drawer__step-extra">
                    <p v-if="step.input_params" class="se-drawer__kv">
                      <span>参数</span>
                      <code>{{ JSON.stringify(step.input_params) }}</code>
                    </p>
                    <p v-if="step.output_result" class="se-drawer__kv">
                      <span>结果</span>
                      <code>{{ step.output_result }}</code>
                    </p>
                    <!-- R-11：短证据（path/size/hash 前 12/probe_at/format/exit_code/表数） -->
                    <div
                      v-if="verification_of(step)"
                      class="se-drawer__verify"
                      :class="`is-${verify_tone(step)}`"
                      data-r11-step-evidence
                    >
                      <p class="se-drawer__verify-head">
                        <span>写后校验</span>
                        <b class="se-drawer__verify-status">{{ verify_label(step) }}</b>
                        <span v-if="verify_blocks(step)" class="se-drawer__verify-block">阻断完成</span>
                      </p>
                      <p v-if="verify_reason(step)" class="se-drawer__verify-reason">
                        {{ verify_reason(step) }}
                      </p>
                      <p
                        v-for="ref in verify_refs(step)"
                        :key="`verify-${step.id}-${ref.label}`"
                        class="se-drawer__kv"
                      >
                        <span>{{ ref.label }}</span>
                        <code>{{ ref.value }}</code>
                      </p>
                      <p v-if="!verify_refs(step).length" class="se-drawer__verify-empty">
                        无证据明细（仅校验状态）
                      </p>
                    </div>
                  </div>
                </details>
              </li>
            </ol>
          </section>
        </template>
      </div>
    </aside>

    <!-- 多 Agent 拆解弹窗（原任务详情整页独有入口，迁到抽屉；模态表单，非抽屉本体遮罩） -->
    <el-dialog v-model="supervise_visible" title="拆解执行 · 多 Agent 并行" width="700px">
      <p class="supervise__hint">
        父任务 #{{ detail?.id }} 将拆为多个子任务，由不同 Agent
        <b>并行执行</b>，完成后由管理者汇总。进度见工作台「多 Agent 并发状态」。
      </p>
      <p v-if="supervise_rows.some((row) => row.depends_on.length || row.reason)" class="supervise__note">
        依赖只能选择前序子任务（保证无环）；确认后依赖会随确认下发，顺序由调度器处理。理由仅作参考。
      </p>
      <div v-for="(row, index) in supervise_rows" :key="index" class="supervise__row-group">
        <div class="supervise__row">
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
        <div class="supervise__deps">
          <span class="supervise__deps-label">依赖</span>
          <el-select
            v-model="row.depends_on"
            multiple
            size="small"
            placeholder="可选：仅前序子任务"
            data-wb7a-depends
          >
            <el-option
              v-for="prev in index"
              :key="prev - 1"
              :label="'#' + prev"
              :value="prev - 1"
            />
          </el-select>
        </div>
        <p v-if="row.depends_on.length || row.reason" class="supervise__meta">
          <span v-if="row.depends_on.length">依赖：{{ depends_label(row) }}</span>
          <span v-if="row.depends_on.length && row.reason"> · </span>
          <span v-if="row.reason">理由：{{ row.reason }}</span>
        </p>
      </div>
      <el-button text type="primary" @click="add_supervise_row">＋ 添加子任务</el-button>
      <template #footer>
        <el-button @click="supervise_visible = false">取消</el-button>
        <el-button type="primary" :loading="supervise_submitting" @click="handle_supervise">
          开始并行执行
        </el-button>
      </template>
    </el-dialog>

    <!-- 团队方案弹窗（WB-14）：预览/编辑/确认；入口仅 VITE_TEAM_ENABLED 显示 -->
    <el-dialog v-model="team_visible" title="组建团队 · 方案预览与确认" width="860px">
      <p class="team__hint">
        父任务 #{{ detail?.id }} 将由 {{ team_rows.length }} 名成员协作。
        <b>确认前不会创建任何子任务</b>；确认后一次事务创建成员子任务/run/授权，等待团队执行。
      </p>
      <div class="team__toolbar">
        <el-input
          v-model="team_instruction"
          placeholder="可选补充要求（≤500 字）"
          style="max-width: 400px"
          :disabled="team_loading || team_submitting"
        />
        <el-button
          :loading="team_loading"
          :disabled="team_submitting"
          data-wb14-team-regenerate
          @click="handle_team_propose"
        >重新生成</el-button>
        <span v-if="team_remaining_budget !== null" class="team__budget">
          父剩余预算：{{ fmt_tokens(team_remaining_budget) }}
        </span>
      </div>
      <p v-if="team_error" class="se-drawer__error" data-wb14-team-error>{{ team_error }}</p>
      <!-- 团队模板（WB-19）：仅个人模板；加载只预填预览，不确认/不执行 -->
      <div class="team__templates" data-wb19-team-templates>
        <div class="team__templates-head">
          <b>个人模板</b>
          <span v-if="team_templates_loading" class="supervise__meta">加载中…</span>
          <span v-else-if="!team_templates.length" class="supervise__meta">
            暂无模板（确认组建后可保存）
          </span>
        </div>
        <ul v-if="team_templates.length" class="team__template-list">
          <li
            v-for="tpl in team_templates"
            :key="tpl.id"
            class="team__template-item"
            :class="{ 'is-active': team_template_id === tpl.id }"
            :data-wb19-team-template="tpl.id"
          >
            <div class="team__template-meta">
              <b>{{ tpl.name }}</b>
              <span class="supervise__meta">
                来源任务 #{{ tpl.source_task_id ?? '—' }} · 使用 {{ tpl.use_count }} 次 ·
                最近 {{ tpl.last_used_at ? fmt_time(tpl.last_used_at) : '—' }}
              </span>
              <span v-if="tpl.description" class="supervise__meta">{{ tpl.description }}</span>
            </div>
            <el-button
              size="small"
              :loading="team_template_loading"
              :disabled="team_template_saving || team_submitting"
              data-wb19-team-load
              @click="handle_team_load_template(tpl.id)"
            >从模板加载</el-button>
          </li>
        </ul>
      </div>
      <div v-if="team_loading" class="se-drawer__state">团队方案生成中…</div>
      <template v-else-if="team_rows.length">
        <el-input
          v-model="team_brief"
          type="textarea"
          :rows="2"
          placeholder="团队 brief（目标/接口/产物引用；仅共享给成员，不含父对话/CoT）"
          :disabled="team_submitting"
        />
        <div
          v-for="(row, index) in team_rows"
          :key="row.key"
          class="team-row"
          :data-wb14-team-member="row.key"
        >
          <div class="team-row__head">
            <b>#{{ index + 1 }} · {{ row.key }}</b>
            <SwitchHost v-model="row.critical" label="critical" :disabled="team_submitting" />
          </div>
          <div class="team-row__grid">
            <el-select
              v-model="row.agent_id"
              placeholder="执行 Agent"
              style="width: 170px"
              :disabled="team_submitting"
            >
              <el-option
                v-for="option in agent_options"
                :key="option.value"
                :label="option.label"
                :value="option.value"
              />
            </el-select>
            <el-input
              v-model="row.role"
              placeholder="角色（≤32 字）"
              style="width: 150px"
              :disabled="team_submitting"
            />
            <el-input
              v-model="row.description"
              placeholder="成员任务描述（≤500 字）"
              :disabled="team_submitting"
            />
            <el-input-number
              v-model="row.budget"
              :min="1"
              :step="1000"
              :disabled="team_submitting"
            />
          </div>
          <div class="team-row__grid">
            <el-select
              v-model="row.permission_mode"
              placeholder="权限模式（继承父）"
              style="width: 170px"
              :disabled="team_submitting"
            >
              <el-option label="继承父模式" value="" />
              <el-option label="只读" value="read_only" />
              <el-option label="工作区写入" value="workspace_write" />
            </el-select>
            <el-select v-model="row.isolation" style="width: 150px" :disabled="team_submitting">
              <el-option label="共享工作区" value="shared" />
              <el-option label="独立 worktree" value="worktree" />
            </el-select>
            <el-input
              v-model="row.tool_allowlist_text"
              placeholder="工具白名单（逗号分隔；留空=不强收窄）"
              :disabled="team_submitting"
            />
          </div>
          <div class="team-row__deps">
            <span class="supervise__deps-label">依赖</span>
            <el-select
              v-model="row.depends_on"
              multiple
              size="small"
              placeholder="仅可选择其它成员 key"
              :disabled="team_submitting"
            >
              <el-option
                v-for="key in team_dep_options(row)"
                :key="key"
                :label="key"
                :value="key"
              />
            </el-select>
          </div>
          <p v-if="row.write_scope" class="supervise__meta">
            写作用域：{{ JSON.stringify(row.write_scope) }}
          </p>
        </div>
      </template>
      <div v-if="team_confirmed && team_confirmed.length" class="team__result" data-wb14-team-result>
        <p>已创建成员（task_id / agent_run_id）：</p>
        <p v-for="member in team_confirmed" :key="member.key">
          #{{ member.key }} → task #{{ member.task_id }} / run {{ member.agent_run_id }}
        </p>
        <p v-if="team_run_state" class="supervise__meta" data-wb15-team-run-state>
          团队执行：{{ team_run_state }}
        </p>
      </div>
      <!-- WB-19：仅保存已确认方案；plan 由 Java 从 work_reports 快照复制 -->
      <div
        v-if="team_confirmed && team_confirmed.length"
        class="team__save-template"
        data-wb19-team-save
      >
        <span class="supervise__meta">把本次已确认方案保存为个人模板：</span>
        <el-input
          v-model="team_template_name"
          placeholder="模板名称（≤100 字）"
          style="max-width: 240px"
          :disabled="team_template_saving"
        />
        <el-input
          v-model="team_template_description"
          placeholder="描述（可选，≤500 字）"
          style="max-width: 300px"
          :disabled="team_template_saving"
        />
        <el-button
          :loading="team_template_saving"
          :disabled="team_template_loading"
          data-wb19-team-save-submit
          @click="handle_team_save_template"
        >保存为模板</el-button>
      </div>
      <template #footer>
        <el-button @click="team_visible = false">关闭</el-button>
        <el-button
          v-if="team_confirmed && team_confirmed.length"
          type="success"
          :loading="team_running"
          :disabled="team_running || team_submitting"
          data-wb15-team-start
          @click="handle_team_start"
        >开始团队执行</el-button>
        <el-button
          type="primary"
          :loading="team_submitting"
          :disabled="team_loading || team_rows.length < 2"
          data-wb14-team-confirm
          @click="handle_team_confirm"
        >确认组建（创建子任务）</el-button>
      </template>
    </el-dialog>
  </Teleport>
</template>

<style scoped>
.se-drawer {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  width: min(420px, 92vw);
  display: flex;
  flex-direction: column;
  background: var(--surface-1, #1e1f22);
  color: var(--text-1, #e6e6e6);
  border-left: 1px solid var(--border-1, rgba(127, 127, 127, 0.25));
  box-shadow: -12px 0 32px rgba(0, 0, 0, 0.28);
  /* overlay：不参与主布局宽度计算（与主容器 width 解耦），层级低于 scrim(79) */
  z-index: 40;
}

.se-drawer.is-pinned {
  border-left-color: var(--vb-cyan);
}

.se-drawer__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 14px 16px;
  border-bottom: 1px solid var(--border-1, rgba(127, 127, 127, 0.2));
}

.se-drawer__title {
  font-size: 15px;
  font-weight: 600;
}

.se-drawer__id {
  margin-left: 6px;
  color: var(--text-3, #9b9b9b);
  font-weight: 400;
}

.se-drawer__acts {
  display: flex;
  gap: 4px;
}

.se-drawer__icon {
  border: 0;
  background: transparent;
  color: inherit;
  font-size: 16px;
  line-height: 1;
  padding: 6px 8px;
  border-radius: 8px;
  cursor: pointer;
}

.se-drawer__icon:hover {
  background: var(--surface-3, rgba(127, 127, 127, 0.16));
}

.se-drawer__body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px 16px 28px;
}

.se-drawer__state {
  font-size: 14px;
  color: var(--text-3, #9b9b9b);
}

.se-drawer__state.is-error,
.se-drawer__error {
  color: var(--st-error, #ff5a47);
}

.se-drawer__line--title {
  font-size: 15px;
  font-weight: 600;
  line-height: 1.5;
}

.se-drawer__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
  margin-top: 8px;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.se-drawer__status {
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
}

.se-drawer__result,
.se-drawer__error {
  margin: 10px 0 0;
  font-size: 14px;
  line-height: 1.65;
  white-space: pre-wrap;
}

.se-drawer__section {
  margin-top: 20px;
}

.se-drawer__section-title {
  margin: 0 0 10px;
  font-size: 14px;
  color: var(--text-2, inherit);
}

.se-drawer__steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* R-02：计划 vs 实际 */
.se-drawer__plan-bar {
  height: 4px;
  border-radius: 999px;
  background: var(--border-1, rgba(127, 127, 127, 0.18));
  overflow: hidden;
}

.se-drawer__plan-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--st-done, #37b26c);
  transition: width 0.2s ease;
}

.se-drawer__plan-meta {
  margin: 6px 0 10px;
  color: var(--text-3, #9b9b9b);
  font-size: 12px;
}

.se-drawer__plan-steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.se-drawer__plan-row {
  display: flex;
  gap: 8px;
  align-items: baseline;
  font-size: 13px;
}

.se-drawer__plan-row .se-drawer__step-status.is-done {
  color: var(--st-done, #37b26c);
}

.se-drawer__plan-row .se-drawer__step-status.is-skipped {
  color: var(--st-waiting, #e3a72f);
  text-decoration: line-through;
}

.se-drawer__plan-row .se-drawer__step-status.is-extra {
  color: var(--st-running, #4c9aff);
}

.se-drawer__plan-extra {
  margin-top: 8px;
  padding-top: 6px;
  border-top: 1px dashed var(--border-1, rgba(127, 127, 127, 0.18));
  font-size: 13px;
}

.se-drawer__plan-extra-title {
  margin: 0 0 4px;
  color: var(--text-3, #9b9b9b);
}

.se-drawer__plan-extra ul {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.se-drawer__step {
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.18));
  border-radius: 10px;
  padding: 8px 10px;
  font-size: 13px;
}

.se-drawer__step-sum {
  display: flex;
  gap: 8px;
  align-items: baseline;
  cursor: pointer;
  list-style: none;
}

.se-drawer__step-sum::-webkit-details-marker {
  display: none;
}

.se-drawer__step-order {
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.se-drawer__step-desc {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.se-drawer__step-tool,
.se-drawer__step-time {
  color: var(--text-3, #9b9b9b);
}

.se-drawer__step-status.is-error,
.se-drawer__step-status.is-failed {
  color: var(--st-error, #ff5a47);
}

.se-drawer__step-status.is-running {
  color: var(--st-running, #4c9aff);
}

/* R-11：写后校验（失败/未验证沿用既有状态色令牌，不新增色值） */
.se-drawer__verify-chip {
  flex: none;
  padding: 1px 7px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, rgba(127, 127, 127, 0.16));
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.se-drawer__verify-chip.is-verified {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}
.se-drawer__verify-chip.is-failed {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.16));
  color: var(--st-error, #ff5a47);
}
.se-drawer__verify-chip.is-unverified {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}

.se-drawer__verify {
  margin-top: 6px;
  padding: 6px 8px;
  border-radius: var(--radius-md, 8px);
  background: var(--surface-3, rgba(127, 127, 127, 0.08));
}
.se-drawer__verify.is-failed {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.1));
}
.se-drawer__verify.is-unverified {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.12));
}
.se-drawer__verify-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin: 0 0 4px;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
.se-drawer__verify-status {
  color: var(--text-2, #b4b4b4);
  font-weight: 600;
}
.se-drawer__verify.is-verified .se-drawer__verify-status {
  color: var(--st-done, #5b9bff);
}
.se-drawer__verify.is-failed .se-drawer__verify-status {
  color: var(--st-error, #ff5a47);
}
.se-drawer__verify.is-unverified .se-drawer__verify-status {
  color: var(--st-waiting, #e3a72f);
}
.se-drawer__verify-block {
  margin-left: auto;
  font-size: 12px;
  color: var(--st-error, #ff5a47);
}
.se-drawer__verify.is-unverified .se-drawer__verify-block {
  color: var(--st-waiting, #e3a72f);
}
.se-drawer__verify-reason {
  margin: 0 0 4px;
  font-size: 13px;
  line-height: 1.55;
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}
.se-drawer__verify.is-failed .se-drawer__verify-reason {
  color: var(--st-error, #ff5a47);
}
.se-drawer__verify-empty {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.se-drawer__step-extra {
  margin-top: 6px;
  border-top: 1px dashed var(--border-1, rgba(127, 127, 127, 0.18));
  padding-top: 6px;
}

.se-drawer__kv {
  margin: 4px 0;
  display: flex;
  gap: 8px;
  align-items: flex-start;
  font-size: 13px;
}

.se-drawer__kv span {
  flex: none;
  color: var(--text-3, #9b9b9b);
}

.se-drawer__kv code {
  flex: 1;
  min-width: 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-size: 12px;
}

/* ---- 能力保全：stage / 执行中 / 动作条 / 恢复 / 预算 / 回复 ---- */
.se-drawer__stage {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}
.se-drawer__stage--person {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}
.se-drawer__stage--working {
  background: var(--st-running-tint, rgba(47, 208, 138, 0.15));
  color: var(--st-running, #2fd08a);
}
.se-drawer__stage--ended {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}
.se-drawer__stage--idle {
  background: var(--st-idle-tint, rgba(102, 124, 141, 0.16));
  color: var(--st-idle, #667c8d);
}

.se-drawer__running {
  color: var(--st-running, #2fd08a);
}

.se-drawer__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}

.se-drawer__act {
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.3));
  background: transparent;
  color: var(--text-1, #e6e6e6);
  font-size: 13px;
  padding: 7px 15px;
  border-radius: 999px;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}
.se-drawer__act:hover:not(:disabled) {
  background: var(--surface-3, rgba(127, 127, 127, 0.16));
}
.se-drawer__act:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.se-drawer__act--primary {
  border-color: color-mix(in srgb, var(--vb-cyan) 48%, transparent);
  color: var(--vb-cyan);
}
.se-drawer__act.is-loading {
  border-color: color-mix(in srgb, var(--vb-cyan) 48%, transparent);
  color: var(--vb-cyan);
  cursor: progress;
}

.se-drawer__recovery {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.12));
}
.se-drawer__recovery-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}

.se-drawer__budget {
  margin-top: 12px;
}
.se-drawer__budget-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
.se-drawer__budget-head b {
  color: var(--text-1, #e6e6e6);
  font-variant-numeric: tabular-nums;
}
.se-drawer__budget-pct {
  margin-left: 6px;
  color: var(--text-3, #9b9b9b);
}
.se-drawer__budget-bar {
  margin-top: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--surface-3, rgba(127, 127, 127, 0.2));
  overflow: hidden;
}
.se-drawer__budget-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--vb-cyan);
  transition: width 0.3s ease;
}
.se-drawer__budget-bar i.is-warn {
  background: var(--st-waiting, #e3a72f);
}
.se-drawer__budget-bar i.is-over {
  background: var(--st-error, #ff5a47);
}
.se-drawer__budget-over {
  margin: 6px 0 0;
  font-size: 13px;
  color: var(--st-error, #ff5a47);
}
.se-drawer__budget-warn {
  margin: 6px 0 0;
  font-size: 13px;
  color: var(--st-waiting, #e3a72f);
}

.se-drawer__budget-stop {
  margin-top: 12px;
  padding: 10px;
  border-radius: 8px;
  border: 1px solid var(--st-error, #ff5a47);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.se-drawer__budget-stop p {
  margin: 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--text-2, #b4b4b4);
}

.se-drawer__reply {
  margin-top: 12px;
  display: flex;
  gap: 8px;
  align-items: center;
}
.se-drawer__reply .el-input {
  flex: 1;
  min-width: 0;
}

/* ---- H3B-F：后台任务（JobStore 独立；状态/字节数/取消） ---- */
.se-drawer__jobs {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.se-drawer__job {
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.18));
  border-radius: 10px;
  padding: 8px 10px;
  font-size: 13px;
}

.se-drawer__job-row {
  display: flex;
  align-items: center;
  gap: 8px;
}

.se-drawer__job-main {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 8px;
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  padding: 0;
  cursor: pointer;
}

.se-drawer__job-tool {
  font-family: var(--font-mono, monospace);
  color: var(--text-1, #e6e6e6);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.se-drawer__job-state {
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--surface-3, rgba(127, 127, 127, 0.16));
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
}
.se-drawer__job-state.is-running,
.se-drawer__job-state.is-cancel_requested {
  color: var(--st-running, #2fd08a);
}
.se-drawer__job-state.is-succeeded {
  color: var(--st-done, #5b9bff);
}
.se-drawer__job-state.is-failed,
.se-drawer__job-state.is-timed_out,
.se-drawer__job-state.is-cancel_failed {
  color: var(--st-error, #ff5a47);
}

.se-drawer__job-bytes,
.se-drawer__job-exit,
.se-drawer__job-code,
.se-drawer__job-retry-origin {
  color: var(--text-3, #9b9b9b);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}

.se-drawer__job-cancel,
.se-drawer__job-retry {
  flex: none;
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.3));
  border-radius: 999px;
  background: transparent;
  color: var(--text-1, #e6e6e6);
  font-size: 12px;
  padding: 4px 12px;
  cursor: pointer;
}
.se-drawer__job-cancel:disabled,
.se-drawer__job-retry:disabled {
  opacity: 0.5;
  cursor: progress;
}

.se-drawer__job-safe {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--st-done, #5b9bff);
}

.se-drawer__job-pending {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--st-waiting, #e3a72f);
}

.se-drawer__job-cancel-error,
.se-drawer__job-retry-error {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--st-error, #ff5a47);
}

/* ---- 拆解弹窗（slot 内容随 scope id teleport，scoped 仍生效） ---- */
.supervise__hint {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}
.supervise__note {
  margin: 0 0 10px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--st-waiting, #e3a72f);
}
.supervise__row-group {
  margin-bottom: 8px;
}
.supervise__row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.supervise__deps {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 6px 0 0 28px;
}
.supervise__deps .el-select {
  flex: 1;
  min-width: 0;
}
.supervise__deps-label {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.supervise__meta {
  margin: 4px 0 0 28px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
  word-break: break-all;
}
.supervise__index {
  width: 20px;
  flex: none;
  text-align: center;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.supervise__row .el-input {
  flex: 1;
  min-width: 0;
}

/* 团队方案（WB-14）：预览/编辑弹窗 */
.team__hint {
  margin: 0 0 8px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-2, #c9c9c9);
}
.team__toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  flex-wrap: wrap;
}
.team__budget {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.team-row {
  margin-top: 10px;
  padding: 8px 10px;
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.25));
  border-radius: 8px;
}
.team-row__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 13px;
}
.team-row__grid {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
  flex-wrap: wrap;
}
.team-row__grid .el-input {
  flex: 1;
  min-width: 160px;
}
.team-row__deps {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 6px;
}
.team-row__deps .el-select {
  flex: 1;
  min-width: 0;
}
.team__result {
  margin-top: 12px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--surface-3, rgba(127, 127, 127, 0.12));
  font-size: 12px;
  line-height: 1.7;
}
.team__result p {
  margin: 0;
  word-break: break-all;
}

/* 团队模板（WB-19）：个人模板列表 + 保存为模板 */
.team__templates {
  margin: 8px 0 4px;
  padding: 8px 10px;
  border: 1px dashed var(--border-1, rgba(127, 127, 127, 0.25));
  border-radius: 8px;
}
.team__templates-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 13px;
}
.team__template-list {
  list-style: none;
  margin: 6px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.team__template-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 4px 0;
  border-top: 1px dashed var(--border-1, rgba(127, 127, 127, 0.18));
}
.team__template-meta {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  font-size: 12px;
}
.team__save-template {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  flex-wrap: wrap;
  font-size: 12px;
}

@media (prefers-reduced-motion: reduce) {
  .se-drawer {
    box-shadow: none;
  }
  .se-drawer__act,
  .se-drawer__budget-bar i {
    transition: none;
  }
}
</style>