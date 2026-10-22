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
 * 产出文件列表项（契约 `java-api.yaml` outputList 响应 records 项）。
 *
 * 2026-10-14 联调核对：契约已补齐列表项字段（含 `file_path` / `tags` / `is_deleted`），
 * 与后端 `OutputListItem` DTO、本类型三方一致（实测 `GET /api/v1/outputs` 返回 200，字段全部命中）。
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
  file_size?: number | null
  /** 自定义标签（DB `outputs.tags`，JSON 数组） */
  tags?: string[] | null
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

/** 产出文件文本内容（GET /api/v1/outputs/{id}/content） */
export interface OutputContentData {
  id: number
  file_name: string
  file_type: string
  /** 文本内容；超过后端上限时为前 512 KB */
  content: string
  /** 文件实际字节数 */
  size_bytes: number
  /** 是否因超出上限被截断 */
  truncated: boolean
  /**
   * 内容来源：
   * - `snapshot`：登记产出时的快照（历史版本的真实内容）
   * - `live`：磁盘上的当前内容（该产出没有快照，读到的是文件现在的样子）
   */
  source: 'snapshot' | 'live'
}

/**
 * 读取产出文件的文本内容（预览与版本对比用）。
 *
 * <p>后端只接受文本类扩展名，二进制类型会返回 40001 —— 调用方应改走下载。</p>
 */
export function getOutputContent(output_id: number): Promise<OutputContentData> {
  return http.get<OutputContentData>(`/api/v1/outputs/${output_id}/content`)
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
 * Agent 私有记忆项（契约 `java-api.yaml` memoryListAgentPrivate 响应 records 项）。
 *
 * 2026-10-14 联调核对：契约已给出明细字段（`id / agent_id / category / content / source /
 * expiry_type / created_at`），与后端 `AgentPrivateMemoryItem` DTO 一致；
 * 实测 `GET /api/v1/agents/1/memories?page=1&size=50` 返回 200。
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

/** 全局搜索：命中产出项（契约 `SearchData.outputs` 项） */
export interface SearchOutputItem {
  id: number
  file_name: string
  file_type: string
  created_at: string
}

/** 全局搜索：命中任务项（契约 `SearchData.tasks` 项） */
export interface SearchTaskItem {
  id: number
  title: string
  status: string
  created_at: string
}

/** 全局搜索：命中历史对话项（契约 `SearchData.conversations` 项） */
export interface SearchConversationItem {
  id: number
  /** user / assistant / system / tool */
  role: string
  content: string
  created_at: string
}

/** 全局搜索：命中 Skill 项（契约 `SearchData.skills` 项） */
export interface SearchSkillItem {
  id: number
  skill_code: string
  name: string
  description: string
}

/** 四类结果项的联合类型（供统一渲染） */
export type SearchItem =
  | SearchOutputItem
  | SearchTaskItem
  | SearchConversationItem
  | SearchSkillItem

/**
 * 全局搜索结果（契约 `java-api.yaml#SearchData`）。
 *
 * 2026-10-14 联调核对：契约已为四类结果项给出明确字段，后端 `SearchData` DTO 与之逐字段一致
 * （实测 `GET /api/v1/search?q=file&type=all` 返回 200）。
 */
export interface SearchData {
  outputs: SearchOutputItem[]
  tasks: SearchTaskItem[]
  conversations: SearchConversationItem[]
  skills: SearchSkillItem[]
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