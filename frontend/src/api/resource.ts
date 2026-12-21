/**
 * 本文件用途：产出管理 / 记忆管理 / 全局搜索的 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（第九节 output / 第十一节 memory / 第十四节 search）
 * 主要责任：产出文件列表与软删除、四象限记忆读写（全局长期记忆用户可写，Agent 私有记忆只读+软删）、全局聚合搜索。
 * 边界提醒（scaffold_spec 第 1 节铁律）：Agent 私有记忆的「写入」归 Python，前端只做读取与软删除。
 */
import {
  ApiError,
  http,
  type PageQuery,
  type PageResult,
  type RequestOptions
} from './request'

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
  /**
   * 来源运行 ID（D1-2 lineage：`outputs.run_id`）。
   * 旧行/无 lineage 时为 null，页面显示「—」，不伪造。
   */
  run_id?: string | null
  /** 产生该产物的步骤序号（D1-2 lineage，与 task_steps 同口径；旧行 null） */
  step_order?: number | null
  /** 产生该产物的工具（D1-2 lineage：file_write / office_docx_write / office_xlsx_write；旧行 null） */
  source_tool?: string | null
  /** 自定义标签（DB `outputs.tags`，JSON 数组） */
  tags?: string[] | null
  is_deleted: boolean
  created_at: string
}

/**
 * 产出文件详情（GET /api/v1/outputs/{output_id} 响应 data；契约 outputGetDetail）。
 * 与列表项同源但详情不返回 `is_deleted`，其余字段在其上补详情独有列（均 additive）。
 */
export interface OutputDetail extends Omit<OutputItem, 'is_deleted'> {
  user_id: number
  cloud_url?: string | null
  is_cloud_synced?: boolean | null
  updated_at?: string
}

/**
 * 运行短码（D1-2 lineage）：run_id 为空 → 「—」；否则取前 8 字符便于表格展示。
 * 纯函数，Outputs 页与 vitest 共用同一口径。
 */
export function output_run_short(run_id: string | null | undefined): string {
  const value = (run_id ?? '').trim()
  return value ? value.slice(0, 8) : '—'
}

/** 步骤展示（D1-2 lineage）：step_order 为空 → 「—」；否则 `step N`。 */
export function output_step_label(step_order: number | null | undefined): string {
  return step_order == null ? '—' : `step ${step_order}`
}

/** 工具展示（D1-2 lineage）：source_tool 为空 → 「—」。 */
export function output_tool_label(source_tool: string | null | undefined): string {
  return (source_tool ?? '').trim() || '—'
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
export function getOutput(output_id: number): Promise<OutputDetail> {
  return http.get<OutputDetail>(`/api/v1/outputs/${output_id}`)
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
 * 读取产出文件的文本内容（预览、版本对比与文本类下载用）。
 *
 * <p>后端只接受文本类扩展名，二进制类型会返回 40001 —— 调用方应如实提示，不要伪造下载。</p>
 * <p>`options.silent` 用于下载动作自行展示可读错误，避免与全局 toast 重复。</p>
 */
export function getOutputContent(
  output_id: number,
  options: RequestOptions = {}
): Promise<OutputContentData> {
  return http.get<OutputContentData>(
    `/api/v1/outputs/${output_id}/content`,
    undefined,
    options
  )
}

/**
 * 下载产出文件原始二进制（GET /api/v1/outputs/{output_id}/download）。
 *
 * <p>返回后端原样字节流，前端按 `row.file_name` 落盘，不依赖响应头的 Content-Disposition（避免 CORS 暴露头问题）。</p>
 * <p>出错时后端返回 JSON 错误体，`request.ts` 已统一还原为可读 message；本方法 silent，由调用方决定提示文案。</p>
 */
export function downloadOutput(output_id: number): Promise<Blob> {
  return http.get<Blob>(`/api/v1/outputs/${output_id}/download`, undefined, {
    silent: true,
    responseType: 'blob'
  })
}

/**
 * 下载产出的原始二进制并做空内容校验（V2-B3：Dashboard / Outputs / 预览共用）。
 *
 * <p>复用既有 owner-only `GET /outputs/{id}/download`；空文件抛可读错误，绝不生成 0 字节假文件。</p>
 */
export async function download_blob(output: OutputItem): Promise<Blob> {
  const blob = await downloadOutput(output.id)
  if (!blob || !blob.size) {
    throw new Error('文件内容为空，已取消下载')
  }
  return blob
}

/**
 * 把 Blob 按给定文件名落盘（V2-B3 共用 helper）。
 *
 * <p>临时创建 `<a download>` → click → 移除 → revoke object URL；
 * 空 Blob 直接抛可读错误（与 `download_blob` 同口径，防止调用方绕过校验）。</p>
 */
export function save_blob(blob: Blob, file_name: string): void {
  if (!blob || !blob.size) {
    throw new Error('文件内容为空，已取消下载')
  }
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = (file_name || '').trim() || 'output'
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

/**
 * 下载失败的用户可读消息（V2-B3）。
 *
 * <p>优先透出后端/网络错误的可读 message；一旦 message 携带服务器绝对路径
 * （Windows 盘符 / file:// / 多段 POSIX 路径），降级为通用提示，避免向前端暴露路径。</p>
 */
export function download_error_message(error: unknown): string {
  const fallback = '下载失败，请稍后重试'
  const message = error instanceof Error ? (error.message || '').trim() : ''
  if (!message) return fallback
  const has_absolute_path = /(?:[A-Za-z]:[\\/]|file:\/\/|\/(?:[^\s/]+\/)+[^\s/]+)/.test(message)
  return has_absolute_path ? fallback : message
}

/* -------------------------------------------------------------------------- */
/* Office 预览（D1-3 additive）                                                */
/* -------------------------------------------------------------------------- */

/** Office 预览种类：docx / xlsx（对应后端 kind 字段）。 */
export type OutputPreviewKind = 'docx' | 'xlsx'

/** 后端本次预览生效的上限（前端只展示、不自行放宽）。 */
export interface OutputPreviewLimits {
  max_blocks: number
  max_table_rows: number
  max_table_cols: number
  max_sheets: number
  max_sheet_rows: number
  max_sheet_cols: number
  max_cell_chars: number
}

/**
 * docx 正文块：`type=paragraph` 用 text/style；`type=table` 用 rows。
 * 后端按正文顺序返回，前端按顺序渲染。
 */
export interface OutputDocxBlock {
  type: 'paragraph' | 'table'
  text?: string | null
  /** 段落样式名（如 Heading1；无样式为 null/缺省） */
  style?: string | null
  /** 表格单元格矩阵（已按行列上限截断） */
  rows?: string[][] | null
}

export interface OutputDocxPreview {
  blocks: OutputDocxBlock[]
  truncated: boolean
}

export interface OutputXlsxSheet {
  name: string
  /** 单元格矩阵；公式以 `=公式原文` 呈现，后端不求值 */
  rows: string[][]
  /** 该 sheet 是否因行/列/字符上限被截断 */
  truncated: boolean
}

export interface OutputXlsxPreview {
  sheets: OutputXlsxSheet[]
  /** sheet 数是否超限（只返回前 max_sheets 个） */
  truncated: boolean
}

/**
 * Office 结构化预览（GET /api/v1/outputs/{id}/preview）。
 *
 * <p>只覆盖 docx/xlsx；text/image/pdf 仍走既有 content/直链路径。
 * `source` 与 `from_snapshot` 同义：快照优先，无快照回退磁盘当前文件。</p>
 */
export interface OutputPreviewData {
  id: number
  file_name: string
  file_type: string
  kind: OutputPreviewKind
  source: 'snapshot' | 'live'
  from_snapshot: boolean
  size_bytes: number
  /** 任一部分超限即为 true */
  truncated: boolean
  limits: OutputPreviewLimits
  /** 仅 kind=docx 时存在 */
  docx?: OutputDocxPreview
  /** 仅 kind=xlsx 时存在 */
  xlsx?: OutputXlsxPreview
}

/**
 * 文件类型 → Office 预览种类。
 *
 * <p>兼容后端两套口径：DB `file_type` 的枚举值 word/excel（Python 回调写入），
 * 以及扩展名 docx/xlsx。其余类型返回 null（继续走既有预览路径）。</p>
 */
export function output_preview_kind(
  file_type: string | null | undefined
): OutputPreviewKind | null {
  const t = (file_type || '').toLowerCase()
  if (t === 'word' || t === 'docx') return 'docx'
  if (t === 'excel' || t === 'xlsx') return 'xlsx'
  return null
}

/** 内容来源展示：snapshot → 快照；live → 当前；其余「—」（不伪造）。 */
export function output_source_label(source: string | null | undefined): string {
  if (source === 'snapshot') return '快照'
  if (source === 'live') return '当前'
  return '—'
}

/** 读取 Office 产出的结构化预览（word/excel；owner-only）。 */
export function getOutputPreview(
  output_id: number,
  options: RequestOptions = {}
): Promise<OutputPreviewData> {
  return http.get<OutputPreviewData>(
    `/api/v1/outputs/${output_id}/preview`,
    undefined,
    options
  )
}

/* -------------------------------------------------------------------------- */
/* 记忆（memory）                                                             */
/* -------------------------------------------------------------------------- */

/** 记忆分类（全局长期记忆） */
export type MemoryCategory = 'preference' | 'personal_info' | 'habit' | 'special_memory'

/** 记忆来源：manual（用户手动）/ ai_extracted（AI 提取）/ ai_auto（Agent 私有记忆自动写入，DB 默认值） */
export type MemorySource = 'manual' | 'ai_extracted' | 'ai_auto' | string

/**
 * 审核状态（R-09 记忆治理）：pending=AI 抽取待审核 / approved=已通过 / rejected=已拒绝。
 * 旧后端/迁移前响应可能没有该字段，前端按 approved 兼容（不把历史数据藏起来）。
 */
export type MemoryReviewStatus = 'pending' | 'approved' | 'rejected' | string

/** 全局长期记忆项 */
export interface GlobalMemoryItem {
  id: number
  category: MemoryCategory | string
  content: string
  source: MemorySource
  /** 审核状态（R-09；缺省视为 approved，仅审核区消费 pending） */
  review_status?: MemoryReviewStatus
  /** LA-1 学习适应：效用分 [0,1]（旧后端缺省按 0.500） */
  utility_score?: number | null
  /** LA-1：被召回进入上下文的次数 */
  use_count?: number | null
  /** LA-1：是否已验证（确认 ≥2 且确认 > 反证） */
  verified?: boolean | null
  /** LA-1：可信度 low/medium/high */
  confidence?: 'low' | 'medium' | 'high' | string | null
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
  /** LA-1：效用分 [0,1]（缺省按 0.500） */
  utility_score?: number | null
  /** LA-1：被召回进入上下文的次数 */
  use_count?: number | null
  /** LA-1：是否已验证 */
  verified?: boolean | null
  /** LA-1：可信度 low/medium/high */
  confidence?: 'low' | 'medium' | 'high' | string | null
  created_at: string
}

/**
 * 语义检索命中项（P3 / T38，契约 java-api.yaml#MemorySemanticItem）。
 *
 * 内容与归属以 Java 本库为准；`distance` 为向量距离（越小越相近，可空）。
 */
export interface MemorySemanticItem {
  id: number
  agent_id: number | null
  category?: string
  content: string
  source?: MemorySource
  created_at: string
  distance?: number | null
}

/** GET /api/v1/memories/semantic-search 查询参数 */
export interface MemorySemanticSearchQuery {
  query: string
  scope: 'global' | 'agent'
  /** scope=agent 时必填 */
  agent_id?: number
  top_k?: number
}

/** 语义检索结果（P3 / T38） */
export interface MemorySemanticSearchData {
  query: string
  scope: 'global' | 'agent'
  items: MemorySemanticItem[]
}

/**
 * 语义检索记忆（ChromaDB + 百炼嵌入）。
 *
 * 失败时后端返回 50001；**不得**在前端降级成关键词过滤冒充语义结果。
 */
export function semanticSearchMemories(
  query: MemorySemanticSearchQuery
): Promise<MemorySemanticSearchData> {
  return http.get<MemorySemanticSearchData>('/api/v1/memories/semantic-search', {
    ...query
  })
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

/**
 * 获取待审核的全局长期记忆（R-09，契约 memoryListPendingGlobal）。
 * 只返回当前用户 review_status=pending 的行，按创建时间倒序；普通列表不会出现它们。
 */
export function listPendingGlobalMemories(
  query: PageQuery = {}
): Promise<PageResult<GlobalMemoryItem>> {
  return http.get<PageResult<GlobalMemoryItem>>('/api/v1/memories/global/pending', {
    ...query
  })
}

/** 审核通过一条待审核记忆（R-09；无请求体，返回更新后的 item；owner-only，越权 404） */
export function approveGlobalMemory(id: number): Promise<GlobalMemoryItem> {
  return http.post<GlobalMemoryItem>(`/api/v1/memories/global/${id}/approve`)
}

/** 审核拒绝一条待审核记忆（R-09；无请求体，返回更新后的 item；owner-only，越权 404） */
export function rejectGlobalMemory(id: number): Promise<GlobalMemoryItem> {
  return http.post<GlobalMemoryItem>(`/api/v1/memories/global/${id}/reject`)
}

/**
 * 是否应出现在普通共享列表：只认 approved。
 * 旧后端响应没有 review_status 时按 approved 兼容（R-09 迁移前历史行默认 approved）；
 * 显式 pending / rejected（或未来新增的其它状态）一律不在普通列表展示。
 */
export function is_approved_global_memory(item: GlobalMemoryItem): boolean {
  const status = String(item.review_status ?? '').trim().toLowerCase()
  return status === '' || status === 'approved'
}

/** 过滤出普通列表可见的共享记忆（防御后端回归把 pending 混进 /global） */
export function filter_approved_memories(items: GlobalMemoryItem[]): GlobalMemoryItem[] {
  return items.filter(is_approved_global_memory)
}

/**
 * 审核/加载失败 → 可读原因（页面错误态直接展示，不吞成空列表）。
 * 40401 统一按契约说「不存在或不属于当前用户」，不泄露他人记忆存在性。
 */
export function memory_review_error_text(error: unknown, action: string): string {
  if (error instanceof ApiError) {
    if (error.code === 40401 || error.code === 404) {
      return `${action}失败：记忆不存在或不属于当前用户（404）。`
    }
    if (error.code === 40001 || error.code === 400) {
      return `${action}失败（40001）：${error.message || '记忆当前状态不接受审核操作'}`
    }
    if (error.code === 40101 || error.code === 401) {
      return `${action}失败：登录已过期，请重新登录后重试（401）。`
    }
    if (error.code === 50001 || error.code === 500) {
      return `${action}失败（50001）：服务端暂时不可用，请稍后重试。`
    }
    return `${action}失败（${error.code}）：${error.message || '未知原因'}`
  }
  return `${action}失败：${error instanceof Error ? error.message : '未知错误'}`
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
/* 短期记忆（short-term，Redis）                                              */
/* -------------------------------------------------------------------------- */
/*
 * 契约段落：java-api.yaml「short-term」三条路径 / 五个 schema。
 * 两类短期记忆的存储结构不同，能力边界也不同（P3 落地设计 §4.1）：
 * - 共享短期：Redis Hash `session:global:{user_id}`，字段名即 entry_id ⇒ 可查、可追加、可删单条、可清空；
 * - 私有短期：Redis List `session:agent:{user_id}:{agent_id}:ws:*`，键含不可逆工作区摘要 ⇒ 只能按前缀扫描合并，
 *   没有稳定 id，因此**契约不给写接口、不给单条删除**，前端不得自行补。
 */

/**
 * 共享短期记忆项（契约 `GlobalShortTermItem`）。
 *
 * `entry_id` 即 Redis Hash 的字段名（`e{13位毫秒}{4位hex}`），是单条删除的唯一凭据。
 */
export interface GlobalShortTermItem {
  entry_id: string
  content: string
  /** `manual` = 用户显式追加；`auto_summary` = 任务收尾自动写入的摘要 */
  source: 'auto_summary' | 'manual' | string
  /** ISO 8601 时间（date-time） */
  at: string
}

/**
 * GET /api/v1/memories/global/short-term 的 data。
 *
 * `ttl_seconds` 沿用 Redis TTL 语义，必须区分展示：
 * `-1` = 键存在但未设置过期；`-2` = 键不存在（此时 `items` 为空数组）；`> 0` = 剩余秒数。
 */
export interface GlobalShortTermListData {
  items: GlobalShortTermItem[]
  total: number
  ttl_seconds: number
}

/** POST /api/v1/memories/global/short-term 的 data */
export interface GlobalShortTermCreateData {
  entry_id: string
  at: string
  /** 追加后的总条数 */
  total: number
}

/** DELETE /api/v1/memories/global/short-term/{entry_id} 的 data */
export interface GlobalShortTermDeleteData {
  entry_id: string
  /** false 表示该 entry_id 原本就不存在（不视为错误） */
  deleted: boolean
}

/** DELETE /api/v1/memories/global/short-term 的 data */
export interface GlobalShortTermClearData {
  /** 实际删除的字段数；键不存在时为 0 */
  deleted: number
}

/** 私有短期记忆项（契约 `AgentShortTermItem`） */
export interface AgentShortTermItem {
  role: 'user' | 'assistant' | 'system' | string
  content: string
  /** ISO 8601 时间（date-time） */
  at: string
  /** 工作区摘要，**不可逆**：只能作为分组标识，不能还原成路径展示 */
  workspace_digest?: string | null
}

/** GET /api/v1/agents/{agent_id}/memories/short-term 的 data（`ttl_seconds` 取多键最大值） */
export interface AgentShortTermListData {
  items: AgentShortTermItem[]
  total: number
  ttl_seconds: number
}

/** DELETE /api/v1/agents/{agent_id}/memories/short-term 的 data */
export interface AgentShortTermClearData {
  deleted_keys: number
  deleted_items: number
}

/** 读取共享短期记忆（第 2 象限）；`limit` 契约上限 20 */
export function listGlobalShortTerm(limit = 20): Promise<GlobalShortTermListData> {
  return http.get<GlobalShortTermListData>('/api/v1/memories/global/short-term', { limit })
}

/** 用户显式追加一条共享短期记忆（1-500 字） */
export function createGlobalShortTerm(content: string): Promise<GlobalShortTermCreateData> {
  return http.post<GlobalShortTermCreateData>('/api/v1/memories/global/short-term', { content })
}

/** 删除共享短期的单条记录 */
export function deleteGlobalShortTerm(entry_id: string): Promise<GlobalShortTermDeleteData> {
  return http.delete<GlobalShortTermDeleteData>(
    `/api/v1/memories/global/short-term/${encodeURIComponent(entry_id)}`
  )
}

/** 清空共享短期记忆（整个 Hash 删除） */
export function clearGlobalShortTerm(): Promise<GlobalShortTermClearData> {
  return http.delete<GlobalShortTermClearData>('/api/v1/memories/global/short-term')
}

/** 读取指定 Agent 的私有短期记忆（第 3 象限）；`limit` 契约上限 50 */
export function listAgentShortTerm(
  agent_id: number,
  limit = 20
): Promise<AgentShortTermListData> {
  return http.get<AgentShortTermListData>(`/api/v1/agents/${agent_id}/memories/short-term`, {
    limit
  })
}

/** 清空指定 Agent 的私有短期记忆（契约只有清空，没有单条删除） */
export function clearAgentShortTerm(agent_id: number): Promise<AgentShortTermClearData> {
  return http.delete<AgentShortTermClearData>(`/api/v1/agents/${agent_id}/memories/short-term`)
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