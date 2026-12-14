/**
 * 本文件用途：SE-6F clarify store slice（澄清卡状态 + 纯 reducer 核心）。
 * 依据契约：
 *   - ADR D58（§16.8）/ SE-0 动作 1/2/3：clarify 只走 conversation_message.metadata.clarify，
 *     **只 patchCard，禁 append 新消息**；status 四态 awaiting_input/resolved/superseded/expired；
 *   - SE-5 扩展点：sessionCards `patch_card(card_id, {status})`（clarify/queue 复用，带 version 守卫）；
 *   - SE-6F 卡动作 3：state clarifyByCardId + applyClarify/resolveClarify/supersedeClarify + activeClarify。
 * 主要责任：
 *   1. 纯函数 reducer（reduceClarify / questionsFor / activeClarifyEntry）零 IO 可 vitest 单测；
 *   2. Pinia 薄包装：commit 到 reactive Map（局部重渲），状态变化时只 patch 对应任务卡 status；
 *   3. 不另立消息真源：本仓没有 messages，clarify 卡是 assistant message metadata 的渲染。
 * 边界：
 *   - 不改 sessionCards.ts（其 patch_card 是 SE-5 预留通道）；不 append 消息；不重造评估器；
 *   - 不静默丢弃 newIntents：resume 结果的 new_intents 全量保留在 entry.newIntents（供 UI 通知/G3 消费）。
 */
import { computed, reactive } from 'vue'
import { defineStore } from 'pinia'
import { card_id_of, useSessionCardsStore } from '@/stores/sessionCards'
import {
  dedupeStrings,
  parseClarifyMetadata,
  visibleQuestions,
  type ClarifyMetadata,
  type ClarifyQuestion,
  type ClarifyStatus
} from '@/utils/clarifyResume'

/* ---------------------------------- 类型 ---------------------------------- */

/** 单张澄清卡的 slice 值（cardId 为 metadata.clarify.cardId，不另立消息真源） */
export interface ClarifyEntry {
  cardId: string
  /** 所属任务（apply 时由调用方从 conversation_message.task_id 传入；可能为 null） */
  taskId: number | null
  round: number
  resumeToken: string
  status: ClarifyStatus
  questions: ClarifyQuestion[]
  slots: string[]
  defaultIfSkipped: Record<string, unknown>
  assumptionNote: string
  /** 已确认过的槽位（V-2：同 slot 已 resolved 不再追问；权威记忆去重仍是 SE-6B） */
  resolvedSlots: string[]
  slotPatch: Record<string, unknown>
  newIntents: string[]
  skipped: boolean
}

export interface ClarifyState {
  by_card_id: Map<string, ClarifyEntry>
}

/** resolveClarify 的入参（newIntents 来自 resume 响应 new_intents，去重保留） */
export interface ClarifyResolveResult {
  newIntents?: readonly string[]
  assumptionNote?: string | null
  slotPatch?: Record<string, unknown> | null
  skipped?: boolean
}

export type ClarifyReducerEvent =
  | { type: 'APPLY'; metadata: unknown; taskId?: number | null }
  | { type: 'RESOLVE'; cardId: string; result?: ClarifyResolveResult }
  | { type: 'SUPERSEDE'; cardId: string; reason?: string }
  | { type: 'EXPIRE'; cardId: string }

/* ------------------------------ 纯函数核心（零 IO） ------------------------------ */

export function emptyClarifyState(): ClarifyState {
  return { by_card_id: new Map() }
}

/** 终态：已确认/已作废/已过期（迟到的 awaiting_input 不得回退覆盖） */
export function isTerminalClarifyStatus(status: ClarifyStatus): boolean {
  return status !== 'awaiting_input'
}

function withEntry(state: ClarifyState, entry: ClarifyEntry): ClarifyState {
  const by_card_id = new Map(state.by_card_id)
  by_card_id.set(entry.cardId, entry)
  return { by_card_id }
}

/**
 * 纯 reducer：APPLY（metadata → entry，新 token 覆盖旧 token）/ RESOLVE / SUPERSEDE / EXPIRE。
 * 返回引用不变的 state 表示事件被丢弃（metadata 不完整 / 卡不存在 / 终态后迟到）。
 */
export function reduceClarify(state: ClarifyState, event: ClarifyReducerEvent): ClarifyState {
  switch (event.type) {
    case 'APPLY': {
      const parsed = parseClarifyMetadata(event.metadata)
      if (!parsed) return state
      return applyParsed(state, parsed, event.taskId ?? null)
    }

    case 'RESOLVE': {
      const prev = state.by_card_id.get(event.cardId)
      if (!prev || prev.status !== 'awaiting_input') return state
      const result = event.result ?? {}
      const resolved = new Set(prev.resolvedSlots)
      for (const q of prev.questions) resolved.add(q.slot)
      const next: ClarifyEntry = {
        ...prev,
        status: 'resolved',
        resolvedSlots: Array.from(resolved),
        slotPatch: result.slotPatch ? { ...prev.slotPatch, ...result.slotPatch } : prev.slotPatch,
        newIntents: dedupeStrings([...prev.newIntents, ...(result.newIntents ?? [])]),
        assumptionNote: String(result.assumptionNote ?? '').trim() || prev.assumptionNote,
        skipped: Boolean(result.skipped) || prev.skipped
      }
      return withEntry(state, next)
    }

    case 'SUPERSEDE':
    case 'EXPIRE': {
      const prev = state.by_card_id.get(event.cardId)
      if (!prev || prev.status !== 'awaiting_input') return state
      // 内容（questions/slotPatch/assumptionNote）保留 → 组件灰显但可展开（V-8）；
      // 不作废槽位（槽位 resolved 只由用户提交/历史 resolved metadata 产生，V-2）
      return withEntry(state, {
        ...prev,
        status: event.type === 'SUPERSEDE' ? 'superseded' : 'expired'
      })
    }
  }
}

function applyParsed(
  state: ClarifyState,
  parsed: ClarifyMetadata,
  taskId: number | null
): ClarifyState {
  const prev = state.by_card_id.get(parsed.cardId)

  // 终态后、同 resumeToken 迟到的 awaiting_input（重连全量恢复/历史回放）→ 只补 assumptionNote，不回退状态；
  // 新 resumeToken = 新一轮澄清（V-2：已 resolved 槽位仍过滤，但状态允许进入新一轮）
  if (
    prev &&
    isTerminalClarifyStatus(prev.status) &&
    parsed.status === 'awaiting_input' &&
    parsed.resumeToken === prev.resumeToken
  ) {
    if (parsed.assumptionNote && parsed.assumptionNote !== prev.assumptionNote) {
      return withEntry(state, { ...prev, assumptionNote: parsed.assumptionNote })
    }
    return state
  }

  const resolved = new Set(prev?.resolvedSlots ?? [])
  // 只有 resolved 才代表「已回答」；superseded/expired 只灰禁，问题内容保留可展开（V-8）
  if (parsed.status === 'resolved') {
    for (const q of parsed.questions) resolved.add(q.slot)
  }

  const next: ClarifyEntry = {
    cardId: parsed.cardId,
    taskId: taskId ?? prev?.taskId ?? null,
    round: parsed.round || prev?.round || 0,
    resumeToken: parsed.resumeToken,
    status: parsed.status,
    // 新 metadata 的 questions 优先；缺省时保留上一轮（不因空数组丢内容）
    questions: parsed.questions.length ? parsed.questions : (prev?.questions ?? []),
    slots: parsed.slots.length ? parsed.slots : (prev?.slots ?? []),
    defaultIfSkipped: Object.keys(parsed.defaultIfSkipped).length
      ? parsed.defaultIfSkipped
      : (prev?.defaultIfSkipped ?? {}),
    assumptionNote: parsed.assumptionNote || prev?.assumptionNote || '',
    resolvedSlots: Array.from(resolved),
    slotPatch: prev?.slotPatch ?? {},
    newIntents: prev?.newIntents ?? [],
    skipped: prev?.skipped ?? false
  }
  return withEntry(state, next)
}

export function clarifyEntry(state: ClarifyState, cardId: string): ClarifyEntry | null {
  return state.by_card_id.get(cardId) ?? null
}

/** 渲染层可见问题：过滤已 resolved 槽位（V-2） */
export function questionsFor(state: ClarifyState, cardId: string): ClarifyQuestion[] {
  const entry = clarifyEntry(state, cardId)
  if (!entry) return []
  return visibleQuestions(entry.questions, entry.resolvedSlots)
}

/** getter：当前唯一 awaiting_input 卡（多卡并存时按插入序取第一张） */
export function activeClarifyEntry(state: ClarifyState): ClarifyEntry | null {
  for (const entry of state.by_card_id.values()) {
    if (entry.status === 'awaiting_input') return entry
  }
  return null
}

/** 所有卡的 newIntents（去重保序；G3 可挂时间线 notice，ClarifyCard 内联也读 entry.newIntents） */
export function allNewIntents(state: ClarifyState): string[] {
  const out: string[] = []
  for (const entry of state.by_card_id.values()) out.push(...entry.newIntents)
  return dedupeStrings(out)
}

/* ------------------------------ Pinia 薄包装 ------------------------------ */

export const useClarifyStore = defineStore('clarify', () => {
  /** 响应式索引：组件只读自己的 key（局部重渲） */
  const clarify_by_card_id = reactive(new Map<string, ClarifyEntry>())
  let pure_state: ClarifyState = emptyClarifyState()

  function commit(next: ClarifyState): void {
    const before = pure_state
    pure_state = next
    if (before.by_card_id === next.by_card_id) return
    for (const [id, entry] of next.by_card_id) {
      if (before.by_card_id.get(id) !== entry) clarify_by_card_id.set(id, entry)
    }
    for (const id of before.by_card_id.keys()) {
      if (!next.by_card_id.has(id)) clarify_by_card_id.delete(id)
    }
  }

  /** 只 patch 任务卡 status（SE-5 预留通道）；卡尚不存在时跳过，slice 仍保留 clarify 态 */
  function patch_card_status(task_id: number | null, card_id: string, status: ClarifyStatus): void {
    const target = task_id != null ? card_id_of(task_id) : card_id
    const cards = useSessionCardsStore()
    const current = cards.card(target)
    if (current && current.status === status) return
    cards.patch_card(target, { status })
  }

  function entry(cardId: string): ClarifyEntry | null {
    return clarify_by_card_id.get(cardId) ?? null
  }

  function questions_for(cardId: string): ClarifyQuestion[] {
    const item = entry(cardId)
    if (!item) return []
    return visibleQuestions(item.questions, item.resolvedSlots)
  }

  /**
   * 入态：conversation_message.metadata.clarify → slice + patchCard(awaiting_input/resolved/…)。
   * @returns 归一化后的 entry（metadata 不完整返回 null，不渲染卡）
   */
  function applyClarify(metadata: unknown, taskId: number | null = null): ClarifyEntry | null {
    const parsed = parseClarifyMetadata(metadata)
    if (!parsed) return null
    const next = reduceClarify(pure_state, { type: 'APPLY', metadata, taskId })
    const changed = next !== pure_state
    commit(next)
    const current = entry(parsed.cardId)
    // 只有真正变更才 patch，且以 slice 里的有效状态为准（同 token 迟到回放不把卡打回 awaiting_input）
    if (changed && current) {
      patch_card_status(taskId ?? current.taskId, parsed.cardId, current.status)
    }
    return current
  }

  /** 提交成功：patchCard(resolved) + 保留 newIntents/assumptionNote（禁静默丢弃） */
  function resolveClarify(cardId: string, result: ClarifyResolveResult = {}): ClarifyEntry | null {
    const prev = entry(cardId)
    if (!prev || prev.status !== 'awaiting_input') return prev
    commit(reduceClarify(pure_state, { type: 'RESOLVE', cardId, result }))
    patch_card_status(prev.taskId, cardId, 'resolved')
    return entry(cardId)
  }

  /** 作废（tasks.status 派生 superseded / 后端 metadata status=superseded）：灰显保留 */
  function supersedeClarify(cardId: string): ClarifyEntry | null {
    const prev = entry(cardId)
    if (!prev || prev.status !== 'awaiting_input') return prev
    commit(reduceClarify(pure_state, { type: 'SUPERSEDE', cardId }))
    patch_card_status(prev.taskId, cardId, 'superseded')
    return entry(cardId)
  }

  /** 过期（等待超时/TTL）：灰显保留 */
  function expireClarify(cardId: string): ClarifyEntry | null {
    const prev = entry(cardId)
    if (!prev || prev.status !== 'awaiting_input') return prev
    commit(reduceClarify(pure_state, { type: 'EXPIRE', cardId }))
    patch_card_status(prev.taskId, cardId, 'expired')
    return entry(cardId)
  }

  /** getter：当前 awaiting_input 卡（按 insertion order） */
  const activeClarify = computed<ClarifyEntry | null>(() => {
    for (const item of clarify_by_card_id.values()) {
      if (item.status === 'awaiting_input') return item
    }
    return null
  })

  /**
   * 指定任务的第一张待回答澄清卡（输入框上方问题面板用）。
   * 不能直接取 activeClarify：旧任务残留的 awaiting 卡会抢占，导致当前任务的问题不显示。
   */
  function active_clarify_for(task_id: number | null): ClarifyEntry | null {
    for (const item of clarify_by_card_id.values()) {
      if (item.status !== 'awaiting_input') continue
      if (task_id != null && item.taskId != null && item.taskId !== task_id) continue
      return item
    }
    return null
  }

  /** getter：全部 newIntents（去重保序） */
  const all_new_intents = computed<string[]>(() => {
    const out: string[] = []
    for (const item of clarify_by_card_id.values()) out.push(...item.newIntents)
    return dedupeStrings(out)
  })

  function reset(): void {
    pure_state = emptyClarifyState()
    clarify_by_card_id.clear()
  }

  function snapshot(): ClarifyEntry[] {
    return Array.from(pure_state.by_card_id.values())
  }

  return {
    clarify_by_card_id,
    clarifyByCardId: clarify_by_card_id,
    activeClarify,
    active_clarify_for,
    all_new_intents,
    entry,
    questions_for,
    applyClarify,
    resolveClarify,
    supersedeClarify,
    expireClarify,
    reset,
    snapshot
  }
})