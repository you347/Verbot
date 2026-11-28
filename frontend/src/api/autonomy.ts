/**
 * 本文件用途：Autonomy Kernel 用户侧接口封装（AA-11 / K-F）。
 * 依据契约：contracts/openapi/java-api.yaml（tag: autonomy，K-C 冻结）；
 *   R-Batch4-AA-Kernel-规划.md §3。
 * 主要责任：
 *   1. goals 列表/创建/详情/PATCH（暂停、恢复、放弃统一走 PATCH status）；
 *   2. inbox 待审核列表与 approve/reject/defer 决策；
 *   3. outbox 历史、user scope 策略、overview、pause-all/resume-all。
 * 说明：公共 DTO 不包含 claimed_by / lease_until / dedupe_key 等内部租约与去重字段；
 *       列表响应为契约的 { items, next_cursor }，不做本地补数据。
 */
import { ApiError, http } from './request'

/* -------------------------------------------------------------------------- */
/* 枚举（K-C schema）                                                          */
/* -------------------------------------------------------------------------- */

export type AutonomyGoalStatus = 'active' | 'paused' | 'achieved' | 'abandoned'
export type AutonomyInboxStatus = 'pending' | 'processing' | 'done' | 'dropped' | 'failed'
export type AutonomyOutboxStatus = 'pending' | 'sent' | 'failed' | 'dead'
export type AutonomyChannel = 'daymind' | 'ws' | 'tauri' | 'inbox'
export type AutonomyOutboxPriority = 'high' | 'normal' | 'low'
export type AutonomyPolicyScope = 'user' | 'goal' | 'agent'
export type AutonomyLevel = 'L0' | 'L1' | 'L2' | 'L3'
export type AutonomyDecision = 'approve' | 'reject' | 'defer'

/** 契约中的 JSON 列（budget_json / allowed_tools_json / dnd_json / payload_json） */
export type JsonObject = Record<string, unknown>

/* -------------------------------------------------------------------------- */
/* DTO（公共字段；不含内部租约/认领/去重键）                                   */
/* -------------------------------------------------------------------------- */

/** 目标公共视图（AutonomyGoal） */
export interface AutonomyGoal {
  id: number
  agent_id?: number | null
  title: string
  objective?: string | null
  success_criteria?: string | null
  status: AutonomyGoalStatus
  priority: number
  autonomy_level: AutonomyLevel
  budget_json?: JsonObject | null
  next_action_at?: string | null
  expires_at?: string | null
  current_task_id?: number | null
  version: number
  created_at: string
  updated_at: string
}

/** 目标列表 data（AutonomyGoalListData） */
export interface AutonomyGoalListData {
  items: AutonomyGoal[]
  next_cursor?: string | null
}

/** 收件箱公共视图（AutonomyInboxItem；提案内容在 payload_json） */
export interface AutonomyInboxItem {
  id: number
  goal_id?: number | null
  event_type: string
  source: string
  source_id: string
  payload_json?: JsonObject | null
  status: AutonomyInboxStatus
  /** 公共展示用尝试次数（契约 schema 可选返回） */
  attempts?: number
  /** 最近失败摘要（脱敏；契约 schema 可选返回） */
  last_error?: string | null
  created_at: string
  updated_at: string
  processed_at?: string | null
}

export interface AutonomyInboxListData {
  items: AutonomyInboxItem[]
  next_cursor?: string | null
}

/** 主动消息历史公共视图（AutonomyOutboxItem） */
export interface AutonomyOutboxItem {
  id: number
  channel: AutonomyChannel
  priority: AutonomyOutboxPriority
  title: string
  body?: string | null
  status: AutonomyOutboxStatus
  next_attempt_at?: string | null
  related_task_id?: number | null
  expires_at?: string | null
  /** 公共展示用尝试次数（契约 schema 可选返回） */
  attempts?: number
  /** 最近失败摘要（脱敏；契约 schema 可选返回） */
  last_error?: string | null
  sent_at?: string | null
  created_at: string
  updated_at: string
}

export interface AutonomyOutboxListData {
  items: AutonomyOutboxItem[]
  next_cursor?: string | null
}

/** user 作用域策略公共视图；未配置时 id=null、version=0 */
export interface AutonomyPolicy {
  id?: number | null
  scope_type: AutonomyPolicyScope
  scope_id?: number | null
  autonomy_level: AutonomyLevel
  allowed_tools_json?: JsonObject | null
  budget_json?: JsonObject | null
  dnd_json?: JsonObject | null
  enabled: boolean
  version: number
  created_at?: string | null
  updated_at?: string | null
}

/** Autonomy Center 只读聚合（AutonomyOverview） */
export interface AutonomyOverview {
  active_goals: number
  paused_goals: number
  /** 待审核提案数（event_type=proposal 且 status=pending） */
  pending_proposals: number
  /** pending/processing 的收件箱行数 */
  pending_inbox: number
  pending_outbox: number
  failed_outbox: number
  dead_outbox: number
  /** 是否处于 pause-all（user 策略 enabled=false） */
  autonomy_paused: boolean
  autonomy_level: AutonomyLevel
  budget_json?: JsonObject | null
  dnd_json?: JsonObject | null
  next_action_at?: string | null
}

/** pause-all / resume-all 结果（幂等） */
export interface AutonomyPauseAllData {
  paused: boolean
  affected_goals: number
  affected_policies?: number
}

/* -------------------------------------------------------------------------- */
/* 请求体与查询                                                                */
/* -------------------------------------------------------------------------- */

/** 创建目标：仅 title 必填；归属只取 JWT */
export interface AutonomyGoalCreateRequest {
  title: string
  objective?: string | null
  success_criteria?: string | null
  agent_id?: number | null
  priority?: number
  autonomy_level?: AutonomyLevel
  budget_json?: JsonObject | null
  next_action_at?: string | null
  expires_at?: string | null
}

/** PATCH 目标（部分更新；status 承载 pause/resume/abandon/achieve） */
export interface AutonomyGoalPatchRequest {
  title?: string
  success_criteria?: string | null
  status?: AutonomyGoalStatus
  priority?: number
  autonomy_level?: AutonomyLevel
  budget_json?: JsonObject | null
  expires_at?: string | null
  /** 期望版本（可选；乐观锁） */
  version?: number
}

export interface AutonomyGoalListQuery {
  status?: AutonomyGoalStatus
  limit?: number
  cursor?: string
}

export interface AutonomyInboxQuery {
  status?: AutonomyInboxStatus
  event_type?: string
  limit?: number
  cursor?: string
}

export interface AutonomyOutboxQuery {
  status?: AutonomyOutboxStatus
  limit?: number
  cursor?: string
}

/** 提案决策请求（reason 用户可见；不写入事件 payload） */
export interface AutonomyInboxDecisionRequest {
  decision: AutonomyDecision
  reason?: string | null
}

/** user 作用域策略 PUT（整体替换；autonomy_level 省略时按默认策略回填） */
export interface AutonomyPolicyPutRequest {
  autonomy_level?: AutonomyLevel
  allowed_tools_json?: JsonObject | null
  budget_json?: JsonObject | null
  dnd_json?: JsonObject | null
  enabled?: boolean
  version?: number
}

/* -------------------------------------------------------------------------- */
/* 错误文案                                                                    */
/* -------------------------------------------------------------------------- */

/** 统一可读错误：404 归属口径、401 登录、409 状态/版本冲突、500 服务端、其余带业务码 */
export function autonomy_error_text(error: unknown, action: string): string {
  if (error instanceof ApiError) {
    if (error.code === 40401 || error.code === 404) {
      return `${action}失败：目标/提案不存在或不属于当前用户（404）。`
    }
    if (error.code === 40001 || error.code === 400) {
      return `${action}失败（40001）：${error.message || '参数或当前状态不接受该操作'}`
    }
    if (error.code === 40101 || error.code === 401) {
      return `${action}失败：登录已过期，请重新登录后重试（401）。`
    }
    if (error.code === 409 || error.code === 40901) {
      return `${action}失败（${error.code}）：状态或版本冲突（${error.message || '请刷新后重试'}）`
    }
    if (error.code === 50001 || error.code === 500) {
      return `${action}失败（50001）：服务端暂时不可用，请稍后重试。`
    }
    return `${action}失败（${error.code}）：${error.message || '未知原因'}`
  }
  return `${action}失败：${error instanceof Error ? error.message : '未知错误'}`
}

/* -------------------------------------------------------------------------- */
/* Goals                                                                       */
/* -------------------------------------------------------------------------- */

export function listGoals(query: AutonomyGoalListQuery = {}): Promise<AutonomyGoalListData> {
  return http.get<AutonomyGoalListData>('/api/v1/autonomy/goals', { ...query })
}

export function createGoal(payload: AutonomyGoalCreateRequest): Promise<AutonomyGoal> {
  return http.post<AutonomyGoal>('/api/v1/autonomy/goals', payload)
}

export function getGoal(id: number): Promise<AutonomyGoal> {
  return http.get<AutonomyGoal>(`/api/v1/autonomy/goals/${id}`)
}

export function updateGoal(
  id: number,
  payload: AutonomyGoalPatchRequest
): Promise<AutonomyGoal> {
  return http.patch<AutonomyGoal>(`/api/v1/autonomy/goals/${id}`, payload)
}

/* -------------------------------------------------------------------------- */
/* Inbox / 提案                                                                */
/* -------------------------------------------------------------------------- */

export function listInbox(query: AutonomyInboxQuery = {}): Promise<AutonomyInboxListData> {
  return http.get<AutonomyInboxListData>('/api/v1/autonomy/inbox', { ...query })
}

export function decideInbox(
  id: number,
  decision: AutonomyDecision,
  reason?: string | null
): Promise<AutonomyInboxItem> {
  const payload: AutonomyInboxDecisionRequest = reason ? { decision, reason } : { decision }
  return http.post<AutonomyInboxItem>(`/api/v1/autonomy/inbox/${id}/decision`, payload)
}

/* -------------------------------------------------------------------------- */
/* Outbox                                                                      */
/* -------------------------------------------------------------------------- */

export function listOutbox(query: AutonomyOutboxQuery = {}): Promise<AutonomyOutboxListData> {
  return http.get<AutonomyOutboxListData>('/api/v1/autonomy/outbox', { ...query })
}

/* -------------------------------------------------------------------------- */
/* Policies / Overview / 暂停全部                                              */
/* -------------------------------------------------------------------------- */

/** 查询 user 作用域策略；未配置时服务端返回默认策略（id=null、version=0） */
export function getPolicy(): Promise<AutonomyPolicy> {
  return http.get<AutonomyPolicy>('/api/v1/autonomy/policies')
}

/** 新建或整体替换 user 作用域策略 */
export function putPolicy(payload: AutonomyPolicyPutRequest): Promise<AutonomyPolicy> {
  return http.put<AutonomyPolicy>('/api/v1/autonomy/policies', payload)
}

export function getOverview(): Promise<AutonomyOverview> {
  return http.get<AutonomyOverview>('/api/v1/autonomy/overview')
}

/** 暂停全部自主能力（不停止用户任务；服务端口径） */
export function pauseAll(): Promise<AutonomyPauseAllData> {
  return http.post<AutonomyPauseAllData>('/api/v1/autonomy/pause-all')
}

/** 恢复自主能力（仅恢复由 pause-all 暂停的目标） */
export function resumeAll(): Promise<AutonomyPauseAllData> {
  return http.post<AutonomyPauseAllData>('/api/v1/autonomy/resume-all')
}