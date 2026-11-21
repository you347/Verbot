/**
 * 本文件用途：SE-6F clarify 续跑的前端纯函数核心（零 IO、零 Vue、可 vitest 单测）。
 * 依据契约：
 *   - contracts/ws/events.md §5.3（metadata.clarify 冻结字段：cardId/round/slots/questions/
 *     resumeToken/allowOther/defaultIfSkipped/status/assumptionNote?；questions ≤3，allowOther 恒 true）
 *   - contracts/openapi/java-api.yaml `POST /api/v1/tasks/{task_id}/clarify`
 *     （wire：resume_token 必填、slot_patch?、other_text?、skip 默认 false；返回 ok/card_version/new_intents?）
 *   - ADR D58（§16.8）/ SE-0 动作 1/2/3（clarify 只走 metadata + 双仓端点，零新 WS 事件）
 *   - SE-6F 卡动作 2（normalizeOther 纯函数 + payload 构造 + resumeToken 客户端幂等）
 * 主要责任：
 *   1. normalizeOther(text, ctx)：其他补充归一化 —— 可映射→slotPatch；不可映射→newIntents，
 *      **任何非空输入必落 slotPatch 或 newIntents（禁静默丢弃）**；
 *   2. parseClarifyMetadata：metadata.clarify → 前端类型（questions 截断 ≤3、allowOther 恒 true）；
 *   3. buildClarifyPayload：客户端 camelCase → wire snake_case（ADR §七 R11），空字段省略；
 *   4. createResumeGuard：resumeToken 客户端幂等（同 token 重复点击去重；权威幂等在 SE-6B Redis SETNX）；
 *   5. mapClarifyResult / formatAssumptionNote / visibleQuestions / dedupeStrings 等纯工具。
 * 边界：不造评估器（defects→gaps→routes 在 SE-6B）、不直写记忆、不发 HTTP、不 append 消息。
 */

/* ---------------------------------- 类型 ---------------------------------- */

/** metadata.clarify.status（SE-0 冻结四态） */
export type ClarifyStatus = 'awaiting_input' | 'resolved' | 'superseded' | 'expired'

/** 澄清卡状态显示顺序（供组件/测试共用；只认四态） */
export const CLARIFY_STATUSES: readonly ClarifyStatus[] = [
  'awaiting_input',
  'resolved',
  'superseded',
  'expired'
]

/** 一张澄清卡最多追问数（契约 questions(≤3)） */
export const MAX_CLARIFY_QUESTIONS = 3

/** 单个选项：展示文案 + 回传值（字符串归一，兼容后端 options 元素为字符串/对象两种形态） */
export interface ClarifyOption {
  label: string
  value: string
}

/** 单问（events.md §5.3：{slot, question, options[], allowOther:true, defaultIfSkipped}） */
export interface ClarifyQuestion {
  slot: string
  question: string
  options: ClarifyOption[]
  /** 契约恒 true；解析时强制 true（不是带默认值，是冻结语义） */
  allowOther: true
  defaultIfSkipped: unknown
}

/** metadata.clarify 的前端归一化形态（camelCase，与 WS 契约一致） */
export interface ClarifyMetadata {
  cardId: string
  round: number
  slots: string[]
  questions: ClarifyQuestion[]
  resumeToken: string
  /** 契约恒 true */
  allowOther: true
  defaultIfSkipped: Record<string, unknown>
  status: ClarifyStatus
  assumptionNote: string
}

/** normalizeOther 的上下文：当前澄清卡的 slots/questions（供映射判定） */
export interface ClarifyNormalizeContext {
  questions?: readonly ClarifyQuestion[]
  slots?: readonly string[]
  /** 可选槽位别名（slot → 用户口语别名列表）；由调用方按后端 slot 定义注入，前端不臆造 */
  aliases?: Readonly<Record<string, readonly string[]>>
}

/** normalizeOther 结果：可映射的补槽 + 不可映射的新意图（禁静默丢弃） */
export interface ClarifyNormalizeResult {
  slotPatch: Record<string, unknown>
  newIntents: string[]
}

/** 客户端提交入参（camelCase；wire 映射见 buildClarifyPayload） */
export interface ClarifySubmitInput {
  resumeToken: string
  slotPatch?: Record<string, unknown> | null
  otherText?: string | null
  skip?: boolean
}

/** wire 请求体（java-api.yaml TaskClarifyRequest 原样字段） */
export interface ClarifyResumeWireRequest {
  resume_token: string
  slot_patch?: Record<string, unknown>
  other_text?: string
  skip: boolean
}

/** wire 响应 data（java-api.yaml TaskClarifyData 原样字段） */
export interface ClarifyResumeWireData {
  ok?: boolean
  card_version?: number | null
  new_intents?: readonly string[] | null
}

/** 客户端归一化结果（camelCase） */
export interface ClarifyResumeResult {
  ok: boolean
  cardVersion: number | null
  newIntents: string[]
}

/* --------------------------------- 小工具 --------------------------------- */

function asRecord(raw: unknown): Record<string, unknown> | null {
  if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) return null
  return raw as Record<string, unknown>
}

function asTrimmedString(raw: unknown): string {
  if (typeof raw === 'string') return raw.trim()
  if (typeof raw === 'number' && Number.isFinite(raw)) return String(raw)
  return ''
}

/** 去重（保留首次出现顺序；丢弃空串） */
export function dedupeStrings(values: readonly unknown[]): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const raw of values) {
    const text = asTrimmedString(raw)
    if (!text || seen.has(text)) continue
    seen.add(text)
    out.push(text)
  }
  return out
}

/** 槽位名归一（比较用）：trim + lowerCase */
function slotKey(raw: string): string {
  return raw.trim().toLowerCase()
}

/* ----------------------- metadata.clarify 解析（冻结字段） ----------------------- */

function parseOption(raw: unknown): ClarifyOption | null {
  if (typeof raw === 'string' || typeof raw === 'number') {
    const value = asTrimmedString(raw)
    return value ? { label: value, value } : null
  }
  const obj = asRecord(raw)
  if (!obj) return null
  const value = asTrimmedString(obj.value ?? obj.id ?? obj.label ?? obj.name)
  const label = asTrimmedString(obj.label ?? obj.name) || value
  return value ? { label, value } : null
}

function parseQuestion(raw: unknown): ClarifyQuestion | null {
  const obj = asRecord(raw)
  if (!obj) return null
  const slot = asTrimmedString(obj.slot ?? obj.name)
  if (!slot) return null
  const optionsRaw = Array.isArray(obj.options) ? obj.options : []
  const options: ClarifyOption[] = []
  const seen = new Set<string>()
  for (const item of optionsRaw) {
    const opt = parseOption(item)
    if (!opt || seen.has(opt.value)) continue
    seen.add(opt.value)
    options.push(opt)
  }
  return {
    slot,
    question: asTrimmedString(obj.question ?? obj.label) || slot,
    options,
    allowOther: true,
    defaultIfSkipped: obj.defaultIfSkipped ?? obj.default_if_skipped ?? null
  }
}

/**
 * metadata.clarify → 前端类型。
 * - 缺少 cardId / resumeToken → null（V-1：不完整 metadata 不渲染澄清卡）；
 * - questions 截断 ≤3 且 allowOther 恒 true（V-3）；
 * - status 不在四态枚举 → 回落 awaiting_input（不猜、不造第五态）。
 */
export function parseClarifyMetadata(raw: unknown): ClarifyMetadata | null {
  const obj = asRecord(raw)
  if (!obj) return null
  const cardId = asTrimmedString(obj.cardId ?? obj.card_id)
  const resumeToken = asTrimmedString(obj.resumeToken ?? obj.resume_token)
  if (!cardId || !resumeToken) return null

  const questions: ClarifyQuestion[] = []
  const questionsRaw = Array.isArray(obj.questions) ? obj.questions : []
  for (const item of questionsRaw) {
    if (questions.length >= MAX_CLARIFY_QUESTIONS) break
    const question = parseQuestion(item)
    if (question) questions.push(question)
  }

  const slotsSeen = new Set<string>()
  const slots: string[] = []
  const slotsRaw = Array.isArray(obj.slots) ? obj.slots : []
  for (const item of slotsRaw) {
    const name =
      typeof item === 'string' || typeof item === 'number'
        ? asTrimmedString(item)
        : asTrimmedString(asRecord(item)?.slot ?? asRecord(item)?.name)
    if (!name || slotsSeen.has(name)) continue
    slotsSeen.add(name)
    slots.push(name)
  }
  for (const q of questions) {
    if (slotsSeen.has(q.slot)) continue
    slotsSeen.add(q.slot)
    slots.push(q.slot)
  }

  const statusRaw = asTrimmedString(obj.status) as ClarifyStatus
  const status: ClarifyStatus = (CLARIFY_STATUSES as readonly string[]).includes(statusRaw)
    ? statusRaw
    : 'awaiting_input'

  const roundRaw = Number(obj.round)
  const round = Number.isFinite(roundRaw) ? Math.max(0, Math.trunc(roundRaw)) : 0

  return {
    cardId,
    round,
    slots,
    questions,
    resumeToken,
    allowOther: true,
    defaultIfSkipped: asRecord(obj.defaultIfSkipped ?? obj.default_if_skipped) ?? {},
    status,
    assumptionNote: asTrimmedString(obj.assumptionNote ?? obj.assumption_note)
  }
}

/* --------------------------- normalizeOther（纯函数核心） --------------------------- */

/**
 * 分段：换行 / 中英文分号是「多意图」的稳定分隔符。
 * 句号/逗号不分段（避免把一句自然语言拆碎）；单段整句若不可映射 → 整句作为一个 newIntent。
 */
function splitSegments(text: string): string[] {
  return text
    .split(/\r?\n|[;；]+/)
    .map((s) => s.trim())
    .filter((s) => s.length > 0)
}

/** 规则 1：`slot：value` / `slot=value` 显式补槽（slot 名或别名，大小写不敏感） */
function matchSlotPrefix(
  segment: string,
  ctx: ClarifyNormalizeContext
): { slot: string; value: string } | null {
  const match = segment.match(/^([^\s:：=]{1,32})\s*[:：=]\s*(.+)$/)
  if (!match) return null
  const token = slotKey(match[1])
  const value = match[2].trim()
  if (!value) return null
  const candidates = new Map<string, string[]>()
  const add = (slot: string): string[] => {
    const key = slotKey(slot)
    const tokens = candidates.get(key) ?? [key]
    candidates.set(key, tokens)
    return tokens
  }
  for (const slot of ctx.slots ?? []) add(slot)
  for (const q of ctx.questions ?? []) add(q.slot)
  for (const [slot, aliases] of Object.entries(ctx.aliases ?? {})) {
    const tokens = add(slot)
    for (const alias of aliases) tokens.push(slotKey(alias))
  }
  for (const [slot, tokens] of candidates) {
    if (tokens.includes(token)) return { slot, value }
  }
  return null
}

/** 规则 2：整段命中某问的选项（label 或 value，大小写不敏感）→ 该 slot 取值 */
function matchOption(
  segment: string,
  ctx: ClarifyNormalizeContext
): { slot: string; value: string } | null {
  const target = slotKey(segment)
  for (const q of ctx.questions ?? []) {
    for (const opt of q.options) {
      if (slotKey(opt.value) === target || slotKey(opt.label) === target) {
        return { slot: q.slot, value: opt.value }
      }
    }
  }
  return null
}

/**
 * 其他补充归一化（零 IO）。
 *
 * 规则（确定性、可单测）：
 *   1. 空白输入 → `{slotPatch:{}, newIntents:[]}`；
 *   2. 按换行 / 分号拆段，逐段尝试：`slot：value` 显式补槽 → 选项精确命中（label/value）→ 该段计入 newIntents；
 *   3. 同一槽位首段优先（后续同槽段落入 newIntents，内容不丢）；newIntents 去重保序；
 *   4. **不变量**：任何非空输入，每一段不是进 slotPatch 就是进 newIntents —— 禁静默丢弃。
 */
export function normalizeOther(
  text: string | null | undefined,
  ctx: ClarifyNormalizeContext = {}
): ClarifyNormalizeResult {
  const raw = String(text ?? '').trim()
  if (!raw) return { slotPatch: {}, newIntents: [] }

  const slotPatch: Record<string, unknown> = {}
  const newIntents: string[] = []

  for (const segment of splitSegments(raw)) {
    const prefix = matchSlotPrefix(segment, ctx)
    if (prefix) {
      const key = slotKey(prefix.slot)
      // 同槽首段优先：后续同槽段落计入 newIntents（内容不丢）
      if (Object.keys(slotPatch).some((s) => slotKey(s) === key)) {
        newIntents.push(segment)
        continue
      }
      slotPatch[prefix.slot] = prefix.value
      continue
    }
    const option = matchOption(segment, ctx)
    if (option) {
      const already = Object.keys(slotPatch).find((s) => slotKey(s) === slotKey(option.slot))
      if (!already) {
        slotPatch[option.slot] = option.value
        continue
      }
      newIntents.push(segment)
      continue
    }
    newIntents.push(segment)
  }

  return { slotPatch, newIntents: dedupeStrings(newIntents) }
}

/** 只有已 resolved 的槽位不再追问（V-2 渲染层断言；权威记忆去重在 SE-6B） */
export function visibleQuestions(
  questions: readonly ClarifyQuestion[],
  resolvedSlots: readonly string[]
): ClarifyQuestion[] {
  const resolved = new Set(resolvedSlots.map((s) => slotKey(s)))
  return questions.filter((q) => !resolved.has(slotKey(q.slot)))
}

/* ------------------------------ resume payload ------------------------------ */

/**
 * 客户端入参 → wire 请求体（ADR §七 R11：wire 一律 snake_case）。
 * - resume_token 必填（缺失直接抛，调用方视为编码错误）；
 * - slot_patch / other_text 为空时省略（不是带默认值）；skip 恒出现（默认 false）。
 */
export function buildClarifyPayload(input: ClarifySubmitInput): ClarifyResumeWireRequest {
  const resumeToken = asTrimmedString(input.resumeToken)
  if (!resumeToken) throw new Error('clarify resumeToken 缺失：metadata.clarify 不完整')
  const payload: ClarifyResumeWireRequest = {
    resume_token: resumeToken,
    skip: Boolean(input.skip)
  }
  const patch: Record<string, unknown> = {}
  for (const [slot, value] of Object.entries(input.slotPatch ?? {})) {
    if (value === undefined) continue
    patch[slot] = value
  }
  if (Object.keys(patch).length) payload.slot_patch = patch
  const otherText = asTrimmedString(input.otherText)
  if (otherText) payload.other_text = otherText
  return payload
}

/** wire 响应 → 客户端结果（容错：ok 缺失按 false；new_intents 去重保序） */
export function mapClarifyResult(raw: unknown): ClarifyResumeResult {
  const obj = asRecord(raw)
  const cardVersionRaw = Number(obj?.card_version)
  return {
    ok: Boolean(obj?.ok),
    cardVersion: Number.isFinite(cardVersionRaw) ? cardVersionRaw : null,
    newIntents: dedupeStrings(Array.isArray(obj?.new_intents) ? (obj?.new_intents as unknown[]) : [])
  }
}

/** 跳过/降级的人话说明：「已按默认假设：…」；无 note 且无 defaults → ''（不造文本） */
export function formatAssumptionNote(
  note: string | null | undefined,
  defaults?: Record<string, unknown> | null
): string {
  const clean = asTrimmedString(note)
  if (clean) {
    // 幂等：已是展示文案（例如提交跳过时本地生成后又被回读）不重复加前缀
    return clean.startsWith('已按默认假设：') ? clean : `已按默认假设：${clean}`
  }
  const entries = Object.entries(defaults ?? {}).filter(([, value]) => value !== undefined)
  if (!entries.length) return ''
  const text = entries
    .map(([slot, value]) => {
      const rendered =
        typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
          ? String(value)
          : JSON.stringify(value)
      return `${slot}=${rendered}`
    })
    .join('，')
  return `已按默认假设：${text}`
}

/* ------------------------- resumeToken 客户端幂等（纯内存） ------------------------- */

export interface ResumeGuard {
  /** 返回 false 表示同 token 已在提交中 / 已成功（静默去重，不发第二次） */
  begin(resumeToken: string): boolean
  /** 提交成功：同 token 后续 begin 恒 false（权威幂等仍在后端 Redis SETNX） */
  succeed(resumeToken: string): void
  /** 提交失败：释放锁，允许用户重试 */
  fail(resumeToken: string): void
  isLocked(resumeToken: string): boolean
  isDone(resumeToken: string): boolean
  /** 测试/切会话用；组件实例一般不需要 */
  reset(): void
}

/**
 * 客户端幂等守卫（零 IO）：防抖/禁重复点击。
 * 说明：这里只防「同 token 并发/重复提交」；跨客户端/跨重启的权威幂等由 SE-6B Redis 承载。
 */
export function createResumeGuard(): ResumeGuard {
  const pending = new Set<string>()
  const done = new Set<string>()
  const keyOf = (token: string): string => asTrimmedString(token)
  return {
    begin(resumeToken: string): boolean {
      const token = keyOf(resumeToken)
      if (!token || pending.has(token) || done.has(token)) return false
      pending.add(token)
      return true
    },
    succeed(resumeToken: string): void {
      const token = keyOf(resumeToken)
      if (!token) return
      pending.delete(token)
      done.add(token)
    },
    fail(resumeToken: string): void {
      const token = keyOf(resumeToken)
      if (!token) return
      pending.delete(token)
    },
    isLocked(resumeToken: string): boolean {
      const token = keyOf(resumeToken)
      return Boolean(token) && (pending.has(token) || done.has(token))
    },
    isDone(resumeToken: string): boolean {
      const token = keyOf(resumeToken)
      return Boolean(token) && done.has(token)
    },
    reset(): void {
      pending.clear()
      done.clear()
    }
  }
}