// @vitest-environment happy-dom
/**
 * 本文件用途：右侧「任务追踪」五段证据面（Wave 1 Lane B）门禁。
 * 覆盖：
 *   1. 默认「概览」，tab 为可访问的 button + role=tab/tablist/tabpanel（aria 关联、tabindex、键盘切换）；
 *   2. 切换运行 / 验证 / 产物 / 上下文：各段可见性正确，且 v-show 保留 DOM
 *      （既有 data-wb5-trace 在非当前段仍留在文档里，不破坏旧选择器）；
 *   3. 验证段空态「本次任务暂无写后校验证据」；有 canonical verification 事件时只展示真实证据；
 *   4. 产物段列表 / 空态 / 错误态；
 *   5. 上下文字段（Agent / 模型 / 技能 / 工作区 / 命令模式 / 开始 / 完成），缺失显示「—」；
 *   6. 数量徽标取真实计数（运行=trace_items、验证=verification、产物=outputs），0 也显示；
 *   7. 操作区常驻 tab 之外，切段后停止/重试/改计划仍可点。
 * 边界：事件为 FIXTURE（手工构造的契约样本）；只 mock GET /tasks/{id}/events，不碰网络。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { EventItem, EventPageData } from '@/api/events'
import type { OutputItem } from '@/api/resource'
import type { WorkbenchStep, WorkbenchTaskHeader } from '@/components/workbench/types'

const events_mock = vi.hoisted(() => ({ listTaskEvents: vi.fn() }))

vi.mock('@/api/events', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/events')>()
  return { ...actual, listTaskEvents: events_mock.listTaskEvents }
})

import TaskTrackerPanel from '@/components/workbench/TaskTrackerPanel.vue'

/* -------------------------------------------------------------------------- */
/* FIXTURE                                                                     */
/* -------------------------------------------------------------------------- */

let fixture_seq = 0

/** FIXTURE：canonical 事件样本（非真实后端数据） */
function evt(type: string, payload: Record<string, unknown>): EventItem {
  fixture_seq += 1
  return {
    event_id: `evt-tabs-${String(fixture_seq).padStart(8, '0')}`,
    stream_id: 'task:7',
    seq: fixture_seq,
    type,
    actor: 'python',
    task_id: 7,
    occurred_at: `2026-12-01T09:00:${String(fixture_seq).padStart(2, '0')}`,
    payload
  }
}

function page(events: EventItem[]): EventPageData {
  return { events, next_cursor: null }
}

function task(overrides: Partial<WorkbenchTaskHeader> = {}): WorkbenchTaskHeader {
  return {
    id: 7,
    title: '生成周报',
    status: 'running',
    command_mode: 'goal',
    workspace_path: 'C:/ws/demo',
    agent_name: '写手 Agent',
    model_name: 'qwen3-coder',
    skills: [{ id: 1, skill_code: 'office_docx', name: '文档处理' }],
    started_at: '2026-12-01T09:00:00',
    completed_at: null,
    token_budget: 1000,
    tokens_used: 200,
    budget_exceeded: false,
    ...overrides
  }
}

const STEP: WorkbenchStep = {
  id: 11,
  step_order: 1,
  description: '写入周报',
  tool_used: 'office_docx_write',
  status: 'done',
  duration_ms: 1200
}

const OUTPUT: OutputItem = {
  id: 31,
  agent_id: 2,
  task_id: 7,
  file_name: '周报.docx',
  file_type: 'word',
  file_path: 'outputs/周报.docx',
  file_size: 35484,
  is_deleted: false,
  created_at: '2026-12-01T09:05:00'
}

/* -------------------------------------------------------------------------- */
/* 挂载底座                                                                    */
/* -------------------------------------------------------------------------- */

let pinia: Pinia
let app: App<Element> | null = null

beforeEach(() => {
  fixture_seq = 0
  pinia = createPinia()
  setActivePinia(pinia)
  events_mock.listTaskEvents.mockReset()
  events_mock.listTaskEvents.mockResolvedValue(page([]))
})

afterEach(() => {
  app?.unmount()
  app = null
  document.body.replaceChildren()
  vi.clearAllMocks()
})

interface TrackerProps {
  task: WorkbenchTaskHeader | null
  steps: WorkbenchStep[]
  outputs: OutputItem[]
  outputs_error: string
  can_stop: boolean
  can_retry: boolean
  loading: boolean
  /** 停止按钮的根组件事件（验证操作区常驻后仍可点） */
  on_stop?: () => void
}

function mount_panel(overrides: Partial<TrackerProps> = {}): void {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const { on_stop, ...props } = overrides
  app = createApp(TaskTrackerPanel, {
    task: task(),
    steps: [],
    outputs: [],
    outputs_error: '',
    can_stop: false,
    can_retry: false,
    loading: false,
    ...props,
    onStop: on_stop
  })
  app.use(pinia)
  app.mount(host)
}

function tabs(): HTMLButtonElement[] {
  return Array.from(document.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
}

function tab(key: string): HTMLButtonElement {
  const el = document.querySelector<HTMLButtonElement>(`[data-wb-tab="${key}"]`)
  if (!el) throw new Error(`缺少 tab：${key}`)
  return el
}

function panel(key: string): HTMLElement {
  const el = document.querySelector<HTMLElement>(`[data-wb-panel="${key}"]`)
  if (!el) throw new Error(`缺少面板：${key}`)
  return el
}

/** v-show 隐藏即 display:none */
function visible(el: HTMLElement): boolean {
  return el.style.display !== 'none'
}

function count_of(key: string): string {
  return document.querySelector(`[data-wb-tab="${key}"] .tab__count`)?.textContent?.trim() ?? ''
}

async function click_tab(key: string): Promise<void> {
  tab(key).click()
  await nextTick()
}

/* -------------------------------------------------------------------------- */
/* 1. 默认概览 + 可访问性                                                      */
/* -------------------------------------------------------------------------- */

describe('右栏五段证据面 · 默认概览与可访问性', () => {
  it('默认「概览」：tab 依次为 概览/运行/变更/验证/产物/上下文，tablist 语义完整', () => {
    mount_panel()
    expect(tabs().map((btn) => btn.querySelector('.tab__label')?.textContent)).toEqual([
      '概览',
      '运行',
      '变更',
      '验证',
      '产物',
      '上下文'
    ])
    expect(document.querySelector('[role="tablist"]')).not.toBeNull()

    expect(tab('overview').getAttribute('aria-selected')).toBe('true')
    expect(tab('overview').getAttribute('tabindex')).toBe('0')
    expect(tab('overview').getAttribute('aria-controls')).toBe('tracker-panel-overview')
    expect(panel('overview').getAttribute('role')).toBe('tabpanel')
    expect(panel('overview').getAttribute('aria-labelledby')).toBe('tracker-tab-overview')

    // 只有当前段可见，其余段 DOM 常驻但隐藏
    expect(visible(panel('overview'))).toBe(true)
    for (const key of ['run', 'verify', 'outputs', 'context']) {
      expect(visible(panel(key))).toBe(false)
      expect(tab(key).getAttribute('tabindex')).toBe('-1')
    }
    // 概览保留原结构与真实读数
    expect(panel('overview').textContent).toContain('写手 Agent')
    expect(panel('overview').textContent).toContain('步骤统计')
    expect(panel('overview').textContent).toContain('预算')
  })

  it('既有 data-wb5-trace 仍在文档中（v-show 不销毁），且运行段含事件 Trace', () => {
    mount_panel()
    const trace = document.querySelector('[data-wb5-trace]')
    expect(trace).not.toBeNull()
    expect(panel('run').contains(trace)).toBe(true)
    expect(panel('run').textContent).toContain('事件 Trace')
    expect(panel('run').textContent).toContain('canonical 事件')
  })

  it('键盘：ArrowRight 切到下一段并把焦点交给新 tab；Home/End 首尾', async () => {
    mount_panel()
    tab('overview').focus()
    tab('overview').dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })
    )
    await nextTick()
    expect(tab('run').getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(tab('run'))
    expect(visible(panel('run'))).toBe(true)

    tab('run').dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }))
    await nextTick()
    expect(tab('context').getAttribute('aria-selected')).toBe('true')

    tab('context').dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true }))
    await nextTick()
    expect(tab('overview').getAttribute('aria-selected')).toBe('true')
  })
})

/* -------------------------------------------------------------------------- */
/* 2. 切换各段                                                                 */
/* -------------------------------------------------------------------------- */

describe('右栏五段证据面 · 切换运行/验证/产物/上下文', () => {
  it('点击「运行」：切到运行段，概览隐藏，Trace 工具栏与刷新按钮可用', async () => {
    mount_panel()
    await click_tab('run')
    expect(visible(panel('run'))).toBe(true)
    expect(visible(panel('overview'))).toBe(false)
    expect(panel('run').textContent).toContain('刷新')
  })

  it('点击「产物」：产出文件列表与数量徽标来自 outputs', async () => {
    mount_panel({ outputs: [OUTPUT] })
    await click_tab('outputs')
    expect(visible(panel('outputs'))).toBe(true)
    expect(panel('outputs').textContent).toContain('周报.docx')
    expect(panel('outputs').textContent).toContain('35 KB' /* 35484 B 取整 */)
    expect(count_of('outputs')).toBe('1')
  })

  it('产物空态与错误态：空列表明确说明，接口失败原样外露', async () => {
    mount_panel()
    await click_tab('outputs')
    expect(panel('outputs').textContent).toContain('本次任务尚未产生文件。')
    expect(count_of('outputs')).toBe('0')

    app?.unmount()
    document.body.replaceChildren()
    mount_panel({ outputs_error: '产出列表加载失败（500）' })
    await click_tab('outputs')
    expect(panel('outputs').textContent).toContain('产出列表加载失败（500）')
  })
})

/* -------------------------------------------------------------------------- */
/* 3. 验证段                                                                   */
/* -------------------------------------------------------------------------- */

describe('右栏五段证据面 · 验证（写后校验）', () => {
  it('无校验证据：明确空态，徽标显示 0', async () => {
    mount_panel({ steps: [STEP] })
    await click_tab('verify')
    expect(visible(panel('verify'))).toBe(true)
    expect(panel('verify').textContent).toContain('本次任务暂无写后校验证据')
    expect(count_of('verify')).toBe('0')
  })

  it('有 verification_result：只展示该事件卡（标题/状态/原因/证据），并按步骤汇总', async () => {
    events_mock.listTaskEvents.mockResolvedValue(
      page([
        evt('verification_result', {
          step_order: 1,
          tool: 'office_docx_write',
          status: 'verified',
          reason: 'Office 回读一致（段落/表数）',
          evidence: { path: '<ws>/周报.docx', size: 35484 }
        })
      ])
    )
    mount_panel({ steps: [STEP] })

    await vi.waitFor(() => expect(count_of('verify')).toBe('1'))
    await click_tab('verify')

    const text = panel('verify').textContent ?? ''
    expect(text).not.toContain('本次任务暂无写后校验证据')
    expect(text).toContain('写后校验 · office_docx_write')
    expect(text).toContain('通过')
    expect(text).toContain('Office 回读一致')
    expect(text).toContain('<ws>/周报.docx')
    // 按步骤的校验汇总
    expect(panel('verify').querySelector('[data-wb-verify-steps]')?.textContent).toContain(
      '写入周报'
    )
    expect(count_of('run')).toBe('1')
  })
})

/* -------------------------------------------------------------------------- */
/* 4. 上下文字段                                                               */
/* -------------------------------------------------------------------------- */

describe('右栏五段证据面 · 上下文', () => {
  it('展示 Agent / 模型 / 技能 / 工作区 / 命令模式 / 开始与完成时间', async () => {
    mount_panel()
    await click_tab('context')
    const text = panel('context').textContent ?? ''
    expect(text).toContain('写手 Agent')
    expect(text).toContain('qwen3-coder')
    expect(text).toContain('文档处理')
    expect(text).toContain('C:/ws/demo')
    expect(text).toContain('自主完成')
    expect(text).toContain('开始')
    expect(text).toContain('完成')
  })

  it('字段缺失显示「—」（模型/技能/时间），计划优先模式正确', async () => {
    mount_panel({
      task: task({
        command_mode: 'plan',
        model_name: '',
        skills: [],
        started_at: null,
        completed_at: null
      })
    })
    await click_tab('context')
    const dds = Array.from(panel('context').querySelectorAll('dd')).map(
      (dd) => dd.textContent?.trim() ?? ''
    )
    // 模型 / 技能 / 开始 / 完成时间缺失都落成「—」
    expect(dds.filter((value) => value === '—')).toHaveLength(4)
    expect(panel('context').textContent).toContain('计划优先')
  })
})

/* -------------------------------------------------------------------------- */
/* 5. 操作区常驻 + 宽度源码门禁                                                */
/* -------------------------------------------------------------------------- */

describe('右栏五段证据面 · 操作区与宽度', () => {
  it('切段后停止/重试/改计划仍在（tab 之外常驻），点击照常发出事件', async () => {
    const on_stop = vi.fn()
    mount_panel({ can_stop: true, can_retry: true, on_stop })

    await click_tab('verify')
    const acts = document.querySelector('.tracker__acts')
    expect(acts).not.toBeNull()
    expect(acts?.textContent).toContain('停止任务')
    expect(acts?.textContent).toContain('重试任务')
    expect(acts?.textContent).toContain('改计划')
    // 操作区在 tabpanel 之外
    expect(panel('verify').contains(acts)).toBe(false)

    document.querySelector<HTMLButtonElement>('.tracker__acts .act--danger')?.click()
    await nextTick()
    expect(on_stop).toHaveBeenCalledTimes(1)
  })

  it('面板宽 420px，Dashboard 右栏抽屉同步 min(420px, 92vw)', () => {
    const tracker = readFileSync(resolve(process.cwd(), 'src/components/workbench/TaskTrackerPanel.vue'), 'utf8')
    const dashboard = readFileSync(resolve(process.cwd(), 'src/views/Dashboard.vue'), 'utf8')
    expect(tracker).toContain('width: 420px')
    expect(tracker).toContain('width: min(420px, 92vw)')
    expect(dashboard).toContain('width: min(420px, 92vw)')
    expect(dashboard).not.toContain('min(380px, 92vw)')
  })
})