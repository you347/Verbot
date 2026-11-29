/**
 * 本文件用途：消息中心与未读角标的全局状态。
 * 依据契约：
 *   - contracts/ws/events.md          —— notification 事件消费方（未读 +1）
 *   - contracts/openapi/java-api.yaml —— 第十节 notification
 *   - database/schema.sql             —— notifications 表（REST 通知项字段以此为准）
 * 主要责任：
 *   1. 维护通知列表分页与未读计数（顶部角标 + 消息中心共用）；
 *   2. 消费 WebSocket notification 事件，实时插入并累加未读数。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as notificationApi from '@/api/notification'
import type {
  NotificationItem,
  NotificationListQuery
} from '@/api/notification'
import type { PageResult } from '@/api/request'
import { useDesktopNotify } from '@/composables/useDesktopNotify'
import type { NotificationEventData } from '@/ws/client'

export const useNotificationStore = defineStore('notification', () => {
  /* ---------------------------------- state --------------------------------- */
  /** 通知列表 */
  const notifications = ref<NotificationItem[]>([])
  /** 未读数量（顶部角标） */
  const unread_count = ref(0)
  /** 列表分页信息 */
  const pagination = ref({ page: 1, size: 20, total: 0 })
  /** 加载态 */
  const loading = ref(false)
  /** 实时推送得到但尚未落库确认的通知计数（供调试观察） */
  const pushed_count = ref(0)

  /**
   * K2-TAURI（AA-17）：系统通知出口。
   * 开关（默认 false）/ 前台 / 优先级判定都在 composable 内；浏览器直开恒 no-op。
   */
  const desktop_notify = useDesktopNotify()

  /* --------------------------------- getters -------------------------------- */
  const hasUnread = computed(() => unread_count.value > 0)
  const unreadList = computed(() => notifications.value.filter((item) => !item.is_read))

  /* --------------------------------- actions -------------------------------- */

  /** 拉取通知列表 */
  async function fetchNotifications(query: NotificationListQuery = {}): Promise<void> {
    loading.value = true
    try {
      const result: PageResult<NotificationItem> = await notificationApi.listNotifications({
        ...query,
        page: query.page ?? pagination.value.page,
        size: query.size ?? pagination.value.size
      })
      notifications.value = result.records
      pagination.value = { page: result.page, size: result.size, total: result.total }
    } finally {
      loading.value = false
    }
  }

  /** 拉取未读数量 */
  async function fetchUnreadCount(): Promise<void> {
    const data = await notificationApi.getUnreadCount()
    unread_count.value = data.count
  }

  /** 标记单条已读 */
  async function markRead(id: number): Promise<void> {
    await notificationApi.markNotificationRead(id)
    const target = notifications.value.find((item) => item.id === id)
    if (target && !target.is_read) {
      target.is_read = true
      target.read_at = new Date().toISOString()
      unread_count.value = Math.max(0, unread_count.value - 1)
    }
  }

  /** 标记全部已读 */
  async function markAllRead(): Promise<void> {
    await notificationApi.markAllNotificationsRead()
    const now = new Date().toISOString()
    for (const item of notifications.value) {
      item.is_read = true
      item.read_at = item.read_at ?? now
    }
    unread_count.value = 0
  }

  /* --------------------------- WebSocket 事件消费 --------------------------- */

  /**
   * 消费 notification 事件：插入列表头部并累加未读（events.md 5.4）。
   * 注意：WS 事件字段（notification_type / agent_name / priority）与 REST 通知项
   * 是**两套字段**，此处归一化为 REST 形状（type / task_id / read_at），
   * 并丢弃 REST 与 DB 中不存在的 agent_name / priority。
   */
  function applyNotification(data: NotificationEventData): void {
    notifications.value.unshift({
      id: 0, // 实时通知暂无落库 ID，落库后由 HTTP 拉取覆盖
      type: data.notification_type,
      agent_id: data.agent_id,
      title: data.title,
      content: data.content,
      task_id: null,
      is_read: false,
      read_at: null,
      created_at: new Date().toISOString()
    })
    unread_count.value += 1
    pushed_count.value += 1

    // K2-TAURI：只有 high 才镜像到系统通知；normal/low 仍只站内（不新增通道风暴）。
    // WS 事件不带 task_id，点击只打开主窗，不深链。
    if (data.priority === 'high') {
      void desktop_notify.notify(data.title, data.content, null, { priority: data.priority })
    }
  }

  return {
    // state
    notifications,
    unread_count,
    pagination,
    loading,
    pushed_count,
    // getters
    hasUnread,
    unreadList,
    // actions
    fetchNotifications,
    fetchUnreadCount,
    markRead,
    markAllRead,
    applyNotification
  }
})