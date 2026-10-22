/**
 * 本文件用途：任务中心与对话记录的 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（第七节 task / 第八节 conversation）
 * 主要责任：任务创建 / 详情 / 执行 / 计划确认 / 停止 / 重试 / 用户输入回复，以及 Agent 历史对话分页查询。
 * 说明：plan 模式下 `POST /api/v1/tasks/{task_id}/confirm` 是 WebSocket plan_review 事件的 HTTP 回执通道
 *       （contracts/ws/events.md 5.5）。
 */
import { http, type PageQuery, type PageResult } from './request'

/* -------------------------------------------------------------------------- */
/* 类型定义                                                                   */
/* -------------------------------------------------------------------------- */

/** 输入方式 */
export type InputType = 'text' | 'voice'

/** 命令模式：plan（先出计划待确认）/ goal（目标直达） */
export type CommandMode = 'plan' | 'goal'

/** 任务附件（契约字段同时保留 path 与 id，待确认，见 java-api.yaml Attachment） */
export interface Attachment {
  type: string
  path?: string | null
  id?: number | null
  /**
   * 前端展示用文件名（由上传接口 file_name 回填，非契约字段）。
   * 后端 Attachment 仅解析 type/path/id，忽略未知字段（fail-on-unknown-properties=false）。
   */
  name?: string | null
}

/** POST /api/v1/tasks 请求体 */
export interface TaskCreateRequest {
  agent_id: number
  input_text: string
  input_type: InputType
  command_mode: CommandMode
  workspace_path: string
  attachments?: Attachment[] | null
}

/** 创建任务响应 data */
export interface TaskCreateData {
  task_id: number
  status: string
  created_at: string
}

/** 步骤标签（文件/来源，思考链可视化；java-api.yaml#StepTag，P2.7） */
export interface TaskStepTag {
  /** 前缀图标编码：ts / react / web 等 */
  icon: string
  label: string
  color?: string | null
}

/** 任务步骤（文档 7.8 steps 项） */
export interface TaskStep {
  id: number
  step_order: number
  /** 父步骤 ID（分层/嵌套；NULL 为顶层，P2.7） */
  parent_step_id?: number | null
  description: string
  /** 步骤类型：search/action/subaction/deadend/running/finish（P2.7） */
  step_type?: string | null
  tool_used: string
  /** 步骤标签（文件/来源，思考链可视化；P2.7） */
  tags?: TaskStepTag[] | null
  status: string
  duration_ms: number
}

/** 任务详情（文档 7.8） */
export interface TaskDetail {
  id: number
  agent_id: number
  title: string
  input_text: string
  input_type: InputType | string
  command_mode: CommandMode | string
  status: string
  workspace_path: string
  attachments: Attachment[] | null
  result_summary: string | null
  error_message: string | null
  retry_count: number
  parent_task_id: number | null
  /** 是否置顶（侧边栏任务管理，2026-10-17） */
  pinned?: boolean
  started_at: string | null
  completed_at: string | null
  steps: TaskStep[]
  /**
   * 已确认的计划步骤（plan 模式）。
   *
   * 与 `steps` 的区别：`plan_steps` 是**打算怎么做**（用户确认过），
   * `steps` 是**实际做了什么**（工具调用日志）。编排器是 ReAct 循环，
   * 两者步数可能不同，不强行对齐。
   */
  plan_steps?: TaskPlanStep[] | null
}

/** 计划步骤（tasks.plan_steps） */
export interface TaskPlanStep {
  order: number
  description: string
  /** 预期工具代码；不需要工具时为 none */
  tool: string
}

/**
 * 任务列表项（`GET /api/v1/tasks` 响应 data 的 records 项）。
 *
 * 字段已按契约 `java-api.yaml` taskList 列表项定义写死，与后端 `TaskListItem` DTO 逐字段一致
 * （2026-10-14 联调核对：实测 `GET /api/v1/tasks?page=1&size=20` 返回 200，字段全部命中）。
 *
 * 注意：列表项**不含** `input_text / workspace_path / result_summary / error_message / steps`，
 * 这些仅存在于任务详情（{@link TaskDetail}），列表页请勿依赖。
 */
export interface TaskListItem {
  id: number
  agent_id: number
  title: string
  status: string
  command_mode: CommandMode | string
  input_type: InputType | string
  retry_count: number
  /** 是否置顶（侧边栏任务管理，2026-10-17） */
  pinned?: boolean
  started_at: string | null
  completed_at: string | null
  created_at: string
}

/** GET /api/v1/tasks 查询参数 */
export interface TaskListQuery extends PageQuery {
  agent_id?: number
  /** 任务状态过滤，取值：created / planning / executing / waiting_input / done / error / retrying / cancelled（无 running） */
  status?: string
}

/** POST /api/v1/tasks/{task_id}/confirm 请求体（plan 模式计划确认） */
export interface TaskConfirmRequest {
  /** true=确认执行, false=取消 */
  confirmed: boolean
  /**
   * 用户修改后的步骤列表（可选）。
   *
   * 2026-10-14 联调核对：契约 `TaskConfirmRequest.modified_steps` 定义为
   * `array / items: { type: object }`——**契约本身未定义步骤项字段**，故此处保持通用对象数组，
   * 与契约一致，不做臆测。
   */
  modified_steps?: Record<string, unknown>[] | null
}

/** POST /api/v1/tasks/{task_id}/input 请求体（等待输入时用户回复） */
export interface TaskInputRequest {
  content: string
  input_type: InputType
}

/** 对话消息附加信息 */
export interface ConversationMetadata {
  tool_name?: string
  tool_input?: Record<string, unknown> | null
  tool_output?: Record<string, unknown> | null
  latency_ms?: number
  [key: string]: unknown
}

/** 对话消息 */
export interface ConversationMessage {
  id: number
  task_id: number | null
  /** user / assistant / system / tool */
  role: string
  content: string
  created_at: string
  metadata?: ConversationMetadata
}

/* -------------------------------------------------------------------------- */
/* 任务接口                                                                   */
/* -------------------------------------------------------------------------- */

/** 获取任务列表 */
export function listTasks(query: TaskListQuery = {}): Promise<PageResult<TaskListItem>> {
  return http.get<PageResult<TaskListItem>>('/api/v1/tasks', { ...query })
}

/** 创建任务 */
export function createTask(payload: TaskCreateRequest): Promise<TaskCreateData> {
  return http.post<TaskCreateData>('/api/v1/tasks', payload)
}

/** 获取任务详情（含步骤列表） */
export function getTask(task_id: number): Promise<TaskDetail> {
  return http.get<TaskDetail>(`/api/v1/tasks/${task_id}`)
}

/**
 * 任务动作响应 data（执行 / 确认 / 回复共用）。
 * 契约 java-api.yaml：{ task_id, status, message }（原文标注「推断字段，待联调校对」）。
 */
export interface TaskActionData {
  task_id: number
  status: string
  message: string
}

/** 停止任务响应 data（契约 java-api.yaml taskStop） */
export interface TaskStopData extends TaskActionData {
  /** 停止时间，可能为 null */
  completed_at: string | null
}

/** 重试任务响应 data（契约 java-api.yaml taskRetry） */
export interface TaskRetryData extends TaskActionData {
  /** 当前重试次数 */
  retry_count: number
}

/** 启动任务执行（Java 转发 Python 执行） */
export function executeTask(task_id: number): Promise<TaskActionData> {
  return http.post<TaskActionData>(`/api/v1/tasks/${task_id}/execute`)
}

/** 确认 / 取消计划（plan 模式） */
export function confirmTaskPlan(
  task_id: number,
  payload: TaskConfirmRequest
): Promise<TaskActionData> {
  return http.post<TaskActionData>(`/api/v1/tasks/${task_id}/confirm`, payload)
}

/** 停止任务 */
export function stopTask(task_id: number): Promise<TaskStopData> {
  return http.post<TaskStopData>(`/api/v1/tasks/${task_id}/stop`)
}

/** 重试任务 */
export function retryTask(task_id: number): Promise<TaskRetryData> {
  return http.post<TaskRetryData>(`/api/v1/tasks/${task_id}/retry`)
}

/** 提交用户输入回复（Agent 等待输入时） */
export function submitTaskInput(
  task_id: number,
  payload: TaskInputRequest
): Promise<TaskActionData> {
  return http.post<TaskActionData>(`/api/v1/tasks/${task_id}/input`, payload)
}

/* -------------------------------------------------------------------------- */
/* 任务管理（侧边栏右键菜单，2026-10-17）                                      */
/* -------------------------------------------------------------------------- */

/** `PATCH /api/v1/tasks/{task_id}` 请求体：两个字段均可选，只更新传入的 */
export interface TaskUpdateRequest {
  /** 新标题（去首尾空白后不得为空） */
  title?: string
  /** 是否置顶 */
  pinned?: boolean
}

/** 更新任务（重命名 / 置顶），返回更新后的详情 */
export function updateTask(task_id: number, payload: TaskUpdateRequest): Promise<TaskDetail> {
  return http.patch<TaskDetail>(`/api/v1/tasks/${task_id}`, payload)
}

/** 快捷重命名 */
export function updateTaskTitle(task_id: number, title: string): Promise<TaskDetail> {
  return updateTask(task_id, { title })
}

/** 快捷置顶切换（后端无独立 /pin 端点，复用 PATCH /tasks/{id}） */
export function toggleTaskPin(task_id: number, pinned: boolean): Promise<TaskDetail> {
  return updateTask(task_id, { pinned })
}

/** 删除任务（软删除：列表与详情不再返回，数据保留可追溯） */
export function deleteTask(task_id: number): Promise<void> {
  return http.delete<void>(`/api/v1/tasks/${task_id}`)
}

/* -------------------------------------------------------------------------- */
/* 多 Agent 编排（M1-E）                                                       */
/* -------------------------------------------------------------------------- */

/** 子任务规格（`POST /tasks/{id}/supervise` 的 subtasks 项，见 java-api.yaml SubtaskSpec） */
export interface SubtaskSpec {
  /** 执行该子任务的 Agent ID */
  agent_id: number
  /** 子任务描述 */
  description: string
  /** 依赖的其它子任务下标（本请求内 0 起）；Java 落库后映射为实际 task_id */
  depends_on?: number[] | null
  /** 命令模式，缺省继承父任务 */
  command_mode?: CommandMode | null
}

/** `POST /api/v1/tasks/{task_id}/supervise` 请求体（TaskSuperviseRequest） */
export interface TaskSuperviseRequest {
  subtasks: SubtaskSpec[]
  /** 默认命令模式（可被单项覆盖） */
  command_mode?: CommandMode | null
  /** 是否回调 Java 更新子任务状态，默认 true */
  report_status?: boolean | null
}

/** supervise 响应 data（TaskSuperviseData） */
export interface TaskSuperviseData {
  parent_task_id: number
  subtasks: { task_id: number; agent_id: number; description: string }[]
  status?: string
}

/**
 * 多 Agent 编排：把父任务拆为多个子任务并行执行。
 *
 * Java 侧会为每个子任务在 `tasks` 表建一行（`parent_task_id` 非空），
 * 再把整批下发给 Python `run_supervisor_task`（规则调度 + 并行 worker + 管理者汇总）。
 * 前端据此可在 `MultiAgentPanel` 中看到并发状态。
 */
export function superviseTask(
  task_id: number,
  payload: TaskSuperviseRequest
): Promise<TaskSuperviseData> {
  return http.post<TaskSuperviseData>(`/api/v1/tasks/${task_id}/supervise`, payload)
}

/* -------------------------------------------------------------------------- */
/* 对话接口                                                                   */
/* -------------------------------------------------------------------------- */

/** 获取指定 Agent 的历史对话（分页） */
export function listConversations(
  agent_id: number,
  query: PageQuery = {}
): Promise<PageResult<ConversationMessage>> {
  return http.get<PageResult<ConversationMessage>>(
    `/api/v1/agents/${agent_id}/conversations`,
    { ...query }
  )
}