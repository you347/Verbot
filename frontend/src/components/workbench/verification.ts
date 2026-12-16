/**
 * 本文件用途：R-11F 写后校验（verification_result）证据的**只读短投影**（纯函数，可单测）。
 *
 * 数据源（二者都是既有字段，不新增契约）：
 *   1. canonical 事件 ``verification_result.payload``：
 *      step_order / status / reason / blocks_completion / evidence（R-11P 字段口径）；
 *   2. ``TaskStep.verification``（additive 可选详情字段；旧后端缺失时回退到事件）。
 *
 * 展示口径（短证据）：
 *   - path / size（人类可读）/ hash（只取前 12 位）/ probe_at / format / exit_code / 表数；
 *   - 只挑已知键，正文/密钥/嵌套对象一律丢弃（事件侧已脱敏，这里再做一层防御）；
 *   - 状态缺失 → 返回 null（组件整块不渲染，不伪造「已校验」）；
 *   - 状态存在但证据缺失 → 保留状态/原因，refs 为空（组件显示「无证据明细」优雅降级）。
 */
import type { EventItem } from '@/api/events'
import type { TaskStepVerification, TaskVerificationEvidence } from '@/api/task'

/** 展示色调：与既有状态色令牌一一对应（失败=error / 未验证=waiting / 通过=done） */
export type VerificationTone = 'verified' | 'failed' | 'unverified' | 'skipped' | 'neutral'

/** 一条短证据（label 已中文化，value 已截断，不含正文） */
export interface VerificationRef {
  label: string
  value: string
}

/** 组件直接渲染的校验视图 */
export interface VerificationView {
  status: string
  label: string
  tone: VerificationTone
  reason: string
  /** true=阻断完成；false=不阻断；null=旧事件未提供 */
  blocks_completion: boolean | null
  refs: VerificationRef[]
  has_evidence: boolean
}

const STATUS_LABELS: Record<string, string> = {
  verified: '通过',
  failed: '失败',
  unverified: '未验证',
  // 2026-12-16（P1-4）：用户拒绝/审批超时/策略拒绝导致的「确定未执行」，
  // 不是失败；用等待色展示，避免被读成任务错误。
  blocked: '已拒绝（未执行）',
  skipped: '跳过'
}

const STATUS_TONES: Record<string, VerificationTone> = {
  verified: 'verified',
  failed: 'failed',
  unverified: 'unverified',
  blocked: 'unverified',
  skipped: 'skipped'
}

/** 原因上限（服务端已 ≤300；前端再兜一层，避免旧数据撑爆卡片） */
const MAX_REASON = 300
/** hash 只展示前 12 位（完整 hash 不上屏） */
const HASH_PREFIX = 12

function text_of(value: unknown): string {
  if (value == null) return ''
  if (typeof value === 'string') return value.trim()
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return ''
}

function number_of(value: unknown): number | null {
  if (value == null || value === '') return null
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

function clip(text: string, limit: number): string {
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text
}

/** 字节数 → 短读数（B / KB / MB；非法/负数返回空串） */
export function format_evidence_size(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return ''
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${Math.round(bytes)} B`
}

/**
 * 把事件 payload / 详情字段归一化为可展示的校验对象。
 *
 * 只保留：status / reason / blocks_completion / evidence 白名单短字段；
 * 状态为空（null/空串/非对象）→ null，调用方据此不渲染。
 */
export function normalize_verification(raw: unknown): TaskStepVerification | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null
  const record = raw as Record<string, unknown>
  const status = text_of(record.status)
  if (!status) return null

  const result: TaskStepVerification = { status }

  const reason = text_of(record.reason)
  if (reason) result.reason = reason

  if (typeof record.blocks_completion === 'boolean') {
    result.blocks_completion = record.blocks_completion
  }

  const evidence_raw = record.evidence
  if (evidence_raw && typeof evidence_raw === 'object' && !Array.isArray(evidence_raw)) {
    const source = evidence_raw as Record<string, unknown>
    const evidence: TaskVerificationEvidence = {}
    const path = text_of(source.path)
    if (path) evidence.path = path
    const size = number_of(source.size)
    if (size != null && size >= 0) evidence.size = size
    const hash = text_of(source.hash)
    if (hash) evidence.hash = hash
    const probe_at = text_of(source.probe_at)
    if (probe_at) evidence.probe_at = probe_at
    const format = text_of(source.format)
    if (format) evidence.format = format
    const exit_code = number_of(source.exit_code)
    if (exit_code != null) evidence.exit_code = exit_code
    const table_count = number_of(source.table_count)
    if (table_count != null) evidence.table_count = table_count
    const sheet_count = number_of(source.sheet_count)
    if (sheet_count != null) evidence.sheet_count = sheet_count
    const paragraph_count = number_of(source.paragraph_count)
    if (paragraph_count != null) evidence.paragraph_count = paragraph_count
    if (Object.keys(evidence).length) result.evidence = evidence
  }

  return result
}

/** 证据 → 短 refs（顺序固定：path/size/hash/probe_at/format/exit_code/表数…） */
export function evidence_refs(
  evidence: TaskVerificationEvidence | null | undefined
): VerificationRef[] {
  if (!evidence) return []
  const refs: VerificationRef[] = []

  const path = text_of(evidence.path)
  if (path) refs.push({ label: 'path', value: path })

  const size = format_evidence_size(number_of(evidence.size))
  if (size) refs.push({ label: 'size', value: size })

  const hash = text_of(evidence.hash)
  if (hash) refs.push({ label: 'hash', value: hash.slice(0, HASH_PREFIX) })

  const probe_at = text_of(evidence.probe_at)
  if (probe_at) refs.push({ label: 'probe_at', value: probe_at })

  const format = text_of(evidence.format)
  if (format) refs.push({ label: 'format', value: format })

  const exit_code = number_of(evidence.exit_code)
  if (exit_code != null) refs.push({ label: 'exit_code', value: String(exit_code) })

  const table_count = number_of(evidence.table_count)
  if (table_count != null) refs.push({ label: '表数', value: String(table_count) })

  const sheet_count = number_of(evidence.sheet_count)
  if (sheet_count != null) refs.push({ label: '工作表', value: String(sheet_count) })

  const paragraph_count = number_of(evidence.paragraph_count)
  if (paragraph_count != null) refs.push({ label: '段落', value: String(paragraph_count) })

  return refs
}

/** 校验对象 → 组件视图；无状态返回 null（整块不渲染；入参容忍事件 payload 原样对象） */
export function verification_view(raw: unknown): VerificationView | null {
  const normalized = normalize_verification(raw)
  if (!normalized) return null
  const status = normalized.status
  const refs = evidence_refs(normalized.evidence)
  return {
    status,
    label: STATUS_LABELS[status] ?? status,
    tone: STATUS_TONES[status] ?? 'neutral',
    reason: clip(text_of(normalized.reason), MAX_REASON),
    blocks_completion:
      typeof normalized.blocks_completion === 'boolean' ? normalized.blocks_completion : null,
    refs,
    has_evidence: refs.length > 0
  }
}

function as_record(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null
  return value as Record<string, unknown>
}

function payload_object(event: EventItem | null | undefined): Record<string, unknown> | null {
  if (!event) return null
  const payload = event.payload
  if (typeof payload === 'string') {
    try {
      return as_record(JSON.parse(payload) as unknown)
    } catch {
      return null
    }
  }
  return as_record(payload)
}

/** 单条事件 → 校验对象（非 verification_result / payload 异常 → null） */
export function verification_from_event(
  event: EventItem | null | undefined
): TaskStepVerification | null {
  if (!event || event.type !== 'verification_result') return null
  return normalize_verification(payload_object(event))
}

/**
 * 事件流 → ``step_order → 校验对象`` 索引。
 *
 * 同一 step 多次校验时后者覆盖前者（事件按流顺序；展示取最新一次）。
 * 步骤序号缺失的事件丢弃（无法定位到工具卡，宁可不展示也不错配）。
 */
export function verification_index_from_events(
  events: readonly EventItem[] | null | undefined
): Map<number, TaskStepVerification> {
  const index = new Map<number, TaskStepVerification>()
  for (const event of events ?? []) {
    if (!event || event.type !== 'verification_result') continue
    const payload = payload_object(event)
    if (!payload) continue
    const order = number_of(payload.step_order)
    if (order == null) continue
    const normalized = normalize_verification(payload)
    if (normalized) index.set(Math.trunc(order), normalized)
  }
  return index
}