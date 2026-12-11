/**
 * 本文件用途：MCP 服务器管理 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（tag: mcp，2026-12-11）
 * 主要责任：预设模板、服务器增删改查、启停、连接测试。
 * 说明：凭据（env/headers）只入站；响应只回掩码，明文永不回显。
 */
import { http } from './request'

/** 预设模板的环境变量字段 */
export interface McpPresetEnvField {
  key: string
  label: string
  required: boolean
  /** 敏感字段（前端用密码框） */
  secret: boolean
}

/** 内置 MCP 预设模板 */
export interface McpPreset {
  key: string
  name: string
  description: string
  transport: 'stdio' | 'http'
  command: string | null
  args: string[]
  env_fields: McpPresetEnvField[]
  url: string | null
}

/** MCP 服务器（凭据只回掩码） */
export interface McpServerItem {
  id: number
  name: string
  preset_key: string | null
  transport: 'stdio' | 'http'
  command: string | null
  args: string[] | null
  url: string | null
  /** 环境变量（值只回掩码，如 GITEE_TOKEN=****abcd） */
  env: Record<string, string>
  /** HTTP 头（值只回掩码） */
  headers: Record<string, string>
  allowed_tools: string[] | null
  enabled: boolean
  last_status: 'ok' | 'error' | null
  last_error: string | null
  created_at: string
  updated_at: string
}

/** 创建 MCP 服务器请求体 */
export interface McpServerCreateRequest {
  name: string
  preset_key?: string | null
  transport: 'stdio' | 'http'
  command?: string | null
  args?: string[]
  url?: string | null
  env?: Record<string, string>
  headers?: Record<string, string>
  allowed_tools?: string[]
  enabled?: boolean
}

/** 更新 MCP 服务器请求体（env/headers 省略=不修改；对象内空值=保留旧值） */
export type McpServerUpdateRequest = Partial<McpServerCreateRequest>

/** 连接测试结果 */
export interface McpTestResult {
  ok: boolean
  tools: string[]
  error: string | null
}

/** 内置预设模板（gitee / qqmail） */
export function listMcpPresets(): Promise<McpPreset[]> {
  return http.get<McpPreset[]>('/api/v1/mcp/presets')
}

/** 服务器列表 */
export function listMcpServers(include_inactive = true): Promise<McpServerItem[]> {
  return http.get<McpServerItem[]>('/api/v1/mcp/servers', { include_inactive })
}

/** 添加服务器 */
export function createMcpServer(payload: McpServerCreateRequest): Promise<McpServerItem> {
  return http.post<McpServerItem>('/api/v1/mcp/servers', payload)
}

/** 更新服务器（含启停） */
export function updateMcpServer(
  server_id: number,
  payload: McpServerUpdateRequest
): Promise<McpServerItem> {
  return http.patch<McpServerItem>(`/api/v1/mcp/servers/${server_id}`, payload)
}

/** 删除服务器（软删并解绑所有 Agent） */
export function deleteMcpServer(server_id: number): Promise<null> {
  return http.delete<null>(`/api/v1/mcp/servers/${server_id}`)
}

/** 测试连接并拉取工具目录 */
export function testMcpServer(server_id: number): Promise<McpTestResult> {
  return http.post<McpTestResult>(`/api/v1/mcp/servers/${server_id}/test`)
}
