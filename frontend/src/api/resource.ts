/**
 * 本文件用途：产出管理 / 记忆管理 / 全局搜索的 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（第九节 output / 第十一节 memory / 第十四节 search）
 * 主要责任：产出文件列表与软删除、四象限记忆读写（全局长期记忆用户可写，Agent 私有记忆只读+软删）、全局聚合搜索。
 * 边界提醒（scaffold_spec 第 1 节铁律）：Agent 私有记忆的「写入」归 Python，前端只做读取与软删除。
 */
import { http, type PageQuery, type PageResult } from './request'

/* -------------------------------------------------------------------------- */
/* 产出（output）                                                             */
/* -------------------------------------------------------------------------- */

/**
 * 产出文件列表项。
 * TODO(联调核对)：java-api.yaml 对 `/api/v1/outputs` 响应 data 标注「列表项字段未定义」，
 * 此处字段按文档第九节的产出属性（来源 Agent / 类型 / 路径）推导，待契约补齐后回填。
 */
export interface OutputItem {
  id: number
  /** 来源 Agent ID */
  agent_id: number | null
  /** 关联任务 ID */
  task_id: number | null
  file_name: string
  /** pdf / word / excel / txt / md / csv / json / image */
  file_type: string
  file_path: string
  /** 字节数 */
  file_size?: number
  is_deleted: boolean
  created_at: string
}

/** GET /api/v1/outputs 查询参数 */
export interface OutputListQuery extends PageQuery {
  agent_id?: number
  file_type?: string
}

/**
 * PUT /api/v1/outputs/{output_id} 请求体。
 * 契约未给出明细；按 DB `outputs` 表可写列（file_name、tags）声明（tags 为 JSON 字符串数组）。
 */
export interface OutputUpdateRequest {
  file_name?: string
  /** 自定义标签数组（DB outputs.tags，JSON 数组） */
  tags?: string[]
}

/** 获取产出文件列表 */
export function listOutputs(query: OutputListQuery = {}): Promise<PageResult<OutputItem>> {
  return http.get<PageResult<OutputItem>>('/api/v1/outputs', { ...query })
}

/** 获取产出文件详情 */
export function getOutput(output_id: number): Promise<OutputItem> {
  return http.get<OutputItem>(`/api/v1/outputs/${output_id}`)
}

/** 更新产出文件信息 */
export function updateOutput(
  output_id: number,
  payload: OutputUpdateRequest
): Promise<null> {
  return http.put<null>(`/api/v1/outputs/${output_id}`, payload)
}

/** 删除产出文件（软删除） */
export function deleteOutput(output_id: number): Promise<null> {
  return http.delete<null>(`/api/v1/outputs/${output_id}`)
}

/* -------------------------------------------------------------------------- */
/* 记忆（memory）                                                             */
/* -------------------------------------------------------------------------- */

/** 记忆分类（全局长期记忆） */
export type MemoryCategory = 'preference' | 'personal_info' | 'habit' | 'special_memory'

/** 记忆来源：manual（用户手动）/ ai_extracted（AI 提取）/ ai_auto（Agent 私有记忆自动写入，DB 默认值） */
export type MemorySource = 'manual' | 'ai_extracted' | 'ai_auto' | string

/** 全局长期记忆项 */
export interface GlobalMemoryItem {
  id: number
  category: MemoryCategory | string
  content: string
  source: MemorySource
  created_at: string
}

/** 添加全局记忆请求体 */
export interface GlobalMemoryCreateRequest {
  category: MemoryCategory
  content: string
}

/** 修改全局记忆请求体（契约 PUT /memories/global/{memory_id}：content 必填） */
export interface GlobalMemoryUpdateRequest {
  content: string
}

/** GET /api/v1/memories/global 查询参数 */
export interface GlobalMemoryListQuery extends PageQuery {
  category?: string
}

/**
 * Agent 私有记忆项。
 * TODO(联调核对)：契约对 Agent 私有记忆列表项字段未给出明细，暂与全局记忆同构 + agent_id，待补。
 */
export interface AgentPrivateMemoryItem {
  id: number
  agent_id: number
  category?: string
  content: string
  source?: MemorySource
  /** 有效期类型（契约 java-api.yaml 私有记忆项 + schema.sql agent_memories.expiry_type） */
  expiry_type?: 'permanent' | 'temporary' | string
  created_at: string
}

/** 获取全局长期记忆列表 */
export function listGlobalMemories(
  query: GlobalMemoryListQuery = {}
): Promise<PageResult<GlobalMemoryItem>> {
  return http.get<PageResult<GlobalMemoryItem>>('/api/v1/memories/global', { ...query })
}

/** 用户手动添加全局记忆 */
export function createGlobalMemory(payload: GlobalMemoryCreateRequest): Promise<null> {
  return http.post<null>('/api/v1/memories/global', payload)
}

/** 修改全局记忆内容 */
export function updateGlobalMemory(
  id: number,
  payload: GlobalMemoryUpdateRequest
): Promise<null> {
  return http.put<null>(`/api/v1/memories/global/${id}`, payload)
}

/** 删除全局记忆（仅用户可删） */
export function deleteGlobalMemory(id: number): Promise<null> {
  return http.delete<null>(`/api/v1/memories/global/${id}`)
}

/** 获取指定 Agent 的私有记忆（只读） */
export function listAgentMemories(
  agent_id: number,
  query: PageQuery = {}
): Promise<PageResult<AgentPrivateMemoryItem>> {
  return http.get<PageResult<AgentPrivateMemoryItem>>(
    `/api/v1/agents/${agent_id}/memories`,
    { ...query }
  )
}

/** 软删除指定 Agent 的私有记忆（写入归 Python） */
export function deleteAgentMemory(agent_id: number, memory_id: number): Promise<null> {
  return http.delete<null>(`/api/v1/agents/${agent_id}/memories/${memory_id}`)
}

/* -------------------------------------------------------------------------- */
/* 全局搜索（search）                                                         */
/* -------------------------------------------------------------------------- */

/** 搜索范围：all 或单类 */
export type SearchScope = 'all' | 'outputs' | 'tasks' | 'conversations' | 'skills'

/**
 * 全局搜索结果。
 * TODO(联调核对)：契约对四类结果项字段标注「结构待确认」，此处保留为通用对象数组，待补齐后细化。
 */
export interface SearchData {
  outputs: Record<string, unknown>[]
  tasks: Record<string, unknown>[]
  conversations: Record<string, unknown>[]
  skills: Record<string, unknown>[]
}

/** GET /api/v1/search 查询参数 */
export interface SearchQuery extends PageQuery {
  /** 搜索关键词（必填） */
  q: string
  /** 搜索范围，默认 all */
  type?: SearchScope
}

/** 全局搜索（产出 / 进行中任务 / 历史对话 / Skill） */
export function searchGlobal(query: SearchQuery): Promise<SearchData> {
  return http.get<SearchData>('/api/v1/search', { ...query })
}