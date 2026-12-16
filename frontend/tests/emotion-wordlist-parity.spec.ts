/**
 * 本文件用途：PET-18 动作 3 —— 前后端**两套情绪词表**的机械一致性比对（stage 1 的核心价值）。
 * 依据契约：
 *   - doc/电子规划/p4/cards/PET-18-TESTBASE.md §3 动作 3
 *   - doc/电子规划/p4/report/PET-14-报告.md §4.2（该条「手工字面移植、无测试钉住」的原始欠账）
 * 主要责任：
 *   1. 用 `node:fs` 读**两个源文件文本**（后端 emotion.py / 前端 pet.ts），各自解析 5 组词表字面量；
 *   2. 逐档断言两侧集合相等（差集两个方向都为空）；
 *   3. 断言优先级链、感叹号阈值、感叹号字符集、叠词阈值与正则、叠词排除字符集、缺省标签一致；
 *   4. 解析不出 5×2 组**必须报错**，不许静默跳过（静默跳过等于这条测试不存在）。
 *
 * ⚠️ 本测试依赖两侧源码的**书写形状**，这是设计意图不是缺陷（卡 §3 动作 3「风险与边界」）：
 *   谁把词表改成从 JSON 读、把 tuple 写成 dict、把 const 数组换成函数返回值，
 *   本文件会**红**并报出「没找到 X 形状的字面量」——那是提醒同步修改本测试，不要当 flaky 删掉。
 *   解析器是「显式失败」实现：每处形状假设都由一个具名 helper 抛出带原文位置信息的错误，
 *   用例名里带着解析到的条数（`--reporter=verbose` 可直接核对 5×2 组各自的条数）。
 *
 * 本文件**不**测的东西（诚实边界，详见 PET-18 报告未闭合项）：
 *   - 不执行 Python：只比字面量，不跑 `classify_emotion` 与 `classify_emotion_local` 的同输入对照；
 *   - 不钉组内顺序：命中用 `some()` / `any()`，同一档内换序不改变结果，钉了只会造成假红；
 *   - Python `str.lower()` 与 JS `String.prototype.toLowerCase()` 在个别 Unicode 上不等价（TODO 见下）。
 *
 * TODO（无法静态比的部分，禁止假装测过）：
 *   - 两侧小写化算法不等价（'İ'.lower() vs toLowerCase() 的 Unicode 差异），当前 12 个英文词均为
 *     ASCII、两侧行为相同；若词表扩出非 ASCII 拉丁词，需要改成「同输入双端对照」的测试形态。
 *   - `EXCLAMATION_THRESHOLD` 的比较方向（`>=`）与叠词「先排除标点」的次序，本文件只静态比了
 *     阈值数字、字符集与正则体，没有比比较运算符与分支次序（次序由优先级链那条间接覆盖）。
 */
import { readFileSync } from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const HERE = path.dirname(fileURLToPath(import.meta.url))
/** 后端单一真源（卡 §3 动作 3 指定的相对路径） */
const PY_FILE = path.resolve(HERE, '../../ai-python/app/core/emotion.py')
/** 前端兜底移植（与后端同源的那份字面量） */
const TS_FILE = path.resolve(HERE, '../src/stores/pet.ts')

/** 5 组档位 → 两侧标识符；顺序即「worried > sad > shy > excited > happy」的优先级链 */
const GROUPS = [
  { bucket: 'worried', py: '_WORRIED', ts: 'WORRIED_WORDS' },
  { bucket: 'sad', py: '_SAD', ts: 'SAD_WORDS' },
  { bucket: 'shy', py: '_SHY', ts: 'SHY_WORDS' },
  { bucket: 'excited', py: '_EXCITED', ts: 'EXCITED_WORDS' },
  { bucket: 'happy', py: '_HAPPY', ts: 'HAPPY_WORDS' }
] as const

/** 五档总词数（现采 24+25+15+17+22）；改动词表时**必须**显式改这里，见 V-5 说明 */
const EXPECTED_TOTAL_WORDS = 103

/* ===========================================================================
 * 显式、可失败的迷你解析器
 * ========================================================================= */

class ParseError extends Error {}

function fail(message: string): never {
  throw new ParseError(message)
}

function skipIgnorable(src: string, i: number): number {
  while (i < src.length) {
    const ch = src[i]
    if (ch === ' ' || ch === '\t' || ch === '\r' || ch === '\n' || ch === ',') {
      i += 1
      continue
    }
    // 行注释：Python 的 # 与 TS 的 //，词表体内当前没有，但解析器不许假设「永远没有」
    if (ch === '#') {
      while (i < src.length && src[i] !== '\n') i += 1
      continue
    }
    if (ch === '/' && src[i + 1] === '/') {
      while (i < src.length && src[i] !== '\n') i += 1
      continue
    }
    break
  }
  return i
}

interface StringLiteral {
  /** 前缀字母（r / f / rb …），raw 前缀下不反转义 */
  prefix: string
  /** 已按两侧共同的转义规则还原出来的字面量内容 */
  value: string
  /** 闭合引号之后的下标 */
  end: number
}

/** 从 from 起读一个字符串字面量（支持 ' / "，支持 r/f 前缀）；读不到返回 null */
function readStringLiteral(src: string, from: number): StringLiteral | null {
  let i = skipIgnorable(src, from)
  let prefix = ''
  while (i < src.length && /^[rRfFuUbB]$/.test(src[i])) {
    prefix += src[i]
    i += 1
  }
  const quote = src[i]
  if (quote !== "'" && quote !== '"') return null
  const isRaw = /[rR]/.test(prefix)
  i += 1
  let raw = ''
  while (i < src.length) {
    const ch = src[i]
    if (!isRaw && ch === '\\') {
      raw += ch + (src[i + 1] ?? '')
      i += 2
      continue
    }
    if (ch === quote) return { prefix, value: isRaw ? raw : unescapeString(raw), end: i + 1 }
    raw += ch
    i += 1
  }
  return null
}

/** 两侧共同用到的转义子集：\\ \' \" \t \r \n \a bell \xHH \uHHHH；其余按「丢掉反斜杠」处理 */
function unescapeString(raw: string): string {
  let out = ''
  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i]
    if (ch !== '\\') {
      out += ch
      continue
    }
    const next = raw[i + 1] ?? ''
    const table: Record<string, string> = { n: '\n', t: '\t', r: '\r', a: '\u0007', 0: '\0' }
    if (next in table) {
      out += table[next]
      i += 1
      continue
    }
    if (next === 'x' && /^[0-9a-fA-F]{2}$/.test(raw.slice(i + 2, i + 4))) {
      out += String.fromCharCode(parseInt(raw.slice(i + 2, i + 4), 16))
      i += 3
      continue
    }
    if (next === 'u' && /^[0-9a-fA-F]{4}$/.test(raw.slice(i + 2, i + 6))) {
      out += String.fromCharCode(parseInt(raw.slice(i + 2, i + 6), 16))
      i += 5
      continue
    }
    out += next
    i += 1
  }
  return out
}

function markerAt(src: string, re: RegExp, label: string, expectedShape: string): number {
  const m = re.exec(src)
  if (!m) fail(`${label}：没找到预期形状 \`${expectedShape}\`\n  （书写形状变了 = 需要同步改本测试，见 PET-18 卡 §3 动作 3「风险与边界」）`)
  return m.index + m[0].length
}

/** Python：`NAME: Final[tuple[str, ...]] = ( "a", "b", )` → string[]  */
function parsePythonTuple(src: string, file: string, name: string): string[] {
  const re = new RegExp(`\\b${name}\\s*:\\s*Final\\[tuple\\[str,\\s*\\.\\.\\.\\]\\]\\s*=\\s*\\(`)
  let i = markerAt(src, re, `${file} 里的 ${name}`, `${name}: Final[tuple[str, ...]] = (`)
  const out: string[] = []
  for (;;) {
    i = skipIgnorable(src, i)
    if (src[i] === ')') break
    const lit = readStringLiteral(src, i)
    if (!lit) fail(`${file} 里的 ${name}：元组体内出现非字符串字面量（下标 ${i}，内容 ${JSON.stringify(src.slice(i, i + 20))}）`)
    out.push(lit.value)
    i = lit.end
  }
  if (out.length === 0) fail(`${file} 里的 ${name}：解析出 0 条词`)
  return out
}

/** TS：`const NAME = ['a', 'b']`（可带类型标注）→ string[] */
function parseTsArray(src: string, file: string, name: string): string[] {
  const re = new RegExp(`\\bconst\\s+${name}\\s*(?::[^=;]+?)?=\\s*\\[`)
  let i = markerAt(src, re, `${file} 里的 ${name}`, `const ${name} … = [`)
  const out: string[] = []
  for (;;) {
    i = skipIgnorable(src, i)
    if (src[i] === ']') break
    if (i >= src.length) fail(`${file} 里的 ${name}：数组字面量没有闭合`)
    const lit = readStringLiteral(src, i)
    if (!lit) fail(`${file} 里的 ${name}：数组体内出现非字符串字面量（下标 ${i}，内容 ${JSON.stringify(src.slice(i, i + 20))}）`)
    out.push(lit.value)
    i = lit.end
  }
  if (out.length === 0) fail(`${file} 里的 ${name}：解析出 0 条词`)
  return out
}

/** 单值：`NAME: Final[int] = 12` */
function parsePythonInt(src: string, file: string, name: string): number {
  const re = new RegExp(`\\b${name}\\s*:\\s*Final\\[int\\]\\s*=\\s*(-?\\d+)`)
  const m = re.exec(src)
  if (!m) fail(`${file} 里的 ${name}：没找到预期形状 ${name}: Final[int] = <数字>`)
  return Number(m[1])
}

/** 单值：`const NAME = 12` */
function parseTsNumber(src: string, file: string, name: string): number {
  const re = new RegExp(`\\bconst\\s+${name}\\s*=\\s*(-?\\d+)`)
  const m = re.exec(src)
  if (!m) fail(`${file} 里的 ${name}：没找到预期形状 const ${name} = <数字>`)
  return Number(m[1])
}

/** 字符集：`NAME: Final[frozenset[str]] = frozenset( "…" )` 或 `frozenset("…")` */
function parsePythonFrozenSet(src: string, file: string, name: string): string[] {
  const re = new RegExp(`\\b${name}\\s*:\\s*Final\\[frozenset\\[str\\]\\]\\s*=\\s*frozenset\\(\\s*`)
  const m = re.exec(src)
  if (!m) fail(`${file} 里的 ${name}：没找到预期形状 ${name}: Final[frozenset[str]] = frozenset("…")`)
  const lit = readStringLiteral(src, m.index + m[0].length)
  if (!lit) fail(`${file} 里的 ${name}：frozenset 参数不是字符串字面量`)
  return [...lit.value]
}

/** 字符集：TS 侧 `const NAME = "…"`（单个字符串，不是数组） */
function parseTsCharString(src: string, file: string, name: string): string[] {
  const re = new RegExp(`\\bconst\\s+${name}\\s*=`)
  const m = re.exec(src)
  if (!m) fail(`${file} 里的 ${name}：没找到预期形状 const ${name} = "…"`)
  const lit = readStringLiteral(src, m.index + m[0].length)
  if (!lit) fail(`${file} 里的 ${name}：右侧不是字符串字面量`)
  return [...lit.value]
}

/** 取函数体（从签名起，到首个行首 `}` 止）；用于「按位置提取 return 字面量」 */
function sliceFunctionBody(src: string, headerRe: RegExp, file: string, label: string): string {
  const m = headerRe.exec(src)
  if (!m) fail(`${file} 里的 ${label}：没找到函数签名 ${headerRe.source}`)
  const rest = src.slice(m.index)
  const close = rest.search(/\n\}/)
  if (close < 0) fail(`${file} 里的 ${label}：函数体没有以行首 } 闭合`)
  return rest.slice(0, close)
}

/* ===========================================================================
 * 一次性解析（错误收敛成分组结果，保证「报错」而不是「跳过」）
 * ========================================================================= */

const pySrc = readFileSync(PY_FILE, 'utf8')
const tsSrc = readFileSync(TS_FILE, 'utf8')

type Parsed<T> = { ok: true, value: T } | { ok: false, error: string }

function attempt<T>(fn: () => T): Parsed<T> {
  try {
    return { ok: true, value: fn() }
  } catch (e) {
    const message = e instanceof Error ? e.message : String(e)
    return { ok: false, error: `${e instanceof ParseError ? '解析失败' : '解析异常'}：${message}` }
  }
}

interface WordGroup {
  bucket: string
  py: Parsed<string[]>
  ts: Parsed<string[]>
}

const WORD_GROUPS: WordGroup[] = GROUPS.map(({ bucket, py, ts }) => ({
  bucket,
  py: attempt(() => parsePythonTuple(pySrc, PY_FILE, py)),
  ts: attempt(() => parseTsArray(tsSrc, TS_FILE, ts))
}))

/** 用例名里带上解析到的条数：`--reporter=verbose` 的输出即「5×2 组各自被解析到条数」的证据 */
function countOf(p: Parsed<string[]>): string {
  return p.ok ? String(p.value.length) : '解析失败'
}

function onlyIn(a: string[], b: string[]): string[] {
  const setB = new Set(b)
  return [...new Set(a)].filter((x) => !setB.has(x))
}

const LABELS_PY = attempt(() => parsePythonTuple(pySrc, PY_FILE, 'EMOTION_LABELS'))
const LABELS_TS = attempt(() => parseTsArray(tsSrc, TS_FILE, 'EMOTION_LABELS'))

const EXCL_TH_PY = attempt(() => parsePythonInt(pySrc, PY_FILE, 'EXCLAMATION_THRESHOLD'))
const EXCL_TH_TS = attempt(() => parseTsNumber(tsSrc, TS_FILE, 'EXCLAMATION_THRESHOLD'))
const REDUP_TH_PY = attempt(() => parsePythonInt(pySrc, PY_FILE, 'REDUPLICATION_THRESHOLD'))

const EXCL_CHARS_PY = attempt(() => parsePythonFrozenSet(pySrc, PY_FILE, '_EXCLAMATION_CHARS'))
/** 前端没有独立的感叹号字符集常量，它写死在 classify_emotion_local 的计数分支里 */
const EXCL_CHARS_TS = attempt(() => {
  const body = sliceFunctionBody(tsSrc, /\bexport function classify_emotion_local\b/, TS_FILE, 'classify_emotion_local')
  const found = [...body.matchAll(/ch === '([^']*)'/g)].map((m) => m[1])
  if (found.length === 0) fail('pet.ts 的 classify_emotion_local 里没找到 ch === \'…\' 形式的感叹号判定')
  return found
})

/** 后端叠词正则在源码里是 f-string 模板：`(.)\1{{{REDUPLICATION_THRESHOLD - 1},}}` */
const REDUP_BUILD_PY = attempt(() => {
  const build = /\(.\)\\1\{\{\{\s*REDUPLICATION_THRESHOLD\s*-\s*1\s*\},\}\}/
  if (!build.test(pySrc)) {
    fail(`${PY_FILE} 里没找到叠词正则的构造式 (.)\\1{{{REDUPLICATION_THRESHOLD - 1},}}，说明后端改成了别的写法`)
  }
  return build.source
})
/** 前端叠词正则是字面量 /(.)\1{2,}/；本仓 TS 风格不写行尾分号，所以不能要求 `;` 收尾 */
const REDUP_RE_TS = attempt(() => {
  const m = /\bconst\s+REDUPLICATION_RE\s*=\s*\/((?:[^/\\\r\n]|\\.)*)\/([a-z]*)/.exec(tsSrc)
  if (!m) fail(`${TS_FILE} 里没找到预期形状 const REDUPLICATION_RE = /…/[flags]`)
  if (m[2] !== '') fail(`${TS_FILE} 的 REDUPLICATION_RE 带标志位 ${JSON.stringify(m[2])}，与后端 re.compile 无标志位不等价`)
  return m[1]
})

const NON_REDUPLICATING_PY = attempt(() => parsePythonFrozenSet(pySrc, PY_FILE, '_NON_REDUPPLICATING'))
const NON_REDUPLICATING_TS = attempt(() => parseTsCharString(tsSrc, TS_FILE, 'NON_REDUPLICATING'))

/** 优先级链：两侧各自的分支顺序（excited 那一支在两边都不是单行 if，故只匹配 hit()/any() 本体） */
const CHAIN_PY = attempt(() => {
  const found = [...pySrc.matchAll(/\bany\(keyword in lowered for keyword in (_[A-Z]+)\)/g)].map((m) => m[1])
  if (found.length !== GROUPS.length) {
    fail(`${PY_FILE} 的 classify_emotion 里命中 ${found.length} 组关键词判定，预期 ${GROUPS.length} 组（${found.join(', ')}）`)
  }
  return found
})
const CHAIN_TS = attempt(() => {
  const body = sliceFunctionBody(tsSrc, /\bexport function classify_emotion_local\b/, TS_FILE, 'classify_emotion_local')
  const found = [...body.matchAll(/\bhit\(([A-Z_]+)\)/g)].map((m) => m[1])
  if (found.length !== GROUPS.length) {
    fail(`${TS_FILE} 的 classify_emotion_local 里命中 ${found.length} 组 hit() 判定，预期 ${GROUPS.length} 组（${found.join(', ')}）`)
  }
  return found
})

const DEFAULT_PY = attempt(() => {
  const re = /\bDEFAULT_EMOTION\s*:\s*Final\[str\]\s*=\s*/
  const m = re.exec(pySrc)
  if (!m) fail(`${PY_FILE} 里没找到预期形状 DEFAULT_EMOTION: Final[str] = "…"`)
  const lit = readStringLiteral(pySrc, m.index + m[0].length)
  if (!lit) fail('DEFAULT_EMOTION 的右侧不是字符串字面量')
  return lit.value
})
/** 前端回落值散在两处：to_emotion 的三元 else、classify_emotion_local 的最后一个 return */
const FALLBACK_TS = attempt(() => {
  const toEmotion = sliceFunctionBody(tsSrc, /\bexport function to_emotion\b/, TS_FILE, 'to_emotion')
  const ternary = /:\s*'([^']*)'/.exec(toEmotion.slice(toEmotion.lastIndexOf('?')))
  if (!ternary) fail('to_emotion 里没找到 `? … : \'neutral\'` 形式的回落')
  const classify = sliceFunctionBody(tsSrc, /\bexport function classify_emotion_local\b/, TS_FILE, 'classify_emotion_local')
  const returns = [...classify.matchAll(/\breturn '([^']*)'/g)].map((m) => m[1])
  if (returns.length === 0) fail('classify_emotion_local 里没找到任何 return 字面量')
  return [ternary[1], returns[returns.length - 1]] as [string, string]
})

/**
 * 除 5×2 词表外的全部辅助解析目标，集中登记一次，
 * 以免「后来者加了一个解析点却忘了并进总闸」——总闸的条数由这张表自动算出来。
 */
const AUX_CHECKS: Array<[string, Parsed<unknown>]> = [
  ['EMOTION_LABELS 后端', LABELS_PY],
  ['EMOTION_LABELS 前端', LABELS_TS],
  ['EXCLAMATION_THRESHOLD 后端', EXCL_TH_PY],
  ['EXCLAMATION_THRESHOLD 前端', EXCL_TH_TS],
  ['REDUPLICATION_THRESHOLD 后端', REDUP_TH_PY],
  ['叠词正则构造式 后端', REDUP_BUILD_PY],
  ['叠词正则字面量 前端', REDUP_RE_TS],
  ['_EXCLAMATION_CHARS 后端', EXCL_CHARS_PY],
  ['感叹号判定分支 前端', EXCL_CHARS_TS],
  ['_NON_REDUPPLICATING 后端', NON_REDUPLICATING_PY],
  ['NON_REDUPLICATING 前端', NON_REDUPLICATING_TS],
  ['优先级链 后端', CHAIN_PY],
  ['优先级链 前端', CHAIN_TS],
  ['DEFAULT_EMOTION 后端', DEFAULT_PY],
  ['回落字面量 前端', FALLBACK_TS]
]

/** 汇总所有解析失败，用于「不许静默放水」的总闸用例 */
const PARSE_FAILURES: string[] = [
  ...WORD_GROUPS.flatMap((g) => [
    g.py.ok ? null : `[后端词表 ${g.bucket}] ${g.py.error}`,
    g.ts.ok ? null : `[前端词表 ${g.bucket}] ${g.ts.error}`
  ]),
  ...AUX_CHECKS.flatMap(([label, p]) => [p.ok ? null : `[${label}] ${p.error}`])
].filter((x): x is string => x !== null)

/** 解析目标总数 = 词表 5×2 + 辅助点条数（随 AUX_CHECKS 自动增长，不写死） */
const TOTAL_PARSE_TARGETS = WORD_GROUPS.length * 2 + AUX_CHECKS.length

/* ===========================================================================
 * 用例
 * ========================================================================= */

describe('PET-18 动作 3-0 · 解析器总闸（失败必须报错，不许静默跳过）', () => {
  it(`${TOTAL_PARSE_TARGETS} 处解析目标全部成功（词表 5×2 + 辅助点 ${AUX_CHECKS.length}；当前失败 ${PARSE_FAILURES.length} 处）`, () => {
    expect(PARSE_FAILURES, '解析失败清单必须为空；非空即本文件的断言没有输入，等于没有测试').toEqual([])
  })

  it('源文件可读且非空', () => {
    expect(pySrc.length, PY_FILE).toBeGreaterThan(1000)
    expect(tsSrc.length, TS_FILE).toBeGreaterThan(1000)
  })
})

describe('PET-18 动作 3-1 · 五组词表逐档集合相等', () => {
  for (const g of WORD_GROUPS) {
    it(`${g.bucket} · 后端 ${countOf(g.py)} 词 / 前端 ${countOf(g.ts)} 词：差集双向为空`, () => {
      expect(g.py.ok, g.py.ok ? '' : g.py.error).toBe(true)
      expect(g.ts.ok, g.ts.ok ? '' : g.ts.error).toBe(true)
      if (!g.py.ok || !g.ts.ok) return
      expect(g.py.value.length, '后端词数不得为 0').toBeGreaterThan(0)
      expect(g.ts.value.length, '前端词数不得为 0').toBeGreaterThan(0)
      expect(
        onlyIn(g.py.value, g.ts.value),
        `只在后端 ${GROUPS.find((x) => x.bucket === g.bucket)!.py} 有、前端 ${GROUPS.find((x) => x.bucket === g.bucket)!.ts} 漏掉的词`
      ).toEqual([])
      expect(
        onlyIn(g.ts.value, g.py.value),
        `只在前端有、后端漏掉的词（档位 ${g.bucket}）`
      ).toEqual([])
      // 集合相等 + 条数相等 => 一侧有重复词时这里红（集合会去重，条数不会）
      expect(g.py.value.length, `档位 ${g.bucket} 两侧条数应相等（不等说明一侧有重复词）`).toBe(g.ts.value.length)
    })
  }

  it(`五档总词数 = ${EXPECTED_TOTAL_WORDS}（两侧同时删词也拦得住）`, () => {
    const pyTotal = WORD_GROUPS.reduce((n, g) => n + (g.py.ok ? g.py.value.length : 0), 0)
    const tsTotal = WORD_GROUPS.reduce((n, g) => n + (g.ts.ok ? g.ts.value.length : 0), 0)
    expect(PARSE_FAILURES, '先让解析器成功').toEqual([])
    expect(pyTotal, '后端五档总词数').toBe(EXPECTED_TOTAL_WORDS)
    expect(tsTotal, '前端五档总词数').toBe(EXPECTED_TOTAL_WORDS)
  })
})

describe('PET-18 动作 3-2 · 标签白名单与优先级链', () => {
  it('EMOTION_LABELS 两侧集合相等（后端 11 值 = 前端 11 值）', () => {
    expect(LABELS_PY.ok, LABELS_PY.ok ? '' : LABELS_PY.error).toBe(true)
    expect(LABELS_TS.ok, LABELS_TS.ok ? '' : LABELS_TS.error).toBe(true)
    if (!LABELS_PY.ok || !LABELS_TS.ok) return
    expect(onlyIn(LABELS_PY.value, LABELS_TS.value), '后端有、前端没有的标签').toEqual([])
    expect(onlyIn(LABELS_TS.value, LABELS_PY.value), '前端有、后端没有的标签').toEqual([])
    expect(LABELS_PY.value.length).toBe(11)
  })

  it('优先级链 worried > sad > shy > excited > happy 两侧顺序相同', () => {
    expect(CHAIN_PY.ok, CHAIN_PY.ok ? '' : CHAIN_PY.error).toBe(true)
    expect(CHAIN_TS.ok, CHAIN_TS.ok ? '' : CHAIN_TS.error).toBe(true)
    if (!CHAIN_PY.ok || !CHAIN_TS.ok) return
    const toBucket = (name: string) => GROUPS.find((g) => g.py === name || g.ts === name)?.bucket ?? name
    const pyChain = CHAIN_PY.value.map(toBucket)
    const tsChain = CHAIN_TS.value.map(toBucket)
    expect(tsChain, '前端分支顺序 vs 后端').toEqual(pyChain)
    expect(pyChain, '两侧顺序 vs emotion.py:49 的文档口径').toEqual([
      'worried', 'sad', 'shy', 'excited', 'happy'
    ])
  })

  it('缺省回落标签一致（后端 DEFAULT_EMOTION = 前端两处回落字面量）', () => {
    expect(DEFAULT_PY.ok, DEFAULT_PY.ok ? '' : DEFAULT_PY.error).toBe(true)
    expect(FALLBACK_TS.ok, FALLBACK_TS.ok ? '' : FALLBACK_TS.error).toBe(true)
    if (!DEFAULT_PY.ok || !FALLBACK_TS.ok) return
    expect(FALLBACK_TS.value[0], 'to_emotion 的三元回落').toBe(DEFAULT_PY.value)
    expect(FALLBACK_TS.value[1], 'classify_emotion_local 的末位 return').toBe(DEFAULT_PY.value)
  })
})

describe('PET-18 动作 3-3 · 阈值 / 字符集 / 叠词正则', () => {
  it('EXCLAMATION_THRESHOLD 两侧数值相等', () => {
    expect(EXCL_TH_PY.ok, EXCL_TH_PY.ok ? '' : EXCL_TH_PY.error).toBe(true)
    expect(EXCL_TH_TS.ok, EXCL_TH_TS.ok ? '' : EXCL_TH_TS.error).toBe(true)
    if (!EXCL_TH_PY.ok || !EXCL_TH_TS.ok) return
    expect(EXCL_TH_TS.value, '前端 EXCLAMATION_THRESHOLD vs 后端').toBe(EXCL_TH_PY.value)
  })

  it('感叹号字符集两侧相等（后端 _EXCLAMATION_CHARS vs 前端 ch === 判定）', () => {
    expect(EXCL_CHARS_PY.ok, EXCL_CHARS_PY.ok ? '' : EXCL_CHARS_PY.error).toBe(true)
    expect(EXCL_CHARS_TS.ok, EXCL_CHARS_TS.ok ? '' : EXCL_CHARS_TS.error).toBe(true)
    if (!EXCL_CHARS_PY.ok || !EXCL_CHARS_TS.ok) return
    expect([...EXCL_CHARS_TS.value].sort(), '前端感叹号字符').toEqual([...EXCL_CHARS_PY.value].sort())
  })

  it('前端叠词正则 = 后端由 REDUPLICATION_THRESHOLD 推出的正则体', () => {
    expect(REDUP_TH_PY.ok, REDUP_TH_PY.ok ? '' : REDUP_TH_PY.error).toBe(true)
    expect(REDUP_BUILD_PY.ok, REDUP_BUILD_PY.ok ? '' : REDUP_BUILD_PY.error).toBe(true)
    expect(REDUP_RE_TS.ok, REDUP_RE_TS.ok ? '' : REDUP_RE_TS.error).toBe(true)
    if (!REDUP_TH_PY.ok || !REDUP_BUILD_PY.ok || !REDUP_RE_TS.ok) return
    const expected = `(.)\\1{${REDUP_TH_PY.value - 1},}`
    expect(REDUP_RE_TS.value, `前端 /(.)\\1{…}/ 的重复数应等于后端 REDUPLICATION_THRESHOLD(${REDUP_TH_PY.value}) - 1`).toBe(expected)
  })

  it('叠词排除字符集两侧相等（后端 _NON_REDUPPLICATING vs 前端 NON_REDUPLICATING）', () => {
    expect(NON_REDUPLICATING_PY.ok, NON_REDUPLICATING_PY.ok ? '' : NON_REDUPLICATING_PY.error).toBe(true)
    expect(NON_REDUPLICATING_TS.ok, NON_REDUPLICATING_TS.ok ? '' : NON_REDUPLICATING_TS.error).toBe(true)
    if (!NON_REDUPLICATING_PY.ok || !NON_REDUPLICATING_TS.ok) return
    expect(
      onlyIn(NON_REDUPLICATING_PY.value, NON_REDUPLICATING_TS.value),
      '只在后端排除集里出现的字符'
    ).toEqual([])
    expect(
      onlyIn(NON_REDUPLICATING_TS.value, NON_REDUPLICATING_PY.value),
      '只在前端排除集里出现的字符'
    ).toEqual([])
    expect(NON_REDUPLICATING_PY.value.length, '排除集字符数（现采 38）').toBe(38)
  })
})
