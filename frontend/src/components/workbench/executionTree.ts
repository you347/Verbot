/**
 * 本文件用途：执行树（L1 总览 → L2 阶段组 → L3 步骤/工具）的纯派生逻辑。
 * 依据：
 *   - thinking-chain-spec.md（节点/标签/嵌套形体）
 *   - 执行树 L0–L4 规范（树状缩进、阶段语义、工具分组计数、失败外露、修复闭环）
 * 约束（硬红线）：
 *   - 只使用真实字段（step_order / step_type / tool_used / status / duration_ms），
 *     **不造阶段、不猜模型意图**；推导不出来就按「工具调用」或「思考过程」直排；
 *   - 纯函数：不取数、不读 store、不 import .vue。
 */
import type { ThinkingStep } from './thinkingChain.types'
import type { WorkbenchStep } from './types'
import { buildThinkingChain } from './thinkingChainMapper'

/** 阶段类型（L2 组） */
export type ExecutionPhase = 'plan' | 'explore' | 'edit' | 'command' | 'other'

/** 检索类工具：只读探索（“检索 N 次”） */
export const SEARCH_TOOLS = new Set([
  'grep',
  'code_search',
  'web_search',
  'web_scrape',
  'browser',
  'file_search'
])

/** 读取类工具：只读探索（“读取 N 个文件”） */
export const READ_TOOLS = new Set(['file_read'])

/** 写操作工具（“修改 N 个文件”） */
export const WRITE_TOOLS = new Set(['file_write', 'file_edit', 'apply_patch'])

/** 命令执行工具（“运行 N 条命令”；均渲染终端命令块） */
export const COMMAND_TOOLS = new Set(['shell_exec', 'code_exec'])

const RUNNING_STATUS = new Set(['executing', 'running'])
const FAILED_STATUS = new Set(['error', 'failed', 'rejected', 'denied', 'timeout'])
const DONE_STATUS = new Set(['done', 'completed', 'skipped'])

/** 阶段名（chip）：中文 12px，中性色，不引入新色相 */
const PHASE_CHIP: Record<ExecutionPhase, string> = {
  plan: '规划',
  explore: '探索',
  edit: '编辑',
  command: '命令',
  other: '工具'
}

/** 组标题（描述性文案，不含造数） */
const PHASE_TITLE: Record<ExecutionPhase, string> = {
  plan: '思考过程',
  explore: '探索代码库',
  edit: '修改文件',
  command: '运行命令',
  other: '工具调用'
}

/** 各工具类目计数 */
export interface ExecutionCounts {
  search: number
  read: number
  edit: number
  command: number
  other: number
}

/** 一个 L2 阶段组 */
export interface ExecutionGroup<C extends { step: WorkbenchStep } = { step: WorkbenchStep }> {
  /** 稳定 key：`step-<phase>-<首步序号>`（修复组前缀 repair） */
  id: string
  phase: ExecutionPhase
  /** 组头 chip 文案（修复组为「修复」） */
  phase_label: string
  /** 组标题（修复组为「修复与复测」） */
  title: string
  /** 首次失败之后的后续工作（自我纠错闭环） */
  repair: boolean
  steps: WorkbenchStep[]
  /** 规划组专用的思考节点（L3/L4 由 ThinkingChain/ThinkingStepItem 渲染） */
  reasoning: ThinkingStep[]
  /** 工具组专用的工具卡（保持父级传入顺序与审批绑定） */
  cards: C[]
  counts: ExecutionCounts
  counts_text: string
  duration_ms: number
  duration_text: string
  failed_count: number
  total_count: number
  active: boolean
  done: boolean
  failed: boolean
  first_order: number
}

/** 是否真实的工具步骤（`none` 与空串都视为无工具） */
export function is_tool_step(step: WorkbenchStep): boolean {
  const tool = String(step.tool_used ?? '').trim()
  return tool !== '' && tool !== 'none'
}

/** 单步 → 阶段类型（仅真实字段推导） */
export function step_phase(step: WorkbenchStep): ExecutionPhase {
  if (!is_tool_step(step)) return 'plan'
  const tool = String(step.tool_used)
  if (SEARCH_TOOLS.has(tool) || READ_TOOLS.has(tool)) return 'explore'
  if (WRITE_TOOLS.has(tool)) return 'edit'
  if (COMMAND_TOOLS.has(tool)) return 'command'
  // 兜底：后端把检索类标成 search 但工具名不在白名单时，仍归入探索
  if (String(step.step_type ?? '') === 'search') return 'explore'
  return 'other'
}

/**
 * 计算每步的**有效阶段**：无工具步骤并入它之后的下一个工具阶段。
 *
 * 真实链路是「reasoning → file_search → reasoning → file_search」交替，
 * 若把每段 reasoning 都单独立组，8 步会碎成 8 个组。这里把原因/意图并入
 * 紧随其后的工具阶段，连续只读工具才能真正收进同一个 L2 组；
 * 末尾没有后续工具的思考仍保留「规划」组，不丢步。
 */
export function effective_phases(ordered: WorkbenchStep[]): ExecutionPhase[] {
  const phases: ExecutionPhase[] = new Array(ordered.length)
  let next_tool_phase: ExecutionPhase | null = null
  for (let index = ordered.length - 1; index >= 0; index -= 1) {
    const step = ordered[index]
    if (is_tool_step(step)) {
      next_tool_phase = step_phase(step)
      phases[index] = next_tool_phase
    } else {
      phases[index] = next_tool_phase ?? 'plan'
    }
  }
  return phases
}

export function is_running_status(status: string): boolean {
  return RUNNING_STATUS.has(status)
}

export function is_failed_status(status: string): boolean {
  return FAILED_STATUS.has(status)
}

export function is_done_status(status: string): boolean {
  return DONE_STATUS.has(status)
}

/**
 * 终态任务里仍标 executing/running 的步骤按「已完成」归一。
 * 与改造前 ConversationPanel.display_steps 的口径一致：避免后端漏更新导致 spinner 常转。
 */
export function normalize_step(step: WorkbenchStep, is_thinking: boolean): WorkbenchStep {
  if (is_thinking) return step
  if (!RUNNING_STATUS.has(String(step.status))) return step
  return { ...step, status: 'done' }
}

/** 耗时读数：<1s 用 ms，<10s 一位小数秒，其余整秒 */
export function format_duration(ms: number | null | undefined): string {
  const value = Number(ms)
  if (!Number.isFinite(value) || value <= 0) return ''
  if (value < 1000) return `${Math.round(value)}ms`
  const seconds = value / 1000
  return seconds < 10 ? `${seconds.toFixed(1)}s` : `${Math.round(seconds)}s`
}

/** 计数文案（全部来自真实 steps 数量） */
export function counts_text_of(counts: ExecutionCounts): string {
  const parts: string[] = []
  if (counts.search) parts.push(`检索 ${counts.search} 次`)
  if (counts.read) parts.push(`读取 ${counts.read} 个文件`)
  if (counts.edit) parts.push(`修改 ${counts.edit} 个文件`)
  if (counts.command) parts.push(`运行 ${counts.command} 条命令`)
  if (counts.other) parts.push(`调用工具 ${counts.other} 次`)
  return parts.join(' · ')
}

/** 工具名是否是命令执行类（shell_exec 渲染终端命令块） */
export function is_command_tool(tool: string | null | undefined): boolean {
  return COMMAND_TOOLS.has(String(tool ?? '').trim())
}

/** 汇总整条执行链的工具计数（全部来自真实步骤，不含提示/占位步） */
export function execution_counts(steps: WorkbenchStep[]): ExecutionCounts {
  const counts: ExecutionCounts = { search: 0, read: 0, edit: 0, command: 0, other: 0 }
  for (const step of steps) {
    if (!is_tool_step(step)) continue
    const tool = String(step.tool_used ?? '')
    if (SEARCH_TOOLS.has(tool)) counts.search += 1
    else if (READ_TOOLS.has(tool)) counts.read += 1
    else if (WRITE_TOOLS.has(tool)) counts.edit += 1
    else if (COMMAND_TOOLS.has(tool)) counts.command += 1
    else counts.other += 1
  }
  return counts
}

/**
 * L1 顶部摘要（截图同款「已删除 1 个文件，执行 14 条命令」口径）。
 * 顺序按动作重要性：编辑 → 命令 → 读取 → 检索 → 其他工具；无工具调用返回空串。
 */
export function summarize_execution_counts(counts: ExecutionCounts): string {
  const parts: string[] = []
  if (counts.edit) parts.push(`已修改 ${counts.edit} 个文件`)
  if (counts.command) parts.push(`执行 ${counts.command} 条命令`)
  if (counts.read) parts.push(`读取 ${counts.read} 个文件`)
  if (counts.search) parts.push(`检索 ${counts.search} 次`)
  if (counts.other) parts.push(`调用工具 ${counts.other} 次`)
  return parts.join('，')
}

/** 单组收口：计数、耗时、失败数、活动态、思考节点/工具卡 */
function finalize_group<C extends { step: WorkbenchStep }>(
  draft: { phase: ExecutionPhase; repair: boolean; steps: WorkbenchStep[] },
  card_by_step: Map<number, C>
): ExecutionGroup<C> {
  const { phase, repair, steps } = draft
  const first_order = steps[0]?.step_order ?? 0

  const counts: ExecutionCounts = { search: 0, read: 0, edit: 0, command: 0, other: 0 }
  const tool_steps = steps.filter(is_tool_step)
  for (const step of tool_steps) {
    const tool = String(step.tool_used ?? '')
    if (SEARCH_TOOLS.has(tool)) counts.search += 1
    else if (READ_TOOLS.has(tool)) counts.read += 1
    else if (WRITE_TOOLS.has(tool)) counts.edit += 1
    else if (COMMAND_TOOLS.has(tool)) counts.command += 1
    else counts.other += 1
  }

  const failed_count = steps.filter((step) => is_failed_status(String(step.status))).length
  const active = steps.some((step) => is_running_status(String(step.status)))
  const done =
    !active &&
    failed_count === 0 &&
    steps.every((step) => is_done_status(String(step.status)))
  const duration_ms = steps.reduce(
    (sum, step) => sum + (Number.isFinite(step.duration_ms) ? Number(step.duration_ms) : 0),
    0
  )

  const reasoning_steps = steps.filter((step) => !is_tool_step(step))
  const cards = tool_steps
    .map((step) => card_by_step.get(step.id))
    .filter((card): card is C => card != null)

  return {
    id: `${repair ? 'repair' : 'step'}-${phase}-${first_order}`,
    phase,
    phase_label: repair ? '修复' : PHASE_CHIP[phase],
    title: repair ? '修复与复测' : PHASE_TITLE[phase],
    repair,
    steps,
    reasoning:
      reasoning_steps.length > 0 ? buildThinkingChain(reasoning_steps).steps : [],
    cards,
    counts,
    counts_text: counts_text_of(counts),
    duration_ms,
    duration_text: format_duration(duration_ms),
    failed_count,
    total_count: steps.length,
    active,
    done,
    failed: failed_count > 0,
    first_order
  }
}

/**
 * 把扁平步骤折叠成 L2 阶段组。
 *
 * 规则（可解释、只用真实字段）：
 *   1. 按 step_order 升序，相邻同阶段合并为一组；
 *   2. 首次失败之后的步骤单独成「修复」组（含重跑与失败后的思考）；
 *   3. 无工具步骤并入其后的工具阶段；尾部无后续工具时保留「规划」，不丢弃任何步骤。
 */
export function derive_execution_groups<C extends { step: WorkbenchStep }>(
  steps: WorkbenchStep[],
  cards: C[],
  is_thinking: boolean
): ExecutionGroup<C>[] {
  const ordered = [...steps]
    .sort((a, b) => a.step_order - b.step_order || a.id - b.id)
    .map((step) => normalize_step(step, is_thinking))

  const card_by_step = new Map<number, C>()
  for (const card of cards) card_by_step.set(card.step.id, card)

  const first_failed_order =
    ordered.find((step) => is_failed_status(String(step.status)))?.step_order ?? null

  const drafts: Array<{ phase: ExecutionPhase; repair: boolean; steps: WorkbenchStep[] }> = []
  const phases = effective_phases(ordered)
  for (let index = 0; index < ordered.length; index += 1) {
    const step = ordered[index]
    const phase = phases[index]
    const repair = first_failed_order != null && step.step_order > first_failed_order
    const last = drafts[drafts.length - 1]
    if (last && last.phase === phase && last.repair === repair) {
      last.steps.push(step)
    } else {
      drafts.push({ phase, repair, steps: [step] })
    }
  }

  return drafts.map((draft) => finalize_group(draft, card_by_step))
}

/**
 * L1 头部的「当前意图」文案：由真实 active 步骤推导。
 * 无 active 步骤时返回「正在思考」；任务结束后返回空串（由调用方切换为完成态）。
 */
export function derive_phase_label(steps: WorkbenchStep[], is_thinking: boolean): string {
  if (!is_thinking) return ''
  const ordered = [...steps].sort((a, b) => a.step_order - b.step_order)
  const active = ordered.find((step) => is_running_status(String(step.status)))
  if (!active) return '正在思考'

  const failed_before = ordered.some(
    (step) =>
      is_failed_status(String(step.status)) && step.step_order < active.step_order
  )
  if (failed_before) return '正在修复并复测'

  const tool = String(active.tool_used ?? '')
  if (SEARCH_TOOLS.has(tool) || READ_TOOLS.has(tool)) return '正在探索代码库'
  if (WRITE_TOOLS.has(tool)) return '正在修改文件'
  if (COMMAND_TOOLS.has(tool)) return '正在运行命令'
  return is_tool_step(active) ? `正在执行 ${tool}` : '正在思考'
}
