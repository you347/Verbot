/**
 * Agent 上下文预算的 UI 口径。
 *
 * 存储值：AgentDetail.max_context_tokens（null=默认/沿用全局压缩）。
 * 更新哨兵：0=清除。滑杆范围 8k–512k、步长 8k、默认显示 64k。
 */
export const CONTEXT_MIN_TOKENS = 8_000
export const CONTEXT_MAX_TOKENS = 512_000
export const CONTEXT_STEP_TOKENS = 8_000
export const CONTEXT_DEFAULT_TOKENS = 64_000

/** 钳制到滑杆范围并对齐步长 */
export function clamp_context_tokens(value: number): number {
  const numeric = Number.isFinite(value) ? value : CONTEXT_DEFAULT_TOKENS
  const clamped = Math.min(CONTEXT_MAX_TOKENS, Math.max(CONTEXT_MIN_TOKENS, numeric))
  const stepped = Math.round(clamped / CONTEXT_STEP_TOKENS) * CONTEXT_STEP_TOKENS
  return Math.min(CONTEXT_MAX_TOKENS, Math.max(CONTEXT_MIN_TOKENS, stepped))
}

/** null/0 在滑杆上显示默认位置 */
export function context_slider_value(value: number | null | undefined): number {
  if (value == null || value <= 0) return CONTEXT_DEFAULT_TOKENS
  return clamp_context_tokens(value)
}

/** "默认" / "64k" */
export function context_value_label(value: number | null | undefined): string {
  if (value == null || value <= 0) return '默认'
  const clamped = clamp_context_tokens(value)
  return `${Math.round(clamped / 1000)}k`
}

/** 提交给 AgentUpdateRequest：0=清除 */
export function context_update_payload(value: number | null | undefined): number {
  if (value == null || value <= 0) return 0
  return clamp_context_tokens(value)
}
