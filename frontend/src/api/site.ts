/**
 * 本文件用途：站点发布接口（右栏「部署站点」标签）。
 * 依据契约：contracts/openapi/java-api.yaml（2026-12-10 additive：/api/v1/sites）
 * 说明：发布 = 登记「token → 任务工作区」的只读映射，不复制文件；url 可直接给 iframe。
 */
import { http } from './request'

export interface SiteItem {
  id: number
  task_id: number
  name: string
  entry_path: string
  /** 同源公开访问路径（/api/v1/public-sites/{token}/） */
  url: string
  status: 'active' | 'paused' | string
  created_at: string
}

export interface SiteCreateRequest {
  task_id: number
  name?: string
  entry_path?: string
}

/** 当前用户的站点（可按任务过滤） */
export function listSites(task_id?: number | null): Promise<SiteItem[]> {
  return http.get<SiteItem[]>('/api/v1/sites', {
    ...(task_id != null ? { task_id } : {})
  })
}

/** 发布当前任务工作区为只读站点 */
export function createSite(payload: SiteCreateRequest): Promise<SiteItem> {
  return http.post<SiteItem>('/api/v1/sites', payload)
}

/** 删除（软删除）站点 */
export function deleteSite(site_id: number): Promise<null> {
  return http.delete<null>(`/api/v1/sites/${site_id}`)
}

/** 站点绝对地址（iframe / window.open 都可用） */
export function site_absolute_url(site: SiteItem): string {
  if (/^https?:\/\//i.test(site.url)) return site.url
  return `${window.location.origin}${site.url.startsWith('/') ? '' : '/'}${site.url}`
}
