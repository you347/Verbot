/**
 * 本文件用途：SE-7F QueueBar 源码门禁（vitest 禁 import .vue → readFileSync + regex）。
 * 依据：SE-7F 卡动作 2 —— composer 上方浮层 / 30vh / >5 折叠 / ⠿+∧+✎+🗑 /
 *       disabled+tooltip / 5s undo / 拖拽暂停 flush / 键盘 / 空高度 0 / 零位移 / role=list / Tab。
 * 说明：本文件是静态门禁，不是浏览器/真壳证据；零位移与真机外观由主控 G3 复核。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const RAW_COMPONENT = readFileSync(
  new URL('../src/components/workbench/QueueBar.vue', import.meta.url),
  'utf8'
)
/** 去掉注释再断言（模板注释/文件头说明不算实现；负向门禁只看真实代码） */
const COMPONENT = RAW_COMPONENT.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '')
const CSS = readFileSync(new URL('../src/styles/queue.css', import.meta.url), 'utf8')

describe('QueueBar · 位置与零位移（绝对浮层，不参与文档流）', () => {
  it('composer 上方绝对定位：bottom=100%+8px、max-height 30vh、可滚', () => {
    expect(CSS).toContain('.se-queue-bar {')
    expect(CSS).toContain('position: absolute')
    expect(CSS).toContain('bottom: calc(100% + 8px)')
    expect(CSS).toContain('max-height: 30vh')
    expect(CSS).toContain('overflow-y: auto')
  })

  it('挂载位自身 position:relative 且恒 0 高度（不改共享 .wb__composer 类）', () => {
    const slot_rule = CSS.slice(CSS.indexOf('.se-queue-slot {'), CSS.indexOf('/* 队列条'))
    expect(slot_rule).toContain('position: relative')
    expect(slot_rule).toContain('height: 0')
    expect(CSS).not.toContain('.wb__composer')
  })

  it('空队列不渲染（v-if items.length）→ 高度 0；组件不写 scrollTop / 不锚点跳转', () => {
    expect(COMPONENT).toContain('v-if="items.length"')
    expect(COMPONENT).not.toContain('v-show="items.length"')
    expect(COMPONENT).not.toContain('scrollTop')
    expect(COMPONENT).not.toContain('scrollIntoView')
    expect(COMPONENT).not.toContain("querySelector('.stream')")
  })

  it('z-index 20（低于 menu-scrim 79 / PET 浮窗，不盖抽屉层级 40）', () => {
    expect(CSS).toContain('z-index: 20')
    const rule = CSS.slice(CSS.indexOf('.se-queue-bar {'), CSS.indexOf('.se-queue-bar__head'))
    const match = /z-index:\s*(\d+)/.exec(rule)
    expect(match).not.toBeNull()
    expect(Number(match?.[1])).toBeLessThan(79)
  })
})

describe('QueueBar · 列表与折叠', () => {
  it('>5 项折叠「还有 N 条」，展开后可「收起」', () => {
    expect(COMPONENT).toContain('max_visible: 5')
    expect(COMPONENT).toContain('hidden_count')
    expect(COMPONENT).toContain('还有 ${hidden_count} 条')
    expect(COMPONENT).toContain("'收起'")
    expect(COMPONENT).toContain('v-if="hidden_count > 0"')
  })

  it('每项：⠿ 拖拽柄 + 单行截断文本（ellipsis）', () => {
    expect(COMPONENT).toContain('⠿')
    expect(COMPONENT).toContain('draggable="true"')
    expect(COMPONENT).toContain('se-queue-bar__drag')
    expect(CSS).toContain('white-space: nowrap')
    expect(CSS).toContain('text-overflow: ellipsis')
  })
})

describe('QueueBar · 3 按钮（∧/✎/🗑）disabled + tooltip', () => {
  it('∧ steer：idle disabled + 「当前无运行中任务」；steering → 「取消插话」', () => {
    expect(COMPONENT).toContain('∧')
    expect(COMPONENT).toContain('steer_button_disabled(item)')
    expect(COMPONENT).toContain("return '取消插话'")
    expect(COMPONENT).toContain("return '当前无运行中任务'")
    expect(COMPONENT).toContain(':title="steer_title(item)"')
  })

  it('✎ recall：只 queued 可用；injected/sent disabled + 「撤回至输入框（保留附件与引用）」', () => {
    expect(COMPONENT).toContain('✎')
    expect(COMPONENT).toContain('function can_recall')
    expect(COMPONENT).toContain("return item.status === 'queued'")
    expect(COMPONENT).toContain('撤回至输入框（保留附件与引用）')
    expect(COMPONENT).toContain(':disabled="!can_recall(item)"')
    expect(COMPONENT).toContain(':title="recall_title(item)"')
  })

  it('🗑 delete：立即移除 + 5s undo（无二次确认）', () => {
    expect(COMPONENT).toContain('🗑')
    expect(COMPONENT).toContain('UNDO_MS = 5000')
    expect(COMPONENT).toContain('queue.drop(item.queueId)')
    expect(COMPONENT).toContain('queue.purge_drop')
    expect(COMPONENT).toContain('queue.undo_drop')
    expect(COMPONENT).toContain('撤销')
    expect(COMPONENT).toContain('5 秒内有效')
    expect(COMPONENT).not.toContain('ElMessageBox')
    expect(COMPONENT).not.toContain('confirm(')
  })

  it('undo 恢复原 seq（store undoDropped 保 seq；组件只清计时器）', () => {
    expect(COMPONENT).toContain('undo_id')
    expect(COMPONENT).toContain('on_undo')
    expect(COMPONENT).toContain('clearTimeout(undo_timer)')
  })
})

describe('QueueBar · 拖拽暂停 flush / 键盘', () => {
  it('dragstart 锁 isReordering → release 解锁并按新序 reorder', () => {
    expect(COMPONENT).toContain('queue.set_reordering(true)')
    expect(COMPONENT).toContain('queue.set_reordering(false)')
    expect(COMPONENT).toContain('queue.reorder(queued_ids)')
    expect(COMPONENT).toContain('@dragstart="on_drag_start(item, $event)"')
    expect(COMPONENT).toContain('@dragend="on_drag_end"')
    expect(COMPONENT).toContain('@dragover.prevent="on_drag_over(item)"')
    expect(COMPONENT).toContain('@drop.prevent="commit_drag"')
  })

  it('键盘：composer 空 ↑ 撤回最后一条 / Esc 取消最新 steering / Ctrl+↑↓ 移动选中项', () => {
    expect(COMPONENT).toContain('handle_keydown(event: KeyboardEvent, composer_empty: boolean)')
    expect(COMPONENT).toContain("event.key === 'ArrowUp'")
    expect(COMPONENT).toContain("event.key === 'Escape'")
    expect(COMPONENT).toContain('event.ctrlKey || event.metaKey')
    expect(COMPONENT).toContain('on_recall(queued[queued.length - 1])')
    expect(COMPONENT).toContain('queue.cancel_steer(latest.queueId)')
    expect(COMPONENT).toContain('queue.reorder(ids)')
    expect(COMPONENT).toContain('defineExpose({ handle_keydown })')
  })
})

describe('QueueBar · a11y / 状态文案 / 边界纪律', () => {
  it('role=list + listitem + aria-label 含 seq/status；按钮为原生 button（Tab 可聚焦）', () => {
    expect(COMPONENT).toContain('role="list"')
    expect(COMPONENT).toContain('role="listitem"')
    expect(COMPONENT).toContain(':aria-label="item_aria(item, index)"')
    expect(COMPONENT).toContain('队列序号 ${item.seq}')
    expect(COMPONENT).toContain('status_label(item.status)')
    expect((COMPONENT.match(/<button/g) ?? []).length).toBeGreaterThanOrEqual(3)
    expect(COMPONENT).not.toContain('tabindex="-1"')
  })

  it('run fail/cancel：队列保留 + 「任务已停止，N 条待发送」+ 手动继续', () => {
    expect(COMPONENT).toContain("['error', 'failed', 'cancelled']")
    expect(COMPONENT).toContain('任务已停止，${queued_count')
    expect(COMPONENT).toContain('条待发送')
    expect(COMPONENT).toContain('继续发送')
    expect(COMPONENT).toContain("emit('resume-flush')")
  })

  it('临界区 pending「将在当前步骤后生效」；APPLIED badge「已插话·第N步」', () => {
    expect(COMPONENT).toContain('STEER_PENDING_NOTE')
    expect(COMPONENT).toContain('已插话·第')
    expect(COMPONENT).toContain('item.injectedAt')
  })

  it('稳定 queueId 做 key（禁数组 index）；不 append 消息 / 不碰 WS 与 sessionCards', () => {
    expect(COMPONENT).toContain(':key="item.queueId"')
    expect(COMPONENT).not.toContain(':key="index"')
    expect(COMPONENT).not.toContain('messages.push')
    expect(COMPONENT).not.toContain("from '@/ws/")
    expect(COMPONENT).not.toContain('sessionCards')
    expect(COMPONENT).not.toContain('appendMessage')
  })

  it('颜色走既有 CSS 变量（暗/亮跟随），不新增主题硬编码体系', () => {
    expect(CSS).toContain('var(--surface-elevated')
    expect(CSS).toContain('var(--text,')
    expect(CSS).toContain('var(--border,')
    expect(CSS).toContain('var(--st-waiting')
    expect(CSS).toContain('var(--st-running')
    expect(CSS).not.toContain('prefers-color-scheme')
  })
})