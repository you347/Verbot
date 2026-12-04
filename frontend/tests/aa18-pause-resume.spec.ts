// @vitest-environment happy-dom
/**
 * AA-18 前端门禁：暂停/恢复入口只按真实任务状态显示，状态文案不冒充执行中。
 * 说明：这是接线静态检查；真实暂停/恢复由 Python checkpoint E2E 覆盖。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const repo = resolve(__dirname, '..', '..')
const read = (...parts: string[]): string => readFileSync(resolve(repo, ...parts), 'utf8')

describe('AA-18 暂停/恢复前端接线', () => {
  const card = read('frontend', 'src', 'components', 'workbench', 'TaskCard.vue')
  const dashboard = read('frontend', 'src', 'views', 'Dashboard.vue')
  const panel = read('frontend', 'src', 'components', 'workbench', 'ConversationPanel.vue')
  const status = read('frontend', 'src', 'utils', 'status.ts')
  const topbar = read('frontend', 'src', 'components', 'workbench', 'SessionTopBar.vue')

  it('TaskCard 只在 can_pause / can_resume 时显示对应按钮', () => {
    expect(card).toContain('data-aa18-pause')
    expect(card).toContain('data-aa18-resume')
    expect(card).toContain('v-if="can_pause"')
    expect(card).toContain('v-if="can_resume"')
    expect(card).toContain("emit('pause')")
    expect(card).toContain("emit('resume')")
  })

  it('Dashboard 按 executing/retrying 可暂停、paused 可恢复', () => {
    expect(dashboard).toContain('pauseTask_api')
    expect(dashboard).toContain('resumeTask_api')
    expect(dashboard).toContain("['executing', 'retrying']")
    expect(dashboard).toContain("=== 'paused'")
    expect(dashboard).toContain('@pause="handle_pause"')
    expect(dashboard).toContain('@resume="handle_resume"')
  })

  it('ConversationPanel 透传 can_pause/can_resume 与事件', () => {
    expect(panel).toContain(':can_pause="can_pause"')
    expect(panel).toContain(':can_resume="can_resume"')
    expect(panel).toContain('@pause="emit(\'pause\')"')
    expect(panel).toContain('@resume="emit(\'resume\')"')
  })

  it('状态元数据把 paused 显示为「已暂停」，不标成执行中', () => {
    expect(status).toContain("paused: { color: 'var(--st-waiting)'")
    expect(status).toContain("label: '已暂停'")
    expect(topbar).toContain("case 'paused'")
    expect(topbar).toContain("label: '已暂停'")
  })
})