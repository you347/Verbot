/**
 * 本文件用途：SE-7F steer 桥 —— 原子 drain + 边界协议客户端 + pending/APPLIED 感知。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml#/tasks/{task_id}/steer（SE-0 / ADR D58）：
 *     幂等 client_message_id、maxSteerPerRun=5、临界区 accepted=true,pending=true；
 *     生效 = conversation_message role=user metadata{steered,queueId,atStep}（无新 WS 事件）。
 *   - SE-7F 卡动作 3：只在步骤边界注入（后端 SE-7B 强制；前端不 mid-token 发）；
 *     前端预检 + 后端权威；run 结束有 steering → 降级 queued 正常 flush。
 * 边界：
 *   - 纯函数（precheck / drainAtomic / applySteerResponse 等）零 IO 可 vitest；
 *   - 本文件不 append 消息、不重建 timeline；APPLIED 只 patch 队列态，badge 由消息 metadata 驱动。
 */
import {
  applySteerResponse,
  applySteeredMetadata,
  degradeSteeringOnRunEnd,
  status_label,
  type QueueItem,
  type QueueState,
  type SteerResponseLike,
  type SteeredMetadata
} from '@/stores/messageQueue'
import { useMessageQueueStore } from '@/stores/messageQueue'
import { postSteer, type SteerRequest, type SteerResult } from '@/api/steer'

/** 契约上限：每个 run 最多 5 次插话（后端 Redis INCR 为权威，前端只做预检提示） */
export const MAX_STEER_PER_RUN = 5
export const maxSteerPerRun = MAX_STEER_PER_RUN

/** 临界区文案（UI 在 pending 时显示；APPLIED 以 metadata 为准，不提前标） */
export const STEER_PENDING_NOTE = '将在当前步骤后生效'

export interface SteerRunContext {
  /** 当前是否真有运行中任务（planning/executing/retrying） */
  runActive: boolean
  /** run 标识（task_id 即可；null=无 run） */
  runId: number | string | null
  /** 本 run 已受理的插话次数（前端计数，仅预检） */
  steerCount: number
  /** 可覆盖上限（测试用） */
  maxSteerPerRun?: number
}

export interface SteerPrecheck {
  ok: boolean
  reason?: string
}

/**
 * 前端预检（后端仍权威）：
 * - run idle → 「当前无运行中任务」；
 * - 非 queued（steering/终态）→ 不可重复注入；
 * - 已达 maxSteerPerRun → 「建议新建任务」（与后端拒绝文案一致）。
 */
export function precheckSteer(item: QueueItem | undefined, ctx: SteerRunContext): SteerPrecheck {
  if (!item) return { ok: false, reason: '队列项不存在' }
  if (!ctx.runActive || ctx.runId == null) return { ok: false, reason: '当前无运行中任务' }
  if (item.status !== 'queued') {
    return {
      ok: false,
      reason:
        item.status === 'steering'
          ? '该消息正在插话中'
          : `当前状态（${status_label(item.status)}）不可插话`
    }
  }
  const max = ctx.maxSteerPerRun ?? MAX_STEER_PER_RUN
  if (ctx.steerCount >= max) {
    return { ok: false, reason: '建议新建任务' }
  }
  return { ok: true }
}

export interface DrainResult {
  state: QueueState
  item?: QueueItem
  reason?: string
}

/**
 * 原子 drain：取指定（或 seq 最小的）queued 项 → steering，防重复注入。
 * 纯同步：同一 state 连续 drain 同一项，第二次因状态已是 steering 而失败（不会双发）。
 */
export function drainAtomic(
  state: QueueState,
  opts: { queueId?: string; runId?: number | string | null } = {}
): DrainResult {
  const candidates = [...state.items.values()]
    .filter((i) => i.status === 'queued')
    .sort((a, b) => a.seq - b.seq)
  const target = opts.queueId ? state.items.get(opts.queueId) : candidates[0]
  if (!target) return { state, reason: '无排队项可插话' }
  if (target.status !== 'queued') {
    return { state, reason: `当前状态（${status_label(target.status)}）不可插话` }
  }
  const updated: QueueItem = { ...target, status: 'steering', pending: false, version: target.version + 1 }
  const items = new Map(state.items)
  items.set(updated.queueId, updated)
  return { state: { items, byClientId: state.byClientId, nextSeq: state.nextSeq }, item: updated }
}

/** 重新导出队列态纯函数，便于测试与 G3 直接消费（避免第二套实现） */
export { applySteerResponse, applySteeredMetadata, degradeSteeringOnRunEnd }

/** pure：run 结束（含 fail/cancel）把 steering 降级回 queued（队列保留，正常 flush） */
export function degradeSteeringOnRunEndState(state: QueueState): {
  state: QueueState
  degraded: number
} {
  return degradeSteeringOnRunEnd(state)
}

export interface SteerOutcome {
  ok: boolean
  status: 'rejected' | 'pending' | 'applied' | 'awaiting'
  reason?: string
}

export interface SteerQueuePort {
  get(queueId: string): QueueItem | undefined
  begin_steer(queueId: string): { ok: boolean; reason?: string; item?: QueueItem }
  apply_steer_response(queueId: string, response: SteerResponseLike): {
    status: SteerOutcome['status']
    reason?: string
  }
  apply_steered_metadata(meta: unknown): boolean
  degrade_steering(): number
}

export interface SteerBridgeDeps {
  queue: SteerQueuePort
  post: (task_id: number, body: SteerRequest) => Promise<SteerResult>
}

export interface SteerBridge {
  /** 发起一次插话：预检 → 原子置 steering → POST /steer → pending/APPLIED */
  request(
    task_id: number,
    queueId: string,
    ctx: { runActive: boolean; runId: number | string | null }
  ): Promise<SteerOutcome>
  /** APPLIED 感知入口（WS conversation_message metadata 到达时调用；幂等） */
  on_conversation_message(meta: unknown): boolean
  /** run 结束：steering 全部降级 queued，清空该 run 计数 */
  on_run_end(runId?: number | string | null): number
  steer_count(runId: number | string | null): number
}

/**
 * steer 桥工厂（可注入队列端口与 post，纯逻辑可测）。
 * 计数按 run 隔离：前端预检用，刷新即重置；后端 Redis 计数才是上限权威。
 */
export function create_steer_bridge(deps: SteerBridgeDeps): SteerBridge {
  const counts = new Map<string, number>()
  const key_of = (runId: number | string | null): string => String(runId ?? 'idle')

  function steer_count(runId: number | string | null): number {
    return counts.get(key_of(runId)) ?? 0
  }

  async function request(
    task_id: number,
    queueId: string,
    ctx: { runActive: boolean; runId: number | string | null }
  ): Promise<SteerOutcome> {
    const pre = precheckSteer(deps.queue.get(queueId), {
      runActive: ctx.runActive,
      runId: ctx.runId,
      steerCount: steer_count(ctx.runId)
    })
    if (!pre.ok) return { ok: false, status: 'rejected', reason: pre.reason }

    const begun = deps.queue.begin_steer(queueId)
    if (!begun.ok || !begun.item) {
      return { ok: false, status: 'rejected', reason: begun.reason ?? '无法开始插话' }
    }
    if (!ctx.runActive) {
      // run 恰在点击瞬间结束：撤销 steering，回 queued 等 flush
      deps.queue.apply_steer_response(queueId, { accepted: false, reason: '任务已结束，已退回队列' })
      return { ok: false, status: 'rejected', reason: '任务已结束，已退回队列' }
    }

    const body: SteerRequest = {
      clientMessageId: begun.item.clientMessageId,
      queueId,
      // 送出去的是“进入 steering 后”的版本号（compareAndSet 防 flush/recall 竞态）
      version: begun.item.version,
      payload: begun.item.payload
    }

    try {
      const result = await deps.post(task_id, body)
      const applied = deps.queue.apply_steer_response(queueId, result)
      if (result.accepted) {
        counts.set(key_of(ctx.runId), steer_count(ctx.runId) + 1)
      }
      return { ok: result.accepted, status: applied.status, reason: applied.reason ?? result.reason }
    } catch (error) {
      const reason = error instanceof Error ? error.message : '插话请求失败'
      deps.queue.apply_steer_response(queueId, { accepted: false, reason })
      return { ok: false, status: 'rejected', reason }
    }
  }

  function on_conversation_message(meta: unknown): boolean {
    return deps.queue.apply_steered_metadata(meta)
  }

  function on_run_end(runId?: number | string | null): number {
    const degraded = deps.queue.degrade_steering()
    if (runId != null) counts.delete(key_of(runId))
    else counts.clear()
    return degraded
  }

  return { request, on_conversation_message, on_run_end, steer_count }
}

/**
 * 生产单例：队列端口懒取 Pinia store（模块 import 时不激活 Pinia，纯函数测试安全）。
 * G3 在 Dashboard 调用 steer_bridge.on_run_end()/on_conversation_message(meta)。
 */
export const steer_bridge = create_steer_bridge({
  queue: {
    get: (queueId) => useMessageQueueStore().get(queueId),
    begin_steer: (queueId) => useMessageQueueStore().begin_steer(queueId),
    apply_steer_response: (queueId, response) =>
      useMessageQueueStore().apply_steer_response(queueId, response),
    apply_steered_metadata: (meta) => useMessageQueueStore().apply_steered_metadata(meta),
    degrade_steering: () => useMessageQueueStore().on_run_end()
  },
  post: postSteer
})

/** metadata 的类型守卫（G3 渲染 badge / 喂桥时用） */
export type { SteeredMetadata }
export function read_steered_metadata(meta: unknown): SteeredMetadata | null {
  if (!meta || typeof meta !== 'object') return null
  const m = meta as SteeredMetadata
  if (m.steered !== true || typeof m.queueId !== 'string') return null
  return m
}