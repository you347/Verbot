/**
 * 本文件用途：AgentRun 读模型只读 API client（WB-12 · 子 Agent UI 投影）+
 * 团队只读面板数据适配（WB-16 · GET /tasks/{task_id}/team-plan 快照 + 行合并）。
 * 依据契约：contracts/openapi/java-api.yaml#taskAgentRuns（WB-7，additive）：
 *   - GET /api/v1/tasks/{task_id}/agent-runs
 *   - 响应信封 { code, message, data }，由 api/request.ts 统一拆包；data = { runs: AgentRunItem[] }。
 * WB-16 additive：GET /api/v1/tasks/{task_id}/team-plan（team_plan_v1 快照，只读，owner-only）。
 *
 * 真实性约束（WB-12 §1/§4）：
 *   - 只读消费；不新增 WS、不改后端/契约、不把 fixture 当真实后端；
 *   - 所有字段原样来自 API：可选字段缺失保持 null（调用方展示「—」），**不伪造 run_id / run_state**；
 *   - `data.runs` 缺失/非数组、必填字段（agent_run_id/task_id/agent_id/status/run_state/attempt_no）
 *     缺失或非法 → 抛错（调用方回退任务轮询并显示降级，不当作「没有 run」）；
 *   - `run_state` 契约枚举 pending/running/ended；未知值保留原文（不猜状态）。
 */
import { ApiError, http, type RequestOptions } from './request'
import type { TaskDetail, TeamPlanConfirmMember, TeamPlanV1 } from './task'

/* -------------------------------------------------------------------------- */
/* 类型（字段与 OpenAPI AgentRunItem 一致，snake_case）                        */
/* -------------------------------------------------------------------------- */

/** 运行态（task_runs.state，契约枚举；未知值在展示层保留原文） */
export type AgentRunState = 'pending' | 'running' | 'ended'

/** AgentRun 只读投影行（WB-7 D1：agent_run_id = task_runs.run_id，不新建表） */
export interface AgentRunItem {
  /** 运行 ID（= task_runs.run_id；契约 required，缺失视为接口异常） */
  agent_run_id: string
  /** 任务 ID（tasks.id） */
  task_id: number
  /** 父任务 ID（tasks.parent_task_id）；顶层任务为 null */
  parent_task_id: number | null
  /** 父任务执行 Agent（父任务行 tasks.agent_id 读侧派生）；无父为 null */
  parent_agent_id: number | null
  /** 执行 Agent ID（tasks.agent_id） */
  agent_id: number
  /** Agent 名称（agent_configs.name；行缺失/回收站时为 null） */
  agent_name: string | null
  /** 任务状态（tasks.status：created/planning/executing/waiting_input/done/error/retrying/cancelled） */
  status: string
  /** 运行态（task_runs.state：pending/running/ended；未知值保留原文） */
  run_state: string
  /** 第几次执行（task_runs.attempt_no，从 1 开始） */
  attempt_no: number
  /** run 开始时间（可空） */
  started_at: string | null
  /** run 结束时间（可空） */
  ended_at: string | null
  /** 结束原因（completed/error/cancelled/restarted/revoked/superseded；可空） */
  ended_reason: string | null
  /** 任务工作区（tasks.workspace_path；可空） */
  workspace_path: string | null
  /** 任务结果摘要（tasks.result_summary；可空） */
  summary: string | null
}

/** AgentRun 读模型集合（AgentRunListData）：自身 run 在前，直接子任务 runs 按 task_id 升序 */
export interface AgentRunListData {
  runs: AgentRunItem[]
}

/* -------------------------------------------------------------------------- */
/* 纯适配函数（可单测；不发起请求）                                            */
/* -------------------------------------------------------------------------- */

function text_or_null(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const text = value.trim()
  return text.length ? text : null
}

function positive_number_or_null(value: unknown): number | null {
  if (value == null || value === '') return null
  const num = Number(value)
  return Number.isFinite(num) && num > 0 ? Math.trunc(num) : null
}

function require_text(raw: Record<string, unknown>, key: string, index: number): string {
  const text = text_or_null(raw[key])
  if (text == null) {
    throw new Error(`AgentRun 响应格式异常：第 ${index + 1} 行缺少 ${key}`)
  }
  return text
}

function require_positive_number(raw: Record<string, unknown>, key: string, index: number): number {
  const num = positive_number_or_null(raw[key])
  if (num == null) {
    throw new Error(`AgentRun 响应格式异常：第 ${index + 1} 行缺少合法的 ${key}`)
  }
  return num
}

function normalize_agent_run_item(row: unknown, index: number): AgentRunItem {
  if (!row || typeof row !== 'object' || Array.isArray(row)) {
    throw new Error(`AgentRun 响应格式异常：第 ${index + 1} 行不是对象`)
  }
  const raw = row as Record<string, unknown>
  const attempt_no = require_positive_number(raw, 'attempt_no', index)
  return {
    // 契约 required：缺失即为接口漂移，不伪造 run_id/状态
    agent_run_id: require_text(raw, 'agent_run_id', index),
    task_id: require_positive_number(raw, 'task_id', index),
    parent_task_id: positive_number_or_null(raw.parent_task_id),
    parent_agent_id: positive_number_or_null(raw.parent_agent_id),
    agent_id: require_positive_number(raw, 'agent_id', index),
    agent_name: text_or_null(raw.agent_name),
    status: require_text(raw, 'status', index),
    run_state: require_text(raw, 'run_state', index),
    attempt_no,
    started_at: text_or_null(raw.started_at),
    ended_at: text_or_null(raw.ended_at),
    ended_reason: text_or_null(raw.ended_reason),
    workspace_path: text_or_null(raw.workspace_path),
    summary: text_or_null(raw.summary)
  }
}

/**
 * 把统一信封里的 `data` 规范化为 AgentRunListData。
 *
 * - `data.runs` 缺失/非数组 → 抛错（接口异常，调用方降级，不当空结果）；
 * - 空数组是合法结果（自身与子任务都无 run；不伪造占位）；
 * - 行内可选字段缺失 → null（展示「—」）；必填字段缺失 → 抛错。
 */
export function normalize_agent_run_list(raw: unknown): AgentRunListData {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('AgentRun 响应格式异常：data 不是对象')
  }
  const data = raw as { runs?: unknown }
  if (!Array.isArray(data.runs)) {
    throw new Error('AgentRun 响应格式异常：data.runs 不是数组')
  }
  return { runs: data.runs.map((row, index) => normalize_agent_run_item(row, index)) }
}

/**
 * 按 task_id 取「最近一次 attempt」的 run（同一任务重试会返回多行）。
 *
 * - 只做选择，不合并/不造字段：优先 attempt_no 最大；同 attempt 取响应中靠后的行
 *   （契约排序为 attempt_no, id 升序，靠后即更新）。缺失的 task 不出现在 Map 中。
 */
export function latest_run_by_task(runs: AgentRunItem[]): Map<number, AgentRunItem> {
  const map = new Map<number, AgentRunItem>()
  for (const run of runs) {
    const existing = map.get(run.task_id)
    if (!existing || run.attempt_no >= existing.attempt_no) {
      map.set(run.task_id, run)
    }
  }
  return map
}

/** 短码长度（UUID 取前 8 位；仅展示用，完整 ID 放 title） */
export const AGENT_RUN_SHORT_ID_LENGTH = 8

/** agent_run_id 短码；缺失/空白返回 ''（组件显示「—」），不造 ID */
export function short_agent_run_id(agent_run_id: string | null | undefined): string {
  const id = typeof agent_run_id === 'string' ? agent_run_id.trim() : ''
  if (!id) return ''
  return id.length > AGENT_RUN_SHORT_ID_LENGTH ? id.slice(0, AGENT_RUN_SHORT_ID_LENGTH) : id
}

const RUN_STATE_LABELS: Record<string, string> = {
  pending: '待运行',
  running: '运行中',
  ended: '已结束'
}

/** run_state 中文标签；未知值原样展示；缺失显示「—」（不猜状态） */
export function run_state_label(run_state: string | null | undefined): string {
  const text = typeof run_state === 'string' ? run_state.trim() : ''
  if (!text) return '—'
  return RUN_STATE_LABELS[text] ?? text
}

/** attempt 展示；缺失/非法显示「—」（不造次数） */
export function attempt_label(attempt_no: number | null | undefined): string {
  if (attempt_no == null) return '—'
  const num = Number(attempt_no)
  if (!Number.isFinite(num) || num <= 0) return '—'
  return `#${Math.trunc(num)}`
}

/** 降级文案（读模型失败/404 → 面板提示；不抛给聊天） */
export function describe_agent_run_error(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 404 || error.code === 40401) {
      return 'AgentRun 读模型不存在或任务不可见（404）'
    }
    if (error.code === 400 || error.code === 40001) {
      return 'AgentRun 查询被拒绝（400）'
    }
    if (error.code === 401 || error.code === 40101) {
      return '未登录或登录已过期（401）'
    }
    return error.message || `AgentRun 接口错误（${error.code}）`
  }
  if (error instanceof Error && error.message) return error.message
  return 'AgentRun 读模型加载失败'
}

/* -------------------------------------------------------------------------- */
/* 请求（信封拆包由 request.ts 统一处理）                                      */
/* -------------------------------------------------------------------------- */

/**
 * 读取任务 AgentRun 读模型（自身 run + 直接子任务 runs；只读）。
 *
 * - `task_id` 非法（非正数/NaN）直接拒绝，不发请求（与后端 40001 同口径）；
 * - 默认 silent：404/接口不可用属于预期降级路径，由面板显示降级条而非全局弹错。
 */
export function listTaskAgentRuns(
  task_id: number,
  options: RequestOptions = { silent: true }
): Promise<AgentRunListData> {
  const id = Number(task_id)
  if (!Number.isFinite(id) || id <= 0) {
    return Promise.reject(new ApiError(400, 'task_id 非法'))
  }
  return http
    .get<unknown>(`/api/v1/tasks/${Math.trunc(id)}/agent-runs`, undefined, {
      silent: true,
      ...options
    })
    .then(normalize_agent_run_list)
}

/* -------------------------------------------------------------------------- */
/* 团队只读面板（WB-16 Stage C2，只读展示；不做 stop/send/改派）               */
/* -------------------------------------------------------------------------- */

/**
 * 团队方案确认快照（`GET /api/v1/tasks/{task_id}/team-plan`，WB-16 additive 只读）。
 *
 * 原文来自父任务 `work_reports(status='team_plan')` 的 conclusions JSON（与 WB-14
 * 确认响应同形）：`team_plan` 是确认时的计划（角色/描述/依赖/预算/critical），
 * `members` 是成员落地引用（`task_id` + `agent_run_id = task_runs.run_id`）。
 * 无快照（非团队任务/尚未确认）后端 404，前端回退旧 MultiAgentPanel，不伪造成员。
 */
export interface TeamPlanSnapshot {
  /** 快照类型标记（`team_plan_v1`；缺失为 null） */
  kind: string | null
  /** 提交计划的 SHA-256（仅审计展示；缺失为 null） */
  fingerprint: string | null
  /** 父任务 ID（快照写入时的 tasks.id；缺失为 null） */
  parent_task_id: number | null
  /** 确认时间（ISO-8601 字符串；缺失为 null） */
  confirmed_at: string | null
  /** 确认时的 team_plan_v1（角色/brief/成员规范字段） */
  team_plan: TeamPlanV1
  /** 成员落地引用（key → task_id/agent_run_id/depends_on/budget/critical） */
  members: TeamPlanConfirmMember[]
}

function normalize_team_plan_member(row: unknown, index: number): TeamPlanConfirmMember {
  if (!row || typeof row !== 'object' || Array.isArray(row)) {
    throw new Error(`团队方案快照格式异常：第 ${index + 1} 个成员不是对象`)
  }
  const raw = row as Record<string, unknown>
  const key = text_or_null(raw.key)
  if (key == null) {
    throw new Error(`团队方案快照格式异常：第 ${index + 1} 个成员缺少 key`)
  }
  const task_id = positive_number_or_null(raw.task_id)
  if (task_id == null) {
    throw new Error(`团队方案快照格式异常：第 ${index + 1} 个成员缺少合法的 task_id`)
  }
  const agent_run_id = text_or_null(raw.agent_run_id)
  if (agent_run_id == null) {
    throw new Error(`团队方案快照格式异常：第 ${index + 1} 个成员缺少 agent_run_id`)
  }
  const agent_id = positive_number_or_null(raw.agent_id)
  if (agent_id == null) {
    throw new Error(`团队方案快照格式异常：第 ${index + 1} 个成员缺少合法的 agent_id`)
  }
  const depends_on = Array.isArray(raw.depends_on)
    ? raw.depends_on.filter((dep): dep is string => typeof dep === 'string')
    : null
  return {
    key,
    role: text_or_null(raw.role),
    agent_id,
    task_id,
    agent_run_id,
    depends_on,
    budget: positive_number_or_null(raw.budget),
    critical: typeof raw.critical === 'boolean' ? raw.critical : null
  }
}

/**
 * 把统一信封里的 `data` 规范化为 {@link TeamPlanSnapshot}。
 *
 * - 形状不符（缺 `team_plan.members` 数组 / 成员缺 key/task_id/agent_run_id/agent_id）
 *   → 抛错，调用方回退旧 MultiAgentPanel（不当作「没有团队」静默吞掉）；
 * - 可选字段（role/budget/critical/depends_on）缺失 → null，展示「—」，**不伪造**；
 * - 只映射原文，不做任何状态/预算推断。
 */
export function normalize_team_plan_snapshot(raw: unknown): TeamPlanSnapshot {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('团队方案快照格式异常：data 不是对象')
  }
  const data = raw as Record<string, unknown>
  const plan = data.team_plan
  if (!plan || typeof plan !== 'object' || Array.isArray(plan)) {
    throw new Error('团队方案快照格式异常：team_plan 不是对象')
  }
  const planMembers = (plan as { members?: unknown }).members
  if (!Array.isArray(planMembers)) {
    throw new Error('团队方案快照格式异常：team_plan.members 不是数组')
  }
  if (!Array.isArray(data.members)) {
    throw new Error('团队方案快照格式异常：members 不是数组')
  }
  return {
    kind: text_or_null(data.kind),
    fingerprint: text_or_null(data.fingerprint),
    parent_task_id: positive_number_or_null(data.parent_task_id),
    confirmed_at: text_or_null(data.confirmed_at),
    team_plan: plan as unknown as TeamPlanV1,
    members: data.members.map((row, index) => normalize_team_plan_member(row, index))
  }
}

/**
 * 读取已确认的团队方案快照（WB-16 只读，owner-only）。
 *
 * - `task_id` 非法直接拒绝（不发请求，与后端 40001 同口径）；
 * - 默认 silent：404（非团队任务/无快照）属于预期回退路径，由面板切回旧视图；
 * - 只读：不触发执行/写操作，不新增 WS。
 */
export function getTaskTeamPlan(
  task_id: number,
  options: RequestOptions = { silent: true }
): Promise<TeamPlanSnapshot> {
  const id = Number(task_id)
  if (!Number.isFinite(id) || id <= 0) {
    return Promise.reject(new ApiError(400, 'task_id 非法'))
  }
  return http
    .get<unknown>(`/api/v1/tasks/${Math.trunc(id)}/team-plan`, undefined, {
      silent: true,
      ...options
    })
    .then(normalize_team_plan_snapshot)
}

/** 团队面板入口开关：仅 `VITE_TEAM_ENABLED === 'true'` 时为 true（WB-14 同口径）。 */
export function is_team_panel_enabled(flag: unknown): boolean {
  return flag === 'true'
}

/** 快照不存在（非团队任务/无快照）→ 回退旧面板，不显示为错误。 */
export function is_team_plan_missing(error: unknown): boolean {
  return error instanceof ApiError && (error.code === 404 || error.code === 40401)
}

/** 团队快照读取失败的降级文案（404 已由 {@link is_team_plan_missing} 静默回退）。 */
export function describe_team_plan_error(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 404 || error.code === 40401) {
      return '团队方案快照不存在（404）'
    }
    if (error.code === 400 || error.code === 40001) {
      return '团队方案查询被拒绝（400）'
    }
    if (error.code === 401 || error.code === 40101) {
      return '未登录或登录已过期（401）'
    }
    return error.message || `团队方案接口错误（${error.code}）`
  }
  if (error instanceof Error && error.message) return error.message
  return '团队方案快照加载失败'
}

/** 团队成员行结果语义（冻结口径：blocked=上游失败未触发；critical 失败→团队 error） */
export type TeamMemberOutcome =
  | 'pending'
  | 'waiting'
  | 'running'
  | 'done'
  | 'failed'
  | 'blocked'
  | 'cancelled'

/** 团队面板的一行（成员计划字段 + AgentRun 读模型 + 子任务读模型合并，全部来自真实源） */
export interface TeamMemberRow {
  /** 计划内成员 key（依赖按此引用） */
  key: string
  /** 角色短标签（缺失为 ''，展示「—」） */
  role: string
  agent_id: number | null
  /** 子任务 ID（快照落地引用；不伪造） */
  task_id: number
  /** 成员 run ID（读模型最新 attempt 优先；读模型缺失时回退快照原文） */
  agent_run_id: string
  agent_name: string | null
  /** 运行态（task_runs.state；缺失为 ''） */
  run_state: string
  /** 第几次执行（缺失为 null） */
  attempt_no: number | null
  /** 子任务状态（tasks.status；缺失为 ''） */
  status: string
  outcome: TeamMemberOutcome
  outcome_label: string
  /** 成员预算（快照 budget 优先；否则子任务 token_budget；缺失 null） */
  budget: number | null
  /** 已消耗 token（子任务 llm_usage 汇总；缺失 null） */
  used_tokens: number | null
  /** 结果摘要（子任务 result_summary 优先；否则读模型 summary） */
  summary: string | null
  /** 失败原因（子任务 error_message 优先；否则 run ended_reason） */
  failure_reason: string | null
  depends_on: string[]
  critical: boolean
  /** 依赖未满足尚未触发（tasks.status=created 且有 depends_on） */
  waiting_dependency: boolean
  /** 上游依赖失败被阻塞（结果文本含运行器冻结的 blocked 标记；不猜） */
  blocked: boolean
}

const TEAM_OUTCOME_LABELS: Record<TeamMemberOutcome, string> = {
  pending: '待触发',
  waiting: '等待依赖',
  running: '运行中',
  done: '已完成',
  failed: '失败',
  blocked: '阻塞',
  cancelled: '已取消'
}

/** 运行器冻结的阻塞标记（team_run.py 写入结果摘要/失败原因；仅识别原文，不新增字段） */
const BLOCKED_MARKERS = ['blocked', '上游依赖失败', '阻塞']

function contains_blocked_marker(texts: Array<string | null>): boolean {
  return texts.some(
    (text) => typeof text === 'string' && BLOCKED_MARKERS.some((marker) => text.includes(marker))
  )
}

function outcome_of(status: string, blocked: boolean, waiting: boolean): TeamMemberOutcome {
  if (blocked) return 'blocked'
  if (status === 'error') return 'failed'
  if (status === 'cancelled') return 'cancelled'
  if (status === 'done') return 'done'
  if (waiting) return 'waiting'
  if (status === 'created' || status === '') return 'pending'
  return 'running'
}

/** 团队成员结果标签（未知状态保留原文，不猜语义） */
export function team_outcome_label(outcome: TeamMemberOutcome, status: string): string {
  const known = TEAM_OUTCOME_LABELS[outcome]
  if (outcome === 'pending' && status && status !== 'created') return status
  return known
}

/**
 * 合并快照 + AgentRun 读模型 + 子任务详情为团队面板行（纯函数，可单测）。
 *
 * 数据口径：快照给成员身份/预算/依赖/critical；读模型给 run 身份与状态；
 * 子任务详情补 used_tokens 与 error_message。三者缺失保持 null/''，**不伪造**。
 * 行顺序与快照 `members[]` 一致（计划顺序即展示顺序）。
 */
export function build_team_member_rows(
  snapshot: TeamPlanSnapshot,
  runs: AgentRunItem[],
  details: TaskDetail[]
): TeamMemberRow[] {
  const run_by_task = latest_run_by_task(runs)
  return snapshot.members.map((member) => {
    const plan_member = (snapshot.team_plan.members ?? []).find((item) => item.key === member.key)
    const run = run_by_task.get(member.task_id) ?? null
    const detail = details.find((item) => item.id === member.task_id) ?? null
    const status = run?.status ?? detail?.status ?? ''
    const summary = detail?.result_summary ?? run?.summary ?? null
    const failure_reason =
      status === 'error' || status === 'cancelled'
        ? detail?.error_message ?? run?.ended_reason ?? null
        : null
    const depends_on = member.depends_on ?? plan_member?.depends_on ?? []
    const blocked =
      (status === 'error' || status === 'cancelled') &&
      contains_blocked_marker([summary, failure_reason, detail?.error_message ?? null])
    const waiting_dependency = status === 'created' && depends_on.length > 0
    const outcome = outcome_of(status, blocked, waiting_dependency)
    return {
      key: member.key,
      role: member.role ?? plan_member?.role ?? '',
      agent_id: member.agent_id ?? plan_member?.agent_id ?? null,
      task_id: member.task_id,
      agent_run_id: run?.agent_run_id ?? member.agent_run_id,
      agent_name: run?.agent_name ?? null,
      run_state: run?.run_state ?? '',
      attempt_no: run?.attempt_no ?? null,
      status,
      outcome,
      outcome_label: team_outcome_label(outcome, status),
      budget: member.budget ?? plan_member?.budget ?? detail?.token_budget ?? null,
      used_tokens: typeof detail?.tokens_used === 'number' ? detail.tokens_used : null,
      summary,
      failure_reason,
      depends_on,
      critical: member.critical ?? plan_member?.critical ?? false,
      waiting_dependency,
      blocked
    }
  })
}

/** 预算/已用展示：`已用 / 预算`（千分位）；缺失显示「—」，不造假数字 */
export function token_pair_label(budget: number | null, used: number | null): string {
  const fmt = (value: number) => Math.trunc(value).toLocaleString('en-US')
  const b = typeof budget === 'number' && Number.isFinite(budget) && budget > 0 ? budget : null
  const u = typeof used === 'number' && Number.isFinite(used) && used >= 0 ? used : null
  if (b == null && u == null) return '—'
  if (b == null) return `${fmt(u as number)} / —`
  if (u == null) return `— / ${fmt(b)}`
  return `${fmt(u)} / ${fmt(b)}`
}

/** 团队整体结果（冻结语义：critical 失败→error；非 critical 失败→partial+blocked） */
export interface TeamOutcome {
  kind: 'running' | 'done' | 'partial' | 'error' | 'cancelled'
  label: string
  /** 语义说明（critical/partial/blocked 计数；空串=无补充） */
  detail: string
}

/**
 * 团队整体结果标签（父任务状态/摘要 + 成员行派生）。
 *
 * - 父 `error`：存在 critical 失败成员 → 标注「critical 成员失败 → 团队 error」；
 * - 父 `done` 且摘要以 `partial` 开头或存在失败/阻塞成员 → 「部分完成（partial）」；
 * - 其余按父任务状态展示；失败成员为 0 时不编造 partial。
 */
export function describe_team_outcome(
  parent_status: string,
  parent_summary: string | null,
  rows: TeamMemberRow[]
): TeamOutcome {
  const failed = rows.filter(
    (row) => row.outcome === 'failed' || row.outcome === 'blocked' || row.outcome === 'cancelled'
  )
  const critical_failed = failed.filter((row) => row.critical)
  const blocked = rows.filter((row) => row.outcome === 'blocked')
  const status = String(parent_status ?? '')
  if (status === 'error') {
    const detail = critical_failed.length
      ? `critical 成员失败（${critical_failed.map((row) => row.key).join('、')}）→ 团队 error`
      : '团队执行失败（error）'
    return { kind: 'error', label: '团队失败（error）', detail }
  }
  if (status === 'cancelled') {
    return { kind: 'cancelled', label: '已取消（cancelled）', detail: '' }
  }
  if (status === 'done') {
    const partial = (parent_summary ?? '').trim().startsWith('partial')
    if (partial || failed.length > 0) {
      const parts = [`失败/阻塞成员 ${failed.length} 个`]
      if (blocked.length > 0) parts.push(`下游 blocked ${blocked.length} 个`)
      return { kind: 'partial', label: '部分完成（partial）', detail: parts.join('；') }
    }
    return { kind: 'done', label: '已完成（done）', detail: '' }
  }
  return { kind: 'running', label: '进行中', detail: '' }
}