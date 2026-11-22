/**
 * 本文件用途：WB-5 事件 API adapter 单测（纯函数 + HTTP 适配）。
 * 依据：WB-3c 已签契约（contracts/openapi/java-api.yaml#taskEvents / #sessionEvents，W-D8）。
 * 边界：
 *   - 本文件中的事件对象全部是 **FIXTURE（手工构造的契约样本）**，不是真实后端响应；
 *   - 不发真实网络请求（http.get 被 spy 拦截），不冒充真后端/真任务验收。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { http } from '@/api/request'
import {
  build_event_query,
  listSessionEvents,
  listTaskEvents,
  normalize_event_page,
  type EventItem
} from '@/api/events'

/** FIXTURE（契约样本）：字段按 OpenAPI EventItem 构造，不对应任何真实任务 */
const FIXTURE_EVENT: EventItem = {
  event_id: 'evt-0123456789abcdef0123456789abcdef',
  stream_id: 'session:s-1',
  seq: 42,
  type: 'tool_call_started',
  actor: 'python',
  task_id: 123,
  session_id: 's-1',
  run_id: 'run-1',
  agent_id: 7,
  correlation_id: 'call-1',
  occurred_at: '2026-11-22T12:00:00',
  payload: { step_order: 3, tool: 'file_write', tool_call_id: 'call-1' }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('WB-5 events API · build_event_query', () => {
  it('空查询不带参数（服务端默认 100 条）', () => {
    expect(build_event_query()).toEqual({})
    expect(build_event_query({ after: '   ', limit: null, types: [] })).toEqual({})
  })

  it('after 去空白原样回传；limit 夹到 1..500；types 去空白/去重/逗号拼接', () => {
    expect(
      build_event_query({
        after: ' c2Vzc2lvbjpzLTE6Mg ',
        limit: 20,
        types: ['tool_call_started', ' tool_call_started ', '', 'permission_decided']
      })
    ).toEqual({
      after: 'c2Vzc2lvbjpzLTE6Mg',
      limit: 20,
      types: 'tool_call_started,permission_decided'
    })
    expect(build_event_query({ limit: 501 }).limit).toBe(500)
    expect(build_event_query({ limit: 3.6 }).limit).toBe(4)
    // 0/负数不传：交给服务端默认值，避免前端把非法 limit 打到服务端换 400
    expect(build_event_query({ limit: 0 }).limit).toBeUndefined()
    expect(build_event_query({ limit: -1 }).limit).toBeUndefined()
  })
})

describe('WB-5 events API · normalize_event_page', () => {
  it('合法页：事件字段原样保留、next_cursor 原样返回', () => {
    const page = normalize_event_page({ events: [FIXTURE_EVENT], next_cursor: 'cursor-2' })
    expect(page.next_cursor).toBe('cursor-2')
    expect(page.events).toHaveLength(1)
    expect(page.events[0]).toMatchObject({
      event_id: FIXTURE_EVENT.event_id,
      stream_id: 'session:s-1',
      seq: 42,
      type: 'tool_call_started',
      task_id: 123,
      payload: FIXTURE_EVENT.payload
    })
  })

  it('空结果：events=[]、next_cursor=null', () => {
    expect(normalize_event_page({ events: [], next_cursor: null })).toEqual({
      events: [],
      next_cursor: null
    })
    expect(normalize_event_page({ events: [], next_cursor: '   ' }).next_cursor).toBeNull()
  })

  it('结构异常（data/events 缺失或非数组、事件项不是对象）→ 抛错（调用方降级，不当空结果）', () => {
    expect(() => normalize_event_page(null)).toThrow(/data 不是对象/)
    expect(() => normalize_event_page({ next_cursor: null })).toThrow(/events 不是数组/)
    expect(() => normalize_event_page({ events: 'nope' })).toThrow(/events 不是数组/)
    expect(() => normalize_event_page({ events: [null] })).toThrow(/第 1 条事件不是对象/)
  })

  it('未知/缺失 type 保留为 unknown；字符串 payload 保留（后端解析失败降级形态）', () => {
    const page = normalize_event_page({
      events: [
        { event_id: null, stream_id: 'task:1', seq: 1, type: 'mystery_event' },
        { stream_id: 'task:1', seq: 2, payload: 'not-json' }
      ],
      next_cursor: null
    })
    expect(page.events[0].type).toBe('mystery_event')
    expect(page.events[1].type).toBe('unknown')
    expect(page.events[1].payload).toBe('not-json')
  })
})

describe('WB-5 events API · HTTP adapter（FIXTURE，非真后端）', () => {
  it('任务端点：路径 / 参数 / silent 降级口径', async () => {
    const spy = vi
      .spyOn(http, 'get')
      .mockResolvedValue({ events: [FIXTURE_EVENT], next_cursor: 'next-1' })

    const page = await listTaskEvents(42, {
      after: ' c1 ',
      limit: 20,
      types: ['tool_call_started', 'tool_call_started', ' permission_decided ']
    })

    expect(spy).toHaveBeenCalledWith(
      '/api/v1/tasks/42/events',
      { after: 'c1', limit: 20, types: 'tool_call_started,permission_decided' },
      { silent: true }
    )
    expect(page.next_cursor).toBe('next-1')
    expect(page.events[0].event_id).toBe(FIXTURE_EVENT.event_id)
  })

  it('会话端点：session_id 编码；无 cursor 时不带 after', async () => {
    const spy = vi.spyOn(http, 'get').mockResolvedValue({ events: [], next_cursor: null })
    await listSessionEvents('s 1/2')
    expect(spy).toHaveBeenCalledWith('/api/v1/sessions/s%201%2F2/events', {}, { silent: true })
  })

  it('异常响应（fixture 模拟接口漂移）→ reject，不会静默成空页', async () => {
    vi.spyOn(http, 'get').mockResolvedValue({ events: null, next_cursor: null })
    await expect(listTaskEvents(42)).rejects.toThrow(/events 不是数组/)
  })
})