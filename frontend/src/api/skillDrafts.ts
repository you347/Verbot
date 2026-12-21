/**
 * 本文件用途：技能草案审核流 HTTP 封装（LA-3 / LA-12）。
 * 依据契约：contracts/openapi/java-api.yaml（skill-drafts，additive）
 * 说明：pending 草案由 Python Reflect 产出，人工批准后生成 skills + agent_skills；
 *       拒绝只改草案状态，不影响已启用技能。
 */
import { http } from './request'

export type SkillDraftStatus = 'pending' | 'approved' | 'rejected' | 'superseded'

export interface SkillDraftItem {
  id: number
  user_id: number
  agent_id: number
  name: string
  description: string
  trigger_text: string | null
  workflow: string
  constraints: string | null
  required_tools: string[]
  evidence_task_ids: number[]
  status: SkillDraftStatus | string
  approved_skill_id: number | null
  reviewed_by: number | null
  reviewed_at: string | null
  created_at: string
  updated_at: string
}

/** 草案列表（默认 pending；owner-only） */
export function listSkillDrafts(status: SkillDraftStatus | string = 'pending'): Promise<SkillDraftItem[]> {
  return http.get<SkillDraftItem[]>('/api/v1/skill-drafts', { status })
}

/** 采纳草案：生成 skills + agent_skills，返回更新后的草案 */
export function approveSkillDraft(id: number): Promise<SkillDraftItem> {
  return http.post<SkillDraftItem>(`/api/v1/skill-drafts/${id}/approve`)
}

/** 拒绝草案：不生成技能，返回更新后的草案 */
export function rejectSkillDraft(id: number): Promise<SkillDraftItem> {
  return http.post<SkillDraftItem>(`/api/v1/skill-drafts/${id}/reject`)
}
