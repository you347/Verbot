/**
 * 本文件用途：Agent 管理与 Skill（只读）的 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（第五节 agent / 第六节 skill）
 * 主要责任：Agent CRUD、启停、回收站、实时状态全量拉取（Redis 快照），以及内置 Skill 只读查询。
 * 说明：`GET /api/v1/agents/status` 是 WebSocket 重连后的「全量恢复」数据源
 *       （contracts/ws/events.md 第 6 节，Java 直连 Redis，不经过 Python）。
 */
import { http, type PageQuery, type PageResult } from './request'

/* -------------------------------------------------------------------------- */
/* 类型定义                                                                   */
/* -------------------------------------------------------------------------- */

/** Agent 实时/持久状态枚举（events.md 5.1 与 java-api.yaml AgentListItem.status 一致） */
export type AgentStatus = 'idle' | 'running' | 'waiting_input' | 'error' | 'done'

/** Agent 绑定的原子工具 */
export interface AgentToolRef {
  id: number
  tool_code: string
  name: string
  risk_level?: string | null
}

/** Agent 绑定的工作流技能 */
export interface AgentSkillRef {
  id: number
  skill_code: string
  name: string
}

/** Agent 列表项（文档 5.1） */
export interface AgentListItem {
  id: number
  name: string
  role_description: string
  status: AgentStatus | string
  last_run_at: string | null
  is_deleted: boolean
  memory_enabled: boolean
  /** Agent 级上下文预算（null=默认） */
  max_context_tokens?: number | null
  /** BotAvatar 体型（null=按 id/name 稳定派生） */
  avatar_type?: string | null
  /** BotAvatar 身体颜色（null=用体型自带色） */
  avatar_color?: string | null
  created_at: string
}

/** 回收站 Agent 列表项（含回收站清除倒计时） */
export interface TrashAgentItem extends AgentListItem {
  /** 回收站自动清除时间（NOW()+2 天） */
  expire_at: string
}

/** Agent 完整配置（文档 5.2） */
export interface AgentDetail {
  id: number
  name: string
  role_description: string
  system_prompt: string
  api_key_id: number
  api_key_alias: string
  /** 绑定的模型 ID（2026-12-10 多模型切换；null=旧口径，沿用 api_key/model_name） */
  model_id?: number | null
  model_name: string
  max_turns: number
  /** Agent 级上下文上限（null=模型最大窗口） */
  max_context_tokens?: number | null
  /** Agent 级思考档位覆盖（null=跟随模型默认） */
  thinking_level?: string | null
  /** BotAvatar 体型（null=按 id/name 稳定派生） */
  avatar_type?: string | null
  /** BotAvatar 身体颜色（null=用体型自带色） */
  avatar_color?: string | null
  memory_enabled: boolean
  temperature: number
  workspace_path: string
  status: AgentStatus | string
  last_run_at: string | null
  is_deleted: boolean
  expire_at: string | null
  tools: AgentToolRef[]
  skills: AgentSkillRef[]
  /** 允许使用的 MCP 服务器 ID 列表（2026-12-11） */
  mcp_server_ids?: number[] | null
  task_count: number
  created_at: string
  /** 能力契约：输入/输出 JSON Schema（M1 新增） */
  capability_contract?: Record<string, unknown> | null
  /** 能力标签（M1 新增） */
  capability_tags?: string[] | null
  /** 可提供的信息类型（M1 新增） */
  info_types?: string[] | null
  /** 通信权限（M1 新增） */
  comm_permissions?: Record<string, unknown> | null
}

/** 创建 Agent 请求体（name/role_description/system_prompt/api_key_id 必填） */
export interface AgentCreateRequest {
  name: string
  role_description: string
  system_prompt: string
  api_key_id: number
  /** 绑定的模型 ID（优先于 model_name；后端会同步 api_key_id/model_name） */
  model_id?: number | null
  model_name?: string
  max_turns?: number
  /** Agent 级上下文上限（0=清除，null=不设） */
  max_context_tokens?: number | null
  /** Agent 级思考档位覆盖（空字符串=清除并跟随模型默认） */
  thinking_level?: string | null
  /** BotAvatar 体型（空字符串=清除） */
  avatar_type?: string | null
  /** BotAvatar 身体颜色（空字符串=清除） */
  avatar_color?: string | null
  memory_enabled?: boolean
  temperature?: number
  workspace_path?: string
  /** 原子工具 ID；空/缺省时后端默认绑定全部启用工具 */
  tool_ids?: number[]
  /** 工作流技能 ID */
  skill_ids?: number[]
  /** 允许使用的 MCP 服务器 ID（仅更新生效；null=不更新） */
  mcp_server_ids?: number[]
  /** 能力契约：输入/输出 JSON Schema（M1；后端已支持，创建/更新可选） */
  capability_contract?: Record<string, unknown>
  /** 能力标签（M1） */
  capability_tags?: string[]
  /** 可提供的信息类型（M1，用于候选筛选） */
  info_types?: string[]
  /** 通信权限策略（M1） */
  comm_permissions?: Record<string, unknown>
}

/** 更新 Agent 请求体（全部可选，部分更新；Agent 运行中需重启生效） */
export type AgentUpdateRequest = Partial<AgentCreateRequest>

/* -------------------------------------------------------------------------- */
/* 自然语言生成 Agent 定义草稿（M1-B，仅草稿不落库）                          */
/* -------------------------------------------------------------------------- */

/** 草稿输入/输出 JSON Schema（契约 AgentDraftIOSchema） */
export interface AgentDraftIOSchema {
  input: Record<string, unknown> | null
  output: Record<string, unknown> | null
}

/** 结构化 Agent 定义草稿（契约 AgentDraftDefinition） */
export interface AgentDraftDefinition {
  name: string
  duty: string
  capabilities: string[]
  boundaries: string[]
  tools: string[]
  memory_scope: string
  comm_permissions: Record<string, unknown>
  io_schema: AgentDraftIOSchema
  done_conditions: string[]
  error_policy: string
}

/** POST /api/v1/agents/draft 请求体 */
export interface AgentDraftRequest {
  /** 自然语言描述（中/英文），描述期望的 Agent 职能与边界 */
  description: string
  /** 描述语言（可选，用于提示词与输出本地化） */
  language?: 'zh' | 'en'
}

/** POST /api/v1/agents/draft 响应 data */
export interface AgentDraftData {
  draft: AgentDraftDefinition
  /** 是否走了兜底（LLM 失败/Python 不可用时为 true，不阻塞创建） */
  fallback: boolean
}

/** 删除 Agent 响应 data */
export interface AgentDeleteData {
  expire_at: string
}

/** GET /api/v1/agents 查询参数 */
export interface AgentListQuery extends PageQuery {
  status?: string
  /** 是否包含回收站 Agent，默认 false */
  include_deleted?: boolean
}

/** Agent 实时状态项（数据源为 Redis，亦为 WebSocket agent_status 的 HTTP 快照） */
export interface AgentRealtimeStatus {
  agent_id: number
  name: string
  status: AgentStatus | string
  /** 当前任务 ID，无则为 null */
  task_id: number | null
  /** 任务进度百分比 0-100 */
  progress: number
  message: string
}

/** GET /api/v1/agents/status 响应 data */
export interface AgentStatusData {
  agents: AgentRealtimeStatus[]
}

/** 原子工具列表项（只读） */
export interface ToolListItem {
  id: number
  tool_code: string
  name: string
  description: string
  risk_level: 'low' | 'medium' | 'high' | string
  phase: string
  is_active: boolean
}

/** 原子工具详情 */
export interface ToolDetail extends ToolListItem {
  parameters: Record<string, string>
}

/** 工作流技能列表项（只读） */
export interface SkillListItem {
  id: number
  skill_code: string
  name: string
  description: string
  trigger_text?: string | null
  phase: string
  is_active: boolean
}

/** 工作流技能详情 */
export interface SkillDetail extends SkillListItem {
  workflow?: string | null
  constraints?: string | null
  required_tools?: string[] | null
}

/* -------------------------------------------------------------------------- */
/* Agent 接口                                                                 */
/* -------------------------------------------------------------------------- */

/** 获取当前用户 Agent 列表（默认不含回收站） */
export function listAgents(query: AgentListQuery = {}): Promise<PageResult<AgentListItem>> {
  return http.get<PageResult<AgentListItem>>('/api/v1/agents', { ...query })
}

/** 获取 Agent 完整配置 */
export function getAgent(agent_id: number): Promise<AgentDetail> {
  return http.get<AgentDetail>(`/api/v1/agents/${agent_id}`)
}

/** 创建 Agent（后端返回 AgentDetail，契约 agents create 段） */
export function createAgent(payload: AgentCreateRequest): Promise<AgentDetail> {
  return http.post<AgentDetail>('/api/v1/agents', payload)
}

/**
 * 自然语言生成 Agent 定义草稿（M1-B，{@code POST /api/v1/agents/draft}）。
 * 仅返回草稿、不落库；前端预览/编辑后再调用 {@link createAgent} 保存。
 * LLM 失败时返回兜底草稿（fallback=true），不阻塞创建。
 */
export function draftAgent(payload: AgentDraftRequest): Promise<AgentDraftData> {
  return http.post<AgentDraftData>('/api/v1/agents/draft', payload)
}

/** 更新 Agent 配置（部分更新，后端返回 AgentDetail） */
export function updateAgent(
  agent_id: number,
  payload: AgentUpdateRequest
): Promise<AgentDetail> {
  return http.put<AgentDetail>(`/api/v1/agents/${agent_id}`, payload)
}

/** 删除 Agent（软删除，进入回收站宽限期 2 天） */
export function deleteAgent(agent_id: number): Promise<AgentDeleteData> {
  return http.delete<AgentDeleteData>(`/api/v1/agents/${agent_id}`)
}

/** 回收站 Agent 摘要（契约 java-api.yaml agentRestore 响应 data：id/name/status/is_deleted/expire_at） */
export interface AgentRestoreData {
  id: number
  name: string
  status: string
  is_deleted: boolean
  expire_at: string | null
}

export function restoreAgent(agent_id: number): Promise<AgentRestoreData> {
  return http.put<AgentRestoreData>(`/api/v1/agents/${agent_id}/restore`)
}

/** 获取回收站 Agent 列表 */
export function listTrashAgents(
  query: PageQuery = {}
): Promise<PageResult<TrashAgentItem>> {
  return http.get<PageResult<TrashAgentItem>>('/api/v1/agents/trash', { ...query })
}

/** 启动 Agent */
export function startAgent(agent_id: number): Promise<null> {
  return http.post<null>(`/api/v1/agents/${agent_id}/start`)
}

/** 停止 Agent */
export function stopAgent(agent_id: number): Promise<null> {
  return http.post<null>(`/api/v1/agents/${agent_id}/stop`)
}

/**
 * 拉取全部 Agent 实时状态（全量恢复）。
 * 用途：WebSocket 断线重连成功后调用，避免断线期间状态遗漏（events.md 第 6 节）。
 */
export function getAgentsStatus(): Promise<AgentStatusData> {
  return http.get<AgentStatusData>('/api/v1/agents/status')
}

/* -------------------------------------------------------------------------- */
/* Tool / Skill 接口（只读）                                                  */
/* -------------------------------------------------------------------------- */

/** 获取原子工具列表 */
export function listTools(): Promise<ToolListItem[]> {
  return http.get<ToolListItem[]>('/api/v1/tools')
}

/** 获取工具详情 */
export function getTool(tool_id: number): Promise<ToolDetail> {
  return http.get<ToolDetail>(`/api/v1/tools/${tool_id}`)
}

/** 获取工作流技能列表 */
export function listSkills(): Promise<SkillListItem[]> {
  return http.get<SkillListItem[]>('/api/v1/skills')
}

/**
 * 上传技能（插件市场 → 技能）：`POST /api/v1/skills`（multipart，字段名 file）。
 * 支持 `.md` / `.skill` 文本或含根级 SKILL.md 的 `.zip`。
 */
export function uploadSkill(file: File): Promise<SkillDetail> {
  const form = new FormData()
  form.append('file', file)
  return http.post<SkillDetail>('/api/v1/skills', form)
}

/** 删除技能（同时解绑所有 Agent） */
export function deleteSkill(skill_id: number): Promise<null> {
  return http.delete<null>(`/api/v1/skills/${skill_id}`)
}

/** 获取 Skill 详情（含参数说明） */
export function getSkill(skill_id: number): Promise<SkillDetail> {
  return http.get<SkillDetail>(`/api/v1/skills/${skill_id}`)
}