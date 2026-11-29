// @vitest-environment node
/**
 * Real-WS E2E 的前端半场：仅在 gate_ws_reconnect_e2e.py 注入 fixture 时运行。
 *
 * 真源边界：fixture 来自隔离端口上的真实 Java/FastAPI/MySQL/Redis 与真实
 * websockets 客户端（取票→主动断线→新票重连→断线期 callback→HTTP 补拉）。
 * 本文件不伪造后端数据，使用真实 wsClient / WsStreamRegistry /
 * recoverRealtimeState / task / session / eventTrace stores；仅 HTTP adapter
 * 与 WebSocket 传输由 fixture/FakeWebSocket 驱动。浏览器 UI 不在覆盖范围。
 */
import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { PageResult } from '@/api/request'
import type { EventItem, EventPageData } from '@/api/events'
import type {
  ConversationMessage,
  PendingToolPermission,
  TaskDetail,
  TaskListItem
} from '@/api/task'
import type { SessionMessagesData } from '@/api/session'

vi.mock('@/api/wsTicket', () => ({ fetchWsTicket: vi.fn() }))

vi.mock('@/api/task', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/task')>()
  return {
    ...actual,
    getTask: vi.fn(),
    getPendingToolPermissions: vi.fn(),
    listTasks: vi.fn()
  }
})

vi.mock('@/api/session', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/session')>()
  return { ...actual, listSessionMessages: vi.fn() }
})

vi.mock('@/api/events', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/events')>()
  return { ...actual, listTaskEvents: vi.fn() }
})

import { fetchWsTicket } from '@/api/wsTicket'
import { getPendingToolPermissions, getTask, listTasks } from '@/api/task'
import { listSessionMessages } from '@/api/session'
import { listTaskEvents } from '@/api/events'
import {
  recoverRealtimeState,
  wsClient,
  wsSyncState,
  type WsEnvelope,
  type WsEventType
} from '@/ws/client'
import { event_key, useEventTraceStore } from '@/stores/eventTrace'
import { useSessionStore } from '@/stores/session'
import { useTaskStore } from '@/stores/task'

interface Snapshot {
  task: TaskDetail
  events: EventPageData
  messages: SessionMessagesData
  tasks: PageResult<TaskListItem>
}

interface LiveFixture {
  task_id: number
  session_id: string
  initial: Snapshot
  recovered: Snapshot
  gap_events: EventItem[]
  envelopes: {
    replay: WsEnvelope<unknown>
    duplicate: WsEnvelope<unknown>
    gap: WsEnvelope<unknown>
    seq_duplicate: WsEnvelope<unknown>
  }
  expected_seqs: number[]
}

const mocked_fetch_ticket = vi.mocked(fetchWsTicket)
const mocked_get_task = vi.mocked(getTask)
const mocked_pending = vi.mocked(getPendingToolPermissions)
const mocked_list_tasks = vi.mocked(listTasks)
const mocked_messages = vi.mocked(listSessionMessages)
const mocked_events = vi.mocked(listTaskEvents)
const fixture_path = process.env.VERBOT_WS_RECONNECT_FIXTURE?.trim() ?? ''
const live_it = fixture_path ? it : it.skip

class FakeWebSocket {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSING = 2
  static readonly CLOSED = 3
  static instances: FakeWebSocket[] = []

  url: string
  readyState = FakeWebSocket.CONNECTING
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null
  sent: string[] = []

  constructor(url: string | URL) {
    this.url = String(url)
    FakeWebSocket.instances.push(this)
  }

  send(data: string): void {
    this.sent.push(data)
  }

  open(): void {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.()
  }

  /** 模拟网络/对端主动关闭，触发 wsClient 的自动重连。 */
  serverClose(): void {
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.()
  }

  /** 模拟客户端主动断开 socket，但不走 wsClient.close() 的登出语义。 */
  close(): void {
    if (this.readyState === FakeWebSocket.CLOSED) return
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.()
  }

  message(envelope: WsEnvelope<unknown>): void {
    this.onmessage?.({ data: JSON.stringify(envelope) })
  }
}

function create_storage(): Storage {
  const data = new Map<string, string>()
  return {
    get length() { return data.size },
    clear: () => data.clear(),
    getItem: (key: string) => data.get(key) ?? null,
    key: (index: number) => [...data.keys()][index] ?? null,
    removeItem: (key: string) => { data.delete(key) },
    setItem: (key: string, value: string) => { data.set(key, String(value)) }
  }
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

async function settle(): Promise<void> {
  for (let i = 0; i < 12; i += 1) await Promise.resolve()
  await vi.advanceTimersByTimeAsync(0)
  for (let i = 0; i < 12; i += 1) await Promise.resolve()
}

function cursor_seq(after: string | null | undefined): number {
  if (!after) return 0
  const raw = Buffer.from(after, 'base64url').toString('utf8')
  return Number(raw.slice(raw.lastIndexOf(':') + 1))
}

afterEach(() => {
  wsClient.setRealtimeRecoveryHandler(async () => undefined)
  wsClient.close()
  vi.useRealTimers()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('V2-A6 real-WS reconnect fixture → frontend store recovery', () => {
  live_it('fresh ticket reconnect + canonical/task detail catch-up + event_id/seq dedupe + gap recovery', async () => {
    const fixture = JSON.parse(readFileSync(fixture_path, 'utf8')) as LiveFixture
    expect(fixture.expected_seqs.length).toBeGreaterThanOrEqual(8)

    setActivePinia(createPinia())
    vi.useFakeTimers()
    vi.clearAllMocks()
    vi.stubGlobal('WebSocket', FakeWebSocket)
    vi.stubGlobal('localStorage', create_storage())
    vi.stubGlobal('sessionStorage', create_storage())
    vi.stubEnv('VITE_WS_URL', 'ws://127.0.0.1:1/ws/agent_status')
    vi.stubEnv('VITE_API_BASE_URL', 'http://127.0.0.1:1')
    localStorage.setItem('verbot_token', 'fixture-jwt-not-used-by-mocked-http')
    FakeWebSocket.instances = []
    wsClient.close()
    wsSyncState.connection = 'idle'
    wsSyncState.phase = 'idle'
    wsSyncState.reason = ''
    wsSyncState.last_sync_at = null
    wsSyncState.error = ''

    let authority: 'initial' | 'recovered' | 'gap' = 'initial'
    const all_events = (): EventItem[] => {
      if (authority === 'initial') return fixture.initial.events.events
      if (authority === 'recovered') return fixture.recovered.events.events
      return [...fixture.recovered.events.events, ...fixture.gap_events]
    }
    const current_snapshot = (): Snapshot => {
      if (authority === 'initial') return fixture.initial
      if (authority === 'recovered') return fixture.recovered
      return { ...fixture.recovered, events: { events: all_events(), next_cursor: null } }
    }

    mocked_fetch_ticket
      .mockResolvedValueOnce({ ticket: 'fixture-ticket-1', expires_in: 60 })
      .mockResolvedValueOnce({ ticket: 'fixture-ticket-2', expires_in: 60 })
    mocked_get_task.mockImplementation(async () => clone(current_snapshot().task))
    mocked_pending.mockResolvedValue([] as PendingToolPermission[])
    mocked_list_tasks.mockImplementation(async () => clone(current_snapshot().tasks))
    mocked_messages.mockImplementation(async () => clone(current_snapshot().messages))
    mocked_events.mockImplementation(async (_task_id, query) => {
      const after = cursor_seq(query?.after)
      return {
        events: clone(all_events().filter((event) => Number(event.seq ?? 0) > after)),
        next_cursor: null
      }
    })

    const task_store = useTaskStore()
    const session_store = useSessionStore()
    const trace_store = useEventTraceStore()
    await task_store.fetchTaskDetail(fixture.task_id)
    session_store.current_session_id = fixture.session_id
    await trace_store.load(fixture.task_id)
    await settle()
    expect(task_store.current_task?.status).toBe('executing')
    expect(trace_store.state_of(fixture.task_id).events.map((event) => event.seq)).toEqual([1, 2])

    wsClient.setFullRestoreHandler(async () => undefined)
    wsClient.setRealtimeRecoveryHandler(recoverRealtimeState)
    wsClient.connect()
    await settle()
    expect(FakeWebSocket.instances).toHaveLength(1)
    FakeWebSocket.instances[0].open()
    await settle()
    expect(wsSyncState.phase).toBe('synced')

    // 主动断开真实 client 会走的 socket 层，验证自动取新票与重连编排。
    FakeWebSocket.instances[0].close()
    expect(wsClient.currentState).toBe('reconnecting')
    authority = 'recovered'
    await vi.advanceTimersByTimeAsync(1000)
    await settle()
    expect(mocked_fetch_ticket).toHaveBeenCalledTimes(2)
    expect(FakeWebSocket.instances).toHaveLength(2)
    expect(FakeWebSocket.instances[1].url).toContain('ticket=fixture-ticket-2')
    expect(FakeWebSocket.instances[1].url).not.toContain('fixture-ticket-1')
    FakeWebSocket.instances[1].open()
    await settle()

    expect(wsSyncState.phase).toBe('synced')
    expect(wsSyncState.reason).toBe('reconnect')
    expect(task_store.current_task?.status).toBe('done')
    expect(task_store.current_task?.steps).toHaveLength(2)
    expect(task_store.current_task?.steps.every((step) => step.status === 'done')).toBe(true)
    const recovered_trace = trace_store.state_of(fixture.task_id).events
    expect(recovered_trace.map((event) => event.seq)).toEqual(fixture.expected_seqs.slice(0, 6))
    expect(recovered_trace.filter((event) => event.type === 'message_assistant_committed')).toHaveLength(1)
    expect(session_store.messages.filter((message) => message.role === 'assistant')).toHaveLength(1)
    expect(session_store.tasks.find((task) => task.id === fixture.task_id)?.status).toBe('done')

    // 同 event_id 再放一次：WS 层只分发一次；把 seq 改成 99 也不能伪造缺口。
    const replay_handler = vi.fn()
    wsClient.on('message_assistant_committed' as WsEventType, replay_handler)
    FakeWebSocket.instances[1].message(fixture.envelopes.replay)
    await settle()
    expect(replay_handler).toHaveBeenCalledTimes(1)
    FakeWebSocket.instances[1].message(fixture.envelopes.duplicate)
    await settle()
    expect(replay_handler).toHaveBeenCalledTimes(1)
    expect(wsSyncState.reason).toBe('reconnect')

    // seq=N+2 先到：当前事件照常分发，N+1 由 canonical HTTP 补拉补齐。
    // 同 event_id 重放 + 同 seq 不同 event_id 都不得重复分发。
    authority = 'gap'
    const gap_handler = vi.fn()
    wsClient.on('cost_summarized' as WsEventType, gap_handler)
    FakeWebSocket.instances[1].message(fixture.envelopes.gap)
    await settle()
    expect(gap_handler).toHaveBeenCalledTimes(1)
    FakeWebSocket.instances[1].message(fixture.envelopes.gap)
    FakeWebSocket.instances[1].message(fixture.envelopes.seq_duplicate)
    await vi.advanceTimersByTimeAsync(300)
    await settle()

    expect(gap_handler).toHaveBeenCalledTimes(1)
    expect(wsSyncState.phase).toBe('synced')
    expect(wsSyncState.reason).toBe('gap:gap')
    const final_trace = trace_store.state_of(fixture.task_id).events
    expect(final_trace.map((event) => Number(event.seq))).toEqual(fixture.expected_seqs)
    expect(new Set(final_trace.map(event_key)).size).toBe(final_trace.length)
    expect(new Set(final_trace.map((event) => event.event_id)).size).toBe(final_trace.length)
    expect(final_trace.some((event) => event.type === 'message_ws_only')).toBe(true)
    expect(wsClient.streamStates.find((state) => state.stream_id === `session:${fixture.session_id}`)).toMatchObject({
      last_seq: fixture.expected_seqs.at(-1),
      gap: false,
      recovering: false,
      error: ''
    })
    expect(mocked_fetch_ticket).toHaveBeenCalledTimes(2)
  })
})
