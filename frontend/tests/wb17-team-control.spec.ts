/**
 * 本文件用途：WB-17 Stage C2 团队控制门禁（API adapter + 纯函数 + 源码静态门禁）。
 * 依据：WB-17 卡 §1/§2/§4 V-4/V-5 —— 成员 stop 复用既有 agent-run stop；send 复用既有
 *       task input（只定位成员 task_id）；显式改派 POST /tasks/{parent}/team-reassign；
 *       仅 active 成员显示 stop/send；改派需显式确认；操作后刷新；无新 WS/消息协议。
 * 边界：HTTP 全部被 spy 拦截；run/task 对象为 **FIXTURE（契约样本）**，只验证适配/门控，
 *       不冒充真后端 E2E（真 E2E 由主控在团队 flag 下执行）。
 */
import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, http } from '@/api/request'
import {
  can_reassign_member,
  describe_team_control_error,
  is_team_member_active,
  normalize_team_reassign,
  stopAgentRun,
  teamReassign,
  type TeamMemberRow,
  type TeamReassignResult
} from '@/api/agentRun'

const PANEL = readFileSync(
  new URL('../src/components/MultiAgentPanel.vue', import.meta.url),
  'utf8'
)
const TEAM_PANEL = readFileSync(new URL('../src/components/TeamPanel.vue', import.meta.url), 'utf8')

afterEach(() => {
  vi.restoreAllMocks()
})

/** 团队面板行 fixture（字段齐全；值仅用于门控，不是真后端数据） */
function member_row(overrides: Partial<TeamMemberRow> = {}): TeamMemberRow {
  return {
    key: 'm2',
    role: '写作',
    agent_id: 6,
    task_id: 5201,
    agent_run_id: '2b8f6e1c-1111-4a2b-9c3d-abcdef012345',
    agent_name: '写手',
    run_state: 'ended',
    attempt_no: 1,
    status: 'error',
    outcome: 'failed',
    outcome_label: '失败',
    budget: 5000,
    used_tokens: 1200,
    summary: '上游依赖失败',
    failure_reason: 'timeout',
    depends_on: ['m1'],
    critical: false,
    waiting_dependency: false,
    blocked: true,
    ...overrides
  }
}

const REASSIGN_RESULT: TeamReassignResult = {
  parent_task_id: 5100,
  new_task_id: 5300,
  new_agent_run_id: '9c1d2e3f-2222-4b3c-8d4e-0123456789ab',
  replaced_task_id: 5201,
  replaced_run_id: '2b8f6e1c-1111-4a2b-9c3d-abcdef012345',
  agent_id: 6,
  budget: 5000,
  critical: false,
  permission_mode: 'workspace_write',
  allowed_tools: ['file_read'],
  replayed: false
}

describe('WB-17 · stopAgentRun（复用既有 agent-run stop）', () => {
  it('POST /api/v1/agent-runs/{run_id}/stop（silent），规范化必填字段', async () => {
    const spy = vi.spyOn(http, 'post').mockResolvedValue({
      agent_run_id: REASSIGN_RESULT.replaced_run_id,
      task_id: 5201,
      status: 'cancelled'
    })
    const result = await stopAgentRun(REASSIGN_RESULT.replaced_run_id)
    expect(spy).toHaveBeenCalledWith(
      `/api/v1/agent-runs/${REASSIGN_RESULT.replaced_run_id}/stop`,
      undefined,
      { silent: true }
    )
    expect(result.task_id).toBe(5201)
    expect(result.status).toBe('cancelled')
  })

  it('run_id 为空 → 拒绝且不发请求（与后端 400/40001 同口径）', async () => {
    const spy = vi.spyOn(http, 'post')
    await expect(stopAgentRun('')).rejects.toMatchObject({ code: 400 })
    await expect(stopAgentRun('   ')).rejects.toBeInstanceOf(ApiError)
    expect(spy).not.toHaveBeenCalled()
  })

  it('响应漂移（缺 status/task_id）→ reject，不伪造成功', async () => {
    vi.spyOn(http, 'post').mockResolvedValue({ agent_run_id: 'run-1' })
    await expect(stopAgentRun('run-1')).rejects.toThrow(/缺少合法的 task_id|缺少 status/)
  })
})

describe('WB-17 · teamReassign（显式改派，additive）', () => {
  it('POST /api/v1/tasks/{parent}/team-reassign（snake_case 请求体，silent）', async () => {
    const spy = vi.spyOn(http, 'post').mockResolvedValue(REASSIGN_RESULT)
    const result = await teamReassign(5100, {
      replaced_task_id: 5201,
      replaced_run_id: REASSIGN_RESULT.replaced_run_id,
      agent_id: 6,
      description: '重写报告',
      budget: 5000,
      critical: false,
      reason: '成员超时'
    })
    expect(spy).toHaveBeenCalledWith(
      '/api/v1/tasks/5100/team-reassign',
      {
        replaced_task_id: 5201,
        replaced_run_id: REASSIGN_RESULT.replaced_run_id,
        agent_id: 6,
        description: '重写报告',
        budget: 5000,
        critical: false,
        reason: '成员超时'
      },
      { silent: true }
    )
    expect(result.new_task_id).toBe(5300)
    expect(result.new_agent_run_id).toBe(REASSIGN_RESULT.new_agent_run_id)
    expect(result.replaced_run_id).toBe(REASSIGN_RESULT.replaced_run_id)
    expect(result.replayed).toBe(false)
  })

  it('入参非法（parent/replaced_task_id/run_id）→ 拒绝且不发请求', async () => {
    const spy = vi.spyOn(http, 'post')
    await expect(teamReassign(0, {
      replaced_task_id: 5201,
      replaced_run_id: 'run-1'
    })).rejects.toMatchObject({ code: 400 })
    await expect(teamReassign(5100, {
      replaced_task_id: 0,
      replaced_run_id: 'run-1'
    })).rejects.toMatchObject({ code: 400 })
    await expect(teamReassign(5100, {
      replaced_task_id: 5201,
      replaced_run_id: ''
    })).rejects.toMatchObject({ code: 400 })
    expect(spy).not.toHaveBeenCalled()
  })

  it('响应漂移（缺 new_agent_run_id/new_task_id）→ reject，不伪造成功', async () => {
    vi.spyOn(http, 'post').mockResolvedValue({
      parent_task_id: 5100,
      replaced_task_id: 5201,
      replaced_run_id: 'run-1'
    })
    await expect(teamReassign(5100, {
      replaced_task_id: 5201,
      replaced_run_id: 'run-1'
    })).rejects.toThrow(/new_task_id|new_agent_run_id/)
  })

  it('normalize_team_reassign：replayed=true 透传（幂等重放不重复建）', () => {
    const normalized = normalize_team_reassign({ ...REASSIGN_RESULT, replayed: true })
    expect(normalized.replayed).toBe(true)
    expect(normalized.allowed_tools).toEqual(['file_read'])
    expect(normalized.permission_mode).toBe('workspace_write')
  })
})

describe('WB-17 · 成员控制显隐（UI 口径；后端仍为权威）', () => {
  it('stop/send 仅 active：created/planning/executing/waiting_input/retrying 或 run pending/running', () => {
    for (const status of ['created', 'planning', 'executing', 'waiting_input', 'retrying']) {
      expect(is_team_member_active(member_row({ status, run_state: 'ended' }))).toBe(true)
    }
    expect(is_team_member_active(member_row({ status: 'created', run_state: 'pending' }))).toBe(true)
    expect(is_team_member_active(member_row({ status: 'error', run_state: 'running' }))).toBe(true)
    expect(is_team_member_active(member_row({ status: 'error', run_state: 'ended' }))).toBe(false)
    expect(is_team_member_active(member_row({ status: 'done', run_state: '' }))).toBe(false)
    expect(is_team_member_active(null)).toBe(false)
  })

  it('改派仅 run 已结束且非 done；运行中/已完成/缺 run 不显示', () => {
    expect(can_reassign_member(member_row())).toBe(true)
    expect(can_reassign_member(member_row({ status: 'cancelled' }))).toBe(true)
    expect(can_reassign_member(member_row({ status: 'done' }))).toBe(false)
    expect(can_reassign_member(member_row({ run_state: 'running' }))).toBe(false)
    expect(can_reassign_member(member_row({ run_state: '' }))).toBe(false)
    expect(can_reassign_member(member_row({ agent_run_id: '' }))).toBe(false)
    expect(can_reassign_member(null)).toBe(false)
  })
})

describe('WB-17 · 错误文案（reason_code 原样展示）', () => {
  it('404/409/400/401 映射；非 ApiError 用 message', () => {
    expect(describe_team_control_error(new ApiError(404, 'x'))).toContain('404')
    expect(describe_team_control_error(new ApiError(409, 'reassign_conflict：冲突'))).toContain(
      'reassign_conflict'
    )
    expect(describe_team_control_error(new ApiError(400, 'member_run_active：仍在运行'))).toContain(
      'member_run_active'
    )
    expect(describe_team_control_error(new ApiError(401, 'x'))).toContain('401')
    expect(describe_team_control_error(new Error('boom'))).toBe('boom')
    expect(describe_team_control_error(null)).toBe('团队控制操作失败')
  })
})

describe('WB-17 · 组件源码门禁（无新 WS / 显式确认 / 操作后刷新）', () => {
  it('TeamPanel：stop/send/reassign 入口齐全且受门控；send 只定位成员 task_id', () => {
    expect(TEAM_PANEL).toContain('data-wb17-team-actions')
    expect(TEAM_PANEL).toContain('data-wb17-team-stop')
    expect(TEAM_PANEL).toContain('data-wb17-team-send')
    expect(TEAM_PANEL).toContain('data-wb17-team-reassign')
    expect(TEAM_PANEL).toContain('v-if="row_active(row)"')
    expect(TEAM_PANEL).toContain('v-if="row_reassignable(row)"')
    expect(TEAM_PANEL).toContain('is_team_member_active(row as TeamMemberRow)')
    expect(TEAM_PANEL).toContain('can_reassign_member(row as TeamMemberRow)')
    expect(TEAM_PANEL).toContain('submitTaskInput(member.task_id')
    expect(TEAM_PANEL).toContain("member.status === 'waiting_input'")
    expect(TEAM_PANEL).toContain('postSteer(member.task_id')
    expect(TEAM_PANEL).not.toContain('submitTaskInput(props.parent_task_id')
  })

  it('改派为显式弹窗：确认勾选前禁用提交；成功后 emit refresh；不自动启动', () => {
    expect(TEAM_PANEL).toContain('data-wb17-reassign-dialog')
    expect(TEAM_PANEL).toContain('data-wb17-reassign-confirm')
    expect(TEAM_PANEL).toContain(':disabled="!reassign_confirmed"')
    expect(TEAM_PANEL).toContain("emit('refresh')")
    expect(TEAM_PANEL).toContain('不自动启动')
    expect(TEAM_PANEL).toContain('旧 run 保留')
    expect(TEAM_PANEL).not.toContain('setInterval')
    expect(TEAM_PANEL).not.toContain('new WebSocket')
    expect(TEAM_PANEL).not.toContain("from '@/ws/client'")
    expect(TEAM_PANEL).not.toContain('chain_of_thought')
    expect(TEAM_PANEL).not.toContain('reasoning_content')
    expect(TEAM_PANEL).not.toContain('v-html')
  })

  it('stop 走既有 agent-run stop（只停该成员），不新增父级联/新端点', () => {
    expect(TEAM_PANEL).toContain('stopAgentRun(member.agent_run_id)')
    expect(TEAM_PANEL).not.toContain('/tasks/${props.parent_task_id}/stop')
    expect(TEAM_PANEL).not.toContain('stopTask(')
  })

  it('MultiAgentPanel 传入 Agent 列表并监听 refresh（复用既有 load_structure）', () => {
    expect(PANEL).toContain(':agents="agent_store.agents"')
    expect(PANEL).toContain('@refresh="load_structure"')
    expect(PANEL).not.toContain('new WebSocket')
    expect(PANEL).not.toContain("from '@/ws/client'")
  })
})