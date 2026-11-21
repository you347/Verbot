/**
 * 本文件用途：SE-5 基座接线源码门禁（readFileSync + regex，不 import .vue）。
 * 依据：SE-5 卡动作 5 —— Dashboard 挂载 TaskDrawer/useTurnNav、queue-bar 挂载点、
 *       ConversationPanel 渲染 TaskCard + 锚点 + clarify 转发；发送锁/PET-33/WS 归一化层零改动（报告 git diff 取证）。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const DASH = readFileSync(new URL('../src/views/Dashboard.vue', import.meta.url), 'utf8')
const PANEL = readFileSync(
  new URL('../src/components/workbench/ConversationPanel.vue', import.meta.url),
  'utf8'
)
const CARDS = readFileSync(new URL('../src/stores/sessionCards.ts', import.meta.url), 'utf8')

describe('SE-5 接线 · Dashboard', () => {
  it('import + 挂载：TaskDrawer / useTurnNav / sessionCards / session.css', () => {
    expect(DASH).toContain("import TaskDrawer from '@/components/workbench/TaskDrawer.vue'")
    expect(DASH).toContain("import { useTurnNav } from '@/composables/useTurnNav'")
    expect(DASH).toContain(
      "import { buildTurnIndex, is_superseded_status, useSessionCardsStore } from '@/stores/sessionCards'"
    )
    expect(DASH).toContain("import '@/styles/session.css'")
    expect(DASH).toContain('useSessionCardsStore()')
    expect(DASH).toContain('<TaskDrawer :task_id="drawer_task_id" @close="close_task_drawer" />')
  })

  it('抽屉由 query ?task= 驱动（replace 非路径级，刷新可恢复）', () => {
    expect(DASH).toContain('route.query.task')
    expect(DASH).toContain('router.replace({ query: { ...route.query, task: String(task_id) } })')
    expect(DASH).toContain('delete query.task')
    expect(DASH).toContain('watch(() => route.query.task, sync_drawer_from_query, { immediate: true })')
    expect(DASH).not.toContain("path: '/tasks/")
  })

  it('queue-bar 扩展点：composer 上方挂载位（SE-7F 即插）', () => {
    const slot = DASH.indexOf('data-se-slot="queue-bar"')
    const composer = DASH.indexOf('<ComposerBar', slot)
    expect(slot).toBeGreaterThan(-1)
    expect(composer).toBeGreaterThan(slot)
  })

  it('发送口径（G3 已由 SE-7F 解锁）：运行中改入队，不再用 send_blocked 拦截', () => {
    expect(DASH).not.toContain(':send_blocked="composer_send_blocked"')
    expect(DASH).toContain('@submit="handle_submit"')
    expect(DASH).toContain('function handle_submit')
    expect(DASH).toContain('enqueue_outbox(text)')
  })

  it('G3 已挂载 Wave3 组件（ClarifyCard 插槽 / QueueBar 挂载 / steer 徽标）', () => {
    expect(DASH).toContain("import ClarifyCard from '@/components/workbench/ClarifyCard.vue'")
    expect(DASH).toContain("import QueueBar from '@/components/workbench/QueueBar.vue'")
    expect(DASH).toContain('<ClarifyCard')
    expect(DASH).toContain('<QueueBar')
    expect(DASH).toContain('@restore-draft="on_queue_restore"')
    expect(DASH).toContain('@resume-flush="flush_outbox"')
    expect(PANEL).toContain('steered_text')
  })
})

describe('SE-5 接线 · ConversationPanel', () => {
  it('任务边界渲染 TaskCard 并转发 open-task / stop / retry', () => {
    expect(PANEL).toContain("import TaskCard from './TaskCard.vue'")
    expect(PANEL).toContain('<TaskCard')
    expect(PANEL).toContain(':turn_title="turn_title_at(idx)"')
    expect(PANEL).toContain('@open-drawer="emit(\'open-task\', $event)"')
    expect(PANEL).toContain("'open-task': [task_id: number]")
    expect(PANEL).toContain('@stop="emit(\'stop\')"')
    expect(PANEL).toContain('@retry="emit(\'retry\')"')
    expect(DASH).toContain('@open-task="open_task_drawer"')
    expect(DASH).toContain('@stop="handle_stop"')
    expect(DASH).toContain('@retry="handle_retry"')
  })

  it('clarify 插槽转发（metadata.clarify 触发，SE-6F 从 Dashboard 即插）', () => {
    expect(PANEL).toContain('clarify_by_task')
    expect(PANEL).toContain("meta?.clarify != null")
    expect(PANEL).toContain("$slots['task-clarify']")
    expect(PANEL).toContain('name="task-clarify"')
    expect(PANEL).toContain(':clarify="clarify_of(m.task_id)"')
  })
})

describe('SE-5 双仓纪律', () => {
  it('任务事件只 patch 不 append：sessionCards 不写 messages', () => {
    expect(CARDS).not.toContain('messages.value.push')
    expect(CARDS).not.toContain('messages.push')
    expect(CARDS).toContain("case 'MESSAGE_APPENDED':")
    expect(CARDS).toContain('return state')
  })

  it('restoreFromSnapshot 无 messages 入参（结构上禁止从消息反推任务态）', () => {
    expect(CARDS).toContain('export function restoreFromSnapshot(snapshot: CardsSnapshot): CardsState')
    const body = CARDS.slice(
      CARDS.indexOf('export function restoreFromSnapshot'),
      CARDS.indexOf('/* ------------------------------ Pinia 包装')
    )
    expect(body).not.toContain('messages')
  })

  it('扩展 patch 通道签名存在（Wave3 clarify/queue 复用）', () => {
    expect(CARDS).toContain('export function patchCard(state: CardsState, card_id: string, patch: CardPatch): CardsState')
    expect(CARDS).toContain('function patch_card(card_id: string, patch: CardPatch): void')
  })
})