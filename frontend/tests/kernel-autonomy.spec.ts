/**
 * 本文件用途：K-F 自主中心前端门禁（Autonomy API adapter + store 行为 + 静态接线）。
 * 依据：doc/电子规划/ag/cards/K-F-AUTONOMY-CENTER.md；
 *       contracts/openapi/java-api.yaml（tag: autonomy，K-C 冻结 schema）。
 * 边界：
 *   - 所有记录均为 FIXTURE，http.get/post/patch 被 spy 拦截，不发真实网络请求；
 *   - 不 import 任何 .vue（vitest.config.ts 未加载 plugin-vue），页面/路由/侧栏用 readFileSync 静态门禁；
 *   - 不证明真后端 E2E：K-J1/K-J2 实现与 K-G 真浏览器验证另做。
 */
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ApiError, http } from '@/api/request'
import {
  autonomy_error_text,
  createGoal,
  decideInbox,
  getOverview,
  getPolicy,
  listGoals,
  listInbox,
  listOutbox,
  pauseAll,
  putPolicy,
  resumeAll,
  updateGoal,
  type AutonomyGoal,
  type AutonomyInboxItem,
  type AutonomyOutboxItem,
  type AutonomyOverview,
  type AutonomyPolicy
} from '@/api/autonomy'
import { useAutonomyStore } from '@/stores/autonomy'

/* -------------------------------------------------------------------------- */
/* Fixtures                                                                    */
/* -------------------------------------------------------------------------- */

function goal(id: number, overrides: Partial<AutonomyGoal> = {}): AutonomyGoal {
  return {
    id,
    agent_id: 3,
    title: `FIXTURE 目标 ${id}`,
    objective: '完成可验证的周报',
    success_criteria: '产出 1 份 markdown',
    status: 'active',
    priority: 50,
    autonomy_level: 'L2',
    budget_json: { tokens: 50000 },
    next_action_at: '2026-11-29T09:00:00',
    expires_at: null,
    current_task_id: null,
    version: 1,
    created_at: '2026-11-28T10:00:00',
    updated_at: '2026-11-28T10:00:00',
    ...overrides
  }
}

function inbox_item(id: number, overrides: Partial<AutonomyInboxItem> = {}): AutonomyInboxItem {
  return {
    id,
    goal_id: 1,
    event_type: 'proposal',
    source: 'timer',
    source_id: `evt-${id}`,
    payload_json: {
      goal_id: 1,
      task_id: null,
      plan_hash: 'abc123',
      risk: 'medium',
      summary: `FIXTURE 提案 ${id}`
    },
    status: 'pending',
    attempts: 0,
    last_error: null,
    created_at: '2026-11-28T10:05:00',
    updated_at: '2026-11-28T10:05:00',
    processed_at: null,
    ...overrides
  }
}

function outbox_item(id: number, overrides: Partial<AutonomyOutboxItem> = {}): AutonomyOutboxItem {
  return {
    id,
    channel: 'ws',
    priority: 'normal',
    title: `FIXTURE 消息 ${id}`,
    body: '目标暂停提醒',
    status: 'pending',
    next_attempt_at: null,
    related_task_id: null,
    expires_at: null,
    attempts: 0,
    last_error: null,
    sent_at: null,
    created_at: '2026-11-28T10:06:00',
    updated_at: '2026-11-28T10:06:00',
    ...overrides
  }
}

function policy(overrides: Partial<AutonomyPolicy> = {}): AutonomyPolicy {
  return {
    id: 1,
    scope_type: 'user',
    scope_id: null,
    autonomy_level: 'L2',
    allowed_tools_json: {},
    budget_json: { tokens: 50000, max_runs_per_day: 5 },
    dnd_json: { start: '22:00', end: '08:00' },
    enabled: true,
    version: 1,
    created_at: '2026-11-28T09:00:00',
    updated_at: '2026-11-28T09:00:00',
    ...overrides
  }
}

function overview(overrides: Partial<AutonomyOverview> = {}): AutonomyOverview {
  return {
    active_goals: 1,
    paused_goals: 0,
    pending_proposals: 1,
    pending_inbox: 1,
    pending_outbox: 1,
    failed_outbox: 0,
    dead_outbox: 0,
    autonomy_paused: false,
    autonomy_level: 'L2',
    budget_json: { tokens: 50000 },
    dnd_json: { start: '22:00', end: '08:00' },
    next_action_at: '2026-11-29T09:00:00',
    ...overrides
  }
}

type GetHandler = (url: string, params?: Record<string, unknown>) => unknown

function mock_get(handler: GetHandler) {
  return vi.spyOn(http, 'get').mockImplementation(((url: string, params?: Record<string, unknown>) =>
    Promise.resolve(handler(url, params))) as unknown as typeof http.get)
}

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

/** 按 URL 分派一份完整的首屏真值 */
function mock_dashboard(options: {
  goals?: AutonomyGoal[]
  inbox?: AutonomyInboxItem[]
  outbox?: AutonomyOutboxItem[]
  policy?: AutonomyPolicy
  overview?: AutonomyOverview | Record<string, unknown>
}) {
  return mock_get((url) => {
    if (url === '/api/v1/autonomy/goals') {
      return { items: options.goals ?? [], next_cursor: null }
    }
    if (url === '/api/v1/autonomy/inbox') {
      return { items: options.inbox ?? [], next_cursor: null }
    }
    if (url === '/api/v1/autonomy/outbox') {
      return { items: options.outbox ?? [], next_cursor: null }
    }
    if (url === '/api/v1/autonomy/policies') return options.policy ?? policy()
    if (url === '/api/v1/autonomy/overview') {
      return (
        options.overview ??
        overview({
          active_goals: (options.goals ?? []).filter((g) => g.status === 'active').length,
          pending_proposals: (options.inbox ?? []).length,
          pending_inbox: (options.inbox ?? []).length,
          pending_outbox: (options.outbox ?? []).filter((o) => o.status === 'pending').length
        })
      )
    }
    throw new Error(`未预期的 GET ${url}`)
  })
}

const VIEW = readFileSync(new URL('../src/views/Autonomy.vue', import.meta.url), 'utf8')
const API = readFileSync(new URL('../src/api/autonomy.ts', import.meta.url), 'utf8')
const STORE = readFileSync(new URL('../src/stores/autonomy.ts', import.meta.url), 'utf8')
const ROUTER = readFileSync(new URL('../src/router/index.ts', import.meta.url), 'utf8')
const SIDEBAR = readFileSync(
  new URL('../src/components/shell/AppSidebar.vue', import.meta.url),
  'utf8'
)

/** 去掉注释后的代码（避免文件头注释里的反例文本误伤门禁） */
function code_of(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/[^\n]*/g, '')
}

beforeEach(() => {
  setActivePinia(createPinia())
})

afterEach(() => {
  vi.restoreAllMocks()
})

/* -------------------------------------------------------------------------- */
/* API adapter                                                                 */
/* -------------------------------------------------------------------------- */

describe('K-F API · 契约路径与字段（FIXTURE，非真后端）', () => {
  it('listGoals/createGoal/updateGoal：GET {items,next_cursor}、POST、PATCH status', async () => {
    const get = vi
      .spyOn(http, 'get')
      .mockResolvedValue({ items: [goal(1)], next_cursor: 'next-1' })
    const post = vi.spyOn(http, 'post').mockResolvedValue(goal(2))
    const patch = vi.spyOn(http, 'patch').mockResolvedValue(goal(1, { status: 'paused' }))

    await expect(listGoals({ status: 'active', limit: 100 })).resolves.toMatchObject({
      next_cursor: 'next-1'
    })
    expect(get).toHaveBeenCalledWith('/api/v1/autonomy/goals', {
      status: 'active',
      limit: 100
    })

    await createGoal({ title: '目标', objective: null, priority: 60, autonomy_level: 'L2' })
    expect(post).toHaveBeenCalledWith('/api/v1/autonomy/goals', {
      title: '目标',
      objective: null,
      priority: 60,
      autonomy_level: 'L2'
    })

    await updateGoal(1, { status: 'paused' })
    expect(patch).toHaveBeenCalledWith('/api/v1/autonomy/goals/1', { status: 'paused' })

    await updateGoal(2, { status: 'active' })
    await updateGoal(3, { status: 'abandoned' })
    expect(patch.mock.calls[1]).toEqual(['/api/v1/autonomy/goals/2', { status: 'active' }])
    expect(patch.mock.calls[2]).toEqual(['/api/v1/autonomy/goals/3', { status: 'abandoned' }])
  })

  it('inbox：pending+proposal 查询透传；decision 仅 {decision}（reason 缺省不发送）', async () => {
    const get = vi
      .spyOn(http, 'get')
      .mockResolvedValue({ items: [inbox_item(10)], next_cursor: null })
    const post = vi
      .spyOn(http, 'post')
      .mockResolvedValueOnce(inbox_item(10, { status: 'done', processed_at: '2026-11-28T10:10:00' }))
      .mockResolvedValueOnce(inbox_item(10, { status: 'dropped' }))
      .mockResolvedValueOnce(inbox_item(10, { status: 'pending' }))
      .mockResolvedValueOnce(inbox_item(10, { status: 'done' }))

    const data = await listInbox({ status: 'pending', event_type: 'proposal', limit: 100 })
    expect(data.items.map((row) => row.id)).toEqual([10])
    expect(get).toHaveBeenCalledWith('/api/v1/autonomy/inbox', {
      status: 'pending',
      event_type: 'proposal',
      limit: 100
    })

    await decideInbox(10, 'approve')
    await decideInbox(10, 'reject')
    await decideInbox(10, 'defer')
    expect(post.mock.calls[0]).toEqual(['/api/v1/autonomy/inbox/10/decision', { decision: 'approve' }])
    expect(post.mock.calls[1]).toEqual(['/api/v1/autonomy/inbox/10/decision', { decision: 'reject' }])
    expect(post.mock.calls[2]).toEqual(['/api/v1/autonomy/inbox/10/decision', { decision: 'defer' }])

    // reason 是契约可选项：提供时原样带上
    await decideInbox(10, 'approve', '看过了')
    expect(post.mock.calls[3]).toEqual([
      '/api/v1/autonomy/inbox/10/decision',
      { decision: 'approve', reason: '看过了' }
    ])
  })

  it('outbox/policy/overview/pause-all/resume-all：单对象策略与 PauseAllData', async () => {
    const get = vi
      .spyOn(http, 'get')
      .mockResolvedValueOnce({ items: [outbox_item(1)], next_cursor: null })
      .mockResolvedValueOnce(policy())
      .mockResolvedValueOnce(overview())
    const post = vi.spyOn(http, 'post').mockResolvedValue({
      paused: true,
      affected_goals: 2,
      affected_policies: 1
    })
    const put = vi.spyOn(http, 'put').mockResolvedValue(policy({ enabled: false }))

    await expect(listOutbox({ status: 'dead', limit: 100 })).resolves.toMatchObject({
      next_cursor: null
    })
    expect(get.mock.calls[0]).toEqual([
      '/api/v1/autonomy/outbox',
      { status: 'dead', limit: 100 }
    ])

    await expect(getPolicy()).resolves.toMatchObject({ scope_type: 'user', enabled: true })
    expect(get.mock.calls[1]).toEqual(['/api/v1/autonomy/policies'])

    await expect(getOverview()).resolves.toMatchObject({ pending_proposals: 1, autonomy_paused: false })
    expect(get.mock.calls[2]).toEqual(['/api/v1/autonomy/overview'])

    const saved = await putPolicy({ autonomy_level: 'L2', enabled: false, version: 1 })
    expect(saved.enabled).toBe(false)
    expect(put.mock.calls[0]).toEqual([
      '/api/v1/autonomy/policies',
      { autonomy_level: 'L2', enabled: false, version: 1 }
    ])

    await expect(pauseAll()).resolves.toMatchObject({ paused: true, affected_goals: 2 })
    await resumeAll()
    expect(post.mock.calls[0]).toEqual(['/api/v1/autonomy/pause-all'])
    expect(post.mock.calls[1]).toEqual(['/api/v1/autonomy/resume-all'])
  })

  it('公共 DTO 不含内部租约/认领/去重键；暂停全部返回 paused/affected_goals', () => {
    const api_code = code_of(API)
    for (const forbidden of ['claimed_by', 'lease_until', 'dedupe_key']) {
      expect(api_code, `autonomy.ts 不应出现内部字段 ${forbidden}`).not.toContain(forbidden)
    }
    expect(api_code).toContain('export interface AutonomyGoalListData')
    expect(api_code).toContain('export interface AutonomyInboxListData')
    expect(api_code).toContain('export interface AutonomyOutboxListData')
    expect(api_code).toContain('export interface AutonomyPolicy')
    expect(api_code).toContain('export interface AutonomyOverview')
    expect(api_code).toContain('export interface AutonomyPauseAllData')
  })

  it('错误文案：404/400/401/409/500 与未知错误各自口径', () => {
    expect(autonomy_error_text(new ApiError(40401, 'x'), '暂停目标')).toContain(
      '不存在或不属于当前用户'
    )
    expect(autonomy_error_text(new ApiError(40001, '当前状态不接受该操作'), '暂停目标')).toContain(
      '当前状态不接受该操作'
    )
    expect(autonomy_error_text(new ApiError(40101, 'x'), '加载')).toContain('登录已过期')
    expect(autonomy_error_text(new ApiError(409, 'AUTONOMY_GOAL_STATE_CONFLICT'), '暂停目标')).toContain(
      '状态或版本冲突'
    )
    expect(autonomy_error_text(new ApiError(40901, 'AUTONOMY_VERSION_CONFLICT'), '更新')).toContain(
      'AUTONOMY_VERSION_CONFLICT'
    )
    expect(autonomy_error_text(new ApiError(50001, 'x'), '加载')).toContain('服务端暂时不可用')
    expect(autonomy_error_text(new ApiError(42901, '慢点'), '批准提案')).toBe(
      '批准提案失败（42901）：慢点'
    )
    expect(autonomy_error_text(new Error('network'), '加载')).toBe('加载失败：network')
    expect(autonomy_error_text('oops', '加载')).toBe('加载失败：未知错误')
  })
})

/* -------------------------------------------------------------------------- */
/* Store                                                                       */
/* -------------------------------------------------------------------------- */

describe('K-F store · 五个数据源独立加载 / 概览派生', () => {
  it('load()：goals/inbox/outbox/policy/overview 并行落地，状态与摘要来自真实返回', async () => {
    mock_dashboard({
      goals: [goal(1), goal(2, { status: 'paused' })],
      inbox: [inbox_item(10)],
      outbox: [outbox_item(1), outbox_item(2, { status: 'sent' })],
      policy: policy(),
      overview: overview({
        active_goals: 1,
        paused_goals: 1,
        pending_proposals: 1,
        pending_inbox: 1,
        pending_outbox: 1
      })
    })
    const store = useAutonomyStore()
    await store.load()

    expect(store.goals).toHaveLength(2)
    expect(store.inbox).toHaveLength(1)
    expect(store.outbox).toHaveLength(2)
    expect(store.active_goals).toBe(1)
    expect(store.pending_reviews).toBe(1)
    expect(store.pending_outbox).toBe(1)
    expect(store.autonomy_paused).toBe(false)
    expect(store.autonomy_level).toBe('L2')
    expect(store.policy?.budget_json).toEqual({ tokens: 50000, max_runs_per_day: 5 })
    expect(store.dnd_json).toEqual({ start: '22:00', end: '08:00' })
    expect(store.goals_loaded).toBe(true)
    expect(store.inbox_loaded).toBe(true)
    expect(store.outbox_loaded).toBe(true)
    expect(store.policy_loaded).toBe(true)
    expect(store.overview_loaded).toBe(true)
    for (const error of [
      store.goals_error,
      store.inbox_error,
      store.outbox_error,
      store.policy_error,
      store.overview_error
    ]) {
      expect(error).toBe('')
    }
  })

  it('overview 缺字段时由列表派生；inbox 查询固定 pending+proposal+limit', async () => {
    const get = mock_dashboard({
      goals: [goal(1), goal(2), goal(3, { status: 'abandoned' })],
      inbox: [inbox_item(10), inbox_item(11)],
      outbox: [outbox_item(1), outbox_item(2, { status: 'sent' })],
      policy: policy(),
      overview: {}
    })
    const store = useAutonomyStore()
    await store.load()

    expect(store.active_goals).toBe(2)
    expect(store.pending_reviews).toBe(2)
    expect(store.pending_outbox).toBe(1)
    expect(store.autonomy_paused).toBe(false) // policy.enabled=true 的派生结果

    const inbox_call = get.mock.calls.find(([url]) => url === '/api/v1/autonomy/inbox')
    expect(inbox_call?.[1]).toEqual({
      status: 'pending',
      event_type: 'proposal',
      limit: 100
    })
    const goals_call = get.mock.calls.find(([url]) => url === '/api/v1/autonomy/goals')
    expect(goals_call?.[1]).toEqual({ limit: 100 })
  })

  it('加载失败：各自保留错误态与 loaded=false，不把失败说成空数据', async () => {
    vi.spyOn(http, 'get').mockRejectedValue(new ApiError(50001, 'boom'))
    const store = useAutonomyStore()
    await store.load()

    expect(store.goals_error).toContain('目标加载失败（50001）')
    expect(store.inbox_error).toContain('待审核加载失败（50001）')
    expect(store.outbox_error).toContain('Outbox 加载失败（50001）')
    expect(store.policy_error).toContain('策略加载失败（50001）')
    expect(store.overview_error).toContain('概览加载失败（50001）')
    expect(store.goals_loaded).toBe(false)
    expect(store.inbox_loaded).toBe(false)
    expect(store.outbox_loaded).toBe(false)
    expect(store.policy_loaded).toBe(false)
    expect(store.overview_loaded).toBe(false)
    expect(store.goals_loading).toBe(false)
    expect(store.overview_loading).toBe(false)
  })
})

describe('K-F store · 提案决策乐观更新', () => {
  it('批准：点击即移出队列（不重复提交），成功后按服务端真值回填', async () => {
    let pending_rows = [inbox_item(10), inbox_item(11)]
    const get = mock_get((url) => {
      if (url === '/api/v1/autonomy/inbox') return { items: pending_rows, next_cursor: null }
      if (url === '/api/v1/autonomy/overview') return overview({ pending_proposals: pending_rows.length })
      if (url === '/api/v1/autonomy/goals') return { items: [], next_cursor: null }
      if (url === '/api/v1/autonomy/outbox') return { items: [], next_cursor: null }
      if (url === '/api/v1/autonomy/policies') return policy()
      throw new Error(`未预期 GET ${url}`)
    })
    const gate = deferred<AutonomyInboxItem>()
    const post = vi
      .spyOn(http, 'post')
      .mockImplementation((() => gate.promise) as unknown as typeof http.post)

    const store = useAutonomyStore()
    await store.load_inbox()
    expect(store.inbox.map((row) => row.id)).toEqual([10, 11])

    const first = store.decide(10, 'approve')
    // 乐观：请求在途时队列立即少一条，按钮进入 approve loading
    expect(store.inbox.map((row) => row.id)).toEqual([11])
    expect(store.decision_action(10)).toBe('approve')
    await expect(store.decide(10, 'reject')).resolves.toBe(false)
    expect(post).toHaveBeenCalledTimes(1)
    expect(post.mock.calls[0]).toEqual(['/api/v1/autonomy/inbox/10/decision', { decision: 'approve' }])

    pending_rows = [inbox_item(11)]
    gate.resolve(inbox_item(10, { status: 'done' }))
    await expect(first).resolves.toBe(true)
    expect(store.inbox.map((row) => row.id)).toEqual([11])
    expect(store.decision_action(10)).toBeNull()
    expect(store.inbox_error).toBe('')
    // 成功后重新拉取 inbox + overview
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/autonomy/inbox')).toHaveLength(2)
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/autonomy/overview')).toHaveLength(1)
  })

  it('失败：恢复乐观移出的行，保留可读原因并回到服务端真值', async () => {
    let pending_rows = [inbox_item(10)]
    const get = mock_get((url) => {
      if (url === '/api/v1/autonomy/inbox') return { items: pending_rows, next_cursor: null }
      if (url === '/api/v1/autonomy/overview') return overview({ pending_proposals: pending_rows.length })
      throw new Error(`未预期 GET ${url}`)
    })
    vi.spyOn(http, 'post').mockRejectedValue(new ApiError(40001, '提案状态已变化'))

    const store = useAutonomyStore()
    await store.load_inbox()
    await expect(store.decide(10, 'approve')).resolves.toBe(false)

    expect(store.inbox.map((row) => row.id)).toEqual([10])
    expect(store.inbox_error).toContain('批准提案失败（40001）')
    expect(store.inbox_error).toContain('提案状态已变化')
    expect(store.decision_action(10)).toBeNull()
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/autonomy/inbox')).toHaveLength(2)

    // 服务端已把该行移走时，失败后的刷新也应以真值为准
    pending_rows = []
    vi.spyOn(http, 'post').mockRejectedValue(new ApiError(409, 'AUTONOMY_INBOX_ALREADY_DECIDED'))
    await store.decide(10, 'defer')
    expect(store.inbox).toHaveLength(0)
    expect(store.inbox_error).toContain('状态或版本冲突')
  })

  it('defer/reject 也走同一决策端点与乐观队列', async () => {
    const inbox_rows = [inbox_item(10)]
    mock_get((url) => {
      if (url === '/api/v1/autonomy/inbox') {
        return { items: inbox_rows.filter((row) => row.id !== 10), next_cursor: null }
      }
      if (url === '/api/v1/autonomy/overview') {
        return overview({ pending_proposals: 0 })
      }
      throw new Error(`未预期 GET ${url}`)
    })
    const post = vi
      .spyOn(http, 'post')
      .mockResolvedValueOnce(inbox_item(10, { status: 'pending' }))
      .mockResolvedValueOnce(inbox_item(10, { status: 'dropped' }))

    const store = useAutonomyStore()
    await store.load_inbox()
    await expect(store.decide(10, 'defer')).resolves.toBe(true)
    await expect(store.decide(10, 'reject')).resolves.toBe(true)
    expect(post.mock.calls[0]).toEqual(['/api/v1/autonomy/inbox/10/decision', { decision: 'defer' }])
    expect(post.mock.calls[1]).toEqual(['/api/v1/autonomy/inbox/10/decision', { decision: 'reject' }])
  })
})

describe('K-F store · 目标状态机与暂停全部', () => {
  it('pause/resume/abandon 统一 PATCH status，按 id 隔离 busy，成功后刷新', async () => {
    let rows = [goal(1)]
    const get = mock_get((url) => {
      if (url === '/api/v1/autonomy/goals') return { items: rows, next_cursor: null }
      if (url === '/api/v1/autonomy/overview') return overview({ active_goals: 1 })
      throw new Error(`未预期 GET ${url}`)
    })
    const gate = deferred<AutonomyGoal>()
    const patch = vi
      .spyOn(http, 'patch')
      .mockImplementation((() => gate.promise) as unknown as typeof http.patch)

    const store = useAutonomyStore()
    await store.load_goals()

    const first = store.pause_goal(1)
    expect(store.goal_action(1)).toBe('pause')
    await expect(store.pause_goal(1)).resolves.toBe(false)
    expect(patch).toHaveBeenCalledTimes(1)
    expect(patch.mock.calls[0]).toEqual(['/api/v1/autonomy/goals/1', { status: 'paused' }])

    rows = [goal(1, { status: 'paused' })]
    gate.resolve(goal(1, { status: 'paused' }))
    await expect(first).resolves.toBe(true)
    expect(store.goal_action(1)).toBeNull()
    expect(store.goals[0]?.status).toBe('paused')

    patch.mockResolvedValueOnce(goal(1, { status: 'active' }))
    rows = [goal(1, { status: 'active' })]
    await expect(store.resume_goal(1)).resolves.toBe(true)
    expect(patch.mock.calls[1]).toEqual(['/api/v1/autonomy/goals/1', { status: 'active' }])

    patch.mockResolvedValueOnce(goal(1, { status: 'abandoned' }))
    rows = [goal(1, { status: 'abandoned' })]
    await expect(store.abandon_goal(1)).resolves.toBe(true)
    expect(patch.mock.calls[2]).toEqual(['/api/v1/autonomy/goals/1', { status: 'abandoned' }])
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/autonomy/goals')).toHaveLength(4)
  })

  it('目标操作失败：goals_error 可读，busy 复位，按服务端真值刷新', async () => {
    mock_dashboard({ goals: [goal(1)], overview: overview({ active_goals: 1 }) })
    vi.spyOn(http, 'patch').mockRejectedValue(new ApiError(40401, 'goal not found'))

    const store = useAutonomyStore()
    await store.load_goals()
    await expect(store.abandon_goal(1)).resolves.toBe(false)
    expect(store.goals_error).toContain('放弃目标失败')
    expect(store.goals_error).toContain('不存在或不属于当前用户')
    expect(store.goal_action(1)).toBeNull()
    expect(store.goals.map((row) => row.id)).toEqual([1])
  })

  it('创建目标：POST 成功刷新 goals/overview，creating 复位', async () => {
    let rows: AutonomyGoal[] = []
    const get = mock_get((url) => {
      if (url === '/api/v1/autonomy/goals') return { items: rows, next_cursor: null }
      if (url === '/api/v1/autonomy/overview') return overview({ active_goals: rows.length })
      throw new Error(`未预期 GET ${url}`)
    })
    const post = vi.spyOn(http, 'post').mockImplementation((async () => {
      rows = [goal(9)]
      return goal(9)
    }) as unknown as typeof http.post)

    const store = useAutonomyStore()
    const created = await store.create_goal({
      title: '目标 9',
      objective: null,
      success_criteria: null,
      priority: 50,
      autonomy_level: 'L2'
    })
    expect(created?.id).toBe(9)
    expect(store.goals.map((row) => row.id)).toEqual([9])
    expect(store.creating).toBe(false)
    expect(post.mock.calls[0]?.[0]).toBe('/api/v1/autonomy/goals')
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/autonomy/goals')).toHaveLength(1)
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/autonomy/overview')).toHaveLength(1)
  })

  it('暂停全部：POST 后只刷新 overview/policy；状态只信服务端，失败可读', async () => {
    let paused = false
    const get = mock_get((url) => {
      if (url === '/api/v1/autonomy/overview') {
        return overview({ autonomy_paused: paused, active_goals: 1 })
      }
      if (url === '/api/v1/autonomy/policies') return policy({ enabled: !paused })
      if (url === '/api/v1/autonomy/goals') return { items: [goal(1)], next_cursor: null }
      throw new Error(`未预期 GET ${url}`)
    })
    const post = vi.spyOn(http, 'post').mockImplementation((async (url: string) => {
      paused = url.endsWith('/pause-all')
      return { paused, affected_goals: 1 }
    }) as unknown as typeof http.post)

    const store = useAutonomyStore()
    await store.load_goals()
    await store.load_policy()
    await store.load_overview()
    expect(store.autonomy_paused).toBe(false)

    await expect(store.pause_all()).resolves.toBe(true)
    expect(post.mock.calls[0]).toEqual(['/api/v1/autonomy/pause-all'])
    expect(store.autonomy_paused).toBe(true)
    expect(store.policy?.enabled).toBe(false)
    expect(store.pause_all_pending).toBe(false)
    // pause-all 会把 active 目标批量置 paused：goals 也按服务端真值刷新
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/autonomy/goals')).toHaveLength(2)

    await expect(store.resume_all()).resolves.toBe(true)
    expect(post.mock.calls[1]).toEqual(['/api/v1/autonomy/resume-all'])
    expect(store.autonomy_paused).toBe(false)
    expect(get.mock.calls.filter(([url]) => url === '/api/v1/autonomy/goals')).toHaveLength(3)

    post.mockRejectedValueOnce(new ApiError(50001, 'boom'))
    await expect(store.pause_all()).resolves.toBe(false)
    expect(store.pause_all_error).toContain('暂停全部失败（50001）')
    expect(store.pause_all_pending).toBe(false)
  })
})

/* -------------------------------------------------------------------------- */
/* 静态接线                                                                    */
/* -------------------------------------------------------------------------- */

describe('K-F 页面/路由/侧栏 · 静态门禁（不挂载 .vue）', () => {
  it('目标 tab：创建表单 + pause/resume/abandon + 空/错误/加载', () => {
    const view = code_of(VIEW)
    for (const needle of [
      'useAutonomyStore',
      'data-kf-create',
      '创建目标',
      'handle_goal_action(row as AutonomyGoal, \'pause\')',
      'handle_goal_action(row as AutonomyGoal, \'resume\')',
      'handle_goal_action(row as AutonomyGoal, \'abandon\')',
      'store.pause_goal',
      'store.resume_goal',
      'store.abandon_goal',
      ':loading="goals_loading"',
      'v-if="goals_error"',
      'empty-title="还没有目标"',
      'success_criteria',
      'autonomy_level',
      'priority'
    ]) {
      expect(view, `Autonomy.vue 缺少：${needle}`).toContain(needle)
    }
  })

  it('待审核 tab：approve/reject/defer + 乐观 busy + 空/错误/加载', () => {
    const view = code_of(VIEW)
    for (const needle of [
      'data-kf-inbox',
      'store.decide',
      'handle_decide(row as AutonomyInboxItem, \'approve\')',
      'handle_decide(row as AutonomyInboxItem, \'reject\')',
      'handle_decide(row as AutonomyInboxItem, \'defer\')',
      'store.decision_action(row.id)',
      'store.decision_action(row.id) === \'approve\'',
      'store.decision_action(row.id) === \'reject\'',
      'store.decision_action(row.id) === \'defer\'',
      ':loading="inbox_loading"',
      'v-if="inbox_error"',
      'empty-title="没有待审核的提案"'
    ]) {
      expect(view, `Autonomy.vue 缺少：${needle}`).toContain(needle)
    }
  })

  it('Outbox + 策略/DND + 暂停全部 + 概览', () => {
    const view = code_of(VIEW)
    for (const needle of [
      'data-kf-outbox',
      'store.load_outbox',
      'data-kf-policy',
      'data-kf-dnd',
      'dnd_text',
      'budget_entries',
      'data-kf-pause-all',
      'store.pause_all',
      'store.resume_all',
      '暂停全部自主',
      '恢复全部自主',
      'data-kf-overview="active"',
      'data-kf-overview="pending"',
      'data-kf-overview="budget"',
      'data-kf-overview="paused"'
    ]) {
      expect(view, `Autonomy.vue 缺少：${needle}`).toContain(needle)
    }
    // 页面不展示内部租约/认领/去重字段
    for (const forbidden of ['claimed_by', 'lease_until', 'dedupe_key']) {
      expect(view).not.toContain(forbidden)
    }
  })

  it('store：五个加载器 + 乐观移出 + 失败恢复 + 暂停全部', () => {
    const store = code_of(STORE)
    for (const needle of [
      'load_goals',
      'load_inbox',
      'load_outbox',
      'load_policy',
      'load_overview',
      'inbox.value = inbox.value.filter((item) => item.id !== id)',
      'inbox.value = previous',
      'deciding.value[id] = decision',
      'await updateGoal(id, { status: GOAL_ACTION_STATUS[action] })',
      'await pauseAll()',
      'await resumeAll()',
      'autonomy_error_text'
    ]) {
      expect(store, `stores/autonomy.ts 缺少：${needle}`).toContain(needle)
    }
    expect(store).not.toContain('claimed_by')
  })

  it('路由 /autonomy 与侧栏「自主中心」入口存在并指向同一组件', () => {
    expect(ROUTER).toContain("path: 'autonomy'")
    expect(ROUTER).toContain("name: 'autonomy'")
    expect(ROUTER).toContain("import('@/views/Autonomy.vue')")
    expect(ROUTER).toContain("title: '自主中心'")

    const sidebar = code_of(SIDEBAR)
    expect(sidebar).toContain("{ to: '/autonomy', label: '自主中心'")
  })
})

/* -------------------------------------------------------------------------- */
/* 类型契约（编译期 + 运行时轻断言）                                            */
/* -------------------------------------------------------------------------- */

describe('K-F 类型契约 · 公共 DTO 字段', () => {
  it('Goal/Inbox/Outbox/Policy 可被类型接受，且不含内部租约键', () => {
    const g: AutonomyGoal = goal(1)
    const i: AutonomyInboxItem = inbox_item(2)
    const o: AutonomyOutboxItem = outbox_item(3)
    const p: AutonomyPolicy = policy()

    expect(g.status).toBe('active')
    expect(g.autonomy_level).toBe('L2')
    expect(i.event_type).toBe('proposal')
    expect(i.payload_json?.risk).toBe('medium')
    expect(o.channel).toBe('ws')
    expect(p.dnd_json).toEqual({ start: '22:00', end: '08:00' })
    expect('claimed_by' in i).toBe(false)
    expect('lease_until' in i).toBe(false)
    expect('dedupe_key' in o).toBe(false)
  })
})