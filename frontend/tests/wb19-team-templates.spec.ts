/**
 * 本文件用途：WB-19 Stage C3 团队模板前端门禁（readFileSync + regex，不 import .vue）。
 * 依据：WB-19 卡 §3/§4/§5 —— 个人模板保存/加载复用既有团队确认链路；
 *       VITE_TEAM_ENABLED 门控沿用；加载模板不确认、不执行；列表显示来源任务/使用次数/最近使用。
 * 说明：本文件是静态门禁 + 类型门禁，不是浏览器/真后端 E2E；真 E2E 由主控执行。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type {
  TeamTemplateCreateRequest,
  TeamTemplateDeleteData,
  TeamTemplateDetail,
  TeamTemplateItem,
  TeamTemplateUpdateRequest,
  TeamTemplateUseData
} from '@/api/teamTemplate'
import type { TeamPlanMember, TeamPlanV1 } from '@/api/task'

const DRAWER = readFileSync(
  new URL('../src/components/workbench/TaskDrawer.vue', import.meta.url),
  'utf8'
)

const API = readFileSync(new URL('../src/api/teamTemplate.ts', import.meta.url), 'utf8')

/** 截取两个锚点之间的源码，便于断言「某个函数体内调了什么」。 */
function between(start: string, end: string): string {
  const from = DRAWER.indexOf(start)
  const to = DRAWER.indexOf(end, from)
  expect(from).toBeGreaterThan(-1)
  expect(to).toBeGreaterThan(from)
  return DRAWER.slice(from, to)
}

const save_body = between(
  'async function handle_team_save_template()',
  'async function handle_team_load_template('
)
const load_body = between('async function handle_team_load_template(', 'function on_keydown(')
const open_body = between('function open_team_plan()', 'async function handle_team_propose()')

describe('WB-19 api/teamTemplate.ts · 模板端点（additive，owner-only）', () => {
  it('六个端点与类型齐全；POST 保存不提交 plan', () => {
    expect(API).toContain('export interface TeamTemplateItem')
    expect(API).toContain('export interface TeamTemplateDetail')
    expect(API).toContain('export interface TeamTemplateCreateRequest')
    expect(API).toContain('export interface TeamTemplateUpdateRequest')
    expect(API).toContain('export interface TeamTemplateUseData')
    expect(API).toContain('export interface TeamTemplateDeleteData')
    expect(API).toContain('export function listTeamTemplates(')
    expect(API).toContain('export function createTeamTemplate(')
    expect(API).toContain('export function getTeamTemplate(')
    expect(API).toContain('export function updateTeamTemplate(')
    expect(API).toContain('export function deleteTeamTemplate(')
    expect(API).toContain('export function markTeamTemplateUsed(')
    expect(API).toContain("'/api/v1/team-templates'")
    expect(API).toContain('`/api/v1/team-templates/${template_id}`')
    expect(API).toContain('`/api/v1/team-templates/${template_id}/use`')
    // 保存请求只有 task_id/name/description；plan 由 Java 从 work_reports 快照复制
    const create_block = API.slice(
      API.indexOf('export interface TeamTemplateCreateRequest'),
      API.indexOf('export interface TeamTemplateUpdateRequest')
    )
    expect(create_block).not.toContain('plan')
  })

  it('类型契约：列表字段含来源任务/use_count/last_used_at；详情含 plan', () => {
    const item: TeamTemplateItem = {
      id: 1,
      name: '调研模板',
      description: '两成员',
      brief: '目标',
      source_task_id: 7,
      use_count: 2,
      last_used_at: '2026-11-24T12:00:00',
      created_at: '2026-11-24T10:00:00',
      updated_at: '2026-11-24T11:00:00'
    }
    const member: TeamPlanMember = {
      key: 'm1',
      role: '研究者',
      agent_id: 5,
      description: '调研',
      depends_on: [],
      budget: 1000,
      isolation: 'shared'
    }
    const plan: TeamPlanV1 = { version: 'team_plan_v1', brief: '目标', members: [member] }
    const detail: TeamTemplateDetail = { ...item, plan }
    const create: TeamTemplateCreateRequest = { task_id: 7, name: '模板', description: null }
    const update: TeamTemplateUpdateRequest = { name: '新名字', plan }
    const used: TeamTemplateUseData = { id: 1, use_count: 3, last_used_at: null }
    const deleted: TeamTemplateDeleteData = { id: 1, deleted: true }
    expect(detail.plan.version).toBe('team_plan_v1')
    expect(item.source_task_id).toBe(7)
    expect(create.task_id).toBe(7)
    expect(update.plan?.members[0].key).toBe('m1')
    expect(used.use_count).toBe(3)
    expect(deleted.deleted).toBe(true)
  })
})

describe('WB-19 TaskDrawer · 保存为模板（确认成功后）', () => {
  it('沿用 VITE_TEAM_ENABLED 门控；打开弹窗拉取个人模板', () => {
    expect(DRAWER).toContain('VITE_TEAM_ENABLED')
    expect(DRAWER).toContain("const team_enabled = team_flag === 'true'")
    expect(open_body).toContain('void load_team_templates()')
    expect(open_body).not.toContain('confirmTeamPlan')
  })

  it('只有确认后才出现保存区；保存请求只传 task_id/name/description', () => {
    expect(DRAWER).toContain('data-wb19-team-save')
    expect(DRAWER).toContain('data-wb19-team-save-submit')
    expect(DRAWER).toMatch(/v-if="team_confirmed && team_confirmed\.length"[\s\S]{0,400}data-wb19-team-save/)
    expect(save_body).toContain('await createTeamTemplate({')
    expect(save_body).toContain('task_id: task.id')
    expect(save_body).toContain('name,')
    expect(save_body).toContain('description: team_template_description.value.trim() || null')
    expect(save_body).not.toContain('plan:')
    expect(save_body).not.toMatch(/confirmTeamPlan\(/)
    expect(save_body).not.toMatch(/startTeamRun\(/)
  })
})

describe('WB-19 TaskDrawer · 从模板加载只预填预览', () => {
  it('加载调详情 + use 计数，填入 brief/成员/预算/依赖；不确认/不执行', () => {
    expect(DRAWER).toContain('data-wb19-team-load')
    expect(load_body).toContain('await getTeamTemplate(template_id)')
    expect(load_body).toContain('team_rows_from_plan(result.plan)')
    expect(load_body).toContain('team_rows.value = rows')
    expect(load_body).toContain('team_brief.value = String(result.plan.brief')
    expect(load_body).toContain('markTeamTemplateUsed(template_id)')
    expect(load_body).not.toContain('confirmTeamPlan')
    expect(load_body).not.toContain('startTeamRun')
    expect(load_body).not.toContain('proposeTeamPlan')
  })

  it('模板列表显示来源任务/使用次数/最近使用', () => {
    expect(DRAWER).toContain('data-wb19-team-template')
    expect(DRAWER).toContain('tpl.source_task_id')
    expect(DRAWER).toContain('tpl.use_count')
    expect(DRAWER).toContain('tpl.last_used_at')
    expect(DRAWER).toContain('从模板加载')
  })

  it('确认链路仍是唯一 confirm 调用点（模板不新增自动执行）', () => {
    expect(DRAWER.match(/confirmTeamPlan\(/g)?.length).toBe(1)
    expect(DRAWER.match(/startTeamRun\(/g)?.length).toBe(1)
    expect(DRAWER).not.toContain('teamTemplates/execute')
  })
})