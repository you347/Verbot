/**
 * 本文件用途：工作区文件浏览 / 预览接口（右栏「文件」标签、「任务摘要」里的文件打开）。
 * 依据契约：contracts/openapi/java-api.yaml（2026-12-10 additive：/api/v1/files/workspace/*）
 * 主要责任：
 *   1. 以任务为归属（后端校验 tasks.user_id），列出工作区目录与文件；
 *   2. 读取文本内容、Office 结构化预览、原始字节（图片/PDF）；
 *   3. 换取 iframe 预览票据（HTML 相对资源可直接加载）。
 */
import { http } from './request'
import type { OutputPreviewData } from './resource'

/** 工作区文件项 */
export interface WorkspaceFileEntry {
  name: string
  /** 相对工作区根的正斜杠路径 */
  path: string
  is_dir: boolean
  size_bytes?: number | null
  modified_at?: string | null
}

export interface WorkspaceFileListData {
  path: string
  parent_path?: string | null
  entries: WorkspaceFileEntry[]
  truncated?: boolean
}

export interface WorkspaceFileContentData {
  path: string
  name: string
  size_bytes: number
  content: string
  truncated: boolean
  /** true = 二进制（不返回内容） */
  binary: boolean
}

/** 工作区 Office 预览（与产出预览同构，去掉 id/source 等产出专有字段） */
export interface WorkspaceFilePreviewData {
  file_name: string
  file_type: 'docx' | 'xlsx'
  kind: 'docx' | 'xlsx'
  size_bytes: number
  truncated: boolean
  limits: OutputPreviewData['limits']
  docx?: OutputPreviewData['docx']
  xlsx?: OutputPreviewData['xlsx']
}

export interface WorkspaceFileTicketData {
  token: string
  /** iframe 根路径（形如 /api/v1/public-workspace/{token}） */
  base_url: string
  expires_at: string
}

/** 列出工作区目录（path 为空 = 根） */
export function listWorkspaceFiles(
  task_id: number,
  path = ''
): Promise<WorkspaceFileListData> {
  return http.get<WorkspaceFileListData>('/api/v1/files/workspace/list', {
    task_id,
    ...(path ? { path } : {})
  })
}

/** 读取文本内容（512KB 上限；binary=true 时内容为空） */
export function getWorkspaceFileContent(
  task_id: number,
  path: string
): Promise<WorkspaceFileContentData> {
  return http.get<WorkspaceFileContentData>('/api/v1/files/workspace/content', {
    task_id,
    path
  })
}

/** docx/xlsx 结构化预览 */
export function getWorkspaceFilePreview(
  task_id: number,
  path: string
): Promise<WorkspaceFilePreviewData> {
  return http.get<WorkspaceFilePreviewData>('/api/v1/files/workspace/preview', {
    task_id,
    path
  })
}

/** 原始字节（图片/PDF/下载；调用方自行创建 object URL） */
export function downloadWorkspaceFile(
  task_id: number,
  path: string,
  download = false
): Promise<Blob> {
  return http.get<Blob>(
    '/api/v1/files/workspace/raw',
    { task_id, path, ...(download ? { download: '1' } : {}) },
    { silent: true, responseType: 'blob' }
  )
}

/** 换取预览票据（12 小时有效；只允许读取该任务工作区） */
export function getWorkspaceFileTicket(task_id: number): Promise<WorkspaceFileTicketData> {
  return http.get<WorkspaceFileTicketData>('/api/v1/files/workspace/ticket', { task_id })
}

/** 文件扩展名（小写、无点） */
export function file_extension(path: string): string {
  const name = path.split('/').pop() ?? path
  const dot = name.lastIndexOf('.')
  return dot < 0 || dot === name.length - 1 ? '' : name.slice(dot + 1).toLowerCase()
}

/** 文件基名 */
export function file_basename(path: string): string {
  return path.split('/').pop() ?? path
}

/** 是否为 HTML（iframe 渲染） */
export function is_html_file(path: string): boolean {
  return ['html', 'htm'].includes(file_extension(path))
}

/** 是否为图片 */
export function is_image_file(path: string): boolean {
  return ['png', 'jpg', 'jpeg', 'gif', 'webp', 'bmp', 'svg', 'ico'].includes(
    file_extension(path)
  )
}

/** 是否为 PDF */
export function is_pdf_file(path: string): boolean {
  return file_extension(path) === 'pdf'
}

/** 是否为 Office 结构化预览类型 */
export function office_kind_of(path: string): 'docx' | 'xlsx' | null {
  const ext = file_extension(path)
  if (ext === 'docx') return 'docx'
  if (ext === 'xlsx') return 'xlsx'
  return null
}

/** 由票据拼出某文件的 iframe/图片地址 */
export function workspace_preview_url(ticket: WorkspaceFileTicketData, path: string): string {
  const base = ticket.base_url.replace(/\/$/, '')
  const encoded = path
    .split('/')
    .filter(Boolean)
    .map((segment) => encodeURIComponent(segment))
    .join('/')
  return `${base}/${encoded}`
}
