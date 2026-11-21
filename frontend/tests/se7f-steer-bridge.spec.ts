/**
 * 本文件用途：SE-7F steer 桥 —— 纯函数单测（drain 原子性 / pending→APPLIED / maxSteer 预检 /
 * run 结束降级）+ 源码门禁（端点/字段/无新 WS 事件/不 mid-token）。
 * 依据契约：contracts/openapi/java-api.yaml#/tasks/{task_id}/steer（SE-0 / D58）；
 *          contracts/ws/events.md §5.3 metadata{steered,queueId,atStep}。
 * 说明：真后端边界注入 / Redis maxSteer 权威 / 临界区真机时序由主控 G3 跑；本文件只钉前端纯逻辑。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import {
  applySteerResponse,
  applySteeredMetadata,
  compareAndSet,
  degradeSteeringOnRunEnd,
  empty_queue_state,
  make_queue_item,
  reduceQueueEvent,
  steered_badge_text,
  type QueueItem,
  type QueuePayload,
  type QueueState
} from '@/stores/messageQueue'
import {
  create_steer_bridge,
  drainAtomic,
  MAX_STEER_PER_RUN,
  precheckSteer,
  STEER_PENDING_NOTE,
  type SteerQueuePort
} from '@/utils/steerBridge'
import type { SteerRequest, SteerResult } from '@/api/steer'

const QUEUE_BAR = readFileSync(
  new URL('../src/components/workbench/QueueBar.vue', import.meta.url),
  'utf8'
)
const BRIDGE_SRC = readFileSync(new URL('../src/utils/steerBridge.ts', import.meta.url), 'utf8')
const API_SRC = readFileSync(new URL('../src/api/steer.ts', import.meta.url), 'utf8')
const STORE_SRC = readFileSync(new URL('../src/stores/messageQueue.ts', import.meta.url), 'utf8')

function payload(over: Partial<QueuePayload> = {}): QueuePayload {
  return {
    text: '插话内容',
    attachments: [],
    mentions: [],
    workspace: '',
    model: '',
    mode: 'plan',
    permission: 'default',
    ...over
  }
}

function queued(index: number): QueueItem {
  return make_queue_item(payload({ text: `消息 ${index}` }), {
    queueId: `q-${index}`,
    clientMessageId: `cm-${index}`,
    seq: index,
    version: 1
  })
}

function seed(count: number): QueueState {
  let state = empty_queue_state()
  for (let i = 1; i <= count; i += 1) {
    state = reduceQueueEvent(state, { type: 'ENQUEUE', item: queued(i) })
  }
  return state
}

/** 测试用队列端口：把纯函数包成 bridge 需要的读写接口（零网络） */
function make_port(initial: QueueState): SteerQueuePort & { state(): QueueState } {
  let state = initial
  return {
    state: () => state,
    get: (queueId) => state.items.get(queueId),
    begin_steer: (queueId) => {
      const item = state.items.get(queueId)
      if (!item) return { ok: false, reason: '队列项不存在' }
      const result = compareAndSet(state, queueId, item.version, 'steering')
      if (result.ok) state = result.state
      return result
    },
    apply_steer_response: (queueId, response) => {
      const result = applySteerResponse(state, queueId, response)
      state = result.state
      return { status: result.status, reason: result.reason }
    },
    apply_steered_metadata: (meta) => {
      // 复用 store 的纯函数（避免第二套实现）
      const result = applySteeredMetadata(state, meta)
      if (result.applied) state = result.state
      return result.applied
    },
    degrade_steering: () => {
      const result = degradeSteeringOnRunEnd(state)
      state = result.state
      return result.degraded
    }
  }
}

describe('预检（前端 advisory，后端权威）', () => {
  it('run idle → 「当前无运行中任务」', () => {
    const state = seed(1)
    const pre = precheckSteer(state.items.get('q-1'), {
      runActive: false,
      runId: null,
      steerCount: 0
    })
    expect(pre.ok).toBe(false)
    expect(pre.reason).toBe('当前无运行中任务')
  })

  it('maxSteerPerRun=5：第 6 次预检拒绝 + 「建议新建任务」', () => {
    expect(MAX_STEER_PER_RUN).toBe(5)
    const item = queued(6)
    const pre = precheckSteer(item, { runActive: true, runId: 42, steerCount: 5 })
    expect(pre.ok).toBe(false)
    expect(pre.reason).toBe('建议新建任务')
    expect(precheckSteer(item, { runActive: true, runId: 42, steerCount: 4 }).ok).toBe(true)
  })

  it('非 queued 状态不可插话（steering 重复注入被拦）', () => {
    const steering = { ...queued(1), status: 'steering' as const, version: 2 }
    const pre = precheckSteer(steering, { runActive: true, runId: 1, steerCount: 0 })
    expect(pre.ok).toBe(false)
    expect(pre.reason).toContain('插话中')
  })
})

describe('drain 原子性', () => {
  it('同一 state 连续 drain 同一项：第二次失败（不会双发）', () => {
    const state = seed(2)
    const first = drainAtomic(state, { queueId: 'q-2', runId: 1 })
    expect(first.item?.queueId).toBe('q-2')
    expect(first.item?.status).toBe('steering')
    const second = drainAtomic(first.state, { queueId: 'q-2', runId: 1 })
    expect(second.item).toBeUndefined()
    expect(second.reason).toContain('插话中')
    expect(second.state.items.get('q-2')?.status).toBe('steering')
  })

  it('不指定 queueId 时按 seq 取最早 queued；steering 项跳过', () => {
    let state = seed(3)
    state = reduceQueueEvent(state, { type: 'STEER', queueId: 'q-1', version: 2 })
    const drained = drainAtomic(state, { runId: 1 })
    expect(drained.item?.queueId).toBe('q-2')
  })
})

describe('pending → APPLIED 时序（临界区）', () => {
  it('accepted+pending=true → steering/pending，不标 APPLIED；metadata 到达才 injected', () => {
    const state = seed(1)
    const steering = compareAndSet(state, 'q-1', 1, 'steering')
    const pending = applySteerResponse(steering.state, 'q-1', {
      accepted: true,
      pending: true
    })
    expect(pending.status).toBe('pending')
    const pending_item = pending.state.items.get('q-1')
    expect(pending_item?.status).toBe('steering')
    expect(pending_item?.pending).toBe(true)
    expect(pending_item?.injectedAt).toBeNull()
    expect(STEER_PENDING_NOTE).toBe('将在当前步骤后生效')

    const applied = applySteeredMetadata(pending.state, {
      steered: true,
      queueId: 'q-1',
      atStep: 3,
      role: 'user'
    })
    expect(applied.applied).toBe(true)
    const done = applied.state.items.get('q-1')
    expect(done?.status).toBe('injected')
    expect(done?.pending).toBe(false)
    expect(done?.injectedAt).toBe(3)
    expect(steered_badge_text({ atStep: 3 })).toBe('已插话·第3步')

    // 重复 metadata 幂等：同一引用
    const again = applySteeredMetadata(applied.state, {
      steered: true,
      queueId: 'q-1',
      atStep: 3,
      role: 'user'
    })
    expect(again.applied).toBe(false)
    expect(again.state).toBe(applied.state)
  })

  it('历史回放 snake_case（queue_id/at_step）同样转 injected 且 badge 正确', () => {
    const state = seed(1)
    const steering = compareAndSet(state, 'q-1', 1, 'steering')
    const applied = applySteeredMetadata(steering.state, {
      steered: true,
      queue_id: 'q-1',
      at_step: 4,
      role: 'user'
    })
    expect(applied.applied).toBe(true)
    const done = applied.state.items.get('q-1')
    expect(done?.status).toBe('injected')
    expect(done?.injectedAt).toBe(4)
    expect(steered_badge_text({ at_step: 4 })).toBe('已插话·第4步')
    // 缺 queue_id/queueId 的 steered 消息被忽略（不误标）
    expect(applySteeredMetadata(steering.state, { steered: true, at_step: 1 }).applied).toBe(false)
  })

  it('accepted+pending=false+atStep → 立即 injected（不入 pending）', () => {
    const state = seed(1)
    const steering = compareAndSet(state, 'q-1', 1, 'steering')
    const applied = applySteerResponse(steering.state, 'q-1', {
      accepted: true,
      pending: false,
      atStep: 2
    })
    expect(applied.status).toBe('applied')
    expect(applied.state.items.get('q-1')?.status).toBe('injected')
    expect(applied.state.items.get('q-1')?.injectedAt).toBe(2)
  })

  it('metadata 守卫：assistant / steered=false / 错 queueId 一律不 APPLIED', () => {
    const state = seed(1)
    const steering = compareAndSet(state, 'q-1', 1, 'steering').state
    for (const meta of [
      { steered: true, queueId: 'q-1', atStep: 2, role: 'assistant' },
      { steered: false, queueId: 'q-1', atStep: 2, role: 'user' },
      { steered: true, queueId: 'q-unknown', atStep: 2, role: 'user' },
      null
    ]) {
      const result = applySteeredMetadata(steering, meta)
      expect(result.applied).toBe(false)
      expect(result.state).toBe(steering)
    }
  })
})

describe('bridge 工厂：maxSteer 5 / 拒绝回退 / run 结束降级', () => {
  it('5 次受理后第 6 次前端拒绝，post 只调用 5 次', async () => {
    const port = make_port(seed(6))
    const calls: SteerRequest[] = []
    const bridge = create_steer_bridge({
      queue: port,
      post: async (_task_id, body): Promise<SteerResult> => {
        calls.push(body)
        return { ok: true, accepted: true, pending: true, atStep: null }
      }
    })
    for (let i = 1; i <= 5; i += 1) {
      const outcome = await bridge.request(42, `q-${i}`, { runActive: true, runId: 42 })
      expect(outcome.ok).toBe(true)
      expect(outcome.status).toBe('pending')
    }
    const sixth = await bridge.request(42, 'q-6', { runActive: true, runId: 42 })
    expect(sixth.ok).toBe(false)
    expect(sixth.reason).toBe('建议新建任务')
    expect(calls).toHaveLength(5)
    expect(bridge.steer_count(42)).toBe(5)
  })

  it('后端 accepted=false → steering 回 queued，内容保留可重试', async () => {
    const port = make_port(seed(1))
    const bridge = create_steer_bridge({
      queue: port,
      post: async () => ({
        ok: false,
        accepted: false,
        pending: false,
        reason: '建议新建任务',
        atStep: null
      })
    })
    const outcome = await bridge.request(1, 'q-1', { runActive: true, runId: 1 })
    expect(outcome.ok).toBe(false)
    expect(outcome.reason).toBe('建议新建任务')
    expect(port.state().items.get('q-1')?.status).toBe('queued')
  })

  it('网络异常 → 回退 queued（不卡 steering）', async () => {
    const port = make_port(seed(1))
    const bridge = create_steer_bridge({
      queue: port,
      post: async () => {
        throw new Error('network down')
      }
    })
    const outcome = await bridge.request(1, 'q-1', { runActive: true, runId: 1 })
    expect(outcome.ok).toBe(false)
    expect(outcome.reason).toContain('network down')
    expect(port.state().items.get('q-1')?.status).toBe('queued')
  })

  it('run 结束：steering 全降级 queued，injected 保持；计数清零', async () => {
    const port = make_port(seed(2))
    const bridge = create_steer_bridge({
      queue: port,
      post: async () => ({ ok: true, accepted: true, pending: true, atStep: null })
    })
    await bridge.request(1, 'q-1', { runActive: true, runId: 1 })
    await bridge.request(1, 'q-2', { runActive: true, runId: 1 })
    expect(bridge.steer_count(1)).toBe(2)
    // 模拟 metadata 先到：q-1 已 APPLIED；q-2 仍在 steering
    port.apply_steered_metadata({ steered: true, queueId: 'q-1', atStep: 4, role: 'user' })
    const degraded = bridge.on_run_end(1)
    expect(degraded).toBe(1)
    expect(port.state().items.get('q-1')?.status).toBe('injected')
    expect(port.state().items.get('q-2')?.status).toBe('queued')
    expect(bridge.steer_count(1)).toBe(0)
  })
})

describe('源码门禁：端点 / 字段 / 无新 WS 事件 / 不 mid-token', () => {
  it('api/steer.ts：POST /api/v1/tasks/{id}/steer，wire snake_case，沿用统一 request', () => {
    expect(API_SRC).toContain('`/api/v1/tasks/${task_id}/steer`')
    expect(API_SRC).toContain('client_message_id')
    expect(API_SRC).toContain('queue_id')
    expect(API_SRC).toContain("from '@/api/request'")
    expect(API_SRC).toContain('silent: true')
    expect(API_SRC).toContain('at_step')
    expect(API_SRC).not.toContain("from 'axios'")
  })

  it('steerBridge：maxSteerPerRun=5 / 不新增 WS 事件 / 不读流式中途 token', () => {
    expect(BRIDGE_SRC).toContain('MAX_STEER_PER_RUN = 5')
    expect(BRIDGE_SRC).toContain('maxSteerPerRun = MAX_STEER_PER_RUN')
    expect(BRIDGE_SRC).toContain('drainAtomic')
    expect(BRIDGE_SRC).toContain('applySteeredMetadata')
    expect(BRIDGE_SRC).toContain('STEER_PENDING_NOTE')
    expect(BRIDGE_SRC).not.toContain("from '@/ws/client'")
    expect(BRIDGE_SRC).not.toContain('ReadableStream')
    expect(BRIDGE_SRC).not.toContain('fetch(')
    expect(BRIDGE_SRC).not.toContain('setInterval')
    expect(BRIDGE_SRC).not.toContain('messages.push')
  })

  it('messageQueue：只 patch 队列态，不 append 消息 / 不碰 sessionCards / 不建 WS 通道', () => {
    expect(STORE_SRC).not.toContain('messages.push')
    expect(STORE_SRC).not.toContain("from '@/ws/client'")
    expect(STORE_SRC).not.toContain("from '@/stores/session'")
    expect(STORE_SRC).not.toContain("from '@/stores/sessionCards'")
  })

  it('QueueBar：∧ 插话按钮在 idle/steering/终态的 title 文案齐备', () => {
    expect(QUEUE_BAR).toContain("return '当前无运行中任务'")
    expect(QUEUE_BAR).toContain("return '取消插话'")
    expect(QUEUE_BAR).toContain('已插话·第')
    expect(QUEUE_BAR).toContain('STEER_PENDING_NOTE')
  })
})