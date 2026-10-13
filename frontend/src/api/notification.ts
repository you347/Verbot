/**
 * 本文件用途：消息通知的 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（第十节 notification）+ contracts/ws/events.md 5.4（notification 事件）
 * 主要责任：通知列表分页、单条/全部已读、未读计数（供消息中心与顶部角标使用）。
 */
import { http, type PageQuery, type PageResult } from './request'

/* -------------------------------------------------------------------------- */
/* 类型定义                                                                   */
/* -------------------------------------------------------------------------- */

/** 通知优先级（events.md 5.4 示例：high / normal / low） */
export type NotificationPriority = 'high' | 'normal' | 'low' | string

/**
 * 通知列表项（REST）。
 * 字段以 DB `notifications` 表（database/schema.sql）与 java-api.yaml 为准：
 *   type / agent_id / title / content / task_id / is_read / read_at / created_at。
 * 注意：WebSocket notification 事件（events.md 5.4）是**另一套字段**
 *   （notification_type / agent_name / priority），在 stores/notification.ts 归一化到此形状。
 */
export interface NotificationItem {
  id: number
  /** agent_error / task_done / waiting_input（DB 列名即 type） */
  type: string
  agent_id: number | null
  title: string
  content: string
  /** 关联任务（DB notifications.task_id） */
  task_id: number | null
  is_read: boolean
  /** 已读时间（DB notifications.read_at），未读为 null */
  read_at: string | null
  created_at: string
}

/** GET /api/v1/notifications 查询参数 */
export interface NotificationListQuery extends PageQuery {
  /** agent_error / task_done / waiting_input */
  type?: string
  is_read?: boolean
}

/** GET /api/v1/notifications/unread-count 响应 data */
export interface UnreadCountData {
  count: number
}

/* -------------------------------------------------------------------------- */
/* 接口                                                                       */
/* -------------------------------------------------------------------------- */

/** 获取通知列表（分页，可按 type / is_read 过滤） */
export function listNotifications(
  query: NotificationListQuery = {}
): Promise<PageResult<NotificationItem>> {
  return http.get<PageResult<NotificationItem>>('/api/v1/notifications', { ...query })
}

/** 标记单条通知已读 */
export function markNotificationRead(id: number): Promise<null> {
  return http.put<null>(`/api/v1/notifications/${id}/read`)
}

/** 标记所有未读通知为已读 */
export function markAllNotificationsRead(): Promise<null> {
  return http.put<null>('/api/v1/notifications/read-all')
}

/** 获取未读通知数量 */
export function getUnreadCount(): Promise<UnreadCountData> {
  return http.get<UnreadCountData>('/api/v1/notifications/unread-count')
}