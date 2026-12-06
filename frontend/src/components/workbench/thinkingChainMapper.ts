/**
 * 本文件用途：把后端真实的任务步骤（TaskDetail.steps）映射为思考链组件所需的
 * ThinkingStep 分层结构（spec §12.2），供工作台直接渲染。
 *
 * 数据来源：GET /api/v1/tasks/{id} 的 steps（含 parent_step_id / step_type / tags，P2.7）
 *          + WS task_progress 的实时增量（stores/task.applyProgress 已并入 steps）。
 * 说明：纯映射函数，不取数、不造数；字段缺失时给出安全默认（type=action / icon=dot）。
 */
import type { ThinkingStep, ThinkingStepIcon, ThinkingStepStatus, ThinkingStepType } from './thinkingChain.types'
import type { WorkbenchStep } from './types'

/** 思考链视图模型（steps + 头部状态） */
export interface ThinkingChainView {
  steps: ThinkingStep[]
  /** 是否有步骤正在执行（驱动 “Thinking Ns” 计数） */
  is_thinking: boolean
  /** 总耗时（秒，由各步骤 duration_ms 累加取整） */
  duration: number
}

/** 合法步骤类型集合（spec §12.2），用于兜底未识别取值 */
const STEP_TYPES: readonly ThinkingStepType[] = [
  'search',
  'action',
  'subaction',
  'deadend',
  'running',
  'finish'
]

/** 后端步骤状态 → 思考链状态（executing/running 均视为执行中） */
function to_status(raw: string): ThinkingStepStatus {
  switch (raw) {
    case 'done':
      return 'completed'
    case 'executing':
    case 'running':
      return 'active'
    case 'error':
      return 'failed'
    case 'skipped':
      return 'completed'
    case 'pending':
    default:
      return 'pending'
  }
}

/** 步骤类型兜底 */
function to_type(raw: string | null | undefined): ThinkingStepType {
  return (STEP_TYPES as readonly string[]).includes(String(raw))
    ? (raw as ThinkingStepType)
    : 'action'
}

/** 节点图标：执行中的步骤统一用 spinner；其余按类型映射（spec §3.2） */
function to_icon(type: ThinkingStepType, status: ThinkingStepStatus): ThinkingStepIcon {
  if (status === 'active') return 'spinner'
  switch (type) {
    case 'search':
      return 'search'
    case 'deadend':
      return 'x'
    case 'subaction':
      return 'hollow-dot'
    case 'running':
      return 'spinner'
    case 'finish':
      return 'check-circle'
    case 'action':
    default:
      return 'dot'
  }
}

/** 单个步骤 → 思考链节点（不含 children） */
function to_node(step: WorkbenchStep): ThinkingStep {
  const type = to_type(step.step_type)
  const status = to_status(String(step.status))
  return {
    id: step.id,
    type,
    title: step.description,
    subtitle: step.tool_used ? `工具 · ${step.tool_used}` : undefined,
    tool_name: step.tool_used || undefined,
    detail: !step.tool_used && step.output_result ? String(step.output_result) : undefined,
    icon: to_icon(type, status),
    tags: step.tags && step.tags.length ? step.tags : undefined,
    status
  }
}

/**
 * 构造思考链视图：按 step_order 升序映射，再依据 parent_step_id 组装 children 层级。
 *
 * - 顶层：parent_step_id 为空，或其父步骤不在本次集合内（避免孤立节点丢失）；
 * - 层级：父步骤存在时挂到其 children；找不到父的仍作为顶层展示。
 */
export function buildThinkingChain(steps: WorkbenchStep[]): ThinkingChainView {
  const ordered = [...steps].sort((a, b) => a.step_order - b.step_order)
  const nodes = new Map<number, ThinkingStep>()
  for (const step of ordered) {
    nodes.set(step.id, to_node(step))
  }

  const roots: ThinkingStep[] = []
  for (const step of ordered) {
    const node = nodes.get(step.id)
    if (!node) continue
    const parent_id = step.parent_step_id ?? null
    const parent = parent_id != null ? nodes.get(parent_id) : undefined
    if (parent && parent !== node) {
      if (!parent.children) parent.children = []
      parent.children.push(node)
    } else {
      roots.push(node)
    }
  }

  const is_thinking = ordered.some(
    (s) => String(s.status) === 'executing' || String(s.status) === 'running'
  )
  const duration = Math.round(
    ordered.reduce((sum, s) => sum + (Number.isFinite(s.duration_ms) ? s.duration_ms : 0), 0) / 1000
  )
  return { steps: roots, is_thinking, duration }
}