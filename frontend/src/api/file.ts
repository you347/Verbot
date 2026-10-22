/**
 * 本文件用途：文件上传 + 目录浏览接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（十七、文件上传接口 /api/v1/files/*，tag: files）。
 * 主要责任：
 *   1. 把用户在选择器里选中的文件以 multipart/form-data（字段名 file）上传，
 *      返回服务端绝对路径，供创建任务时以 Attachment{type:'file', path} 引用；
 *   2. 浏览服务端本地目录（仅子目录），供「工作区路径选择器」逐级点选——
 *      浏览器 showDirectoryPicker() 拿不到绝对路径，故改由后端列目录。
 */
import { request } from './request'

/** 上传结果 data（契约 java-api.yaml#FileUploadData） */
export interface FileUploadData {
  file_id: number
  file_name: string
  file_path: string
  file_size: number
  mime_type?: string | null
}

/**
 * 上传单个附件文件。
 *
 * <p>不显式设置 Content-Type：浏览器/axios 会为 FormData 自动带上含 boundary 的
 * multipart/form-data 头（服务端字段名固定为 file）。</p>
 */
export function uploadFile(file: File): Promise<FileUploadData> {
  const form = new FormData()
  form.append('file', file)
  return request<FileUploadData>({
    url: '/api/v1/files/upload',
    method: 'POST',
    data: form,
    timeout: 60000
  })
}

/* -------------------------------------------------------------------------- */
/* 目录浏览（工作区路径选择器）                                                */
/* -------------------------------------------------------------------------- */

/** 目录项（契约 java-api.yaml#FileBrowseEntry） */
export interface FileBrowseEntry {
  name: string
  path: string
  /** 是否为盘符根（Windows 盘符列表场景为 true） */
  is_drive?: boolean
}

/** 目录浏览结果（契约 java-api.yaml#FileBrowseData） */
export interface FileBrowseData {
  /** 当前目录绝对路径；根列表场景为空串 */
  current_path: string
  /**
   * 上一级目录；已到根或当前为根列表时为 null。
   * 注意：后端全局 `default-property-inclusion: non_null`，**值为 null 时该字段可能缺省**，
   * 故声明为可选，判断时用 `if (parent_path)` 即可同时兼容 null / undefined。
   */
  parent_path?: string | null
  entries: FileBrowseEntry[]
  /** 是否因超出单层上限（500）被截断 */
  truncated?: boolean
}

/**
 * 浏览服务端本地目录（仅返回子目录）。
 *
 * @param path 目录绝对路径；省略或空串则返回根列表（Windows 盘符 / Unix `/`）
 */
export function browseDirectory(path?: string): Promise<FileBrowseData> {
  const query = path ? `?path=${encodeURIComponent(path)}` : ''
  return request<FileBrowseData>({
    url: `/api/v1/files/browse${query}`,
    method: 'GET'
  })
}