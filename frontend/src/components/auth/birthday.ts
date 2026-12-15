/**
 * 生日选择器的纯 TS 日期工具（无 React 依赖）。
 * 规则：可选；一旦选择，最晚只能选「今天 - 8 年 - 1 天」，
 * 因此任何可选日期都满足「早于今天且年龄大于 8 岁」。
 */
export interface BirthdayBounds {
  min: string
  max: string
}

export function iso_date(date: Date): string {
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export function birthday_bounds(now = new Date()): BirthdayBounds {
  // 严格大于 8 岁：最晚可选 = 8 年前的昨天
  const max_date = new Date(now.getFullYear() - 8, now.getMonth(), now.getDate() - 1)
  const min_date = new Date(now.getFullYear() - 120, now.getMonth(), now.getDate())
  return { min: iso_date(min_date), max: iso_date(max_date) }
}
