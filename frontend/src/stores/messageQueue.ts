/**
 * 本文件用途：SE-7F outbox 消息队列 store —— 纯函数状态机 / CAS / merge + Pinia 薄包装 + IndexedDB 持久。
 * 依据契约：
 *   - SE-7F 卡动作 1：status 机 draft→queued→(steering→injected | sent | recalled→draft | dropped)；
 *     只 queued 可 recall/drop/reorder；steering 可取消回 queued；injected/sent/dropped 终态不可逆；
 *     run fail/cancel → 队列保持 queued（禁自动清/自动重发）。
 *   - SE-0 / ADR D58：steer 走 POST /tasks/{id}/steer（无新 WS 事件），
 *     conversation_message role=user metadata{steered,queueId,atStep} 为 APPLIED 唯一信号。
 *   - SE-2 草稿状态模型：payload 字段名对齐 ComposerDraft（text/attachments/mentions/slashCommand/
 *     workspace/model/mode/permission），cursor/updatedAt 不入 payload；撤回恢复全元数据。
 * 边界：
 *   - 纯函数零 IO、零 Vue 依赖（除末尾 Pinia 包装外），可 vitest 单测；
 *   - 队列事件只改本仓，不 append 任务消息、不重建 timeline、不写 sessionCards；
 *   - 持久层可注入端口（默认真实 IndexedDB；不可用时内存降级），不新增依赖。
 */
import { computed, reactive, ref } from 'vue'
import { defineStore } from 'pinia'
import type { Attachment, CommandMode } from '@/api/task'
import { sanitize_queue_permission, type SafePermissionMode } from '@/utils/permission'

/* ------------------------------ 类型（SE-7F / SE-2 冻结口径） ------------------------------ */

/** 队列项状态机（draft→queued→…） */
export type QueueItemStatus =
  | 'draft'
  | 'queued'
  | 'steering'
  | 'injected'
  | 'sent'
  | 'recalled'
  | 'dropped'

export type QueueMode = CommandMode
export type QueuePermission = 'default' | 'auto' | 'ask'

/** @ 引用（产出/技能）；与 SE-2 MentionRef 同形 */
export interface MentionRef {
  type: 'output' | 'skill'
  id: number
  path?: string | null
  name?: string | null
}

/** 未消费斜杠命令意图快照（SE-2 SlashCmd） */
export interface SlashCmd {
  name: string
  args?: string
}

/** outbox payload = 发送时全元数据快照（字段名与 ComposerDraft 对齐，去 cursor/updatedAt） */
export interface QueuePayload {
  text: string
  attachments: Attachment[]
  mentions: MentionRef[]
  slashCommand?: SlashCmd
  workspace: string
  /** 现状客户端编码 'agent:{id}'（SE-2 §2.2），空串=未选择 */
  model: string
  mode: QueueMode
  /** 旧字段（steer 线格式兼容）：与任务级 PermissionMode 语义不同，不用于新任务权限 */
  permission: QueuePermission
  /**
   * P0 权限语义快照：flush 创建新顶层任务时实际下发的权限。
   * 只允许非危险权限；缺失/danger 在 clone 时一律清洗为 workspace_write。
   */
  permission_mode?: SafePermissionMode
}

/** 队列项：queueId 稳定 id（禁数组 index）；seq 与 injectedAt 分离（steer 乱序取，injectedAt 记实际注入步） */
export interface QueueItem {
  queueId: string
  /** 幂等键（clientMessageId）：同 id 多次入队只保留 1 项 */
  clientMessageId: string
  /** 单调版本（CAS 乐观锁 / 乱序丢弃） */
  version: number
  /** 队列序（1-based，稳定值） */
  seq: number
  payload: QueuePayload
  status: QueueItemStatus
  /** 临界区标记（steering 时后端返回 pending=true）；仅 steering 有意义 */
  pending?: boolean
  /** 实际注入的步骤序号（与 seq 分离；APPLIED 时由 metadata.atStep 写入） */
  injectedAt?: number | null
}

export interface QueueState {
  /** 按 queueId 索引（稳定 id，绝不使用数组下标） */
  items: Map<string, QueueItem>
  /** clientMessageId → queueId（幂等去重索引） */
  byClientId: Map<string, string>
  /** seq 计数器（入队时分配，不随删除回退） */
  nextSeq: number
}

export type QueueEvent =
  | { type: 'ENQUEUE'; item: QueueItem }
  | { type: 'STEER'; queueId: string; version: number }
  | { type: 'STEER_PENDING'; queueId: string; version: number }
  | { type: 'INJECTED'; queueId: string; version: number; atStep: number }
  | { type: 'CANCEL_STEER'; queueId: string; version: number }
  | { type: 'SENT'; queueId: string; version: number }
  | { type: 'RECALL'; queueId: string; version: number }
  | { type: 'DROP'; queueId: string; version: number }
  | { type: 'UNDO_DROP'; queueId: string; version: number }
  | { type: 'PURGE_DROP'; queueId: string }
  | { type: 'RUN_END'; status?: string }
  | { type: 'REORDER'; queueIds: string[] }

export interface CasResult {
  ok: boolean
  /** 可读失败原因（flush vs recall/drop 竞态后到者失败） */
  reason?: string
  /** 失败时返回原 state 引用（===before） */
  state: QueueState
  item?: QueueItem
}

const STATUS_LABELS: Record<QueueItemStatus, string> = {
  draft: '草稿',
  queued: '排队中',
  steering: '插话中',
  injected: '已插话',
  sent: '已发送',
  recalled: '已撤回',
  dropped: '已删除'
}

export function status_label(status: QueueItemStatus | string): string {
  return STATUS_LABELS[status as QueueItemStatus] ?? String(status)
}

/**
 * 状态机转移表（唯一真源）：
 * - 只 queued 可 recall/drop/reorder；
 * - steering 可取消回 queued（CANCEL_STEER）、可标 pending（STEER_PENDING，状态仍 steering）；
 * - injected/sent/recalled/dropped 终态不可逆（UNDO_DROP 是 5s 撤销窗口的显式例外，不进本表）。
 */
export const ALLOWED_TRANSITIONS: Record<QueueItemStatus, readonly QueueItemStatus[]> = {
  draft: ['queued'],
  queued: ['steering', 'sent', 'recalled', 'dropped'],
  steering: ['steering', 'queued', 'injected'],
  injected: [],
  sent: [],
  recalled: [],
  dropped: []
}

const TERMINAL_STATUSES: ReadonlySet<QueueItemStatus> = new Set([
  'injected',
  'sent',
  'recalled',
  'dropped'
])

const VISIBLE_STATUSES: ReadonlySet<QueueItemStatus> = new Set(['queued', 'steering', 'injected'])

export function is_terminal(status: QueueItemStatus): boolean {
  return TERMINAL_STATUSES.has(status)
}

/* ------------------------------ 构造与基础工具 ------------------------------ */

function new_id(prefix: string): string {
  const c = globalThis.crypto
  if (c && typeof c.randomUUID === 'function') return `${prefix}${c.randomUUID()}`
  return `${prefix}${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export function empty_queue_state(): QueueState {
  return { items: new Map(), byClientId: new Map(), nextSeq: 0 }
}

export interface MakeQueueItemOptions {
  clientMessageId?: string
  queueId?: string
  seq?: number
  version?: number
  status?: Extract<QueueItemStatus, 'draft' | 'queued'>
}

/** 队列项构造器（稳定 id；测试可注入确定值） */
export function make_queue_item(payload: QueuePayload, opts: MakeQueueItemOptions = {}): QueueItem {
  const status = opts.status ?? 'queued'
  return {
    queueId: opts.queueId ?? new_id('q-'),
    clientMessageId: opts.clientMessageId ?? new_id('cm-'),
    version: opts.version ?? (status === 'queued' ? 1 : 0),
    seq: opts.seq ?? 0,
    payload: clone_payload(payload),
    status,
    pending: false,
    injectedAt: null
  }
}

function clone_payload(payload: QueuePayload): QueuePayload {
  return {
    text: String(payload.text ?? ''),
    attachments: (payload.attachments ?? []).map((a) => ({ ...a })),
    mentions: (payload.mentions ?? []).map((m) => ({ ...m })),
    slashCommand: payload.slashCommand ? { ...payload.slashCommand } : undefined,
    workspace: String(payload.workspace ?? ''),
    model: String(payload.model ?? ''),
    mode: payload.mode === 'plan' ? 'plan' : 'goal',
    permission:
      payload.permission === 'auto' || payload.permission === 'ask'
        ? payload.permission
        : 'default',
    permission_mode: sanitize_queue_permission(payload.permission_mode)
  }
}

function with_item(state: QueueState, item: QueueItem): QueueState {
  const items = new Map(state.items)
  items.set(item.queueId, item)
  return { items, byClientId: state.byClientId, nextSeq: state.nextSeq }
}

function remove_item(state: QueueState, queueId: string): QueueState {
  const item = state.items.get(queueId)
  if (!item) return state
  const items = new Map(state.items)
  items.delete(queueId)
  const byClientId = new Map(state.byClientId)
  if (byClientId.get(item.clientMessageId) === queueId) byClientId.delete(item.clientMessageId)
  return { items, byClientId, nextSeq: state.nextSeq }
}

function transition_to(item: QueueItem, next: QueueItemStatus, version: number, atStep?: number): QueueItem {
  const next_item: QueueItem = {
    ...item,
    version,
    status: next,
    pending: false
  }
  if (next === 'steering' && item.status === 'steering') {
    next_item.pending = true
  }
  if (next === 'injected') {
    next_item.injectedAt = atStep ?? item.injectedAt ?? null
  }
  return next_item
}

/* ------------------------------ 纯函数：reduceQueueEvent ------------------------------ */

/**
 * 纯函数：队列事件 → 新状态。
 * - version 乱序丢弃：event.version <= item.version 直接返回原引用；
 * - clientMessageId 去重：同 id（即便 queueId 不同）×N → 只保留 1 项；
 * - 非法状态转移丢弃（返回原引用），终态不可逆；
 * - RUN_END 只把 steering 降级回 queued，queued 原样保留（run fail 不清队列）。
 */
export function reduceQueueEvent(state: QueueState, event: QueueEvent): QueueState {
  switch (event.type) {
    case 'ENQUEUE': {
      if (state.byClientId.has(event.item.clientMessageId)) return state
      if (state.items.has(event.item.queueId)) return state
      const items = new Map(state.items)
      items.set(event.item.queueId, { ...event.item, payload: clone_payload(event.item.payload) })
      const byClientId = new Map(state.byClientId)
      byClientId.set(event.item.clientMessageId, event.item.queueId)
      return {
        items,
        byClientId,
        nextSeq: Math.max(state.nextSeq, Number(event.item.seq) || 0)
      }
    }

    case 'RUN_END': {
      let items: Map<string, QueueItem> | null = null
      for (const [id, item] of state.items) {
        if (item.status !== 'steering') continue
        if (!items) items = new Map(state.items)
        items.set(id, {
          ...item,
          status: 'queued',
          pending: false,
          version: item.version + 1
        })
      }
      return items ? { items, byClientId: state.byClientId, nextSeq: state.nextSeq } : state
    }

    case 'REORDER':
      return reorderQueue(state, event.queueIds)

    case 'PURGE_DROP': {
      const item = state.items.get(event.queueId)
      if (!item || item.status !== 'dropped') return state
      return remove_item(state, event.queueId)
    }

    default: {
      const item = state.items.get(event.queueId)
      if (!item) return state
      if (!Number.isFinite(event.version) || event.version <= item.version) return state
      const next = event_next_status(event)
      if (!next) return state
      if (!ALLOWED_TRANSITIONS[item.status].includes(next)) return state
      const updated = transition_to(
        item,
        next,
        event.version,
        event.type === 'INJECTED' ? event.atStep : undefined
      )
      return with_item(state, updated)
    }
  }
}

function event_next_status(event: QueueEvent): QueueItemStatus | null {
  switch (event.type) {
    case 'STEER':
      return 'steering'
    case 'STEER_PENDING':
      return 'steering'
    case 'INJECTED':
      return 'injected'
    case 'CANCEL_STEER':
      return 'queued'
    case 'SENT':
      return 'sent'
    case 'RECALL':
      return 'recalled'
    case 'DROP':
      return 'dropped'
    case 'UNDO_DROP':
      return 'queued'
    default:
      return null
  }
}

/* ------------------------------ 纯函数：CAS 乐观锁 ------------------------------ */

/**
 * compareAndSet：flush（→sent）与 recall/drop（→recalled/dropped）竞态时，后到者因
 * expectedVersion 过期而失败，并返回可读 reason；成功才返回新 state（version+1）。
 */
export function compareAndSet(
  state: QueueState,
  queueId: string,
  expectedVersion: number,
  nextStatus: QueueItemStatus,
  atStep?: number
): CasResult {
  const item = state.items.get(queueId)
  if (!item) {
    return { ok: false, reason: `队列项不存在（可能已被删除）：${queueId}`, state }
  }
  if (item.version !== expectedVersion) {
    return {
      ok: false,
      reason: `版本冲突：期望 v${expectedVersion}，当前 v${item.version}（已被「${status_label(
        item.status
      )}」抢先）`,
      state
    }
  }
  if (!ALLOWED_TRANSITIONS[item.status].includes(nextStatus)) {
    return {
      ok: false,
      reason: `不允许从「${status_label(item.status)}」变为「${status_label(nextStatus)}」`,
      state
    }
  }
  const updated = transition_to(item, nextStatus, item.version + 1, atStep)
  return { ok: true, state: with_item(state, updated), item: updated }
}

/* ------------------------------ 纯函数：拖拽重排 / flush 计划 ------------------------------ */

/**
 * 重排：只对 queued 项生效；queued 项沿用彼此原有的 seq 槽位重新分配（稳定值），
 * steering/injected 等非 queued 项 seq 不动（steer 乱序取，不参与队列序）。
 * 返回原引用表示无变化。
 */
export function reorderQueue(state: QueueState, orderedQueueIds: readonly string[]): QueueState {
  const queued = [...state.items.values()]
    .filter((i) => i.status === 'queued')
    .sort((a, b) => a.seq - b.seq)
  if (queued.length < 2) return state

  const by_id = new Map(queued.map((i) => [i.queueId, i]))
  const desired: QueueItem[] = []
  const seen = new Set<string>()
  for (const id of orderedQueueIds) {
    const item = by_id.get(id)
    if (!item || seen.has(id)) continue
    desired.push(item)
    seen.add(id)
  }
  for (const item of queued) {
    if (!seen.has(item.queueId)) desired.push(item)
  }
  const slots = queued.map((i) => i.seq).sort((a, b) => a - b)
  const next_by_id = new Map<string, QueueItem>()
  desired.forEach((item, index) => {
    next_by_id.set(item.queueId, { ...item, seq: slots[index] })
  })
  let changed = false
  for (const item of queued) {
    const next = next_by_id.get(item.queueId)
    if (next && next.seq !== item.seq) {
      changed = true
      break
    }
  }
  if (!changed) return state
  const items = new Map(state.items)
  for (const [id, item] of next_by_id) {
    if (items.get(id)?.seq !== item.seq) items.set(id, item)
  }
  return { items, byClientId: state.byClientId, nextSeq: state.nextSeq }
}

/**
 * flush 计划：拖拽期间（reordering=true）暂停 flush（返回空数组）；
 * release 后按新 seq 升序给出 queued 项。run fail 不清队列 → 计划仍可重试。
 */
export function flushPlan(state: QueueState, reordering = false): QueueItem[] {
  if (reordering) return []
  return [...state.items.values()]
    .filter((i) => i.status === 'queued')
    .sort((a, b) => a.seq - b.seq)
}

/* ------------------------------ 纯函数：run 结束 / 删除撤销 ------------------------------ */

/** run 结束（done/error/cancelled/failed 均同）：steering → queued；queued 原样保留，绝不自动清空 */
export function degradeSteeringOnRunEnd(state: QueueState): { state: QueueState; degraded: number } {
  let degraded = 0
  let items: Map<string, QueueItem> | null = null
  for (const [id, item] of state.items) {
    if (item.status !== 'steering') continue
    if (!items) items = new Map(state.items)
    items.set(id, { ...item, status: 'queued', pending: false, version: item.version + 1 })
    degraded += 1
  }
  return {
    state: items ? { items, byClientId: state.byClientId, nextSeq: state.nextSeq } : state,
    degraded
  }
}

/** 5s 撤销窗口内恢复 dropped 项（原 seq / 原 queueId / clientMessageId 不变；version+1 视为新代） */
export function undoDropped(state: QueueState, queueId: string): CasResult {
  const item = state.items.get(queueId)
  if (!item) return { ok: false, reason: '撤销失败：已超过 5 秒或条目已清理', state }
  if (item.status !== 'dropped') {
    return { ok: false, reason: `撤销失败：当前状态为「${status_label(item.status)}」`, state }
  }
  const updated: QueueItem = { ...item, status: 'queued', pending: false, version: item.version + 1 }
  return { ok: true, state: with_item(state, updated), item: updated }
}

/** 5s 到期后彻底移除 dropped 项（此后 undoDropped 必然失败） */
export function purgeDropped(state: QueueState, queueId: string): QueueState {
  const item = state.items.get(queueId)
  if (!item || item.status !== 'dropped') return state
  return remove_item(state, queueId)
}

/* ------------------------------ 纯函数：steer 受理结果 / APPLIED 感知 ------------------------------ */

export interface SteerResponseLike {
  accepted: boolean
  pending?: boolean
  reason?: string
  atStep?: number | null
}

export type SteerApplyStatus = 'rejected' | 'pending' | 'applied' | 'awaiting'

export interface ApplySteerResult {
  state: QueueState
  status: SteerApplyStatus
  reason?: string
}

/**
 * 纯函数：POST /steer 响应 → 队列态。
 * - accepted=false（超限/非运行态/后端拒绝）→ steering 回 queued（内容不丢，可重试/改发送），reason 上浮；
 * - accepted=true & pending=true → steering（pending 标记），UI「将在当前步骤后生效」，不标 APPLIED；
 * - accepted=true & atStep 有值 → 立即 injected（不入 pending）；
 * - accepted=true 但无 atStep → 保持 steering 等 conversation_message metadata（APPLIED 唯一信号）。
 */
export function applySteerResponse(
  state: QueueState,
  queueId: string,
  response: SteerResponseLike
): ApplySteerResult {
  const item = state.items.get(queueId)
  if (!item) {
    return { state, status: 'rejected', reason: '队列项不存在' }
  }
  if (!response.accepted) {
    const reason = response.reason || '插话未被受理'
    if (item.status === 'steering') {
      const reverted = compareAndSet(state, queueId, item.version, 'queued')
      return { state: reverted.state, status: 'rejected', reason }
    }
    return { state, status: 'rejected', reason }
  }
  if (response.pending) {
    if (item.status !== 'steering') return { state, status: 'awaiting' }
    const pending_item: QueueItem = { ...item, pending: true, version: item.version + 1 }
    return { state: with_item(state, pending_item), status: 'pending' }
  }
  if (response.atStep != null) {
    if (item.status !== 'steering') return { state, status: 'awaiting' }
    const applied = compareAndSet(state, queueId, item.version, 'injected', response.atStep)
    return applied.ok
      ? { state: applied.state, status: 'applied' }
      : { state, status: 'awaiting', reason: applied.reason }
  }
  return { state, status: 'awaiting' }
}

/** conversation_message（role=user）metadata 的 steered 子集（events.md §5.3 / D58）
 *  WS 实时用 camelCase（queueId/atStep）；HTTP 历史回放（java-api ConversationMetadata）用
 *  snake_case（queue_id/at_step）。两者都接受，统一由 normalize_steered_metadata 归一。
 */
export interface SteeredMetadata {
  steered?: boolean
  queueId?: string
  atStep?: number
  queue_id?: string
  at_step?: number
  role?: string
}

export function normalize_steered_metadata(meta: unknown): (SteeredMetadata & { queueId: string }) | null {
  if (!meta || typeof meta !== 'object') return null
  const m = meta as SteeredMetadata
  if (m.steered !== true) return null
  if (m.role != null && m.role !== 'user') return null
  const queue_id =
    typeof m.queueId === 'string' && m.queueId
      ? m.queueId
      : typeof m.queue_id === 'string' && m.queue_id
        ? m.queue_id
        : ''
  if (!queue_id) return null
  const at_step = typeof m.atStep === 'number' ? m.atStep : typeof m.at_step === 'number' ? m.at_step : undefined
  return { steered: true, queueId: queue_id, atStep: at_step }
}

export function is_steered_metadata(meta: unknown): meta is SteeredMetadata & { queueId: string } {
  return normalize_steered_metadata(meta) !== null
}

/**
 * APPLIED 感知：后端 append 的 steered user message 是唯一生效信号。
 * 即便 run 结束已把 steering 降级为 queued，只要 metadata 到达仍标记 injected（后端权威）。
 * 已 injected 重复消息幂等（原引用）；sent/recalled/dropped 不倒退。
 */
export function applySteeredMetadata(
  state: QueueState,
  meta: unknown
): { state: QueueState; applied: boolean } {
  const norm = normalize_steered_metadata(meta)
  if (!norm) return { state, applied: false }
  const item = state.items.get(norm.queueId)
  if (!item) return { state, applied: false }
  if (item.status === 'injected' || item.status === 'sent' || item.status === 'recalled' || item.status === 'dropped') {
    return { state, applied: false }
  }
  const at_step = typeof norm.atStep === 'number' ? norm.atStep : null
  const updated: QueueItem = {
    ...item,
    status: 'injected',
    pending: false,
    version: item.version + 1,
    injectedAt: at_step
  }
  return { state: with_item(state, updated), applied: true }
}

/** 时间线「已插话·第N步」badge 文案（G3 在 ConversationPanel 用户气泡渲染；兼容 snake_case 历史回放） */
export function steered_badge_text(
  meta: { atStep?: number | null; at_step?: number | null } | null | undefined
): string {
  const step =
    typeof meta?.atStep === 'number' ? meta.atStep : typeof meta?.at_step === 'number' ? meta.at_step : null
  return step != null ? `已插话·第${step}步` : '已插话'
}

/* ------------------------------ 纯函数：撤回恢复（mergeIntoComposer） ------------------------------ */

/** 与 SE-2 ComposerDraft 同结构的客户端草稿（cursor/updatedAt 之外的全元数据） */
export interface ComposerDraftLike {
  text: string
  cursor: { start: number; end: number }
  attachments: Attachment[]
  mentions: MentionRef[]
  slashCommand?: SlashCmd
  workspace: string
  model: string
  mode: QueueMode
  permission: QueuePermission
  /** 非危险任务权限快照（撤回恢复只允许该范围） */
  permission_mode: SafePermissionMode
}

export interface ComposerMergeMeta {
  cursor: { start: number; end: number }
  attachments: Attachment[]
  mentions: MentionRef[]
  slashCommand?: SlashCmd
  workspace: string
  model: string
  mode: QueueMode
  permission: QueuePermission
  permission_mode: SafePermissionMode
}

export interface MergeResult {
  text: string
  meta: ComposerMergeMeta
  /** fill=空草稿整体填充；append=非空草稿按 seq 追加不覆盖；noop=无可撤回项 */
  strategy: 'fill' | 'append' | 'noop'
  /** 实际合并的 clientMessageId（去重后），供调用方记账 */
  mergedClientMessageIds: string[]
}

export function empty_composer_draft(): ComposerDraftLike {
  return {
    text: '',
    cursor: { start: 0, end: 0 },
    attachments: [],
    mentions: [],
    workspace: '',
    model: '',
    mode: 'goal',
    permission: 'default',
    permission_mode: 'workspace_write'
  }
}

function draft_has_content(draft: ComposerDraftLike): boolean {
  return (
    draft.text.trim().length > 0 ||
    draft.attachments.length > 0 ||
    draft.mentions.length > 0 ||
    draft.slashCommand != null
  )
}

function dedupe_attachments(items: readonly Attachment[]): Attachment[] {
  const seen = new Set<string>()
  const out: Attachment[] = []
  for (const a of items) {
    const key = `${a.type}:${a.id != null ? `id:${a.id}` : `path:${a.path ?? ''}`}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ ...a })
  }
  return out
}

function dedupe_mentions(items: readonly MentionRef[]): MentionRef[] {
  const seen = new Set<string>()
  const out: MentionRef[] = []
  for (const m of items) {
    const key = `${m.type}:${m.id}`
    if (seen.has(key)) continue
    seen.add(key)
    out.push({ ...m })
  }
  return out
}

/**
 * 纯函数：撤回项 → composer。
 * - 空草稿：整体填充 + 恢复全元数据（附件/引用/命令/workspace/model/mode/permission），光标到末尾；
 * - 非空草稿：按 seq 以 `\n\n` 追加，原草稿正文与偏好保留（禁静默覆盖），附件/引用并集去重；
 * - clientMessageId 去重：同一幂等键只恢复一次。
 */
export function mergeIntoComposer(
  draft: ComposerDraftLike,
  recalledItems: readonly QueueItem[]
): MergeResult {
  const unique: QueueItem[] = []
  const seen = new Set<string>()
  for (const item of [...recalledItems].sort((a, b) => a.seq - b.seq)) {
    if (seen.has(item.clientMessageId)) continue
    seen.add(item.clientMessageId)
    unique.push(item)
  }
  if (!unique.length) {
    return {
      text: draft.text,
      meta: {
        cursor: { ...draft.cursor },
        attachments: draft.attachments.map((a) => ({ ...a })),
        mentions: draft.mentions.map((m) => ({ ...m })),
        slashCommand: draft.slashCommand ? { ...draft.slashCommand } : undefined,
        workspace: draft.workspace,
        model: draft.model,
        mode: draft.mode,
        permission: draft.permission,
        permission_mode: sanitize_queue_permission(draft.permission_mode)
      },
      strategy: 'noop',
      mergedClientMessageIds: []
    }
  }

  const first = unique[0]
  const all_attachments = dedupe_attachments([
    ...unique.flatMap((i) => i.payload.attachments),
    ...draft.attachments
  ])
  const all_mentions = dedupe_mentions([...unique.flatMap((i) => i.payload.mentions), ...draft.mentions])
  const slash = draft.slashCommand ?? unique.find((i) => i.payload.slashCommand)?.payload.slashCommand

  if (!draft_has_content(draft)) {
    const text = unique
      .map((i) => i.payload.text)
      .filter((t) => t.length > 0)
      .join('\n\n')
    const payload = first.payload
    return {
      text,
      meta: {
        cursor: { start: text.length, end: text.length },
        attachments: all_attachments,
        mentions: all_mentions,
        slashCommand: slash ? { ...slash } : undefined,
        workspace: payload.workspace,
        model: payload.model,
        mode: payload.mode,
        permission: payload.permission,
        permission_mode: sanitize_queue_permission(payload.permission_mode)
      },
      strategy: 'fill',
      mergedClientMessageIds: unique.map((i) => i.clientMessageId)
    }
  }

  const appended = unique
    .map((i) => i.payload.text)
    .filter((t) => t.length > 0)
    .join('\n\n')
  const text = appended
    ? draft.text.length > 0
      ? `${draft.text}\n\n${appended}`
      : appended
    : draft.text
  return {
    text,
    meta: {
      cursor: { start: text.length, end: text.length },
      attachments: all_attachments,
      mentions: all_mentions,
      slashCommand: slash ? { ...slash } : undefined,
      workspace: draft.workspace,
      model: draft.model,
      mode: draft.mode,
      permission: draft.permission,
      permission_mode: sanitize_queue_permission(draft.permission_mode)
    },
    strategy: 'append',
    mergedClientMessageIds: unique.map((i) => i.clientMessageId)
  }
}

/* ------------------------------ 持久化（IndexedDB 端口可注入） ------------------------------ */

export const QUEUE_SCHEMA_VERSION = 1
export const QUEUE_DB_NAME = 'verbot.outbox'
export const QUEUE_DB_STORE = 'queue'
export const QUEUE_DB_KEY = 'state'

export interface PersistedQueue {
  schema: number
  nextSeq: number
  items: QueueItem[]
}

export interface QueuePersistencePort {
  read(): Promise<unknown>
  write(value: PersistedQueue): Promise<void>
}

/** 只持久化运行态（queued/steering）；steering 落盘前降级 queued（刷新不跨运行保留插话中态） */
export function serialize_queue_state(state: QueueState): PersistedQueue {
  const items = [...state.items.values()]
    .filter((i) => i.status === 'queued' || i.status === 'steering')
    .sort((a, b) => a.seq - b.seq)
    .map((i) => ({
      ...i,
      status: 'queued' as QueueItemStatus,
      pending: false,
      payload: clone_payload(i.payload)
    }))
  return { schema: QUEUE_SCHEMA_VERSION, nextSeq: state.nextSeq, items }
}

function json_clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

/** 刷新恢复：queue 项 + 序恢复；steering→queued；sent/recalled/dropped 丢弃；同 clientMessageId 去重 */
export function restore_from_persisted(raw: unknown): QueueState {
  let state = empty_queue_state()
  if (!raw || typeof raw !== 'object') return state
  const payload = raw as Partial<PersistedQueue>
  const list = Array.isArray(payload.items) ? payload.items : []
  const sorted = [...list].sort((a, b) => (Number(a?.seq) || 0) - (Number(b?.seq) || 0))
  let last_seq = 0
  for (const raw_item of sorted) {
    if (!raw_item || typeof raw_item !== 'object') continue
    if (!raw_item.queueId || !raw_item.clientMessageId) continue
    if (raw_item.status !== 'queued' && raw_item.status !== 'steering') continue
    if (state.byClientId.has(raw_item.clientMessageId)) continue
    let seq = Math.max(1, Math.floor(Number(raw_item.seq) || 0))
    if (seq <= last_seq) seq = last_seq + 1
    last_seq = seq
    const item: QueueItem = {
      queueId: String(raw_item.queueId),
      clientMessageId: String(raw_item.clientMessageId),
      version: Math.max(1, Math.floor(Number(raw_item.version) || 1)),
      seq,
      payload: clone_payload(raw_item.payload as QueuePayload),
      status: 'queued',
      pending: false,
      injectedAt: null
    }
    state = reduceQueueEvent(state, { type: 'ENQUEUE', item })
  }
  const persisted_next = Math.max(0, Math.floor(Number(payload.nextSeq) || 0))
  return { ...state, nextSeq: Math.max(state.nextSeq, persisted_next) }
}

/** 内存持久端口（隐私模式降级 / 单测） */
export function create_memory_persistence(seed?: unknown): QueuePersistencePort {
  let current: unknown = seed === undefined ? null : json_clone(seed)
  return {
    read: async () => (current == null ? null : json_clone(current)),
    write: async (value) => {
      current = json_clone(value)
    }
  }
}

/**
 * IndexedDB 持久端口（单库单 store 单 key；不可用时内存降级）。
 * 事务/请求错误一律 reject，由 store 统一 catch（只失去持久，不阻断输入）。
 */
export function create_idb_persistence(factory?: IDBFactory | null): QueuePersistencePort {
  const idb =
    factory ?? (typeof globalThis.indexedDB !== 'undefined' ? globalThis.indexedDB : null)
  if (!idb) return create_memory_persistence()
  let db_promise: Promise<IDBDatabase> | null = null
  const open_db = (): Promise<IDBDatabase> => {
    if (db_promise) return db_promise
    db_promise = new Promise<IDBDatabase>((resolve, reject) => {
      const req = idb.open(QUEUE_DB_NAME, 1)
      req.onupgradeneeded = () => {
        const db = req.result
        if (!db.objectStoreNames.contains(QUEUE_DB_STORE)) {
          db.createObjectStore(QUEUE_DB_STORE)
        }
      }
      req.onsuccess = () => resolve(req.result)
      req.onerror = () => reject(req.error ?? new Error('IndexedDB open failed'))
    }).catch((error) => {
      db_promise = null
      throw error
    })
    return db_promise
  }
  return {
    async read(): Promise<unknown> {
      const db = await open_db()
      return new Promise<unknown>((resolve, reject) => {
        const tx = db.transaction(QUEUE_DB_STORE, 'readonly')
        const req = tx.objectStore(QUEUE_DB_STORE).get(QUEUE_DB_KEY)
        req.onsuccess = () => resolve(req.result ?? null)
        req.onerror = () => reject(req.error ?? new Error('IndexedDB read failed'))
      })
    },
    async write(value: PersistedQueue): Promise<void> {
      const db = await open_db()
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction(QUEUE_DB_STORE, 'readwrite')
        tx.objectStore(QUEUE_DB_STORE).put(json_clone(value), QUEUE_DB_KEY)
        tx.oncomplete = () => resolve()
        tx.onerror = () => reject(tx.error ?? new Error('IndexedDB write failed'))
        tx.onabort = () => reject(tx.error ?? new Error('IndexedDB write aborted'))
      })
    }
  }
}

/* ------------------------------ Pinia 包装（薄层） ------------------------------ */

export interface EnqueueOptions {
  clientMessageId?: string
  queueId?: string
  seq?: number
}

export interface EnqueueResult {
  ok: boolean
  item?: QueueItem
  reason?: string
  duplicate?: boolean
}

export interface RecallResult {
  ok: boolean
  item?: QueueItem
  reason?: string
}

export const useMessageQueueStore = defineStore('messageQueue', () => {
  /** 响应式索引只按 queueId 暴露；QueueBar 用 computed 取排序列表 */
  const items = reactive(new Map<string, QueueItem>())
  const reordering = ref(false)
  let pure_state: QueueState = empty_queue_state()
  let persistence: QueuePersistencePort = create_idb_persistence()
  let persist_timer: ReturnType<typeof setTimeout> | null = null
  let hydrated = false
  let hydrating: Promise<{ restored: number; degraded: number }> | null = null
  let warned_storage = false

  function commit(next: QueueState): void {
    const before = pure_state
    pure_state = next
    if (before === next) return
    if (before.items !== next.items) {
      for (const [id, item] of next.items) {
        if (before.items.get(id) !== item) items.set(id, item)
      }
      for (const id of before.items.keys()) {
        if (!next.items.has(id)) items.delete(id)
      }
    }
    schedule_persist()
  }

  function schedule_persist(): void {
    if (!hydrated) return
    if (persist_timer !== null) clearTimeout(persist_timer)
    persist_timer = setTimeout(() => {
      persist_timer = null
      void persist_now()
    }, 120)
  }

  async function persist_now(): Promise<void> {
    if (!hydrated) return
    try {
      await persistence.write(serialize_queue_state(pure_state))
    } catch {
      if (!warned_storage) {
        warned_storage = true
        console.warn('[messageQueue] 队列持久化不可用：仅保留内存态（不影响发送）')
      }
    }
  }

  function flush_persist(): void {
    if (persist_timer !== null) {
      clearTimeout(persist_timer)
      persist_timer = null
    }
    void persist_now()
  }

  /** 刷新恢复（QueueBar onMounted 调一次）；返回恢复/降级计数 */
  function hydrate(): Promise<{ restored: number; degraded: number }> {
    if (hydrated) return Promise.resolve({ restored: 0, degraded: 0 })
    if (hydrating) return hydrating
    hydrating = (async () => {
      let raw: unknown = null
      try {
        raw = await persistence.read()
      } catch {
        if (!warned_storage) {
          warned_storage = true
          console.warn('[messageQueue] 队列恢复不可用：从空队列开始（不影响发送）')
        }
      }
      const restored_state = restore_from_persisted(raw)
      let merged = pure_state
      let restored = 0
      for (const item of [...restored_state.items.values()].sort((a, b) => a.seq - b.seq)) {
        if (merged.byClientId.has(item.clientMessageId)) continue
        const seq = merged.nextSeq + 1
        merged = reduceQueueEvent(merged, { type: 'ENQUEUE', item: { ...item, seq } })
        restored += 1
      }
      commit(merged)
      hydrated = true
      return { restored, degraded: restored_state.items.size - restored }
    })().finally(() => {
      hydrating = null
    })
    return hydrating
  }

  function enqueue(payload: QueuePayload, opts: EnqueueOptions = {}): EnqueueResult {
    const has_content =
      String(payload.text ?? '').trim().length > 0 ||
      (payload.attachments?.length ?? 0) > 0 ||
      (payload.mentions?.length ?? 0) > 0
    if (!has_content) return { ok: false, reason: '消息内容为空' }
    if (opts.clientMessageId) {
      const existing_id = pure_state.byClientId.get(opts.clientMessageId)
      if (existing_id) {
        return { ok: true, item: pure_state.items.get(existing_id), duplicate: true }
      }
    }
    const seq = opts.seq ?? pure_state.nextSeq + 1
    const item = make_queue_item(payload, { ...opts, seq })
    commit(reduceQueueEvent(pure_state, { type: 'ENQUEUE', item }))
    return { ok: true, item: pure_state.items.get(item.queueId), duplicate: false }
  }

  function reduce(event: QueueEvent): void {
    commit(reduceQueueEvent(pure_state, event))
  }

  function get(queueId: string): QueueItem | undefined {
    return pure_state.items.get(queueId)
  }

  function cas(
    queueId: string,
    expectedVersion: number,
    nextStatus: QueueItemStatus,
    atStep?: number
  ): CasResult {
    const result = compareAndSet(pure_state, queueId, expectedVersion, nextStatus, atStep)
    if (result.ok) commit(result.state)
    return result
  }

  /** queued → steering（drain 原子取；同项第二次 drain 因状态已变失败） */
  function begin_steer(queueId: string): CasResult {
    const item = pure_state.items.get(queueId)
    if (!item) return { ok: false, reason: '队列项不存在', state: pure_state }
    return cas(queueId, item.version, 'steering')
  }

  function apply_steer_response(queueId: string, response: SteerResponseLike): ApplySteerResult {
    const result = applySteerResponse(pure_state, queueId, response)
    if (result.state !== pure_state) commit(result.state)
    return result
  }

  function apply_steered_metadata(meta: unknown): boolean {
    const result = applySteeredMetadata(pure_state, meta)
    if (result.applied) commit(result.state)
    return result.applied
  }

  function cancel_steer(queueId: string): CasResult {
    const item = pure_state.items.get(queueId)
    if (!item) return { ok: false, reason: '队列项不存在', state: pure_state }
    if (item.status !== 'steering') {
      return { ok: false, reason: `当前状态为「${status_label(item.status)}」，不可取消插话`, state: pure_state }
    }
    return cas(queueId, item.version, 'queued')
  }

  function recall(queueId: string, expectedVersion?: number): RecallResult {
    const item = pure_state.items.get(queueId)
    if (!item) return { ok: false, reason: '队列项不存在' }
    const result = cas(queueId, expectedVersion ?? item.version, 'recalled')
    return result.ok ? { ok: true, item: result.item } : { ok: false, reason: result.reason }
  }

  function drop(queueId: string, expectedVersion?: number): CasResult {
    const item = pure_state.items.get(queueId)
    if (!item) return { ok: false, reason: '队列项不存在', state: pure_state }
    return cas(queueId, expectedVersion ?? item.version, 'dropped')
  }

  function undo_drop(queueId: string): CasResult {
    const result = undoDropped(pure_state, queueId)
    if (result.ok) commit(result.state)
    return result
  }

  function purge_drop(queueId: string): void {
    commit(purgeDropped(pure_state, queueId))
  }

  function mark_sent(queueId: string, expectedVersion?: number): CasResult {
    const item = pure_state.items.get(queueId)
    if (!item) return { ok: false, reason: '队列项不存在', state: pure_state }
    return cas(queueId, expectedVersion ?? item.version, 'sent')
  }

  function reorder(queueIds: readonly string[]): void {
    commit(reorderQueue(pure_state, queueIds))
  }

  function set_reordering(flag: boolean): void {
    reordering.value = flag
  }

  function flush_plan(): QueueItem[] {
    return flushPlan(pure_state, reordering.value)
  }

  function on_run_end(_status?: string): number {
    const result = degradeSteeringOnRunEnd(pure_state)
    if (result.degraded > 0) commit(result.state)
    return result.degraded
  }

  function reset(): void {
    commit(empty_queue_state())
  }

  const ordered_items = computed<QueueItem[]>(() =>
    [...items.values()].sort((a, b) => a.seq - b.seq)
  )
  const visible_items = computed<QueueItem[]>(() =>
    ordered_items.value.filter((i) => VISIBLE_STATUSES.has(i.status))
  )
  const queued_items = computed<QueueItem[]>(() =>
    ordered_items.value.filter((i) => i.status === 'queued')
  )
  const steering_items = computed<QueueItem[]>(() =>
    ordered_items.value.filter((i) => i.status === 'steering')
  )
  const queued_count = computed(() => queued_items.value.length)
  const has_items = computed(() => visible_items.value.length > 0)
  const can_flush = computed(() => !reordering.value)

  return {
    items,
    ordered_items,
    visible_items,
    queued_items,
    steering_items,
    queued_count,
    has_items,
    can_flush,
    reordering,
    hydrate,
    enqueue,
    reduce,
    get,
    cas,
    begin_steer,
    apply_steer_response,
    apply_steered_metadata,
    cancel_steer,
    recall,
    drop,
    undo_drop,
    purge_drop,
    mark_sent,
    reorder,
    set_reordering,
    flush_plan,
    on_run_end,
    flush_persist,
    persist_now,
    reset,
    /** 测试注入端口（生产用默认 IndexedDB） */
    __set_persistence(port: QueuePersistencePort): void {
      persistence = port
      hydrated = false
    }
  }
})