/**
 * 本文件用途：项目（Project）HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（tag: project，2026-12-11）
 * 主要责任：项目列表 / 创建 / 改名置顶归档 / 软删除。
 * 说明：项目 = 本地文件夹工作区；会话通过 sessions.project_id 挂在项目下。
 */
import { http } from './request'

/** 项目列表项（`GET /api/v1/projects` 的 data 项） */
export interface ProjectItem {
  id: number
  name: string
  /** 项目工作区（容器路径）；未归档项目为空串 */
  workspace_path: string
  pinned: boolean
  archived: boolean
  /** 「未归档」系统项目：不可删除、不可新建任务 */
  is_inbox: boolean
  session_count: number
  last_message_at: string | null
  created_at: string
  updated_at: string
}

/** `POST /api/v1/projects` 请求体 */
export interface ProjectCreateRequest {
  name: string
  workspace_path: string
}

/** `PATCH /api/v1/projects/{id}` 请求体：至少传一个字段 */
export interface ProjectUpdateRequest {
  name?: string
  pinned?: boolean
  archived?: boolean
}

/** 项目列表（默认不含归档项目） */
export function listProjects(include_archived = false): Promise<ProjectItem[]> {
  return http.get<ProjectItem[]>('/api/v1/projects', { include_archived })
}

/** 创建项目（工作区必须是允许根下已存在的目录） */
export function createProject(payload: ProjectCreateRequest): Promise<ProjectItem> {
  return http.post<ProjectItem>('/api/v1/projects', payload)
}

/** 改名 / 置顶 / 归档 */
export function updateProject(
  project_id: number,
  payload: ProjectUpdateRequest
): Promise<ProjectItem> {
  return http.patch<ProjectItem>(`/api/v1/projects/${project_id}`, payload)
}

/** 软删除项目（其下会话移入未归档） */
export function deleteProject(project_id: number): Promise<null> {
  return http.delete<null>(`/api/v1/projects/${project_id}`)
}
