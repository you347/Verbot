// @vitest-environment happy-dom
/**
 * 本文件用途：右侧「任务追踪」P0-A 导航门禁。
 * 覆盖：
 *   1. 默认三层（概览 / 过程 / 证据），三层 tab 不显示计数；概览默认可见；
 *   2. 过程层 = 既有「运行」Trace + 既有「上下文」（上下文在 Trace 下方）；
 *   3. 证据层 = 既有「变更 + 验证 + 产物」三块按顺序同屏；v-show 保留 DOM；
 *   4. 既有 data-wb5-trace / data-r11-* 选择器仍留在文档中；
 *   5. 经典六标签作为兼容开关：切换后恢复六 tab 与计数，再切回三层；
 *   6. 键盘切换、操作区常驻、420px 源码门禁。
 * 边界：事件为 FIXTURE（手工构造的契约样本）；只 mock GET /tasks/{id}/events，不碰网络。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { cleanup, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useEventTraceStore } from '@/stores/eventTrace'
import { pinia } from '@/stores/pinia'
import type { EventItem, EventPageData } from '@/api/events'
import type { TaskUsageData } from '@/api/taskUsage'
import type { OutputItem } from '@/api/resource'
import type { WorkbenchStep, WorkbenchTaskHeader } from '@/components/workbench/types'
import TaskTrackerZone from '@/react/tracker/TaskTrackerZone'

const events_mock = vi.hoisted(() => ({ listTaskEvents: vi.fn() }))
const usage_mock = vi.hoisted(() => ({ getTaskUsage: vi.fn() }))

vi.mock('@/api/events', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/events')>()
  return { ...actual, listTaskEvents: events_mock.listTaskEvents }
})

vi.mock('@/api/taskUsage', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/taskUsage')>()
  return { ...actual, getTaskUsage: usage_mock.getTaskUsage }
})

/* -------------------------------------------------------------------------- */
/* FIXTURE                                                                     */
/* -------------------------------------------------------------------------- */

const CLASSIC_MODE_KEY = 'verbot.tracker.classic_mode'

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

/** 成本块 mock 数据（契约样本；避免测试里发起真实 /usage/tasks 请求） */
function usage(): TaskUsageData {
  return {
    task_id: 7,
    token_budget: null,
    input_tokens: 150,
    output_tokens: 50,
    llm_calls: 2,
    estimated_rows: 0,
    average_input_tokens: 75,
    cached_input_tokens: null,
    cache_creation_input_tokens: null,
    cache_reported_rows: 0,
    cache_hit_rate: null,
    tool_calls: 0,
    tool_success: 0,
    tool_failed: 0,
    duplicate_tool_calls: 0,
    recent_median_input_tokens: null,
    first_input_tokens: null,
    last_input_tokens: null,
    input_growth_per_turn: null,
    top_calls: [],
    runs: [],
    by_model: []
  }
}

/* -------------------------------------------------------------------------- */
/* 挂载底座                                                                    */
/* -------------------------------------------------------------------------- */

/** React 更新是微任务/宏任务混合：统一切到一个宏任务，等价于原来的一次 nextTick */
function nextTick(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0))
}

/** happy-dom（vitest 环境）未暴露 localStorage 时，用同语义内存实现补上（真实浏览器仍是原生存储） */
function install_storage(): Storage {
  const map = new Map<string, string>()
  const fake: Storage = {
    getItem: (key: string) => map.get(key) ?? null,
    setItem: (key: string, value: string) => {
      map.set(key, String(value))
    },
    removeItem: (key: string) => {
      map.delete(key)
    },
    clear: () => {
      map.clear()
    },
    key: (index: number) => Array.from(map.keys())[index] ?? null,
    get length() {
      return map.size
    }
  }
  Object.defineProperty(window, 'localStorage', { configurable: true, value: fake })
  return fake
}

beforeEach(() => {
  fixture_seq = 0
  install_storage()
  window.localStorage.removeItem(CLASSIC_MODE_KEY)
  // 追踪面板复用全局 pinia 里的事件流：每个用例前清掉本任务的流，避免串场
  useEventTraceStore(pinia).reset(7)
  events_mock.listTaskEvents.mockReset()
  events_mock.listTaskEvents.mockResolvedValue(page([]))
  usage_mock.getTaskUsage.mockReset()
  usage_mock.getTaskUsage.mockResolvedValue(usage())
})

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  window.localStorage.removeItem(CLASSIC_MODE_KEY)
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
  on_stop?: () => void
}

function mount_panel(overrides: Partial<TrackerProps> = {}): void {
  const { on_stop, ...props } = overrides
  render(
    <TaskTrackerZone
      task={task()}
      steps={[]}
      outputs={[]}
      outputs_error=""
      can_stop={false}
      can_retry={false}
      loading={false}
      {...props}
      onStop={on_stop}
    />
  )
}

function tabs(): HTMLButtonElement[] {
  return Array.from(document.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
}

function layer_tab(key: string): HTMLButtonElement {
  const el = document.querySelector<HTMLButtonElement>(`[data-wb-layer="${key}"]`)
  if (!el) throw new Error(`缺少层 tab：${key}`)
  return el
}

function classic_tab(key: string): HTMLButtonElement {
  const el = document.querySelector<HTMLButtonElement>(`[data-wb-tab="${key}"]`)
  if (!el) throw new Error(`缺少经典 tab：${key}`)
  return el
}

function panel(key: string): HTMLElement {
  const el = document.querySelector<HTMLElement>(`[data-wb-panel="${key}"]`)
  if (!el) throw new Error(`缺少面板：${key}`)
  return el
}

function visible(el: HTMLElement): boolean {
  return el.style.display !== 'none'
}

function count_of(key: string): string {
  return document.querySelector(`[data-wb-tab="${key}"] .tab__count`)?.textContent?.trim() ?? ''
}

async function click_layer(key: string): Promise<void> {
  layer_tab(key).click()
  await nextTick()
}

async function click_classic(key: string): Promise<void> {
  classic_tab(key).click()
  await nextTick()
}

/* -------------------------------------------------------------------------- */
/* 1. 默认三层 + 可访问性                                                      */
/* -------------------------------------------------------------------------- */

describe('右栏 P0-A · 默认三层与可访问性', () => {
  it('默认三层：tab 为 概览/过程/证据，且不显示任何计数', async () => {
    mount_panel()
    expect(tabs().map((btn) => btn.querySelector('.tab__label')?.textContent)).toEqual([
      '概览',
      '过程',
      '证据'
    ])
    expect(document.querySelectorAll('[role="tab"] .tab__count')).toHaveLength(0)
    expect(document.querySelector('[role="tablist"]')).not.toBeNull()

    expect(layer_tab('overview').getAttribute('aria-selected')).toBe('true')
    expect(layer_tab('overview').getAttribute('tabindex')).toBe('0')
    expect(layer_tab('overview').getAttribute('aria-controls')).toBe('tracker-panel-overview')
    expect(layer_tab('process').getAttribute('aria-controls')).toContain('tracker-panel-run')
    expect(layer_tab('process').getAttribute('aria-controls')).toContain('tracker-panel-context')
    expect(layer_tab('evidence').getAttribute('aria-controls')).toContain('tracker-panel-changes')

    expect(panel('overview').getAttribute('role')).toBe('tabpanel')
    expect(panel('overview').getAttribute('aria-labelledby')).toBe('tracker-tab-overview')
    expect(visible(panel('overview'))).toBe(true)
    for (const key of ['run', 'context', 'changes', 'verify', 'outputs']) {
      expect(visible(panel(key))).toBe(false)
    }
    expect(panel('overview').textContent).toContain('步骤统计')
    expect(panel('overview').textContent).toContain('预算')

    // 成本块：概览层预算之后（llm_usage 真实用量；测试已 mock，不碰网络）
    await vi.waitFor(() =>
      expect(panel('overview').querySelector('[data-usage-state="data"]')).not.toBeNull()
    )
    const cost = panel('overview').querySelector<HTMLElement>('[data-wb-usage]')
    const budget_sect = panel('overview').querySelector<HTMLElement>('[data-wb-budget]')
    expect(cost?.textContent).toContain('成本')
    expect(cost?.textContent).toContain('未设预算')
    expect(
      budget_sect!.compareDocumentPosition(cost!) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
  })

  it('既有 data-wb5-trace 仍在文档中（v-show 不销毁），且运行段含事件 Trace', () => {
    mount_panel()
    const trace = document.querySelector('[data-wb5-trace]')
    expect(trace).not.toBeNull()
    expect(panel('run').contains(trace)).toBe(true)
    expect(panel('run').textContent).toContain('事件 Trace')
    expect(panel('run').textContent).toContain('任务事件流（只读）')
    // 三层模式下「过程」tab 控制运行 + 上下文
    expect(panel('run').getAttribute('aria-labelledby')).toBe('tracker-tab-process')
    expect(panel('context').getAttribute('aria-labelledby')).toBe('tracker-tab-process')
  })

  it('键盘：ArrowRight 依次切到过程/证据并把焦点交给新 tab；Home/End 首尾', async () => {
    mount_panel()
    layer_tab('overview').focus()
    layer_tab('overview').dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })
    )
    await nextTick()
    expect(layer_tab('process').getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement).toBe(layer_tab('process'))
    expect(visible(panel('run'))).toBe(true)

    layer_tab('process').dispatchEvent(new KeyboardEvent('keydown', { key: 'End', bubbles: true }))
    await nextTick()
    expect(layer_tab('evidence').getAttribute('aria-selected')).toBe('true')

    layer_tab('evidence').dispatchEvent(new KeyboardEvent('keydown', { key: 'Home', bubbles: true }))
    await nextTick()
    expect(layer_tab('overview').getAttribute('aria-selected')).toBe('true')
  })
})

/* -------------------------------------------------------------------------- */
/* 2. 过程层：Trace + 上下文                                                    */
/* -------------------------------------------------------------------------- */

describe('右栏 P0-A · 过程层', () => {
  it('过程层同时显示运行 Trace 与上下文，上下文在 Trace 下方', async () => {
    mount_panel()
    await click_layer('process')

    expect(visible(panel('run'))).toBe(true)
    expect(visible(panel('context'))).toBe(true)
    expect(visible(panel('overview'))).toBe(false)
    expect(panel('run').textContent).toContain('事件 Trace')
    expect(panel('context').textContent).toContain('上下文')

    // DOM 顺序：运行段在上下文之前
    expect(
      panel('run').compareDocumentPosition(panel('context')) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()

    const text = panel('context').textContent ?? ''
    expect(text).toContain('写手 Agent')
    expect(text).toContain('qwen3-coder')
    expect(text).toContain('文档处理')
    expect(text).toContain('C:/ws/demo')
    expect(text).toContain('自主完成')
    expect(text).toContain('开始')
    expect(text).toContain('完成')
  })
})

/* -------------------------------------------------------------------------- */
/* 3. 证据层：变更 + 验证 + 产物                                                */
/* -------------------------------------------------------------------------- */

describe('右栏 P0-A · 证据层', () => {
  it('证据层按「变更 → 验证 → 产物」顺序同屏显示，且保持 v-show DOM', async () => {
    mount_panel({ outputs: [OUTPUT] })
    await click_layer('evidence')

    expect(visible(panel('changes'))).toBe(true)
    expect(visible(panel('verify'))).toBe(true)
    expect(visible(panel('outputs'))).toBe(true)
    expect(visible(panel('overview'))).toBe(false)
    expect(visible(panel('run'))).toBe(false)

    expect(panel('changes').contains(document.querySelector('[data-change-panel]')!)).toBe(true)
    expect(panel('verify').textContent).toContain('本次任务暂无校验证据')
    expect(panel('outputs').textContent).toContain('周报.docx')
    expect(panel('outputs').textContent).toContain('35 KB')

    // v-show：切回概览后节点仍在文档里
    await click_layer('overview')
    expect(document.querySelector('[data-change-panel]')).not.toBeNull()
  })
})

/* -------------------------------------------------------------------------- */
/* 4. R-11 校验证据选择器仍可用                                                 */
/* -------------------------------------------------------------------------- */

describe('右栏 P0-A · 既有 R-11 选择器', () => {
  it('verification_result 事件仍渲染 data-r11-trace-reason / evidence', async () => {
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

    await vi.waitFor(() =>
      expect(document.querySelector('[data-r11-trace-reason]')).not.toBeNull()
    )
    expect(document.querySelector('[data-r11-trace-reason]')?.textContent).toContain('回读一致')
    expect(document.querySelector('[data-r11-trace-evidence]')?.textContent).toContain(
      '<ws>/周报.docx'
    )

    await click_layer('evidence')
    expect(panel('verify').querySelector('[data-wb-verify-steps]')?.textContent).toContain(
      '写入周报'
    )
  })
})

/* -------------------------------------------------------------------------- */
/* 5. 经典六标签兼容模式                                                        */
/* -------------------------------------------------------------------------- */

describe('右栏 P0-A · 经典六标签兼容', () => {
  it('切换按钮恢复六个 tab 与计数，再切回三层时计数消失', async () => {
    mount_panel({ outputs: [OUTPUT] })
    const toggle = document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')
    expect(toggle).not.toBeNull()
    expect(toggle?.getAttribute('aria-pressed')).toBe('false')
    expect(toggle?.textContent?.trim()).toBe('六标签')

    toggle?.click()
    await nextTick()

    expect(tabs().map((btn) => btn.querySelector('.tab__label')?.textContent)).toEqual([
      '概览',
      '运行',
      '变更',
      '验证',
      '产物',
      '上下文'
    ])
    expect(count_of('run')).toBe('0')
    expect(count_of('verify')).toBe('0')
    expect(count_of('outputs')).toBe('1')
    expect(document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')?.getAttribute('aria-pressed')).toBe('true')
    expect(document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')?.textContent?.trim()).toBe('三层')

    // 六标签模式仍按原行为切段；成本块仍在概览（DOM 常驻）
    expect(panel('overview').querySelector('[data-wb-usage]')?.textContent).toContain('成本')
    await click_classic('outputs')
    expect(visible(panel('outputs'))).toBe(true)
    expect(visible(panel('overview'))).toBe(false)

    // 切回三层：回到安全默认「概览」，计数不再出现
    document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')?.click()
    await nextTick()
    expect(tabs().map((btn) => btn.querySelector('.tab__label')?.textContent)).toEqual([
      '概览',
      '过程',
      '证据'
    ])
    expect(document.querySelectorAll('[role="tab"] .tab__count')).toHaveLength(0)
    expect(layer_tab('overview').getAttribute('aria-selected')).toBe('true')
  })
})

/* -------------------------------------------------------------------------- */
/* 6. 操作区 + 宽度源码门禁                                                     */
/* -------------------------------------------------------------------------- */

describe('右栏 P0-A · 操作区与宽度', () => {
  it('切层后停止/重试/改计划仍在（tab 之外常驻），点击照常发出事件', async () => {
    const on_stop = vi.fn()
    mount_panel({ can_stop: true, can_retry: true, on_stop })

    await click_layer('evidence')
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
    const tracker = readFileSync(resolve(process.cwd(), 'src/styles/tracker.css'), 'utf8')
    const dashboard = readFileSync(resolve(process.cwd(), 'src/views/Dashboard.vue'), 'utf8')
    expect(tracker).toContain('width: 420px')
    expect(tracker).toContain('width: min(420px, 92vw)')
    expect(dashboard).toContain('width: min(420px, 92vw)')
    expect(dashboard).not.toContain('min(380px, 92vw)')
  })
})