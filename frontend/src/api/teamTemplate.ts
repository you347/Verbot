/**
 * 本文件用途：团队模板 HTTP 接口封装（WB-19 Stage C3，additive）。
 * 依据契约：contracts/openapi/java-api.yaml#teamTemplates（WB-19，只增不改）：
 *   - POST   /api/v1/team-templates            从已确认团队任务保存（服务端读 work_reports 快照）
 *   - GET    /api/v1/team-templates            分页列表
 *   - GET    /api/v1/team-templates/{id}       详情（含 plan 供预览）
 *   - PUT    /api/v1/team-templates/{id}       改 name/description/plan
 *   - DELETE /api/v1/team-templates/{id}       软删
 *   - POST   /api/v1/team-templates/{id}/use   use_count+1 / last_used_at（仅统计）
 *
 * 边界（卡 §1/§3）：
 *   - owner-only；不新增自动执行端点——从模板加载只把 plan 填入团队方案预览，
 *     创建成员仍走既有 `POST /tasks/{task_id}/team-plan/confirm`；
 *   - 不做模板市场/分享/跨租户；plan 字段沿用 `api/task.ts` 的 `team_plan_v1` 类型。
 */
import { http, type PageQuery, type PageResult, type RequestOptions } from './request'
import type { TeamPlanV1 } from './task'

/** 模板列表项（不含 plan；来源任务/使用次数/最近使用时间用于列表展示） */
export interface TeamTemplateItem {
  id: number
  name: string
  description: string | null
  brief: string | null
  source_task_id: number | null
  use_count: number
  last_used_at: string | null
  created_at: string | null
  updated_at: string | null
}

/** 模板详情（plan 为已校验的 team_plan_v1，可编辑后走既有确认） */
export interface TeamTemplateDetail extends TeamTemplateItem {
  plan: TeamPlanV1
}

/** `POST /api/v1/team-templates` 请求体：不提交 plan（服务端读快照） */
export interface TeamTemplateCreateRequest {
  task_id: number
  name: string
  description?: string | null
}

/** `PUT /api/v1/team-templates/{id}` 请求体：三者至少提供一个 */
export interface TeamTemplateUpdateRequest {
  name?: string | null
  description?: string | null
  plan?: TeamPlanV1 | null
}

/** `POST /api/v1/team-templates/{id}/use` 响应 data */
export interface TeamTemplateUseData {
  id: number
  use_count: number
  last_used_at: string | null
}

/** `DELETE /api/v1/team-templates/{id}` 响应 data（软删） */
export interface TeamTemplateDeleteData {
  id: number
  deleted: boolean
}

/**
 * 分页列出当前用户的团队模板（owner-only）。
 *
 * 默认 silent：模板列表是团队弹窗的辅助数据，失败不应打断组建团队主流程。
 */
export function listTeamTemplates(
  query: PageQuery = {},
  options: RequestOptions = { silent: true }
): Promise<PageResult<TeamTemplateItem>> {
  return http.get<PageResult<TeamTemplateItem>>('/api/v1/team-templates', { ...query }, options)
}

/**
 * 从已确认团队任务保存模板（WB-19）。
 *
 * 只传 task_id/name/description；plan 由 Java 读取该任务 work_reports 快照，
 * 未确认（400 team_plan_missing）/越权或不存在（404）由调用方提示。
 */
export function createTeamTemplate(
  payload: TeamTemplateCreateRequest,
  options: RequestOptions = { silent: true }
): Promise<TeamTemplateDetail> {
  return http.post<TeamTemplateDetail>('/api/v1/team-templates', payload, options)
}

/** 读取模板详情（含 plan，供预览/预填；owner-only，越权/软删 404） */
export function getTeamTemplate(
  template_id: number,
  options: RequestOptions = { silent: true }
): Promise<TeamTemplateDetail> {
  return http.get<TeamTemplateDetail>(`/api/v1/team-templates/${template_id}`, undefined, options)
}

/** 改 name/description/plan（plan 仍校验 team_plan_v1 形态） */
export function updateTeamTemplate(
  template_id: number,
  payload: TeamTemplateUpdateRequest,
  options: RequestOptions = { silent: true }
): Promise<TeamTemplateDetail> {
  return http.put<TeamTemplateDetail>(`/api/v1/team-templates/${template_id}`, payload, options)
}

/** 软删模板（owner-only；不做物理删除） */
export function deleteTeamTemplate(
  template_id: number,
  options: RequestOptions = { silent: true }
): Promise<TeamTemplateDeleteData> {
  return http.delete<TeamTemplateDeleteData>(`/api/v1/team-templates/${template_id}`, undefined, options)
}

/**
 * 标记模板被使用（use_count+1 / last_used_at）。
 *
 * 仅统计；不触发团队创建/执行——创建成员仍由用户确认后走 confirmTeamPlan。
 */
export function markTeamTemplateUsed(
  template_id: number,
  options: RequestOptions = { silent: true }
): Promise<TeamTemplateUseData> {
  return http.post<TeamTemplateUseData>(`/api/v1/team-templates/${template_id}/use`, undefined, options)
}