/**
 * 本文件用途：WB-19 Stage C3 团队模板前端门禁（类型门禁 + API 端点门禁）。
 * 依据：WB-19 卡 §3/§4/§5 —— 个人模板保存/加载复用既有团队确认链路；
 *       加载模板不确认、不执行；列表显示来源任务/使用次数/最近使用。
 * 说明：模板 UI 入口原在任务详情抽屉内；抽屉整体下线后本文件只保留 API/类型契约门禁。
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

const API = readFileSync(new URL('../src/api/teamTemplate.ts', import.meta.url), 'utf8')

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
