// @vitest-environment happy-dom
/**
 * 本文件用途：右侧「任务追踪」P0-A 门禁。
 * 覆盖：
 *   1. 默认三层（概览/过程/证据）且不显示无意义计数；
 *   2. 常驻任务头：标题 / 状态徽标 / 模式 / 工作区（title 全量）/ 进度条；
 *   3. 关注聚合卡只在真实问题时出现：失败步骤点击切到过程层并滚动高亮；
 *      验证未通过点击切到证据层并滚动验证区；预算/等待确认用真实字段；
 *   4. 无问题时整块隐藏（无占位）；
 *   5. 经典六标签切换持久化到 localStorage，重新挂载后恢复；切换回安全默认概览；
 *   6. 操作区常驻 tab 之外；空任务明确空态。
 * 边界：事件/变更响应为 FIXTURE（手工构造的契约样本）；只 mock API，不碰网络。
 */
import { cleanup, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useEventTraceStore } from '@/stores/eventTrace'
import { pinia } from '@/stores/pinia'
import type { EventItem, EventPageData } from '@/api/events'
import type { TaskChangesSummary } from '@/api/changeEvidence'
import type { TaskUsageData } from '@/api/taskUsage'
import type { OutputItem } from '@/api/resource'
import type { WorkbenchStep, WorkbenchTaskHeader } from '@/components/workbench/types'
import TaskTrackerZone from '@/react/tracker/TaskTrackerZone'

const events_mock = vi.hoisted(() => ({ listTaskEvents: vi.fn() }))
const changes_mock = vi.hoisted(() => ({ getTaskChanges: vi.fn(), getTaskChangeSet: vi.fn() }))
const usage_mock = vi.hoisted(() => ({ getTaskUsage: vi.fn() }))

vi.mock('@/api/events', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/events')>()
  return { ...actual, listTaskEvents: events_mock.listTaskEvents }
})

vi.mock('@/api/changeEvidence', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/changeEvidence')>()
  return {
    ...actual,
    getTaskChanges: changes_mock.getTaskChanges,
    getTaskChangeSet: changes_mock.getTaskChangeSet
  }
})

vi.mock('@/api/taskUsage', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/taskUsage')>()
  return { ...actual, getTaskUsage: usage_mock.getTaskUsage }
})

/* -------------------------------------------------------------------------- */
/* FIXTURE                                                                     */
/* -------------------------------------------------------------------------- */

const CLASSIC_MODE_KEY = 'verbot.tracker.classic_mode'
const TASK_ID = 7

let fixture_seq = 0
let scroll_spy: ReturnType<typeof vi.fn>

function evt(type: string, payload: Record<string, unknown>): EventItem {
  fixture_seq += 1
  return {
    event_id: `evt-p0a-${String(fixture_seq).padStart(8, '0')}`,
    stream_id: `task:${TASK_ID}`,
    seq: fixture_seq,
    type,
    actor: 'python',
    task_id: TASK_ID,
    occurred_at: `2026-12-10T10:00:${String(fixture_seq).padStart(2, '0')}`,
    payload
  }
}

function page(events: EventItem[]): EventPageData {
  return { events, next_cursor: null }
}

function task(overrides: Partial<WorkbenchTaskHeader> = {}): WorkbenchTaskHeader {
  return {
    id: TASK_ID,
    title: '生成周报',
    status: 'running',
    command_mode: 'goal',
    workspace_path: 'C:/ws/demo/very/long/workspace/path/for/ellipsis',
    agent_name: '写手 Agent',
    model_name: 'qwen3-coder',
    skills: [{ id: 1, skill_code: 'office_docx', name: '文档处理' }],
    started_at: '2026-12-10T10:00:00',
    completed_at: null,
    token_budget: 1000,
    tokens_used: 200,
    budget_exceeded: false,
    ...overrides
  }
}

function step(overrides: Partial<WorkbenchStep> = {}): WorkbenchStep {
  return {
    id: 11,
    step_order: 1,
    description: '写入周报',
    tool_used: 'office_docx_write',
    status: 'done',
    duration_ms: 1200,
    ...overrides
  }
}

const NO_OUTPUTS: OutputItem[] = []

/** 成本块 mock 数据（契约样本；避免测试里发起真实 /usage/tasks 请求） */
function usage(): TaskUsageData {
  return {
    task_id: TASK_ID,
    token_budget: 1000,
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

let storage: Storage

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
  storage = install_storage()
  storage.removeItem(CLASSIC_MODE_KEY)
  // 追踪面板复用全局 pinia 里的事件流：每个用例前清掉本任务的流，避免串场
  useEventTraceStore(pinia).reset(TASK_ID)

  events_mock.listTaskEvents.mockReset()
  events_mock.listTaskEvents.mockResolvedValue(page([]))
  changes_mock.getTaskChanges.mockReset()
  changes_mock.getTaskChanges.mockResolvedValue({
    task_id: TASK_ID,
    available: false,
    diff_available: false,
    source: 'none',
    snapshot_enabled: false,
    reason_code: 'snapshot_disabled',
    checkpoints: [],
    touched_files: [],
    truncated: false
  } satisfies TaskChangesSummary)
  changes_mock.getTaskChangeSet.mockReset()

  usage_mock.getTaskUsage.mockReset()
  usage_mock.getTaskUsage.mockResolvedValue(usage())

  scroll_spy = vi.fn()
  Object.defineProperty(Element.prototype, 'scrollIntoView', {
    configurable: true,
    writable: true,
    value: scroll_spy
  })
})

afterEach(() => {
  cleanup()
  document.body.replaceChildren()
  storage.removeItem(CLASSIC_MODE_KEY)
  vi.clearAllMocks()
})

interface TrackerProps {
  task: WorkbenchTaskHeader | null
  steps: WorkbenchStep[]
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
      outputs={NO_OUTPUTS}
      outputs_error=""
      can_stop={false}
      can_retry={false}
      loading={false}
      {...props}
      onStop={on_stop}
    />
  )
}

function unmount_panel(): void {
  cleanup()
  document.body.replaceChildren()
}

function tabs(): HTMLButtonElement[] {
  return Array.from(document.querySelectorAll<HTMLButtonElement>('[role="tab"]'))
}

function layer_tab(key: string): HTMLButtonElement {
  const el = document.querySelector<HTMLButtonElement>(`[data-wb-layer="${key}"]`)
  if (!el) throw new Error(`缺少层 tab：${key}`)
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

/** 关注卡点击后有两段 await nextTick（切层 + 滚动），测试里手动推进两次 */
async function flush_layers(): Promise<void> {
  await nextTick()
  await nextTick()
}

/* -------------------------------------------------------------------------- */
/* 1. 默认三层 + 常驻任务头                                                     */
/* -------------------------------------------------------------------------- */

describe('Tracker P0-A · 默认三层与任务头', () => {
  it('三层 tab 无计数；任务头展示标题/状态/模式/工作区/进度（settled_pct）', async () => {
    mount_panel({
      steps: [step({ step_order: 1, status: 'done' }), step({ id: 12, step_order: 2, status: 'pending' })]
    })

    expect(tabs().map((btn) => btn.querySelector('.tab__label')?.textContent)).toEqual([
      '概览',
      '过程',
      '证据'
    ])
    expect(document.querySelectorAll('[role="tab"] .tab__count')).toHaveLength(0)
    expect(layer_tab('overview').getAttribute('aria-selected')).toBe('true')
    expect(visible(panel('overview'))).toBe(true)

    const header = document.querySelector<HTMLElement>('[data-wb-task-header]')
    expect(header).not.toBeNull()
    expect(header?.querySelector('[data-wb-task-title]')?.textContent?.trim()).toBe('生成周报')
    expect(header?.querySelector('[data-wb-task-status]')?.textContent?.trim()).toBe('执行中')
    expect(header?.querySelector('[data-wb-task-mode]')?.textContent?.trim()).toBe('自主完成')
    const workspace = header?.querySelector<HTMLElement>('[data-wb-task-workspace]')
    expect(workspace?.textContent?.trim()).toBe('C:/ws/demo/very/long/workspace/path/for/ellipsis')
    // 单行省略，但 title 保留全量
    expect(workspace?.getAttribute('title')).toBe('C:/ws/demo/very/long/workspace/path/for/ellipsis')

    const progress = header?.querySelector<HTMLElement>('[data-wb-task-progress]')
    expect(progress?.getAttribute('aria-valuenow')).toBe('50')
    expect(panel('overview').textContent).toContain('已收口 1 / 2 步')

    // 成本块：概览层预算之后，展示 llm_usage 真实用量
    await vi.waitFor(() =>
      expect(panel('overview').querySelector('[data-usage-state="data"]')).not.toBeNull()
    )
    const cost = panel('overview').querySelector<HTMLElement>('[data-wb-usage]')
    const budget_sect = panel('overview').querySelector<HTMLElement>('[data-wb-budget]')
    expect(cost).not.toBeNull()
    expect(budget_sect).not.toBeNull()
    expect(cost?.textContent).toContain('成本')
    expect(
      budget_sect!.compareDocumentPosition(cost!) & Node.DOCUMENT_POSITION_FOLLOWING
    ).toBeTruthy()
    expect(usage_mock.getTaskUsage).toHaveBeenCalledWith(TASK_ID)
  })

  it('空任务：明确空态，不渲染任务头与导航', () => {
    mount_panel({ task: null })
    expect(document.querySelector('[data-wb-task-header]')).toBeNull()
    expect(document.querySelector('[role="tablist"]')).toBeNull()
    expect(document.querySelector('.tracker__empty')?.textContent).toContain('尚未选择任务')
  })
})

/* -------------------------------------------------------------------------- */
/* 2. 失败步骤：关注卡 → 过程层 → 滚动 + 1.2s 高亮                              */
/* -------------------------------------------------------------------------- */

describe('Tracker P0-A · 失败步骤关注卡', () => {
  it('有失败步骤时出现关注卡；点击切到过程层并滚动到对应步骤且高亮', async () => {
    events_mock.listTaskEvents.mockResolvedValue(
      page([
        evt('tool_call_started', {
          step_order: 2,
          tool: 'file_write',
          tool_call_id: 'call-2'
        })
      ])
    )
    mount_panel({
      steps: [
        step({ step_order: 1, status: 'done' }),
        step({ id: 12, step_order: 2, status: 'error', tool_used: 'file_write' })
      ]
    })

    await vi.waitFor(() =>
      expect(document.querySelector('[data-wb-step-order="2"]')).not.toBeNull()
    )
    const card = document.querySelector<HTMLElement>('[data-wb-attention-failed]')
    expect(card).not.toBeNull()
    expect(card?.textContent).toContain('失败步骤')
    expect(card?.querySelector('.attention__count')?.textContent?.trim()).toBe('1')

    card?.click()
    await flush_layers()

    expect(layer_tab('process').getAttribute('aria-selected')).toBe('true')
    expect(visible(panel('run'))).toBe(true)
    const target = document.querySelector<HTMLElement>('[data-wb-step-order="2"]')
    expect(target?.classList.contains('is-flash')).toBe(true)
    expect(scroll_spy).toHaveBeenCalled()
  })
})

/* -------------------------------------------------------------------------- */
/* 3. 验证未通过：关注卡 → 证据层 → 滚动验证区                                   */
/* -------------------------------------------------------------------------- */

describe('Tracker P0-A · 验证关注卡', () => {
  it('真实 failed 校验出现关注卡；点击切到证据层并滚动验证区', async () => {
    events_mock.listTaskEvents.mockResolvedValue(
      page([
        evt('verification_result', {
          step_order: 1,
          tool: 'office_docx_write',
          status: 'failed',
          reason: '表头不一致'
        })
      ])
    )
    mount_panel({ steps: [step()] })

    await vi.waitFor(() =>
      expect(document.querySelector('[data-wb-attention-verify]')).not.toBeNull()
    )
    const card = document.querySelector<HTMLElement>('[data-wb-attention-verify]')
    expect(card?.textContent).toContain('验证未通过')
    expect(card?.querySelector('.attention__count')?.textContent?.trim()).toBe('1')
    // 失败步骤为 0，不应出现失败步骤卡
    expect(document.querySelector('[data-wb-attention-failed]')).toBeNull()

    card?.click()
    await flush_layers()

    expect(layer_tab('evidence').getAttribute('aria-selected')).toBe('true')
    expect(visible(panel('verify'))).toBe(true)
    expect(document.querySelector('[data-wb-verify-section]')).not.toBeNull()
    expect(scroll_spy).toHaveBeenCalled()
  })
})

/* -------------------------------------------------------------------------- */
/* 4. 预算 / 等待确认；无问题时隐藏                                              */
/* -------------------------------------------------------------------------- */

describe('Tracker P0-A · 预算与等待确认', () => {
  it('budget_exceeded=true 显示「预算已用尽」；planning 显示「等待你的确认」', () => {
    mount_panel({
      task: task({ status: 'planning', budget_exceeded: true }),
      steps: [step()]
    })
    expect(panel('overview').textContent).toContain('预算已用尽')
    expect(document.querySelector('[data-wb-attention-budget]')?.textContent).toContain(
      '预算已用尽'
    )
    expect(document.querySelector('[data-wb-attention-waiting]')?.textContent).toContain(
      '等待你的确认'
    )
    // 任务头状态徽标优先反映预算叫停（与顶栏同口径）
    expect(document.querySelector('[data-wb-task-status]')?.textContent?.trim()).toBe('预算已用尽')
  })

  it('没有真实问题时整块隐藏，不出现占位', () => {
    mount_panel({ steps: [step({ status: 'done' })] })
    expect(document.querySelector('[data-wb-attention]')).toBeNull()
    expect(panel('overview').textContent).not.toContain('需要关注')
  })
})

/* -------------------------------------------------------------------------- */
/* 5. 经典模式持久化 / 恢复                                                     */
/* -------------------------------------------------------------------------- */

describe('Tracker P0-A · 经典六标签持久化', () => {
  it('切换后写入 localStorage；重新挂载恢复六标签；再切回三层并回到概览', async () => {
    mount_panel({ steps: [step()] })
    document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')?.click()
    await nextTick()

    expect(tabs().map((btn) => btn.querySelector('.tab__label')?.textContent)).toEqual([
      '概览',
      '运行',
      '变更',
      '验证',
      '产物',
      '上下文'
    ])
    expect(storage.getItem(CLASSIC_MODE_KEY)).toBe('1')
    expect(document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')?.getAttribute('aria-pressed')).toBe('true')

    // 重新挂载：从 localStorage 恢复经典模式
    unmount_panel()
    mount_panel({ steps: [step()] })
    expect(tabs().map((btn) => btn.querySelector('.tab__label')?.textContent)).toEqual([
      '概览',
      '运行',
      '变更',
      '验证',
      '产物',
      '上下文'
    ])
    expect(document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')?.getAttribute('aria-pressed')).toBe('true')

    // 先切到别的段，再切回三层：安全回到概览
    document.querySelector<HTMLButtonElement>('[data-wb-tab="outputs"]')?.click()
    await nextTick()
    expect(document.querySelector('[data-wb-tab="outputs"]')?.getAttribute('aria-selected')).toBe(
      'true'
    )
    document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')?.click()
    await nextTick()

    expect(tabs().map((btn) => btn.querySelector('.tab__label')?.textContent)).toEqual([
      '概览',
      '过程',
      '证据'
    ])
    expect(storage.getItem(CLASSIC_MODE_KEY)).toBe('0')
    expect(layer_tab('overview').getAttribute('aria-selected')).toBe('true')
    expect(visible(panel('overview'))).toBe(true)
  })
})

/* -------------------------------------------------------------------------- */
/* 6. 操作区常驻                                                                */
/* -------------------------------------------------------------------------- */

describe('Tracker P0-A · 操作区常驻', () => {
  it('过程/证据层切换后停止/重试/改计划仍可点，且不在 tabpanel 内', async () => {
    const on_stop = vi.fn()
    mount_panel({ steps: [step()], can_stop: true, can_retry: true, on_stop })

    layer_tab('process').click()
    await nextTick()
    let acts = document.querySelector('.tracker__acts')
    expect(acts).not.toBeNull()
    expect(panel('run').contains(acts)).toBe(false)

    layer_tab('evidence').click()
    await nextTick()
    acts = document.querySelector('.tracker__acts')
    expect(acts?.textContent).toContain('停止任务')
    expect(acts?.textContent).toContain('重试任务')
    expect(acts?.textContent).toContain('改计划')

    document.querySelector<HTMLButtonElement>('.tracker__acts .act--danger')?.click()
    await nextTick()
    expect(on_stop).toHaveBeenCalledTimes(1)
  })
})