/**
 * 本文件用途：V2-A3 事件补拉与重连恢复前端门禁（纯函数 + store 合并 + 恢复编排）。
 * 依据：V2-A3 卡 §4.2/§4.3/§5（V-2 ~ V-5）与 `contracts/ws/events.md` §3/§6/§8。
 * 覆盖：
 *   1. 信封判漏：event_id 去重、seq 重复/乱序/缺口、流隔离、新连接重置基线、LRU 有界；
 *   2. 消息恢复合并：对话 API 新页补入、按 id 去重、user 回显去重、assistant 实时行不双份、升序；
 *   3. 恢复编排：任务详情终态覆盖、计划 pending 重建/已结束清理、待审批补拉、canonical 事件游标续拉；
 *   4. 失败可见可重试：恢复抛错保留旧数据；wsClient 置 failed/synced，去抖 + 单飞；
 *   5. 状态条与 main.ts 接线（静态门禁，与仓库既有 vitest 风格一致）。
 * 说明：store/恢复编排真实 import 模块并桩掉 HTTP adapter（vi.mock），不是浏览器/真后端 E2E。
 */
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type {
  ConversationMessage,
  PendingToolPermission,
  TaskDetail
} from '@/api/task'

vi.mock('@/api/task', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/task')>()
  return {
    ...actual,
    getTask: vi.fn(),
    getPendingToolPermissions: vi.fn(),
    listConversations: vi.fn(),
    listTasks: vi.fn()
  }
})

vi.mock('@/api/session', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/session')>()
  return {
    ...actual,
    listSessionMessages: vi.fn()
  }
})

vi.mock('@/api/events', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/events')>()
  return {
    ...actual,
    listTaskEvents: vi.fn()
  }
})

import { getPendingToolPermissions, getTask, listTasks } from '@/api/task'
import { listSessionMessages } from '@/api/session'
import { listTaskEvents, type EventItem } from '@/api/events'
import {
  WS_SEEN_EVENT_LIMIT,
  WsStreamRegistry,
  recoverRealtimeState,
  wsClient,
  wsSyncState
} from '@/ws/client'
import { merge_recovered_messages, useSessionStore } from '@/stores/session'
import { useTaskStore } from '@/stores/task'
import { useEventTraceStore } from '@/stores/eventTrace'

const mocked_get_task = vi.mocked(getTask)
const mocked_pending = vi.mocked(getPendingToolPermissions)
const mocked_messages = vi.mocked(listSessionMessages)
const mocked_events = vi.mocked(listTaskEvents)
const mocked_tasks = vi.mocked(listTasks)

const TOPBAR = readFileSync(
  new URL('../src/components/workbench/SessionTopBar.vue', import.meta.url),
  'utf8'
)
const MAIN = readFileSync(new URL('../src/main.ts', import.meta.url), 'utf8')

/* -------------------------------------------------------------------------- */
/* Fixtures                                                                    */
/* -------------------------------------------------------------------------- */

function task_detail(overrides: Partial<TaskDetail> = {}): TaskDetail {
  return {
    id: 7,
    agent_id: 1,
    session_id: 's-1',
    title: '任务',
    input_text: '做点事',
    input_type: 'text',
    command_mode: 'goal',
    status: 'executing',
    workspace_path: 'C:/work',
    attachments: null,
    result_summary: null,
    error_message: null,
    retry_count: 0,
    parent_task_id: null,
    started_at: null,
    completed_at: null,
    steps: [],
    plan_steps: null,
    ...overrides
  }
}

function message(
  id: number,
  role: string,
  content: string,
  created_at = '2026-11-28T10:00:00.000Z',
  task_id = 7
): ConversationMessage {
  return { id, task_id, session_id: 's-1', role, content, created_at }
}

function pending_row(overrides: Partial<PendingToolPermission> = {}): PendingToolPermission {
  return {
    request_id: 'req-1',
    task_id: 7,
    approval_task_id: 7,
    run_id: 'run-1',
    tool: 'shell_exec',
    risk: 'high',
    args: { command: 'echo hi' },
    args_hash: 'hash-1',
    policy_version: 'policy-v1',
    status: 'requested',
    expires_at: new Date(Date.now() + 60_000).toISOString(),
    ...overrides
  }
}

function event_item(overrides: Partial<EventItem> = {}): EventItem {
  return {
    event_id: 'evt-00000000000000000000000000000001',
    stream_id: 'task:7',
    seq: 1,
    type: 'run_started',
    task_id: 7,
    occurred_at: '2026-11-28T10:00:00.000Z',
    payload: {},
    ...overrides
  }
}

beforeEach(() => {
  setActivePinia(createPinia())
  vi.clearAllMocks()
  mocked_get_task.mockResolvedValue(task_detail())
  mocked_pending.mockResolvedValue([])
  mocked_messages.mockResolvedValue({ items: [], has_more: false, next_before_id: null })
  mocked_events.mockResolvedValue({ events: [], next_cursor: null })
  mocked_tasks.mockResolvedValue({ records: [], page: 1, size: 100, total: 0 })
})

afterEach(() => {
  vi.useRealTimers()
  // 清掉可能残留的恢复定时器（不触发任何 HTTP）
  wsClient.setRealtimeRecoveryHandler(async () => undefined)
  wsClient.close()
})

/* -------------------------------------------------------------------------- */
/* 一、信封判漏（WsStreamRegistry）                                            */
/* -------------------------------------------------------------------------- */

describe('WsStreamRegistry：event_id/seq 判重、乱序、缺口与流隔离', () => {
  it('旧服务端无新字段的信封照常分发（不误判）', () => {
    const registry = new WsStreamRegistry()
    expect(registry.inspect({})).toEqual({
      dispatch: true,
      reason: 'legacy',
      needs_recovery: false
    })
    expect(registry.snapshot()).toHaveLength(0)
  })

  it('重复 event_id 丢弃（即使 seq 不同）', () => {
    const registry = new WsStreamRegistry()
    const first = registry.inspect({ event_id: 'evt-a', stream_id: 'task:7', seq: 1 })
    const duplicate = registry.inspect({ event_id: 'evt-a', stream_id: 'task:7', seq: 2 })
    expect(first.dispatch).toBe(true)
    expect(duplicate.dispatch).toBe(false)
    expect(duplicate.reason).toBe('event_seen')
  })

  it('同流 seq 正常递增；重复 seq 丢弃', () => {
    const registry = new WsStreamRegistry()
    expect(registry.inspect({ stream_id: 'task:7', seq: 1 }).reason).toBe('first')
    expect(registry.inspect({ stream_id: 'task:7', seq: 2 }).reason).toBe('in_order')
    const duplicate = registry.inspect({ stream_id: 'task:7', seq: 2 })
    expect(duplicate.dispatch).toBe(false)
    expect(duplicate.reason).toBe('duplicate')
    expect(registry.state_of('task:7')?.last_seq).toBe(2)
  })

  it('跳号：当前事件照常分发、标记 gap 并触发恢复；后续事件不丢', () => {
    const registry = new WsStreamRegistry()
    registry.inspect({ stream_id: 'task:7', seq: 1 })
    const gap = registry.inspect({ stream_id: 'task:7', seq: 4 })
    expect(gap.dispatch).toBe(true)
    expect(gap.reason).toBe('gap')
    expect(gap.needs_recovery).toBe(true)
    expect(registry.state_of('task:7')?.gap).toBe(true)
    // 缺口后的连续事件仍按序分发
    expect(registry.inspect({ stream_id: 'task:7', seq: 5 })).toEqual({
      dispatch: true,
      reason: 'in_order',
      needs_recovery: false
    })
  })

  it('乱序（seq 回退）：丢弃并触发恢复，不重复分发', () => {
    const registry = new WsStreamRegistry()
    registry.inspect({ stream_id: 'task:7', seq: 3 })
    const late = registry.inspect({ stream_id: 'task:7', seq: 2 })
    expect(late.dispatch).toBe(false)
    expect(late.reason).toBe('out_of_order')
    expect(late.needs_recovery).toBe(true)
  })

  it('不同 stream 的 seq 互不影响（任务切换不串流）', () => {
    const registry = new WsStreamRegistry()
    expect(registry.inspect({ stream_id: 'task:7', seq: 1 }).dispatch).toBe(true)
    expect(registry.inspect({ stream_id: 'task:7', seq: 2 }).dispatch).toBe(true)
    expect(registry.inspect({ stream_id: 'task:8', seq: 1 }).reason).toBe('first')
    expect(registry.state_of('task:8')?.last_seq).toBe(1)
    expect(registry.state_of('task:7')?.last_seq).toBe(2)
  })

  it('新连接重置基线：服务端进程重启后 seq 从 1 开始不被误判乱序', () => {
    const registry = new WsStreamRegistry()
    registry.inspect({ stream_id: 'task:7', seq: 9 })
    registry.reset_connection()
    expect(registry.state_of('task:7')?.last_seq).toBe(0)
    expect(registry.inspect({ stream_id: 'task:7', seq: 1 }).reason).toBe('first')
  })

  it('event_id 去重集合有界（LRU 上限）', () => {
    const registry = new WsStreamRegistry()
    for (let i = 0; i < WS_SEEN_EVENT_LIMIT + 20; i += 1) {
      registry.inspect({ event_id: `evt-${i}`, stream_id: 'task:7', seq: i + 1 })
    }
    expect(registry.seen_event_count).toBe(WS_SEEN_EVENT_LIMIT)
  })

  it('恢复成功清除 gap、记录同步时间；失败保留 gap 并记录错误', () => {
    const registry = new WsStreamRegistry()
    registry.inspect({ stream_id: 'task:7', seq: 1 })
    registry.inspect({ stream_id: 'task:7', seq: 3 })
    registry.begin_recovery()
    expect(registry.state_of('task:7')?.recovering).toBe(true)
    registry.finish_recovery(1234)
    expect(registry.state_of('task:7')).toMatchObject({
      recovering: false,
      gap: false,
      last_sync_at: 1234,
      error: ''
    })
    registry.inspect({ stream_id: 'task:7', seq: 6 })
    registry.fail_recovery('boom')
    expect(registry.state_of('task:7')?.error).toBe('boom')
    expect(registry.state_of('task:7')?.gap).toBe(true)
  })
})

/* -------------------------------------------------------------------------- */
/* 二、消息恢复合并（merge_recovered_messages）                                */
/* -------------------------------------------------------------------------- */

describe('merge_recovered_messages：恢复合并不重复、不丢失', () => {
  it('对话 API 新页补入断线期间落库的消息（按 id 去重、升序）', () => {
    const existing = [message(1, 'assistant', '旧', '2026-11-28T10:00:01.000Z')]
    const incoming = [
      message(1, 'assistant', '旧', '2026-11-28T10:00:01.000Z'),
      message(2, 'user', '断线期间的指令', '2026-11-28T10:00:02.000Z'),
      message(2, 'user', '断线期间的指令', '2026-11-28T10:00:02.000Z')
    ]
    const merged = merge_recovered_messages(existing, incoming)
    expect(merged.map((m) => m.id)).toEqual([1, 2])
  })

  it('user 实时回显与落库行同 task 同文 → 只保留落库行', () => {
    const existing = [message(0, 'user', '你好', '2026-11-28T10:00:02.000Z')]
    const incoming = [message(11, 'user', '你好', '2026-11-28T10:00:02.000Z')]
    const merged = merge_recovered_messages(existing, incoming)
    expect(merged.map((m) => m.id)).toEqual([11])
  })

  it('assistant 实时行与落库行同 task 同文 → 恢复后不双份', () => {
    const existing = [message(0, 'assistant', '处理完成', '2026-11-28T10:00:03.000Z')]
    const incoming = [message(12, 'assistant', '处理完成', '2026-11-28T10:00:03.000Z')]
    const merged = merge_recovered_messages(existing, incoming)
    expect(merged.map((m) => m.id)).toEqual([12])
  })

  it('未落库的实时行保留（恢复请求在途时新到的消息不丢）', () => {
    const existing = [message(0, 'assistant', '刚到的回复', '2026-11-28T10:00:09.000Z')]
    const incoming = [message(1, 'assistant', '历史', '2026-11-28T10:00:01.000Z')]
    const merged = merge_recovered_messages(existing, incoming)
    expect(merged.map((m) => m.id)).toEqual([1, 0])
  })

  it('本地仅有乐观消息时，恢复的历史页排在新一轮之前（第 8 轮不会跑到第 3/4 轮上方）', () => {
    const optimistic = {
      ...message(-1, 'user', '第八轮问题', '2026-11-28T10:00:08.000Z'),
      task_id: null,
      metadata: { optimistic: true },
      client_id: 'tmp-8',
      status: 'complete' as const
    }
    const incoming = [
      message(1, 'user', '第三轮问题', '2026-11-28T10:00:03.000Z', 3),
      message(2, 'assistant', '第三轮回答', '2026-11-28T10:00:04.000Z', 3),
      message(3, 'user', '第八轮问题', '2026-11-28T10:00:08.000Z', 8)
    ]
    const merged = merge_recovered_messages([optimistic], incoming)
    expect(merged.map((m) => m.id)).toEqual([1, 2, 3])
    expect(merged[2].client_id).toBe('tmp-8')
    expect(merged[2].task_id).toBe(8)
  })

  it('本地只有较新的正 id 行时，早于它的历史页插到前面', () => {
    const existing = [message(10, 'assistant', '较新回答', '2026-11-28T10:00:10.000Z', 8)]
    const incoming = [
      message(1, 'user', '第三轮问题', '2026-11-28T10:00:03.000Z', 3),
      message(2, 'assistant', '第三轮回答', '2026-11-28T10:00:04.000Z', 3),
      message(10, 'assistant', '较新回答', '2026-11-28T10:00:10.000Z', 8)
    ]
    const merged = merge_recovered_messages(existing, incoming)
    expect(merged.map((m) => m.id)).toEqual([1, 2, 10])
  })

  it('多轮同文时，未绑定 task 的乐观用户消息绑定到最新一轮而非旧轮', () => {
    const optimistic = {
      ...message(-1, 'user', '你好', '2026-11-28T10:00:08.000Z'),
      task_id: null,
      metadata: { optimistic: true },
      client_id: 'tmp-8',
      status: 'complete' as const
    }
    const incoming = [
      message(5, 'user', '你好', '2026-11-28T10:00:01.000Z', 1),
      message(80, 'user', '你好', '2026-11-28T10:00:08.000Z', 8)
    ]
    const merged = merge_recovered_messages([optimistic], incoming)
    expect(merged.map((m) => m.id)).toEqual([5, 80])
    expect(merged[1].client_id).toBe('tmp-8')
  })

  it('不改动入参数组', () => {
    const existing = [message(0, 'assistant', 'x')]
    const incoming = [message(1, 'assistant', 'y')]
    const before = JSON.stringify([existing, incoming])
    merge_recovered_messages(existing, incoming)
    expect(JSON.stringify([existing, incoming])).toBe(before)
  })
})

/* -------------------------------------------------------------------------- */
/* 三、恢复编排（recoverRealtimeState）                                        */
/* -------------------------------------------------------------------------- */

describe('recoverRealtimeState：权威数据合并顺序与终态保护', () => {
  it('任务详情终态覆盖、已结束计划清理、消息合并、待审批补拉、事件游标续拉', async () => {
    const task_store = useTaskStore()
    const session_store = useSessionStore()
    const trace_store = useEventTraceStore()

    task_store.current_task = task_detail({ status: 'executing' })
    task_store.plan_review = {
      task_id: 7,
      agent_id: 1,
      steps: [{ order: 1, description: '旧计划', tool: 'file_read' }]
    }
    session_store.current_session_id = 's-1'
    session_store.messages = [
      message(1, 'assistant', '旧消息', '2026-11-28T10:00:01.000Z'),
      message(0, 'assistant', '正在执行', '2026-11-28T10:00:05.000Z')
    ]

    mocked_get_task.mockResolvedValue(task_detail({ status: 'done' }))
    mocked_pending.mockResolvedValue([pending_row()])
    mocked_messages.mockResolvedValue({
      items: [
        message(1, 'assistant', '旧消息', '2026-11-28T10:00:01.000Z'),
        message(3, 'assistant', '正在执行', '2026-11-28T10:00:05.000Z'),
        message(4, 'user', '断线期间的指令', '2026-11-28T10:00:06.000Z')
      ],
      has_more: false,
      next_before_id: null
    })
    mocked_events.mockResolvedValue({ events: [event_item()], next_cursor: null })

    const result = await recoverRealtimeState()

    // 终态以任务详情为准，不被断线前的 executing 残留回退
    expect(task_store.current_task?.status).toBe('done')
    // 计划已结束：同任务残留 plan_review 清理
    expect(task_store.plan_review).toBeNull()
    expect(result.plan_action).toBe('cleared')
    // 消息：补入 id=3/4，assistant 实时行不双份，按时间升序
    expect(session_store.messages.map((m) => m.id)).toEqual([1, 3, 4])
    // 待审批：A1 pending 补拉（不复活已决定/过期项，由 A1 口径负责）
    expect(task_store.pendingPermissions.map((item) => item.request_id)).toContain('req-1')
    // canonical 事件按 cursor 续拉并合并
    expect(trace_store.state_of(7).events).toHaveLength(1)
    expect(result.task_detail).toBe(true)
    expect(result.messages).toBe(true)
    expect(result.session_tasks).toBe(true)
    expect(result.approvals).toBe(true)
    expect(result.event_pages).toBe(1)
  })

  it('计划仍 pending（planning）且本地无弹窗 → 用任务详情 plan_steps 重新展示', async () => {
    const task_store = useTaskStore()
    task_store.current_task = task_detail({ status: 'planning' })
    task_store.plan_review = null
    mocked_get_task.mockResolvedValue(
      task_detail({
        status: 'planning',
        plan_steps: [
          { order: null, description: '第一步', tool: null },
          { order: 2, description: '   ', tool: 'file_write' }
        ]
      })
    )

    const result = await recoverRealtimeState()

    expect(result.plan_action).toBe('restored')
    expect(task_store.plan_review).toEqual({
      task_id: 7,
      agent_id: 1,
      steps: [{ order: 1, description: '第一步', tool: 'none' }]
    })
  })

  it('waiting_input 但已有执行步骤（如 clarify 挂起）→ 不重弹已确认计划', async () => {
    const task_store = useTaskStore()
    const steps = [
      {
        id: 1,
        step_order: 1,
        description: '已执行的步骤',
        tool_used: 'file_read',
        status: 'done',
        duration_ms: 12
      }
    ]
    task_store.current_task = task_detail({ status: 'waiting_input', steps })
    task_store.plan_review = null
    mocked_get_task.mockResolvedValue(
      task_detail({
        status: 'waiting_input',
        steps,
        plan_steps: [{ order: 1, description: '已确认计划', tool: 'file_read' }]
      })
    )

    const result = await recoverRealtimeState()

    expect(result.plan_action).toBe('unchanged')
    expect(task_store.plan_review).toBeNull()
  })

  it('clarify 挂起（waiting_input + clarify_requested 未 resume）→ 不重弹计划确认', async () => {
    const task_store = useTaskStore()
    task_store.current_task = task_detail({ status: 'waiting_input', steps: [] })
    task_store.plan_review = null
    mocked_get_task.mockResolvedValue(
      task_detail({
        status: 'waiting_input',
        steps: [],
        plan_steps: [{ order: 1, description: '已确认计划', tool: 'file_read' }]
      })
    )
    mocked_events.mockResolvedValue({
      events: [
        event_item({
          event_id: 'evt-0000000000000000000000000000000c',
          type: 'clarify_requested',
          seq: 2,
          payload: { card_id: 'card-1' }
        })
      ],
      next_cursor: null
    })

    const result = await recoverRealtimeState()

    expect(result.plan_action).toBe('unchanged')
    expect(task_store.plan_review).toBeNull()
  })

  it('任务详情拉取失败：保留本地计划原状、错误可见', async () => {
    const task_store = useTaskStore()
    task_store.current_task = task_detail({
      status: 'planning',
      plan_steps: [{ order: 1, description: '计划', tool: 'file_read' }]
    })
    task_store.plan_review = null
    mocked_get_task.mockRejectedValue(new Error('detail down'))

    await expect(recoverRealtimeState()).rejects.toThrow(/任务详情/)
    expect(task_store.plan_review).toBeNull()
  })

  it('消息恢复失败：抛错可见、旧消息保留（不清屏）', async () => {
    const task_store = useTaskStore()
    const session_store = useSessionStore()
    task_store.current_task = task_detail({ status: 'executing' })
    session_store.current_session_id = 's-1'
    session_store.messages = [message(1, 'assistant', '旧消息')]
    mocked_messages.mockRejectedValue(new Error('messages down'))

    await expect(recoverRealtimeState()).rejects.toThrow(/消息/)
    expect(session_store.messages.map((m) => m.id)).toEqual([1])
  })
})

/* -------------------------------------------------------------------------- */
/* 四、wsClient 恢复触发：去抖、单飞、失败可重试                                */
/* -------------------------------------------------------------------------- */

describe('wsClient 恢复调度：去抖 + 单飞 + 可见状态', () => {
  it('连续手动重试在去抖窗口内只触发一次', async () => {
    vi.useFakeTimers()
    const handler = vi.fn(async () => undefined)
    wsClient.setRealtimeRecoveryHandler(handler)

    wsClient.retryRealtimeSync()
    wsClient.retryRealtimeSync()
    wsClient.retryRealtimeSync()
    await vi.runOnlyPendingTimersAsync()

    expect(handler).toHaveBeenCalledTimes(1)
    expect(wsSyncState.phase).toBe('synced')
    expect(wsSyncState.last_sync_at).toBeTruthy()
  })

  it('恢复进行中再次请求 → 只排队一次，结束后再跑一轮（不并发写 store）', async () => {
    vi.useFakeTimers()
    let release!: () => void
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    const handler = vi.fn(async () => {
      await gate
    })
    wsClient.setRealtimeRecoveryHandler(handler)

    wsClient.retryRealtimeSync()
    await vi.advanceTimersByTimeAsync(0)
    expect(handler).toHaveBeenCalledTimes(1)

    wsClient.retryRealtimeSync()
    await vi.advanceTimersByTimeAsync(0)
    expect(handler).toHaveBeenCalledTimes(1)

    release()
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(0)
    expect(handler).toHaveBeenCalledTimes(2)
  })

  it('恢复失败 → phase=failed 且保留错误；再次手动重试成功 → synced', async () => {
    vi.useFakeTimers()
    wsClient.setRealtimeRecoveryHandler(async () => {
      throw new Error('server down')
    })
    wsClient.retryRealtimeSync()
    await vi.runOnlyPendingTimersAsync()
    expect(wsSyncState.phase).toBe('failed')
    expect(wsSyncState.error).toBe('server down')

    wsClient.setRealtimeRecoveryHandler(async () => undefined)
    wsClient.retryRealtimeSync()
    await vi.runOnlyPendingTimersAsync()
    expect(wsSyncState.phase).toBe('synced')
    expect(wsSyncState.error).toBe('')
  })
})

/* -------------------------------------------------------------------------- */
/* 五、接线门禁                                                                 */
/* -------------------------------------------------------------------------- */

describe('V2-A3 接线：状态条与 main.ts 注入', () => {
  it('SessionTopBar 只读 wsSyncState 并接手动重试', () => {
    expect(TOPBAR).toContain('wsSyncState')
    expect(TOPBAR).toContain('retryRealtimeSync')
    expect(TOPBAR).toContain('已同步')
  })

  it('main.ts 注入 recoverRealtimeState（只读恢复）', () => {
    expect(MAIN).toContain('setRealtimeRecoveryHandler(recoverRealtimeState)')
  })
})