/**
 * 本文件用途：canonical 事件只读查询 API client（WB-5 · 工作台事件 Trace UI）。
 * 依据契约：contracts/openapi/java-api.yaml#taskEvents / #sessionEvents（WB-3c，W-D8 已签）：
 *   - GET /api/v1/tasks/{task_id}/events
 *   - GET /api/v1/sessions/{session_id}/events
 *   查询参数：after（opaque next_cursor 原样回传）、limit（默认 100，1..500）、types（逗号分隔）。
 * 响应信封：{ code, message, data }，由 api/request.ts 统一拆包；data = { events, next_cursor }。
 * 真实性约束：
 *   - 只读消费；不新增 WS、不改后端/契约、不把 fixture 当真实后端；
 *   - 响应只做最小结构校验：data.events 缺失/不是数组视为接口异常（调用方降级），
 *     不把「请求失败」静默成「没有事件」；
 *   - 单条事件 type 缺失时保留为 unknown（未知类型交给通用卡渲染），不丢事件。
 */
import { http, type RequestOptions } from './request'

/* -------------------------------------------------------------------------- */
/* 类型（字段与 OpenAPI EventItem 一致，snake_case）                           */
/* -------------------------------------------------------------------------- */

/** canonical 事件（task_events 行；payload 只含引用/枚举，不承载正文） */
export interface EventItem {
  /** 幂等键 evt-<32hex>；可重复发生的运营事件为 null */
  event_id?: string | null
  /** 事件流 session:{session_id} / task:{task_id} */
  stream_id?: string | null
  /** per-stream 单调序号（canonical 行非空） */
  seq?: number | null
  /** 事件类型（contracts/events/canonical-events.yaml 已登记；未知类型保留原值） */
  type: string
  /** 上报方 user/system/python/java/agent/scheduler/watchdog */
  actor?: string | null
  /** 任务 ID（legacy 流/运营事件可能为空） */
  task_id?: number | null
  /** 会话 ID；legacy 无会话任务为 null */
  session_id?: string | null
  /** 运行 ID（可空） */
  run_id?: string | null
  /** 执行 Agent（Java 反查写入，可空） */
  agent_id?: number | null
  /** 关联 ID：run_id/request_id/card_id/client_message_id */
  correlation_id?: string | null
  /** 产生方时间（DB 本地时间，毫秒精度；仅作展示排序） */
  occurred_at?: string | null
  /** 事件专属字段（JSON 原样嵌套；解析失败时后端降级为字符串） */
  payload?: Record<string, unknown> | string | null
}

/** 分页响应 data（EventPageData） */
export interface EventPageData {
  events: EventItem[]
  /** 下一页游标；null 表示没有更多（空结果同样为 null） */
  next_cursor: string | null
}

/** 事件查询参数（与 W-D8 一致） */
export interface EventQuery {
  /** 上一页 next_cursor 原样回传；空=从头 */
  after?: string | null
  /** 每页条数（默认 100，范围 1..500） */
  limit?: number | null
  /** 逗号分隔的已登记事件类型；空=全部 */
  types?: string[] | null
}

/** 默认页大小（契约默认 100） */
export const EVENT_PAGE_LIMIT = 100
/** 服务端允许的最大页大小（W-D8：limit ≤ 500） */
export const EVENT_PAGE_LIMIT_MAX = 500

/* -------------------------------------------------------------------------- */
/* 纯适配函数（可单测；不发起请求）                                            */
/* -------------------------------------------------------------------------- */

function text_or_null(value: unknown): string | null {
  if (typeof value !== 'string') return null
  const text = value.trim()
  return text.length ? text : null
}

function number_or_null(value: unknown): number | null {
  if (value == null || value === '') return null
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

function normalize_payload(value: unknown): Record<string, unknown> | string | null {
  if (value == null) return null
  if (typeof value === 'string') return value
  if (typeof value === 'object' && !Array.isArray(value)) {
    return value as Record<string, unknown>
  }
  // canonical payload 只允许对象或（解析失败时的）原文字符串；其它形态不渲染
  return null
}

function normalize_event_item(row: unknown, index: number): EventItem {
  if (!row || typeof row !== 'object' || Array.isArray(row)) {
    throw new Error(`事件响应格式异常：第 ${index + 1} 条事件不是对象`)
  }
  const raw = row as Record<string, unknown>
  return {
    event_id: text_or_null(raw.event_id),
    stream_id: text_or_null(raw.stream_id),
    seq: number_or_null(raw.seq),
    type: text_or_null(raw.type) ?? 'unknown',
    actor: text_or_null(raw.actor),
    task_id: number_or_null(raw.task_id),
    session_id: text_or_null(raw.session_id),
    run_id: text_or_null(raw.run_id),
    agent_id: number_or_null(raw.agent_id),
    correlation_id: text_or_null(raw.correlation_id),
    occurred_at: text_or_null(raw.occurred_at),
    payload: normalize_payload(raw.payload)
  }
}

/**
 * 把统一信封里的 `data` 规范化为 EventPageData。
 *
 * 行为：
 *   - `data.events` 缺失/非数组 → 抛错（接口异常，调用方显示降级，不当空结果）；
 *   - 单条事件缺 type → 保留为 `unknown`（未知类型进通用卡，不丢事件）；
 *   - `next_cursor` 空串/空白 → null（与契约“无更多为 null”同义）。
 */
export function normalize_event_page(raw: unknown): EventPageData {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
    throw new Error('事件响应格式异常：data 不是对象')
  }
  const data = raw as { events?: unknown; next_cursor?: unknown }
  if (!Array.isArray(data.events)) {
    throw new Error('事件响应格式异常：data.events 不是数组')
  }
  const events = data.events.map((row, index) => normalize_event_item(row, index))
  const next_cursor =
    typeof data.next_cursor === 'string' && data.next_cursor.trim().length
      ? data.next_cursor.trim()
      : null
  return { events, next_cursor }
}

/**
 * 构造查询参数：只带非空值；limit 夹到 1..500；types 去空白、去重、逗号拼接。
 * 说明：夹取而不是原样越界，避免前端把 0/501 打到服务端换 400（服务端仍会独立校验）。
 */
export function build_event_query(query: EventQuery = {}): Record<string, string | number> {
  const params: Record<string, string | number> = {}
  const after = typeof query.after === 'string' ? query.after.trim() : ''
  if (after) params.after = after
  const limit = Number(query.limit)
  if (Number.isFinite(limit) && limit > 0) {
    params.limit = Math.min(EVENT_PAGE_LIMIT_MAX, Math.max(1, Math.round(limit)))
  }
  if (Array.isArray(query.types)) {
    const types: string[] = []
    for (const item of query.types) {
      const name = String(item ?? '').trim()
      if (name && !types.includes(name)) types.push(name)
    }
    if (types.length) params.types = types.join(',')
  }
  return params
}

/* -------------------------------------------------------------------------- */
/* 请求（信封拆包由 request.ts 统一处理）                                      */
/* -------------------------------------------------------------------------- */

async function fetch_event_page(
  path: string,
  query: EventQuery,
  options: RequestOptions
): Promise<EventPageData> {
  const data = await http.get<unknown>(path, build_event_query(query), {
    // 事件接口不可用属于预期降级路径：不弹全局错误提示，由面板显示降级条
    silent: true,
    ...options
  })
  return normalize_event_page(data)
}

/** 读取任务 canonical 事件（按 task_id 过滤；只读） */
export function listTaskEvents(
  task_id: number,
  query: EventQuery = {},
  options: RequestOptions = {}
): Promise<EventPageData> {
  return fetch_event_page(
    `/api/v1/tasks/${encodeURIComponent(String(task_id))}/events`,
    query,
    options
  )
}

/** 读取会话 canonical 事件（按 session_id 过滤；只读） */
export function listSessionEvents(
  session_id: string,
  query: EventQuery = {},
  options: RequestOptions = {}
): Promise<EventPageData> {
  return fetch_event_page(
    `/api/v1/sessions/${encodeURIComponent(session_id)}/events`,
    query,
    options
  )
}