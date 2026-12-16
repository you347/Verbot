/**
 * 本文件用途：会话（Session）实体的 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml 第七节补充（tag: session，P4.5）
 * 主要责任：会话列表 / 改名置顶归档 / 软删除 / 跨 task 历史消息。
 * 说明：发消息（POST /sessions/{id}/messages）仍在 api/task.ts 的 sendSessionMessage，
 *       因为它的语义是「任务分派」，返回的是 task_id + action。
 */
import { http, type PageQuery, type PageResult } from './request'
import type { ConversationMessage } from './task'

/* -------------------------------------------------------------------------- */
/* 类型定义                                                                   */
/* -------------------------------------------------------------------------- */

/** 会话状态：active（默认列表）/ archived（归档，可读历史但不能发新消息） */
export type SessionStatus = 'active' | 'archived'

/**
 * 会话列表项（`GET /api/v1/sessions` 的 records 项，契约 SessionListItem）。
 *
 * 一 Session 一行：`task_count` 是轮次，`last_task_id/last_task_status` 驱动侧栏状态点。
 * `agent_id / workspace_path` 创建后不可变，输入条因此锁定这两个值。
 */
export interface SessionListItem {
  session_id: string
  /** 会话标题（首条消息生成，可 PATCH 改名） */
  title: string
  agent_id: number
  /** 所属项目 ID；null=未归档（旧接口可能不返回该字段） */
  project_id?: number | null
  workspace_path: string
  status: SessionStatus
  pinned: boolean
  /** 最近一条顶层任务 ID；无任务时为 null */
  last_task_id: number | null
  /** 最近一条顶层任务状态；无任务时为 null */
  last_task_status: string | null
  /** 顶层任务数（侧栏显示的轮次） */
  task_count: number
  /** 会话消息数 */
  message_count: number
  last_message_at: string
  created_at: string
  updated_at: string
}

/** `GET /api/v1/sessions` 查询参数（status 传 all 可同时看到 archived） */
export interface SessionListQuery extends PageQuery {
  agent_id?: number
  status?: SessionStatus | 'all'
  /** 标题包含（≤50 字） */
  keyword?: string
  /** 只看某个项目下的会话 */
  project_id?: number
}

/** `PATCH /api/v1/sessions/{session_id}` 请求体：至少传一个字段 */
export interface SessionPatchRequest {
  /** 新标题（去首尾空白后 1~200 字符） */
  title?: string
  /** 是否置顶 */
  pinned?: boolean
  /** 生命周期状态 */
  status?: SessionStatus
}

/** `DELETE /api/v1/sessions/{session_id}` 响应 data */
export interface SessionDeleteData {
  session_id: string
  /** 幂等删除，重复删除也返回 true */
  deleted: boolean
}

/**
 * 会话消息历史（`GET /api/v1/sessions/{session_id}/messages` 响应 data）。
 *
 * `items` 已按时间升序（后端倒序取 limit+1 条再反转），可直接渲染；
 * 向上翻页把 `next_before_id` 作为下一次的 `before_id`，`has_more=false` 即到底。
 */
export interface SessionMessagesData {
  items: ConversationMessage[]
  has_more: boolean
  /** 本页最旧消息 ID；无更多时为 null */
  next_before_id: number | null
}

/** `GET /sessions/{session_id}/messages` 查询参数 */
export interface SessionMessagesQuery {
  /** 只取 id 小于该值的消息（向上翻页） */
  before_id?: number
  /** 单页条数，默认 50（1~200） */
  limit?: number
}

/* -------------------------------------------------------------------------- */
/* 接口                                                                       */
/* -------------------------------------------------------------------------- */

/** 会话列表（侧栏数据源） */
export function listSessions(
  query: SessionListQuery = {}
): Promise<PageResult<SessionListItem>> {
  return http.get<PageResult<SessionListItem>>('/api/v1/sessions', { ...query })
}

/**
 * 更新会话（改名 / 置顶 / 归档），返回更新后的列表项。
 *
 * 40001：title 去空白后为空，或请求体没有任何字段；
 * 40401：会话不存在或不属于当前用户（统一不区分，避免枚举）。
 */
export function patchSession(
  session_id: string,
  payload: SessionPatchRequest
): Promise<SessionListItem> {
  return http.patch<SessionListItem>(
    `/api/v1/sessions/${encodeURIComponent(session_id)}`,
    payload
  )
}

/** 快捷重命名 */
export function renameSession(session_id: string, title: string): Promise<SessionListItem> {
  return patchSession(session_id, { title })
}

/** 会话上下文压缩结果（POST /api/v1/sessions/{id}/compact） */
export interface SessionCompactData {
  session_id: string
  /** rules=确定性裁剪 / llm=模型摘要 */
  strategy: string
  before_tokens: number
  after_tokens: number
  source_messages: number
  kept_messages: number
  model: string | null
  summary: string
}

/**
 * 压缩当前会话的短期记忆（手动触发）。
 *
 * 40001：上下文还很短 / keep_recent 越界；40401：会话不存在或不属于当前用户。
 * 压缩只影响模型下一轮看到的上下文，MySQL 历史消息不变。
 */
export function compactSession(
  session_id: string,
  keep_recent?: number
): Promise<SessionCompactData> {
  const query = keep_recent == null ? '' : `?keep_recent=${Math.trunc(keep_recent)}`
  return http.post<SessionCompactData>(
    `/api/v1/sessions/${encodeURIComponent(session_id)}/compact${query}`
  )
}

/** 快捷置顶切换 */
export function toggleSessionPin(
  session_id: string,
  pinned: boolean
): Promise<SessionListItem> {
  return patchSession(session_id, { pinned })
}

/**
 * 软删除会话及其全部顶层任务。
 *
 * 40001：会话内仍有非终态任务（先停止或等结束）；
 * 40401：会话不存在或不属于当前用户（重复删除也是 40401 以外幂等成功）。
 */
export function deleteSession(session_id: string): Promise<SessionDeleteData> {
  return http.delete<SessionDeleteData>(`/api/v1/sessions/${encodeURIComponent(session_id)}`)
}

/** 会话历史消息（跨 task，升序返回） */
export function listSessionMessages(
  session_id: string,
  query: SessionMessagesQuery = {}
): Promise<SessionMessagesData> {
  return http.get<SessionMessagesData>(
    `/api/v1/sessions/${encodeURIComponent(session_id)}/messages`,
    { ...query }
  )
}