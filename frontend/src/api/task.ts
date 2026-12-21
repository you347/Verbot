/**
 * 本文件用途：任务中心与对话记录的 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（第七节 task / 第八节 conversation）
 * 主要责任：任务创建 / 详情 / 执行 / 计划确认 / 停止 / 重试 / 用户输入回复，以及 Agent 历史对话分页查询。
 * 说明：plan 模式下 `POST /api/v1/tasks/{task_id}/confirm` 是 WebSocket plan_review 事件的 HTTP 回执通道
 *       （contracts/ws/events.md 5.5）。
 */
import { http, request, type PageQuery, type PageResult, type RequestOptions } from './request'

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

/** 任务级权限模式（与后端 AG-3 枚举一致） */
export type PermissionMode = 'read_only' | 'workspace_write' | 'auto' | 'danger_full_access'

/** POST /api/v1/tasks 请求体 */
export interface TaskCreateRequest {
  agent_id: number
  input_text: string
  input_type: InputType
  command_mode: CommandMode
  workspace_path: string
  /** 新任务权限模式；空 = 全局默认 */
  permission_mode?: PermissionMode | null
  /**
   * 会话标识（同一聊天区共用）。
   * - 空 / 缺省：服务端生成新 UUID（新会话）；
   * - 带上当前会话的 session_id：本轮任务归入同一会话，侧栏按 session 聚合并显示轮次。
   * 契约见 java-api.yaml#TaskCreateRequest.session_id。
   */
  session_id?: string | null
  attachments?: Attachment[] | null
}

/**
 * 任务阶段（P5 V6：后端 TaskStageService 顺序派生，只读、不落库）。
 *
 * 六值严格对应后端契约枚举；`GET /tasks`、`GET /tasks/{id}` 返回的 `stage` 是派生值，
 * 前端只读展示，不得按 status 自行猜测或伪造。
 */
export type TaskStage =
  | 'ended'
  | 'person/answer'
  | 'working/queued'
  | 'working'
  | 'person/recovery'
  | 'person/paused'
  | 'idle'

/** 阶段分组（Dashboard 分组顺序：待你处理 → 进行中 → 已结束 → 空闲） */
export type TaskStageGroup = 'person' | 'working' | 'ended' | 'idle' | 'unknown'

/**
 * 阶段中文标签。
 * 缺失/未知统一返回「未知阶段」，不冒充任何真实阶段（旧后端兼容）。
 */
export function stageLabel(stage?: string | null): string {
  switch (stage) {
    case 'person/answer':
      return '待你回答'
    case 'person/recovery':
      return '待重新执行'
    case 'person/paused':
      return '已暂停'
    case 'working/queued':
      return '排队中'
    case 'working':
      return '执行中'
    case 'ended':
      return '已结束'
    case 'idle':
      return '空闲'
    default:
      return '未知阶段'
  }
}

/**
 * 阶段优先级（数值越大越靠前）：待你处理 > 进行中 > 已结束 > 空闲。
 * 缺失/未知为 -1，排序置后，不当作任何真实阶段。
 */
export function stagePriority(stage?: string | null): number {
  switch (stage) {
    case 'person/answer':
      return 5
    case 'person/recovery':
      return 4
    case 'person/paused':
      return 4
    case 'working':
      return 3
    case 'working/queued':
      return 2
    case 'ended':
      return 1
    case 'idle':
      return 0
    default:
      return -1
  }
}

/** 阶段 → 分组；缺失/未知归入 unknown（legacy 显示兜底，不伪造真实分组） */
export function stageGroup(stage?: string | null): TaskStageGroup {
  switch (stage) {
    case 'person/answer':
    case 'person/recovery':
    case 'person/paused':
      return 'person'
    case 'working':
    case 'working/queued':
      return 'working'
    case 'ended':
      return 'ended'
    case 'idle':
      return 'idle'
    default:
      return 'unknown'
  }
}

/** 创建任务响应 data */
export interface TaskCreateData {
  task_id: number
  /** 会话标识（服务端在请求未带时生成；下一次提交必须原样带回，否则永远归并不了） */
  session_id?: string | null
  status: string
  /** 任务阶段（后端派生；创建时固定 working/queued，旧后端可能不返回） */
  stage?: TaskStage
  created_at: string
}

/** 步骤标签（文件/来源，思考链可视化；java-api.yaml#StepTag，P2.7） */
export interface TaskStepTag {
  /** 前缀图标编码：ts / react / web 等 */
  icon: string
  label: string
  color?: string | null
}

/**
 * 写后校验状态（R-11；口径同 canonical 事件 ``verification_result.status``）。
 * 旧后端/未接入证据时不返回，前端不得据此改变任务状态。
 */
export type TaskVerificationStatus = 'verified' | 'failed' | 'unverified' | 'blocked' | 'skipped'

/**
 * 写后校验短证据（R-11；只含引用/长度/哈希/枚举，禁正文/密钥）。
 * 所有字段均可选：缺失项不展示，不补造。
 */
export interface TaskVerificationEvidence {
  /** 交付物路径（工作区内；仅引用） */
  path?: string | null
  /** 文件大小（字节） */
  size?: number | null
  /** sha256（后端取前 16 位；前端展示前 12 位） */
  hash?: string | null
  /** 探针时间（UTC ISO 8601） */
  probe_at?: string | null
  /** 产物格式：docx / xlsx / txt … */
  format?: string | null
  /** exec 声明式交付物的退出码（0 是有效值） */
  exit_code?: number | null
  /** docx 表数 */
  table_count?: number | null
  /** xlsx 工作表数 */
  sheet_count?: number | null
  /** docx 段落数 */
  paragraph_count?: number | null
}

/**
 * 一条写后校验（R-11）。
 *
 * 可来自 canonical ``verification_result`` 事件的短投影，或任务步骤上的可选详情字段
 * （``TaskStep.verification``）。字段全部可选/可缺省：旧后端没有时组件整块不渲染。
 */
export interface TaskStepVerification {
  /** verified / failed / unverified / blocked / skipped（未知值原样保留） */
  status: TaskVerificationStatus | string
  /** 校验原因/说明（服务端已脱敏的短文本） */
  reason?: string | null
  /** 是否阻断完成（事件 ``blocks_completion``；缺失表示旧事件） */
  blocks_completion?: boolean | null
  /** 短证据；无证据时为 null/缺失（组件只展示状态/原因） */
  evidence?: TaskVerificationEvidence | null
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
  /** 工具输入参数（task_steps.input_params，后端已反序列化为对象；L3 工具卡「参数」区数据源） */
  input_params?: Record<string, unknown> | null
  /** 工具执行结果（成功为结果摘要，被拒绝/越界/失败为原因文本；L3 工具卡「结果」区数据源） */
  output_result?: string | null
  /**
   * 写后校验（R-11，additive 可选）。
   * 详情未返回时组件回退到 canonical ``verification_result`` 事件；两者都没有则不渲染。
   */
  verification?: TaskStepVerification | null
}

/** 任务详情（文档 7.8） */
export interface TaskDetail {
  id: number
  agent_id: number
  /** 会话标识（同一聊天区共用；侧栏按 `session_id ?? id` 聚合） */
  session_id?: string | null
  title: string
  input_text: string
  input_type: InputType | string
  command_mode: CommandMode | string
  /** 任务级权限模式；null=旧任务/未指定，前端回退默认 */
  permission_mode?: PermissionMode | null
  status: string
  /** 任务阶段（P5 V6 后端派生；只读展示，缺失表示旧后端/接口未返回） */
  stage?: TaskStage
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
  /** 计划规范化 SHA-256（R-02；确认时回传 expected_plan_hash；null=无计划/旧任务） */
  plan_hash?: string | null
  /** 计划版本（R-02；每次生成/编辑 +1） */
  plan_version?: number | null
  /**
   * 计划 vs 实际对账（R-02；来自 task_plan_steps）。
   * null = 尚未对账（旧任务/Python 未写）：只展示计划，不伪造进度。
   */
  plan_progress?: TaskPlanProgress | null
  /** token 预算（null = 不限制） */
  token_budget?: number | null
  /** 本任务已消耗 token（llm_usage 汇总） */
  tokens_used?: number | null
  /** 是否因超出预算而停止 */
  budget_exceeded?: boolean
}

/**
 * 计划步骤（`tasks.plan_steps`，契约 `java-api.yaml#TaskPlanStep`）。
 *
 * 字段约束以契约为准：`description` 必填（1-500 字），`order` 可空（提交时服务端按数组顺序重排为 1..N），
 * `tool` 可空（步骤不需要工具时填 `none`）。
 */
export interface TaskPlanStep {
  order?: number | null
  description: string
  /** 预期工具代码；不需要工具时为 none */
  tool?: string | null
}

/** 计划对账状态（R-02；extra=计划外的实际步骤） */
export type PlanStepProgressStatus = 'pending' | 'done' | 'skipped' | 'failed' | 'extra'

/** 一条计划对账行（java-api.yaml#TaskPlanProgressStep） */
export interface TaskPlanProgressStep {
  /** 计划步骤序号（extra 行沿用实际步骤序号） */
  order?: number | null
  description?: string | null
  tool?: string | null
  status: PlanStepProgressStatus | string
  /** 对应的 task_steps.step_order（尽力匹配；未匹配为 null） */
  evidence_step_order?: number | null
}

/**
 * 计划 vs 实际对账（java-api.yaml#TaskPlanProgress）。
 *
 * 进度口径：`percent = round((done+skipped+failed)/total*100)`，
 * `extra` 不计入 total、也不虚增进度（V-7）。
 */
export interface TaskPlanProgress {
  run_id?: string | null
  total: number
  done: number
  skipped: number
  failed: number
  pending: number
  extra: number
  percent: number
  steps: TaskPlanProgressStep[]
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
  /** 会话标识（同一聊天区共用；侧栏按 `session_id ?? id` 聚合，null 表示旧数据/独立任务） */
  session_id?: string | null
  title: string
  status: string
  /** 任务阶段（P5 V6 后端派生；只读展示，缺失表示旧后端/接口未返回） */
  stage?: TaskStage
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
  /** 任务状态过滤，取值：created / planning / executing / waiting_input / paused / done / error / retrying / cancelled（无 running） */
  status?: string
  /** 会话过滤（P4.5）；聊天页按会话拉任务卡片用，后端已支持 */
  session_id?: string
}

/** 计划决策（R-02；revise 仅 Python 内部使用，Java 对外不开放） */
export type TaskPlanDecision = 'approve' | 'reject' | 'edit'

/** POST /api/v1/tasks/{task_id}/confirm 请求体（plan 模式计划确认/决策） */
export interface TaskConfirmRequest {
  /** true=确认执行, false=取消（兼容旧行为；decision 非空时以 decision 为准） */
  confirmed: boolean
  /**
   * 计划决策（R-02）：
   * - approve 确认执行；
   * - edit 修改后确认（必须带 modified_steps）；
   * - reject 拒绝计划（任务 cancelled，不调用 stop）。
   * 缺省走旧路径（按 confirmed 文本确认/取消）。
   */
  decision?: TaskPlanDecision | null
  /** 用户看到的计划 hash（R-02）；陈旧 → 409 plan_stale */
  expected_plan_hash?: string | null
  /** 可选：拒绝原因 / 修改意见 */
  instruction?: string | null
  /**
   * 用户修改后的步骤列表（可选）。
   *
   * 2026-10-30 契约收口：`TaskConfirmRequest.modified_steps` 已类型化为 `TaskPlanStep[]`，
   * 与 `PUT /tasks/{task_id}/plan-steps` 的 `steps` 共用同一套校验与状态约束
   * （非空时先覆盖写 `tasks.plan_steps` 并更新 plan_hash/plan_version 再执行）。
   */
  modified_steps?: TaskPlanStep[] | null
}

/** PUT /api/v1/tasks/{task_id}/plan-steps 响应 data（R-02 追加 hash/version） */
export interface TaskPlanStepsData {
  task_id: number
  plan_steps: TaskPlanStep[]
  /** 落库后的计划 hash；保存后必须用它刷新 expected_plan_hash */
  plan_hash?: string | null
  plan_version?: number | null
}

/** POST /api/v1/tasks/{task_id}/input 请求体（等待输入时用户回复） */
export interface TaskInputRequest {
  content: string
  input_type: InputType
}

/* -------------------------------------------------------------------------- */
/* 会话消息（2026-10-28：一个 session = 一个聊天区 = 侧栏一行）                */
/* -------------------------------------------------------------------------- */

/**
 * POST /api/v1/sessions/{session_id}/messages 请求体。
 *
 * 服务端按该会话最新一条任务的状态决定「续写」还是「新开」，前端只调这一个入口：
 * - waiting_input → 作为回复提交给它（action=input）
 * - planning / executing / retrying → 40001（等它结束或先停止）
 * - 会话为空 / done / error / cancelled / created → 同一 session 新开一条并立即执行（action=created）
 */
export interface SessionMessageRequest {
  content: string
  input_type: InputType
  /** 新开任务时必填：执行 Agent */
  agent_id?: number | null
  /** 新开任务时必填：plan / goal */
  command_mode?: CommandMode | null
  /** 新开任务时所属项目（优先于 workspace_path；2026-12-11） */
  project_id?: number | null
  /** 新开任务时必填：工作区绝对路径（传了 project_id 时由项目派生） */
  workspace_path?: string | null
  /** 新开任务时的权限模式；空 = 全局默认 */
  permission_mode?: PermissionMode | null
  /** 附件（仅新开任务时生效） */
  attachments?: Attachment[] | null
}

/** 会话消息响应（action 区分续写 / 新开） */
export interface SessionMessageData {
  session_id: string
  /** 续写=被续写的任务；新开=新建的任务 */
  task_id: number
  /** 该任务当前状态（续写与新开均为 executing） */
  status: string
  /** input=续写已有任务；created=用同一会话新开一条并已下发 */
  action: 'input' | 'created'
}

/**
 * 会话内发一条消息。
 *
 * 说明：40001（会话里最新一条任务还在执行）是业务校验；调用方应把它当「等待提示」，
 * 不要重试（重试必然同样失败）。故这里静默抛出，由页面按语义提示。
 */
export function sendSessionMessage(
  session_id: string,
  payload: SessionMessageRequest
): Promise<SessionMessageData> {
  return http.post<SessionMessageData>(
    `/api/v1/sessions/${encodeURIComponent(session_id)}/messages`,
    payload,
    { silent: true }
  )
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
  /** 会话标识（P4.5；`GET /sessions/{id}/messages` 与 WS 事件均带） */
  session_id?: string | null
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

/** LA-11 / D1：任务显式「有用 / 没用」评价响应 data */
export interface TaskFeedbackData {
  task_id: number
  /** explicit_positive / explicit_negative；disabled 时为空 */
  signal: string | null
  applied: number
  private_count: number
  shared_count: number
  duplicate: boolean
  disabled: boolean
  no_recall: boolean
}

/** LA-11 / D1：提交任务显式评价（仅终态任务；同任务只结算一次） */
export function submitTaskFeedback(task_id: number, useful: boolean): Promise<TaskFeedbackData> {
  return http.post<TaskFeedbackData>(`/api/v1/tasks/${task_id}/feedback`, { useful })
}

/** 启动任务执行（Java 转发 Python 执行） */
/**
 * 回执高风险工具的操作许可（shell_exec / code_exec）。
 *
 * <p>决定三档：`allow_once` / `allow_task` / `deny`。Python 侧挂起等待，
 * 超时按拒绝处理。</p>
 */
export function submitToolPermission(
  task_id: number,
  request_id: string,
  decision: 'allow_once' | 'allow_task' | 'deny'
): Promise<null> {
  return http.post<null>(`/api/v1/tasks/${task_id}/permission`, {
    request_id,
    decision
  })
}

/**
 * V2-A1：owner-only 补拉仍 pending 的审批请求（任务加载/WS 重连后调用）。
 *
 * 服务端只返回该用户该任务未过期的 requested/submitting/failed；
 * 过期项由服务端标记 expired 或不返回，前端据此清理本地队列。
 */
export interface PendingToolPermission {
  request_id: string
  task_id: number
  approval_task_id: number
  run_id?: string | null
  tool: string
  risk: string
  args: Record<string, unknown>
  args_hash: string
  policy_version: string
  status: string
  decision?: string | null
  reason?: string | null
  last_error?: string | null
  workspace_path?: string | null
  step_order?: number | null
  tool_call_id?: string | null
  /** ISO 8601（含服务端时区偏移），前端据此计算各自倒计时 */
  expires_at: string
  decided_at?: string | null
}

export function getPendingToolPermissions(
  task_id: number,
  status: 'pending' = 'pending'
): Promise<PendingToolPermission[]> {
  return http.get<PendingToolPermission[]>(`/api/v1/tasks/${task_id}/permissions`, { status })
}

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

/** AA-18：请求在安全边界暂停运行中任务 */
export function pauseTask(task_id: number): Promise<TaskActionData> {
  return http.post<TaskActionData>(`/api/v1/tasks/${task_id}/pause`)
}

/** AA-18：从安全边界恢复暂停任务 */
export function resumeTask(task_id: number): Promise<TaskActionData> {
  return http.post<TaskActionData>(`/api/v1/tasks/${task_id}/resume`)
}

/** 提交用户输入回复（Agent 等待输入时） */
export function submitTaskInput(
  task_id: number,
  payload: TaskInputRequest,
  options?: RequestOptions
): Promise<TaskActionData> {
  return http.post<TaskActionData>(`/api/v1/tasks/${task_id}/input`, payload, options)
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
/* 自动拆解（WB-7A Stage A）                                                   */
/* -------------------------------------------------------------------------- */

/**
 * `POST /api/v1/tasks/{task_id}/decompose` 请求体。
 *
 * 两个字段均可选：`max_subtasks` 缺省 3（2..4），`instruction` ≤500 字。
 */
export interface TaskDecomposeRequest {
  max_subtasks?: number | null
  instruction?: string | null
}

/**
 * 自动拆解候选子任务（**未落库**）。
 *
 * `depends_on` 为本次结果内的下标（0 起），仅作方案参考；
 * `reason` 为选择该 Agent 的一句话理由。
 */
export interface TaskDecomposeSubtask {
  agent_id: number
  description: string
  depends_on?: number[] | null
  reason?: string | null
}

/** decompose 响应 data（候选方案；decompose 本身零副作用） */
export interface TaskDecomposeData {
  subtasks: TaskDecomposeSubtask[]
}

/** 自动拆解单次等待时长：大于后端 30s 上游超时，避免前端先断开 */
const DECOMPOSE_TIMEOUT_MS = 40000

/**
 * 自动拆解：Leader LLM 生成 2~4 个候选子任务方案（WB-7A Stage A）。
 *
 * - 一次点击一次调用；**不建任务、不派发**（零副作用）；
 * - 只有用户确认后调用 {@link superviseTask} 才真正并行执行；
 * - 失败/超时由调用方统一提示（默认 silent，避免与业务提示重复）。
 */
export function decomposeTask(
  task_id: number,
  payload: TaskDecomposeRequest = {},
  options: RequestOptions = { silent: true }
): Promise<TaskDecomposeData> {
  return request<TaskDecomposeData>(
    {
      url: `/api/v1/tasks/${task_id}/decompose`,
      method: 'POST',
      data: payload,
      timeout: DECOMPOSE_TIMEOUT_MS
    },
    options
  )
}

/* -------------------------------------------------------------------------- */
/* 团队方案（WB-14 Stage C1）                                                   */
/* -------------------------------------------------------------------------- */

/** 写作用域（与 Stage B DelegateWriteScope 同形；Java 只校验/留痕，不执行 git） */
export interface TeamPlanWriteScope {
  mode: 'files' | 'workspace'
  paths?: string[] | null
}

/**
 * 团队成员（`team_plan_v1.members[]`，卡 §2 冻结键清单）。
 *
 * `key` 计划内唯一，`depends_on` 引用其它成员 key（无环）；
 * `budget` 为 token 预算（正整数，Σ ≤ 父剩余预算）；
 * `tool_allowlist` 只收紧（父 mandate ∩ 子 Agent 技能 ∩ 本清单）；
 * `permission_mode` 为 null 表示沿用父模式（执行侧取 min）。
 */
export interface TeamPlanMember {
  key: string
  role: string
  agent_id: number
  description: string
  depends_on?: string[] | null
  budget?: number | null
  tool_allowlist?: string[] | null
  permission_mode?: string | null
  isolation?: string | null
  write_scope?: TeamPlanWriteScope | null
  critical?: boolean | null
}

/** 团队方案 JSON（版本固定 `team_plan_v1`；确认前零副作用，不落库） */
export interface TeamPlanV1 {
  version: string
  brief?: string | null
  members: TeamPlanMember[]
}

/** `POST /api/v1/tasks/{task_id}/team-plan` 请求体（instruction 可选） */
export interface TeamPlanProposeRequest {
  instruction?: string | null
}

/** 提议响应 data：草案 + 父剩余预算（null = 父任务不限额） */
export interface TeamPlanProposeData {
  team_plan: TeamPlanV1
  remaining_budget?: number | null
}

/** `POST /api/v1/tasks/{task_id}/team-plan/confirm` 请求体 */
export interface TeamPlanConfirmRequest {
  team_plan: TeamPlanV1
}

/** 确认后的成员落地引用（`agent_run_id = task_runs.run_id`） */
export interface TeamPlanConfirmMember {
  key: string
  role?: string | null
  agent_id: number
  task_id: number
  agent_run_id: string
  depends_on?: string[] | null
  budget?: number | null
  critical?: boolean | null
}

/** 确认响应 data；`replayed=true` 表示同一计划重放（未重复建） */
export interface TeamPlanConfirmData {
  parent_task_id: number
  team_plan: TeamPlanV1
  members: TeamPlanConfirmMember[]
  replayed?: boolean
}

/** 团队方案单次等待时长：大于后端 30s 上游超时，避免前端先断开 */
const TEAM_PLAN_TIMEOUT_MS = 40000

/**
 * 提议团队方案：Leader LLM 生成 2~4 名成员草案（WB-14）。
 *
 * 一次点击一次调用；**不建任务、不派发**（确认前零副作用）；
 * 需用户预览/编辑后调用 {@link confirmTeamPlan} 才落地成员。
 */
export function proposeTeamPlan(
  task_id: number,
  payload: TeamPlanProposeRequest = {},
  options: RequestOptions = { silent: true }
): Promise<TeamPlanProposeData> {
  return request<TeamPlanProposeData>(
    {
      url: `/api/v1/tasks/${task_id}/team-plan`,
      method: 'POST',
      data: payload,
      timeout: TEAM_PLAN_TIMEOUT_MS
    },
    options
  )
}

/**
 * 确认团队方案：Java 校验后一次事务创建 2~4 个子任务 + run + mandate（WB-14）。
 *
 * 同一 `team_plan` 重放幂等（`replayed=true`，不重复建）；确认后不静默换人。
 */
export function confirmTeamPlan(
  task_id: number,
  payload: TeamPlanConfirmRequest,
  options: RequestOptions = { silent: true }
): Promise<TeamPlanConfirmData> {
  return request<TeamPlanConfirmData>(
    {
      url: `/api/v1/tasks/${task_id}/team-plan/confirm`,
      method: 'POST',
      data: payload,
      timeout: TEAM_PLAN_TIMEOUT_MS
    },
    options
  )
}

/** 团队成员执行投影（WB-15 team-run 响应） */
export interface TeamRunMemberData {
  key: string
  role?: string | null
  agent_id: number
  task_id: number
  agent_run_id: string
  depends_on?: string[] | null
  budget?: number | null
  critical?: boolean | null
}

/** `POST /api/v1/tasks/{task_id}/team-run` 响应 data */
export interface TeamRunData {
  parent_task_id: number
  team_run_state: string
  idempotent?: boolean
  members: TeamRunMemberData[]
}

/**
 * 启动团队执行（WB-15）：只调度确认时已创建的成员 run，不新建实体。
 * 幂等：running 返回当前状态（`idempotent=true`）；终态返回 ended。
 */
export function startTeamRun(
  task_id: number,
  options: RequestOptions = { silent: true }
): Promise<TeamRunData> {
  return request<TeamRunData>(
    {
      url: `/api/v1/tasks/${task_id}/team-run`,
      method: 'POST',
      timeout: TEAM_PLAN_TIMEOUT_MS
    },
    options
  )
}

/* -------------------------------------------------------------------------- */
/* 对话接口                                                                   */
/* -------------------------------------------------------------------------- */

/**
 * 获取指定 Agent 的历史对话（分页）。
 *
 * 契约已标记 deprecated（P4.5 起改用 `GET /api/v1/sessions/{id}/messages`，见 api/session.ts）。
 * 仅消息中心 `Messages.vue` 的 Agent 维度视图仍在用，聊天页不得再调用。
 */
export function listConversations(
  agent_id: number,
  query: PageQuery = {}
): Promise<PageResult<ConversationMessage>> {
  return http.get<PageResult<ConversationMessage>>(
    `/api/v1/agents/${agent_id}/conversations`,
    { ...query }
  )
}