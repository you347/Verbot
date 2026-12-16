/**
 * 本文件用途：WB-14 Stage C1 团队方案前端门禁（类型门禁 + API 端点门禁）。
 * 依据：WB-14 卡 §2/§5 —— 提议零副作用，只有「确认组建」才调 confirmTeamPlan（一次事务建成员）。
 * 说明：团队方案 UI 入口原在任务详情抽屉内；抽屉整体下线后本文件只保留 API/类型契约门禁。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type {
  TeamPlanConfirmData,
  TeamPlanConfirmRequest,
  TeamPlanMember,
  TeamPlanProposeData,
  TeamPlanProposeRequest,
  TeamPlanV1
} from '@/api/task'

const API = readFileSync(new URL('../src/api/task.ts', import.meta.url), 'utf8')

describe('WB-14 api/task.ts · 团队方案端点', () => {
  it('新增类型与调用：POST /team-plan、/team-plan/confirm，默认 silent + 40s 超时', () => {
    expect(API).toContain('export interface TeamPlanMember')
    expect(API).toContain('export interface TeamPlanV1')
    expect(API).toContain('export interface TeamPlanProposeData')
    expect(API).toContain('export interface TeamPlanConfirmData')
    expect(API).toContain('export function proposeTeamPlan(')
    expect(API).toContain('export function confirmTeamPlan(')
    expect(API).toContain('`/api/v1/tasks/${task_id}/team-plan`')
    expect(API).toContain('`/api/v1/tasks/${task_id}/team-plan/confirm`')
    expect(API).toContain('TEAM_PLAN_TIMEOUT_MS = 40000')
    expect(API).toMatch(/options: RequestOptions = \{ silent: true \}/)
  })

  it('类型契约：卡 §2 冻结成员键全部可选写入，确认响应含 task_id/agent_run_id', () => {
    const member: TeamPlanMember = {
      key: 'm1',
      role: '研究者',
      agent_id: 7,
      description: '调研竞品',
      depends_on: [],
      budget: 12000,
      tool_allowlist: ['web_search'],
      permission_mode: 'read_only',
      isolation: 'shared',
      write_scope: { mode: 'files', paths: ['docs/'] },
      critical: true
    }
    const plan: TeamPlanV1 = { version: 'team_plan_v1', brief: '团队目标', members: [member] }
    const request: TeamPlanConfirmRequest = { team_plan: plan }
    const propose: TeamPlanProposeRequest = { instruction: '优先只读' }
    const proposeData: TeamPlanProposeData = { team_plan: plan, remaining_budget: 30000 }
    const confirm: TeamPlanConfirmData = {
      parent_task_id: 1,
      team_plan: plan,
      members: [
        {
          key: 'm1',
          role: '研究者',
          agent_id: 7,
          task_id: 11,
          agent_run_id: 'run-1',
          depends_on: [],
          budget: 12000,
          critical: true
        }
      ],
      replayed: false
    }
    expect(request.team_plan.members[0].key).toBe('m1')
    expect(propose.instruction).toBe('优先只读')
    expect(proposeData.remaining_budget).toBe(30000)
    expect(confirm.members[0].agent_run_id).toBe('run-1')
  })
})

describe('WB-15 api/task.ts · 团队执行端点', () => {
  it('提供 startTeamRun（POST /team-run，silent）', () => {
    expect(API).toContain('startTeamRun')
    expect(API).toContain('/api/v1/tasks/${task_id}/team-run')
    expect(API).toContain('TeamRunData')
  })
})
