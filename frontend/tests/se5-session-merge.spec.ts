/**
 * 本文件用途：SE-5 会话级快照兜底归并纯函数单测（零 IO、不挂载组件）。
 * 依据：用户外科手术卡动作②（无 /sessions/{id}/snapshot 端点时按 task 扇出归并）+ 交付要求「归并纯函数单测」。
 * 背景（真壳取证）：session 3bf293d1 有 11 个任务但 conversation 表 total=0（全部 cancelled/error，
 *   steps=0、result_len=0），后端 /sessions/{id}/messages 返回 items=[]。每轮唯一真实内容是 task.input_text。
 * 覆盖：mergeRoundInstructions（缺 user 行才合成 / 不重复 / 升序 / 负 id / 不改动入参 / 空内容跳过）
 *       + compareMessageTime（created_at → task_id → id 三级 tie-break）。
 * 说明：扇出 getTask 的 IO 与真壳 u===c===r===11 由主控 G2 跑，本文件只钉纯逻辑。
 */
import { describe, expect, it } from 'vitest'
import {
  compareMessageTime,
  mergeRoundInstructions,
  reconcile_echoed_user_messages,
  type RoundInstruction
} from '@/stores/session'
import type { ConversationMessage } from '@/api/task'

function msg(
  id: number,
  task_id: number,
  role: string,
  created_at: string,
  content = 'x'
): ConversationMessage {
  return { id, task_id, session_id: 's-1', role, content, created_at }
}

function ins(task_id: number, content: string, created_at: string): RoundInstruction {
  return { task_id, content, created_at, session_id: 's-1' }
}

describe('reconcile_echoed_user_messages：实时回显 vs 持久化 user 行去重', () => {
  it('同一 task 同文：持久化行保留，id=0 回显丢弃', () => {
    const persisted = msg(81, 900, 'user', '2026-11-23T23:29:43', '创建智能体.txt')
    const echo: ConversationMessage = {
      ...msg(0, 900, 'user', '2026-11-23T23:29:44', '创建智能体.txt')
    }
    const out = reconcile_echoed_user_messages([persisted, echo])
    expect(out).toHaveLength(1)
    expect(out[0].id).toBe(81)
  })

  it('steered 插话同文不丢（有意的连续/重复消息）', () => {
    const persisted = msg(81, 900, 'user', '2026-11-23T23:29:43', '同文')
    const steered: ConversationMessage = {
      ...msg(0, 900, 'user', '2026-11-23T23:29:44', '同文'),
      metadata: { steered: true }
    }
    const out = reconcile_echoed_user_messages([persisted, steered])
    expect(out).toHaveLength(2)
  })

  it('不同 task 的同文互不影响', () => {
    const a = msg(81, 900, 'user', '2026-11-23T23:29:43', '同文')
    const b = msg(0, 901, 'user', '2026-11-23T23:30:00', '同文')
    const out = reconcile_echoed_user_messages([a, b])
    expect(out).toHaveLength(2)
  })

  it('assistant 回显不参与该去重', () => {
    const user = msg(81, 900, 'user', '2026-11-23T23:29:43', 'x')
    const assistant = msg(0, 900, 'assistant', '2026-11-23T23:29:44', 'x')
    const out = reconcile_echoed_user_messages([user, assistant])
    expect(out).toHaveLength(2)
  })

  it('没有持久化行时，同一 task 同文的多条 id=0 回显只留一条', () => {
    const echo1 = msg(0, 901, 'user', '2026-11-23T23:30:00', '同文')
    const echo2 = msg(0, 901, 'user', '2026-11-23T23:30:01', '同文')
    const out = reconcile_echoed_user_messages([echo1, echo2])
    expect(out).toHaveLength(1)
    expect(out[0].created_at).toBe('2026-11-23T23:30:00')
  })
})

describe('mergeRoundInstructions：缺用户消息的轮次用 input_text 兜底', () => {
  it('真实消息为空 + 11 轮指令 → 11 条合成 user 气泡（u===轮次数）', () => {
    const instructions: RoundInstruction[] = []
    for (let i = 1; i <= 11; i++) {
      instructions.push(ins(i, `第${i}问`, `2026-11-${String(i).padStart(2, '0')}T10:00:00`))
    }
    const merged = mergeRoundInstructions([], instructions)
    expect(merged).toHaveLength(11)
    expect(merged.every((m) => m.role === 'user')).toBe(true)
    expect(merged.map((m) => m.task_id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11])
    expect(merged.map((m) => m.id)).toEqual([-1, -2, -3, -4, -5, -6, -7, -8, -9, -10, -11])
    expect(merged.every((m) => m.metadata?.synthetic_instruction === true)).toBe(true)
  })

  it('真实已有该 task 的 user 行 → 不再合成（避免与后端落库指令重复）', () => {
    const real = [msg(101, 7, 'user', '2026-11-07T10:00:00', '真实指令')]
    const merged = mergeRoundInstructions(real, [ins(7, '兜底指令', '2026-11-07T10:00:00')])
    expect(merged).toHaveLength(1)
    expect(merged[0].id).toBe(101)
    expect(merged[0].content).toBe('真实指令')
  })

  it('指令乱序传入 → 按 created_at 升序归并', () => {
    const merged = mergeRoundInstructions(
      [],
      [ins(3, 'c', '2026-11-03T10:00:00'), ins(1, 'a', '2026-11-01T10:00:00'), ins(2, 'b', '2026-11-02T10:00:00')]
    )
    expect(merged.map((m) => m.task_id)).toEqual([1, 2, 3])
  })

  it('同轮：合成 user（负 id）排在真实 assistant（正 id）之前', () => {
    const real = [msg(201, 5, 'assistant', '2026-11-05T10:00:05', '回答')]
    const merged = mergeRoundInstructions(real, [ins(5, '提问', '2026-11-05T10:00:00')])
    expect(merged.map((m) => m.role)).toEqual(['user', 'assistant'])
    expect(merged.map((m) => m.id)).toEqual([-5, 201])
  })

  it('真实 assistant 与合成 user 同刻 → tie-break 让 user 先（负 id < 正 id）', () => {
    const real = [msg(201, 5, 'assistant', '2026-11-05T10:00:00', '回答')]
    const merged = mergeRoundInstructions(real, [ins(5, '提问', '2026-11-05T10:00:00')])
    expect(merged.map((m) => m.role)).toEqual(['user', 'assistant'])
  })

  it('空内容指令跳过；不改动入参数组', () => {
    const real: ConversationMessage[] = [msg(1, 1, 'assistant', 't1')]
    const instructions: RoundInstruction[] = [ins(2, '', 't2'), ins(4, '有效', 't4')]
    const real_snapshot = JSON.stringify(real)
    const ins_snapshot = JSON.stringify(instructions)
    const merged = mergeRoundInstructions(real, instructions)
    expect(merged.some((m) => m.task_id === 2)).toBe(false)
    expect(merged.some((m) => m.task_id === 4)).toBe(true)
    expect(JSON.stringify(real)).toBe(real_snapshot)
    expect(JSON.stringify(instructions)).toBe(ins_snapshot)
  })

  it('同一 task 的多条指令只合成一次（have_user 去重）', () => {
    const merged = mergeRoundInstructions([], [ins(9, 'a', 't1'), ins(9, 'b', 't2')])
    expect(merged.filter((m) => m.task_id === 9)).toHaveLength(1)
    expect(merged[0].content).toBe('a')
  })

  it('无指令 → 保持传入数组顺序（不按 createdAt 重排、不伪造气泡）', () => {
    const real = [msg(2, 2, 'user', 't2'), msg(1, 1, 'user', 't1')]
    const merged = mergeRoundInstructions(real, [])
    expect(merged.map((m) => m.id)).toEqual([2, 1])
    expect(merged).not.toBe(real)
  })
})

describe('compareMessageTime：created_at → task_id → id 三级升序', () => {
  it('created_at 优先', () => {
    expect(compareMessageTime(msg(1, 9, 'user', 't1'), msg(2, 1, 'user', 't2'))).toBeLessThan(0)
  })
  it('同刻按 task_id（轮次）升序', () => {
    expect(compareMessageTime(msg(-1, 1, 'user', 't'), msg(-2, 2, 'user', 't'))).toBeLessThan(0)
  })
  it('同刻同轮按 id 升序（合成负 id 在真实正 id 前）', () => {
    expect(compareMessageTime(msg(-5, 5, 'user', 't'), msg(201, 5, 'assistant', 't'))).toBeLessThan(0)
  })
  it('同轮首条 user 即使回显时间更晚也排在 assistant 前', () => {
    expect(
      compareMessageTime(
        msg(0, 5, 'user', '2026-11-23T23:30:10'),
        msg(201, 5, 'assistant', '2026-11-23T23:30:01')
      )
    ).toBeLessThan(0)
  })
  it('steered 插话不享受首条 user 的强制前置，仍按时间排序', () => {
    const steered: ConversationMessage = {
      ...msg(0, 5, 'user', '2026-11-23T23:30:10'),
      metadata: { steered: true }
    }
    expect(
      compareMessageTime(steered, msg(201, 5, 'assistant', '2026-11-23T23:30:01'))
    ).toBeGreaterThan(0)
  })
})