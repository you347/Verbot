/**
 * 本文件用途：智能体模型切换（2026-12-10）前端门禁。
 * 覆盖：
 *   1. stores/agent.updateAgent 透传 model_id 并刷新详情（下一轮任务生效的持久化入口）；
 *   2. ComposerBar / Dashboard / Agents 源码接线（输入条切换、创建/编辑选择、不回传旧 model_name）；
 *   3. api/agent 类型含 model_id。
 * 说明：store 用 vi.mock 桩掉 HTTP，不发真实请求；真实切换 E2E 在交付报告单独执行。
 */
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { AgentDetail } from '@/api/agent'

vi.mock('@/api/agent', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/agent')>()
  return {
    ...actual,
    listAgents: vi.fn(),
    listTrashAgents: vi.fn(),
    listTools: vi.fn(),
    listSkills: vi.fn(),
    getAgent: vi.fn(),
    updateAgent: vi.fn(),
    getAgentsStatus: vi.fn()
  }
})

import { getAgent, listAgents, updateAgent } from '@/api/agent'
import { useAgentStore } from '@/stores/agent'

const mocked_list = vi.mocked(listAgents)
const mocked_get = vi.mocked(getAgent)
const mocked_update = vi.mocked(updateAgent)

const COMPOSER_SRC = readFileSync(
  new URL('../src/components/workbench/ComposerBar.vue', import.meta.url),
  'utf8'
)
const DASH_SRC = readFileSync(new URL('../src/views/Dashboard.vue', import.meta.url), 'utf8')
const AGENTS_SRC = readFileSync(new URL('../src/views/Agents.vue', import.meta.url), 'utf8')
const AGENT_API_SRC = readFileSync(new URL('../src/api/agent.ts', import.meta.url), 'utf8')

function detail(overrides: Partial<AgentDetail> = {}): AgentDetail {
  return {
    id: 1,
    name: '写作助手',
    role_description: '负责写作',
    system_prompt: '你是写作助手',
    api_key_id: 7,
    api_key_alias: '百炼',
    model_id: 10,
    model_name: 'qwen3.8-flash',
    max_turns: 20,
    memory_enabled: true,
    temperature: 0.7,
    workspace_path: '',
    status: 'idle',
    last_run_at: null,
    is_deleted: false,
    expire_at: null,
    tools: [],
    skills: [],
    task_count: 0,
    created_at: '2026-12-10T10:00:00',
    ...overrides
  }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('stores/agent.updateAgent 模型切换', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    mocked_list.mockResolvedValue({ records: [], total: 0, page: 1, size: 20 })
  })

  it('透传 model_id 并刷新 Agent 详情（持久化到 Agent，下一轮任务生效）', async () => {
    mocked_get.mockResolvedValueOnce(detail({ model_id: 10 }))
    const store = useAgentStore()
    await store.fetchAgentDetail(1)
    expect(store.current_agent?.model_id).toBe(10)

    mocked_update.mockResolvedValue(detail({ model_id: 11, model_name: 'qwen3.8-plus' }))
    mocked_get.mockResolvedValueOnce(detail({ model_id: 11, model_name: 'qwen3.8-plus' }))

    await store.updateAgent(1, { model_id: 11 })

    expect(mocked_update).toHaveBeenCalledWith(1, { model_id: 11 })
    expect(mocked_list).toHaveBeenCalledTimes(1)
    expect(store.current_agent?.model_id).toBe(11)
    expect(store.current_agent?.model_name).toBe('qwen3.8-plus')
  })
})

describe('智能体模型切换源码门禁', () => {
  it('ComposerBar 提供 models prop / model_id v-model / model-change 事件', () => {
    expect(COMPOSER_SRC).toContain('models?: {')
    expect(COMPOSER_SRC).toContain('thinking_levels?: string[]')
    expect(COMPOSER_SRC).toContain("defineModel<number | null>('model_id'")
    expect(COMPOSER_SRC).toContain("'model-change': [model_id: number | null]")
    expect(COMPOSER_SRC).toContain("'thinking-change': [level: string | null]")
    expect(COMPOSER_SRC).toContain('choose_model')
    expect(COMPOSER_SRC).toContain('切换当前 Agent 的模型（下一轮任务生效）')
  })

  it('Dashboard 接线：回填模型、切换持久化、失败回滚', () => {
    expect(DASH_SRC).toContain('const composer_model_id = ref<number | null>(null)')
    expect(DASH_SRC).toContain('composer_model_options')
    expect(DASH_SRC).toContain('sync_composer_model')
    expect(DASH_SRC).toContain('async function handle_model_change')
    expect(DASH_SRC).toContain('updateAgent(agent_id, { model_id })')
    expect(DASH_SRC).toContain('composer_model_id.value = previous')
    expect(DASH_SRC).toContain('v-model:model_id="composer_model_id"')
    expect(DASH_SRC).toContain(':models="composer_model_options"')
  })

  it('Agents 表单改为模型下拉，且不再回传旧 model_name', () => {
    expect(AGENTS_SRC).toContain('model_id: null')
    expect(AGENTS_SRC).toContain('const model_options = computed')
    expect(AGENTS_SRC).toContain('load_models')
    expect(AGENTS_SRC).toContain('delete payload.model_name')
    expect(AGENTS_SRC).toContain('请重新选择模型以便聊天输入条可切换')
  })

  it('api/agent 类型声明 model_id（详情可空，创建可选）', () => {
    expect(AGENT_API_SRC).toContain('model_id?: number | null')
  })
})
