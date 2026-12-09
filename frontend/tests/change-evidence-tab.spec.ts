// @vitest-environment happy-dom
/**
 * 本文件用途：右栏「变更」证据 tab（Wave 2）门禁。
 * 覆盖：
 *   1. tab 位置/徽标：概览 / 运行 / 变更 / 验证 / 产物 / 上下文，徽标取真实计数（checkpoint 数或触碰文件数）；
 *   2. snapshot：checkpoint 列表（短码/时间/文件数/状态）默认选最新，点选拉详情，点文件按 path 下钻单文件 Diff；
 *   3. steps 降级：明确「仅记录触碰文件，未启用工作区快照，无法给出内容 Diff」，不伪造 diff；
 *   4. none：明确空态 + reason_code 文案；
 *   5. 503（业务码 50001）/ 网络失败：显示真实原因 + 重试，重试成功后切回正常态；
 *   6. 二进制只显示摘要；truncated/diff_truncated 显示截断提示；
 *   7. 参数校验：task_id / checkpoint_id 非法时不发请求。
 * 边界：全部响应为 FIXTURE（手工构造的契约样本）；只 mock @/api/changeEvidence 与 @/api/events，不碰网络。
 */
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/request'
import type { EventPageData } from '@/api/events'
import type {
  TaskChangeSet,
  TaskChangesSummary,
  TouchedFile
} from '@/api/changeEvidence'
import type { TaskUsageData } from '@/api/taskUsage'
import type { OutputItem } from '@/api/resource'
import type { WorkbenchTaskHeader } from '@/components/workbench/types'

const changes_mock = vi.hoisted(() => ({
  getTaskChanges: vi.fn(),
  getTaskChangeSet: vi.fn()
}))
const events_mock = vi.hoisted(() => ({ listTaskEvents: vi.fn() }))
const usage_mock = vi.hoisted(() => ({ getTaskUsage: vi.fn() }))

vi.mock('@/api/changeEvidence', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/changeEvidence')>()
  return {
    ...actual,
    getTaskChanges: changes_mock.getTaskChanges,
    getTaskChangeSet: changes_mock.getTaskChangeSet
  }
})

vi.mock('@/api/events', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/events')>()
  return { ...actual, listTaskEvents: events_mock.listTaskEvents }
})

vi.mock('@/api/taskUsage', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/taskUsage')>()
  return { ...actual, getTaskUsage: usage_mock.getTaskUsage }
})

import TaskTrackerPanel from '@/components/workbench/TaskTrackerPanel.vue'
import ChangeEvidencePanel from '@/components/workbench/ChangeEvidencePanel.vue'

/* -------------------------------------------------------------------------- */
/* FIXTURE（契约样本，非真实后端数据）                                          */
/* -------------------------------------------------------------------------- */

const TASK_ID = 42
const NEW_CP = 'cp_20261208abcd'
const OLD_CP = 'cp_20261207wxyz'

function task(overrides: Partial<WorkbenchTaskHeader> = {}): WorkbenchTaskHeader {
  return {
    id: TASK_ID,
    title: '改接口',
    status: 'running',
    command_mode: 'goal',
    workspace_path: '/ws/demo',
    agent_name: '编码 Agent',
    model_name: 'qwen3-coder',
    skills: [],
    started_at: '2026-12-08T10:00:00',
    completed_at: null,
    token_budget: 2000,
    tokens_used: 100,
    budget_exceeded: false,
    ...overrides
  }
}

function snapshot_summary(overrides: Partial<TaskChangesSummary> = {}): TaskChangesSummary {
  return {
    task_id: TASK_ID,
    available: true,
    diff_available: true,
    source: 'snapshot',
    snapshot_enabled: true,
    reason_code: null,
    checkpoints: [
      {
        checkpoint_id: OLD_CP,
        turn_id: 'step-1',
        run_id: null,
        created_at: '2026-12-07T09:00:00',
        status: 'partial',
        file_count: 1,
        change_counts: { added: 0, modified: 1, deleted: 0, unchanged: 0 },
        reverted_at: null,
        diff_available: true
      },
      {
        checkpoint_id: NEW_CP,
        turn_id: 'step-3',
        run_id: null,
        created_at: '2026-12-08T10:20:00',
        status: 'completed',
        file_count: 2,
        change_counts: { added: 1, modified: 1, deleted: 0, unchanged: 0 },
        reverted_at: null,
        diff_available: true
      }
    ],
    touched_files: [],
    truncated: false,
    ...overrides
  }
}

function change_set(overrides: Partial<TaskChangeSet> = {}): TaskChangeSet {
  return {
    task_id: TASK_ID,
    checkpoint_id: NEW_CP,
    turn_id: 'step-3',
    created_at: '2026-12-08T10:20:00',
    files: [
      {
        path: 'src/api/user.ts',
        change_type: 'modified',
        binary: false,
        before_size: 120,
        after_size: 160,
        before_hash: null,
        after_hash: null,
        additions: 4,
        deletions: 1,
        diff: '@@ -1,2 +1,4 @@\n-export const a = 1\n+export const a = 2\n+export const b = 3\n',
        diff_truncated: false
      },
      {
        path: 'assets/logo.png',
        change_type: 'added',
        binary: true,
        before_size: 0,
        after_size: 20480,
        before_hash: null,
        after_hash: 'sha256:abc',
        additions: 0,
        deletions: 0,
        diff: 'Binary files differ: 0 → 20480 B',
        diff_truncated: false
      }
    ],
    diff: '@@ -1,2 +1,4 @@\n-export const a = 1\n+export const a = 2\n+export const b = 3\n',
    truncated: false,
    ...overrides
  }
}

function steps_summary(overrides: Partial<TaskChangesSummary> = {}): TaskChangesSummary {
  const touched: TouchedFile[] = [
    {
      path: 'src/api/user.ts',
      tool: 'file_edit',
      step_order: 2,
      status: 'done',
      evidence: 'step'
    },
    {
      path: 'scripts/build.sh',
      tool: 'file_write',
      step_order: 4,
      status: 'running',
      evidence: 'step'
    }
  ]
  return {
    task_id: TASK_ID,
    available: true,
    diff_available: false,
    source: 'steps',
    snapshot_enabled: true,
    reason_code: 'no_checkpoint',
    checkpoints: [],
    touched_files: touched,
    truncated: false,
    ...overrides
  }
}

/* -------------------------------------------------------------------------- */
/* 挂载底座                                                                    */
/* -------------------------------------------------------------------------- */

let pinia: Pinia
let app: App<Element> | null = null

/** P0-A：多数既有断言仍针对「经典六标签」兼容模式；默认三层单独覆盖 */
const CLASSIC_MODE_KEY = 'verbot.tracker.classic_mode'

/** happy-dom（vitest 环境）未暴露 localStorage 时，用同语义内存实现补上（真实浏览器仍是原生存储） */
function install_storage(): void {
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
}

beforeEach(() => {
  install_storage()
  window.localStorage.setItem(CLASSIC_MODE_KEY, '1')
  pinia = createPinia()
  setActivePinia(pinia)
  changes_mock.getTaskChanges.mockReset()
  changes_mock.getTaskChangeSet.mockReset()
  events_mock.listTaskEvents.mockReset()
  events_mock.listTaskEvents.mockResolvedValue({ events: [], next_cursor: null } as EventPageData)
  usage_mock.getTaskUsage.mockReset()
  usage_mock.getTaskUsage.mockResolvedValue({
    task_id: TASK_ID,
    token_budget: 2000,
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
  } satisfies TaskUsageData)
})

afterEach(() => {
  app?.unmount()
  app = null
  document.body.replaceChildren()
  window.localStorage.removeItem(CLASSIC_MODE_KEY)
  vi.clearAllMocks()
})

const NO_OUTPUTS: OutputItem[] = []

function mount_tracker(): void {
  const host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(TaskTrackerPanel, {
    task: task(),
    steps: [],
    outputs: NO_OUTPUTS,
    outputs_error: '',
    can_stop: false,
    can_retry: false,
    loading: false
  })
  app.use(pinia)
  app.mount(host)
}

function mount_evidence(task_id: number): void {
  const host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(ChangeEvidencePanel, { task_id })
  app.mount(host)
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

function visible(el: HTMLElement): boolean {
  return el.style.display !== 'none'
}

function count_of(key: string): string {
  return document.querySelector(`[data-wb-tab="${key}"] .tab__count`)?.textContent?.trim() ?? ''
}

function state(): string {
  return document.querySelector('[data-change-panel]')?.getAttribute('data-change-state') ?? ''
}

async function click_tab(key: string): Promise<void> {
  tab(key).click()
  await nextTick()
}

/* -------------------------------------------------------------------------- */
/* 1. tab 位置与徽标                                                           */
/* -------------------------------------------------------------------------- */

describe('变更 tab · P0-A 默认三层与六标签兼容', () => {
  it('默认三层：进入「证据」层可见变更 panel；六标签模式仍有「变更」tab', async () => {
    window.localStorage.removeItem(CLASSIC_MODE_KEY)
    changes_mock.getTaskChanges.mockResolvedValue(snapshot_summary())
    changes_mock.getTaskChangeSet.mockResolvedValue(change_set())
    mount_tracker()

    // 默认三层，没有「变更」tab
    expect(
      Array.from(document.querySelectorAll('[role="tab"]')).map(
        (btn) => btn.querySelector('.tab__label')?.textContent
      )
    ).toEqual(['概览', '过程', '证据'])
    expect(document.querySelector('[data-wb-tab="changes"]')).toBeNull()

    // 证据层：变更 panel 与 ChangeEvidencePanel 同屏可见
    document.querySelector<HTMLButtonElement>('[data-wb-layer="evidence"]')?.click()
    await nextTick()
    expect(visible(panel('changes'))).toBe(true)
    expect(panel('changes').contains(document.querySelector('[data-change-panel]'))).toBe(true)
    await vi.waitFor(() => expect(state()).toBe('snapshot'))

    // 切到经典六标签：仍保留「变更」tab，点开仍是同一块 panel
    document.querySelector<HTMLButtonElement>('[data-wb-mode-toggle]')?.click()
    await nextTick()
    expect(tab('changes').querySelector('.tab__label')?.textContent).toBe('变更')
    await click_tab('changes')
    expect(visible(panel('changes'))).toBe(true)
  })
})

describe('变更 tab · 位置与徽标', () => {
  it('「变更」紧邻「运行」之后，徽标取 checkpoint 数', async () => {
    changes_mock.getTaskChanges.mockResolvedValue(snapshot_summary())
    changes_mock.getTaskChangeSet.mockResolvedValue(change_set())
    mount_tracker()

    expect(
      Array.from(document.querySelectorAll('[role="tab"]')).map(
        (btn) => btn.querySelector('.tab__label')?.textContent
      )
    ).toEqual(['概览', '运行', '变更', '验证', '产物', '上下文'])

    await vi.waitFor(() => expect(count_of('changes')).toBe('2'))
    // 徽标来自真实计数：请求默认 limit=20
    expect(changes_mock.getTaskChanges).toHaveBeenCalledWith(TASK_ID, { limit: 20 })
  })

  it('切到变更段：其余段隐藏但 DOM 常驻（v-show 语义）', async () => {
    changes_mock.getTaskChanges.mockResolvedValue(snapshot_summary())
    changes_mock.getTaskChangeSet.mockResolvedValue(change_set())
    mount_tracker()

    await click_tab('changes')
    expect(visible(panel('changes'))).toBe(true)
    expect(visible(panel('overview'))).toBe(false)
    expect(panel('changes').contains(document.querySelector('[data-change-panel]'))).toBe(true)

    await click_tab('run')
    expect(visible(panel('changes'))).toBe(false)
    // v-show：节点仍在文档里
    expect(document.querySelector('[data-change-panel]')).not.toBeNull()
  })
})

/* -------------------------------------------------------------------------- */
/* 2. snapshot：列表 / 详情 / 下钻                                              */
/* -------------------------------------------------------------------------- */

describe('变更 tab · snapshot', () => {
  it('checkpoint 列表默认选最新并拉详情；点文件按 path 下钻单文件 Diff', async () => {
    changes_mock.getTaskChanges.mockResolvedValue(snapshot_summary())
    changes_mock.getTaskChangeSet.mockResolvedValue(change_set())
    mount_tracker()
    await click_tab('changes')

    await vi.waitFor(() => expect(document.querySelector('[data-change-detail]')).not.toBeNull())
    expect(state()).toBe('snapshot')

    // 列表：短码 / 文件数 / 状态都来自接口
    const rows = Array.from(document.querySelectorAll('[data-change-checkpoint]'))
    expect(rows).toHaveLength(2)
    const newest = document.querySelector(`[data-change-checkpoint="${NEW_CP}"]`)
    expect(newest?.textContent).toContain('cp_1208abcd') // 短码（尾部 8 位）
    expect(newest?.textContent).toContain('2026-12-08 10:20') // 时间
    expect(newest?.textContent).toContain('2 文件')
    expect(newest?.textContent).toContain('完整')
    expect(newest?.getAttribute('aria-pressed')).toBe('true')

    // 默认选最新（按 created_at，而不是数组顺序）
    expect(changes_mock.getTaskChangeSet.mock.calls[0][0]).toBe(TASK_ID)
    expect(changes_mock.getTaskChangeSet.mock.calls[0][1]).toBe(NEW_CP)
    expect(changes_mock.getTaskChangeSet.mock.calls[0][2]).not.toHaveProperty('path')

    // 详情：行合计 + 文件列表 + Diff 文本
    expect(panel('changes').textContent).toContain('+4 −1 行')
    expect(document.querySelector('[data-change-file="src/api/user.ts"]')).not.toBeNull()
    const diff = document.querySelector('[data-change-diff]')
    expect(diff?.textContent).toContain('+export const b = 3')

    // 点文件 → path 下钻
    changes_mock.getTaskChangeSet.mockResolvedValue(
      change_set({
        files: [
          {
            path: 'src/api/user.ts',
            change_type: 'modified',
            binary: false,
            before_size: 120,
            after_size: 160,
            before_hash: null,
            after_hash: null,
            additions: 4,
            deletions: 1,
            diff: '@@ -10,1 +10,2 @@\n-old line\n+new line\n',
            diff_truncated: false
          }
        ],
        diff: '@@ -10,1 +10,2 @@\n-old line\n+new line\n'
      })
    )
    document.querySelector<HTMLButtonElement>('[data-change-file="src/api/user.ts"]')?.click()
    await vi.waitFor(() =>
      expect(document.querySelector('[data-change-diff]')?.textContent).toContain('+new line')
    )
    const drill_call = changes_mock.getTaskChangeSet.mock.calls.at(-1)
    expect(drill_call?.[2]).toEqual({ contextLines: 3, path: 'src/api/user.ts' })
    expect(document.querySelector('[data-change-back]')).not.toBeNull()

    // 返回全部 → 不带 path 重新拉聚合
    document.querySelector<HTMLButtonElement>('[data-change-back]')?.click()
    await vi.waitFor(() => expect(state()).toBe('snapshot'))
    expect(changes_mock.getTaskChangeSet.mock.calls.at(-1)?.[2]).toEqual({ contextLines: 3 })
  })

  it('二进制只显示摘要；truncated/diff_truncated 显示截断提示', async () => {
    changes_mock.getTaskChanges.mockResolvedValue(snapshot_summary())
    changes_mock.getTaskChangeSet.mockResolvedValue(change_set({ truncated: true }))
    mount_tracker()
    await click_tab('changes')

    await vi.waitFor(() => expect(document.querySelector('[data-change-detail]')).not.toBeNull())
    expect(document.querySelector('[data-change-truncated]')).not.toBeNull()

    changes_mock.getTaskChangeSet.mockResolvedValue(
      change_set({
        files: [
          {
            path: 'assets/logo.png',
            change_type: 'added',
            binary: true,
            before_size: 0,
            after_size: 20480,
            before_hash: null,
            after_hash: 'sha256:abc',
            additions: 0,
            deletions: 0,
            diff: 'Binary files differ: 0 → 20480 B',
            diff_truncated: true
          }
        ],
        diff: '',
        truncated: false
      })
    )
    document.querySelector<HTMLButtonElement>('[data-change-file="assets/logo.png"]')?.click()

    await vi.waitFor(() => expect(document.querySelector('[data-change-binary]')).not.toBeNull())
    const summary_box = document.querySelector('[data-change-binary]')
    expect(summary_box?.textContent).toContain('仅显示摘要')
    expect(summary_box?.textContent).toContain('0 → 20480 B')
    expect(summary_box?.textContent).toContain('Binary files differ')
    // 二进制不渲染伪 Diff
    expect(document.querySelector('[data-change-diff]')).toBeNull()
    // 单文件 diff_truncated 也提示
    expect(document.querySelector('[data-change-truncated]')).not.toBeNull()
  })
})

/* -------------------------------------------------------------------------- */
/* 3. steps 降级                                                               */
/* -------------------------------------------------------------------------- */

describe('变更 tab · steps 降级', () => {
  it('列出触碰文件并明确「无法给出内容 Diff」，徽标取触碰文件数', async () => {
    changes_mock.getTaskChanges.mockResolvedValue(steps_summary())
    mount_tracker()

    await vi.waitFor(() => expect(count_of('changes')).toBe('2'))
    await click_tab('changes')

    expect(state()).toBe('steps')
    const text = document.querySelector('[data-change-steps]')?.textContent ?? ''
    expect(text).toContain('仅记录触碰文件，未启用工作区快照，无法给出内容 Diff')
    expect(text).toContain('没有可用的工作区快照 checkpoint')

    const rows = Array.from(document.querySelectorAll('[data-change-touched-file]'))
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toContain('src/api/user.ts')
    expect(rows[0].textContent).toContain('file_edit')
    expect(rows[0].textContent).toContain('step 2')
    expect(rows[0].textContent).toContain('done')
    expect(rows[1].textContent).toContain('scripts/build.sh')
    expect(rows[1].textContent).toContain('running')

    // 不伪造 diff / 不发详情请求
    expect(document.querySelector('[data-change-diff]')).toBeNull()
    expect(text).not.toContain('@@')
    expect(changes_mock.getTaskChangeSet).not.toHaveBeenCalled()
  })
})

/* -------------------------------------------------------------------------- */
/* 4. none                                                                     */
/* -------------------------------------------------------------------------- */

describe('变更 tab · none', () => {
  it('没有证据：明确空态 + reason_code 文案，徽标 0', async () => {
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
    mount_tracker()

    await vi.waitFor(() => expect(state()).toBe('none'))
    expect(count_of('changes')).toBe('0')

    await click_tab('changes')
    const text = document.querySelector('[data-change-none]')?.textContent ?? ''
    expect(text).toContain('本次任务没有变更证据')
    expect(text).toContain('工作区快照未启用')
    expect(text).toContain('产物')
    expect(document.querySelector('[data-change-diff]')).toBeNull()
  })

  it('no_write_steps：文案说明没有写入步骤', async () => {
    changes_mock.getTaskChanges.mockResolvedValue({
      task_id: TASK_ID,
      available: false,
      diff_available: false,
      source: 'none',
      snapshot_enabled: true,
      reason_code: 'no_write_steps',
      checkpoints: [],
      touched_files: [],
      truncated: false
    } satisfies TaskChangesSummary)
    mount_tracker()

    await vi.waitFor(() => expect(state()).toBe('none'))
    expect(document.querySelector('[data-change-none]')?.textContent).toContain('没有写入步骤')
  })
})

/* -------------------------------------------------------------------------- */
/* 5. 503 / 网络失败 + 重试                                                    */
/* -------------------------------------------------------------------------- */

describe('变更 tab · 503 与重试', () => {
  it('503（50001）：显示原因与重试，重试成功后切回 snapshot', async () => {
    changes_mock.getTaskChanges.mockRejectedValueOnce(
      new ApiError(50001, '快照服务不可达')
    )
    mount_tracker()

    await vi.waitFor(() => expect(state()).toBe('error'))
    const error_box = document.querySelector('[data-change-error]')
    expect(error_box?.textContent).toContain('证据暂不可用，可重试')
    expect(error_box?.textContent).toContain('这不代表「没有变更」')
    expect(count_of('changes')).toBe('0')

    // 重试：第二次成功
    changes_mock.getTaskChanges.mockResolvedValue(snapshot_summary())
    changes_mock.getTaskChangeSet.mockResolvedValue(change_set())
    document.querySelector<HTMLButtonElement>('[data-change-retry]')?.click()
    await vi.waitFor(() => expect(state()).toBe('snapshot'))
    expect(changes_mock.getTaskChanges).toHaveBeenCalledTimes(2)
  })

  it('网络失败（非 ApiError）：外露原因并可重试', async () => {
    changes_mock.getTaskChanges.mockRejectedValueOnce(new Error('Network Error'))
    mount_tracker()

    await vi.waitFor(() => expect(state()).toBe('error'))
    expect(document.querySelector('[data-change-error]')?.textContent).toContain('Network Error')
    expect(document.querySelector('[data-change-retry]')).not.toBeNull()
  })
})

/* -------------------------------------------------------------------------- */
/* 6. 参数校验：非法 ID 不发请求                                                */
/* -------------------------------------------------------------------------- */

describe('变更证据 · 参数校验', () => {
  it('task_id 非法：组件不发请求，直接空态', async () => {
    mount_evidence(0)
    await nextTick()
    expect(changes_mock.getTaskChanges).not.toHaveBeenCalled()
    expect(state()).toBe('none')
  })

  it('API 层：task_id / checkpoint_id 非法时拒绝且不发请求', async () => {
    const actual = await vi.importActual<typeof import('@/api/changeEvidence')>(
      '@/api/changeEvidence'
    )
    await expect(actual.getTaskChanges(0)).rejects.toThrow('非法任务 ID')
    await expect(actual.getTaskChanges(1.5)).rejects.toThrow('非法任务 ID')
    await expect(actual.getTaskChangeSet(TASK_ID, 'bad-id')).rejects.toThrow('非法 checkpoint ID')
    await expect(actual.getTaskChangeSet(TASK_ID, 'cp_short')).rejects.toThrow('非法 checkpoint ID')
    expect(changes_mock.getTaskChanges).not.toHaveBeenCalled()
    expect(changes_mock.getTaskChangeSet).not.toHaveBeenCalled()
  })
})