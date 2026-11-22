/**
 * 本文件用途：工作台事件 Trace 的**纯投影 + 游标 store**（WB-5 · W-D9）。
 *
 * 依据：
 *   - WB-3c 已签契约：GET /tasks/{id}/events、GET /sessions/{id}/events（after/limit/types，
 *     next_cursor 为 opaque，无更多时 null）；
 *   - WB-3d canonical 事件 payload：只放引用/长度/哈希/枚举（无正文/密钥）。
 *
 * 结构：
 *   1. 纯 reducer（可单测，不依赖 Pinia）：
 *      event_key / merge_events / order_events_for_display / cursor_of_event /
 *      apply_event_page / apply_event_error / should_skip_request；
 *   2. 纯投影：project_trace(events, steps) → TraceItem[]（步骤/工具/权限/校验/checkpoint/
 *      完成判定/错误/通用卡）；工具卡与已有 TaskStep 按 step_order 关联（参数/结果/真实耗时），
 *      缺字段只留 null（组件渲染骨架），**不造步数、不造耗时**；
 *   3. Pinia store：按 task 分桶的 cursor 加载 / 任务切换重置 / event_id（或 stream+seq）去重 /
 *      失败降级 + 冷却，供右栏 Trace、MultiAgent worker 下钻与 Dashboard 接线共用。
 *
 * 边界：
 *   - 不新增 WS；不改后端/契约；事件 API 不可用时只置 degraded，由组件显示降级条，
 *     现有 WS/TaskStep 时间线不受影响（不阻塞聊天）；
 *   - 不做跨 stream 全序承诺：展示排序仅按 occurred_at（缺失时保持接口顺序），
 *     不作为审计顺序。
 */
import { ref } from 'vue'
import { defineStore } from 'pinia'
import { ApiError } from '@/api/request'
import {
  EVENT_PAGE_LIMIT,
  listTaskEvents,
  type EventItem,
  type EventPageData
} from '@/api/events'

/* -------------------------------------------------------------------------- */
/* 类型                                                                        */
/* -------------------------------------------------------------------------- */

export type TraceKind =
  | 'step'
  | 'tool'
  | 'permission'
  | 'verification'
  | 'checkpoint'
  | 'completion'
  | 'error'
  | 'generic'

export type TraceStatus =
  | 'pending'
  | 'running'
  | 'done'
  | 'failed'
  | 'denied'
  | 'warning'
  | 'neutral'

/** 卡片上的一条引用（key-value；值已截断，不含正文/密钥） */
export interface TraceRef {
  label: string
  value: string
}

/** 与 TaskStep / WorkbenchStep 结构兼容的最小只读视图（不 import .vue/types 文件） */
export interface TraceStepSource {
  id?: number
  step_order: number
  description?: string
  status?: string
  duration_ms?: number | null
  input_params?: Record<string, unknown> | null
  output_result?: string | null
  tool_used?: string | null
}

/** 一条时间线卡片（事件投影结果） */
export interface TraceItem {
  /** 稳定 key（事件合并后仍唯一；用于 v-for :key） */
  key: string
  kind: TraceKind
  /** 触发卡片的事件类型（合并卡取首个） */
  event_type: string
  title: string
  subtitle: string
  status: TraceStatus
  status_label: string
  /** 失败/拒绝/未验证等需要外露的状态（完成折叠时据此保持展开） */
  attention: boolean
  /** 真实耗时（只来自事件 payload.duration_ms 或已有 TaskStep.duration_ms；缺失为 null） */
  duration_ms: number | null
  occurred_at: string | null
  tool: string | null
  step_order: number | null
  tool_call_id: string | null
  refs: TraceRef[]
  /** 关联的真实 TaskStep（工具参数/结果/耗时来源；缺失为 null → 只渲染骨架） */
  step: TraceStepSource | null
}

export interface TraceStreamState {
  task_id: number
  events: EventItem[]
  /** 服务端 next_cursor（opaque）；null 表示已到末页 */
  cursor: string | null
  loading: boolean
  loaded_once: boolean
  has_more: boolean
  /** 降级原因（事件 API 不可用/失败）；有值时组件显示降级提示 */
  error: string
  degraded: boolean
  /** 降级冷却截止时间（毫秒时间戳）；冷却内自动刷新不再打接口 */
  retry_at: number
  last_loaded_at: string | null
}

export interface EventLoadOptions {
  /** 忽略降级冷却并强制请求（手动刷新/重连） */
  force?: boolean
  /** 只允许在 has_more 时按 cursor 续拉（“加载更多”按钮） */
  more?: boolean
  limit?: number
}

/** 失败后的自动重试冷却（避免事件 API 不可用时被 WS 触发打成请求风暴） */
export const TRACE_RETRY_COOLDOWN_MS = 15_000

/* -------------------------------------------------------------------------- */
/* 纯 reducer                                                                  */
/* -------------------------------------------------------------------------- */

/** 事件去重键：优先 event_id；运营事件 event_id 为 null 时退回 (stream_id, seq) */
export function event_key(event: EventItem): string {
  const id = String(event.event_id ?? '').trim()
  if (id) return `id:${id}`
  return `seq:${String(event.stream_id ?? '')}:${Number(event.seq ?? 0)}`
}

/** 追加事件并按去重键过滤（不修改入参；保留首次出现的顺序） */
export function merge_events(existing: EventItem[], incoming: EventItem[]): EventItem[] {
  const merged = existing.slice()
  const seen = new Set(merged.map(event_key))
  for (const event of incoming) {
    if (!event || typeof event !== 'object') continue
    const key = event_key(event)
    if (seen.has(key)) continue
    seen.add(key)
    merged.push(event)
  }
  return merged
}

/** 事件发生时间（毫秒）；缺失/非法为 null（不伪造时间） */
export function event_time_ms(event: EventItem): number | null {
  const value = event.occurred_at
  if (!value) return null
  const time = new Date(value).getTime()
  return Number.isFinite(time) ? time : null
}

/**
 * 展示顺序：按 occurred_at 升序；缺失时间的保持接口顺序并排在后面。
 * 仅用于展示（契约不承诺跨 stream 全序），不参与游标推进。
 */
export function order_events_for_display(events: EventItem[]): EventItem[] {
  return events
    .map((event, index) => ({ event, index, time: event_time_ms(event) }))
    .sort((a, b) => {
      const at = a.time ?? Number.MAX_SAFE_INTEGER
      const bt = b.time ?? Number.MAX_SAFE_INTEGER
      if (at !== bt) return at - bt
      return a.index - b.index
    })
    .map((entry) => entry.event)
}

function base64url_encode(value: string): string {
  const bytes = new TextEncoder().encode(value)
  let binary = ''
  for (const byte of bytes) binary += String.fromCharCode(byte)
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '')
}

/**
 * 由事件构造尾游标：base64url(stream_id + ":" + seq)。
 *
 * 仅用于「已到末页（next_cursor=null）后再刷新」的增量续拉，编码与 W-D8 已签口径一致；
 * 若服务端未来更换编码（opaque 契约），请求会 400，store 会自动回退从头拉取。
 */
export function cursor_of_event(event: EventItem): string | null {
  const stream_id = String(event.stream_id ?? '').trim()
  const seq = Number(event.seq)
  if (!stream_id || !Number.isFinite(seq) || seq <= 0) return null
  return base64url_encode(`${stream_id}:${seq}`)
}

/**
 * 下一次请求应带的 after：
 *   - 有服务端 cursor → 原样回传；
 *   - 否则（末页）→ 用最后一条已知事件合成尾游标（事件只追加，不会漏页）。
 */
export function next_request_cursor(state: TraceStreamState): string | null {
  if (state.cursor) return state.cursor
  if (!state.events.length) return null
  return cursor_of_event(state.events[state.events.length - 1])
}

/** 降级冷却内跳过自动请求；手动刷新（force）永远放行 */
export function should_skip_request(
  state: TraceStreamState,
  now: number = Date.now(),
  force = false
): boolean {
  if (state.loading) return true
  if (force) return false
  return state.degraded && now < state.retry_at
}

/** 应用一页事件：追加 + 去重 + 推进游标；清空错误/降级 */
export function apply_event_page(state: TraceStreamState, page: EventPageData): TraceStreamState {
  const cursor = page.next_cursor ?? null
  return {
    ...state,
    events: merge_events(state.events, page.events),
    cursor,
    loading: false,
    loaded_once: true,
    has_more: cursor != null,
    error: '',
    degraded: false,
    retry_at: 0,
    last_loaded_at: new Date().toISOString()
  }
}

/** 请求失败：保留已加载事件与游标，只置降级与冷却（回退现有 WS/TaskStep 行为） */
export function apply_event_error(
  state: TraceStreamState,
  message: string,
  now: number = Date.now()
): TraceStreamState {
  return {
    ...state,
    loading: false,
    error: message,
    degraded: true,
    retry_at: now + TRACE_RETRY_COOLDOWN_MS
  }
}

/** 空态（未加载的 task）；只读，禁止在组件里改它 */
const EMPTY_STATE: TraceStreamState = Object.freeze({
  task_id: 0,
  events: [],
  cursor: null,
  loading: false,
  loaded_once: false,
  has_more: false,
  error: '',
  degraded: false,
  retry_at: 0,
  last_loaded_at: null
})

export function create_stream_state(task_id: number): TraceStreamState {
  return { ...EMPTY_STATE, task_id }
}

/* -------------------------------------------------------------------------- */
/* 事件 → 时间线投影                                                           */
/* -------------------------------------------------------------------------- */

const EVENT_LABELS: Record<string, string> = {
  created: '任务创建',
  queued: '任务排队',
  dispatched: '任务下发',
  run_started: '运行开始',
  reported: '状态上报',
  run_ended: '运行结束',
  report_rejected: '状态上报被拒',
  mandate_revoked: '执行授权撤销',
  mandate_reissued: '执行授权重发',
  revoked_converged: '撤销收敛',
  slot_reclaimed: '执行槽回收',
  task_step_started: '步骤开始',
  task_step_finished: '步骤结束',
  message_user_submitted: '用户消息受理',
  message_assistant_committed: '助手消息落库',
  plan_requested: '计划请求',
  plan_confirmed: '计划确认',
  tool_result_recorded: '工具结果记录',
  artifact_created: '产出文件',
  notification_sent: '通知发送',
  cost_summarized: '成本汇总',
  session_opened: '会话打开',
  run_restarted: '运行重启',
  message_ws_only: 'WS 消息',
  tool_call_started: '工具调用',
  tool_call_blocked: '工具调用被拦截',
  permission_requested: '权限请求',
  permission_decided: '权限决定',
  clarify_requested: '澄清请求',
  clarify_resumed: '澄清恢复',
  clarify_degraded: '澄清降级',
  steer_submitted: '插话提交',
  steer_applied: '插话生效',
  steer_dropped: '插话丢弃',
  steer_rejected: '插话拒绝',
  verification_result: '写后校验',
  completion_decided: '完成判定',
  checkpoint_saved: '检查点保存',
  checkpoint_resumed: '检查点恢复',
  run_recovered: '运行恢复',
  error_raised: '运行错误'
}

function payload_of(event: EventItem): Record<string, unknown> {
  const payload = event.payload
  if (payload && typeof payload === 'object' && !Array.isArray(payload)) {
    return payload as Record<string, unknown>
  }
  return {}
}

function text_of(payload: Record<string, unknown>, key: string): string | null {
  const value = payload[key]
  if (typeof value !== 'string') return null
  const text = value.trim()
  return text.length ? text : null
}

function number_of(payload: Record<string, unknown>, key: string): number | null {
  const value = payload[key]
  if (value == null || value === '') return null
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

function bool_of(payload: Record<string, unknown>, key: string): boolean | null {
  const value = payload[key]
  return typeof value === 'boolean' ? value : null
}

/** 敏感/全文类字段永不上屏（canonical payload 本不应含这些键；此处是防御） */
const SENSITIVE_KEY = /(secret|password|passwd|token|api[-_]?key|authorization|credential|command|content)/i

const MAX_REF_VALUE = 64

function push_ref(refs: TraceRef[], label: string, value: unknown): void {
  if (value == null) return
  let text = String(value).replace(/\s+/g, ' ').trim()
  if (!text) return
  if (text.length > MAX_REF_VALUE) text = `${text.slice(0, MAX_REF_VALUE - 1)}…`
  if (refs.some((ref) => ref.label === label)) return
  refs.push({ label, value: text })
}

/** 通用卡的引用：只取顶层标量/数组长度，最多 6 条；过滤敏感键；不展开嵌套对象 */
function payload_refs(payload: Record<string, unknown>): TraceRef[] {
  const refs: TraceRef[] = []
  for (const [key, value] of Object.entries(payload)) {
    if (refs.length >= 6) break
    if (SENSITIVE_KEY.test(key)) continue
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
      push_ref(refs, key, value)
    } else if (Array.isArray(value)) {
      push_ref(refs, key, `${value.length} 项`)
    }
  }
  return refs
}

interface StatusMeta {
  status: TraceStatus
  label: string
}

function map_task_status(raw: string | null | undefined): StatusMeta {
  switch (String(raw ?? '')) {
    case 'done':
    case 'completed':
      return { status: 'done', label: '已完成' }
    case 'executing':
    case 'running':
    case 'started':
      return { status: 'running', label: '执行中' }
    case 'error':
    case 'failed':
      return { status: 'failed', label: '失败' }
    case 'rejected':
    case 'denied':
      return { status: 'denied', label: '已拒绝' }
    case 'timeout':
      return { status: 'failed', label: '超时' }
    case 'skipped':
      return { status: 'neutral', label: '跳过' }
    case 'cancelled':
      return { status: 'neutral', label: '已取消' }
    case 'pending':
    case 'created':
      return { status: 'pending', label: '待开始' }
    default: {
      const text = String(raw ?? '')
      return { status: 'neutral', label: text || '已记录' }
    }
  }
}

function permission_meta(decision: string | null): StatusMeta {
  switch (String(decision ?? '')) {
    case 'allow_once':
      return { status: 'done', label: '允许一次' }
    case 'allow_task':
      return { status: 'done', label: '本任务允许' }
    case 'deny':
      return { status: 'denied', label: '拒绝' }
    case 'timeout':
      return { status: 'failed', label: '超时（按拒绝）' }
    default:
      return { status: 'pending', label: '等待决定' }
  }
}

function verification_meta(raw: string | null): StatusMeta {
  switch (String(raw ?? '')) {
    case 'verified':
      return { status: 'done', label: '通过' }
    case 'failed':
      return { status: 'failed', label: '失败' }
    case 'unverified':
      return { status: 'warning', label: '未验证' }
    case 'skipped':
      return { status: 'neutral', label: '跳过' }
    default: {
      const text = String(raw ?? '')
      return { status: 'neutral', label: text || '已记录' }
    }
  }
}

function generic_meta(type: string): StatusMeta {
  if (/(rejected|dropped|degraded|blocked|failed)/.test(type)) {
    return { status: 'warning', label: '需注意' }
  }
  if (/(requested|submitted|queued)/.test(type)) {
    return { status: 'pending', label: '待处理' }
  }
  if (/(applied|resumed|confirmed|saved|created|started|finished|recorded|committed|opened)/.test(type)) {
    return { status: 'done', label: '已完成' }
  }
  return { status: 'neutral', label: '记录' }
}

function make_item(
  key: string,
  kind: TraceKind,
  event_type: string,
  title: string,
  occurred_at: string | null
): TraceItem {
  return {
    key,
    kind,
    event_type,
    title,
    subtitle: '',
    status: 'neutral',
    status_label: '',
    attention: false,
    duration_ms: null,
    occurred_at,
    tool: null,
    step_order: null,
    tool_call_id: null,
    refs: [],
    step: null
  }
}

interface TraceAcc {
  order: number
  time: number | null
  item: TraceItem
  events: EventItem[]
}

function append_acc(list: TraceAcc[], index: number, time: number | null, item: TraceItem): TraceAcc {
  const acc: TraceAcc = { order: index, time, item, events: [] }
  list.push(acc)
  return acc
}

function latest_time(acc: TraceAcc, time: number | null): void {
  // 合并卡（工具/步骤/权限）按“首个事件”的时间落位；状态/引用仍以最新事件为准
  if (acc.time == null && time != null) acc.time = time
}

function latest_occurred_at(acc: TraceAcc): string | null {
  for (let i = acc.events.length - 1; i >= 0; i -= 1) {
    const value = acc.events[i].occurred_at
    if (value) return value
  }
  return null
}

function finalize_tool(acc: TraceAcc, steps: Map<number, TraceStepSource>): void {
  let tool: string | null = null
  let order: number | null = null
  let call_id: string | null = null
  let reason: string | null = null
  let ledger: string | null = null
  let result_status: string | null = null
  let duration: number | null = null
  let blocked = false

  for (const event of acc.events) {
    const payload = payload_of(event)
    tool = tool ?? text_of(payload, 'tool')
    order = order ?? number_of(payload, 'step_order')
    call_id = call_id ?? text_of(payload, 'tool_call_id')
    duration = duration ?? number_of(payload, 'duration_ms')
    if (event.type === 'tool_call_blocked') {
      blocked = true
      reason = text_of(payload, 'reason_code') ?? reason
    } else if (event.type === 'tool_result_recorded') {
      result_status = text_of(payload, 'status') ?? result_status
      ledger = text_of(payload, 'ledger_id') ?? ledger
    }
  }

  const step = order != null ? steps.get(order) ?? null : null
  tool = tool ?? step?.tool_used ?? null

  let meta: StatusMeta
  if (blocked) {
    meta = { status: 'denied', label: reason ? `已拦截 · ${reason}` : '已拦截' }
  } else if (result_status && ['error', 'failed'].includes(result_status)) {
    meta = { status: 'failed', label: '工具失败' }
  } else if (step && !['pending', 'created'].includes(String(step.status ?? ''))) {
    meta = map_task_status(step.status)
  } else if (result_status) {
    meta = map_task_status(result_status)
  } else if (acc.events.some((event) => event.type === 'tool_call_started')) {
    meta = { status: 'running', label: '执行中' }
  } else {
    meta = { status: 'pending', label: '待开始' }
  }

  const refs: TraceRef[] = []
  push_ref(refs, 'tool_call_id', call_id)
  push_ref(refs, 'step_order', order)
  push_ref(refs, 'reason_code', reason)
  push_ref(refs, 'ledger_id', ledger)

  const subtitle_parts: string[] = []
  if (step?.description) subtitle_parts.push(step.description)
  if (call_id) subtitle_parts.push(`调用 ${call_id}`)

  acc.item = {
    ...acc.item,
    title: tool ? `工具 · ${tool}` : '工具调用',
    tool,
    step_order: order,
    tool_call_id: call_id,
    status: meta.status,
    status_label: meta.label,
    attention: meta.status === 'failed' || meta.status === 'denied',
    duration_ms: duration ?? (step?.duration_ms ?? null),
    step,
    subtitle: subtitle_parts.join(' · '),
    refs,
    occurred_at: latest_occurred_at(acc) ?? acc.item.occurred_at
  }
}

function finalize_step(acc: TraceAcc, steps: Map<number, TraceStepSource>): void {
  let order: number | null = null
  let tool: string | null = null
  let raw_status: string | null = null
  let duration: number | null = null

  for (const event of acc.events) {
    const payload = payload_of(event)
    order = order ?? number_of(payload, 'step_order')
    tool = tool ?? text_of(payload, 'tool')
    raw_status = text_of(payload, 'status') ?? raw_status
    duration = duration ?? number_of(payload, 'duration_ms')
  }

  const step = order != null ? steps.get(order) ?? null : null
  tool = tool ?? step?.tool_used ?? null
  const meta = raw_status
    ? map_task_status(raw_status)
    : step
      ? map_task_status(step.status)
      : { status: 'pending' as TraceStatus, label: '待开始' }

  const refs: TraceRef[] = []
  push_ref(refs, 'step_order', order)
  push_ref(refs, 'tool', tool)
  push_ref(refs, 'status', raw_status)

  acc.item = {
    ...acc.item,
    title: order != null ? `步骤 ${order}` : '步骤事件',
    subtitle: [tool, step?.description].filter(Boolean).join(' · '),
    tool,
    step_order: order,
    status: meta.status,
    status_label: meta.label,
    attention: meta.status === 'failed',
    duration_ms: duration ?? (step?.duration_ms ?? null),
    step,
    refs,
    occurred_at: latest_occurred_at(acc) ?? acc.item.occurred_at
  }
}

function finalize_permission(acc: TraceAcc): void {
  let tool: string | null = null
  let risk: string | null = null
  let decision: string | null = null
  let request_id: string | null = null

  for (const event of acc.events) {
    const payload = payload_of(event)
    tool = tool ?? text_of(payload, 'tool')
    risk = risk ?? text_of(payload, 'risk')
    request_id = request_id ?? text_of(payload, 'request_id')
    if (event.type === 'permission_decided') {
      decision = text_of(payload, 'decision') ?? decision
    }
  }

  const meta = permission_meta(decision)
  const refs: TraceRef[] = []
  push_ref(refs, 'request_id', request_id)
  push_ref(refs, 'risk', risk)
  push_ref(refs, 'decision', decision)

  const subtitle_parts: string[] = []
  if (risk) subtitle_parts.push(`风险：${risk}`)
  if (request_id) subtitle_parts.push(`请求 ${request_id}`)

  acc.item = {
    ...acc.item,
    title: tool ? `权限 · ${tool}` : '权限请求',
    subtitle: subtitle_parts.join(' · '),
    tool,
    status: meta.status,
    status_label: meta.label,
    attention: meta.status === 'denied' || meta.status === 'failed',
    refs,
    occurred_at: latest_occurred_at(acc) ?? acc.item.occurred_at
  }
}

function verification_item(event: EventItem, key: string): TraceItem {
  const payload = payload_of(event)
  const tool = text_of(payload, 'tool')
  const mode = text_of(payload, 'mode')
  const raw_status = text_of(payload, 'status')
  const blocks = bool_of(payload, 'blocks_completion')
  const meta = verification_meta(raw_status)
  const item = make_item(key, 'verification', event.type, `写后校验 · ${tool ?? '工具'}`, event.occurred_at ?? null)
  item.tool = tool
  item.status = meta.status
  item.status_label = meta.label
  item.attention = meta.status === 'failed' || meta.status === 'warning'
  item.subtitle = [mode ? `模式 ${mode}` : '', blocks === true ? '阻断完成' : ''].filter(Boolean).join(' · ')
  push_ref(item.refs, 'step_order', number_of(payload, 'step_order'))
  push_ref(item.refs, 'tool', tool)
  push_ref(item.refs, 'tool_call_id', text_of(payload, 'tool_call_id'))
  push_ref(item.refs, 'status', raw_status)
  return item
}

function checkpoint_item(event: EventItem, key: string): TraceItem {
  const payload = payload_of(event)
  const node = text_of(payload, 'node')
  const resume_kind = text_of(payload, 'resume_kind')
  const interrupted = bool_of(payload, 'interrupted')
  const saved = event.type === 'checkpoint_saved'
  const item = make_item(
    key,
    'checkpoint',
    event.type,
    saved ? `检查点已保存${node ? ` · ${node}` : ''}` : `检查点已恢复${resume_kind ? ` · ${resume_kind}` : ''}`,
    event.occurred_at ?? null
  )
  item.status = 'done'
  item.status_label = saved ? '已保存' : '已恢复'
  item.subtitle = saved
    ? [node ? `节点 ${node}` : '', interrupted === true ? '等待恢复' : ''].filter(Boolean).join(' · ')
    : resume_kind
      ? `恢复方式：${resume_kind}`
      : ''
  push_ref(item.refs, 'thread_id', text_of(payload, 'thread_id'))
  push_ref(item.refs, 'checkpoint_id', text_of(payload, 'checkpoint_id'))
  push_ref(item.refs, 'seq_hint', text_of(payload, 'seq_hint'))
  return item
}

function completion_item(event: EventItem, key: string): TraceItem {
  const payload = payload_of(event)
  const completed = bool_of(payload, 'completed')
  const blockers = number_of(payload, 'blockers_count')
  const item = make_item(key, 'completion', event.type, '完成判定', event.occurred_at ?? null)
  item.status = completed === true ? 'done' : 'failed'
  item.status_label = completed === true ? '判定完成' : '未完成'
  item.attention = completed !== true
  item.subtitle = blockers != null ? `阻断项 ${blockers}` : ''
  push_ref(item.refs, 'completed', completed)
  push_ref(item.refs, 'blockers_count', blockers)
  return item
}

function error_item(event: EventItem, key: string): TraceItem {
  const payload = payload_of(event)
  const error_class = text_of(payload, 'error_class')
  const phase = text_of(payload, 'phase')
  const item = make_item(
    key,
    'error',
    event.type,
    `运行错误${error_class ? ` · ${error_class}` : ''}`,
    event.occurred_at ?? null
  )
  item.status = 'failed'
  item.status_label = '失败'
  item.attention = true
  item.subtitle = phase ? `阶段 ${phase}` : ''
  push_ref(item.refs, 'error_code', text_of(payload, 'error_code'))
  push_ref(item.refs, 'error_class', error_class)
  push_ref(item.refs, 'message_chars', number_of(payload, 'message_chars'))
  push_ref(item.refs, 'message_sha256', text_of(payload, 'message_sha256'))
  return item
}

function generic_item(event: EventItem, key: string): TraceItem {
  const payload = payload_of(event)
  const known = EVENT_LABELS[event.type] != null
  const meta = generic_meta(event.type)
  const item = make_item(
    key,
    'generic',
    event.type,
    known ? EVENT_LABELS[event.type] : event.type,
    event.occurred_at ?? null
  )
  item.status = meta.status
  item.status_label = meta.label
  item.attention = meta.status === 'warning'
  const actor = String(event.actor ?? '').trim()
  item.subtitle = [
    known ? '' : '未识别事件类型（原始事件已保留）',
    actor ? `actor ${actor}` : ''
  ]
    .filter(Boolean)
    .join(' · ')
  item.refs = payload_refs(payload)
  return item
}

/**
 * 把事件投影为时间线卡片（纯函数）。
 *
 * 合并规则（不丢事件）：
 *   - tool_call_started / tool_call_blocked / tool_result_recorded 按 tool_call_id
 *     （缺失时按 step_order+tool）合并为一张工具卡；拦截/失败优先；
 *   - task_step_started / task_step_finished 按 step_order 合并为步骤卡；
 *   - permission_requested / permission_decided 按 request_id 合并为权限卡；
 *   - 其余事件一事件一卡（校验/checkpoint/完成判定/错误/通用）。
 *
 * 工具卡参数/结果/耗时只从传入的 TaskStep（按 step_order 关联）或事件 payload.duration_ms 取；
 * 缺失保持 null（组件渲染骨架与「—」），不造耗时、不造步骤。
 */
export function project_trace(events: EventItem[], steps: TraceStepSource[] = []): TraceItem[] {
  const step_map = new Map<number, TraceStepSource>()
  for (const step of steps) {
    const order = Number(step.step_order)
    if (Number.isFinite(order)) step_map.set(order, step)
  }

  const accs: TraceAcc[] = []
  const tool_index = new Map<string, TraceAcc>()
  const step_index = new Map<number, TraceAcc>()
  const permission_index = new Map<string, TraceAcc>()

  order_events_for_display(events).forEach((event, index) => {
    const payload = payload_of(event)
    const time = event_time_ms(event)

    switch (event.type) {
      case 'tool_call_started':
      case 'tool_call_blocked':
      case 'tool_result_recorded': {
        const tool = text_of(payload, 'tool')
        const order = number_of(payload, 'step_order')
        const call_id = text_of(payload, 'tool_call_id')
        const key = call_id ? `call:${call_id}` : `order:${order ?? '?'}:${tool ?? '?'}`
        let acc = tool_index.get(key)
        if (!acc) {
          acc = append_acc(
            accs,
            index,
            time,
            make_item(`tool:${key}`, 'tool', event.type, tool ? `工具 · ${tool}` : '工具调用', event.occurred_at ?? null)
          )
          tool_index.set(key, acc)
        }
        acc.events.push(event)
        latest_time(acc, time)
        return
      }

      case 'task_step_started':
      case 'task_step_finished': {
        const order = number_of(payload, 'step_order')
        if (order == null) {
          const item = generic_item(event, event_key(event))
          accs.push({ order: index, time, item, events: [event] })
          return
        }
        let acc = step_index.get(order)
        if (!acc) {
          acc = append_acc(
            accs,
            index,
            time,
            make_item(`step:${order}`, 'step', event.type, `步骤 ${order}`, event.occurred_at ?? null)
          )
          step_index.set(order, acc)
        }
        acc.events.push(event)
        latest_time(acc, time)
        return
      }

      case 'permission_requested':
      case 'permission_decided': {
        const request_id = text_of(payload, 'request_id')
        const key = request_id ?? event_key(event)
        let acc = permission_index.get(key)
        if (!acc) {
          acc = append_acc(
            accs,
            index,
            time,
            make_item(`permission:${key}`, 'permission', event.type, '权限请求', event.occurred_at ?? null)
          )
          permission_index.set(key, acc)
        }
        acc.events.push(event)
        latest_time(acc, time)
        return
      }

      case 'verification_result': {
        const item = verification_item(event, event_key(event))
        accs.push({ order: index, time, item, events: [event] })
        return
      }

      case 'checkpoint_saved':
      case 'checkpoint_resumed': {
        const item = checkpoint_item(event, event_key(event))
        accs.push({ order: index, time, item, events: [event] })
        return
      }

      case 'completion_decided': {
        const item = completion_item(event, event_key(event))
        accs.push({ order: index, time, item, events: [event] })
        return
      }

      case 'error_raised': {
        const item = error_item(event, event_key(event))
        accs.push({ order: index, time, item, events: [event] })
        return
      }

      default: {
        const item = generic_item(event, event_key(event))
        accs.push({ order: index, time, item, events: [event] })
      }
    }
  })

  for (const acc of accs) {
    if (acc.item.kind === 'tool') finalize_tool(acc, step_map)
    else if (acc.item.kind === 'step') finalize_step(acc, step_map)
    else if (acc.item.kind === 'permission') finalize_permission(acc)
  }

  return accs
    .sort((a, b) => {
      const at = a.time ?? Number.MAX_SAFE_INTEGER
      const bt = b.time ?? Number.MAX_SAFE_INTEGER
      if (at !== bt) return at - bt
      return a.order - b.order
    })
    .map((acc) => acc.item)
}

/** 失败/拒绝/未验证/需注意的条数（用于完成折叠判定与外露摘要） */
export function trace_attention_count(items: TraceItem[]): number {
  return items.filter((item) => item.attention).length
}

/**
 * 按 agent 过滤（worker 下钻）：事件 agent_id 为空时保留（无法归属，不丢证据），
 * 非空时必须与目标 agent 一致。任务端点本身已按 task_id 过滤，这里是防御性二次校验。
 */
export function filter_events_by_agent(
  events: EventItem[],
  agent_id: number | null | undefined
): EventItem[] {
  if (agent_id == null) return events
  const target = Number(agent_id)
  if (!Number.isFinite(target)) return events
  return events.filter((event) => event.agent_id == null || Number(event.agent_id) === target)
}

/* -------------------------------------------------------------------------- */
/* 错误描述（降级条文案；不抛给聊天）                                          */
/* -------------------------------------------------------------------------- */

export function describe_event_error(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === 404 || error.code === 40401) {
      return '事件接口不存在或任务不可见（404）'
    }
    if (error.code === 400 || error.code === 40001) {
      return '事件查询被拒绝（400）'
    }
    if (error.code === 401 || error.code === 40101) {
      return '未登录或登录已过期（401）'
    }
    return error.message || `事件接口错误（${error.code}）`
  }
  if (error instanceof Error && error.message) return error.message
  return '事件加载失败'
}

function normalize_task_id(task_id: number | null | undefined): number | null {
  const id = Number(task_id)
  return Number.isFinite(id) && id > 0 ? Math.trunc(id) : null
}

/* -------------------------------------------------------------------------- */
/* Pinia store                                                                 */
/* -------------------------------------------------------------------------- */

export const useEventTraceStore = defineStore('eventTrace', () => {
  /** task_id → 该任务的事件流状态（互不覆盖，供主任务与 worker 下钻共用） */
  const streams = ref<Record<number, TraceStreamState>>({})
  /** 右栏当前任务（Dashboard 接线）；只影响自动刷新，不限制读取其它 task 的状态 */
  const active_task_id = ref<number | null>(null)
  /**
   * 请求代际：reset/切任务时递增，迟到响应按代际丢弃。
   * （Pinia ref 会把写入的普通对象包成响应式 proxy，不能用对象身份做判等。）
   */
  const request_generation = new Map<number, number>()

  function bump_generation(task_id: number): number {
    const next = (request_generation.get(task_id) ?? 0) + 1
    request_generation.set(task_id, next)
    return next
  }

  function ensure(task_id: number): TraceStreamState {
    const existing = streams.value[task_id]
    if (existing) return existing
    const created = create_stream_state(task_id)
    streams.value[task_id] = created
    return created
  }

  function state_of(task_id: number | null | undefined): TraceStreamState {
    const id = normalize_task_id(task_id)
    if (id == null) return EMPTY_STATE
    return streams.value[id] ?? EMPTY_STATE
  }

  /**
   * 拉一页事件（默认按 cursor 续拉，append + 去重）。
   * - 失败只置 degraded/error/retry_at，保留已加载事件（回退现有 WS/TaskStep 展示）；
   * - 末页后刷新使用合成尾游标；若服务端拒绝该游标，自动回退从头拉取一次（去重兜底）。
   */
  async function load(task_id: number, options: EventLoadOptions = {}): Promise<void> {
    const id = normalize_task_id(task_id)
    if (id == null) return
    const state = ensure(id)
    if (should_skip_request(state, Date.now(), options.force === true)) return
    if (options.more === true && !state.has_more) return

    const cursor = options.more === true ? state.cursor : next_request_cursor(state)
    const used_tail_cursor = options.more !== true && !state.cursor && cursor != null
    const limit = options.limit ?? EVENT_PAGE_LIMIT

    streams.value[id] = { ...state, loading: true, error: '' }
    const generation = bump_generation(id)

    try {
      let page: EventPageData
      try {
        page = await listTaskEvents(id, { after: cursor, limit })
      } catch (error) {
        if (used_tail_cursor && error instanceof ApiError && (error.code === 400 || error.code === 40001)) {
          // opaque 游标口径若变化：从头拉一页，merge 去重，不把降级留给用户
          page = await listTaskEvents(id, { after: null, limit })
        } else {
          throw error
        }
      }
      // 任务已切换/重置（代际变化）：丢弃迟到响应，避免写进新任务的事件流
      if (request_generation.get(id) !== generation) return
      const current = streams.value[id]
      if (!current) return
      streams.value[id] = apply_event_page(current, page)
    } catch (error) {
      if (request_generation.get(id) !== generation) return
      const current = streams.value[id]
      if (!current) return
      streams.value[id] = apply_event_error(current, describe_event_error(error))
    }
  }

  /** 加载更多（仅 next_cursor 非空时） */
  function load_more(task_id: number): Promise<void> {
    return load(task_id, { more: true })
  }

  /** 手动刷新（忽略降级冷却；按当前 cursor/尾游标续拉） */
  function refresh(task_id: number): Promise<void> {
    return load(task_id, { force: true })
  }

  /** 重置某个任务的事件流（任务切换/重试用） */
  function reset(task_id: number): void {
    const id = normalize_task_id(task_id)
    if (id == null) return
    bump_generation(id) // 使在途请求的迟到响应失效
    if (streams.value[id]) delete streams.value[id]
    if (active_task_id.value === id) active_task_id.value = null
  }

  /** Dashboard 选中任务：切换即重置旧任务 EventTrace 并加载新任务 */
  async function activate(task_id: number | null): Promise<void> {
    const id = normalize_task_id(task_id)
    if (id == null) {
      deactivate()
      return
    }
    if (active_task_id.value === id) {
      const state = streams.value[id]
      if (!state?.loaded_once && !state?.loading) await load(id)
      return
    }
    const previous = active_task_id.value
    if (previous != null && streams.value[previous]) {
      bump_generation(previous)
      delete streams.value[previous]
    }
    active_task_id.value = id
    await load(id)
  }

  /** 清空当前任务（新建会话/空态）：删除其事件流，避免下个任务看到旧 trace */
  function deactivate(): void {
    const previous = active_task_id.value
    if (previous != null && streams.value[previous]) {
      bump_generation(previous)
      delete streams.value[previous]
    }
    active_task_id.value = null
  }

  return {
    // state
    streams,
    active_task_id,
    // pure getters
    state_of,
    // actions
    load,
    load_more,
    refresh,
    reset,
    activate,
    deactivate
  }
})