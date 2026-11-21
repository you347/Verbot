/**
 * 本文件用途：SE-5 双仓映射纯函数单测（零 IO、不挂载组件）。
 * 依据契约：ADR D58（§16.8）+ SE-0 动作 5（契约冻结）+ SE-5 卡动作 1/6。
 * 覆盖：buildTurnIndex（只 user / title 清洗 28 / empty 兜底）、幂等键 (task_id,step_order,status)、
 *       version 本地单调、乱序/迟到丢弃、superseded 派生与保留、restoreFromSnapshot 按仓重建（无 messages 入参）、
 *       任务事件不 append 消息（cards 仓结构上只有 cards/seen）。
 * 说明：真壳/刷新一致性（V-8 真机部分）由主控 G2 跑，本文件只钉纯逻辑。
 */
import { describe, expect, it } from 'vitest'
import {
  buildTurnIndex,
  card_id_of,
  clean_turn_title,
  empty_cards_state,
  is_superseded,
  patchCard,
  reduceEvent,
  restoreFromSnapshot,
  syncTasks,
  type CardsState,
  type SessionCardsEvent,
  type TaskSummary
} from '@/stores/sessionCards'

function task(id: number, status = 'executing'): TaskSummary {
  return {
    id,
    title: `任务 ${id}`,
    status,
    created_at: '2026-11-20T10:00:00.000Z',
    started_at: null,
    completed_at: null,
    session_id: 's-1'
  }
}

function progress(task_id: number, step_order: number, value = 10): SessionCardsEvent {
  return {
    type: 'TASK_PROGRESS',
    task_id,
    step_order,
    progress: value,
    step_description: `步骤 ${step_order}`,
    tool_used: 'file_read',
    step_type: 'action',
    parent_step_id: null,
    tags: null
  }
}

function version_of(state: CardsState, task_id: number): number {
  return state.cards.get(card_id_of(task_id))?.version ?? -1
}

describe('buildTurnIndex（D58 冻结口径）', () => {
  it('只收 role==user；轮次 1-based；id>0 用 msg: 前缀、id<=0 用 tmp:', () => {
    const index = buildTurnIndex([
      { id: 11, role: 'user', content: '第一问', created_at: 't1' },
      { id: 12, role: 'assistant', content: '回答', created_at: 't2' },
      { id: 13, role: 'user', content: '第二问', created_at: 't3' },
      { id: 0, role: 'user', content: '本地乐观', created_at: 't4' },
      { id: -1, role: 'assistant', content: '兜底消息', created_at: 't5' }
    ])
    expect(index.map((t) => t.round)).toEqual([1, 2, 3])
    expect(index.map((t) => t.turnId)).toEqual(['msg:11', 'msg:13', 'tmp:3'])
    expect(index.map((t) => t.ts)).toEqual(['t1', 't3', 't4'])
  })

  it('title：strip Markdown/code → collapse → truncate 28 → empty="第 N 轮"', () => {
    const title = clean_turn_title(
      '## 标题\n\n**加粗** `行内` [链接](https://x) ![图](https://y)\n```js\nconst a = 1\n```\n1. 保编号',
      2
    )
    expect(title).not.toContain('```')
    expect(title).not.toContain('##')
    expect(title).not.toContain('**')
    expect(title).not.toContain('`')
    expect(title).not.toContain('https://')
    expect(title).toContain('加粗')
    expect(title).toContain('链接')
    expect(title).toContain('1. 保编号')
    expect(Array.from(title).length).toBeLessThanOrEqual(28)
  })

  it('title 超长截断到 28 个字符（按码点）', () => {
    const title = clean_turn_title('问'.repeat(40), 1)
    expect(Array.from(title)).toHaveLength(28)
  })

  it('空内容/纯空白回退「第 N 轮」', () => {
    expect(clean_turn_title('   \n\t ', 4)).toBe('第 4 轮')
    expect(clean_turn_title('```\ncode only\n```', 5)).toBe('第 5 轮')
  })
})

describe('reduceEvent：幂等 / version 单调 / 乱序丢弃（D58）', () => {
  it('MESSAGE_APPENDED 对 cards 仓是 no-op（消息仓在 session.ts，本仓不复制消息）', () => {
    const state = empty_cards_state()
    const next = reduceEvent(state, { type: 'MESSAGE_APPENDED' })
    expect(next).toBe(state)
    expect(Object.keys(state).sort()).toEqual(['cards', 'seen'])
    expect('messages' in state).toBe(false)
  })

  it('TASK_CREATED 建卡 version=0；重复 created 不 bump', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(42), round: 1 })
    expect(version_of(state, 42)).toBe(0)
    const again = reduceEvent(state, { type: 'TASK_CREATED', task: task(42), round: 1 })
    expect(version_of(again, 42)).toBe(0)
  })

  it('同 TASK_PROGRESS 注入 ×3 → version 只 +1，步骤不重复（无 message 可增）', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(7), round: 1 })
    const ev = progress(7, 1, 30)
    state = reduceEvent(state, ev)
    state = reduceEvent(state, ev)
    state = reduceEvent(state, ev)
    expect(version_of(state, 7)).toBe(1)
    expect(state.cards.get(card_id_of(7))?.steps).toHaveLength(1)
    expect(state.seen.size).toBe(1)
  })

  it('step_order 单调：第 2 步推进后，第 1 步收口 done', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(8), round: 1 })
    state = reduceEvent(state, progress(8, 1, 10))
    state = reduceEvent(state, progress(8, 2, 60))
    const card = state.cards.get(card_id_of(8))
    expect(card?.version).toBe(2)
    expect(card?.steps.map((s) => [s.step_order, s.status])).toEqual([
      [1, 'done'],
      [2, 'running']
    ])
  })

  it('step_order 回退（2 → 1）被丢弃，状态不倒退', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(9), round: 1 })
    state = reduceEvent(state, progress(9, 2, 50))
    const before = state
    state = reduceEvent(state, progress(9, 1, 5))
    expect(state).toBe(before)
    expect(version_of(state, 9)).toBe(1)
  })

  it('终态后的迟到 progress 被丢弃', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(10), round: 1 })
    state = reduceEvent(state, { type: 'TASK_STATUS', task_id: 10, status: 'done' })
    const before = state
    state = reduceEvent(state, progress(10, 3, 90))
    expect(state).toBe(before)
    expect(version_of(state, 10)).toBe(1)
  })

  it('TASK_STATUS 重复同一终态只 +1 次 version', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(11), round: 1 })
    state = reduceEvent(state, { type: 'TASK_STATUS', task_id: 11, status: 'done' })
    state = reduceEvent(state, { type: 'TASK_STATUS', task_id: 11, status: 'done' })
    expect(version_of(state, 11)).toBe(1)
    expect(state.cards.get(card_id_of(11))?.status).toBe('done')
  })

  it('superseded 由 tasks.status 派生（cancelled/retrying/mandate-revoked 保留不删）', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(12), round: 1 })
    state = reduceEvent(state, { type: 'TASK_STATUS', task_id: 12, status: 'cancelled' })
    const card = state.cards.get(card_id_of(12))
    expect(card).toBeTruthy()
    expect(is_superseded(card)).toBe(true)
    expect(card?.status).toBe('cancelled')
  })
})

describe('patchCard：扩展通道 + 乱序 version 守卫', () => {
  it('version<=current 的 patch 被丢弃', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(20), round: 1 })
    state = reduceEvent(state, progress(20, 1, 10))
    const before = state
    state = patchCard(state, card_id_of(20), { version: 1, progress: 99 })
    expect(state).toBe(before)
  })

  it('合法 patch +1 version，可置 supersededBy（Wave3 只 patch 不 append）', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(21), round: 1 })
    state = patchCard(state, card_id_of(21), {
      supersededBy: { newTaskId: 99, newRound: 2 },
      status: 'cancelled'
    })
    const card = state.cards.get(card_id_of(21))
    expect(card?.version).toBe(1)
    expect(card?.supersededBy).toEqual({ newTaskId: 99, newRound: 2 })
    expect(is_superseded(card)).toBe(true)
    expect('messages' in state).toBe(false)
  })

  it('未建卡的 patch 不凭空造卡', () => {
    const state = empty_cards_state()
    expect(patchCard(state, card_id_of(404), { progress: 1 })).toBe(state)
  })
})

describe('syncTasks / restoreFromSnapshot（按仓重建，禁从 messages 反推）', () => {
  it('首屏 tasks → 按升序编号建卡；不删除已有卡；不 bump version', () => {
    let state = empty_cards_state()
    state = reduceEvent(state, { type: 'TASK_CREATED', task: task(30), round: 1 })
    state = reduceEvent(state, progress(30, 1, 20))
    state = syncTasks(state, [task(30, 'executing'), task(31, 'done')])
    expect(version_of(state, 30)).toBe(1)
    expect(state.cards.get(card_id_of(30))?.round).toBe(1)
    expect(state.cards.get(card_id_of(31))?.round).toBe(2)
    expect(state.cards.size).toBe(2)
  })

  it('缺失的历史任务卡保留（不因列表缺项被删）', () => {
    let state = reduceEvent(empty_cards_state(), { type: 'TASK_CREATED', task: task(40), round: 1 })
    state = syncTasks(state, [])
    expect(state.cards.has(card_id_of(40))).toBe(true)
  })

  it('restoreFromSnapshot 只吃 cards 快照（无 messages 入参），同 id 低版本丢弃', () => {
    const seed = reduceEvent(empty_cards_state(), { type: 'TASK_CREATED', task: task(50), round: 1 })
    const card = seed.cards.get(card_id_of(50))!
    const restored = restoreFromSnapshot({
      cards: [
        { ...card, version: 5, status: 'done' },
        { ...card, version: 3, status: 'executing' }
      ],
      seen: ['50:1:running']
    })
    expect(restored.cards.get(card_id_of(50))?.version).toBe(5)
    expect(restored.cards.get(card_id_of(50))?.status).toBe('done')
    expect(restored.seen.has('50:1:running')).toBe(true)
  })

  it('空快照 → 空仓（不造卡）', () => {
    const restored = restoreFromSnapshot({ cards: [] })
    expect(restored.cards.size).toBe(0)
    expect(restored.seen.size).toBe(0)
  })
})