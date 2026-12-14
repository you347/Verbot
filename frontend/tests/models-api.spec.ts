/**
 * 本文件用途：多模型管理（models）前端门禁。
 * 覆盖：
 *   1. api/models.ts adapter 的路径/参数（GET/POST/PUT/DELETE，include_inactive）；
 *   2. stores/model.ts 行为：全量缓存、active_models 过滤、byId、增删改后刷新；
 *   3. 页面/路由/设置页源码门禁（src/react/pages/Models.tsx、router、SettingsShell）。
 * 说明：HTTP adapter 用 vi.mock 桩掉，不是真实后端 E2E（真实 E2E 在交付报告单独执行）。
 */
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { ModelItem } from '@/api/models'

vi.mock('@/api/models', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/models')>()
  return {
    ...actual,
    listModels: vi.fn(),
    createModel: vi.fn(),
    updateModel: vi.fn(),
    deleteModel: vi.fn()
  }
})

import { createModel, deleteModel, listModels, updateModel } from '@/api/models'
import { useModelStore } from '@/stores/model'
import { http } from '@/api/request'

const mocked_list = vi.mocked(listModels)
const mocked_create = vi.mocked(createModel)
const mocked_update = vi.mocked(updateModel)
const mocked_delete = vi.mocked(deleteModel)
const MODELS_SRC = readFileSync(new URL('../src/react/pages/Models.tsx', import.meta.url), 'utf8')
const ROUTER_SRC = readFileSync(new URL('../src/router/index.ts', import.meta.url), 'utf8')
const SETTINGS_SHELL_SRC = readFileSync(
  new URL('../src/components/settings/SettingsShell.vue', import.meta.url),
  'utf8'
)

function model(overrides: Partial<ModelItem> = {}): ModelItem {
  return {
    id: 1,
    api_key_id: 7,
    provider: 'bailian',
    model_name: 'qwen3.8-flash',
    display_name: '通义千问 Flash',
    base_url: null,
    context_window: 128_000,
    supports_vision: false,
    enable_thinking: false,
    thinking_mode: 'none',
    thinking_levels: [],
    thinking_budget_max: null,
    is_active: true,
    sort_order: 0,
    created_at: '2026-12-10T10:00:00',
    ...overrides
  }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('api/models adapter', () => {
  /** 绕过 vi.mock 取真实 adapter（store 测试仍用模块桩） */
  async function real_api() {
    return vi.importActual<typeof import('@/api/models')>('@/api/models')
  }

  it('GET /api/v1/models 默认不带停用项', async () => {
    const spy = vi.spyOn(http, 'get').mockResolvedValue([model()])
    const api = await real_api()
    await expect(api.listModels()).resolves.toEqual([model()])
    expect(spy).toHaveBeenCalledWith('/api/v1/models', { include_inactive: false })
  })

  it('GET /api/v1/models?include_inactive=true（设置页）', async () => {
    const spy = vi.spyOn(http, 'get').mockResolvedValue([])
    const api = await real_api()
    await api.listModels(true)
    expect(spy).toHaveBeenCalledWith('/api/v1/models', { include_inactive: true })
  })

  it('POST /api/v1/models 提交归属 Key 与模型名', async () => {
    const spy = vi.spyOn(http, 'post').mockResolvedValue(model())
    const api = await real_api()
    const payload = { api_key_id: 7, model_name: 'qwen3.8-flash', display_name: '通义千问 Flash' }
    await api.createModel(payload)
    expect(spy).toHaveBeenCalledWith('/api/v1/models', payload)
  })

  it('PUT /api/v1/models/{id} 只提交可改字段', async () => {
    const spy = vi.spyOn(http, 'put').mockResolvedValue(model({ is_active: false }))
    const api = await real_api()
    await api.updateModel(3, { is_active: false })
    expect(spy).toHaveBeenCalledWith('/api/v1/models/3', { is_active: false })
  })

  it('DELETE /api/v1/models/{id}', async () => {
    const spy = vi.spyOn(http, 'delete').mockResolvedValue(null)
    const api = await real_api()
    await api.deleteModel(9)
    expect(spy).toHaveBeenCalledWith('/api/v1/models/9')
  })
})

describe('stores/model 行为', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('fetchModels 缓存全量，active_models 只含启用项', async () => {
    mocked_list.mockResolvedValue([
      model({ id: 1, is_active: true }),
      model({ id: 2, is_active: false, display_name: '停用模型' })
    ])
    const store = useModelStore()
    await store.fetchModels(true)
    expect(mocked_list).toHaveBeenCalledWith(true)
    expect(store.models).toHaveLength(2)
    expect(store.active_models.map((m) => m.id)).toEqual([1])
    expect(store.byId(2)?.display_name).toBe('停用模型')
    expect(store.byId(null)).toBeNull()
  })

  it('增删改后自动刷新全量列表（设置页保持最新）', async () => {
    mocked_list.mockResolvedValue([model()])
    mocked_create.mockResolvedValue(model({ id: 2 }))
    mocked_update.mockResolvedValue(model({ id: 1, display_name: '改名' }))
    mocked_delete.mockResolvedValue(null)
    const store = useModelStore()

    await store.createModel({ api_key_id: 7, model_name: 'm2', display_name: '模型 2' })
    expect(mocked_list).toHaveBeenCalledTimes(1)

    await store.updateModel(1, { display_name: '改名' })
    expect(mocked_list).toHaveBeenCalledTimes(2)

    await store.deleteModel(1)
    expect(mocked_list).toHaveBeenCalledTimes(3)
  })

  it('ensureModels 已加载后不重复请求（输入条懒加载）', async () => {
    mocked_list.mockResolvedValue([model()])
    const store = useModelStore()
    await store.ensureModels()
    await store.ensureModels()
    expect(mocked_list).toHaveBeenCalledTimes(1)
  })
})

describe('模型管理页源码门禁', () => {
  it('页面具备添加/编辑/删除/启停与能力开关', () => {
    expect(MODELS_SRC).toContain('添加模型')
    expect(MODELS_SRC).toContain('supports_vision')
    expect(MODELS_SRC).toContain('enable_thinking')
    expect(MODELS_SRC).toContain('is_active')
    expect(MODELS_SRC).toContain('handle_delete')
    expect(MODELS_SRC).toContain('handle_toggle')
  })

  it('路由 /models 与设置页「模型与思考」入口存在', () => {
    expect(ROUTER_SRC).toContain("path: 'models'")
    // 已迁移到 React：路由指向 src/react/pages/Models.tsx（设置页子路由）
    expect(ROUTER_SRC).toContain("import('@/react/pages/Models')")
    expect(SETTINGS_SHELL_SRC).toContain("to: '/settings/models'")
    expect(SETTINGS_SHELL_SRC).toContain('模型与思考')
  })

  it('页面不写死模型数据（无 fixture 数组），一律走接口', () => {
    expect(MODELS_SRC).not.toContain('FIXTURE')
    expect(MODELS_SRC).toContain('listModels(true)')
  })
})
