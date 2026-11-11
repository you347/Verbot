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
import type {
  ConversationMessage,
  TaskConfirmRequest,
  TaskCreateData,
  TaskCreateRequest,
  TaskDetail,
  TaskInputRequest,
  TaskListItem,
  TaskListQuery
} from '@/api/task'
import type { PageResult } from '@/api/request'
import type {
  ConversationMessageEventData,
  PlanReviewEventData,
  TaskProgressEventData,
  ToolPermissionEventData
} from '@/ws/client'

/**
 * 非终态任务状态集合（与 java-api.yaml TaskStatus 一致）：
 *   created / planning / executing / waiting_input / retrying 为「进行中」；
 *   done / error / cancelled 为终态。
 * 注意：任务状态用 `executing`（不是 Agent 五态的 `running`），无 `running`。
 */
export const RUNNING_TASK_STATUSES = [
  'created',
  'planning',
  'executing',
  'waiting_input',
  'retrying'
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

  /** 待回执的操作许可（tool_permission_request 事件） */
  const tool_permission = ref<ToolPermissionEventData | null>(null)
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
   * 做法：对非终态状态集合（created/planning/executing/waiting_input/retrying）各并行发一次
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

  /** 拉取任务详情（含步骤时间线） */
  async function fetchTaskDetail(task_id: number): Promise<void> {
    current_task.value = await taskApi.getTask(task_id)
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
    messages.value.push({
      id: 0, // 实时消息暂无落库 ID，落库后由 HTTP 拉取覆盖
      task_id: data.task_id,
      session_id: data.session_id,
      role: data.role,
      content: data.content,
      created_at: new Date().toISOString(),
      metadata: data.metadata
    })
  }

  /** 消费 plan_review：挂起待确认计划，驱动确认弹窗（events.md 5.5） */
  function applyPlanReview(data: PlanReviewEventData): void {
    plan_review.value = data
  }

  /** 收到操作许可请求：只保留最新一条（同一时刻只可能有一个工具在等） */
  function applyToolPermission(data: ToolPermissionEventData): void {
    tool_permission.value = data
  }

  function clearToolPermission(): void {
    tool_permission.value = null
  }

  /** 回执许可决定；成功后立即关闭面板（超时的话后端会 404，交给统一错误提示） */
  async function respondToolPermission(
    decision: 'allow_once' | 'allow_task' | 'deny'
  ): Promise<void> {
    const pending = tool_permission.value
    if (!pending) return
    tool_permission.value = null
    await taskApi.submitToolPermission(pending.task_id, pending.request_id, decision)
  }

  /** 用户关闭计划确认弹窗 */
  function clearPlanReview(): void {
    plan_review.value = null
  }

  return {
    // state
    tasks,
    current_task,
    messages,
    live_progress,
    plan_review,
    tool_permission,
    pagination,
    loading,
    running_tasks,
    running_total,
    // getters
    runningTasks,
    waitingTasks,
    hasPendingPlan,
    // actions
    fetchTasks,
    fetchRunningTasks,
    fetchTaskDetail,
    createTask,
    executeTask,
    confirmPlan,
    stopTask,
    retryTask,
    submitInput,
    fetchConversations,
    applyProgress,
    applyConversation,
    applyPlanReview,
    clearPlanReview,
    applyToolPermission,
    clearToolPermission,
    respondToolPermission
  }
})