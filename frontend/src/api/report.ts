/**
 * 本文件用途：工作简报（work_reports）读取接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（report 段，用户侧 GET /api/v1/reports）
 * 主要责任：分页列出结构化工作报告；报告由 Python 在任务终态时回调落库。
 */
import { http, type PageQuery, type PageResult } from './request'

/** 交付物条目（Python 侧只登记 file_write 成功的文件，不推断） */
export interface ReportDeliverable {
  type?: string
  name?: string
  path?: string
  size_bytes?: number | null
  source_tool?: string
}

/** 证据条目：一次真实工具调用 */
export interface ReportEvidence {
  tool?: string
  ok?: boolean
  elapsed_ms?: number | null
  args?: Record<string, unknown> | null
  result?: string
}

/** 工作简报（GET /api/v1/reports 的 records 项） */
export interface WorkReportItem {
  id: number
  workspace_id: number | null
  agent_id: number
  task_id: number | null
  /** done / partial / failed 等 */
  status: string
  summary: string
  deliverables: ReportDeliverable[] | null
  /** 关键结论：当前版本留空（宁缺勿造），结构预留给后续抽取 */
  conclusions: Record<string, unknown>[] | null
  evidence: ReportEvidence[] | null
  open_issues: Record<string, unknown>[] | null
  blockers: string | null
  follow_ups: string | null
  info_updated_at: string | null
  created_at: string
  updated_at: string
}

export interface ReportListQuery extends PageQuery {
  task_id?: number
  agent_id?: number
  status?: string
}

/** GET /api/v1/reports */
export function listReports(query: ReportListQuery = {}): Promise<PageResult<WorkReportItem>> {
  return http.get<PageResult<WorkReportItem>>('/api/v1/reports', { ...query })
}
