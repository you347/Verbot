// @vitest-environment happy-dom
/**
 * 本文件用途：Wave 2「工作台内联计划卡」门禁。
 * 覆盖：
 *   1. 实时 plan_review 渲染（标题 / 版本 / 短 hash / 步骤 order+description+tool / 三动作）；
 *   2. 刷新恢复：无 WS 事件时用 TaskDetail（planning/waiting_input + plan_steps）恢复；
 *      hash/version 缺失（旧任务）仍显示但不展示 hash/version；任务已开跑 → 不渲染；
 *   3. approve / reject 决策回执（expected_plan_hash 原样回传）；
 *   4. 编辑保存并确认（modified_steps 为编辑后的真实步骤）；
 *   5. 409 plan_stale → 「计划已更新，请重新确认」，旧计划禁止直接执行，取到新计划后可再确认；
 *   6. plan_updated 整体替换并提示重新确认；
 *   7. 无计划 / 其他任务计划 → 不渲染；AppLayout 工作台抑制全局弹窗、ConversationPanel 接线。
 * 说明：组件真实挂载（happy-dom + createApp），store 用真实实现、HTTP 打桩（vi.mock @/api/task），
 *       不是浏览器端 E2E；AppLayout / ConversationPanel 沿用仓库既有 readFileSync 静态门禁写法。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { ApiError } from '@/api/request'
import type { TaskDetail } from '@/api/task'

vi.mock('@/api/task', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/task')>()
  return {
    ...actual,
    confirmTaskPlan: vi.fn(),
    getTask: vi.fn(),
    listTasks: vi.fn(),
    getPendingToolPermissions: vi.fn()
  }
})

import {
  confirmTaskPlan,
  getPendingToolPermissions,
  getTask,
  listTasks,
  type TaskConfirmRequest
} from '@/api/task'
import { useTaskStore } from '@/stores/task'
import InlinePlanCard from '@/components/workbench/InlinePlanCard.vue'

const mocked_confirm = vi.mocked(confirmTaskPlan)
const mocked_detail = vi.mocked(getTask)
const mocked_list = vi.mocked(listTasks)
const mocked_pending = vi.mocked(getPendingToolPermissions)

const LAYOUT = readFileSync(resolve(process.cwd(), 'src/components/AppLayout.vue'), 'utf8')
const PANEL = readFileSync(
  resolve(process.cwd(), 'src/components/workbench/ConversationPanel.vue'),
  'utf8'
)

/** FIXTURE：TaskDetail（默认处于 planning 且带完整计划 hash/version） */
function detail(overrides: Partial<TaskDetail> = {}): TaskDetail {
  return {
    id: 7,
    agent_id: 3,
    session_id: 'session-1',
    title: '整理工作区计划',
    input_text: '整理工作区',
    input_type: 'text',
    command_mode: 'goal',
    status: 'planning',
    workspace_path: 'C:/work',
    attachments: null,
    result_summary: null,
    error_message: null,
    retry_count: 0,
    parent_task_id: null,
    started_at: null,
    completed_at: null,
    steps: [],
    plan_steps: [
      { order: 1, description: '只读搜索相关文件', tool: 'file_search' },
      { order: 2, description: '汇总写结论', tool: 'none' }
    ],
    plan_hash: 'hash-from-detail-0001',
    plan_version: 1,
    ...overrides
  } as TaskDetail
}

let app: App | null = null
let host: HTMLElement | null = null
let pinia: Pinia

function mount(task_id: number | null = 7): HTMLElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(InlinePlanCard, { task_id })
  app.use(pinia)
  app.mount(host)
  return host
}

async function flush(times = 10): Promise<void> {
  for (let i = 0; i < times; i++) await Promise.resolve()
  await nextTick()
  await new Promise((res) => setTimeout(res, 0))
  await nextTick()
}

function click(el: Element | null): void {
  if (!el) throw new Error('目标元素不存在')
  el.dispatchEvent(new MouseEvent('click', { bubbles: true }))
}

function text_of(el: HTMLElement): string {
  return (el.textContent ?? '').replace(/\s+/g, ' ').trim()
}

function decide_btn(root: HTMLElement, decision: string): HTMLElement | null {
  return root.querySelector<HTMLElement>(`[data-inline-plan-decide="${decision}"]`)
}

/** 受控输入：Vue 的 v-model 监听 input 事件，直接改 value 不触发更新 */
function type_into(el: Element | null, value: string): void {
  if (!el) throw new Error('输入框不存在')
  const input = el as HTMLInputElement | HTMLTextAreaElement
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  mocked_confirm.mockReset()
  mocked_detail.mockReset()
  mocked_list.mockReset()
  mocked_pending.mockReset()
  mocked_confirm.mockResolvedValue(null as never)
  mocked_detail.mockResolvedValue(detail({ status: 'executing', plan_steps: [] }))
  mocked_list.mockResolvedValue({ records: [], total: 0, page: 1, size: 50 })
  mocked_pending.mockResolvedValue([])
})

afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  host = null
  document.body.innerHTML = ''
})

describe('Wave 2 InlinePlanCard · 实时 plan_review', () => {
  it('渲染标题 / 版本 / 短 hash / 步骤 / 三动作，且非模态', () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'abcdef1234567890ff',
      plan_version: 2,
      steps: [
        { order: 1, description: '只读搜索相关文件', tool: 'file_search' },
        { order: 2, description: '汇总写结论', tool: 'none' }
      ]
    })
    const root = mount(7)

    expect(root.querySelector('[data-inline-plan]')).not.toBeNull()
    const body = text_of(root)
    expect(body).toContain('计划确认')
    expect(body).toContain('任务 № 7')
    expect(root.querySelector('[data-inline-plan-version]')?.textContent).toContain('v2')
    expect(root.querySelector('[data-inline-plan-hash]')?.textContent).toContain('#abcdef123456')
    expect(body).toContain('只读搜索相关文件')
    expect(body).toContain('file_search')
    expect(root.querySelectorAll('[data-inline-plan-step]')).toHaveLength(2)
    expect(body).toContain('意见（可选）')

    expect(decide_btn(root, 'reject')?.textContent).toContain('拒绝计划')
    expect(decide_btn(root, 'edit')?.textContent).toContain('修改计划')
    expect(decide_btn(root, 'approve')?.textContent).toContain('确认执行')
    // 非模态：不产生 dialog / mask 结构
    expect(root.querySelector('[aria-modal="true"]')).toBeNull()
  })

  it('Plan 模式不展示只读计划卡：时间线只留提问与最终计划', () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      readonly: true,
      steps: [
        { order: 1, description: '只读搜索相关文件', tool: 'file_search' },
        { order: 2, description: '输出最终计划', tool: 'none' }
      ]
    })
    const root = mount(7)

    expect(root.querySelector('[data-inline-plan]')).toBeNull()
  })

  it('只展示当前任务的计划：其他任务的 plan_review 不串台', () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 9,
      agent_id: 3,
      plan_hash: 'hash-task-9',
      plan_version: 1,
      steps: [{ order: 1, description: '别的任务', tool: 'none' }]
    })
    const root = mount(7)
    expect(root.querySelector('[data-inline-plan]')).toBeNull()
    expect(text_of(root)).toBe('')
  })

  it('无实时事件且详情无计划 → 不渲染', () => {
    const store = useTaskStore()
    store.current_task = detail({ status: 'executing', plan_steps: [] })
    const root = mount(7)
    expect(root.querySelector('[data-inline-plan]')).toBeNull()
  })
})

describe('Wave 2 InlinePlanCard · TaskDetail 刷新恢复', () => {
  it('planning + plan_steps + hash/version → 恢复展示（不依赖 WS）', () => {
    const store = useTaskStore()
    store.current_task = detail({ status: 'planning' })
    const root = mount(7)

    expect(root.querySelector('[data-inline-plan]')).not.toBeNull()
    const body = text_of(root)
    expect(body).toContain('只读搜索相关文件')
    expect(body).toContain('v1')
    expect(root.querySelector('[data-inline-plan-hash]')?.textContent).toContain('#hash-from-de')
  })

  it('waiting_input 也可恢复；已开跑（executing）不显示', () => {
    const store = useTaskStore()
    store.current_task = detail({ status: 'waiting_input' })
    const waiting = mount(7)
    expect(waiting.querySelector('[data-inline-plan]')).not.toBeNull()
    app?.unmount()
    app = null
    host?.remove()

    store.current_task = detail({ status: 'executing' })
    const running = mount(7)
    expect(running.querySelector('[data-inline-plan]')).toBeNull()
  })

  it('hash/version 缺失（旧任务）→ 仍显示计划，但不展示 hash/version', () => {
    const store = useTaskStore()
    store.current_task = detail({ status: 'planning', plan_hash: null })
    const no_hash = mount(7)
    expect(no_hash.querySelector('[data-inline-plan]')).not.toBeNull()
    expect(no_hash.querySelector('[data-inline-plan-hash]')).toBeNull()
    app?.unmount()
    app = null
    host?.remove()

    store.current_task = detail({ status: 'planning', plan_version: null })
    const no_version = mount(7)
    expect(no_version.querySelector('[data-inline-plan]')).not.toBeNull()
    expect(no_version.querySelector('[data-inline-plan-version]')).toBeNull()
  })
})

describe('Wave 2 InlinePlanCard · approve / reject', () => {
  it('确认执行 → confirmTaskPlan(approve) 带 expected_plan_hash/instruction，成功后卡片消失', async () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'hash-live-0001',
      plan_version: 3,
      steps: [{ order: 1, description: '只读搜索', tool: 'file_search' }]
    })
    const root = mount(7)

    click(decide_btn(root, 'approve'))
    await flush()

    expect(mocked_confirm).toHaveBeenCalledTimes(1)
    const [task_id, payload] = mocked_confirm.mock.calls[0] as [number, TaskConfirmRequest]
    expect(task_id).toBe(7)
    expect(payload).toEqual({
      confirmed: true,
      decision: 'approve',
      expected_plan_hash: 'hash-live-0001',
      instruction: null,
      modified_steps: null
    })
    expect(store.plan_review).toBeNull()
    expect(root.querySelector('[data-inline-plan]')).toBeNull()
  })

  it('拒绝计划 → decision=reject 且 confirmed=false，意见随决策透传', async () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'hash-live-0002',
      plan_version: 1,
      steps: [{ order: 1, description: '写盘', tool: 'file_write' }]
    })
    const root = mount(7)

    type_into(root.querySelector('[data-inline-plan-instruction]'), '危险，不要写盘')
    await flush()
    click(decide_btn(root, 'reject'))
    await flush()

    expect(mocked_confirm).toHaveBeenCalledTimes(1)
    const [, payload] = mocked_confirm.mock.calls[0] as [number, TaskConfirmRequest]
    expect(payload.confirmed).toBe(false)
    expect(payload.decision).toBe('reject')
    expect(payload.instruction).toBe('危险，不要写盘')
    expect(payload.modified_steps).toBeNull()
  })
})

describe('Wave 2 InlinePlanCard · 编辑保存并确认', () => {
  it('修改步骤后「保存并确认」→ modified_steps 为编辑后的真实步骤（order 重排 1..N）', async () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'hash-edit-0001',
      plan_version: 1,
      steps: [
        { order: 1, description: '读文件', tool: 'file_read' },
        { order: 2, description: '写文件', tool: 'file_write' }
      ]
    })
    const root = mount(7)

    click(decide_btn(root, 'edit'))
    await flush()

    const descs = root.querySelectorAll<HTMLTextAreaElement>('[data-inline-plan-desc]')
    expect(descs).toHaveLength(2)
    type_into(descs[1], '只做只读校验')
    type_into(root.querySelectorAll('[data-inline-plan-tool]')[1], 'none')
    await flush()

    click(decide_btn(root, 'edit_confirm'))
    await flush()

    expect(mocked_confirm).toHaveBeenCalledTimes(1)
    const [, payload] = mocked_confirm.mock.calls[0] as [number, TaskConfirmRequest]
    expect(payload.decision).toBe('edit')
    expect(payload.expected_plan_hash).toBe('hash-edit-0001')
    expect(payload.modified_steps).toEqual([
      { order: 1, description: '读文件', tool: 'file_read' },
      { order: 2, description: '只做只读校验', tool: 'none' }
    ])
  })

  it('「放弃修改」回到只读态且不发请求', async () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'hash-edit-0002',
      plan_version: 1,
      steps: [{ order: 1, description: '读文件', tool: 'file_read' }]
    })
    const root = mount(7)

    click(decide_btn(root, 'edit'))
    await flush()
    expect(root.querySelectorAll('[data-inline-plan-desc]')).toHaveLength(1)

    click(decide_btn(root, 'cancel'))
    await flush()
    expect(root.querySelectorAll('[data-inline-plan-desc]')).toHaveLength(0)
    expect(decide_btn(root, 'approve')).not.toBeNull()
    expect(mocked_confirm).not.toHaveBeenCalled()
  })
})

describe('Wave 2 InlinePlanCard · 409 plan_stale', () => {
  it('提示「计划已更新，请重新确认」，旧计划禁止直接执行；取到新计划后可再确认', async () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'hash-old-0001',
      plan_version: 1,
      steps: [{ order: 1, description: '旧计划步骤', tool: 'none' }]
    })
    mocked_confirm.mockRejectedValueOnce(
      new ApiError(40001, '计划已更新，请刷新后重新确认')
    )
    mocked_detail.mockResolvedValue(
      detail({
        status: 'waiting_input',
        plan_hash: 'hash-new-0002',
        plan_version: 2,
        plan_steps: [{ order: 1, description: '新计划步骤', tool: 'file_search' }]
      })
    )
    const root = mount(7)

    click(decide_btn(root, 'approve'))
    await flush()

    expect(mocked_confirm).toHaveBeenCalledTimes(1)
    expect(root.querySelector('[data-inline-plan-error]')?.textContent).toContain(
      '计划已更新，请重新确认'
    )
    expect(root.querySelector('[data-inline-plan-updated]')).not.toBeNull()
    // 已用 GET /tasks/{id} 取到最新计划并整体替换
    expect(text_of(root)).toContain('新计划步骤')
    expect(text_of(root)).not.toContain('旧计划步骤')
    expect(root.querySelector('[data-inline-plan-hash]')?.textContent).toContain('#hash-new-00')

    click(decide_btn(root, 'approve'))
    await flush()
    expect(mocked_confirm).toHaveBeenCalledTimes(2)
    const [, payload] = mocked_confirm.mock.calls[1] as [number, TaskConfirmRequest]
    expect(payload.expected_plan_hash).toBe('hash-new-0002')
  })

  it('取不到新计划（详情无 hash）→ 确认/修改按钮禁用，旧 hash 不会被再次提交', async () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'hash-old-0003',
      plan_version: 1,
      steps: [{ order: 1, description: '旧计划步骤', tool: 'none' }]
    })
    mocked_confirm.mockRejectedValueOnce(new ApiError(40001, 'plan_stale'))
    mocked_detail.mockResolvedValue(detail({ status: 'planning', plan_hash: null }))
    const root = mount(7)

    click(decide_btn(root, 'approve'))
    await flush()

    expect(mocked_confirm).toHaveBeenCalledTimes(1)
    expect(decide_btn(root, 'approve')?.hasAttribute('disabled')).toBe(true)
    expect(decide_btn(root, 'edit')?.hasAttribute('disabled')).toBe(true)

    click(decide_btn(root, 'approve'))
    await flush()
    expect(mocked_confirm).toHaveBeenCalledTimes(1)
  })
})

describe('Wave 2 InlinePlanCard · plan_updated', () => {
  it('整体替换计划并提示重新确认（旧步骤不再出现）', async () => {
    const store = useTaskStore()
    store.applyPlanReview({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'hash-v1',
      plan_version: 1,
      steps: [{ order: 1, description: '第一版步骤', tool: 'none' }]
    })
    const root = mount(7)
    expect(text_of(root)).toContain('第一版步骤')
    expect(root.querySelector('[data-inline-plan-updated]')).toBeNull()

    store.applyPlanUpdated({
      task_id: 7,
      agent_id: 3,
      plan_hash: 'hash-v2',
      plan_version: 2,
      instruction: '改成只读',
      steps: [{ order: 1, description: '第二版只读步骤', tool: 'file_search' }]
    })
    await flush()

    expect(text_of(root)).toContain('第二版只读步骤')
    expect(text_of(root)).not.toContain('第一版步骤')
    expect(root.querySelector('[data-inline-plan-version]')?.textContent).toContain('v2')
    expect(root.querySelector('[data-inline-plan-updated]')?.textContent).toContain(
      '计划已更新，请重新确认'
    )
  })
})

describe('Wave 2 · 单一计划入口（AppLayout / ConversationPanel 源码门禁）', () => {
  it('当前任务计划走内联卡；只读计划不弹全局框；其他任务仍由全局弹窗兜底', () => {
    expect(LAYOUT).toContain('<PlanReviewDialog')
    expect(LAYOUT).toContain('!task_store.plan_review.readonly')
    expect(LAYOUT).toContain('!(is_workbench && pending_plan_is_current)')
    expect(LAYOUT).toMatch(
      /<ToolPermissionDialog\s+v-if="task_store\.tool_permission && !\(is_workbench && pending_tool_is_current\)"/
    )
    expect(LAYOUT).toContain('const pending_plan_is_current = computed(')
    expect(LAYOUT).toContain('const pending_tool_is_current = computed(')
  })

  it('ConversationPanel 在会话流末尾渲染内联计划卡（header.id 过滤，父级只读）', () => {
    expect(PANEL).toContain("import InlinePlanCard from './InlinePlanCard.vue'")
    expect(PANEL).toMatch(/<InlinePlanCard v-if="header" :task_id="header\.id" \/>/)
    // 计划卡紧邻内联审批，且排在审批之前（计划是执行前置门禁）
    expect(PANEL.indexOf('<InlinePlanCard')).toBeLessThan(PANEL.indexOf('<InlineToolApproval'))
    // 父级不回执：决策仍只发生在 composable / store
    expect(PANEL).not.toContain('confirmPlan')
    expect(PANEL).not.toContain('submit_decision')
  })
})