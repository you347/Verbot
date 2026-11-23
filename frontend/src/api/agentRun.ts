/**
 * 本文件用途：AgentRun 读模型只读 API client（WB-12 · 子 Agent UI 投影）。
 * 依据契约：contracts/openapi/java-api.yaml#taskAgentRuns（WB-7，additive）：
 *   - GET /api/v1/tasks/{task_id}/agent-runs
 *   - 响应信封 { code, message, data }，由 api/request.ts 统一拆包；data = { runs: AgentRunItem[] }。
 *
 * 真实性约束（WB-12 §1/§4）：
 *   - 只读消费；不新增 WS、不改后端/契约、不把 fixture 当真实后端；
 *   - 所有字段原样来自 API：可选字段缺失保持 null（调用方展示「—」），**不伪造 run_id / run_state**；
 *   - `data.runs` 缺失/非数组、必填字段（agent_run_id/task_id/agent_id/status/run_state/attempt_no）
 *     缺失或非法 → 抛错（调用方回退任务轮询并显示降级，不当作「没有 run」）；
 *   - `run_state` 契约枚举 pending/running/ended；未知值保留原文（不猜状态）。
 */
import { ApiError, http, type RequestOptions } from './request'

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