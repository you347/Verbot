/**
 * 本文件用途：规格文档（Spec）接口封装。
 * 依据契约：/api/v1/specs（2026-12-13 新增，Java 全局 Jackson SNAKE_CASE）。
 *
 * 规格文档是「需求 / 设计 / 任务」三段式文档，可在右栏创建、编辑，
 * 再一键把结构化内容填进输入条创建任务。所有内容来自后端，不在前端造数据。
 */
import { http } from './request'

export interface SpecDocument {
  id: number
  title: string
  requirement: string | null
  design: string | null
  tasks: string | null
  created_at: string
  updated_at: string
}

export interface SpecPayload {
  title: string
  requirement?: string | null
  design?: string | null
  tasks?: string | null
}

/** 当前用户的规格文档列表（按 updated_at 倒序，由后端保证） */
export function listSpecs(): Promise<SpecDocument[]> {
  return http.get<SpecDocument[]>('/api/v1/specs')
}

export function createSpec(payload: SpecPayload): Promise<SpecDocument> {
  return http.post<SpecDocument>('/api/v1/specs', payload)
}

export function updateSpec(id: number, payload: Partial<SpecPayload>): Promise<SpecDocument> {
  return http.put<SpecDocument>(`/api/v1/specs/${id}`, payload)
}

export function deleteSpec(id: number): Promise<void> {
  return http.delete<void>(`/api/v1/specs/${id}`)
}
