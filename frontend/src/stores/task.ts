/**
 * 本文件用途：任务中心与实时对话的全局状态。
 * 依据契约：
 *   - contracts/ws/events.md          —— task_progress / conversation_message / plan_review 事件消费方
 *   - contracts/openapi/java-api.yaml —— 第七节 task / 第八节 conversation
 * 主要责任：
 *   1. 维护任务列表、当前任务详情与执行步骤时间线；
 *   2. 维护 plan 模式待确认计划（plan_review），确认后经 HTTP 回执；
 *   3. 维护实时对话气泡列表（conversation_message 增量追加）。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as taskApi from '@/api/task'
import { ApiError } from '@/api/request'
import type {
  ConversationMessage,
  PendingToolPermission,
  TaskConfirmRequest,
  TaskCreateData,
  TaskCreateRequest,
  TaskDetail,
  TaskInputRequest,
  TaskListItem,
  TaskListQuery
} from '@/api/task'
import type { PageResult } from '@/api/request'
import {
  applyAssistantDeltaToMessages,
  dropTempStreamMessages
} from '@/stores/session'
import type {
  AssistantDeltaEventData,
  ConversationMessageEventData,
  PlanReviewEventData,
  PlanUpdatedEventData,
  TaskProgressEventData,
  ToolPermissionEventData
} from '@/ws/client'

/** V2-A1：审批请求状态（requested/submitting/approved/denied/failed/expired） */
export type ToolPermissionStatus =
  | 'requested'
  | 'submitting'
  | 'approved'
  | 'denied'
  | 'failed'
  | 'expired'

export type ToolPermissionDecision = 'allow_once' | 'allow_task' | 'deny'

/**
 * V2-A1：一条审批请求（WS 事件 + 本地状态机字段）。
 *
 * 以 `${task_id}:${request_id}` 为 key 存入 Map —— 并发审批互不覆盖。
 */
export interface ToolPermissionRequest extends ToolPermissionEventData {
  status: ToolPermissionStatus
  /** 到达时间（毫秒），用于稳定排序与补拉竞态宽限 */
  received_at: number
  /** 本地计算的过期时间（毫秒）；优先取事件 expires_at，缺失时用 expires_in */
  expires_at_ms: number
  /** 最近一次失败原因（失败态展示；成功后会随请求移除） */
  error?: string
  /** 最近一次提交的决定（重试时复用） */
  last_decision?: ToolPermissionDecision
}

const TERMINAL_PERMISSION_STATUSES: ToolPermissionStatus[] = ['approved', 'denied', 'expired']

const ACTIVE_PERMISSION_STATUSES: ToolPermissionStatus[] = ['requested', 'submitting', 'failed']

/** 补拉时本地请求不在服务端 pending 列表中的宽限期（避免注册/查询竞态误删） */
const REHYDRATE_GRACE_MS = 5000

function permission_key(task_id: number, request_id: string): string {
  return `${task_id}:${request_id}`
}

function expires_at_ms(data: ToolPermissionEventData): number {
  if (data.expires_at) {
    const parsed = Date.parse(data.expires_at)
    if (Number.isFinite(parsed)) return parsed
  }
  const seconds = Number.isFinite(data.expires_in) ? data.expires_in : 120
  return Date.now() + Math.max(0, seconds) * 1000
}

/**
 * 非终态任务状态集合（与 java-api.yaml TaskStatus 一致）：
 *   created / planning / executing / waiting_input / retrying / paused 为「进行中」；
 *   done / error / cancelled 为终态。
 * 注意：任务状态用 `executing`（不是 Agent 五态的 `running`），无 `running`。
 */
export const RUNNING_TASK_STATUSES = [
  'created',
  'planning',
  'executing',
  'waiting_input',
  'retrying',
  'paused'
] as const

/** 进行中任务列表每状态展示上限（计数不以它为准，取后端返回的 total） */
const RUNNING_TASK_PAGE_SIZE = 50

export const useTaskStore = defineStore('task', () => {
  /* ---------------------------------- state --------------------------------- */
  /** 任务列表 */
  const tasks = ref<TaskListItem[]>([])
  /** 当前任务详情（含 steps 时间线） */
  const current_task = ref<TaskDetail | null>(null)
  /** 实时对话气泡（按到达顺序追加） */
  const messages = ref<ConversationMessage[]>([])
  /** 最近一次任务的实时进度（task_progress 事件） */
  const live_progress = ref<TaskProgressEventData | null>(null)
  /** plan 模式待确认计划（plan_review 事件） */
  const plan_review = ref<PlanReviewEventData | null>(null)
  /**
   * 计划是否在挂起期间被更新过（plan_updated，R-02）。
   *
   * 只作为弹窗提示信号（「计划已更新，请重新确认」），不属于 JobStore/Harness 状态。
   */
  const plan_updated = ref(false)

  /**
   * 待回执的操作许可（V2-A1：Map 队列，key = `${task_id}:${request_id}`）。
   * 同一 key 重复事件只更新不重复插入；不同请求全部保留。
   */
  const tool_permissions = ref<Map<string, ToolPermissionRequest>>(new Map())
  /** 列表分页信息 */
  const pagination = ref({ page: 1, size: 20, total: 0 })
  /** 加载态 */
  const loading = ref(false)
  /** 进行中任务概览列表（由 fetchRunningTasks 按状态过滤拉取，非全局窗口截断） */
  const running_tasks = ref<TaskListItem[]>([])
  /** 进行中任务精确计数（各非终态状态后端 total 之和） */
  const running_total = ref(0)

  /* --------------------------------- getters -------------------------------- */
  /**
   * 进行中任务（非终态）。
   * 状态取值依据 java-api.yaml 3938-9433 的 TaskStatus 枚举：
   *   created / planning / executing / waiting_input / retrying 为进行中；
   *   done / error / cancelled 为终态。
   * 注意：任务状态用 `executing`（不是 Agent 五态的 `running`），此前误写 `running` 会导致筛不到数据。
   */
  const runningTasks = computed(() =>
    tasks.value.filter((task) =>
      (RUNNING_TASK_STATUSES as readonly string[]).includes(String(task.status))
    )
  )
  /** 等待用户输入的任务 */
  const waitingTasks = computed(() =>
    tasks.value.filter((task) => task.status === 'waiting_input')
  )
  /** 是否存在待确认计划（驱动计划确认弹窗） */
  const hasPendingPlan = computed(() => plan_review.value !== null)

  /** V2-A1：活动审批队列（requested/submitting/failed），按过期时间/到达顺序排序 */
  const pendingPermissions = computed<ToolPermissionRequest[]>(() =>
    [...tool_permissions.value.values()]
      .filter((item) => ACTIVE_PERMISSION_STATUSES.includes(item.status))
      .sort((a, b) => a.expires_at_ms - b.expires_at_ms || a.received_at - b.received_at)
  )

  /** V2-A1：已过期请求（保留在 Map 中供 UI 展示原因，不参与队列） */
  const expiredPermissions = computed<ToolPermissionRequest[]>(() =>
    [...tool_permissions.value.values()].filter((item) => item.status === 'expired')
  )

  /**
   * 兼容旧 UI 的「当前待审批」派生值：
   * AppLayout 仍以 `v-if="task_store.tool_permission"` 控制弹窗；现在取队列首项。
   */
  const tool_permission = computed<ToolPermissionRequest | null>(
    () => pendingPermissions.value[0] ?? null
  )

  /* --------------------------------- actions -------------------------------- */

  /** 拉取任务列表 */
  async function fetchTasks(query: TaskListQuery = {}): Promise<void> {
    loading.value = true
    try {
      const result: PageResult<TaskListItem> = await taskApi.listTasks({
        ...query,
        page: query.page ?? pagination.value.page,
        size: query.size ?? pagination.value.size
      })
      // 原样落库：保留 session_id（侧栏按 session 聚合）等后端返回的全部列表字段，
      // 这里不做二次 map —— 丢字段就等于丢掉会话归并能力。
      tasks.value = result.records
      pagination.value = { page: result.page, size: result.size, total: result.total }
    } finally {
      loading.value = false
    }
  }

  /**
   * 精确拉取「进行中任务」并计数（替代旧的「fetchTasks(size=50) 后本地归类」口径）。
   * 做法：对非终态状态集合（created/planning/executing/waiting_input/retrying/paused）各并行发一次
   *   `GET /api/v1/tasks?status={s}&page=1&size=...`，计数 = 各响应 total 之和。
   * 关键点：计数取后端 total（与分页窗口无关），任务量 >50 也不会少计；
   *   同一轮并行请求返回的 records 用于「进行中任务」表，避免再依赖单一全局 size=50 窗口。
   */
  async function fetchRunningTasks(): Promise<void> {
    const results = await Promise.all(
      RUNNING_TASK_STATUSES.map((status) =>
        taskApi.listTasks({ page: 1, size: RUNNING_TASK_PAGE_SIZE, status })
      )
    )
    running_total.value = results.reduce((sum, result) => sum + result.total, 0)
    running_tasks.value = results.flatMap((result) => result.records)
  }

  /** 拉取任务详情（含步骤时间线），并补拉该任务仍 pending 的审批（V2-A1） */
  async function fetchTaskDetail(task_id: number): Promise<void> {
    current_task.value = await taskApi.getTask(task_id)
    // 补拉失败不阻断任务详情；下次重连/任务加载会重试
    void rehydratePendingApprovals(task_id)
  }

  /**
   * V2-A3：恢复时刷新任务详情（只读），返回是否真正应用。
   *
   * 与 `fetchTaskDetail` 的区别：后台恢复可能在用户已切走任务后才返回，
   * 此时丢弃迟到响应，避免把界面覆盖回旧任务（也不补拉旧任务的待审批）。
   */
  async function reconcileTaskDetail(task_id: number): Promise<boolean> {
    const detail = await taskApi.getTask(task_id)
    if (current_task.value?.id !== task_id) return false
    current_task.value = detail
    void rehydratePendingApprovals(task_id)
    return true
  }

  /** 创建任务（plan/goal 两种命令模式） */
  async function createTask(payload: TaskCreateRequest): Promise<TaskCreateData> {
    const data = await taskApi.createTask(payload)
    await fetchTasks()
    // 新任务不应携带旧对话历史（避免串台）
    messages.value = []
    return data
  }

  /** 启动任务执行 */
  async function executeTask(task_id: number): Promise<void> {
    await taskApi.executeTask(task_id)
    await fetchTaskDetail(task_id)
  }

  /**
   * 确认 / 取消计划（plan 模式）。
   * WebSocket plan_review 事件的 HTTP 回执通道（events.md 5.5）。
   */
  async function confirmPlan(task_id: number, payload: TaskConfirmRequest): Promise<void> {
    await taskApi.confirmTaskPlan(task_id, payload)
    plan_review.value = null
    plan_updated.value = false
  }

  /** 停止任务 */
  async function stopTask(task_id: number): Promise<void> {
    await taskApi.stopTask(task_id)
    await fetchTaskDetail(task_id)
  }

  /** 重试任务 */
  async function retryTask(task_id: number): Promise<void> {
    await taskApi.retryTask(task_id)
    await fetchTaskDetail(task_id)
  }

  /** 提交用户输入回复（Agent 等待输入时） */
  async function submitInput(task_id: number, payload: TaskInputRequest): Promise<void> {
    await taskApi.submitTaskInput(task_id, payload)
  }

  /** 拉取指定 Agent 的历史对话（分页，倒序展示前需前端排序） */
  async function fetchConversations(agent_id: number, page = 1, size = 50): Promise<void> {
    const result = await taskApi.listConversations(agent_id, { page, size })
    messages.value = result.records
  }

  /* --------------------------- WebSocket 事件消费 --------------------------- */

  /** 消费 task_progress：更新实时进度并同步当前任务步骤状态（events.md 5.2） */
  function applyProgress(data: TaskProgressEventData): void {
    live_progress.value = data
    const task = current_task.value
    if (task?.id !== data.task_id) return

    // 推进到第 N 步 ⇒ 之前的步骤已经完成。
    // WS 只推「当前步」的进度，没有「单步完成」事件；若不在此处收口，
    // 所有被推过的步骤会永远停在 running（思考链因此一直转）。
    for (const s of task.steps) {
      if (
        s.step_order < data.step_order &&
        s.status !== 'done' &&
        s.status !== 'error' &&
        s.status !== 'skipped'
      ) {
        s.status = 'done'
      }
    }

    const step = task.steps.find((s) => s.step_order === data.step_order)
    if (step) {
      step.status = 'running'
      step.description = data.step_description
      step.tool_used = data.tool_used
      // P2.7：实时步骤类型/层级/标签一并并入，驱动思考链可视化
      if (data.step_type != null) step.step_type = data.step_type
      if (data.parent_step_id != null) step.parent_step_id = data.parent_step_id
      if (data.tags != null) step.tags = data.tags
    }
  }

  /**
   * 消费 conversation_message：向 task_store.messages 追加气泡（events.md 5.3）。
   *
   * P4.5 起按会话收敛：当前打开着任务时只收「同会话」的消息——
   * 会话内的续写会新开任务，若仍按 task_id 过滤，第二条任务的消息会丢。
   * 聊天页的消息流由 stores/session.ts 负责，这里只服务消息中心。
   */
  function applyConversation(data: ConversationMessageEventData): void {
    const task = current_task.value
    if (task) {
      const same = task.session_id ? data.session_id === task.session_id : data.task_id === task.id
      if (!same) return
    }
    const base =
      data.role === 'assistant'
        ? dropTempStreamMessages(messages.value, data.task_id)
        : messages.value
    messages.value = [
      ...base,
      {
        id: 0, // 实时消息暂无落库 ID，落库后由 HTTP 拉取覆盖
        task_id: data.task_id,
        session_id: data.session_id,
        role: data.role,
        content: data.content,
        created_at: new Date().toISOString(),
        metadata: data.metadata
      }
    ]
  }

  /** 消费 assistant_delta：实时拼接流式助手气泡（与 applyConversation 相同的任务/会话过滤） */
  function applyAssistantDelta(data: AssistantDeltaEventData): void {
    const task = current_task.value
    if (task) {
      const same = task.session_id ? data.session_id === task.session_id : data.task_id === task.id
      if (!same) return
    }
    messages.value = applyAssistantDeltaToMessages(messages.value, data)
  }

  /** 消费 plan_review：挂起待确认计划，驱动确认弹窗（events.md 5.5） */
  function applyPlanReview(data: PlanReviewEventData): void {
    plan_review.value = data
    plan_updated.value = false
  }

  /**
   * 消费 plan_updated（R-02，events.md 5.11）：整体替换待确认计划并置「已更新」提示。
   *
   * 不新增任务状态；拒绝/取消仍走既有 task_status 事件。
   */
  function applyPlanUpdated(data: PlanUpdatedEventData): void {
    plan_review.value = data
    plan_updated.value = true
  }

  /**
   * 收到操作许可请求（V2-A1）：按 `${task_id}:${request_id}` 入 Map。
   *
   * - 同 key 重复事件只更新字段，不重复插入；
   * - 已进入终态（approved/denied/expired）的请求不被后续重复事件“复活”；
   * - 不同请求全部保留，一个请求的响应只影响自己。
   */
  function applyToolPermission(data: ToolPermissionEventData): void {
    const key = permission_key(data.task_id, data.request_id)
    const existing = tool_permissions.value.get(key)
    if (existing && TERMINAL_PERMISSION_STATUSES.includes(existing.status)) {
      return
    }
    const next: ToolPermissionRequest = {
      ...existing,
      ...data,
      status: existing?.status ?? 'requested',
      received_at: existing?.received_at ?? Date.now(),
      expires_at_ms: expires_at_ms(data),
      error: existing?.error,
      last_decision: existing?.last_decision
    }
    // 提交中/失败态保持原状态（重复事件不得把在途提交打回 requested）
    if (existing?.status === 'submitting' || existing?.status === 'failed') {
      next.status = existing.status
    }
    putPermission(key, next)
  }

  function putPermission(key: string, value: ToolPermissionRequest): void {
    // 重建 Map 以稳定触发 Vue 对集合的响应式更新（同 key 覆盖）
    const next = new Map(tool_permissions.value)
    next.set(key, value)
    tool_permissions.value = next
  }

  function removePermission(key: string): void {
    if (!tool_permissions.value.has(key)) return
    const next = new Map(tool_permissions.value)
    next.delete(key)
    tool_permissions.value = next
  }

  function findPermission(
    request_id: string,
    task_id?: number
  ): { key: string; request: ToolPermissionRequest } | null {
    if (task_id != null) {
      const key = permission_key(task_id, request_id)
      const request = tool_permissions.value.get(key)
      return request ? { key, request } : null
    }
    for (const [key, request] of tool_permissions.value.entries()) {
      if (request.request_id === request_id) return { key, request }
    }
    return null
  }

  function clearToolPermission(): void {
    tool_permissions.value = new Map()
  }

  /**
   * V2-A1：回执许可决定（一个请求的响应只影响自己）。
   *
   * - 该请求进入 `submitting`，重复点击直接忽略；
   * - 仅 Java 2xx 后才标记 approved/denied 并从队列移除；
   * - 网络/4xx/5xx → `failed`，保留参数与错误信息，允许重试；
   * - 404/40401/410（已超时/已结束）→ `expired`，不再重试，不影响其它请求。
   */
  async function respondToolPermission(
    request_id: string,
    decision: ToolPermissionDecision,
    task_id?: number
  ): Promise<void> {
    const found = findPermission(request_id, task_id)
    if (!found) return
    const { key, request } = found
    if (
      request.status === 'submitting' ||
      request.status === 'approved' ||
      request.status === 'denied' ||
      request.status === 'expired'
    ) {
      return
    }

    putPermission(key, {
      ...request,
      status: 'submitting',
      last_decision: decision,
      error: undefined
    })

    try {
      await taskApi.submitToolPermission(request.task_id, request.request_id, decision)
    } catch (error) {
      const code = error instanceof ApiError ? error.code : -1
      const message =
        error instanceof Error && error.message ? error.message : '审批提交失败，请重试'
      const latest = tool_permissions.value.get(key)
      if (!latest) return
      if (code === 404 || code === 40401 || code === 410) {
        putPermission(key, { ...latest, status: 'expired', error: message })
      } else {
        putPermission(key, { ...latest, status: 'failed', error: message })
      }
      return
    }

    // Java 2xx 才移除；其它队列项不受影响。
    removePermission(key)
  }

  /** V2-A1：重试一次失败请求（复用最近一次决定） */
  async function retryToolPermission(request_id: string, task_id?: number): Promise<void> {
    const found = findPermission(request_id, task_id)
    if (!found || found.request.status !== 'failed') return
    const decision = found.request.last_decision
    if (!decision) return
    await respondToolPermission(request_id, decision, found.request.task_id)
  }

  /** V2-A1：本地倒计时到点 → 标记 expired（服务端 Python 超时仍按 deny，不需要再发 HTTP） */
  function expireToolPermission(request_id: string, task_id?: number): void {
    const found = findPermission(request_id, task_id)
    if (!found) return
    const request = found.request
    if (TERMINAL_PERMISSION_STATUSES.includes(request.status) || request.status === 'submitting') {
      return
    }
    putPermission(found.key, { ...request, status: 'expired', error: '审批已超时' })
  }

  /**
   * V2-A1：任务加载/WS 重连后从 Java 补拉 pending，与本地 Map 按 key 合并。
   *
   * 口径：
   * - 服务端返回的 pending 覆盖本地 requested 字段；
   * - 本地在途 submitting / 已终态（approved/denied/expired）不被服务端旧快照回退；
   * - 服务端 submitting 但本地无在途提交 → 标记 failed（上次提交结果未知，允许重试）；
   * - 本地 requested 且服务端已不再 pending（超过宽限期）→ 标记 expired（不复活）。
   */
  async function rehydratePendingApprovals(task_id: number): Promise<void> {
    let rows: PendingToolPermission[]
    try {
      rows = await taskApi.getPendingToolPermissions(task_id)
    } catch {
      // 补拉失败不破坏本地队列；等待下次任务加载/重连
      return
    }

    const server_keys = new Set<string>()
    for (const row of rows) {
      const key = permission_key(row.task_id, row.request_id)
      server_keys.add(key)
      const existing = tool_permissions.value.get(key)
      if (existing) {
        if (
          existing.status === 'submitting' ||
          TERMINAL_PERMISSION_STATUSES.includes(existing.status)
        ) {
          continue
        }
      }
      const recovered_status: ToolPermissionStatus =
        row.status === 'submitting'
          ? 'failed'
          : row.status === 'failed'
            ? 'failed'
            : 'requested'
      putPermission(key, {
        request_id: row.request_id,
        task_id: row.task_id,
        agent_id: existing?.agent_id ?? 0,
        tool: row.tool,
        args: row.args ?? {},
        workspace_path: row.workspace_path ?? '',
        risk: row.risk,
        expires_in: existing?.expires_in ?? 120,
        reason: row.reason ?? '',
        run_id: row.run_id ?? null,
        args_hash: row.args_hash,
        policy_version: row.policy_version,
        step_order: row.step_order ?? null,
        tool_call_id: row.tool_call_id ?? null,
        expires_at: row.expires_at,
        status: recovered_status,
        received_at: existing?.received_at ?? Date.now(),
        expires_at_ms: Date.parse(row.expires_at) || Date.now() + 120_000,
        error:
          recovered_status === 'failed'
            ? row.last_error || '上次提交结果未知，请重试'
            : undefined,
        last_decision: existing?.last_decision
      })
    }

    // 服务端已不再 pending 的本地活动请求：超过宽限期后标 expired（已结束/过期不复活）。
    const now = Date.now()
    for (const [key, request] of [...tool_permissions.value.entries()]) {
      if (server_keys.has(key)) continue
      if (request.task_id !== task_id) continue
      if (request.status !== 'requested' && request.status !== 'failed') continue
      if (now - request.received_at < REHYDRATE_GRACE_MS) continue
      putPermission(key, { ...request, status: 'expired', error: '审批已结束或已超时' })
    }
  }

  /** 用户关闭计划确认弹窗 */
  function clearPlanReview(): void {
    plan_review.value = null
    plan_updated.value = false
  }

  return {
    // state
    tasks,
    current_task,
    messages,
    live_progress,
    plan_review,
    plan_updated,
    tool_permissions,
    pagination,
    loading,
    running_tasks,
    running_total,
    // getters
    runningTasks,
    waitingTasks,
    hasPendingPlan,
    pendingPermissions,
    expiredPermissions,
    tool_permission,
    // actions
    fetchTasks,
    fetchRunningTasks,
    fetchTaskDetail,
    reconcileTaskDetail,
    createTask,
    executeTask,
    confirmPlan,
    stopTask,
    retryTask,
    submitInput,
    fetchConversations,
    applyProgress,
    applyConversation,
    applyAssistantDelta,
    applyPlanReview,
    applyPlanUpdated,
    clearPlanReview,
    applyToolPermission,
    clearToolPermission,
    respondToolPermission,
    retryToolPermission,
    expireToolPermission,
    rehydratePendingApprovals
  }
})