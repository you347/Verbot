/**
 * 本文件用途：任务变更证据只读查询 API client（Wave 2 · 右栏「变更」证据 tab）。
 * 依据契约：contracts/openapi/java-api.yaml（七·补充 任务变更证据，additive、只读）：
 *   - GET /api/v1/tasks/{task_id}/changes?limit=20&run_id=...
 *     → TaskChangesSummary（snapshot / steps / none 三态 + reason_code）
 *   - GET /api/v1/tasks/{task_id}/changes/{checkpoint_id}?path=...&context_lines=3&max_chars=200000
 *     → TaskChangeSet（ChangeFile[] + 聚合 diff，可能被 truncate）
 * 真实性约束：
 *   - snapshot-first：snapshot=AG-4 工作区快照（有内容 Diff）；steps=仅有写工具触碰文件（无 Diff，
 *     前端不得伪造 Diff）；none=没有任何证据；
 *   - 503（业务码 50001）= Python 快照服务不可达，由面板显示「证据暂不可用，可重试」，
 *     不伪装成「没有变更」；
 *   - outputs 属于产物不属于变更，本模块不消费 outputs；
 *   - 路径一律相对工作区的 POSIX 风格字符串，前端只透传，不拼宿主路径。
 */
import { http } from './request'

/* -------------------------------------------------------------------------- */
/* 类型（字段与 OpenAPI TaskChangesSummary / TaskChangeSet 一致，snake_case）  */
/* -------------------------------------------------------------------------- */

/** checkpoint 内各变更类型的文件数（真实计数，不推算） */
export interface ChangeCounts {
  added: number
  modified: number
  deleted: number
  unchanged: number
}

/** 变更证据数据源：快照 / 触碰文件降级 / 无 */
export type ChangeSource = 'snapshot' | 'steps' | 'none'

/** 降级或为空的真实原因（available=true 时也可能带 no_checkpoint） */
export type ChangeReasonCode = 'snapshot_disabled' | 'no_checkpoint' | 'no_write_steps'

/** AG-4 工作区快照 checkpoint 摘要 */
export interface ChangeCheckpoint {
  /** cp_ 前缀快照 ID */
  checkpoint_id: string
  /** 写入轮次（当前为 step-N）；旧数据可为 null */
  turn_id?: string | null
  /** 来源 run_id；manifest 无该字段时为 null，不伪造 */
  run_id?: string | null
  created_at: string
  status: 'completed' | 'partial'
  file_count: number
  change_counts: ChangeCounts
  /** 已回滚时间；null=未回滚（首版只读，不提供回滚入口） */
  reverted_at?: string | null
  diff_available: boolean
}

/** 无快照时的降级证据：task_steps 写工具记录（只有触碰事实，无内容 Diff） */
export interface TouchedFile {
  /** 相对工作区、POSIX 风格路径 */
  path: string
  /** file_write / file_edit / apply_patch 等 */
  tool: string
  step_order: number
  /** task_steps.status 原文（不归并、不伪造） */
  status: string
  evidence: 'step'
}

/** GET /tasks/{task_id}/changes 响应 data */
export interface TaskChangesSummary {
  task_id: number
  /** 是否存在任何变更证据（快照或触碰文件） */
  available: boolean
  /** 是否可读取内容 Diff；steps 降级时为 false */
  diff_available: boolean
  source: ChangeSource
  /** AG-4 快照是否启用（ag_snapshot_enabled） */
  snapshot_enabled: boolean
  /** 降级/为空的原因；available=true 时也可能有（如 no_checkpoint） */
  reason_code?: ChangeReasonCode | null
  checkpoints: ChangeCheckpoint[]
  touched_files: TouchedFile[]
  /** checkpoint 列表是否因 limit 截断 */
  truncated: boolean
}

/** 单个文件的变更类型 */
export type ChangeFileType = 'added' | 'modified' | 'deleted'

/** checkpoint 内单个变更文件 */
export interface ChangeFile {
  /** 相对工作区、POSIX 风格路径 */
  path: string
  change_type: ChangeFileType
  binary: boolean
  before_size: number
  after_size: number
  before_hash?: string | null
  after_hash?: string | null
  additions: number
  deletions: number
  /** unified diff；binary=true 时为摘要行 */
  diff: string
  diff_truncated: boolean
}

/** GET /tasks/{task_id}/changes/{checkpoint_id} 响应 data */
export interface TaskChangeSet {
  task_id: number
  checkpoint_id: string
  turn_id?: string | null
  created_at: string
  files: ChangeFile[]
  /** 聚合 unified diff；可能被 max_chars 截断 */
  diff: string
  truncated: boolean
}

/** checkpoint 列表查询参数（契约：limit 默认 20、1..50；run_id 为 UUID） */
export interface TaskChangesQuery {
  limit?: number
  runId?: string | null
}

/** 单 checkpoint 详情查询参数（context_lines 0..10，max_chars 1..500000） */
export interface TaskChangeSetQuery {
  /** 可选单文件相对路径（POSIX）；用于大 Diff 下钻 */
  path?: string | null
  contextLines?: number
  maxChars?: number
}

/* -------------------------------------------------------------------------- */
/* 契约常量                                                                    */
/* -------------------------------------------------------------------------- */

/** checkpoint 列表默认条数（契约默认 20） */
export const CHANGES_LIMIT_DEFAULT = 20
/** checkpoint 列表硬上限（契约 maximum 50） */
export const CHANGES_LIMIT_MAX = 50
/** Diff 上下文行数默认值（契约默认 3） */
export const CHANGE_CONTEXT_LINES_DEFAULT = 3
/** Diff 上下文行数上限（契约 maximum 10） */
export const CHANGE_CONTEXT_LINES_MAX = 10
/** Diff 文本上限默认值（契约默认 200000） */
export const CHANGE_MAX_CHARS_DEFAULT = 200000
/** Diff 文本上限硬上限（契约硬上限 500000） */
export const CHANGE_MAX_CHARS_HARD_LIMIT = 500000
/** 快照服务不可达的业务码（契约 503 / 50001） */
export const CHANGE_EVIDENCE_UNAVAILABLE_CODE = 50001

/** checkpoint_id 形态（契约 pattern: ^cp_[0-9A-Za-z_-]{8,64}$） */
const CHECKPOINT_ID_RE = /^cp_[0-9A-Za-z_-]{8,64}$/
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

/* -------------------------------------------------------------------------- */
/* 参数校验（非法直接抛错，不发请求）                                          */
/* -------------------------------------------------------------------------- */

/** task_id 必须是正整数（契约 int64） */
export function is_valid_task_id(value: unknown): boolean {
  return typeof value === 'number' && Number.isInteger(value) && value > 0
}

/** checkpoint_id 必须匹配契约 pattern（cp_ 前缀） */
export function is_valid_checkpoint_id(value: unknown): boolean {
  return typeof value === 'string' && CHECKPOINT_ID_RE.test(value.trim())
}

/** 单文件路径必须是工作区相对 POSIX 路径（拒绝绝对路径 / 反斜杠 / 上跳） */
export function is_valid_change_path(value: unknown): boolean {
  if (typeof value !== 'string') return false
  const text = value.trim()
  if (!text.length || text.length > 1000) return false
  if (text.startsWith('/') || text.includes('\\')) return false
  return !text.split('/').some((segment) => segment === '..' || segment === '')
}

function invalid(message: string): never {
  // 用普通 Error：调用方按「参数非法」展示，不弹全局提示
  throw new Error(message)
}

function resolve_limit(limit: number | undefined): number {
  if (limit == null) return CHANGES_LIMIT_DEFAULT
  if (!Number.isInteger(limit) || limit < 1 || limit > CHANGES_LIMIT_MAX) {
    invalid(`limit 必须是 1..${CHANGES_LIMIT_MAX} 的整数`)
  }
  return limit
}

function resolve_context_lines(value: number | undefined): number {
  if (value == null) return CHANGE_CONTEXT_LINES_DEFAULT
  if (!Number.isInteger(value) || value < 0 || value > CHANGE_CONTEXT_LINES_MAX) {
    invalid(`context_lines 必须是 0..${CHANGE_CONTEXT_LINES_MAX} 的整数`)
  }
  return value
}

function resolve_max_chars(value: number | undefined): number {
  if (value == null) return CHANGE_MAX_CHARS_DEFAULT
  if (!Number.isInteger(value) || value < 1 || value > CHANGE_MAX_CHARS_HARD_LIMIT) {
    invalid(`max_chars 必须是 1..${CHANGE_MAX_CHARS_HARD_LIMIT} 的整数`)
  }
  return value
}

/* -------------------------------------------------------------------------- */
/* 接口                                                                        */
/* -------------------------------------------------------------------------- */

/**
 * 读取任务变更证据摘要（checkpoint 列表 / 触碰文件降级 / 空）。
 *
 * - 默认 silent：503/网络失败由「变更」面板内联展示原因 + 重试按钮，不额外弹全局错误；
 * - task_id 非法时直接抛错，不发请求；limit/run_id 非法同样抛错（不静默裁剪成别的查询）。
 */
export async function getTaskChanges(
  taskId: number,
  query: TaskChangesQuery = {}
): Promise<TaskChangesSummary> {
  if (!is_valid_task_id(taskId)) invalid('非法任务 ID')
  const limit = resolve_limit(query.limit)
  const runId = query.runId == null ? null : String(query.runId).trim()
  if (runId && !UUID_RE.test(runId)) invalid('run_id 必须是 UUID')

  const params: Record<string, unknown> = { limit }
  if (runId) params.run_id = runId
  return http.get<TaskChangesSummary>(`/api/v1/tasks/${taskId}/changes`, params, { silent: true })
}

/**
 * 读取单个 checkpoint 的变更集合与 Diff（只读）。
 *
 * - 传 `path` 时是单文件下钻（大 Diff），不传返回聚合 Diff；
 * - 默认 silent：503/网络失败由面板内联展示，不弹全局提示；
 * - task_id / checkpoint_id / path 非法时直接抛错，不发请求。
 */
export async function getTaskChangeSet(
  taskId: number,
  checkpointId: string,
  query: TaskChangeSetQuery = {}
): Promise<TaskChangeSet> {
  if (!is_valid_task_id(taskId)) invalid('非法任务 ID')
  if (!is_valid_checkpoint_id(checkpointId)) invalid('非法 checkpoint ID')
  const contextLines = resolve_context_lines(query.contextLines)
  const maxChars = resolve_max_chars(query.maxChars)
  const path = query.path == null ? '' : String(query.path).trim()
  if (path && !is_valid_change_path(path)) invalid('非法的文件路径')

  const params: Record<string, unknown> = {
    context_lines: contextLines,
    max_chars: maxChars
  }
  if (path) params.path = path
  return http.get<TaskChangeSet>(
    `/api/v1/tasks/${taskId}/changes/${encodeURIComponent(checkpointId.trim())}`,
    params,
    { silent: true }
  )
}