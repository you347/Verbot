/**
 * 本文件用途：WB-14 Stage C1 团队方案前端门禁（readFileSync + regex，不 import .vue）。
 * 依据：WB-14 卡 §2/§5 —— 入口仅 `VITE_TEAM_ENABLED === 'true'` 显示；点击调提议
 *       （零副作用），预览可编辑（Agent/角色/描述/依赖/预算/工具/模式/隔离/critical），
 *       只有「确认组建」才调 confirmTeamPlan（一次事务建成员）。
 * 说明：本文件是静态门禁 + 类型门禁，不是浏览器/真后端 E2E；真 E2E 由主控执行。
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

const DRAWER = readFileSync(
  new URL('../src/components/workbench/TaskDrawer.vue', import.meta.url),
  'utf8'
)

const API = readFileSync(new URL('../src/api/task.ts', import.meta.url), 'utf8')

/** 截取两个锚点之间的源码，便于断言「某个函数体内调了什么」。 */
function between(start: string, end: string): string {
  const from = DRAWER.indexOf(start)
  const to = DRAWER.indexOf(end)
  expect(from).toBeGreaterThan(-1)
  expect(to).toBeGreaterThan(from)
  return DRAWER.slice(from, to)
}

const propose_body = between('async function handle_team_propose()', 'function team_dep_options(')
const confirm_body = between('async function handle_team_confirm()', 'function on_keydown(')
const open_body = between('function open_team_plan()', 'async function handle_team_propose()')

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

describe('WB-14 TaskDrawer · 入口仅 VITE_TEAM_ENABLED 显示', () => {
  it('team_enabled 严格等于字符串 true；入口按钮受 can_supervise && team_enabled 守卫', () => {
    expect(DRAWER).toContain('VITE_TEAM_ENABLED')
    expect(DRAWER).toContain("const team_enabled = team_flag === 'true'")
    expect(DRAWER).toContain('v-if="can_supervise && team_enabled"')
    expect(DRAWER).toContain('data-wb14-team-plan')
    // 保留既有手工/自动拆解入口（零回归）
    expect(DRAWER).toContain('>拆解执行</button>')
    expect(DRAWER).toContain('data-wb7a-decompose')
  })

  it('点击入口先提议（打开弹窗 + handle_team_propose），不直接确认', () => {
    expect(open_body).toContain('team_visible.value = true')
    expect(open_body).toContain('void handle_team_propose()')
    expect(open_body).not.toContain('confirmTeamPlan')
  })
})

describe('WB-14 TaskDrawer · 提议零副作用 + 预览可编辑', () => {
  it('提议只调 proposeTeamPlan 一次，不调 confirm/supervise/refresh_detail', () => {
    expect(propose_body.match(/proposeTeamPlan\(/g)?.length).toBe(1)
    expect(propose_body).toContain('await proposeTeamPlan(task.id')
    expect(propose_body).not.toContain('confirmTeamPlan')
    expect(propose_body).not.toContain('superviseTask')
    expect(propose_body).not.toContain('refresh_detail')
  })

  it('成功预填成员行并展示父剩余预算/错误；少于 2 成员明确报错', () => {
    expect(propose_body).toContain('team_remaining_budget.value = data.remaining_budget')
    expect(propose_body).toContain('team_rows.value = rows')
    expect(propose_body).toContain('不足 2 名成员')
    expect(propose_body).toContain('team_error.value = error_text(err)')
    expect(DRAWER).toContain('data-wb14-team-error')
    expect(DRAWER).toContain('data-wb14-team-regenerate')
  })

  it('成员行可编辑：Agent/角色/描述/预算/模式/隔离/工具/依赖/critical', () => {
    expect(DRAWER).toContain('v-model="row.agent_id"')
    expect(DRAWER).toContain('v-model="row.role"')
    expect(DRAWER).toContain('v-model="row.description"')
    expect(DRAWER).toContain('v-model="row.budget"')
    expect(DRAWER).toContain('v-model="row.permission_mode"')
    expect(DRAWER).toContain('v-model="row.isolation"')
    expect(DRAWER).toContain('v-model="row.tool_allowlist_text"')
    expect(DRAWER).toContain('v-model="row.depends_on"')
    expect(DRAWER).toContain('v-model="row.critical"')
    expect(DRAWER).toContain('team_dep_options(row)')
    expect(DRAWER).toContain('v-model="team_brief"')
  })
})

describe('WB-14 TaskDrawer · 确认才落地', () => {
  it('只有 handle_team_confirm 调 confirmTeamPlan；下发 team_plan_v1 + 编辑后的成员', () => {
    expect(DRAWER.match(/confirmTeamPlan\(/g)?.length).toBe(1)
    expect(confirm_body).toContain('await confirmTeamPlan(task.id')
    expect(confirm_body).toContain("version: 'team_plan_v1'")
    expect(confirm_body).toContain('members: team_payload_members()')
    expect(confirm_body).toContain('refresh_detail()')
    expect(confirm_body).not.toContain('proposeTeamPlan')
  })

  it('编辑后的成员映射完整（key/role/agent_id/description/depends_on/budget/tool_allowlist/permission_mode/isolation/write_scope/critical）', () => {
    expect(DRAWER).toContain('function team_payload_members()')
    for (const key of [
      'key: row.key',
      'role: row.role.trim()',
      'agent_id: row.agent_id as number',
      'description: row.description.trim()',
      'depends_on: row.depends_on',
      'budget: row.budget',
      'tool_allowlist: parse_tool_list(row.tool_allowlist_text)',
      'permission_mode: row.permission_mode || null',
      'isolation: row.isolation',
      'write_scope: row.write_scope',
      'critical: row.critical'
    ]) {
      expect(DRAWER).toContain(key)
    }
  })

  it('确认按钮带 loading/disabled 守卫，结果展示 task_id/agent_run_id 与重放提示', () => {
    expect(DRAWER).toContain('data-wb14-team-confirm')
    expect(DRAWER).toContain(':disabled="team_loading || team_rows.length < 2"')
    expect(DRAWER).toContain('data-wb14-team-result')
    expect(confirm_body).toContain('result.replayed')
    expect(confirm_body).toContain('result.members')
    expect(DRAWER).toContain('member.task_id')
    expect(DRAWER).toContain('member.agent_run_id')
  })

  it('手工/自动拆解与团队方案互不污染（确认体不调 supervise/decompose）', () => {
    expect(confirm_body).not.toContain('superviseTask')
    expect(confirm_body).not.toContain('decomposeTask')
    expect(DRAWER).toContain('data-wb7a-depends')
  })
})

describe('WB-15 团队执行入口（前端接线）', () => {
  it('api/task.ts 提供 startTeamRun（POST /team-run，silent）', () => {
    expect(API).toContain('startTeamRun')
    expect(API).toContain('/api/v1/tasks/${task_id}/team-run')
    expect(API).toContain('TeamRunData')
  })

  it('确认后显示「开始团队执行」并带 loading/disabled 守卫', () => {
    const start_body = between('async function handle_team_start()', 'function on_keydown(')
    expect(start_body).toContain('startTeamRun(task.id)')
    expect(start_body).toContain('team_confirmed')
    expect(DRAWER).toContain('data-wb15-team-start')
    expect(DRAWER).toContain('v-if="team_confirmed && team_confirmed.length"')
    expect(DRAWER).toContain(':disabled="team_running || team_submitting"')
    expect(DRAWER).toContain('data-wb15-team-run-state')
  })
})