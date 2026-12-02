// @vitest-environment happy-dom
/**
 * 本文件用途：P2-03「通知点击 → 任务深链」门禁。
 * 覆盖：
 *   1. 真实路由表（`src/router/index.ts`）的 `deeplink` 与 `tasks/:task_id` 重定向口径：
 *      合法 id → 工作台 `?task={id}`（旧链接 `/tasks/:id` 归一），非法 → 工作台且不带深链；
 *   2. 真实挂载 `NotificationPanel.vue`：带 task_id 的通知点击 → `router.push('/tasks/<id>')`
 *      并关闭面板；无 task_id 的点击 → 不导航、面板不关；未读先置已读；
 *      重复点击 / 空列表 / task_id=0 不报错。
 * 边界：只验证前端 DOM 交互，不点击操作系统通知（见 doc/wavec/P2-03-报告.md）。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia, type Pinia } from 'pinia'
import { createMemoryHistory, createRouter, type RouteRecordRaw, type Router } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest'

/* 通知接口全部打桩：本文件只验证点击行为，不碰网络 */
const api_mocks = vi.hoisted(() => ({
  listNotifications: vi.fn(async () => ({ records: [], page: 1, size: 30, total: 0 })),
  getUnreadCount: vi.fn(async () => ({ count: 0 })),
  markNotificationRead: vi.fn(async () => undefined),
  markAllNotificationsRead: vi.fn(async () => undefined)
}))
vi.mock('@/api/notification', () => api_mocks)

import NotificationPanel from '@/components/NotificationPanel.vue'
import { useNotificationStore } from '@/stores/notification'
import { useUiStore } from '@/stores/ui'
import type { NotificationItem } from '@/api/notification'

/* -------------------------------------------------------------------------- */
/* 1. 路由映射（生产 router 源码门禁）                                         */
/* -------------------------------------------------------------------------- */

describe('P2-03 · 路由映射（router/index.ts 源码门禁）', () => {
  const ROUTER = readFileSync(resolve(process.cwd(), 'src/router/index.ts'), 'utf8')

  it('deeplink 入口：解析 ?url/?task/?task_id，合法 → task_detail，非法 → dashboard', () => {
    expect(ROUTER).toContain("import { parse_task_deep_link } from '@/api/desktop'")
    expect(ROUTER).toMatch(/path: 'deeplink'/)
    expect(ROUTER).toMatch(/to\.query\.url \?\? to\.query\.task \?\? to\.query\.task_id/)
    expect(ROUTER).toMatch(/const parsed = parse_task_deep_link\(raw\)/)
    expect(ROUTER).toMatch(
      /return parsed\s*\?\s*\{ name: 'task_detail', params: \{ task_id: parsed\.task_id \} \}\s*:\s*\{ name: 'dashboard' \}/
    )
  })

  it('tasks/:task_id（task_detail）把旧链接归一为工作台 ?task={id}', () => {
    expect(ROUTER).toContain("path: 'tasks/:task_id'")
    expect(ROUTER).toMatch(/name: 'task_detail'/)
    expect(ROUTER).toMatch(
      /redirect: \(to\) => \(\{ name: 'dashboard', query: \{ task: String\(to\.params\.task_id\) \} \}\)/
    )
  })
})

/* -------------------------------------------------------------------------- */
/* 2. NotificationPanel 真实挂载                                               */
/* -------------------------------------------------------------------------- */

function notification(overrides: Partial<NotificationItem> = {}): NotificationItem {
  return {
    id: 1,
    type: 'task_done',
    agent_id: 3,
    title: '任务完成',
    content: '纪要已生成',
    task_id: 12,
    is_read: true,
    read_at: new Date().toISOString(),
    created_at: new Date().toISOString(),
    ...overrides
  }
}

/**
 * 与生产同名同形状：`/tasks/:id` 命名 task_detail（桩组件，不拉真视图）。
 * 生产记录还带 `redirect → 工作台 ?task=`，那段由上方源码门禁锁住；
 * 这里只断言 push 目标与最终命中的 task_id，不复制生产 redirect 以免两处漂移。
 */
const routes: RouteRecordRaw[] = [
  { path: '/', name: 'dashboard', component: { template: '<div />' } },
  {
    path: '/tasks/:task_id',
    name: 'task_detail',
    component: { template: '<div />' }
  }
]

let pinia: Pinia
let router: Router
let app: App<Element> | null = null
let push: MockInstance<Router['push']>

beforeEach(async () => {
  // Node 26 自带 localStorage 但未提供 --localstorage-file 时为 undefined；与 k2 用例一致，显式打桩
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
  await router.push('/')
  await router.isReady()
  push = vi.spyOn(router, 'push')
})

afterEach(() => {
  app?.unmount()
  app = null
  document.body.replaceChildren()
  vi.clearAllMocks()
  vi.unstubAllGlobals()
})

function mount_panel(items: NotificationItem[]): {
  ui: ReturnType<typeof useUiStore>
  store: ReturnType<typeof useNotificationStore>
} {
  const store = useNotificationStore(pinia)
  const ui = useUiStore(pinia)
  store.notifications = items
  store.unread_count = items.filter((n) => !n.is_read).length
  ui.notification_open = true

  const host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(NotificationPanel)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  return { ui, store }
}

function rows(): HTMLElement[] {
  return Array.from(document.body.querySelectorAll<HTMLElement>('.np-row'))
}

describe('P2-03 · NotificationPanel 点击 → /tasks/<id>', () => {
  it('带 task_id 的通知：push(`/tasks/12`) + 关闭面板 + 命中 task_detail', async () => {
    const { ui } = mount_panel([notification({ task_id: 12 })])
    await nextTick()
    expect(rows()).toHaveLength(1)

    rows()[0].click()
    await vi.waitFor(() => expect(push).toHaveBeenCalledWith('/tasks/12'))
    await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('task_detail'))
    expect(router.currentRoute.value.params.task_id).toBe('12')
    expect(ui.notification_open).toBe(false)
  })

  it('无 task_id 的通知：不导航，面板保持打开', async () => {
    const { ui } = mount_panel([notification({ task_id: null, is_read: false })])
    await nextTick()

    rows()[0].click()
    await nextTick()
    await Promise.resolve()
    expect(push).not.toHaveBeenCalled()
    expect(router.currentRoute.value.name).toBe('dashboard')
    expect(ui.notification_open).toBe(true)
  })

  it('未读通知先标记已读（走打桩接口），再按 task_id 跳转', async () => {
    mount_panel([notification({ id: 5, task_id: 33, is_read: false })])
    await nextTick()

    rows()[0].click()
    await vi.waitFor(() => expect(push).toHaveBeenCalledWith('/tasks/33'))
    expect(api_mocks.markNotificationRead).toHaveBeenCalledWith(5)
  })

  it('重复点击同一条通知：两次 push 都是 /tasks/7，路由稳定', async () => {
    mount_panel([notification({ task_id: 7 })])
    await nextTick()
    const row = rows()[0]
    row.click()
    await vi.waitFor(() => expect(push).toHaveBeenCalledTimes(1))
    row.click()
    await nextTick()
    await new Promise((r) => setTimeout(r, 0))

    expect(push.mock.calls.map((call) => call[0])).toEqual(['/tasks/7', '/tasks/7'])
    expect(router.currentRoute.value.params.task_id).toBe('7')
    expect(api_mocks.markNotificationRead).not.toHaveBeenCalled()
  })

  it('空列表：显示空态，没有可点击行，不产生导航', async () => {
    mount_panel([])
    await nextTick()
    expect(rows()).toHaveLength(0)
    expect(document.body.querySelector('.np__empty')).not.toBeNull()
    expect(push).not.toHaveBeenCalled()
  })

  it('task_id=0 的通知不深链（只标记已读）', async () => {
    mount_panel([notification({ id: 9, task_id: 0, is_read: false })])
    await nextTick()
    rows()[0].click()
    await nextTick()
    await Promise.resolve()
    expect(push).not.toHaveBeenCalled()
    expect(api_mocks.markNotificationRead).toHaveBeenCalledWith(9)
  })

  it('多条通知按未读优先排序，点击各自 task_id 互不串台', async () => {
    mount_panel([
      notification({ id: 1, task_id: 11, is_read: true }),
      notification({ id: 2, task_id: 22, is_read: false })
    ])
    await nextTick()
    const all = rows()
    expect(all).toHaveLength(2)
    expect(all[0].textContent).toContain('22')

    all[0].click()
    await vi.waitFor(() => expect(push).toHaveBeenCalledWith('/tasks/22'))
  })
})