/**
 * 本文件用途：PET-18 动作 2 —— `stores/pet.ts` **已导出**纯函数的行为钉桩（stage 1）。
 * 依据契约：
 *   - doc/电子规划/p4/cards/PET-18-TESTBASE.md §3 动作 2 的五行断言表（逐行对应用例名）
 *   - doc/电子规划/p4/cards/PET-14-EMOTION.md 动作 4 / 5 / 6（被钉住的原始行为来源）
 * 主要责任：
 *   1. 情绪标签白名单恒为 6 个（不可扩）；
 *   2. 6 档情绪映射到 6 个互不相同的 `emo_*` 浮窗状态；
 *   3. 非法 emotion 一律回落 `neutral` 且不抛异常；
 *   4. 忙态判定 = speaking > listening > thinking > 情绪 > idle；
 *   5. 前端兜底分类器六档各有样本，且空串/纯空格/无关键词回落 `neutral`。
 * 说明：
 *   - **零 DOM、零 Tauri、零网络**：只 import 模块导出的纯函数，不 `createPinia()`、不实例化 store，
 *     因此 `environment: 'node'` 足够（卡 §0.5：一旦挂载组件就要吃插件链，属 stage 2 风险区）；
 *   - 词表**内容**的一致性不在本文件测（那是 emotion-wordlist-parity.spec.ts 的职责），
 *     本文件只测「函数拿到什么结果」，两者互补：改词表由 parity 报警，改判定顺序/回落由本文件报警。
 */
import { describe, expect, it } from 'vitest'
import {
  EMOTION_LABELS,
  EMOTION_PET_STATE,
  classify_emotion_local,
  is_interruptible,
  to_emotion
} from '@/stores/pet'
import type { PetEmotion, PetState } from '@/components/pet/types'

/** 动作 5 的忙态清单（与 pet.ts:55 的 BUSY_STATES 同一口径；BUSY_STATES 本身未导出，故在此显式写死） */
const BUSY_STATES: PetState[] = ['speak', 'listen', 'think', 'hide']

/** 可打断态：idle、任意情绪态、以及业务态 success/scan/dodge —— 卡表格给的三个样本 + 全情绪态 */
const INTERRUPTIBLE_STATES: PetState[] = ['idle', 'emo_happy', 'success']

describe('PET-18 动作 2-1 · EMOTION_LABELS 白名单（2026-12-16 用户裁决扩到 11 档）', () => {
  it('恰好 11 项', () => {
    expect(EMOTION_LABELS).toHaveLength(11)
  })

  it('顺序无关地等于 11 个约定标签', () => {
    expect([...EMOTION_LABELS].sort()).toEqual(
      [
        'neutral', 'happy', 'excited', 'sad', 'worried', 'shy',
        'surprised', 'angry', 'confused', 'sleepy', 'proud'
      ].sort()
    )
  })

  it('无重复项（扩标签时先撞这条）', () => {
    expect(new Set(EMOTION_LABELS).size).toBe(EMOTION_LABELS.length)
  })
})

describe('PET-18 动作 2-2 · EMOTION_PET_STATE 各档互不相同', () => {
  it('每个标签都映射到 emo_<tag>', () => {
    for (const tag of EMOTION_LABELS) {
      expect(EMOTION_PET_STATE[tag]).toBe(`emo_${tag}`)
    }
  })

  it('所有映射值互不相同（「多档不是同一个表情」的最低机械保证）', () => {
    const values = EMOTION_LABELS.map((tag) => EMOTION_PET_STATE[tag])
    expect(new Set(values).size).toBe(EMOTION_LABELS.length)
  })

  it('映射的定义域恰好覆盖全部标签（漏一档时这条先红）', () => {
    expect(Object.keys(EMOTION_PET_STATE).sort()).toEqual([...EMOTION_LABELS].sort())
  })

  it('每个人格态都允许被下一次情绪打断', () => {
    for (const tag of EMOTION_LABELS) {
      expect(is_interruptible(EMOTION_PET_STATE[tag])).toBe(true)
    }
  })
})

describe('PET-18 动作 2-3 · to_emotion 非法取值回落 neutral 且不抛异常', () => {
  const INVALID: unknown[] = ['joy', '', null, 123, 'HAPPY', 'neutral ', {}, [], 'emo_happy']
  const INVALID_NAMES = ['字符串 joy', '空串', 'null', '数字 123', '大写 HAPPY', '带尾空格 neutral_',
    '空对象', '空数组', '状态名 emo_happy']
  it.each(INVALID_NAMES.map((n, i) => [n, INVALID[i]] as [string, unknown]))(
    '%s → neutral',
    (_name, value) => {
      expect(() => to_emotion(value)).not.toThrow()
      expect(to_emotion(value)).toBe('neutral')
    }
  )

  it.each(EMOTION_LABELS.map((v) => [v] as [PetEmotion]))('%s 原样返回', (value) => {
    expect(to_emotion(value)).toBe(value)
  })
})

describe('PET-18 动作 2-4 · is_interruptible 优先级 speaking > listening > thinking > 情绪 > idle', () => {
  it.each(BUSY_STATES.map((v) => [v] as [PetState]))('%s 为 false（忙态不可打断）', (state) => {
    expect(is_interruptible(state)).toBe(false)
  })

  it.each(INTERRUPTIBLE_STATES.map((v) => [v] as [PetState]))('%s 为 true（可打断）', (state) => {
    expect(is_interruptible(state)).toBe(true)
  })

  it('hide 也算忙态：浮窗已淡出卸载，闲聊回复不该把它叫醒（动作 6）', () => {
    expect(is_interruptible('hide')).toBe(false)
  })
})

describe('PET-18 动作 2-5 · classify_emotion_local 六档可用且回落安全', () => {
  /** 每档 ≥2 条样本；期望值取自后端 emotion.py 的优先级链 worried > sad > shy > excited > happy > neutral */
  const SAMPLES: Array<[string, PetEmotion]> = [
    // worried（最先命中）
    ['出错了，我看看', 'worried'],
    ['这怎么办啊', 'worried'],
    // sad：含「对不起」但无 worried 词
    ['难过了', 'sad'],
    ['对不起，我搞砸了', 'sad'],
    // shy：客套语气，不含 worried/sad 词
    ['害羞什么呀', 'shy'],
    ['过奖了', 'shy'],
    // excited：惊喜词 / 感叹号密集 / 叠词三条路径
    ['哇', 'excited'],
    ['哈哈哈', 'excited'],
    ['太好了！！', 'excited'],
    // happy
    ['谢谢', 'happy'],
    ['这个方案真棒', 'happy'],
    // neutral：无关键词
    ['这是一段普通的说明文字', 'neutral'],
    ['资料我下午发你', 'neutral']
  ]

  it.each(SAMPLES)('「%s」→ %s', (text, expected) => {
    expect(classify_emotion_local(text)).toBe(expected)
  })

  it('词袋可产出的 6 档各有 ≥2 条样本（新档不走词袋，见下一条）', () => {
    const RULE_LABELS: PetEmotion[] = ['neutral', 'happy', 'excited', 'sad', 'worried', 'shy']
    const counts = new Map<PetEmotion, number>()
    for (const [, label] of SAMPLES) counts.set(label, (counts.get(label) ?? 0) + 1)
    for (const label of RULE_LABELS) {
      expect(counts.get(label) ?? 0, `档位 ${label} 的样本数`).toBeGreaterThanOrEqual(2)
    }
  })

  it('新增 5 档只由显式表情通道触发，闲聊词袋永不产出', () => {
    const NEW_LABELS: PetEmotion[] = ['surprised', 'angry', 'confused', 'sleepy', 'proud']
    const outputs = SAMPLES.map(([text]) => classify_emotion_local(text))
    for (const label of NEW_LABELS) {
      expect(outputs, `词袋不应产出 ${label}`).not.toContain(label)
    }
  })

  it.each([['空串', ''], ['纯空格', '   '], ['制表与换行', ' \t\r\n ']] as Array<[string, string]>)(
    '%s → neutral（不抛异常）',
    (_label, text) => {
      expect(() => classify_emotion_local(text)).not.toThrow()
      expect(classify_emotion_local(text)).toBe('neutral')
    }
  )

  it('大小写不敏感：THANKS 命中 happy（与后端 lowered = text.lower() 同口径）', () => {
    expect(classify_emotion_local('THANKS')).toBe('happy')
  })

  it('worried 优先于 sad：「对不起，出错了」判 worried（对应 emotion.py 排序理由）', () => {
    expect(classify_emotion_local('对不起，出错了')).toBe('worried')
  })

  it('excited 优先于 happy：「谢谢！太棒了！」判 excited（感叹号密集是更强信号）', () => {
    expect(classify_emotion_local('谢谢！太棒了！')).toBe('excited')
  })
})
