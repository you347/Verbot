/**
 * 本文件用途：Agent / 任务状态展示的**唯一**元数据来源（颜色令牌 + 中文标签 + 降级映射）。
 * 依据契约：
 *   - contracts/ws/events.md 5.1（Agent 状态枚举 idle/running/waiting_input/error/done）
 *   - contracts/openapi/java-api.yaml（TaskStatus：created/planning/executing/waiting_input/retrying/done/error/cancelled）
 *   - contracts/mqtt/topics.md 3.4（LED 状态对照表，颜色语义一致）
 * 主要责任：收敛此前散落于 StatusDot（颜色+中文标签）与 MultiAgentPanel（任务态→Agent 态降级）的同源映射，
 *           各展示组件只负责渲染形态，不再各自维护状态表。
 * 说明：颜色统一引用 theme.css 的 --st-* 状态令牌，不硬编码色值。
 */

/** 单条状态元数据 */
export interface StatusMeta {
  /** 主色令牌（theme.css --st-*） */
  color: string
  /** 浅底色令牌（theme.css --st-*-tint） */
  tint: string
  /** 中文展示标签 */
  label: string
}

/** Agent 五态（events.md 5.1）→ 元数据（唯一来源） */
export const AGENT_STATUS_META: Record<string, StatusMeta> = {
  idle: { color: 'var(--st-idle)', tint: 'var(--st-idle-tint)', label: '空闲' },
  running: { color: 'var(--st-running)', tint: 'var(--st-running-tint)', label: '执行中' },
  waiting_input: { color: 'var(--st-waiting)', tint: 'var(--st-waiting-tint)', label: '等待输入' },
  // AA-18：任务暂停是展示态，不是 Agent 五态之一；复用 waiting 色。
  paused: { color: 'var(--st-waiting)', tint: 'var(--st-waiting-tint)', label: '已暂停' },
  error: { color: 'var(--st-error)', tint: 'var(--st-error-tint)', label: '错误' },
  done: { color: 'var(--st-done)', tint: 'var(--st-done-tint)', label: '已完成' }
}

/** 任务态（java-api.yaml TaskStatus）→ Agent 五态展示的降级映射 */
export const TASK_STATUS_TO_AGENT: Record<string, string> = {
  created: 'idle',
  planning: 'running',
  executing: 'running',
  waiting_input: 'waiting_input',
  retrying: 'running',
  done: 'done',
  error: 'error',
  cancelled: 'idle',
  /* 任务步骤（TaskStep.status）也走同一套降级，避免详情里出现英文原文 */
  pending: 'idle',
  failed: 'error',
  skipped: 'idle'
}

const FALLBACK: StatusMeta = { color: 'var(--text-2)', tint: 'transparent', label: '未知' }

/**
 * 取状态元数据。
 * 优先按 Agent 五态命中；未命中则按任务态降级映射；仍未知时回退中性色并以原文为标签。
 */
export function status_meta(status: string | null | undefined): StatusMeta {
  const key = String(status ?? '')
  const direct = AGENT_STATUS_META[key]
  if (direct) return direct
  const mapped = TASK_STATUS_TO_AGENT[key]
  if (mapped && AGENT_STATUS_META[mapped]) return AGENT_STATUS_META[mapped]
  return { ...FALLBACK, label: key || FALLBACK.label }
}