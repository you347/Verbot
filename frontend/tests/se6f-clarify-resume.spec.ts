/**
 * 本文件用途：SE-6F clarify 纯函数单测（零 IO、不挂载组件、不 import .vue）。
 * 依据：SE-6F 卡动作 2（normalizeOther / payload / resumeToken 幂等）+ 动作 3（clarify reducer）；
 *       contracts/ws/events.md §5.3（metadata.clarify 冻结字段）+ java-api.yaml /tasks/{id}/clarify。
 * 覆盖：空输入 / 可映射→slotPatch / 不可映射→newIntents / 多意图拆分 / 去重 / 不变量（禁静默丢弃）、
 *       parse（questions≤3、allowOther 恒 true、缺 cardId|resumeToken→null）、payload snake_case、
 *       mapClarifyResult、formatAssumptionNote、visibleQuestions（V-2）、同 token 去重（V-6）、
 *       reducer APPLY/RESOLVE/SUPERSEDE/EXPIRE 与终态不回退。
 * 说明：真后端 E2E（V-1/2/6 权威部分）由主控 G3 跑，本文件只钉纯逻辑真值。
 */
import { describe, expect, it } from 'vitest'
import {
  MAX_CLARIFY_QUESTIONS,
  buildClarifyPayload,
  createResumeGuard,
  dedupeStrings,
  formatAssumptionNote,
  mapClarifyResult,
  normalizeOther,
  parseClarifyMetadata,
  visibleQuestions,
  type ClarifyQuestion
} from '@/utils/clarifyResume'
import {
  activeClarifyEntry,
  allNewIntents,
  emptyClarifyState,
  questionsFor,
  reduceClarify
} from '@/stores/clarify'

const QUESTIONS: ClarifyQuestion[] = [
  {
    slot: 'tone',
    question: '回复语气？',
    options: [
      { label: '简洁', value: 'concise' },
      { label: '详细', value: 'detailed' }
    ],
    allowOther: true,
    defaultIfSkipped: 'concise'
  },
  {
    slot: 'workspace',
    question: '工作区路径？',
    options: [],
    allowOther: true,
    defaultIfSkipped: 'D:\\default'
  }
]

function rawMetadata(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    cardId: 'card-1',
    round: 2,
    slots: ['tone', 'workspace'],
    questions: [
      { slot: 'tone', question: '回复语气？', options: ['简洁', '详细'], allowOther: true, defaultIfSkipped: '简洁' },
      { slot: 'workspace', question: '工作区？', options: [], allowOther: true, defaultIfSkipped: null }
    ],
    resumeToken: 'rt-1',
    allowOther: true,
    defaultIfSkipped: { tone: '简洁' },
    status: 'awaiting_input',
    ...overrides
  }
}

function apply(metadata: unknown, taskId: number | null = 42) {
  return reduceClarify(emptyClarifyState(), { type: 'APPLY', metadata, taskId })
}

describe('normalizeOther（禁静默丢弃：非空输入必落 slotPatch 或 newIntents）', () => {
  it('空 / 纯空白 → 两者都空', () => {
    expect(normalizeOther('', { questions: QUESTIONS })).toEqual({ slotPatch: {}, newIntents: [] })
    expect(normalizeOther('   \n\t ', { questions: QUESTIONS })).toEqual({
      slotPatch: {},
      newIntents: []
    })
    expect(normalizeOther(null)).toEqual({ slotPatch: {}, newIntents: [] })
  })

  it('可映射：命中选项 label / value → slotPatch（值为 option.value）', () => {
    expect(normalizeOther('简洁', { questions: QUESTIONS }).slotPatch).toEqual({ tone: 'concise' })
    expect(normalizeOther('detailed', { questions: QUESTIONS }).slotPatch).toEqual({
      tone: 'detailed'
    })
    expect(normalizeOther('简洁', { questions: QUESTIONS }).newIntents).toEqual([])
  })

  it('不可映射：自由文本 → newIntents（不静默丢弃）', () => {
    const result = normalizeOther('帮我加一个导出功能', { questions: QUESTIONS })
    expect(result.slotPatch).toEqual({})
    expect(result.newIntents).toEqual(['帮我加一个导出功能'])
  })

  it('多意图拆分：换行 / 分号各成一条 newIntent（保序）', () => {
    const result = normalizeOther('帮我加导出；顺便把标题改成周报\n再来一个图表', {
      questions: QUESTIONS
    })
    expect(result.newIntents).toEqual(['帮我加导出', '顺便把标题改成周报', '再来一个图表'])
  })

  it('混合：可映射段进 slotPatch，不可映射段进 newIntents', () => {
    const result = normalizeOther('简洁\n帮我加导出', { questions: QUESTIONS })
    expect(result.slotPatch).toEqual({ tone: 'concise' })
    expect(result.newIntents).toEqual(['帮我加导出'])
  })

  it('显式补槽：slot：value / slot=value（含别名）', () => {
    expect(
      normalizeOther('workspace：D:\\proj', { questions: QUESTIONS }).slotPatch
    ).toEqual({ workspace: 'D:\\proj' })
    expect(
      normalizeOther('tone=轻松', { questions: QUESTIONS, aliases: { tone: ['语气'] } }).slotPatch
    ).toEqual({ tone: '轻松' })
    expect(
      normalizeOther('语气：轻松', { questions: QUESTIONS, aliases: { tone: ['语气'] } }).slotPatch
    ).toEqual({ tone: '轻松' })
  })

  it('未知前缀 / 同槽重复：整段进 newIntents（内容不丢）', () => {
    const unknown = normalizeOther('foo：bar', { questions: QUESTIONS })
    expect(unknown.slotPatch).toEqual({})
    expect(unknown.newIntents).toEqual(['foo：bar'])
    const duplicated = normalizeOther('简洁；详细', { questions: QUESTIONS })
    expect(duplicated.slotPatch).toEqual({ tone: 'concise' })
    expect(duplicated.newIntents).toEqual(['详细'])
  })

  it('newIntents 去重保序', () => {
    const result = normalizeOther('加导出\n加导出\n加图表', { questions: QUESTIONS })
    expect(result.slotPatch).toEqual({})
    expect(result.newIntents).toEqual(['加导出', '加图表'])
  })

  it('不变量：任意非空其他输入，映射总数 > 0（slotPatch 或 newIntents 至少一项）', () => {
    const samples = ['x', '简洁', '?', '随便什么', 'a；b\nc', 'workspace：/tmp']
    for (const sample of samples) {
      const { slotPatch, newIntents } = normalizeOther(sample, { questions: QUESTIONS })
      expect(Object.keys(slotPatch).length + newIntents.length).toBeGreaterThan(0)
    }
  })
})

describe('parseClarifyMetadata（metadata.clarify 冻结字段）', () => {
  it('V-1：缺 cardId / resumeToken / 非对象 → null（不渲染澄清卡）', () => {
    expect(parseClarifyMetadata(undefined)).toBeNull()
    expect(parseClarifyMetadata(null)).toBeNull()
    expect(parseClarifyMetadata('clarify')).toBeNull()
    expect(parseClarifyMetadata({ ...rawMetadata(), cardId: '' })).toBeNull()
    expect(parseClarifyMetadata({ ...rawMetadata(), resumeToken: '   ' })).toBeNull()
  })

  it('V-3：questions 截断 ≤3，questions.allowOther 与 metadata.allowOther 恒 true', () => {
    const many = Array.from({ length: 5 }, (_, i) => ({
      slot: `s${i}`,
      question: `问 ${i}`,
      options: ['A', 'B'],
      allowOther: false,
      defaultIfSkipped: null
    }))
    const parsed = parseClarifyMetadata(rawMetadata({ questions: many, allowOther: false }))
    expect(parsed).not.toBeNull()
    expect(MAX_CLARIFY_QUESTIONS).toBe(3)
    expect(parsed?.questions).toHaveLength(3)
    expect(parsed?.questions.every((q) => q.allowOther === true)).toBe(true)
    expect(parsed?.allowOther).toBe(true)
    expect(parsed?.questions[0]?.options.map((o) => o.value)).toEqual(['A', 'B'])
  })

  it('status 四态原样、未知回落 awaiting_input；assumptionNote 保留', () => {
    expect(parseClarifyMetadata(rawMetadata())?.status).toBe('awaiting_input')
    expect(parseClarifyMetadata(rawMetadata({ status: 'resolved' }))?.status).toBe('resolved')
    expect(parseClarifyMetadata(rawMetadata({ status: 'weird' }))?.status).toBe('awaiting_input')
    expect(
      parseClarifyMetadata(rawMetadata({ status: 'resolved', assumptionNote: '按默认语气' }))
        ?.assumptionNote
    ).toBe('按默认语气')
  })

  it('slots 从 slots[] + questions[].slot 合并去重；round 归一', () => {
    const parsed = parseClarifyMetadata(
      rawMetadata({ slots: ['tone', 'tone'], round: 3.9, questions: [
        { slot: 'tone', question: 'q1', options: [] },
        { slot: 'extra', question: 'q2', options: [] }
      ] })
    )
    expect(parsed?.slots).toEqual(['tone', 'extra'])
    expect(parsed?.round).toBe(3)
  })

  it('兼容 snake_case 兜底（card_id / resume_token）', () => {
    const parsed = parseClarifyMetadata({
      card_id: 'card-s',
      resume_token: 'rt-s',
      questions: []
    })
    expect(parsed?.cardId).toBe('card-s')
    expect(parsed?.resumeToken).toBe('rt-s')
  })
})

describe('buildClarifyPayload（camelCase → wire snake_case）', () => {
  it('resume_token 必填：空 token 抛错', () => {
    expect(() => buildClarifyPayload({ resumeToken: '  ' })).toThrow(/resumeToken/)
  })

  it('最小 payload：resume_token + skip=false；空字段省略', () => {
    expect(buildClarifyPayload({ resumeToken: 'rt-1' })).toEqual({
      resume_token: 'rt-1',
      skip: false
    })
    expect(
      buildClarifyPayload({ resumeToken: 'rt-1', slotPatch: {}, otherText: '   ' })
    ).toEqual({ resume_token: 'rt-1', skip: false })
  })

  it('slot_patch / other_text 非空才带；other_text 去首尾空白；skip=true 语义', () => {
    expect(
      buildClarifyPayload({
        resumeToken: 'rt-1',
        slotPatch: { tone: 'concise', drop: undefined },
        otherText: '  帮我加导出  ',
        skip: false
      })
    ).toEqual({
      resume_token: 'rt-1',
      slot_patch: { tone: 'concise' },
      other_text: '帮我加导出',
      skip: false
    })
    expect(buildClarifyPayload({ resumeToken: 'rt-2', skip: true })).toEqual({
      resume_token: 'rt-2',
      skip: true
    })
  })

  it('wire 字段一律 snake_case（不泄漏 camelCase）', () => {
    const payload = buildClarifyPayload({
      resumeToken: 'rt-1',
      slotPatch: { tone: 'concise' },
      otherText: '补充'
    })
    expect(Object.keys(payload).sort()).toEqual([
      'other_text',
      'resume_token',
      'skip',
      'slot_patch'
    ])
    expect('resumeToken' in payload).toBe(false)
    expect('slotPatch' in payload).toBe(false)
    expect('otherText' in payload).toBe(false)
  })
})

describe('mapClarifyResult（wire → 客户端；newIntents 去重）', () => {
  it('snake_case → camelCase；ok 缺失按 false', () => {
    expect(mapClarifyResult({ ok: true, card_version: 3, new_intents: ['a', 'a', 'b', ''] })).toEqual({
      ok: true,
      cardVersion: 3,
      newIntents: ['a', 'b']
    })
    expect(mapClarifyResult(null)).toEqual({ ok: false, cardVersion: null, newIntents: [] })
  })
})

describe('formatAssumptionNote（V-7：跳过 → 默认 + assumptionNote）', () => {
  it('有 note 优先；无 note 用 defaultIfSkipped 渲染；空 → 空串（不造文本）', () => {
    expect(formatAssumptionNote('按默认语气', null)).toBe('已按默认假设：按默认语气')
    expect(formatAssumptionNote('', { tone: '简洁' })).toBe('已按默认假设：tone=简洁')
    expect(formatAssumptionNote(null, { tone: '简洁', workspace: 'D:\\w' })).toBe(
      '已按默认假设：tone=简洁，workspace=D:\\w'
    )
    expect(formatAssumptionNote(null, {})).toBe('')
    expect(formatAssumptionNote('   ', null)).toBe('')
    // 幂等：不重复加前缀（提交跳过本地生成后回读同一 entry 的场景）
    expect(formatAssumptionNote('已按默认假设：tone=简洁', null)).toBe('已按默认假设：tone=简洁')
  })
})

describe('visibleQuestions（V-2：同 slot 已 resolved 不再追问）', () => {
  it('过滤已 resolved 槽位（大小写不敏感），保留其余', () => {
    expect(visibleQuestions(QUESTIONS, ['tone']).map((q) => q.slot)).toEqual(['workspace'])
    expect(visibleQuestions(QUESTIONS, ['TONE']).map((q) => q.slot)).toEqual(['workspace'])
    expect(visibleQuestions(QUESTIONS, [])).toHaveLength(2)
  })
})

describe('createResumeGuard（V-6：同 token 客户端去重）', () => {
  it('同 token 重复 begin 只放行一次；成功后永久锁；失败可重试', () => {
    const guard = createResumeGuard()
    expect(guard.begin('rt-1')).toBe(true)
    expect(guard.begin('rt-1')).toBe(false)
    expect(guard.begin('rt-2')).toBe(true)
    guard.fail('rt-1')
    expect(guard.begin('rt-1')).toBe(true)
    guard.succeed('rt-1')
    expect(guard.isDone('rt-1')).toBe(true)
    expect(guard.begin('rt-1')).toBe(false)
  })

  it('空 token 一律拒绝', () => {
    const guard = createResumeGuard()
    expect(guard.begin('')).toBe(false)
    expect(guard.begin('   ')).toBe(false)
  })
})

describe('clarify reducer（APPLY / RESOLVE / SUPERSEDE / EXPIRE）', () => {
  it('状态只有 by_card_id（没有 messages 真源）', () => {
    const state = emptyClarifyState()
    expect(Object.keys(state)).toEqual(['by_card_id'])
    expect('messages' in state).toBe(false)
  })

  it('APPLY 入态：status/awaiting_input、taskId、questions、resumeToken；缺 metadata 丢弃', () => {
    const state = apply(rawMetadata())
    const entry = state.by_card_id.get('card-1')
    expect(entry?.status).toBe('awaiting_input')
    expect(entry?.taskId).toBe(42)
    expect(entry?.questions).toHaveLength(2)
    expect(entry?.resumeToken).toBe('rt-1')
    expect(apply(null).by_card_id.size).toBe(0) // 非法 metadata 不产生 entry
    expect(apply(undefined).by_card_id.size).toBe(0)
  })

  it('RESOLVE：status=resolved、newIntents 合并去重、assumptionNote 保留、槽位全部 resolved', () => {
    let state = apply(rawMetadata())
    state = reduceClarify(state, {
      type: 'RESOLVE',
      cardId: 'card-1',
      result: { newIntents: ['加导出', '加导出', '加图表'], assumptionNote: '已按默认语气' }
    })
    const entry = state.by_card_id.get('card-1')
    expect(entry?.status).toBe('resolved')
    expect(entry?.newIntents).toEqual(['加导出', '加图表'])
    expect(entry?.assumptionNote).toBe('已按默认语气')
    expect(entry?.resolvedSlots).toEqual(['tone', 'workspace'])
    expect(questionsFor(state, 'card-1')).toEqual([])
  })

  it('V-2：同 slot 已 resolved 后，新一轮 metadata 不再渲染该问', () => {
    let state = apply(rawMetadata())
    state = reduceClarify(state, { type: 'RESOLVE', cardId: 'card-1' })
    state = reduceClarify(state, {
      type: 'APPLY',
      metadata: rawMetadata({ resumeToken: 'rt-2' }),
      taskId: 42
    })
    expect(state.by_card_id.get('card-1')?.status).toBe('awaiting_input')
    expect(questionsFor(state, 'card-1')).toEqual([])
  })

  it('V-8：SUPERSEDE / EXPIRE 灰禁保留 —— 状态变、问题内容不删', () => {
    const base = apply(rawMetadata())
    const superseded = reduceClarify(base, { type: 'SUPERSEDE', cardId: 'card-1' })
    expect(superseded.by_card_id.get('card-1')?.status).toBe('superseded')
    expect(superseded.by_card_id.get('card-1')?.questions).toHaveLength(2)
    // 内容保留可展开：作废不把槽位当成「已确认」，问题仍在渲染集合里（V-8）
    expect(questionsFor(superseded, 'card-1')).toHaveLength(2)
    const expired = reduceClarify(base, { type: 'EXPIRE', cardId: 'card-1' })
    expect(expired.by_card_id.get('card-1')?.status).toBe('expired')
    expect(expired.by_card_id.get('card-1')?.questions).toHaveLength(2)
    expect(questionsFor(expired, 'card-1')).toHaveLength(2)
  })

  it('终态不回退：superseded 后迟到的 awaiting_input 不覆盖（仅补 assumptionNote）', () => {
    let state = apply(rawMetadata())
    state = reduceClarify(state, { type: 'SUPERSEDE', cardId: 'card-1' })
    const late = reduceClarify(state, {
      type: 'APPLY',
      metadata: rawMetadata({ status: 'awaiting_input' }),
      taskId: 42
    })
    expect(late).toBe(state)
    const with_note = reduceClarify(state, {
      type: 'APPLY',
      metadata: rawMetadata({ status: 'awaiting_input', assumptionNote: '迟到说明' }),
      taskId: 42
    })
    expect(with_note.by_card_id.get('card-1')?.status).toBe('superseded')
    expect(with_note.by_card_id.get('card-1')?.assumptionNote).toBe('迟到说明')
  })

  it('历史 metadata 直接 resolved（刷新回放）→ questionsFor 为空', () => {
    const state = apply(rawMetadata({ status: 'resolved', assumptionNote: '按默认' }))
    expect(state.by_card_id.get('card-1')?.status).toBe('resolved')
    expect(questionsFor(state, 'card-1')).toEqual([])
  })

  it('历史 metadata 直接 superseded/expired（刷新回放）→ 问题内容仍保留可展开', () => {
    const superseded = apply(rawMetadata({ status: 'superseded' }))
    expect(superseded.by_card_id.get('card-1')?.status).toBe('superseded')
    expect(questionsFor(superseded, 'card-1')).toHaveLength(2)
    const expired = apply(rawMetadata({ status: 'expired' }))
    expect(expired.by_card_id.get('card-1')?.status).toBe('expired')
    expect(questionsFor(expired, 'card-1')).toHaveLength(2)
  })

  it('RESOLVE/SUPERSEDE 未知卡 → 引用不变；activeClarify 取第一张 awaiting', () => {
    const state = apply(rawMetadata())
    expect(reduceClarify(state, { type: 'RESOLVE', cardId: 'nope' })).toBe(state)
    expect(reduceClarify(state, { type: 'SUPERSEDE', cardId: 'nope' })).toBe(state)
    expect(activeClarifyEntry(state)?.cardId).toBe('card-1')
    expect(activeClarifyEntry(emptyClarifyState())).toBeNull()
  })

  it('allNewIntents 跨卡去重保序', () => {
    let state = apply(rawMetadata())
    state = reduceClarify(state, {
      type: 'RESOLVE',
      cardId: 'card-1',
      result: { newIntents: ['加导出', '加图表'] }
    })
    state = reduceClarify(state, {
      type: 'APPLY',
      metadata: rawMetadata({ cardId: 'card-2', resumeToken: 'rt-2' }),
      taskId: 43
    })
    state = reduceClarify(state, {
      type: 'RESOLVE',
      cardId: 'card-2',
      result: { newIntents: ['加图表', '加日志'] }
    })
    expect(allNewIntents(state)).toEqual(['加导出', '加图表', '加日志'])
  })

  it('dedupeStrings 丢弃空串并保序', () => {
    expect(dedupeStrings(['b', '', 'a', 'b', '  ', 'a'])).toEqual(['b', 'a'])
  })
})