/**
 * 本文件用途：SE-6F ClarifyCard / clarify slice / resume 工具 / api 的源码门禁（readFileSync + regex）。
 * 依据：vitest 禁 import .vue（同 SE-5 门禁模式）；SE-6F 卡 §4 的 V-1~V-9 前端可测部分。
 * 断言：无 metadata.clarify 不渲染 / questions≤3+allowOther+其他补充内联 / 仅其他可提交 / newIntents 显式通知 /
 *       resumeToken 客户端去重 / 跳过默认+assumptionNote / superseded|expired 灰禁保留 / 非阻塞（不碰 composer）/
 *       只 patchCard 不 append / 零新 WS 事件 / 颜色走 CSS 变量 / 不新增依赖。
 * 说明：本文件是静态门禁，不是浏览器/真壳证据；真后端 E2E 由主控 G3 跑。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const CARD = readFileSync(
  new URL('../src/components/workbench/ClarifyCard.vue', import.meta.url),
  'utf8'
)
const STORE = readFileSync(new URL('../src/stores/clarify.ts', import.meta.url), 'utf8')
const UTILS = readFileSync(new URL('../src/utils/clarifyResume.ts', import.meta.url), 'utf8')
const API = readFileSync(new URL('../src/api/clarify.ts', import.meta.url), 'utf8')
const TASK_CARD = readFileSync(
  new URL('../src/components/workbench/TaskCard.vue', import.meta.url),
  'utf8'
)
const PANEL = readFileSync(
  new URL('../src/components/workbench/ConversationPanel.vue', import.meta.url),
  'utf8'
)
const DASH = readFileSync(new URL('../src/views/Dashboard.vue', import.meta.url), 'utf8')

function section(source: string, tag: 'script' | 'style'): string {
  const match = source.match(new RegExp(`<${tag}[^>]*>([\\s\\S]*?)</${tag}>`))
  if (!match) throw new Error(`没有找到 <${tag}> 块`)
  return match[1]
}

const CARD_STYLE = section(CARD, 'style')
const NEW_FILES = [CARD, STORE, UTILS, API]

describe('V-1 · 无 clarify → 不渲染澄清卡', () => {
  it('ClarifyCard 根节点 v-if="meta"；解析缺 cardId/resumeToken 返回 null', () => {
    // 三形态（status/composer/inline）由 variant 分流；根节点必须是 meta 门禁
    expect(CARD).toMatch(/v-(?:else-)?if="meta\b/)
    expect(CARD).toContain('parseClarifyMetadata(props.clarify)')
    expect(UTILS).toContain('if (!cardId || !resumeToken) return null')
    expect(UTILS).toContain('export function parseClarifyMetadata')
  })

  it('挂载触发沿用 SE-5 插槽：metadata.clarify 非空才传 clarify，TaskCard 才渲染 #clarify', () => {
    expect(PANEL).toContain("meta?.clarify != null")
    expect(TASK_CARD).toContain('v-if="clarify && $slots.clarify"')
    expect(TASK_CARD).toContain('data-se-slot="clarify"')
    expect(CARD).not.toContain('data-se-slot="clarify"')
  })
})

describe('V-2 · 同 slot 已 resolved 不再追问（渲染层断言）', () => {
  it('store 用 visibleQuestions 过滤 resolvedSlots；组件只调 questions_for', () => {
    expect(STORE).toContain('visibleQuestions(item.questions, item.resolvedSlots)')
    expect(STORE).toContain('resolvedSlots')
    expect(UTILS).toContain('export function visibleQuestions')
    expect(CARD).toContain('clarify_store.questions_for(meta.value.cardId)')
  })
})

describe('V-3 · questions ≤3 + allowOther + 每问末尾「其他补充…」', () => {
  it('解析层硬截断 3；组件再 slice(0, MAX_CLARIFY_QUESTIONS)', () => {
    expect(UTILS).toContain('MAX_CLARIFY_QUESTIONS = 3')
    expect(UTILS).toContain('questions.length >= MAX_CLARIFY_QUESTIONS')
    expect(CARD).toContain('meta.value.questions.slice(0, MAX_CLARIFY_QUESTIONS)')
  })

  it('allowOther 恒 true（解析强制 + 组件绑定）；每问 options 后固定其他补充按钮', () => {
    expect(UTILS).toContain('allowOther: true')
    expect(CARD).toContain(':data-allow-other="q.allowOther"')
    expect(CARD).toContain('v-for="opt in q.options"')
    expect(CARD).toContain('data-se-clarify-other-toggle')
    expect(CARD).toContain('其他补充…')
    const option_loop = CARD.indexOf('v-for="opt in q.options"')
    const other_toggle = CARD.indexOf('data-se-clarify-other-toggle')
    const other_textarea = CARD.indexOf('<textarea')
    expect(option_loop).toBeGreaterThan(-1)
    expect(other_toggle).toBeGreaterThan(option_loop)
    expect(other_textarea).toBeGreaterThan(other_toggle)
  })
})

describe('V-4 · 仅其他输入可提交 + 内联 textarea（非模态）', () => {
  it('内联 <textarea>；无模态/弹窗/Teleport', () => {
    expect(CARD).toContain('<textarea')
    expect(CARD).toContain('data-se-clarify-other')
    expect(CARD).not.toMatch(/\b(ElDialog|el-dialog|Teleport|teleport|Modal|modal)\b/)
  })

  it('can_submit = 选中项 OR 其他文本（不强制选选项）；提交走 normalizeOther', () => {
    expect(CARD).toMatch(/has_selection\.value \|\| has_other_text\.value/)
    expect(CARD).toContain('normalizeOther(other_text.value')
    expect(UTILS).toContain('newIntents.push(segment)')
    expect(UTILS).toContain('禁静默丢弃')
  })
})

describe('V-5 · newIntents 显式时间线通知（禁静默丢弃）', () => {
  it('组件渲染「已新增需求：…」；结果 new_intents 与客户端归一化取并集', () => {
    expect(CARD).toContain('data-se-clarify-new-intents')
    expect(CARD).toContain('已新增需求：')
    expect(CARD).toContain('dedupeStrings([...result.newIntents, ...normalized.newIntents])')
    expect(CARD).toContain('newIntents: intents')
    expect(API).toContain('new_intents')
    expect(UTILS).toContain('new_intents')
  })

  it('newIntents 不靠一次性 toast：组件/工具/接口/存 slice 均无 ElMessage', () => {
    for (const source of NEW_FILES) expect(source).not.toContain('ElMessage')
    expect(STORE).toContain('newIntents: dedupeStrings([...prev.newIntents, ...(result.newIntents ?? [])])')
  })
})

describe('V-6 · resumeToken 客户端幂等（同 token 去重）', () => {
  it('guard.begin/succeed/fail 接入提交路径；API 走 SE-0 端点', () => {
    expect(UTILS).toContain('export function createResumeGuard')
    expect(UTILS).toContain('pending.has(token) || done.has(token)')
    expect(CARD).toContain('const guard = createResumeGuard()')
    expect(CARD).toContain('guard.begin(resume_token)')
    expect(CARD).toContain('guard.succeed(resume_token)')
    expect(CARD).toContain('guard.fail(resume_token)')
    expect(API).toContain('`/api/v1/tasks/${task_id}/clarify`')
    expect(API).toContain('http.post<ClarifyResumeData>')
  })

  it('客户端 guard 不落 localStorage（权威幂等在后端 Redis SETNX）', () => {
    expect(UTILS).toContain('权威幂等仍在后端 Redis SETNX')
    expect(UTILS).not.toContain('localStorage')
    expect(UTILS).not.toContain('sessionStorage')
  })
})

describe('V-7 · 跳过 → defaultIfSkipped + assumptionNote', () => {
  it('跳过按钮存在且发 skip=true；assumptionNote 渲染「已按默认假设：…」', () => {
    expect(CARD).toContain('data-se-clarify-skip')
    expect(CARD).toContain('跳过')
    expect(CARD).toContain('@click="submit(true)"')
    expect(CARD).toContain('skip')
    expect(CARD).toContain('formatAssumptionNote(current.assumptionNote, current.defaultIfSkipped)')
    expect(CARD).toContain('data-se-clarify-assumption')
    expect(UTILS).toContain('已按默认假设：')
    expect(CARD).toContain('defaultIfSkipped')
  })
})

describe('V-8 · superseded / expired 灰显 + 按钮 disabled + 内容可展开', () => {
  it('四态 badge 中文；非 awaiting 进入 is-inactive 灰显', () => {
    expect(CARD).toContain("superseded: '已作废'")
    expect(CARD).toContain("expired: '已过期'")
    expect(CARD).toContain("resolved: '已确认'")
    expect(CARD).toContain("awaiting_input: '等待你的回复'")
    expect(CARD).toContain("'is-inactive': locked")
    expect(CARD).toContain('data-se-clarify-status')
    expect(CARD_STYLE).toContain('opacity: 0.62')
    expect(CARD_STYLE).toContain('grayscale(0.4)')
  })

  it('按钮 disabled；内容 v-show 保留（不是 v-if 删除）', () => {
    expect(CARD).toContain(':disabled="locked || submitting"')
    expect(CARD).toContain(':disabled="!can_submit"')
    expect(CARD).toContain('v-show="expanded"')
    expect(CARD).toContain('data-se-clarify-body')
    expect(CARD).not.toContain('v-if="locked"')
    expect(STORE).toContain('// 内容（questions/slotPatch/assumptionNote）保留')
  })
})

describe('V-10 · 历史回放可见题干 / 已答卡不重复弹提问板', () => {
  it('时间线状态条外露第一行题干', () => {
    expect(CARD).toContain('se-clarify-status__text')
    expect(CARD).toContain('first_question')
    expect(CARD).toContain('提问：')
  })

  it('Dashboard 处理 clarify_resume：刷新后把已答卡落定为已确认', () => {
    expect(DASH).toContain('clarify_resume')
    expect(DASH).toContain('clarify_store.resolveClarify(card_id)')
  })
})

describe('V-9 · 非阻塞：clarify 卡不碰 composer/发送锁', () => {
  it('clarify 模块零 composer/send_blocked 引用；卡片明示仍可继续发消息', () => {
    for (const source of [CARD, STORE, UTILS, API]) {
      expect(source).not.toContain('ComposerBar')
      expect(source).not.toContain('send_blocked')
      expect(source).not.toContain('composer_')
    }
    expect(CARD).toContain('待确认期间仍可继续发消息')
  })

  it('Dashboard 的 SESSION_BLOCKING 不含 clarify 状态（挂起走 waiting_input，不新增锁）', () => {
    expect(DASH).toContain("const SESSION_BLOCKING = ['planning', 'executing', 'retrying', 'paused']")
    expect(DASH).not.toMatch(/SESSION_BLOCKING[^\n]*awaiting_input/)
  })
})

describe('双仓纪律 · 只 patchCard 不 append 消息 / 零新 WS 事件', () => {
  it('store 只走 patch_card（sessionCards 通道），没有消息写入路径', () => {
    expect(STORE).toContain('cards.patch_card(target, { status })')
    expect(STORE).toContain('card_id_of(task_id)')
    expect(STORE).not.toContain('apply_event')
    expect(STORE).not.toContain('messages.value')
    expect(STORE).not.toContain('messages.push')
    expect(STORE).not.toContain('MESSAGE_APPENDED')
  })

  it('零新 WS 事件 / 不碰 ws/client：clarify 只走 metadata + 双仓端点', () => {
    for (const source of NEW_FILES) {
      expect(source).not.toContain('clarify_request')
      expect(source).not.toContain('run_superseded')
      expect(source).not.toContain("from '@/ws/client'")
    }
    expect(API).toContain('不新增 WS 事件')
  })

  it('不重造评估器 / 不直写记忆 / 不新增 LLM（纯规则前端）', () => {
    for (const source of [UTILS, STORE, CARD]) {
      expect(source).not.toContain('detectDefects')
      expect(source).not.toContain('routeGaps')
      expect(source).not.toContain('global_memories')
      expect(source).not.toContain('openai')
      expect(source).not.toMatch(/\bfetch\(/) // 纯函数/组件只经 api/clarify
    }
  })
})

describe('V-10（源码部分）· 主题变量 / 零新依赖 / 纯函数分层', () => {
  it('颜色走 CSS 变量（无 hex 硬编码），暗/亮由 theme.css 决定', () => {
    expect(CARD_STYLE).toContain('var(--st-waiting')
    expect(CARD_STYLE).toContain('var(--text-3')
    expect(CARD_STYLE).toContain('var(--surface-2')
    expect(CARD_STYLE).not.toMatch(/#[0-9a-fA-F]{3,8}\b/)
  })

  it('不新增第三方依赖：只用 vue/pinia/@ 内部与相对导入', () => {
    for (const source of NEW_FILES) {
      const imports = source.match(/from\s+['"]([^'"]+)['"]/g) ?? []
      for (const line of imports) {
        expect(line).toMatch(/from\s+['"](vue|pinia|@\/|\.\/|\.\.\/|node:)/)
      }
    }
  })

  it('纯函数层零 IO：utils 不 import vue/pinia/api；store 不 import api（提交在组件边界）', () => {
    expect(UTILS).not.toMatch(/from\s+['"](vue|pinia|@\/api)/)
    expect(STORE).not.toContain("from '@/api")
    expect(UTILS).toContain('export function normalizeOther')
    expect(UTILS).toContain('export function buildClarifyPayload')
    expect(UTILS).toContain('export function createResumeGuard')
  })
})