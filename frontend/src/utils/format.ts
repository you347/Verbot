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

/**
 * ISO8601 -> 相对时间（列表右侧的「刚刚 / 3 分钟前 / 昨天 / 3 天前」）。
 *
 * 规则（与主流对话产品一致）：
 *   <1 分钟 → 刚刚；<1 小时 → N 分钟前；当天 → N 小时前；
 *   昨天 → 昨天；<7 天 → N 天前；同年 → M月D日；跨年 → YYYY年M月D日。
 * 空值/非法值返回空串（不伪造时间）。
 */
export function format_relative_time(
  value: string | null | undefined,
  now: Date = new Date()
): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''

  const diff_ms = now.getTime() - date.getTime()
  const diff_min = Math.floor(diff_ms / 60000)

  if (diff_min < 1) return '刚刚'
  if (diff_min < 60) return `${diff_min} 分钟前`

  // 按「自然日」判断昨天，而不是按 24 小时
  const start_of_today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const start_of_date = new Date(
    date.getFullYear(),
    date.getMonth(),
    date.getDate()
  ).getTime()
  const day_diff = Math.round((start_of_today - start_of_date) / 86400000)

  if (day_diff === 0) return `${Math.floor(diff_min / 60)} 小时前`
  if (day_diff === 1) return '昨天'
  if (day_diff < 7) return `${day_diff} 天前`
  if (date.getFullYear() === now.getFullYear()) {
    return `${date.getMonth() + 1}月${date.getDate()}日`
  }
  return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日`
}

/**
 * 任务标题清洗：去换行、压缩连续空白、去掉开头客套词，并按字符数截断（列表展示用）。
 * 仅做展示层处理，不改写后端数据；清洗后若为空则回退原文。
 */
export function clean_title(value: string | null | undefined, max = 28): string {
  if (!value) return ''
  const raw = value.replace(/\s+/g, ' ').trim()
  if (!raw) return ''
  // 「请帮我看看…」→「看看…」：让列表更像任务名而不是对话原文
  const stripped = raw.replace(/^(请|麻烦|帮我|帮忙)\s*/, '').trim()
  const text = stripped || raw
  return text.length > max ? `${text.slice(0, max)}…` : text
}