/**
 * 本文件用途：文件上传接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（十七、文件上传接口 /api/v1/files/upload，tag: files）。
 * 主要责任：把用户在选择器里选中的文件以 multipart/form-data（字段名 file）上传，
 *          返回服务端绝对路径，供创建任务时以 Attachment{type:'file', path} 引用。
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