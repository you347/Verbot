/**
 * 本文件用途：SE-5 双仓基座 —— cards 仓（任务卡状态）+ 纯函数核心。
 * 依据契约：
 *   - ADR D58（§16.8）：card.version 本地单调；幂等键 (task_id, step_order, status)；
 *     乱序丢弃 version<=current / step_order 回退；superseded 由 tasks.status 派生；
 *     restoreFromSnapshot 按仓重建（禁从 messages 反推任务态）；
 *     buildTurnIndex(messages) 只 role==='user' → {turnId,round,title,ts}。
 *   - SE-0 动作 5（契约冻结）；SE-5 卡动作 1/6。
 * 边界：
 *   - messages 仓仍在 stores/session.ts（append-only，id>0 去重），本仓不复制消息；
 *     任务事件只 patchCard，绝不 append 消息。
 *   - 纯函数零 IO、零 Vue 依赖（除末尾 Pinia 包装外），可 vitest 单测。
 */
import { reactive, watch } from 'vue'
import { defineStore } from 'pinia'
import { useSessionStore } from '@/stores/session'
import { useTaskStore } from '@/stores/task'
import type { TaskProgressEventData } from '@/ws/client'

/* ------------------------------ 类型（D58 字段冻结） ------------------------------ */

export interface CardStep {
  step_order: number
  status: string
  description: string
  tool_used: string
  step_type?: string | null
  parent_step_id?: number | null
  tags?: { icon: string; label: string; color?: string | null }[] | null
  duration_ms?: number | null
}

/** D58：cards 仓 Map 值；lastStepOrder 为内部单调水位（不参与 UI 契约） */
export interface CardState {
  cardId: string
  taskId: number
  version: number
  status: string
  round: number
  title: string
  progress: number
  steps: CardStep[]
  supersededBy: { newTaskId: number; newRound?: number } | null
  traceId: string | null
  lastStepOrder: number
}

export interface CardsState {
  cards: Map<string, CardState>
  seen: Set<string>
}

export interface TaskSummary {
  id: number
  title: string
  status: string
  created_at: string
  started_at?: string | null
  completed_at?: string | null
  session_id?: string | null
}

export type SessionCardsEvent =
  /** 消息仓事件：cards 仓无状态变化（消息由 session.ts 负责 append-only） */
  | { type: 'MESSAGE_APPENDED' }
  | { type: 'TASK_CREATED'; task: TaskSummary; round: number }
  | { type: 'TASK_PROGRESS' } & Pick<
      TaskProgressEventData,
      'task_id' | 'step_order' | 'progress' | 'step_description' | 'tool_used'
    > &
      Partial<Pick<TaskProgressEventData, 'step_type' | 'parent_step_id' | 'tags' | 'total_steps'>>
  | {
      type: 'TASK_STATUS'
      task_id: number
      status: string
      supersededBy?: { newTaskId: number; newRound?: number } | null
    }

export interface CardPatch {
  status?: string
  progress?: number
  title?: string
  round?: number
  steps?: CardStep[]
  supersededBy?: { newTaskId: number; newRound?: number } | null
  traceId?: string | null
  /** 可选乱序守卫：version <= current 时丢弃（D58） */
  version?: number
}

export interface CardsSnapshot {
  cards: CardState[]
  seen?: string[]
}

/** D58：superseded 状态派生（无 ROUND_SUPERSEDED 事件，不造第二真源） */
export const SUPERSEDED_STATUSES: readonly string[] = ['cancelled', 'retrying', 'mandate-revoked']
const TERMINAL_STATUSES: ReadonlySet<string> = new Set(['done', 'error', 'failed', ...SUPERSEDED_STATUSES])

export function is_superseded_status(status: string | null | undefined): boolean {
  return SUPERSEDED_STATUSES.includes(String(status ?? ''))
}

export function is_superseded(card: CardState | null | undefined): boolean {
  if (!card) return false
  return card.supersededBy != null || is_superseded_status(card.status)
}

export function card_id_of(task_id: number): string {
  return `task:${task_id}`
}

export function empty_cards_state(): CardsState {
  return { cards: new Map(), seen: new Set() }
}

/* ------------------------------ 轮次索引（D58 冻结） ------------------------------ */

export interface TurnInput {
  id: number
  role: string
  content: string
  created_at: string
}

export interface TurnIndexEntry {
  turnId: string
  round: number
  title: string
  ts: string
}

/** title 清洗：strip Markdown/code → collapse whitespace → truncate 28 → empty="第 N 轮" */
export function clean_turn_title(content: string, round: number): string {
  let text = String(content ?? '')
  text = text.replace(/```[\s\S]*?```/g, ' ')
  text = text.replace(/~~~[\s\S]*?~~~/g, ' ')
  text = text.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1')
  text = text.replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
  text = text.replace(/`([^`]*)`/g, '$1')
  text = text.replace(/^\s{0,3}#{1,6}\s+/gm, '')
  text = text.replace(/^\s{0,3}>\s?/gm, '')
  text = text.replace(/[*_~]+/g, '')
  text = text.replace(/\s+/g, ' ').trim()
  const chars = Array.from(text)
  const title = chars.slice(0, 28).join('').trim()
  return title || `第 ${round} 轮`
}

/** D58：只 role==='user'；id<=0（本地乐观/兜底）给临时 turnId，不冒充持久锚点 */
export function buildTurnIndex(messages: readonly TurnInput[]): TurnIndexEntry[] {
  const out: TurnIndexEntry[] = []
  for (const m of messages) {
    if (m.role !== 'user') continue
    const round = out.length + 1
    out.push({
      turnId: m.id > 0 ? `msg:${m.id}` : `tmp:${round}`,
      round,
      title: clean_turn_title(m.content, round),
      ts: m.created_at
    })
  }
  return out
}

/* ------------------------------ 纯函数核心（零 IO） ------------------------------ */

function make_card(task_id: number, round = 0, title = ''): CardState {
  return {
    cardId: card_id_of(task_id),
    taskId: task_id,
    version: 0,
    status: 'created',
    round,
    title: title || `任务 #${task_id}`,
    progress: 0,
    steps: [],
    supersededBy: null,
    traceId: null,
    lastStepOrder: -1
  }
}

function with_card(state: CardsState, card: CardState): CardsState {
  const cards = new Map(state.cards)
  cards.set(card.cardId, card)
  return { cards, seen: state.seen }
}

function with_seen(state: CardsState, key: string): CardsState {
  const seen = new Set(state.seen)
  seen.add(key)
  return { cards: state.cards, seen }
}

function merge_step(steps: readonly CardStep[], incoming: CardStep): CardStep[] {
  const by_order = new Map<number, CardStep>()
  for (const s of steps) by_order.set(s.step_order, s)
  const prev = by_order.get(incoming.step_order)
  by_order.set(incoming.step_order, { ...prev, ...incoming })
  // 推进到第 N 步 ⇒ 之前的 running 步骤收口（对齐 task.ts applyProgress 单调语义）
  for (const [order, step] of by_order) {
    if (order < incoming.step_order && step.status === 'running') {
      by_order.set(order, { ...step, status: 'done' })
    }
  }
  return Array.from(by_order.values()).sort((a, b) => a.step_order - b.step_order)
}

/**
 * 纯函数：仓库事件 → 新状态。返回引用不变的 state 表示事件被完全丢弃（幂等/乱序/终态后迟到）。
 * 幂等键严格按 D58：(task_id, step_order, status)；TASK_PROGRESS 的 status 取 "running"。
 */
export function reduceEvent(state: CardsState, event: SessionCardsEvent): CardsState {
  switch (event.type) {
    case 'MESSAGE_APPENDED':
      return state

    case 'TASK_CREATED': {
      const id = card_id_of(event.task.id)
      const cur = state.cards.get(id)
      if (!cur) {
        return with_card(state, {
          ...make_card(event.task.id, event.round, event.task.title),
          status: String(event.task.status ?? 'created')
        })
      }
      return with_card(state, {
        ...cur,
        round: event.round || cur.round,
        title: event.task.title || cur.title
      })
    }

    case 'TASK_STATUS': {
      const id = card_id_of(event.task_id)
      const cur = state.cards.get(id) ?? make_card(event.task_id)
      const key = `${event.task_id}:${cur.lastStepOrder}:${event.status}`
      if (state.seen.has(key)) return state
      const next: CardState = {
        ...cur,
        version: cur.version + 1,
        status: event.status,
        supersededBy: event.supersededBy ?? cur.supersededBy
      }
      return with_seen(with_card(state, next), key)
    }

    case 'TASK_PROGRESS': {
      const id = card_id_of(event.task_id)
      const cur = state.cards.get(id) ?? make_card(event.task_id)
      if (TERMINAL_STATUSES.has(cur.status)) return state
      const status = 'running'
      const key = `${event.task_id}:${event.step_order}:${status}`
      if (state.seen.has(key)) return state
      if (cur.lastStepOrder >= 0 && event.step_order < cur.lastStepOrder) return state
      const step: CardStep = {
        step_order: event.step_order,
        status,
        description: String(event.step_description ?? ''),
        tool_used: String(event.tool_used ?? ''),
        step_type: event.step_type ?? null,
        parent_step_id: event.parent_step_id ?? null,
        tags: event.tags ?? null
      }
      const next: CardState = {
        ...cur,
        version: cur.version + 1,
        status,
        progress: Math.max(0, Math.min(100, Number(event.progress) || 0)),
        steps: merge_step(cur.steps, step),
        lastStepOrder: Math.max(cur.lastStepOrder, event.step_order)
      }
      return with_seen(with_card(state, next), key)
    }
  }
}

/** 扩展通道（Wave3 clarify/queue 复用）：只 patch 指定 card，不 append 消息 */
export function patchCard(state: CardsState, card_id: string, patch: CardPatch): CardsState {
  const cur = state.cards.get(card_id)
  if (!cur) return state
  if (patch.version != null && patch.version <= cur.version) return state
  const next: CardState = {
    ...cur,
    ...(patch.status != null ? { status: patch.status } : {}),
    ...(patch.progress != null ? { progress: Math.max(0, Math.min(100, patch.progress)) } : {}),
    ...(patch.title != null ? { title: patch.title } : {}),
    ...(patch.round != null ? { round: patch.round } : {}),
    ...(patch.steps != null ? { steps: [...patch.steps].sort((a, b) => a.step_order - b.step_order) } : {}),
    ...(patch.supersededBy !== undefined ? { supersededBy: patch.supersededBy } : {}),
    ...(patch.traceId !== undefined ? { traceId: patch.traceId } : {}),
    version: cur.version + 1
  }
  return with_card(state, next)
}

/** 快照同步（GET /tasks?session_id 首屏）：不 bump version；缺失的任务卡保留不删 */
export function syncTasks(state: CardsState, tasks: readonly TaskSummary[]): CardsState {
  let cards = state.cards
  tasks.forEach((task, index) => {
    const round = index + 1
    const cur = cards.get(card_id_of(task.id))
    const next_round = cur?.round || round
    const next_title = task.title || cur?.title || `任务 #${task.id}`
    const next_status = cur && cur.version > 0 ? cur.status : String(task.status ?? cur?.status ?? 'created')
    if (
      cur &&
      cur.round === next_round &&
      cur.title === next_title &&
      cur.status === next_status
    ) {
      return // 引用保持不变 → 只读到本 key 的 TaskCard 不重渲
    }
    const next: CardState = cur
      ? { ...cur, round: next_round, title: next_title, status: next_status }
      : { ...make_card(task.id, next_round, next_title), status: next_status }
    const copy = new Map(cards)
    copy.set(next.cardId, next)
    cards = copy
  })
  return cards === state.cards ? state : { cards, seen: state.seen }
}

/**
 * D58：按仓重建（只吃 cards 快照，**没有 messages 入参** → 结构上禁止从消息反推任务态）。
 * 同 cardId 版本回退丢弃（version<=current）。
 */
export function restoreFromSnapshot(snapshot: CardsSnapshot): CardsState {
  const cards = new Map<string, CardState>()
  for (const card of snapshot.cards ?? []) {
    const prev = cards.get(card.cardId)
    if (prev && card.version <= prev.version) continue
    cards.set(card.cardId, {
      ...card,
      steps: [...(card.steps ?? [])].sort((a, b) => a.step_order - b.step_order)
    })
  }
  return { cards, seen: new Set(snapshot.seen ?? []) }
}

/* ------------------------------ Pinia 包装（薄层） ------------------------------ */

export const useSessionCardsStore = defineStore('sessionCards', () => {
  /** 响应式索引只按 key 暴露：TaskCard 只读自己的 card → card:changed 局部重渲 */
  const cards = reactive(new Map<string, CardState>())
  let pure_state: CardsState = empty_cards_state()
  let bound = false

  function commit(next: CardsState): void {
    const before = pure_state
    pure_state = next
    if (before.cards !== next.cards) {
      for (const [id, card] of next.cards) {
        if (before.cards.get(id) !== card) cards.set(id, card)
      }
      for (const id of before.cards.keys()) {
        if (!next.cards.has(id)) cards.delete(id)
      }
    }
  }

  function card(card_id: string): CardState | undefined {
    return cards.get(card_id)
  }

  function get_card_for_task(task_id: number): CardState | undefined {
    return cards.get(card_id_of(task_id))
  }

  function apply_event(event: SessionCardsEvent): void {
    commit(reduceEvent(pure_state, event))
  }

  function patch_card(card_id: string, patch: CardPatch): void {
    commit(patchCard(pure_state, card_id, patch))
  }

  function sync_tasks(tasks: readonly TaskSummary[]): void {
    commit(syncTasks(pure_state, tasks))
  }

  function restore(snapshot: CardsSnapshot): void {
    commit(restoreFromSnapshot(snapshot))
  }

  function snapshot(): CardsSnapshot {
    return {
      cards: Array.from(pure_state.cards.values()).map((c) => ({ ...c, steps: c.steps.map((s) => ({ ...s })) })),
      seen: Array.from(pure_state.seen)
    }
  }

  function reset(): void {
    pure_state = empty_cards_state()
    cards.clear()
  }

  /** 事件源适配：session.tasks 快照 + task.live_progress/current_task 实时 patch（不改 ws/client 外部接口） */
  function bind_feed(): void {
    if (bound) return
    bound = true
    const session = useSessionStore()
    const task = useTaskStore()
    const as_summaries = (list: readonly TaskSummary[]): TaskSummary[] =>
      list.map((t) => ({
        id: t.id,
        title: t.title,
        status: String(t.status ?? ''),
        created_at: t.created_at,
        started_at: t.started_at ?? null,
        completed_at: t.completed_at ?? null,
        session_id: t.session_id ?? null
      }))
    watch(
      () => session.tasks,
      (list) => sync_tasks(as_summaries(list)),
      { deep: true, immediate: true }
    )
    watch(
      () => session.current_session_id,
      () => {
        reset()
        sync_tasks(as_summaries(session.tasks))
      }
    )
    watch(
      () => task.live_progress,
      (progress) => {
        if (!progress) return
        apply_event({ type: 'TASK_PROGRESS', ...progress })
      }
    )
    watch(
      () => task.current_task,
      (current) => {
        if (!current) return
        apply_event({
          type: 'TASK_STATUS',
          task_id: current.id,
          status: String(current.status ?? '')
        })
      },
      { deep: true }
    )
  }

  bind_feed()

  return {
    cards,
    card,
    get_card_for_task,
    apply_event,
    patch_card,
    sync_tasks,
    restore,
    snapshot,
    reset
  }
})