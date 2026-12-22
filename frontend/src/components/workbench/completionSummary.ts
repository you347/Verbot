/**
 * 本文件用途：P1-A 任务完成摘要的纯派生模型（不取数、不 import .vue，可单测）。
 *
 * 数据真实性铁律：
 *   - 完成状态只取 TaskDetail.status（绝不由工具成功/步骤完成推断任务成功）；
 *   - 用时只取真实 started_at/created_at → completed_at；
 *   - 完成内容只取 result_summary / error_message（原文），文件/变更/验证统计全部来自结构化数据；
 *   - 验证结果只来自真实 command 工具步骤（status + 命令原文）、verification_result 事件 /
 *     TaskStep.verification；缺少记录时明确显示「未验证」，绝不显示「通过」；
 *   - 文件变更只来自 change evidence：snapshot 用 checkpoint 真实计数；steps 降级只写
 *     「仅记录触碰 N 个文件（无法确认写入结果）」，不把触碰当已修改。
 */
import type { OutputItem } from '@/api/resource'
import type { TaskStepVerification } from '@/api/task'
import type { TaskChangeOverview } from '@/react/chat/changeMapping'
import { format_evidence_size, verification_view } from './verification'
import { build_file_change_review, type FileChangeReviewView } from './fileChangeReview'
import type { WorkbenchStep, WorkbenchTaskCard, WorkbenchTaskHeader } from './types'

export type CompletionOutcome = 'done' | 'failed' | 'cancelled'

export type CompletionVerificationTone = 'verified' | 'failed' | 'unverified' | 'skipped'

export interface CompletionVerificationItem {
  key: string
  group: 'command' | 'verification' | 'missing'
  label: string
  result: string
  tone: CompletionVerificationTone
  detail?: string
}

export interface CompletionArtifactView {
  key: string
  name: string
  file_type: string
  size_label: string
  path: string
  item: OutputItem
}

export interface CompletionChangeLine {
  key: 'added' | 'modified' | 'deleted'
  label: string
}

export interface CompletionChangesView {
  state: 'loading' | 'ready' | 'error'
  source: TaskChangeOverview['source'] | null
  lines: CompletionChangeLine[]
  notes: string[]
  tone: 'neutral' | 'warning' | 'error'
  text_fallback: string
  has_changes: boolean
}

export interface TaskCompletionSummaryView {
  outcome: CompletionOutcome
  title: string
  icon: 'check' | 'x' | 'minus'
  duration_label: string
  narrative_label: string
  narrative: string
  narrative_fallback: boolean
  outputs: CompletionArtifactView[]
  output_count: number
  outputs_state: 'ready' | 'error'
  outputs_error: string
  changes: CompletionChangesView
  /** P1-B 文件变更审查行（只读；无证据时 rows 为空） */
  file_review: FileChangeReviewView
  verifications: CompletionVerificationItem[]
  can_view_changes: boolean
  can_view_process: boolean
}

export interface BuildCompletionInput {
  task: WorkbenchTaskHeader
  task_card?: WorkbenchTaskCard | null
  steps?: WorkbenchStep[]
  verification_by_step?: Map<number, TaskStepVerification>
  outputs?: OutputItem[]
  outputs_error?: string
  changes?: TaskChangeOverview | null
  changes_loading?: boolean
  changes_error?: string
}

const TERMINAL_DONE = new Set(['done', 'completed'])
const TERMINAL_FAILED = new Set(['error', 'failed'])
const TERMINAL_CANCELLED = new Set(['cancelled', 'canceled'])

/** 命令类步骤（与 executionTree COMMAND_TOOLS 同口径；避免跨模块循环依赖这里重复声明） */
const COMMAND_TOOLS = new Set(['shell_exec', 'code_exec'])

const COMMAND_FAILED = new Set(['failed', 'error', 'rejected', 'denied', 'timeout'])
const COMMAND_DONE = new Set(['done', 'completed'])

const TYPE_CHECK_RE =
  /type-?check|typecheck|vue-tsc|\btsc\b|\bmypy\b|\bpyright\b/i
const BUILD_RE =
  /\bnpm\s+run\s+build\b|\bpnpm\s+(?:run\s+)?build\b|\byarn\s+(?:run\s+)?build\b|\bvite\s+build\b|\bmvn\b[^\n;&|]*\b(?:package|compile)\b|\bcargo\s+build\b|\bgo\s+build\b|\bdotnet\s+build\b|\bgradle\b[^\n;&|]*\bbuild\b/i
const TEST_RE =
  /\bvitest\b|\bpytest\b|\bjest\b|\bplaywright\b|\bcypress\b|\bnpm\s+test\b|\bpnpm\s+test\b|\byarn\s+test\b|\bgo\s+test\b|\bcargo\s+test\b|\bmvn\b[^\n;&|]*\btest\b/i

type CheckCategory = 'typecheck' | 'build' | 'test'

const CHECK_LABELS: Record<CheckCategory, string> = {
  typecheck: '类型检查',
  build: '构建',
  test: '测试'
}

const CHANGE_REASON_LABELS: Record<string, string> = {
  snapshot_disabled: '工作区快照未启用',
  no_checkpoint: '尚未生成可用快照',
  no_write_steps: '没有写工具记录'
}

function compact(text: string, limit = 96): string {
  const flat = String(text ?? '').replace(/\s+/g, ' ').trim()
  return flat.length > limit ? `${flat.slice(0, limit - 1)}…` : flat
}

/** 秒数 → 中文时长（与路线图「用时 2 分 14 秒」同风格） */
export function format_duration_seconds(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return ''
  const total = Math.round(seconds)
  if (total < 1) return '不到 1 秒'
  if (total < 60) return `${total} 秒`
  const minutes = Math.floor(total / 60)
  const secs = total % 60
  if (minutes < 60) return secs > 0 ? `${minutes} 分 ${secs} 秒` : `${minutes} 分钟`
  const hours = Math.floor(minutes / 60)
  const mins = minutes % 60
  return mins > 0 ? `${hours} 小时 ${mins} 分` : `${hours} 小时`
}

/** 起止 ISO 时间 → 中文时长（缺失/非法返回空串） */
export function format_duration_between(
  start: string | null | undefined,
  end: string | null | undefined
): string {
  if (!start || !end) return ''
  const start_ms = Date.parse(start)
  const end_ms = Date.parse(end)
  if (!Number.isFinite(start_ms) || !Number.isFinite(end_ms)) return ''
  if (end_ms < start_ms) return ''
  return format_duration_seconds((end_ms - start_ms) / 1000)
}

function resolve_outcome(status: string): CompletionOutcome | null {
  const key = String(status ?? '').toLowerCase()
  if (TERMINAL_DONE.has(key)) return 'done'
  if (TERMINAL_CANCELLED.has(key)) return 'cancelled'
  if (TERMINAL_FAILED.has(key)) return 'failed'
  return null
}

function basename(path: string): string {
  const text = String(path ?? '').trim()
  if (!text) return ''
  const parts = text.split(/[\\/]/).filter(Boolean)
  return parts[parts.length - 1] ?? text
}

function build_outputs(
  task_id: number,
  outputs: OutputItem[],
  outputs_error: string
): {
  artifacts: CompletionArtifactView[]
  state: 'ready' | 'error'
  error: string
  count: number
} {
  const error = String(outputs_error ?? '').trim()
  if (error) return { artifacts: [], state: 'error', error, count: 0 }
  const filtered = (outputs ?? []).filter(
    (o) => o && !o.is_deleted && (o.task_id == null || o.task_id === task_id)
  )
  const artifacts: CompletionArtifactView[] = filtered.map((o) => ({
    key: `output-${o.id}`,
    name: String(o.file_name ?? '').trim() || basename(o.file_path || '') || `产出 #${o.id}`,
    file_type: String(o.file_type ?? '').trim(),
    size_label: format_evidence_size(o.file_size ?? null),
    path: String(o.file_path ?? ''),
    item: o
  }))
  return { artifacts, state: 'ready', error: '', count: artifacts.length }
}

function reason_label(code: string | null | undefined): string {
  return code ? CHANGE_REASON_LABELS[code] ?? '' : ''
}

function build_changes_view(
  changes: TaskChangeOverview | null | undefined,
  loading: boolean,
  error: string
): CompletionChangesView {
  const err = String(error ?? '').trim()
  if (loading) {
    return {
      state: 'loading',
      source: null,
      lines: [],
      notes: [],
      tone: 'neutral',
      text_fallback: '读取文件变更中…',
      has_changes: false
    }
  }
  if (err) {
    return {
      state: 'error',
      source: null,
      lines: [],
      notes: [],
      tone: 'error',
      text_fallback: `文件变更证据暂不可用：${err}`,
      has_changes: false
    }
  }
  if (!changes) {
    return {
      state: 'ready',
      source: null,
      lines: [],
      notes: [],
      tone: 'neutral',
      text_fallback: '未检测到文件变更',
      has_changes: false
    }
  }

  const notes: string[] = []
  if (changes.detail_error) notes.push('文件明细读取失败，仅显示可确认的统计')
  if (changes.checkpoint_status === 'partial') notes.push('快照仅部分完整，变更统计可能不完整')
  if (changes.truncated) notes.push('变更文件列表已截断')

  if (changes.source === 'snapshot' && changes.counts) {
    const lines: CompletionChangeLine[] = []
    if (changes.counts.deleted > 0) {
      lines.push({ key: 'deleted', label: `删除 ${changes.counts.deleted} 个文件` })
    }
    if (changes.counts.modified > 0) {
      lines.push({ key: 'modified', label: `修改 ${changes.counts.modified} 个文件` })
    }
    if (changes.counts.added > 0) {
      lines.push({ key: 'added', label: `新增 ${changes.counts.added} 个文件` })
    }
    const has_changes = lines.length > 0
    return {
      state: 'ready',
      source: 'snapshot',
      lines,
      notes,
      tone: notes.length ? 'warning' : 'neutral',
      text_fallback: has_changes ? '' : '未检测到文件变更',
      has_changes
    }
  }

  if (changes.source === 'steps' || changes.files_evidence === 'step') {
    const count = changes.total || changes.files.length
    if (count > 0) {
      const reason = reason_label(changes.reason_code) || '未启用工作区快照'
      return {
        state: 'ready',
        source: 'steps',
        lines: [],
        notes,
        tone: 'warning',
        text_fallback: `仅记录触碰 ${count} 个文件（${reason}，无法确认实际写入结果）`,
        has_changes: true
      }
    }
  }

  if (!changes.available) {
    const reason = reason_label(changes.reason_code)
    return {
      state: 'ready',
      source: changes.source,
      lines: [],
      notes,
      tone: 'neutral',
      text_fallback: reason ? `未检测到文件变更（${reason}）` : '未检测到文件变更',
      has_changes: false
    }
  }

  if (changes.detail_error) {
    return {
      state: 'ready',
      source: changes.source,
      lines: [],
      notes,
      tone: 'warning',
      text_fallback: '快照文件明细读取失败，无法确认文件变更',
      has_changes: true
    }
  }

  return {
    state: 'ready',
    source: changes.source,
    lines: [],
    notes,
    tone: notes.length ? 'warning' : 'neutral',
    text_fallback: '未检测到文件变更',
    has_changes: false
  }
}

function command_of_step(step: WorkbenchStep): string {
  const params = step.input_params ?? {}
  const raw = params.command ?? params.source ?? ''
  return String(raw ?? '').trim()
}

/** 一条命令按 && / || / ; / 换行拆分后分类（合并命令可同时归入多类） */
export function classify_check_commands(command: string): CheckCategory[] {
  const text = String(command ?? '').trim()
  if (!text) return []
  const segments = text.split(/&&|\|\||;|\n/).map((part) => part.trim()).filter(Boolean)
  const found: CheckCategory[] = []
  for (const segment of segments) {
    if (TYPE_CHECK_RE.test(segment) && !found.includes('typecheck')) found.push('typecheck')
    if (BUILD_RE.test(segment) && !found.includes('build')) found.push('build')
    if (TEST_RE.test(segment) && !found.includes('test')) found.push('test')
  }
  return found
}

function command_tone(status: string): CompletionVerificationTone {
  const key = String(status ?? '').toLowerCase()
  if (COMMAND_FAILED.has(key)) return 'failed'
  if (COMMAND_DONE.has(key)) return 'verified'
  if (key === 'skipped') return 'skipped'
  return 'unverified'
}

function command_result_text(tone: CompletionVerificationTone): string {
  if (tone === 'verified') return '通过'
  if (tone === 'failed') return '失败'
  if (tone === 'skipped') return '跳过'
  return '未验证'
}

interface CommandEvidence {
  category: CheckCategory
  tone: CompletionVerificationTone
  step_order: number
  command: string
}

/** 只统计真实 command 工具步骤（shell_exec / code_exec）且命令匹配检查类的记录 */
function collect_command_evidence(steps: WorkbenchStep[]): Map<CheckCategory, CommandEvidence> {
  const latest = new Map<CheckCategory, CommandEvidence>()
  for (const step of steps ?? []) {
    const tool = String(step.tool_used ?? '').toLowerCase()
    if (!COMMAND_TOOLS.has(tool)) continue
    const command = command_of_step(step)
    if (!command) continue
    const tone = command_tone(step.status)
    const order = Number(step.step_order) || 0
    for (const category of classify_check_commands(command)) {
      const current = latest.get(category)
      if (!current || order >= current.step_order) {
        latest.set(category, { category, tone, step_order: order, command })
      }
    }
  }
  return latest
}

function build_write_verification_item(
  steps: WorkbenchStep[],
  verification_by_step: Map<number, TaskStepVerification>
): { item: CompletionVerificationItem | null; count: number } {
  const entries: {
    order: number
    view: NonNullable<ReturnType<typeof verification_view>>
    tool: string
    reason: string
    path: string
  }[] = []
  for (const [order, raw] of verification_by_step ?? []) {
    const view = verification_view(raw)
    if (!view) continue
    const step = (steps ?? []).find((s) => s.step_order === order)
    entries.push({
      order,
      view,
      tool: step?.tool_used || `step ${order}`,
      reason: String(raw.reason ?? ''),
      path: String(raw.evidence?.path ?? '').trim().replace(/\\/g, '/').toLowerCase()
    })
  }
  if (!entries.length) return { item: null, count: 0 }
  entries.sort((a, b) => a.order - b.order)

  // 与后端 supersede_retried_failures 同口径：工具自报失败的中间记录，若后续同工具成功
  // 或同路径被其它写工具核验通过，则视为已修复（不阻断完成，摘要注明已修复次数）。
  const superseded = new Set<number>()
  entries.forEach((entry, index) => {
    if (entry.view.tone !== 'failed' || !entry.reason.startsWith('工具自报失败')) return
    const later = entries.slice(index + 1)
    const fixed_by_same_tool = later.some(
      (e) => e.tool === entry.tool && (e.view.tone === 'verified' || e.view.tone === 'skipped')
    )
    const fixed_by_same_path =
      Boolean(entry.path) &&
      later.some((e) => e.tool !== entry.tool && e.view.tone === 'verified' && e.path === entry.path)
    if (fixed_by_same_tool || fixed_by_same_path) superseded.add(entry.order)
  })

  const active = entries.filter((e) => !superseded.has(e.order))
  const verified = active.filter((e) => e.view.tone === 'verified')
  const failed = active.filter((e) => e.view.tone === 'failed')
  const unverified = active.filter((e) => e.view.tone === 'unverified')
  const skipped = active.filter((e) => e.view.tone === 'skipped')

  const tone: CompletionVerificationTone = failed.length
    ? 'failed'
    : unverified.length
      ? 'unverified'
      : verified.length
        ? 'verified'
        : 'skipped'

  const counts = [
    verified.length ? `通过 ${verified.length}` : '',
    failed.length ? `失败 ${failed.length}` : '',
    unverified.length ? `未确认 ${unverified.length}` : '',
    skipped.length ? `跳过 ${skipped.length}` : '',
    superseded.size ? `已修复 ${superseded.size}` : ''
  ]
    .filter(Boolean)
    .join(' · ')

  const first_problem = failed[0] ?? unverified[0]
  const reason = first_problem?.view.reason
    ? `${first_problem.tool}：${compact(first_problem.view.reason, 70)}`
    : ''
  const detail = [counts, reason].filter(Boolean).join(' · ')

  return {
    item: {
      key: 'verify-writeafter',
      group: 'verification',
      label: '写后校验',
      result:
        tone === 'failed'
          ? '失败'
          : tone === 'unverified'
            ? '未确认'
            : tone === 'skipped'
              ? '跳过'
              : '通过',
      tone,
      detail
    },
    count: entries.length
  }
}

function build_verifications(
  steps: WorkbenchStep[],
  verification_by_step: Map<number, TaskStepVerification>,
  changes: CompletionChangesView,
  changes_overview: TaskChangeOverview | null | undefined
): CompletionVerificationItem[] {
  const items: CompletionVerificationItem[] = []
  const commands = collect_command_evidence(steps)

  const order: CheckCategory[] = ['typecheck', 'build', 'test']
  for (const category of order) {
    const evidence = commands.get(category)
    if (evidence) {
      items.push({
        key: `cmd-${category}`,
        group: 'command',
        label: CHECK_LABELS[category],
        result: command_result_text(evidence.tone),
        tone: evidence.tone,
        detail: `${compact(evidence.command)} · step ${evidence.step_order}`
      })
      continue
    }
    if (category === 'test' && (commands.has('typecheck') || commands.has('build'))) {
      items.push({
        key: 'cmd-test-missing',
        group: 'missing',
        label: '测试',
        result: '未验证',
        tone: 'unverified',
        detail: '未发现测试执行记录'
      })
    }
  }

  const write_verification = build_write_verification_item(steps, verification_by_step)
  if (write_verification.item) items.push(write_verification.item)

  const snapshot_has_changes =
    changes_overview?.available === true &&
    changes_overview.source === 'snapshot' &&
    (changes.has_changes || (changes_overview.counts != null && (changes_overview.total > 0 || changes.lines.length > 0)))

  if (snapshot_has_changes && write_verification.count === 0) {
    items.push({
      key: 'verify-writeafter-missing',
      group: 'missing',
      label: '写后校验',
      result: '未验证',
      tone: 'unverified',
      detail: '未发现写后校验记录'
    })
  }

  if (!items.length) {
    items.push({
      key: 'verify-none',
      group: 'missing',
      label: '验证结果',
      result: '未验证',
      tone: 'unverified',
      detail: '本次任务没有构建、测试或写后校验记录'
    })
  }
  return items
}

function narrative_of(
  task: WorkbenchTaskHeader,
  outcome: CompletionOutcome
): { label: string; text: string; fallback: boolean } {
  const result = String(task.result_summary ?? '').trim()
  const error = String(task.error_message ?? '').trim()
  if (outcome === 'failed') {
    if (error) return { label: '失败原因', text: error, fallback: false }
    if (result) return { label: '执行结果', text: result, fallback: false }
    return { label: '失败原因', text: '任务执行失败，未返回错误说明。', fallback: true }
  }
  if (outcome === 'cancelled') {
    if (result) return { label: '执行结果', text: result, fallback: false }
    return { label: '执行结果', text: '任务已取消，未返回结果摘要。', fallback: true }
  }
  if (result) return { label: '完成内容', text: result, fallback: false }
  return { label: '完成内容', text: '任务已完成，未返回文字结论文本。', fallback: true }
}

/**
 * 构建完成摘要展示模型；非终态返回 null（不渲染）。
 */
export function build_task_completion_summary(
  input: BuildCompletionInput
): TaskCompletionSummaryView | null {
  const task = input.task
  if (!task) return null
  const outcome = resolve_outcome(task.status)
  if (!outcome) return null

  const card = input.task_card ?? null
  const start = task.started_at ?? card?.started_at ?? card?.created_at ?? null
  const end = task.completed_at ?? card?.completed_at ?? null
  const duration_label = format_duration_between(start, end)

  const title =
    outcome === 'done'
      ? '任务已完成'
      : outcome === 'cancelled'
        ? '任务已取消'
        : task.budget_exceeded
          ? '任务失败 · 预算已用尽'
          : '任务失败'
  const icon = outcome === 'done' ? 'check' : outcome === 'cancelled' ? 'minus' : 'x'
  const narrative = narrative_of(task, outcome)

  const outputs_block = build_outputs(task.id, input.outputs ?? [], input.outputs_error ?? '')
  const changes = build_changes_view(
    input.changes,
    Boolean(input.changes_loading),
    input.changes_error ?? ''
  )
  const verifications = build_verifications(
    input.steps ?? [],
    input.verification_by_step ?? new Map(),
    changes,
    input.changes
  )
  const file_review = build_file_change_review({
    overview: input.changes,
    steps: input.steps ?? [],
    loading: Boolean(input.changes_loading),
    error: input.changes_error ?? ''
  })

  return {
    outcome,
    title,
    icon,
    duration_label,
    narrative_label: narrative.label,
    narrative: narrative.text,
    narrative_fallback: narrative.fallback,
    outputs: outputs_block.artifacts,
    output_count: outputs_block.count,
    outputs_state: outputs_block.state,
    outputs_error: outputs_block.error,
    changes,
    file_review,
    verifications,
    can_view_changes: changes.state === 'ready' && changes.has_changes,
    can_view_process: (input.steps ?? []).length > 0
  }
}
