/**
 * 本文件用途：P1-B 文件变更审查的纯派生模型（不取数、不 import .vue，可单测）。
 *
 * 展示顺序（路线图）：删除 → 修改 → 新增 → 未确认/无法读取。
 * 安全边界（必须明确区分）：
 *   - 已写入磁盘：有 snapshot 证据的变更文件；
 *   - 已生成但未写入：仅当未来数据源明确提供该状态时展示（当前不伪造；没有真源就不造条目）；
 *   - 已尝试但失败：steps 降级中写工具触碰且步骤失败/被拒绝/超时/取消；
 *   - 无法确认：steps 降级中仅记录触碰、无快照/无内容 Diff。
 * 每行可查看差异（仅 snapshot 有 diff 且非二进制）、打开文件、打开所在目录、查看来源工具调用。
 */
import type { TaskChangeOverview, TaskChangeOverviewFile } from '@/react/chat/changeMapping'
import type { WorkbenchStep } from './types'

export type FileWriteState = 'written' | 'generated_unwritten' | 'failed' | 'unconfirmed'

export const FILE_WRITE_STATE_LABELS: Record<FileWriteState, string> = {
  written: '已写入磁盘',
  generated_unwritten: '已生成但未写入',
  failed: '已尝试但失败',
  unconfirmed: '无法确认'
}

export interface FileReviewRow {
  key: string
  path: string
  change_type: 'added' | 'modified' | 'deleted' | 'touched'
  badge: 'M' | 'A' | 'D' | '?'
  additions: number | null
  deletions: number | null
  additions_label: string
  deletions_label: string
  write_state: FileWriteState
  write_state_label: string
  source_tool: string | null
  source_step_order: number | null
  source_label: string
  can_diff: boolean
  diff_text: string | null
  binary: boolean
  can_open_file: boolean
  can_open_dir: boolean
  can_view_source: boolean
  note: string
}

export interface FileChangeReviewView {
  state: 'loading' | 'ready' | 'error'
  rows: FileReviewRow[]
  total: number
  source_note: string
  error_text: string
}

export interface BuildFileReviewInput {
  overview?: TaskChangeOverview | null
  steps?: WorkbenchStep[]
  loading?: boolean
  error?: string
}

const WRITE_TOOLS = new Set(['file_write', 'file_edit', 'apply_patch'])
const FAILED_STEP_STATUS = new Set([
  'failed',
  'error',
  'rejected',
  'denied',
  'timeout',
  'cancelled',
  'canceled'
])

const CHANGE_ORDER: Record<FileReviewRow['change_type'], number> = {
  deleted: 0,
  modified: 1,
  added: 2,
  touched: 3
}

const BADGE: Record<FileReviewRow['change_type'], FileReviewRow['badge']> = {
  deleted: 'D',
  modified: 'M',
  added: 'A',
  touched: '?'
}

function normalize_path(value: unknown): string {
  return String(value ?? '')
    .trim()
    .replace(/\\/g, '/')
    .replace(/^\.\//, '')
}

function step_paths(step: WorkbenchStep): string[] {
  const params = step.input_params ?? {}
  const keys = ['path', 'file_path', 'target_file', 'target', 'file']
  const out: string[] = []
  for (const key of keys) {
    const value = normalize_path(params[key])
    if (value) out.push(value)
  }
  return out
}

function find_source_step(
  file: TaskChangeOverviewFile,
  steps: WorkbenchStep[]
): WorkbenchStep | null {
  const file_path = normalize_path(file.path)
  let best: WorkbenchStep | null = null
  for (const step of steps) {
    const tool = String(step.tool_used ?? '').toLowerCase()
    if (!WRITE_TOOLS.has(tool)) continue
    const matched = step_paths(step).some(
      (p) => p === file_path || p.endsWith(`/${file_path}`) || file_path.endsWith(`/${p}`)
    )
    if (!matched) continue
    if (!best || (Number(step.step_order) || 0) >= (Number(best.step_order) || 0)) best = step
  }
  return best
}

function resolve_source(
  file: TaskChangeOverviewFile,
  steps: WorkbenchStep[]
): { tool: string | null; step_order: number | null; label: string } {
  let tool = String(file.tool ?? '').trim() || null
  let order = file.step_order != null && Number.isFinite(Number(file.step_order))
    ? Number(file.step_order)
    : null
  if ((!tool || order == null) && file.evidence === 'snapshot') {
    const matched = find_source_step(file, steps)
    if (matched) {
      const matched_tool = String(matched.tool_used ?? '').trim()
      tool = tool ?? (matched_tool || null)
      order = order ?? (Number.isFinite(Number(matched.step_order)) ? Number(matched.step_order) : null)
    }
  }
  if (tool && order != null) return { tool, step_order: order, label: `${tool} · step ${order}` }
  if (tool) return { tool, step_order: null, label: tool }
  if (order != null) return { tool: null, step_order: order, label: `step ${order}` }
  return { tool: null, step_order: null, label: '来源未知' }
}

function resolve_write_state(file: TaskChangeOverviewFile): FileWriteState {
  if (file.evidence === 'snapshot') return 'written'
  const status = String(file.status ?? '').toLowerCase()
  if (FAILED_STEP_STATUS.has(status)) return 'failed'
  return 'unconfirmed'
}

function build_row(
  file: TaskChangeOverviewFile,
  steps: WorkbenchStep[],
  checkpoint_partial: boolean
): FileReviewRow {
  const write_state = resolve_write_state(file)
  const source = resolve_source(file, steps)
  const diff_text = String(file.diff ?? '')
  const binary = Boolean(file.binary)
  const has_diff = file.evidence === 'snapshot' && !binary && diff_text.trim().length > 0
  const notes: string[] = []
  if (checkpoint_partial && file.evidence === 'snapshot') notes.push('快照仅部分完整')
  if (file.diff_truncated) notes.push('差异已截断')
  if (binary) notes.push('二进制文件不提供文本差异')
  if (file.evidence === 'step' && file.status) notes.push(`步骤状态：${file.status}`)
  return {
    key: `change-${file.path}`,
    path: file.path,
    change_type: file.change_type,
    badge: BADGE[file.change_type],
    additions: file.additions,
    deletions: file.deletions,
    additions_label: file.additions == null ? '' : `+${Math.max(0, file.additions)}`,
    deletions_label: file.deletions == null ? '' : `-${Math.max(0, file.deletions)}`,
    write_state,
    write_state_label: FILE_WRITE_STATE_LABELS[write_state],
    source_tool: source.tool,
    source_step_order: source.step_order,
    source_label: source.label,
    can_diff: has_diff,
    diff_text: has_diff ? diff_text : null,
    binary,
    can_open_file: Boolean(file.path),
    can_open_dir: Boolean(file.path),
    can_view_source: source.step_order != null,
    note: notes.join(' · ')
  }
}

export function build_file_change_review(input: BuildFileReviewInput): FileChangeReviewView {
  const err = String(input.error ?? '').trim()
  if (input.loading) {
    return { state: 'loading', rows: [], total: 0, source_note: '', error_text: '' }
  }
  if (err) {
    return { state: 'error', rows: [], total: 0, source_note: '', error_text: err }
  }
  const overview = input.overview
  if (!overview || !overview.available) {
    return { state: 'ready', rows: [], total: 0, source_note: '', error_text: '' }
  }

  const steps = input.steps ?? []
  const partial = overview.checkpoint_status === 'partial'
  const rows = overview.files
    .filter((file) => file && String(file.path ?? '').trim())
    .map((file) => build_row(file, steps, partial))

  rows.sort((a, b) => {
    const order_diff = CHANGE_ORDER[a.change_type] - CHANGE_ORDER[b.change_type]
    if (order_diff !== 0) return order_diff
    // 同组内：失败项优先于无法确认，保持稳定路径序
    if (a.change_type === 'touched') {
      const rank = (state: FileWriteState) => (state === 'failed' ? 0 : 1)
      const rank_diff = rank(a.write_state) - rank(b.write_state)
      if (rank_diff !== 0) return rank_diff
    }
    return a.path.localeCompare(b.path)
  })

  const notes: string[] = []
  if (overview.source === 'steps' || overview.files_evidence === 'step') {
    notes.push('未启用工作区快照：以下仅记录触碰文件，无法确认实际写入')
  }
  if (partial) notes.push('部分快照，可能不完整')
  if (overview.detail_error) notes.push('文件明细读取失败，仅显示可确认的信息')
  if (overview.truncated) notes.push('文件列表已截断')

  return {
    state: 'ready',
    rows,
    total: rows.length,
    source_note: notes.join(' · '),
    error_text: ''
  }
}
