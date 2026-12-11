/**
 * Agent 上下文窗口的 UI 口径（2026-12-11 P5）。
 *
 * 存储值：AgentDetail.max_context_tokens（null=模型最大上下文窗口）。
 * 更新哨兵：0=清除（回到模型最大值）。
 * 滑杆上限 = 当前模型的 context_window（128K/300K/600K/1M/2M），只允许下调。
 */
export const CONTEXT_MIN_TOKENS = 8_000
/** 兜底上限（模型未声明 context_window 时） */
export const CONTEXT_MAX_TOKENS = 2_000_000
export const CONTEXT_STEP_TOKENS = 8_000
/** 兜底默认窗口（128K，与 models.context_window 默认值一致） */
export const CONTEXT_DEFAULT_TOKENS = 128_000

/** 归一模型窗口：非法/空 → 128K，钳制到 8K–4M */
export function normalize_context_max(max?: number | null): number {
  const numeric = Number(max ?? 0)
  if (!Number.isFinite(numeric) || numeric <= 0) return CONTEXT_DEFAULT_TOKENS
  return Math.min(4_000_000, Math.max(CONTEXT_MIN_TOKENS, Math.round(numeric)))
}

/** 步长：窗口越大步长越粗（512K 内 8K，1M 内 16K，更大 32K） */
export function context_step(max?: number | null): number {
  const window = normalize_context_max(max)
  if (window > 1_000_000) return 32_000
  if (window > 512_000) return 16_000
  return CONTEXT_STEP_TOKENS
}

/** 展示：128K / 300K / 1M / 2M */
export function format_context_tokens(value: number): string {
  const tokens = Math.max(0, Math.round(Number(value) || 0))
  if (tokens >= 1_000_000) {
    const millions = tokens / 1_000_000
    return `${Number.isInteger(millions) ? millions : millions.toFixed(1)}M`
  }
  return `${Math.round(tokens / 1000)}K`
}

/** 钳制到 8K–模型窗口并对齐步长 */
export function clamp_context_tokens(value: number, max?: number | null): number {
  const window = normalize_context_max(max)
  const step = context_step(window)
  const numeric = Number.isFinite(value) ? value : window
  const clamped = Math.min(window, Math.max(CONTEXT_MIN_TOKENS, numeric))
  const stepped = Math.round(clamped / step) * step
  return Math.min(window, Math.max(CONTEXT_MIN_TOKENS, stepped))
}

/** null/0 在滑杆上显示模型最大值 */
export function context_slider_value(
  value: number | null | undefined,
  max?: number | null
): number {
  if (value == null || value <= 0) return normalize_context_max(max)
  return clamp_context_tokens(value, max)
}

/** "128K（模型上限）" / "64K" */
export function context_value_label(
  value: number | null | undefined,
  max?: number | null
): string {
  if (value == null || value <= 0) {
    return `${format_context_tokens(normalize_context_max(max))}（模型上限）`
  }
  return format_context_tokens(clamp_context_tokens(value, max))
}

/** 提交给 AgentUpdateRequest：0=清除（回到模型最大窗口） */
export function context_update_payload(
  value: number | null | undefined,
  max?: number | null
): number {
  if (value == null || value <= 0) return 0
  return clamp_context_tokens(value, max)
}
