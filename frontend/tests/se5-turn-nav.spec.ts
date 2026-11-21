/**
 * 本文件用途：SE-5 轮次导航源码门禁（readFileSync + regex，不 import .vue）。
 * 依据：SE-5 卡动作 4/6 —— data-round/data-message-id 锚点、scrollIntoView smooth + flash 1.2s、
 *       isJumping 锁（scrollend/600ms）、±80px 吸底、新消息计数、键盘逐轮、不偷滚动焦点。
 * 与 SE-4 minimap 的协同：锚点属性同一套；minimap 消费 data-round/data-message-id（见 SE-4 设计 §7.2）。
 * 注：任务详情整页（Tasks.vue / /tasks/:task_id）已按主控指令下线，所有对话集中在会话页；
 *     旧链接重定向到工作台 ?task= 抽屉。本文件把「整页零残留 + outline 跳转不改路由/不重渲」升级为门禁。
 */
import { existsSync, readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const NAV = readFileSync(new URL('../src/composables/useTurnNav.ts', import.meta.url), 'utf8')
const PANEL = readFileSync(
  new URL('../src/components/workbench/ConversationPanel.vue', import.meta.url),
  'utf8'
)
const ROUTER = readFileSync(new URL('../src/router/index.ts', import.meta.url), 'utf8')
const DASH = readFileSync(new URL('../src/views/Dashboard.vue', import.meta.url), 'utf8')
const CSS = readFileSync(new URL('../src/styles/session.css', import.meta.url), 'utf8')

describe('SE-5 useTurnNav · 锚点与跳转', () => {
  it('按 message-id 寻址（像素只作 DOM 位置），data-round 兜底', () => {
    expect(NAV).toContain('[data-message-id="${anchor.message_id}"]')
    expect(NAV).toContain('[data-round="${anchor.round}"]')
    expect(NAV).toContain('scrollIntoView')
    expect(NAV).toContain("block: 'start'")
    expect(NAV).toContain("reduced_motion() ? 'auto' : 'smooth'")
  })

  it('flash 1.2s + isJumping 锁（scrollend 或 600ms，先到先解锁）', () => {
    expect(NAV).toContain('export const JUMP_FLASH_MS = 1200')
    expect(NAV).toContain('export const JUMP_UNLOCK_MS = 600')
    expect(NAV).toContain('is_jumping.value = true')
    expect(NAV).toContain("el.addEventListener('scrollend'")
    expect(NAV).toContain('window.setTimeout(release_jump, JUMP_UNLOCK_MS)')
    expect(NAV).toContain('if (is_jumping.value || scroll_raf) return')
  })

  it('逐轮 next/prev 与键盘 ↑/↓（可编辑元素/修饰键/弹窗内不抢）', () => {
    expect(NAV).toContain('function next_turn()')
    expect(NAV).toContain('function prev_turn()')
    expect(NAV).toContain("event.key !== 'ArrowUp' && event.key !== 'ArrowDown'")
    expect(NAV).toContain('is_editable_target(event.target)')
    expect(NAV).toContain('event.altKey || event.ctrlKey || event.metaKey || event.shiftKey')
    expect(NAV).toContain("document.querySelector('[aria-modal=\"true\"]')")
    expect(NAV).toContain('event.preventDefault()')
  })
})

describe('SE-5 useTurnNav · stick-to-bottom', () => {
  it('±80px 吸底判定；离底只计数不抢滚动（不偷焦点）', () => {
    expect(NAV).toContain('export const STICK_BOTTOM_PX = 80')
    expect(NAV).toContain('distance_to_bottom(el) <= STICK_BOTTOM_PX')
    expect(NAV).toContain('new_count.value += count - prev_count')
    expect(NAV).toContain('el.scrollTo({ top: el.scrollHeight, behavior: \'auto\' })')
    expect(NAV).toContain('function jump_to_bottom()')
  })

  it('prepend 旧页不计「新消息」：tail 不变/条数增 → 只重建锚点', () => {
    expect(NAV).toContain('tail_key?: () => string | null')
    expect(NAV).toContain('const prepended = !appended && count > prev_count')
    expect(NAV).toContain('if (count <= prev_count) return')
    expect(DASH).toContain('return m ? `${m.id}:${m.created_at}:${m.content.length}` : null')
  })

  it('jumping 期间抑制 scroll 写回', () => {
    expect(NAV).toContain('if (is_jumping.value || scroll_raf) return')
    expect(NAV).toContain('if (!appended || !el || is_jumping.value) return')
  })
})

describe('SE-5 锚点 DOM（ConversationPanel）', () => {
  it('消息节点带 data-message-id / data-round / se-anchor；scroll-margin-top 在 session.css', () => {
    expect(PANEL).toContain(':data-message-id="m.id > 0 ? String(m.id) : undefined"')
    expect(PANEL).toContain(':data-round="round_of(m.task_id)"')
    expect(PANEL).toContain('se-anchor')
    expect(CSS).toContain('scroll-margin-top: var(--se-anchor-offset, 72px)')
  })

  it('滚动容器暴露给 Dashboard（单一导航实现，不在消息组件内再造第二套）', () => {
    expect(PANEL).toContain('defineExpose({ scroll_el: () => stream_ref.value })')
    expect(DASH).toContain('useTurnNav({')
    expect(DASH).toContain('panel_ref.value?.scroll_el?.()')
  })

  it('既有流式跟随（useStreamFollow/跳至最新）保留，不被新导航替换', () => {
    expect(PANEL).toContain('useStreamFollow(stream_ref)')
    expect(PANEL).toContain('class="jump-latest"')
  })
})

describe('SE-5 会话页不新增「整页提示」', () => {
  it('Dashboard/ConversationPanel 无「共 N 轮，用 ↑↓ 切换」类提示', () => {
    expect(DASH).not.toMatch(/共[^\n]{0,20}轮[^\n]{0,20}↑/)
    expect(PANEL).not.toMatch(/共[^\n]{0,20}轮[^\n]{0,20}↑/)
    expect(DASH + PANEL).not.toContain('↑ ↓ 切换')
  })

  it('任务详情整页已下线：Tasks.vue 删除 + /tasks/:task_id 改重定向（不复活整页）', () => {
    expect(existsSync(new URL('../src/views/Tasks.vue', import.meta.url))).toBe(false)
    expect(ROUTER).not.toContain('views/Tasks.vue')
    // 路由名保留以兼容仍按命名路由跳转的入口，但已是 redirect，不再挂载整页组件
    expect(ROUTER).toContain("name: 'task_detail'")
    expect(ROUTER).toMatch(/name: 'task_detail'[\s\S]{0,160}redirect:/)
    expect(ROUTER).toContain("query: { task: String(to.params.task_id) }")
  })

  it('outline 跳转复用同一锁与 flash：jump_to_task 寻址 data-task-id，不改路由/不增删 DOM', () => {
    expect(NAV).toContain('function jump_to_task(task_id: number, round?: number): boolean')
    expect(NAV).toContain('el.querySelector<HTMLElement>(`[data-task-id="${task_id}"]`)')
    expect(NAV).toContain('return jump_to_node(node, round ?? current_round.value)')
    // jump_to_node 只做 flash + scrollIntoView，无 replaceChildren / innerHTML / 路由写回
    expect(NAV).not.toContain('replaceChildren')
    expect(NAV).not.toContain('innerHTML')
    expect(NAV).not.toContain('router.')
  })

  it('新消息浮标 + 1.2s 高亮样式存在（视觉出口）', () => {
    expect(DASH).toContain('data-se-new-badge')
    expect(DASH).toContain('{{ new_count }} 条新消息')
    expect(CSS).toContain('@keyframes se-anchor-flash')
    expect(CSS).toContain('animation: se-anchor-flash 1.2s')
    expect(CSS).toContain('prefers-reduced-motion')
  })
})