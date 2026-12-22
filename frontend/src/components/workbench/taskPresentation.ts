/**
 * 本文件用途：P3 任务展示模型 TaskPresentation（纯派生，不取数、不 import .vue，可单测）。
 *
 * 定位：把工作台展示层需要的任务投影（状态标签、当前活动、步骤、产出、变更、验证、完成摘要）
 * 收拢为一个只读展示模型，供 ConversationPanel 等展示组件消费。
 * 边界（硬约束）：
 *   - 本模型是后端真实数据的「投影」，不替代、不改写后端状态：`status` 始终是 TaskDetail 原值；
 *   - 阶段/标签/失败步骤/错误文本全部由真实 status / steps / error_message 派生；
 *   - 完成摘要只在终态出现，且复用 completionSummary 的真实性规则（不把工具成功当任务成功）。
 */
import type { OutputItem } from '@/api/resource'
import type { TaskStepVerification } from '@/api/task'
import type { TaskChangeOverview } from '@/react/chat/changeMapping'
import { status_meta } from '@/utils/status'
import {
  build_task_completion_summary,
  type CompletionArtifactView,
  type CompletionVerificationItem,
  type TaskCompletionSummaryView
} from './completionSummary'
import type { WorkbenchStep, WorkbenchTaskCard, WorkbenchTaskHeader } from './types'

export type TaskPresentationPhase =
  | 'unknown'
  | 'queued'
  | 'planning'
  | 'executing'
  | 'waiting_input'
  | 'retrying'
  | 'terminal'

export interface TaskPresentationActivity {
  /** 规划/重试中的即时标签（其余为空，避免与状态标签重复） */
  phase_label: string
  live_step_order: number | null
  live_progress: number | null
  /** 失败步骤（会话流中必须外露，不折叠） */
  failed_step: WorkbenchStep | null
  /** 任务级失败根因（仅失败终态非空） */
  error_text: string
}

export interface TaskPresentation {
  task_id: number | null
  title: string
  /** 后端 TaskDetail.status 原值（展示模型不替代后端状态） */
  status: string
  status_label: string
  status_color: string
  phase: TaskPresentationPhase
  is_terminal: boolean
  activity: TaskPresentationActivity
  steps: WorkbenchStep[]
  artifacts: CompletionArtifactView[]
  changes: TaskChangeOverview | null
  verifications: CompletionVerificationItem[]
  completion: TaskCompletionSummaryView | null
}

export interface BuildTaskPresentationInput {
  task: WorkbenchTaskHeader | null | undefined
  task_card?: WorkbenchTaskCard | null
  steps?: WorkbenchStep[]
  verification_by_step?: Map<number, TaskStepVerification>
  outputs?: OutputItem[]
  outputs_error?: string
  changes?: TaskChangeOverview | null
  changes_loading?: boolean
  changes_error?: string
  live_step_order?: number | null
  live_progress?: number | null
}

const TERMINAL_STATUS = new Set(['done', 'completed', 'error', 'failed', 'cancelled', 'canceled'])
const FAILED_STATUS = new Set(['error', 'failed'])
const FAILED_STEP_STATUS = new Set(['error', 'failed'])

function resolve_phase(status: string, is_terminal: boolean): TaskPresentationPhase {
  if (is_terminal) return 'terminal'
  switch (status) {
    case 'created':
      return 'queued'
    case 'planning':
      return 'planning'
    case 'executing':
      return 'executing'
    case 'waiting_input':
      return 'waiting_input'
    case 'retrying':
      return 'retrying'
    default:
      return 'unknown'
  }
}

function resolve_phase_label(status: string): string {
  if (status === 'planning') return '正在规划'
  if (status === 'retrying') return '正在重试'
  return ''
}

/**
 * 构建任务展示模型；无任务头时返回 null。
 */
export function build_task_presentation(
  input: BuildTaskPresentationInput
): TaskPresentation | null {
  const task = input.task
  if (!task) return null

  const status = String(task.status ?? '')
  const status_raw_lower = status.toLowerCase()
  const is_terminal = TERMINAL_STATUS.has(status_raw_lower)
  const meta = status_meta(status)
  const steps = input.steps ?? []

  const failed_step = steps.find((s) => FAILED_STEP_STATUS.has(String(s.status))) ?? null
  const error_text = FAILED_STATUS.has(status_raw_lower) ? task.error_message || '' : ''

  const activity: TaskPresentationActivity = {
    phase_label: resolve_phase_label(status_raw_lower),
    live_step_order: input.live_step_order ?? null,
    live_progress: input.live_progress ?? null,
    failed_step,
    error_text
  }

  const completion = build_task_completion_summary({
    task,
    task_card: input.task_card ?? null,
    steps,
    verification_by_step: input.verification_by_step ?? new Map(),
    outputs: input.outputs ?? [],
    outputs_error: input.outputs_error ?? '',
    changes: input.changes ?? null,
    changes_loading: Boolean(input.changes_loading),
    changes_error: input.changes_error ?? ''
  })

  return {
    task_id: task.id,
    title: task.title,
    status,
    status_label: meta.label,
    status_color: meta.color,
    phase: resolve_phase(status_raw_lower, is_terminal),
    is_terminal,
    activity,
    steps,
    artifacts: completion?.outputs ?? [],
    changes: input.changes ?? null,
    verifications: completion?.verifications ?? [],
    completion
  }
}
