/**
 * 本文件用途：前端展示层通用格式化工具（进度 / 时间），供组件与视图共用。
 * 依据契约：
 *   - contracts/ws/events.md 5.2（task_progress.progress：0-100 整数）
 *   - contracts/openapi/java-api.yaml（AgentRealtimeStatus.progress：0-100、时间字段 ISO8601）
 * 主要责任：
 *   1. clamp_progress / bar_width：把后端进度值安全裁剪到 0-100，避免越界值导致 UI 溢出；
 *   2. format_datetime / format_time_hm：把 ISO8601 时间格式化为本地展示文本。
 * 说明：收敛此前散落在 TaskTrackerPanel / WorkbenchSidebar / ProgressBar / AgentCard / ConversationPanel
 *       中的同源实现，避免多份逻辑漂移。组件内不再各自维护。
 */

/** 把任意进度值裁剪为 0-100 的整数（非法值按 0 处理） */
export function clamp_progress(value: number | null | undefined): number {
  const num = Number(value)
  if (!Number.isFinite(num)) return 0
  return Math.min(100, Math.max(0, Math.round(num)))
}

/** 进度 -> CSS 宽度百分比字符串（如 "42%"） */
export function bar_width(value: number | null | undefined): string {
  return `${clamp_progress(value)}%`
}

/** 两位数补零 */
function pad2(n: number): string {
  return String(n).padStart(2, '0')
}

/**
 * ISO8601 -> 本地「YYYY-MM-DD HH:mm」。
 * 空值返回 fallback；非法值原样返回（不伪造日期）。
 */
export function format_datetime(
  value: string | null | undefined,
  fallback = ''
): string {
  if (!value) return fallback
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())} ${pad2(
    date.getHours()
  )}:${pad2(date.getMinutes())}`
}

/** ISO8601 -> 本地「HH:mm」；非法值返回空串 */
export function format_time_hm(value: string | null | undefined): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
}