// @vitest-environment happy-dom
/**
 * 本文件用途：Wave 1 Lane A「需要我」聚合页与侧栏徽标前端门禁。
 * 覆盖：
 *   1. NeedsMe 按后端派生 stage 归组：person/answer → 待你回答；person/recovery/paused → 待恢复/已暂停；
 *      非 person 阶段不进任何分组；
 *   2. 全部为空时的明确空态；
 *   3. 侧栏「需要我」徽标 = person 阶段任务 + 实时待确认（计划/审批/澄清，按 task_id 去重），为 0 时隐藏；
 *   4. 工具待审批分组：live pendingPermissions → 工具待审批组，展示工具名 / 风险 / 工作区。
 *
 * 说明：
 *   - 真实挂载真实组件（happy-dom + createApp），沿用 tests/p2-03-notification-panel.spec.ts 的挂载写法；
 *   - 仓库未安装 `@vue/test-utils`（且本任务禁改 package.json），故使用其等价的 createApp 挂载，
 *     不依赖真实网络：`@/api/task` 的 listTasks 与 `@/api/session` 的 listSessions 均打桩。
 */
import { createApp, h, nextTick, type App } from 'vue'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { createMemoryHistory, createRouter, type RouteRecordRaw, type Router } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

/* -------------------------- 打桩：不碰真实网络 -------------------------- */

const task_mocks = vi.hoisted(() => ({
  listTasks: vi.fn(async () => ({ records: [] as unknown[], page: 1, size: 50, total: 0 }))
}))
const session_mocks = vi.hoisted(() => ({
  listSessions: vi.fn(async () => ({ records: [] as unknown[], page: 1, size: 50, total: 0 }))
}))
const resource_mocks = vi.hoisted(() => ({
  listOutputs: vi.fn(async () => ({ records: [] as unknown[], page: 1, size: 100, total: 0 }))
}))
const notification_mocks = vi.hoisted(() => ({
  listNotifications: vi.fn(async () => ({ records: [] as unknown[], page: 1, size: 20, total: 0 })),
  getUnreadCount: vi.fn(async () => ({ count: 0 })),
  markNotificationRead: vi.fn(async () => null),
  markAllNotificationsRead: vi.fn(async () => null)
}))

vi.mock('@/api/task', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/task')>()
  return { ...actual, listTasks: task_mocks.listTasks }
})
vi.mock('@/api/session', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/session')>()
  return { ...actual, listSessions: session_mocks.listSessions }
})
vi.mock('@/api/resource', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/resource')>()
  return { ...actual, listOutputs: resource_mocks.listOutputs }
})
vi.mock('@/api/notification', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/notification')>()
  return { ...actual, ...notification_mocks }
})

import NeedsMe from '@/views/NeedsMe.vue'
import AppSidebar from '@/components/shell/AppSidebar.vue'
import { useTaskStore } from '@/stores/task'
import { useClarifyStore } from '@/stores/clarify'
import type { TaskListItem } from '@/api/task'
import type { ToolPermissionEventData } from '@/ws/client'

/* ------------------------------ 测试脚手架 ------------------------------ */

const routes: RouteRecordRaw[] = [
  { path: '/', name: 'dashboard', component: { template: '<div />' } },
  { path: '/needs-me', name: 'needs_me', component: { template: '<div />' } },
  { path: '/chat/:session_id', name: 'chat', component: { template: '<div />' } },
  { path: '/:pathMatch(.*)*', component: { template: '<div />' } }
]

let pinia: Pinia
let router: Router
let app: App<Element> | null = null

beforeEach(async () => {
  // happy-dom 下 localStorage 可用；仍显式打桩，避免 Node 未开 --localstorage-file 时的差异
  const storage = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storage.get(key) ?? null,
    setItem: (key: string, value: string) => void storage.set(key, value),
    removeItem: (key: string) => void storage.delete(key),
    clear: () => storage.clear()
  })
  pinia = createPinia()
  setActivePinia(pinia)
  router = createRouter({ history: createMemoryHistory(), routes })
  await router.push('/needs-me')
  await router.isReady()
  task_mocks.listTasks.mockReset()
  task_mocks.listTasks.mockResolvedValue({ records: [], page: 1, size: 50, total: 0 })
  session_mocks.listSessions.mockReset()
  session_mocks.listSessions.mockResolvedValue({ records: [], page: 1, size: 50, total: 0 })
  resource_mocks.listOutputs.mockReset()
  resource_mocks.listOutputs.mockResolvedValue({ records: [], page: 1, size: 100, total: 0 })
  notification_mocks.listNotifications.mockReset()
  notification_mocks.listNotifications.mockResolvedValue({ records: [], page: 1, size: 20, total: 0 })
  notification_mocks.markNotificationRead.mockReset()
  notification_mocks.getUnreadCount.mockReset()
  notification_mocks.getUnreadCount.mockResolvedValue({ count: 0 })
})

afterEach(() => {
  app?.unmount()
  app = null
  document.body.replaceChildren()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

function mount(component: unknown, props: Record<string, unknown> = {}): void {
  const host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp({ render: () => h(component as never, props) })
  app.use(pinia)
  app.use(router)
  app.mount(host)
}

function group(key: string): HTMLElement | null {
  return document.body.querySelector<HTMLElement>(`.grp[data-group="${key}"]`)
}

function group_count(key: string): string | null {
  return group(key)?.querySelector<HTMLElement>('.grp__n')?.textContent?.trim() ?? null
}

let seq = 0
function task(overrides: Partial<TaskListItem> = {}): TaskListItem {
  seq += 1
  return {
    id: seq,
    agent_id: 3,
    session_id: `session-${seq}`,
    title: `任务 ${seq}`,
    status: 'executing',
    stage: 'working',
    command_mode: 'goal',
    input_type: 'text',
    retry_count: 0,
    pinned: false,
    started_at: null,
    completed_at: null,
    created_at: new Date().toISOString(),
    ...overrides
  }
}

function set_tasks(records: TaskListItem[]): void {
  task_mocks.listTasks.mockResolvedValue({ records, page: 1, size: 50, total: records.length })
}

function permission(overrides: Partial<ToolPermissionEventData> = {}): ToolPermissionEventData {
  return {
    request_id: `req-${Math.random().toString(36).slice(2)}`,
    task_id: 7,
    agent_id: 3,
    tool: 'shell_exec',
    args: { command: 'echo hello' },
    workspace_path: 'C:/work',
    risk: 'high',
    expires_in: 120,
    reason: '高风险命令需确认',
    expires_at: new Date(Date.now() + 120_000).toISOString(),
    ...overrides
  }
}

/** 合法 clarify metadata（applyClarify 解析后进入 awaiting_input） */
function clarify_metadata(cardId: string): Record<string, unknown> {
  return {
    cardId,
    round: 1,
    slots: ['tone'],
    questions: [{ slot: 'tone', question: '语气？', options: [], allowOther: true, defaultIfSkipped: null }],
    resumeToken: `rt-${cardId}`,
    allowOther: true,
    defaultIfSkipped: {},
    status: 'awaiting_input'
  }
}

/* ------------------------------ NeedsMe 归组 ------------------------------ */

describe('NeedsMe · 按 stage 归组（真实派生阶段）', () => {
  it('person/answer → 等待补充；person/recovery + person/paused + error → 执行异常；working 不出现', async () => {
    set_tasks([
      task({ id: 10, title: '需要我回答', stage: 'person/answer', status: 'waiting_input' }),
      task({ id: 11, title: '需要重跑', stage: 'person/recovery', status: 'error' }),
      task({ id: 12, title: '已暂停任务', stage: 'person/paused', status: 'paused' }),
      task({ id: 13, title: '普通执行中', stage: 'working', status: 'executing' })
    ])

    mount(NeedsMe)

    await vi.waitFor(() => expect(group('supplement')).not.toBeNull())
    await vi.waitFor(() => expect(group('exception')).not.toBeNull())

    expect(group_count('supplement')).toBe('1')
    expect(group_count('exception')).toBe('2')
    expect(group('supplement')?.textContent).toContain('需要我回答')
    expect(group('exception')?.textContent).toContain('需要重跑')
    expect(group('exception')?.textContent).toContain('已暂停任务')
    // working 阶段不进任何「需要我」分组
    expect(document.body.textContent).not.toContain('普通执行中')
  })

  it('全部为空时给出明确空态', async () => {
    set_tasks([])
    mount(NeedsMe)

    const empty = await vi.waitFor(() => {
      const el = document.body.querySelector<HTMLElement>('.needs__empty')
      expect(el).not.toBeNull()
      return el
    })
    expect(empty?.textContent).toContain('目前没有需要你处理的事项')
    expect(document.body.querySelectorAll('.grp')).toHaveLength(0)
  })
})

/* ------------------------------ 待审批分组 ------------------------------ */

describe('NeedsMe · 工具待审批分组（live pendingPermissions）', () => {
  it('pendingPermissions → 工具待审批组，展示工具名 / 风险 / 工作区', async () => {
    set_tasks([])
    const task_store = useTaskStore(pinia)
    task_store.applyToolPermission(
      permission({ request_id: 'p-1', task_id: 20, tool: 'shell_exec', risk: 'high', workspace_path: 'C:/proj' })
    )

    mount(NeedsMe)

    await vi.waitFor(() => expect(group('confirm')).not.toBeNull())
    expect(group_count('confirm')).toBe('1')
    const row = group('confirm')?.querySelector('.nrow')
    expect(row?.textContent).toContain('shell_exec')
    expect(row?.textContent).toContain('high')
    expect(row?.textContent).toContain('C:/proj')
  })

  it('澄清卡（awaiting_input 且 taskId 非空）进入等待补充组', async () => {
    set_tasks([])
    const clarify_store = useClarifyStore(pinia)
    clarify_store.applyClarify(clarify_metadata('card-x'), 30)

    mount(NeedsMe)

    await vi.waitFor(() => expect(group('supplement')).not.toBeNull())
    expect(group_count('supplement')).toBe('1')
    expect(group('supplement')?.textContent).toContain('澄清待确认')
  })
})

/* ------------------------------ P2-B 个人收件箱 ------------------------------ */

describe('NeedsMe · 个人待办收件箱（等待验收 / 通知 / 排序）', () => {
  it('已完成且有真实产出的任务进入等待验收；点击后本地标记不再显示', async () => {
    set_tasks([
      task({ id: 41, title: '生成报告', status: 'done', stage: 'ended' }),
      task({ id: 42, title: '没有产出的完成', status: 'done', stage: 'ended' })
    ])
    resource_mocks.listOutputs.mockResolvedValue({
      records: [
        { id: 1, task_id: 41, file_name: 'report.md', is_deleted: false },
        { id: 2, task_id: 41, file_name: 'chart.png', is_deleted: false }
      ],
      page: 1,
      size: 100,
      total: 2
    })

    mount(NeedsMe)
    await vi.waitFor(() => expect(group('review')).not.toBeNull())
    expect(group_count('review')).toBe('1')
    expect(group('review')?.textContent).toContain('生成报告')
    expect(group('review')?.textContent).toContain('已生成 2 个产出，请检查')
    expect(document.body.textContent).not.toContain('没有产出的完成')

    group('review')?.querySelector<HTMLAnchorElement>('.nrow')?.click()
    await nextTick()
    app?.unmount()
    app = null
    document.body.replaceChildren()

    mount(NeedsMe)
    await vi.waitFor(() => expect(group('review')).toBeNull())
  })

  it('未读通知进入普通通知组；分组按 等待确认→等待补充→执行异常→等待验收→普通通知 排序', async () => {
    set_tasks([
      task({ id: 51, title: '待确认计划', status: 'planning', stage: 'working' }),
      task({ id: 52, title: '待回答', status: 'waiting_input', stage: 'person/answer' }),
      task({ id: 53, title: '执行失败', status: 'error', stage: 'working' }),
      task({ id: 54, title: '已完成报告', status: 'done', stage: 'ended' })
    ])
    resource_mocks.listOutputs.mockResolvedValue({
      records: [{ id: 9, task_id: 54, file_name: 'out.md', is_deleted: false }],
      page: 1,
      size: 100,
      total: 1
    })
    notification_mocks.listNotifications.mockResolvedValue({
      records: [
        {
          id: 3,
          type: 'task_done',
          title: '任务完成通知',
          content: '报告已生成',
          task_id: 54,
          is_read: false,
          read_at: null,
          created_at: '2026-12-22T10:00:00Z'
        }
      ],
      page: 1,
      size: 20,
      total: 1
    })

    mount(NeedsMe)
    await vi.waitFor(() => expect(group('notifications')).not.toBeNull())

    const order = Array.from(document.body.querySelectorAll<HTMLElement>('.grp')).map(
      (el) => el.getAttribute('data-group')
    )
    expect(order).toEqual(['confirm', 'supplement', 'exception', 'review', 'notifications'])
    expect(group('notifications')?.textContent).toContain('任务完成通知')
    expect(group('notifications')?.textContent).toContain('报告已生成')

    group('notifications')?.querySelector<HTMLAnchorElement>('.nrow')?.click()
    await nextTick()
    expect(notification_mocks.markNotificationRead).toHaveBeenCalledWith(3)
  })
})

/* ------------------------------ 侧栏徽标计数 ------------------------------ */

function needs_nav(): HTMLElement | null {
  const links = Array.from(document.body.querySelectorAll<HTMLElement>('a.snav'))
  return links.find((link) => link.textContent?.includes('需要我')) ?? null
}

function needs_badge_text(): string {
  return needs_nav()?.querySelector<HTMLElement>('.snav__badge')?.textContent?.trim() ?? ''
}

describe('AppSidebar · 需要我徽标', () => {
  it('计数 = person 阶段任务 + 实时待确认（去重按 task_id），并渲染徽标', async () => {
    const task_store = useTaskStore(pinia)
    // 已加载任务：person 阶段 1 / 2，working 3 不计入 stage 部分
    task_store.tasks = [
      task({ id: 1, stage: 'person/answer' }),
      task({ id: 2, stage: 'person/paused' }),
      task({ id: 3, stage: 'working' })
    ]
    // 实时：plan_review 命中已存在任务 3，审批命中新任务 4，澄清命中已存在任务 1
    task_store.plan_review = { task_id: 3, agent_id: 3, steps: [] }
    task_store.applyToolPermission(permission({ request_id: 'b-1', task_id: 4 }))
    const clarify_store = useClarifyStore(pinia)
    clarify_store.applyClarify(clarify_metadata('card-badge'), 1)

    mount(AppSidebar, { open: false })
    await nextTick()

    // 去重后应为 {1, 2, 3, 4} = 4（任务 1 同时是 person 与澄清，只计一次）
    expect(needs_nav()).not.toBeNull()
    expect(needs_badge_text()).toBe('4')
  })

  it('没有任何待办时徽标隐藏（为 0 不出徽标）', async () => {
    const task_store = useTaskStore(pinia)
    task_store.tasks = [task({ id: 1, stage: 'working' })]
    task_store.plan_review = null
    task_store.clearToolPermission()
    useClarifyStore(pinia).reset()

    mount(AppSidebar, { open: false })
    await nextTick()

    expect(needs_nav()).not.toBeNull()
    expect(needs_badge_text()).toBe('')
  })
})