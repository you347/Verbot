/**
 * AgentAvatar 的共享口径：体型枚举、稳定派生、状态映射。
 *
 * 体型/颜色可由 Agent 配置（avatar_type / avatar_color）覆盖；
 * 旧 Agent 没有配置时按 id/name 稳定派生，保证同一 Agent 永远同一形象。
 */

export const AGENT_AVATAR_TYPES = [
  'clover',
  'flower',
  'triangle',
  'square',
  'blob',
  'ghost',
  'circle',
  'drop',
  'star',
  'droid',
  'mech',
  'alien',
  'hexagon',
  'cat',
  'cloud',
  'pill',
  'pebble',
  'puddle'
] as const

export type AgentAvatarType = (typeof AGENT_AVATAR_TYPES)[number]
export type AgentAvatarState = 'default' | 'working' | 'sleeping'

/** 稳定哈希（同一 id/name 在体型、seed 间保持同一基数） */
function stable_hash(seed: string | number | null | undefined): number {
  const text = String(seed ?? 'verbot')
  let hash = 0
  for (let index = 0; index < text.length; index += 1) {
    hash = (hash * 31 + text.charCodeAt(index)) >>> 0
  }
  return hash
}

/** 由 id/name 稳定派生体型（零迁移兜底） */
export function derive_agent_avatar_type(seed: string | number | null | undefined): AgentAvatarType {
  return AGENT_AVATAR_TYPES[stable_hash(seed) % AGENT_AVATAR_TYPES.length]
}

/** BotAvatar 的 seed 口径是 0–1；用稳定哈希映射，避免把 agentId 直接传进去 */
export function derive_agent_avatar_seed(seed: string | number | null | undefined): number {
  return (stable_hash(seed) % 1000) / 1000
}

/**
 * 真实状态 → BotAvatar 三态。
 * 执行中/规划/重试 = working；等待输入/暂停 = sleeping；其余 = default。
 */
export function derive_agent_avatar_state(status: string | null | undefined): AgentAvatarState {
  const normalized = String(status ?? '').trim().toLowerCase()
  if (normalized === 'planning' || normalized === 'executing' || normalized === 'running' || normalized === 'retrying') {
    return 'working'
  }
  if (normalized === 'waiting_input' || normalized === 'waiting' || normalized === 'paused') {
    return 'sleeping'
  }
  return 'default'
}

/** 是否是已知体型（编辑页回填时用） */
export function is_agent_avatar_type(value: unknown): value is AgentAvatarType {
  return typeof value === 'string' && (AGENT_AVATAR_TYPES as readonly string[]).includes(value)
}
