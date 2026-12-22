// @vitest-environment happy-dom
/**
 * P2-A Windows 首次使用引导门禁：
 *   1. 纯状态：完成/跳过/默认安全权限；danger_full_access 永不写入或读出；
 *   2. 引导组件：服务就绪/失败重试与诊断、模型选择+真实连接测试结果、默认工作区、权限、只读示例任务；
 *   3. 不暴露服务拓扑；路由守卫首次登录进入引导；只读示例权限一次性传递。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createApp, nextTick } from 'vue'
import { createPinia } from 'pinia'
import { createMemoryHistory, createRouter } from 'vue-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  ONBOARDING_KEY,
  FIRST_TASK_PROMPT,
  complete_onboarding,
  is_onboarding_completed,
  read_default_new_task_permission,
  read_onboarding,
  save_onboarding
} from '@/utils/onboarding'
import { useUiStore } from '@/stores/ui'
import Welcome from '@/views/Welcome.vue'

const ROOT = process.cwd()
const WELCOME = readFileSync(resolve(ROOT, 'src/views/Welcome.vue'), 'utf8')
const ROUTER = readFileSync(resolve(ROOT, 'src/router/index.ts'), 'utf8')
const LOGIN = readFileSync(resolve(ROOT, 'src/views/Login.vue'), 'utf8')
const DASHBOARD = readFileSync(resolve(ROOT, 'src/views/Dashboard.vue'), 'utf8')
const MODELS_API = readFileSync(resolve(ROOT, 'src/api/models.ts'), 'utf8')
const MODELS_PAGE = readFileSync(resolve(ROOT, 'src/react/pages/Models.tsx'), 'utf8')

const mocks = vi.hoisted(() => ({
  getAgentsStatus: vi.fn(),
  testModelConnection: vi.fn(),
  listModels: vi.fn(),
  listProjects: vi.fn(),
  resolveWorkspace: vi.fn(),
  pick_directory_native: vi.fn()
}))

vi.mock('@/api/agent', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/agent')>()
  return { ...actual, getAgentsStatus: mocks.getAgentsStatus }
})
vi.mock('@/api/models', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/models')>()
  return {
    ...actual,
    testModelConnection: mocks.testModelConnection,
    listModels: mocks.listModels
  }
})
vi.mock('@/api/projects', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/projects')>()
  return { ...actual, listProjects: mocks.listProjects }
})
vi.mock('@/api/workspace', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/workspace')>()
  return { ...actual, resolveWorkspace: mocks.resolveWorkspace }
})
vi.mock('@/api/folderPicker', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/folderPicker')>()
  return { ...actual, pick_directory_native: mocks.pick_directory_native }
})

function model_item() {
  return {
    id: 5,
    api_key_id: 3,
    provider: 'bailian',
    model_name: 'qwen3.8-flash',
    display_name: 'Qwen Flash',
    base_url: null,
    context_window: 128000,
    supports_vision: false,
    enable_thinking: false,
    thinking_mode: 'none' as const,
    thinking_levels: [],
    thinking_budget_max: null,
    is_active: true,
    sort_order: 0,
    created_at: '2026-12-22T00:00:00Z'
  }
}

function project_item() {
  return {
    id: 9,
    name: '我的项目',
    workspace_path: '/workspaces/demo',
    folders: [{ path: '/workspaces/demo', primary: true }],
    folders_version: 1,
    pinned: false,
    archived: false,
    is_inbox: false,
    session_count: 0,
    last_message_at: null,
    created_at: '2026-12-22T00:00:00Z',
    updated_at: '2026-12-22T00:00:00Z'
  }
}

const mounted: { app: ReturnType<typeof createApp>; host: HTMLElement }[] = []

afterEach(() => {
  for (const entry of mounted.splice(0)) {
    entry.app.unmount()
    entry.host.remove()
  }
  document.body.innerHTML = ''
})

function memory_storage(): Storage {
  const map = new Map<string, string>()
  return {
    get length() {
      return map.size
    },
    clear: () => map.clear(),
    getItem: (key: string) => (map.has(key) ? (map.get(key) as string) : null),
    key: (index: number) => Array.from(map.keys())[index] ?? null,
    removeItem: (key: string) => {
      map.delete(key)
    },
    setItem: (key: string, value: string) => {
      map.set(key, String(value))
    }
  }
}

beforeEach(() => {
  // happy-dom/Node 未开 --localstorage-file 时没有全局 localStorage；显式内存桩
  const storage = memory_storage()
  vi.stubGlobal('localStorage', storage)
  Object.defineProperty(window, 'localStorage', { configurable: true, value: storage })
  localStorage.clear()
  mocks.getAgentsStatus.mockReset()
  mocks.getAgentsStatus.mockResolvedValue([])
  mocks.testModelConnection.mockReset()
  mocks.listModels.mockReset()
  mocks.listModels.mockResolvedValue([model_item()])
  mocks.listProjects.mockReset()
  mocks.listProjects.mockResolvedValue([project_item()])
  mocks.resolveWorkspace.mockReset()
  mocks.resolveWorkspace.mockImplementation(async (path: string) => ({
    input_path: path,
    normalized_path: path,
    display_path: path,
    host_path: path
  }))
  mocks.pick_directory_native.mockReset()
  mocks.pick_directory_native.mockResolvedValue({ ok: false, path: null })
})

async function mount_welcome(): Promise<{
  host: HTMLElement
  router: ReturnType<typeof createRouter>
  pinia: ReturnType<typeof createPinia>
  ui: ReturnType<typeof useUiStore>
}> {
  const pinia = createPinia()
  const router = createRouter({
    history: createMemoryHistory(),
    routes: [
      { path: '/welcome', name: 'welcome', component: { template: '<div />' } },
      { path: '/dashboard', name: 'dashboard', component: { template: '<div />' } },
      { path: '/settings/models', name: 'settings_models', component: { template: '<div />' } },
      { path: '/login', name: 'login', component: { template: '<div />' } }
    ]
  })
  await router.push('/welcome')
  await router.isReady()
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(Welcome)
  app.use(pinia)
  app.use(router)
  app.mount(host)
  mounted.push({ app, host })
  const ui = useUiStore(pinia)
  return { host, router, pinia, ui }
}

async function flush(): Promise<void> {
  await nextTick()
  await new Promise((r) => setTimeout(r, 0))
  await nextTick()
}

/* ------------------------------ 纯状态与默认权限 ------------------------------ */

describe('P2-A onboarding 本地状态', () => {
  it('保存/读取/完成状态；危险权限永不写入或读出', () => {
    expect(is_onboarding_completed()).toBe(false)
    expect(read_default_new_task_permission()).toBe('workspace_write')

    save_onboarding({ completed: false, default_permission: 'danger_full_access' as never })
    expect(read_onboarding()?.default_permission).toBeUndefined()
    expect(read_default_new_task_permission()).toBe('workspace_write')

    complete_onboarding({
      default_permission: 'auto',
      model_id: 5,
      project_id: 9
    })
    expect(is_onboarding_completed()).toBe(true)
    expect(read_onboarding()).toMatchObject({
      completed: true,
      default_permission: 'auto',
      model_id: 5,
      project_id: 9
    })
    expect(read_default_new_task_permission()).toBe('auto')
    const raw = localStorage.getItem(ONBOARDING_KEY) ?? ''
    expect(raw).not.toContain('danger_full_access')
  })
})

/* ------------------------------ 引导组件流程 ------------------------------ */

describe('Welcome 首次使用引导', () => {
  it('环境就绪 → 模型测试失败可行动 → 重试成功 → 工作区/权限 → 只读示例任务进入工作台', async () => {
    mocks.testModelConnection
      .mockResolvedValueOnce({
        ok: false,
        reason_code: 'invalid_key',
        message: 'API Key 无效或没有访问权限',
        latency_ms: 12
      })
      .mockResolvedValueOnce({
        ok: true,
        reason_code: 'ok',
        message: '模型连接正常',
        latency_ms: 25
      })

    const { host, router, ui } = await mount_welcome()
    await flush()
    await flush()

    expect(host.textContent).toContain('服务已就绪')
    host.querySelector<HTMLButtonElement>('[data-onboarding-next]')?.click()
    await flush()

    expect(host.querySelector('[data-onboarding-step="model"]')).not.toBeNull()
    const select = host.querySelector<HTMLSelectElement>('[data-model-select]')
    expect(select?.value).toBe('5')

    host.querySelector<HTMLButtonElement>('[data-test-model]')?.click()
    await flush()
    const error_box = host.querySelector('[data-model-error]')
    expect(error_box?.textContent).toContain('API Key 无效或没有访问权限')
    expect(error_box?.textContent).toContain('API 地址不可达')
    expect(error_box?.textContent).toContain('API Key 无效')
    expect(error_box?.textContent).toContain('模型名称不存在')
    expect(error_box?.textContent).toContain('重新测试')
    expect(error_box?.textContent).toContain('打开模型设置')
    expect(error_box?.textContent).toContain('查看诊断')
    expect(host.querySelector<HTMLButtonElement>('[data-onboarding-next]')?.disabled).toBe(true)

    // 重新测试成功
    host.querySelector<HTMLButtonElement>('[data-test-model]')?.click()
    await flush()
    expect(host.querySelector('[data-model-ok]')?.textContent).toContain('模型连接正常')
    expect(host.querySelector<HTMLButtonElement>('[data-onboarding-next]')?.disabled).toBe(false)

    host.querySelector<HTMLButtonElement>('[data-onboarding-next]')?.click()
    await flush()
    expect(host.querySelector('[data-onboarding-step="workspace"]')).not.toBeNull()
    expect(host.textContent).toContain('我的项目')

    host.querySelector<HTMLButtonElement>('[data-onboarding-next]')?.click()
    await flush()
    expect(host.querySelector('[data-onboarding-step="permission"]')).not.toBeNull()
    const selected = host.querySelector<HTMLInputElement>(
      '[data-onboarding-step="permission"] input:checked'
    )
    expect(selected?.value).toBe('workspace_write')
    const permission_titles = Array.from(
      host.querySelectorAll('[data-onboarding-step="permission"] .wchoice__body strong')
    ).map((el) => el.textContent?.trim())
    expect(permission_titles).toEqual(['手动审批', '自动审批', '只读'])

    host.querySelector<HTMLButtonElement>('[data-onboarding-next]')?.click()
    await flush()
    expect(host.querySelector('[data-onboarding-step="first-task"]')?.textContent).toContain(
      FIRST_TASK_PROMPT
    )
    expect(host.querySelector('[data-onboarding-step="first-task"]')?.textContent).toContain('只读')

    host.querySelector<HTMLButtonElement>('[data-start-first-task]')?.click()
    await flush()

    expect(router.currentRoute.value.name).toBe('dashboard')
    expect(ui.composer_prefill).toBe(FIRST_TASK_PROMPT)
    expect(ui.composer_prefill_permission).toBe('read_only')
    expect(ui.new_task_open).toBe(true)
    expect(read_onboarding()).toMatchObject({
      completed: true,
      default_permission: 'workspace_write',
      model_id: 5,
      project_id: 9
    })
  })

  it('环境异常：可重试并查看安全诊断（不暴露服务拓扑/端口）', async () => {
    mocks.getAgentsStatus.mockRejectedValueOnce(new Error('connect ECONNREFUSED 127.0.0.1:8082'))
    const { host } = await mount_welcome()
    await flush()
    await flush()

    const err = host.querySelector('[data-onboarding-env-error]')
    expect(err?.textContent).toContain('本地服务仍在启动')
    expect(err?.textContent).toContain('重新测试')
    expect(err?.textContent).toContain('查看诊断')

    err?.querySelector<HTMLButtonElement>('[data-toggle-diagnostics]')?.click()
    await flush()
    const diag = host.querySelector('[data-onboarding-diagnostics]')
    expect(diag?.textContent).toContain('本地服务')
    expect(diag?.textContent).toContain('异常')
    expect(diag?.textContent).toContain('账号会话')
    // 不暴露拓扑/端口/内部服务名
    for (const forbidden of ['Java', 'Python', 'Docker', '8082', '8000', 'Internal API', 'WebSocket']) {
      expect(host.textContent).not.toContain(forbidden)
    }

    err?.querySelector<HTMLButtonElement>('[data-retry-env]')?.click()
    await flush()
    await flush()
    expect(host.textContent).toContain('服务已就绪')
  })

  it('跳过引导标记完成并进入工作台', async () => {
    const { host, router } = await mount_welcome()
    await flush()
    host.querySelector<HTMLButtonElement>('[data-onboarding-skip]')?.click()
    await flush()
    expect(router.currentRoute.value.name).toBe('dashboard')
    expect(is_onboarding_completed()).toBe(true)
    expect(read_default_new_task_permission()).toBe('workspace_write')
  })
})

/* ------------------------------ 接线 / 文案门禁 ------------------------------ */

describe('P2-A 接线门禁', () => {
  it('Welcome 使用真实模型测试接口、只读示例与安全诊断，不暴露服务拓扑', () => {
    expect(WELCOME).toContain('testModelConnection(id)')
    expect(WELCOME).toContain('Verbot 正在准备工作环境…')
    expect(WELCOME).toContain('服务已就绪')
    expect(WELCOME).toContain('API 地址不可达')
    expect(WELCOME).toContain('API Key 无效')
    expect(WELCOME).toContain('模型名称不存在')
    expect(WELCOME).not.toContain('[重新测试]')
    expect(WELCOME).toContain('重新测试')
    expect(WELCOME).toContain('打开模型设置')
    expect(WELCOME).toContain('查看诊断')
    // API Key 管理入口：跳转账号与安全页的安全区（模型管理页只选已有 Key）
    expect(WELCOME).toContain("name: 'settings_account', hash: '#security'")
    expect(WELCOME).toContain('管理 API Key')
    expect(WELCOME).toContain('添加 API Key')
    expect(MODELS_PAGE).toContain('/settings/account#security')
    expect(MODELS_PAGE).toContain('设置 → 账号与安全 → 安全 → API Key 管理')
    expect(MODELS_PAGE).not.toContain('个人中心 → 安全 → API Key 管理')
    expect(WELCOME).toContain("ui.composer_prefill_permission = 'read_only'")
    expect(WELCOME).toContain("opt.value !== 'danger_full_access'")
    const welcome_visible = WELCOME.replace(/<!--[\s\S]*?-->/g, '').replace(/\/\*[\s\S]*?\*\//g, '')
    for (const forbidden of ['Docker', 'Internal API', 'WebSocket', 'Java 服务', 'Python 服务']) {
      expect(welcome_visible).not.toContain(forbidden)
    }
  })

  it('路由守卫与登录后跳转：未完成引导进入 /welcome，设置页放行', () => {
    expect(ROUTER).toContain("path: '/welcome'")
    expect(ROUTER).toContain("name: 'welcome'")
    expect(ROUTER).toContain('is_onboarding_completed()')
    expect(ROUTER).toContain("to.name !== 'welcome'")
    expect(ROUTER).toContain("to.path.startsWith('/settings')")
    expect(LOGIN).toContain('is_onboarding_completed()')
    expect(LOGIN).toContain("name: 'welcome'")
  })

  it('模型测试 API 与后端端点、Dashboard 一次性预填权限接线', () => {
    expect(MODELS_API).toContain('testModelConnection')
    expect(MODELS_API).toContain('/test')
    expect(DASHBOARD).toContain('read_default_new_task_permission')
    expect(DASHBOARD).toContain('ui.composer_prefill_permission')
    expect(DASHBOARD).toContain('sanitize_queue_permission(ui.composer_prefill_permission)')
  })
})
