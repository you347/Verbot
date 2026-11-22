/**
 * 本文件用途：WB-5 事件 Trace 纯 reducer / 投影 / store 单测。
 * 依据：WB-3c 事件契约（EventItem/EventPageData）、WB-3d canonical payload、W-D9。
 * 边界：
 *   - 所有事件均为 **FIXTURE（手工构造的契约样本）**，不是真实任务/后端数据；
 *   - store 用例通过 vi.mock 桩掉 HTTP adapter，只验证游标/去重/降级逻辑；
 *   - 不 import 任何 .vue（组件行为由源码门禁与 G-B2 真后端 E2E 覆盖）。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ApiError } from '@/api/request'
import type { EventItem, EventPageData } from '@/api/events'
import {
  apply_event_error,
  apply_event_page,
  cursor_of_event,
  create_stream_state,
  describe_event_error,
  event_key,
  filter_events_by_agent,
  merge_events,
  next_request_cursor,
  project_trace,
  should_skip_request,
  trace_attention_count,
  TRACE_RETRY_COOLDOWN_MS,
  type TraceStepSource
} from '@/stores/eventTrace'

vi.mock('@/api/events', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/events')>()
  return { ...actual, listTaskEvents: vi.fn() }
})

import { listTaskEvents } from '@/api/events'
import { useEventTraceStore } from '@/stores/eventTrace'

const mocked_list = vi.mocked(listTaskEvents)

let fixture_seq = 0

/** FIXTURE：构造一条 canonical 事件样本（非真实后端数据） */
function evt(type: string, overrides: Partial<EventItem> = {}): EventItem {
  fixture_seq += 1
  return {
    event_id: `evt-${String(fixture_seq).padStart(32, '0')}`,
    stream_id: 'session:s-1',
    seq: fixture_seq,
    type,
    actor: 'python',
    task_id: 7,
    session_id: 's-1',
    occurred_at: `2026-11-22T12:00:${String(fixture_seq).padStart(2, '0')}`,
    payload: {},
    ...overrides
  }
}

const STEPS: TraceStepSource[] = [
  {
    id: 11,
    step_order: 1,
    description: '读取配置',
    status: 'done',
    duration_ms: 1250,
    input_params: { path: 'a.txt' },
    output_result: 'ok',
    tool_used: 'file_read'
  }
]

beforeEach(() => {
  fixture_seq = 0
  mocked_list.mockReset()
})

/* -------------------------------------------------------------------------- */
/* 纯 reducer                                                                  */
/* -------------------------------------------------------------------------- */

describe('WB-5 eventTrace · 去重/游标/分页 reducer', () => {
  it('event_key：优先 event_id；event_id 为 null 时退回 (stream_id, seq)', () => {
    expect(event_key(evt('created', { event_id: 'evt-abc' }))).toBe('id:evt-abc')
    const no_id = evt('created', { event_id: null, stream_id: 'task:7', seq: 3 })
    expect(event_key(no_id)).toBe('seq:task:7:3')
  })

  it('merge_events：按 event_id 去重；null event_id 按 stream+seq 去重；不修改入参', () => {
    const first = evt('created', { event_id: 'evt-1', seq: 1 })
    const duplicate = evt('created', { event_id: 'evt-1', seq: 99 })
    const no_id_a = evt('queued', { event_id: null, stream_id: 'task:7', seq: 2 })
    const no_id_b = evt('queued', { event_id: null, stream_id: 'task:7', seq: 2 })
    const incoming = [duplicate, no_id_a, no_id_b, evt('run_started', { event_id: 'evt-2', seq: 3 })]
    const existing = [first, no_id_a]
    const merged = merge_events(existing, incoming)
    expect(merged.map((event) => event.event_id)).toEqual(['evt-1', null, 'evt-2'])
    expect(existing).toHaveLength(2)
  })

  it('cursor_of_event：与 WB-3c 报告给出的编码对拍', () => {
    expect(cursor_of_event(evt('created', { stream_id: 'session:s-1', seq: 2 }))).toBe(
      'c2Vzc2lvbjpzLTE6Mg'
    )
    expect(cursor_of_event(evt('created', { stream_id: 'task:123', seq: 7 }))).toBe(
      'dGFzazoxMjM6Nw'
    )
    expect(cursor_of_event(evt('created', { stream_id: '', seq: 1 }))).toBeNull()
    expect(cursor_of_event(evt('created', { seq: 0 }))).toBeNull()
  })

  it('next_request_cursor：优先服务端 cursor；末页用最后一条事件合成尾游标', () => {
    const state = create_stream_state(7)
    expect(next_request_cursor(state)).toBeNull()

    const with_events = apply_event_page(state, {
      events: [evt('created', { stream_id: 'session:s-1', seq: 5 })],
      next_cursor: null
    })
    expect(with_events.has_more).toBe(false)
    expect(next_request_cursor(with_events)).toBe(cursor_of_event(with_events.events[0]))

    const with_cursor = { ...with_events, cursor: 'server-cursor' }
    expect(next_request_cursor(with_cursor)).toBe('server-cursor')
  })

  it('apply_event_page：追加+推进 cursor+清空降级；重复页不重复入列', () => {
    let state = create_stream_state(7)
    state = apply_event_error(state, 'down')
    expect(state.degraded).toBe(true)

    const page1 = { events: [evt('created', { event_id: 'evt-1' })], next_cursor: 'c1' }
    state = apply_event_page(state, page1)
    expect(state.events).toHaveLength(1)
    expect(state.cursor).toBe('c1')
    expect(state.has_more).toBe(true)
    expect(state.loaded_once).toBe(true)
    expect(state.degraded).toBe(false)
    expect(state.error).toBe('')
    expect(state.retry_at).toBe(0)

    state = apply_event_page(state, {
      events: [page1.events[0], evt('run_started', { event_id: 'evt-2' })],
      next_cursor: null
    })
    expect(state.events.map((event) => event.event_id)).toEqual(['evt-1', 'evt-2'])
    expect(state.has_more).toBe(false)
  })

  it('apply_event_error：保留已加载事件与 cursor，只置降级与冷却', () => {
    let state = apply_event_page(create_stream_state(7), {
      events: [evt('created')],
      next_cursor: 'c1'
    })
    const now = 1_000_000
    state = apply_event_error(state, '事件接口不存在或任务不可见（404）', now)
    expect(state.events).toHaveLength(1)
    expect(state.cursor).toBe('c1')
    expect(state.degraded).toBe(true)
    expect(state.loading).toBe(false)
    expect(state.retry_at).toBe(now + TRACE_RETRY_COOLDOWN_MS)
    expect(state.error).toContain('404')
  })

  it('should_skip_request：loading 跳过；冷却内自动请求跳过；force / 冷却后可请求', () => {
    const base = create_stream_state(7)
    expect(should_skip_request({ ...base, loading: true }, 0, true)).toBe(true)
    const degraded = apply_event_error(base, 'down', 1000)
    expect(should_skip_request(degraded, 1000)).toBe(true)
    expect(should_skip_request(degraded, 1000 + TRACE_RETRY_COOLDOWN_MS - 1)).toBe(true)
    expect(should_skip_request(degraded, 1000 + TRACE_RETRY_COOLDOWN_MS)).toBe(false)
    expect(should_skip_request(degraded, 1000, true)).toBe(false)
  })

  it('describe_event_error：404/400/401 与普通错误有稳定降级文案', () => {
    expect(describe_event_error(new ApiError(40401, '任务不存在'))).toContain('404')
    expect(describe_event_error(new ApiError(40001, 'bad cursor'))).toContain('400')
    expect(describe_event_error(new ApiError(40101, 'token'))).toContain('401')
    expect(describe_event_error(new Error('network down'))).toBe('network down')
  })
})

/* -------------------------------------------------------------------------- */
/* 投影                                                                        */
/* -------------------------------------------------------------------------- */

describe('WB-5 eventTrace · 事件 → 时间线卡片投影（FIXTURE）', () => {
  it('工具 + 步骤 + 权限 + 校验 + checkpoint + 完成判定 + 未知类型全部有卡，不丢事件', () => {
    const events: EventItem[] = [
      evt('task_step_started', {
        occurred_at: '2026-11-22T12:00:01',
        payload: { step_order: 1, status: 'executing', tool: 'file_read' }
      }),
      evt('tool_call_started', {
        occurred_at: '2026-11-22T12:00:02',
        payload: { step_order: 1, tool: 'file_read', tool_call_id: 'call-1' }
      }),
      evt('permission_requested', {
        occurred_at: '2026-11-22T12:00:03',
        payload: { request_id: 'req-1', tool: 'file_write', risk: 'high' }
      }),
      evt('permission_decided', {
        occurred_at: '2026-11-22T12:00:04',
        payload: { request_id: 'req-1', tool: 'file_write', decision: 'allow_once' }
      }),
      evt('task_step_finished', {
        occurred_at: '2026-11-22T12:00:05',
        payload: { step_order: 1, status: 'done', tool: 'file_read', duration_ms: 1250 }
      }),
      evt('verification_result', {
        occurred_at: '2026-11-22T12:00:06',
        payload: {
          step_order: 1,
          tool: 'file_read',
          tool_call_id: 'call-1',
          mode: 'readonly',
          status: 'verified',
          blocks_completion: false
        }
      }),
      evt('checkpoint_saved', {
        occurred_at: '2026-11-22T12:00:07',
        payload: { thread_id: 'thread-1', node: 'clarify', interrupted: true }
      }),
      evt('completion_decided', {
        occurred_at: '2026-11-22T12:00:08',
        payload: { completed: true, blockers_count: 0 }
      }),
      evt('mystery_event', {
        occurred_at: '2026-11-22T12:00:09',
        payload: { foo: 'bar', token: 'secret', content: 'raw', nested: { a: 1 }, list: ['a', 'b'] }
      })
    ]

    const items = project_trace(events, STEPS)
    // 3 类工具事件合并 1 张工具卡；2 类步骤事件合并 1 张步骤卡；权限请求/决定合并 1 张
    expect(items).toHaveLength(7)
    expect(items.map((item) => item.kind)).toEqual([
      'step',
      'tool',
      'permission',
      'verification',
      'checkpoint',
      'completion',
      'generic'
    ])

    const tool = items.find((item) => item.kind === 'tool')!
    expect(tool.tool).toBe('file_read')
    expect(tool.status).toBe('done')
    expect(tool.status_label).toBe('已完成')
    expect(tool.duration_ms).toBe(1250)
    expect(tool.step?.input_params).toEqual({ path: 'a.txt' })
    expect(tool.step?.output_result).toBe('ok')
    expect(tool.subtitle).toContain('读取配置')

    const step = items.find((item) => item.kind === 'step')!
    expect(step.status).toBe('done')
    expect(step.duration_ms).toBe(1250)
    expect(step.tool).toBe('file_read')

    const permission = items.find((item) => item.kind === 'permission')!
    expect(permission.status).toBe('done')
    expect(permission.status_label).toBe('允许一次')
    expect(permission.refs.some((ref) => ref.label === 'request_id' && ref.value === 'req-1')).toBe(
      true
    )

    const verification = items.find((item) => item.kind === 'verification')!
    expect(verification.status).toBe('done')
    expect(verification.status_label).toBe('通过')
    expect(verification.attention).toBe(false)

    const checkpoint = items.find((item) => item.kind === 'checkpoint')!
    expect(checkpoint.status_label).toBe('已保存')
    expect(checkpoint.subtitle).toContain('等待恢复')

    const completion = items.find((item) => item.kind === 'completion')!
    expect(completion.status_label).toBe('判定完成')
    expect(completion.attention).toBe(false)

    const unknown = items.find((item) => item.kind === 'generic')!
    expect(unknown.title).toBe('mystery_event')
    expect(unknown.subtitle).toContain('未识别事件类型')
    const labels = unknown.refs.map((ref) => ref.label)
    expect(labels).toContain('foo')
    expect(labels).toContain('list')
    // 敏感/正文字段永不上屏
    expect(labels).not.toContain('token')
    expect(labels).not.toContain('content')
    expect(labels).not.toContain('nested')
  })

  it('工具缺 TaskStep：只留骨架（无参数/结果/耗时，duration=null），不造数', () => {
    const items = project_trace([
      evt('tool_call_started', {
        occurred_at: '2026-11-22T12:00:01',
        payload: { step_order: 9, tool: 'shell_exec', tool_call_id: 'call-x' }
      })
    ])
    expect(items).toHaveLength(1)
    expect(items[0].kind).toBe('tool')
    expect(items[0].step).toBeNull()
    expect(items[0].duration_ms).toBeNull()
    expect(items[0].status).toBe('running')
    expect(items[0].subtitle).toContain('call-x')
  })

  it('工具被拦截：blocked 优先于 TaskStep completed，reason_code 外露', () => {
    const steps: TraceStepSource[] = [
      { step_order: 2, status: 'done', duration_ms: 10, tool_used: 'shell_exec' }
    ]
    const items = project_trace(
      [
        evt('tool_call_started', {
          payload: { step_order: 2, tool: 'shell_exec', tool_call_id: 'call-b' }
        }),
        evt('tool_call_blocked', {
          payload: {
            step_order: 2,
            tool: 'shell_exec',
            tool_call_id: 'call-b',
            reason_code: 'policy_deny'
          }
        })
      ],
      steps
    )
    expect(items).toHaveLength(1)
    expect(items[0].status).toBe('denied')
    expect(items[0].status_label).toContain('policy_deny')
    expect(items[0].attention).toBe(true)
  })

  it('权限：deny/timeout/仅请求未决定 的状态与文案', () => {
    const denied = project_trace([
      evt('permission_requested', { payload: { request_id: 'r1', tool: 'shell_exec', risk: 'high' } }),
      evt('permission_decided', { payload: { request_id: 'r1', tool: 'shell_exec', decision: 'deny' } })
    ])
    expect(denied).toHaveLength(1)
    expect(denied[0].status).toBe('denied')
    expect(denied[0].attention).toBe(true)

    const timeout = project_trace([
      evt('permission_decided', { payload: { request_id: 'r2', tool: 'shell_exec', decision: 'timeout' } })
    ])
    expect(timeout[0].status).toBe('failed')
    expect(timeout[0].status_label).toContain('超时')
    expect(timeout[0].attention).toBe(true)

    const pending = project_trace([
      evt('permission_requested', { payload: { request_id: 'r3', tool: 'shell_exec', risk: 'medium' } })
    ])
    expect(pending[0].status).toBe('pending')
    expect(pending[0].status_label).toBe('等待决定')
  })

  it('校验徽标：verified/failed/unverified/skipped', () => {
    const items = project_trace([
      evt('verification_result', { payload: { step_order: 1, tool: 't', status: 'verified' } }),
      evt('verification_result', { payload: { step_order: 2, tool: 't', status: 'failed' } }),
      evt('verification_result', { payload: { step_order: 3, tool: 't', status: 'unverified' } }),
      evt('verification_result', { payload: { step_order: 4, tool: 't', status: 'skipped' } })
    ])
    expect(items.map((item) => item.status_label)).toEqual(['通过', '失败', '未验证', '跳过'])
    expect(items.map((item) => item.attention)).toEqual([false, true, true, false])
    expect(trace_attention_count(items)).toBe(2)
  })

  it('checkpoint resumed / 完成判定失败 / error_raised：状态与引用正确', () => {
    const items = project_trace([
      evt('checkpoint_resumed', {
        payload: { thread_id: 'thread-1', resume_kind: 'clarify' }
      }),
      evt('completion_decided', { payload: { completed: false, blockers_count: 2 } }),
      evt('error_raised', {
        payload: {
          phase: 'execute',
          error_code: 'E_EXEC',
          error_class: 'RuntimeError',
          message_chars: 42,
          message_sha256: 'abcdef0123456789'
        }
      })
    ])
    const resumed = items.find((item) => item.kind === 'checkpoint')!
    expect(resumed.status_label).toBe('已恢复')
    expect(resumed.title).toContain('clarify')

    const completion = items.find((item) => item.kind === 'completion')!
    expect(completion.status).toBe('failed')
    expect(completion.status_label).toBe('未完成')
    expect(completion.subtitle).toContain('2')

    const error = items.find((item) => item.kind === 'error')!
    expect(error.status).toBe('failed')
    expect(error.attention).toBe(true)
    expect(error.title).toContain('RuntimeError')
    expect(error.refs.map((ref) => ref.label)).toContain('message_sha256')
    // 只展示长度/hash，不含正文
    expect(error.refs.map((ref) => ref.label)).not.toContain('message')
  })

  it('worker 过滤：agent_id 为空的事件保留，非空必须匹配', () => {
    const events = [
      evt('task_step_started', { agent_id: 3 }),
      evt('task_step_started', { agent_id: null }),
      evt('task_step_started', { agent_id: 4 })
    ]
    expect(filter_events_by_agent(events, 3)).toHaveLength(2)
    expect(filter_events_by_agent(events, null)).toHaveLength(3)
  })
})

/* -------------------------------------------------------------------------- */
/* Pinia store（HTTP 已 mock）                                                 */
/* -------------------------------------------------------------------------- */

function page(events: EventItem[], next_cursor: string | null): EventPageData {
  return { events, next_cursor }
}

describe('WB-5 eventTrace store · cursor / 去重 / 任务切换 / 降级（FIXTURE）', () => {
  it('cursor 续拉：第二页 after=第一页 next_cursor，重复 event_id 不重复入列', async () => {
    setActivePinia(createPinia())
    const store = useEventTraceStore()
    const first = evt('created', { event_id: 'evt-1', seq: 1 })
    const second = evt('run_started', { event_id: 'evt-2', seq: 2 })

    mocked_list.mockResolvedValueOnce(page([first], 'c1'))
    await store.load(7)
    expect(mocked_list).toHaveBeenCalledWith(7, { after: null, limit: 100 })
    expect(store.state_of(7).has_more).toBe(true)

    mocked_list.mockResolvedValueOnce(page([first, second], null))
    await store.load(7)
    expect(mocked_list).toHaveBeenLastCalledWith(7, { after: 'c1', limit: 100 })
    expect(store.state_of(7).events.map((event) => event.event_id)).toEqual(['evt-1', 'evt-2'])
    expect(store.state_of(7).has_more).toBe(false)

    // 无更多时 load_more 不再请求
    const calls_before = mocked_list.mock.calls.length
    await store.load_more(7)
    expect(mocked_list.mock.calls.length).toBe(calls_before)
  })

  it('末页刷新：用最后一条事件合成尾游标续拉（不从头重拉）', async () => {
    setActivePinia(createPinia())
    const store = useEventTraceStore()
    const first = evt('created', { stream_id: 'session:s-1', seq: 2, event_id: 'evt-1' })
    mocked_list.mockResolvedValueOnce(page([first], null))
    await store.load(7)

    mocked_list.mockResolvedValueOnce(page([], null))
    await store.load(7)
    expect(mocked_list).toHaveBeenLastCalledWith(7, {
      after: 'c2Vzc2lvbjpzLTE6Mg',
      limit: 100
    })
  })

  it('任务切换重置：activate 新任务会清掉旧任务的事件流', async () => {
    setActivePinia(createPinia())
    const store = useEventTraceStore()
    mocked_list.mockResolvedValue(page([evt('created', { event_id: 'evt-a' })], null))

    await store.activate(7)
    expect(store.state_of(7).loaded_once).toBe(true)
    expect(store.active_task_id).toBe(7)

    await store.activate(8)
    expect(store.active_task_id).toBe(8)
    expect(store.state_of(7).loaded_once).toBe(false) // 已重置为空态
    expect(store.state_of(7).events).toHaveLength(0)
  })

  it('接口失败：保留已加载事件并置降级；冷却内自动刷新跳过，force/冷却后可重试', async () => {
    setActivePinia(createPinia())
    const store = useEventTraceStore()
    mocked_list.mockResolvedValueOnce(page([evt('created', { event_id: 'evt-1' })], 'c1'))
    await store.load(7)

    mocked_list.mockRejectedValueOnce(new Error('network down'))
    await store.load(7)
    const degraded = store.state_of(7)
    expect(degraded.degraded).toBe(true)
    expect(degraded.error).toBe('network down')
    expect(degraded.events).toHaveLength(1)
    expect(degraded.cursor).toBe('c1')

    const calls_after_failure = mocked_list.mock.calls.length
    await store.load(7) // 冷却内：跳过
    expect(mocked_list.mock.calls.length).toBe(calls_after_failure)

    mocked_list.mockResolvedValueOnce(page([], null))
    await store.refresh(7) // force
    expect(mocked_list.mock.calls.length).toBe(calls_after_failure + 1)
    expect(store.state_of(7).degraded).toBe(false)
  })

  it('loading 可见；迟到响应不会覆盖已重置的任务', async () => {
    setActivePinia(createPinia())
    const store = useEventTraceStore()
    let resolve_page!: (value: EventPageData) => void
    mocked_list.mockReturnValueOnce(
      new Promise<EventPageData>((resolve) => {
        resolve_page = resolve
      })
    )
    const pending = store.load(7)
    expect(store.state_of(7).loading).toBe(true)

    // 请求未返回时切换任务（reset 删除该流）→ 迟到响应被丢弃
    store.reset(7)
    resolve_page(page([evt('created')], null))
    await pending
    expect(store.state_of(7).loaded_once).toBe(false)
    expect(store.state_of(7).events).toHaveLength(0)
  })
})