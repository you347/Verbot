/**
 * 本文件用途：WB-16 Stage C2 团队只读面板门禁（纯函数 + 源码静态门禁，不 import .vue）。
 * 依据：WB-16 卡 §4 V-1..V-5 —— 角色/短码/run_state/attempt/预算/摘要/失败原因/依赖/
 *       blocked/partial/critical 语义；404/不可用/非团队任务回退旧 MultiAgentPanel；
 *       只读（无 stop/send/改派按钮、无新 WS、无 raw CoT）；flag 关闭不请求。
 * 边界：run/task 对象均为 **FIXTURE（契约样本）**，只验证映射/门禁，不冒充真后端 E2E；
 *       真 DOM 由主控在团队 flag 开启后用真实团队任务验收（卡片已声明）。
 */
import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, http } from '@/api/request'
import {
  build_team_member_rows,
  describe_team_outcome,
  describe_team_plan_error,
  getTaskTeamPlan,
  is_team_panel_enabled,
  is_team_plan_missing,
  normalize_team_plan_snapshot,
  token_pair_label,
  type AgentRunItem,
  type TeamPlanSnapshot
} from '@/api/agentRun'
import type { TaskDetail } from '@/api/task'

const PANEL = readFileSync(
  new URL('../src/components/MultiAgentPanel.vue', import.meta.url),
  'utf8'
)
const TEAM_PANEL = readFileSync(new URL('../src/components/TeamPanel.vue', import.meta.url), 'utf8')
const API = readFileSync(new URL('../src/api/agentRun.ts', import.meta.url), 'utf8')

/* -------------------------------------------------------------------------- */
/* FIXTURE（契约样本，非真后端）                                               */
/* -------------------------------------------------------------------------- */

/** 快照原始 JSON（与 TeamPlanSnapshot 序列化同形，snake_case） */
const SNAPSHOT_RAW = {
  kind: 'team_plan_v1',
  fingerprint: 'fp-sha256',
  parent_task_id: 9001,
  confirmed_at: '2026-11-23T10:00:00',
  team_plan: {
    version: 'team_plan_v1',
    brief: '调研竞品并输出评审报告',
    members: [
      {
        key: 'm1',
        role: '调研',
        agent_id: 5,
        description: '调研竞品',
        depends_on: [],
        budget: 8000,
        critical: true
      },
      {
        key: 'm2',
        role: '写作',
        agent_id: 6,
        description: '撰写报告',
        depends_on: ['m1'],
        budget: 5000,
        critical: false
      },
      {
        key: 'm3',
        role: '评审',
        agent_id: 7,
        description: '评审报告',
        depends_on: ['m2'],
        budget: 3000,
        critical: false
      }
    ]
  },
  members: [
    {
      key: 'm1',
      role: '调研',
      agent_id: 5,
      task_id: 9101,
      agent_run_id: 'a1a1a1a1-1111-4111-8111-111111111111',
      depends_on: [],
      budget: 8000,
      critical: true
    },
    {
      key: 'm2',
      role: '写作',
      agent_id: 6,
      task_id: 9102,
      agent_run_id: 'b2b2b2b2-2222-4222-8222-222222222222',
      depends_on: ['m1'],
      budget: 5000,
      critical: false
    },
    {
      key: 'm3',
      role: '评审',
      agent_id: 7,
      task_id: 9103,
      agent_run_id: 'c3c3c3c3-3333-4333-8333-333333333333',
      depends_on: ['m2'],
      budget: 3000,
      critical: false
    }
  ]
}

function run(overrides: Partial<AgentRunItem>): AgentRunItem {
  return {
    agent_run_id: 'run-1',
    task_id: 9101,
    parent_task_id: 9001,
    parent_agent_id: 1,
    agent_id: 5,
    agent_name: '研究员',
    status: 'executing',
    run_state: 'running',
    attempt_no: 1,
    started_at: null,
    ended_at: null,
    ended_reason: null,
    workspace_path: null,
    summary: null,
    ...overrides
  }
}

function detail(overrides: Partial<TaskDetail>): TaskDetail {
  return {
    id: 9101,
    agent_id: 5,
    title: '成员任务',
    input_text: '',
    input_type: 'text',
    command_mode: 'goal',
    status: 'executing',
    workspace_path: 'C:/ws',
    attachments: null,
    result_summary: null,
    error_message: null,
    retry_count: 0,
    parent_task_id: 9001,
    started_at: null,
    completed_at: null,
    steps: [],
    token_budget: 8000,
    tokens_used: 1200,
    budget_exceeded: false,
    ...overrides
  }
}

function snapshot(): TeamPlanSnapshot {
  return normalize_team_plan_snapshot(SNAPSHOT_RAW)
}

afterEach(() => {
  vi.restoreAllMocks()
})

/* -------------------------------------------------------------------------- */
/* 快照规范化                                                                  */
/* -------------------------------------------------------------------------- */

describe('WB-16 · normalize_team_plan_snapshot（只读快照）', () => {
  it('原样映射 kind/fingerprint/parent_task_id/team_plan/members（不造字段）', () => {
    const data = snapshot()
    expect(data.kind).toBe('team_plan_v1')
    expect(data.parent_task_id).toBe(9001)
    expect(data.team_plan.brief).toBe('调研竞品并输出评审报告')
    expect(data.members).toHaveLength(3)
    expect(data.members[0].agent_run_id).toBe('a1a1a1a1-1111-4111-8111-111111111111')
    expect(data.members[1].depends_on).toEqual(['m1'])
    expect(data.members[0].critical).toBe(true)
  })

  it('形状异常 → 抛错（调用方回退旧面板，不当作无团队静默吞掉）', () => {
    expect(() => normalize_team_plan_snapshot(null)).toThrow(/data 不是对象/)
    expect(() => normalize_team_plan_snapshot([])).toThrow(/data 不是对象/)
    expect(() => normalize_team_plan_snapshot({})).toThrow(/team_plan 不是对象/)
    expect(() =>
      normalize_team_plan_snapshot({ team_plan: { members: 'nope' }, members: [] })
    ).toThrow(/team_plan.members 不是数组/)
    expect(() =>
      normalize_team_plan_snapshot({ team_plan: { members: [] }, members: null })
    ).toThrow(/members 不是数组/)
    expect(() =>
      normalize_team_plan_snapshot({ team_plan: { members: [] }, members: [null] })
    ).toThrow(/第 1 个成员不是对象/)
  })

  it('成员缺 key/task_id/agent_run_id/agent_id → 抛错（不伪造 run/任务）', () => {
    const base = { team_plan: { members: [{ key: 'm1' }] }, members: [] as unknown[] }
    const missing = (patch: Record<string, unknown>) => ({
      ...base,
      members: [{ agent_id: 5, task_id: 1, agent_run_id: 'r', key: 'm1', ...patch }]
    })
    expect(() => normalize_team_plan_snapshot(missing({ key: '' }))).toThrow(/缺少 key/)
    expect(() => normalize_team_plan_snapshot(missing({ task_id: 0 }))).toThrow(/task_id/)
    expect(() => normalize_team_plan_snapshot(missing({ agent_run_id: ' ' }))).toThrow(
      /缺少 agent_run_id/
    )
    expect(() => normalize_team_plan_snapshot(missing({ agent_id: null }))).toThrow(/agent_id/)
  })

  it('可选字段缺失 → null（展示「—」，不猜角色/预算/critical）', () => {
    const data = normalize_team_plan_snapshot({
      team_plan: { members: [] },
      members: [{ key: 'm1', agent_id: 5, task_id: 1, agent_run_id: 'r' }]
    })
    expect(data.kind).toBeNull()
    expect(data.parent_task_id).toBeNull()
    expect(data.members[0].role).toBeNull()
    expect(data.members[0].budget).toBeNull()
    expect(data.members[0].critical).toBeNull()
    expect(data.members[0].depends_on).toBeNull()
  })
})

/* -------------------------------------------------------------------------- */
/* 行合并                                                                      */
/* -------------------------------------------------------------------------- */

describe('WB-16 · build_team_member_rows（快照 + 读模型 + 子任务）', () => {
  it('角色/短码/run_state/attempt/预算/已用/摘要/依赖/critical 全部来自真实源', () => {
    const runs = [
      run({
        task_id: 9101,
        agent_run_id: 'a1a1a1a1-1111-4111-8111-111111111111',
        status: 'done',
        run_state: 'ended',
        attempt_no: 1,
        ended_reason: 'completed',
        summary: '读模型摘要 m1'
      }),
      run({
        task_id: 9102,
        agent_run_id: 'b2b2b2b2-2222-4222-8222-222222222222',
        agent_name: '写作者',
        status: 'executing',
        run_state: 'running',
        attempt_no: 2
      }),
      run({
        task_id: 9103,
        agent_run_id: 'c3c3c3c3-3333-4333-8333-333333333333',
        status: 'created',
        run_state: 'pending',
        attempt_no: 1
      })
    ]
    const details = [
      detail({ id: 9101, status: 'done', result_summary: '子任务摘要 m1', tokens_used: 4321 }),
      detail({ id: 9102, status: 'executing', tokens_used: 1500 }),
      detail({ id: 9103, status: 'created', tokens_used: 0 })
    ]
    const rows = build_team_member_rows(snapshot(), runs, details)
    expect(rows.map((row) => row.key)).toEqual(['m1', 'm2', 'm3'])
    expect(rows[0].role).toBe('调研')
    expect(rows[0].agent_run_id).toBe('a1a1a1a1-1111-4111-8111-111111111111')
    expect(rows[0].run_state).toBe('ended')
    expect(rows[0].attempt_no).toBe(1)
    expect(rows[0].budget).toBe(8000)
    expect(rows[0].used_tokens).toBe(4321)
    expect(rows[0].summary).toBe('子任务摘要 m1')
    expect(rows[0].outcome).toBe('done')
    expect(rows[0].critical).toBe(true)
    expect(rows[1].agent_name).toBe('写作者')
    expect(rows[1].depends_on).toEqual(['m1'])
    // created + depends_on → 等待依赖（不是失败，也不是伪造 running）
    expect(rows[2].waiting_dependency).toBe(true)
    expect(rows[2].outcome).toBe('waiting')
    expect(rows[2].outcome_label).toBe('等待依赖')
  })

  it('读模型缺失 → run 字段显示「—」（初值不伪造），run_id 回退快照原文', () => {
    const rows = build_team_member_rows(snapshot(), [], [])
    expect(rows[0].agent_run_id).toBe('a1a1a1a1-1111-4111-8111-111111111111')
    expect(rows[0].run_state).toBe('')
    expect(rows[0].attempt_no).toBeNull()
    expect(rows[0].status).toBe('')
    // 状态未知 → pending（不做状态猜测）；预算仍取快照真实值
    expect(rows[0].outcome).toBe('pending')
    expect(rows[0].budget).toBe(8000)
    expect(rows[0].used_tokens).toBeNull()
  })

  it('非 critical 失败 + 下游 blocked：blocked 只识别运行器冻结原文，失败原因取子任务 error_message', () => {
    const runs = [
      run({ task_id: 9101, status: 'done', run_state: 'ended', attempt_no: 1 }),
      run({ task_id: 9102, status: 'error', run_state: 'ended', attempt_no: 1 }),
      run({ task_id: 9103, status: 'error', run_state: 'ended', attempt_no: 1 })
    ]
    const details = [
      detail({ id: 9101, status: 'done', result_summary: 'ok' }),
      detail({
        id: 9102,
        status: 'error',
        result_summary: '成员执行失败：工具越权',
        error_message: '工具 file_write 不在白名单'
      }),
      detail({
        id: 9103,
        status: 'error',
        result_summary: '上游依赖失败，任务被阻塞（blocked）',
        error_message: 'blocked：上游依赖失败'
      })
    ]
    const rows = build_team_member_rows(snapshot(), runs, details)
    expect(rows[1].outcome).toBe('failed')
    expect(rows[1].blocked).toBe(false)
    expect(rows[1].failure_reason).toBe('工具 file_write 不在白名单')
    expect(rows[2].outcome).toBe('blocked')
    expect(rows[2].blocked).toBe(true)
    expect(rows[2].outcome_label).toBe('阻塞')
  })

  it('同一 task 多 attempt 取最新（attempt_no 最大）的读模型行', () => {
    const runs = [
      run({ task_id: 9101, agent_run_id: 'old-run', attempt_no: 1, run_state: 'ended' }),
      run({ task_id: 9101, agent_run_id: 'new-run-2', attempt_no: 2, run_state: 'running' })
    ]
    const rows = build_team_member_rows(snapshot(), runs, [])
    expect(rows[0].agent_run_id).toBe('new-run-2')
    expect(rows[0].attempt_no).toBe(2)
  })
})

/* -------------------------------------------------------------------------- */
/* 结果语义                                                                    */
/* -------------------------------------------------------------------------- */

describe('WB-16 · describe_team_outcome（critical/partial/blocked 语义）', () => {
  function rows_with(status_by_key: Record<string, string>, critical: string[] = []) {
    const runs = Object.entries(status_by_key).map(([key, status], index) =>
      run({
        task_id: 9101 + index,
        status,
        run_state: 'ended',
        attempt_no: 1
      })
    )
    const base = snapshot()
    return build_team_member_rows(
      {
        ...base,
        members: base.members.map((member) =>
          critical.includes(member.key) ? { ...member, critical: true } : member
        )
      },
      runs,
      []
    )
  }

  it('进行中：父任务未结束 → 进行中（不提前宣称结果）', () => {
    const outcome = describe_team_outcome('executing', null, rows_with({ m1: 'executing' }))
    expect(outcome.kind).toBe('running')
    expect(outcome.label).toBe('进行中')
  })

  it('全部完成 → 已完成（done）', () => {
    const outcome = describe_team_outcome('done', '团队执行完成：3/3 成员完成', rows_with({
      m1: 'done',
      m2: 'done',
      m3: 'done'
    }))
    expect(outcome.kind).toBe('done')
    expect(outcome.detail).toBe('')
  })

  it('非 critical 失败 + 父 done/partial → 部分完成（partial），下游 blocked 计数', () => {
    const runs = [
      run({ task_id: 9101, status: 'done', run_state: 'ended', attempt_no: 1 }),
      run({ task_id: 9102, status: 'error', run_state: 'ended', attempt_no: 1 }),
      run({ task_id: 9103, status: 'error', run_state: 'ended', attempt_no: 1 })
    ]
    const details = [
      detail({ id: 9103, status: 'error', result_summary: '上游依赖失败，任务被阻塞（blocked）' })
    ]
    const rows = build_team_member_rows(snapshot(), runs, details)
    const outcome = describe_team_outcome('done', 'partial｜团队执行部分完成：2/3 成员完成', rows)
    expect(outcome.kind).toBe('partial')
    expect(outcome.label).toBe('部分完成（partial）')
    expect(outcome.detail).toContain('失败/阻塞成员 2 个')
    expect(outcome.detail).toContain('下游 blocked 1 个')
  })

  it('critical 成员失败 + 父 error → 团队失败（error），注明 critical', () => {
    const runs = [
      run({ task_id: 9101, status: 'error', run_state: 'ended', attempt_no: 1 }),
      run({ task_id: 9102, status: 'cancelled', run_state: 'ended', attempt_no: 1 }),
      run({ task_id: 9103, status: 'cancelled', run_state: 'ended', attempt_no: 1 })
    ]
    const rows = build_team_member_rows(snapshot(), runs, [])
    const outcome = describe_team_outcome('error', '团队执行失败（critical 成员失败）', rows)
    expect(outcome.kind).toBe('error')
    expect(outcome.label).toBe('团队失败（error）')
    expect(outcome.detail).toContain('m1')
    expect(outcome.detail).toContain('团队 error')
  })
})

/* -------------------------------------------------------------------------- */
/* 展示辅助                                                                    */
/* -------------------------------------------------------------------------- */

describe('WB-16 · 展示辅助（缺失不伪造）', () => {
  it('token_pair_label：已用/预算千分位；缺失「—」', () => {
    expect(token_pair_label(8000, 1234)).toBe('1,234 / 8,000')
    expect(token_pair_label(8000, null)).toBe('— / 8,000')
    expect(token_pair_label(null, 1234)).toBe('1,234 / —')
    expect(token_pair_label(null, null)).toBe('—')
  })

  it('flag 仅严格 "true" 开启（关闭/缺省不请求团队端点）', () => {
    expect(is_team_panel_enabled('true')).toBe(true)
    expect(is_team_panel_enabled('TRUE')).toBe(false)
    expect(is_team_panel_enabled('1')).toBe(false)
    expect(is_team_panel_enabled(undefined)).toBe(false)
    expect(is_team_panel_enabled(false)).toBe(false)
  })

  it('404/40401 视为「无快照」静默回退；其它错误给出降级文案', () => {
    expect(is_team_plan_missing(new ApiError(404, 'not found'))).toBe(true)
    expect(is_team_plan_missing(new ApiError(40401, 'not found'))).toBe(true)
    expect(is_team_plan_missing(new ApiError(500, 'boom'))).toBe(false)
    expect(is_team_plan_missing(new Error('network'))).toBe(false)
    expect(describe_team_plan_error(new ApiError(404, ''))).toContain('404')
    expect(describe_team_plan_error(new ApiError(500, 'boom'))).toBe('boom')
    expect(describe_team_plan_error(new Error('network down'))).toBe('network down')
    expect(describe_team_plan_error(null)).toBe('团队方案快照加载失败')
  })
})

/* -------------------------------------------------------------------------- */
/* 请求                                                                        */
/* -------------------------------------------------------------------------- */

describe('WB-16 · getTaskTeamPlan（FIXTURE，非真后端）', () => {
  it('GET /tasks/{id}/team-plan：路径 / silent / 信封拆包 + 规范化', async () => {
    const spy = vi.spyOn(http, 'get').mockResolvedValue(SNAPSHOT_RAW)
    const data = await getTaskTeamPlan(9001)
    expect(spy).toHaveBeenCalledWith('/api/v1/tasks/9001/team-plan', undefined, {
      silent: true
    })
    expect(data.members).toHaveLength(3)
    expect(data.members[1].depends_on).toEqual(['m1'])
  })

  it('task_id 非法 → 拒绝且不发请求（与后端 40001 同口径）', async () => {
    const spy = vi.spyOn(http, 'get')
    await expect(getTaskTeamPlan(0)).rejects.toMatchObject({ code: 400 })
    await expect(getTaskTeamPlan(Number.NaN)).rejects.toBeInstanceOf(ApiError)
    expect(spy).not.toHaveBeenCalled()
  })

  it('接口漂移（team_plan 缺失）→ reject，不静默成空', async () => {
    vi.spyOn(http, 'get').mockResolvedValue({ members: [] })
    await expect(getTaskTeamPlan(9001)).rejects.toThrow(/team_plan 不是对象/)
  })
})

/* -------------------------------------------------------------------------- */
/* 源码静态门禁                                                                */
/* -------------------------------------------------------------------------- */

describe('WB-16/WB-17 · TeamPanel.vue（展示不回退；控制受 active/终态门控）', () => {
  it('WB-17 控制存在但受门控：stop/send 仅 active，改派仅 run 已结束且非 done', () => {
    expect(TEAM_PANEL).toContain('data-wb17-team-stop')
    expect(TEAM_PANEL).toContain('data-wb17-team-send')
    expect(TEAM_PANEL).toContain('data-wb17-team-reassign')
    expect(TEAM_PANEL).toContain('v-if="row_active(row)"')
    expect(TEAM_PANEL).toContain('v-if="row_reassignable(row)"')
    expect(TEAM_PANEL).toContain('is_team_member_active(row as TeamMemberRow)')
    expect(TEAM_PANEL).toContain('can_reassign_member(row as TeamMemberRow)')
    expect(TEAM_PANEL).toContain('stopAgentRun')
    expect(TEAM_PANEL).toContain('teamReassign')
    expect(TEAM_PANEL).toContain('submitTaskInput')
    // 无新 WS/无直连 http/无 v-html；steer 属 WB-17 既有通道（不再禁止）
    expect(TEAM_PANEL).not.toContain('http.post')
    expect(TEAM_PANEL).not.toContain('http.put')
    expect(TEAM_PANEL).not.toContain('new WebSocket')
    expect(TEAM_PANEL).not.toContain('ws/client')
    expect(TEAM_PANEL).not.toContain('v-html')
    expect(TEAM_PANEL).toContain("from '@/api/steer'")
    expect(TEAM_PANEL).toContain('postSteer(member.task_id')
  })

  it('不展示 raw CoT/正文（无 chain_of_thought / reasoning / input_text）', () => {
    expect(TEAM_PANEL).not.toContain('chain_of_thought')
    expect(TEAM_PANEL).not.toContain('reasoning_content')
    expect(TEAM_PANEL).not.toContain('input_text')
    expect(TEAM_PANEL).not.toContain('system_prompt')
  })

  it('展示字段齐全：角色/短码/run_state/attempt/预算/摘要/失败原因/依赖/critical/blocked', () => {
    for (const anchor of [
      'data-wb16-team-panel',
      'data-wb16-team-role',
      'data-wb16-team-run-id',
      'data-wb16-team-run-state',
      'data-wb16-team-attempt',
      'data-wb16-team-outcome',
      'data-wb16-team-blocked',
      'data-wb16-team-critical',
      'data-wb16-team-budget',
      'data-wb16-team-depends',
      'data-wb16-team-summary',
      'data-wb16-team-error'
    ]) {
      expect(TEAM_PANEL).toContain(anchor)
    }
    expect(TEAM_PANEL).toContain('short_agent_run_id')
    expect(TEAM_PANEL).toContain('run_state_label')
    expect(TEAM_PANEL).toContain('attempt_label')
    expect(TEAM_PANEL).toContain('token_pair_label')
    expect(TEAM_PANEL).toContain('build_team_member_rows')
    expect(TEAM_PANEL).toContain('describe_team_outcome')
    expect(TEAM_PANEL).toContain('只读')
    // 无定时器/订阅：刷新沿用父组件既有结构轮询
    expect(TEAM_PANEL).not.toContain('setInterval')
    expect(TEAM_PANEL).not.toContain('addEventListener')
  })
})

describe('WB-16 · MultiAgentPanel.vue（flag + 分支 + 回退）', () => {
  it('仅 VITE_TEAM_ENABLED === "true" 时尝试团队快照；flag 关闭不发请求', () => {
    expect(PANEL).toContain('VITE_TEAM_ENABLED')
    expect(PANEL).toContain('is_team_panel_enabled(team_flag)')
    expect(PANEL).toContain('if (!team_enabled || parent_ids.length === 0)')
    expect(PANEL).toContain('team_plans.value = {}')
  })

  it('存在团队快照 → TeamPanel 分支（按父任务，传入快照/读模型/详情）', () => {
    expect(PANEL).toContain("import TeamPanel from '@/components/TeamPanel.vue'")
    expect(PANEL).toContain('<TeamPanel')
    expect(PANEL).toContain('v-if="group.team_plan"')
    expect(PANEL).toContain(':snapshot="group.team_plan"')
    expect(PANEL).toContain(':runs="group.runs"')
    expect(PANEL).toContain(':details="group.worker_details"')
    expect(PANEL).toContain(':parent_status="group.parent_run?.status || group.parent_status"')
    expect(PANEL).toContain(':parent_summary="group.parent_run?.summary ?? group.parent_summary"')
  })

  it('404/非团队任务 → 静默回退旧面板；其它失败提示后回退，不阻塞聊天', () => {
    expect(PANEL).toContain('is_team_plan_missing(error)')
    expect(PANEL).toContain('describe_team_plan_error(error)')
    expect(PANEL).toContain('<template v-else>')
    expect(PANEL).toContain('data-wb16-team-plan-degraded')
    expect(PANEL).toContain('团队面板不可用，已回退旧多 Agent 面板')
    expect(PANEL).toContain('聊天与执行不受影响')
    // 旧表格仍在 v-else 分支内（回退路径保留 Trace / 现有列）
    expect(PANEL).toContain('<el-table :data="group.workers"')
    expect(PANEL).toContain('data-wb12-worker-run-id')
  })

  it('复用既有刷新/状态机制：团队快照随 load_structure 拉取，不新增 WS', () => {
    expect(PANEL).toContain('await Promise.all([load_agent_runs(parent_ids), load_team_plans(parent_ids)])')
    expect(PANEL).toContain('async function load_team_plans(')
    expect(PANEL).not.toContain('new WebSocket')
    expect(PANEL).not.toContain("from '@/ws/client'")
  })
})

describe('WB-16/WB-17 · api/agentRun.ts（团队只读快照 + WB-17 控制写端点）', () => {
  it('保留 GET /tasks/{id}/team-plan（silent）；WB-17 仅新增 stop/reassign 两个 POST', () => {
    expect(API).toContain('/api/v1/tasks/${Math.trunc(id)}/team-plan')
    expect(API).toContain('export function getTaskTeamPlan')
    expect(API).toContain('export function stopAgentRun')
    expect(API).toContain('export function teamReassign')
    expect(API).toContain('/agent-runs/')
    expect(API).toContain('/team-reassign')
    expect(API).not.toContain('http.put')
    expect(API).not.toContain('http.patch')
    expect(API).not.toContain('http.delete')
    expect(API).not.toContain('new WebSocket')
  })

  it('不新增伪造字段：无 randomUUID/Math.random；不返回 system_prompt/api_key', () => {
    expect(API).not.toContain('crypto.randomUUID')
    expect(API).not.toContain('Math.random')
    expect(API).not.toContain('system_prompt')
    expect(API).not.toContain('api_key')
  })
})