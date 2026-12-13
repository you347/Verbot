// @vitest-environment happy-dom
/**
 * 本文件用途：Wave 1 Lane C「工作台内联工具审批卡」门禁。
 * 覆盖：
 *   1. 无请求不渲染；单请求展示 tool / 命令原文 / 工作区 / 风险 / 剩余秒数 / 状态；
 *   2. 按钮回执（拒绝 / 本任务内允许 / 允许一次）打到 store 并带对 task_id；提交中禁用；
 *   3. failed 展示原因 + 重试（复用最近一次决定）；
 *   4. 多个请求计数（还有 N 个待审批）+ 本地过期只读；
 *   5. 其他任务的待审批提示「见『需要我』」；
 *   6. workbench 抑制全局 ToolPermissionDialog（AppLayout 源码门禁，PlanReviewDialog 不受影响）；
 *   7. ConversationPanel 只读接线：按 header.id 过滤 pendingPermissions，父级不回执。
 * 说明：组件真实挂载（happy-dom + createApp），store 用真实实现、HTTP 打桩（vi.mock @/api/task），
 *       不是浏览器端 E2E；AppLayout / ConversationPanel 两处沿用仓库既有 readFileSync 静态门禁写法。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { computed, createApp, defineComponent, h, nextTick, type App } from 'vue'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { ApiError } from '@/api/request'
import type { ToolPermissionEventData } from '@/ws/client'

vi.mock('@/api/task', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/task')>()
  return {
    ...actual,
    submitToolPermission: vi.fn(),
    getPendingToolPermissions: vi.fn()
  }
})

import { getPendingToolPermissions, submitToolPermission } from '@/api/task'
import { useTaskStore, type ToolPermissionRequest } from '@/stores/task'
import InlineToolApproval from '@/components/workbench/InlineToolApproval.vue'

const mocked_submit = vi.mocked(submitToolPermission)
const mocked_pending = vi.mocked(getPendingToolPermissions)

const LAYOUT = readFileSync(resolve(process.cwd(), 'src/components/AppLayout.vue'), 'utf8')
const PANEL = readFileSync(
  resolve(process.cwd(), 'src/components/workbench/ConversationPanel.vue'),
  'utf8'
)

let event_seq = 0

/** FIXTURE：一条 tool_permission_request（WS 事件） */
function evt(overrides: Partial<ToolPermissionEventData> = {}): ToolPermissionEventData {
  event_seq += 1
  return {
    request_id: `req-${event_seq}`,
    task_id: 7,
    agent_id: 3,
    tool: 'shell_exec',
    args: { command: 'echo hello' },
    workspace_path: 'C:/work',
    risk: 'high',
    expires_in: 120,
    reason: '高风险命令需确认',
    run_id: 'run-1',
    args_hash: 'hash-1',
    policy_version: 'policy-v1',
    step_order: 2,
    tool_call_id: 'call-1',
    expires_at: new Date(Date.now() + 120_000).toISOString(),
    ...overrides
  }
}

function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

let app: App | null = null
let host: HTMLElement | null = null
let pinia: Pinia

function mount(props: Record<string, unknown>): HTMLElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(InlineToolApproval, props)
  app.use(pinia)
  app.mount(host)
  return host
}

/**
 * 模拟父级（ConversationPanel）：按 task_id 过滤 store.pendingPermissions 后传入。
 * 用响应式包装，才能断言「回执成功后卡片随队列移除」。
 */
function mount_with_store(task_id = 7, other_tasks_count = 0): HTMLElement {
  const Host = defineComponent({
    setup() {
      const store = useTaskStore()
      const requests = computed<ToolPermissionRequest[]>(() =>
        store.pendingPermissions.filter((item) => item.task_id === task_id)
      )
      return () =>
        h(InlineToolApproval, {
          requests: requests.value,
          task_id,
          other_tasks_count
        })
    }
  })
  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(Host)
  app.use(pinia)
  app.mount(host)
  return host
}

async function flush(times = 8): Promise<void> {
  for (let i = 0; i < times; i++) await Promise.resolve()
  await nextTick()
}

function click(el: Element | null): void {
  if (!el) throw new Error('目标元素不存在')
  el.dispatchEvent(new MouseEvent('click', { bubbles: true }))
}

function text_of(el: HTMLElement): string {
  return (el.textContent ?? '').replace(/\s+/g, ' ').trim()
}

function decisions(root: HTMLElement): HTMLElement[] {
  return Array.from(root.querySelectorAll<HTMLElement>('[data-inline-decide]'))
}

beforeEach(() => {
  pinia = createPinia()
  setActivePinia(pinia)
  mocked_submit.mockReset()
  mocked_pending.mockReset()
  mocked_submit.mockResolvedValue(null)
  mocked_pending.mockResolvedValue([])
})

afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  host = null
  document.body.innerHTML = ''
})

describe('Lane C InlineToolApproval · 渲染门槛与信息完整', () => {
  it('无请求时不渲染整块（无遮罩、无空卡）', () => {
    const root = mount({ requests: [], task_id: 7 })
    expect(root.querySelector('[data-inline-approval]')).toBeNull()
    expect(text_of(root)).toBe('')
  })

  it('单请求展示 tool、命令原文、工作区、风险、剩余秒数与状态', () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-one', args: { command: 'rm -rf build' } }))
    const root = mount_with_store()

    const card = root.querySelector('[data-request-id="r-one"]')
    expect(card).not.toBeNull()
    const body = text_of(root)
    expect(body).toContain('shell_exec')
    expect(body).toContain('rm -rf build')
    expect(body).toContain('C:/work')
    expect(body).toContain('高（high）')
    expect(body).toContain('剩余')
    expect(body).toContain('待审批')
    expect(decisions(root).map((btn) => btn.dataset.inlineDecide)).toEqual([
      'deny',
      'allow_task',
      'allow_once'
    ])
    // 非模态：不产生 dialog / mask 结构
    expect(root.querySelector('[aria-modal="true"]')).toBeNull()
  })

  it('参数无 command 时回退为 JSON 原文（限高滚动区）', () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-json', args: { path: 'a.txt', mode: 'rw' } }))
    const root = mount_with_store()
    const pre = root.querySelector('[data-inline-args]')
    expect(pre?.textContent).toContain('"path": "a.txt"')
    expect(pre?.tagName).toBe('PRE')
  })
})

describe('Lane C InlineToolApproval · 决策回执', () => {
  it('点击「允许一次」→ store 收到 (request_id, allow_once, task_id)，成功后卡片随队列移除', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-once' }))
    const root = mount_with_store()

    click(root.querySelector('[data-inline-decide="allow_once"]'))
    await flush()

    expect(mocked_submit).toHaveBeenCalledTimes(1)
    expect(mocked_submit).toHaveBeenCalledWith(7, 'r-once', 'allow_once')
    expect(store.pendingPermissions).toHaveLength(0)
    expect(root.querySelector('[data-inline-approval]')).toBeNull()
  })

  it('「拒绝」「本任务内允许」分别回执 deny / allow_task', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-deny', task_id: 9 }))
    store.applyToolPermission(evt({ request_id: 'r-task', task_id: 9 }))
    const root = mount_with_store(9)

    click(root.querySelector('[data-request-id="r-deny"] [data-inline-decide="deny"]'))
    await flush()
    expect(mocked_submit).toHaveBeenCalledWith(9, 'r-deny', 'deny')

    click(root.querySelector('[data-request-id="r-task"] [data-inline-decide="allow_task"]'))
    await flush()
    expect(mocked_submit).toHaveBeenCalledWith(9, 'r-task', 'allow_task')
    expect(store.pendingPermissions).toHaveLength(0)
  })

  it('提交中三按钮禁用且不重复发请求', async () => {
    const store = useTaskStore()
    const gate = deferred<null>()
    mocked_submit.mockReturnValueOnce(gate.promise)
    store.applyToolPermission(evt({ request_id: 'r-busy' }))
    const root = mount_with_store()

    click(root.querySelector('[data-inline-decide="allow_once"]'))
    await flush()
    expect(store.pendingPermissions[0]?.status).toBe('submitting')
    expect(text_of(root)).toContain('提交中')
    expect(decisions(root).every((btn) => btn.hasAttribute('disabled'))).toBe(true)

    click(root.querySelector('[data-inline-decide="deny"]'))
    await flush()
    expect(mocked_submit).toHaveBeenCalledTimes(1)

    gate.resolve(null)
    await flush()
    expect(store.pendingPermissions).toHaveLength(0)
  })
})

describe('Lane C InlineToolApproval · 失败重试', () => {
  it('failed 显示原因与重试按钮；重试复用最近一次决定', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-fail' }))
    mocked_submit.mockRejectedValueOnce(new ApiError(50001, '上游 500'))
    await store.respondToolPermission('r-fail', 'allow_task', 7)

    const root = mount_with_store()
    expect(root.querySelector('[data-inline-error]')?.textContent).toContain('上游 500')
    expect(text_of(root)).toContain('提交失败')

    mocked_submit.mockResolvedValueOnce(null)
    click(root.querySelector('[data-inline-retry]'))
    await flush()

    expect(mocked_submit).toHaveBeenCalledTimes(2)
    expect(mocked_submit).toHaveBeenLastCalledWith(7, 'r-fail', 'allow_task')
    expect(store.pendingPermissions).toHaveLength(0)
  })
})

describe('Lane C InlineToolApproval · 多请求与过期只读', () => {
  it('多个请求逐条渲染并提示「还有 1 个待审批」；回执一条不影响另一条', async () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-a', tool: 'shell_exec' }))
    store.applyToolPermission(evt({ request_id: 'r-b', tool: 'code_exec' }))
    const root = mount_with_store()

    expect(root.querySelectorAll('[data-request-id]')).toHaveLength(2)
    expect(text_of(root)).toContain('还有 1 个待审批')

    click(root.querySelector('[data-request-id="r-a"] [data-inline-decide="deny"]'))
    await flush()
    expect(store.pendingPermissions.map((item) => item.request_id)).toEqual(['r-b'])
    expect(root.querySelectorAll('[data-request-id]')).toHaveLength(1)
  })

  it('本地倒计时归零 → 卡片降级为已过期只读（无按钮），不计入待审批', () => {
    const store = useTaskStore()
    store.applyToolPermission(
      evt({
        request_id: 'r-stale',
        expires_at: new Date(Date.now() - 5_000).toISOString()
      })
    )
    store.applyToolPermission(evt({ request_id: 'r-live' }))
    const root = mount_with_store()

    const stale = root.querySelector('[data-request-id="r-stale"]')
    expect(stale?.querySelector('[data-inline-expired]')).not.toBeNull()
    expect(stale?.querySelectorAll('[data-inline-decide]')).toHaveLength(0)
    expect(text_of(root)).toContain('已过期 1 个')
    // 未过期那条仍可操作
    expect(
      root.querySelector('[data-request-id="r-live"] [data-inline-decide="allow_once"]')
    ).not.toBeNull()
  })

  it('store 已标记 expired 的请求只读展示（不提供重试/决策）', () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-gone' }))
    store.expireToolPermission('r-gone', 7)
    const root = mount({ requests: [...store.expiredPermissions], task_id: 7 })

    expect(text_of(root)).toContain('已过期')
    expect(root.querySelector('[data-inline-expired]')).not.toBeNull()
    expect(decisions(root)).toHaveLength(0)
    expect(root.querySelector('[data-inline-retry]')).toBeNull()
  })

  it('其他任务的待审批只提示「见『需要我』」', () => {
    const store = useTaskStore()
    store.applyToolPermission(evt({ request_id: 'r-mine' }))
    const root = mount_with_store(7, 2)

    expect(root.querySelector('[data-inline-other-hint]')?.textContent).toContain(
      '其他任务的待审批见「需要我」'
    )
    expect(root.querySelectorAll('[data-request-id]')).toHaveLength(1)
  })
})

describe('Lane C AppLayout · workbench 抑制全局弹窗（源码门禁）', () => {
  it('工作台只抑制当前任务的 ToolPermissionDialog，其他任务仍弹窗', () => {
    expect(LAYOUT).toMatch(
      /<ToolPermissionDialog\s+v-if="task_store\.tool_permission && !\(is_workbench && pending_tool_is_current\)"/
    )
    expect(LAYOUT).toContain('const pending_tool_is_current = computed(')
    expect(LAYOUT).toContain('const is_workbench = computed(')
    expect(LAYOUT).toContain("route.path.startsWith('/dashboard')")
    expect(LAYOUT).toContain("route.path.startsWith('/chat/')")
  })

  it('PlanReviewDialog 与工具审批同口径：只读计划不弹窗；当前任务内联、其他任务弹窗', () => {
    expect(LAYOUT).toContain('<PlanReviewDialog')
    expect(LAYOUT).toContain('!task_store.plan_review.readonly')
    expect(LAYOUT).toContain('!(is_workbench && pending_plan_is_current)')
    expect(LAYOUT).toContain('const pending_plan_is_current = computed(')
  })
})

describe('Lane C ConversationPanel · 内联卡接线（只读）', () => {
  it('按 header.id 过滤 pendingPermissions 并传入 task_id / 其他任务计数', () => {
    expect(PANEL).toContain("import InlineToolApproval from './InlineToolApproval.vue'")
    expect(PANEL).toContain('inline_approvals')
    expect(PANEL).toContain('task_store.pendingPermissions.filter((item) => item.task_id === task_id)')
    expect(PANEL).toContain('other_task_approvals')
    expect(PANEL).toContain(':task_id="header.id"')
    expect(PANEL).toContain(':other_tasks_count="other_task_approvals"')
    expect(PANEL).toMatch(/<InlineToolApproval\s+v-if="header"/)
  })

  it('父级不回执：状态写入仍只发生在 InlineToolApproval / store', () => {
    expect(PANEL).not.toContain('respondToolPermission')
    expect(PANEL).not.toContain('retryToolPermission')
    expect(PANEL).not.toContain('expireToolPermission')
  })
})