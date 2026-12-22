/**
 * 本文件用途：多模型管理（models）的 HTTP 接口封装。
 * 依据契约：contracts/openapi/java-api.yaml 第四节 /api/v1/models（2026-12-10 追加）
 * 说明：模型与 API Key 解耦（一把 Key 可挂多个模型），模型可独立启停；
 *       同一 (api_key_id, model_name) 唯一，建后不可改 Key 与模型名。
 */
import { http } from './request'

/** 用户添加的模型（GET /api/v1/models 列表项） */
export interface ModelItem {
  id: number
  api_key_id: number
  provider: string
  model_name: string
  display_name: string
  base_url: string | null
  /** 模型最大上下文窗口（token） */
  context_window: number
  supports_vision: boolean
  enable_thinking: boolean
  /** 思考参数形态：none / enable_thinking / reasoning_effort / thinking_budget */
  thinking_mode: 'none' | 'enable_thinking' | 'reasoning_effort' | 'thinking_budget'
  /** 支持的思考档位（空=不支持调档） */
  thinking_levels: ThinkingLevel[]
  /** 「极高」档思考 token 预算上限 */
  thinking_budget_max: number | null
  is_active: boolean
  sort_order: number
  created_at: string
}

/** 思考档位（与后端/模型能力一致） */
export type ThinkingLevel = 'off' | 'low' | 'medium' | 'high' | 'xhigh'

/** 思考档位中文名 */
export const THINKING_LEVEL_LABELS: Record<ThinkingLevel, string> = {
  off: '关',
  low: '低',
  medium: '中',
  high: '高',
  xhigh: '极高'
}

/** POST /api/v1/models 请求体 */
export interface ModelCreateRequest {
  api_key_id: number
  model_name: string
  display_name: string
  base_url?: string
  context_window?: number
  supports_vision?: boolean
  enable_thinking?: boolean
  thinking_mode?: ModelItem['thinking_mode']
  thinking_levels?: ThinkingLevel[]
  thinking_budget_max?: number | null
  is_active?: boolean
  sort_order?: number
}

/** PUT /api/v1/models/{id} 请求体（不支持改 api_key_id / model_name） */
export type ModelUpdateRequest = Partial<
  Omit<ModelCreateRequest, 'api_key_id' | 'model_name'>
>

/** 获取当前用户的模型列表（include_inactive=true 供设置页查看停用项） */
export function listModels(include_inactive = false): Promise<ModelItem[]> {
  return http.get<ModelItem[]>('/api/v1/models', { include_inactive })
}

/** 添加模型 */
export function createModel(payload: ModelCreateRequest): Promise<ModelItem> {
  return http.post<ModelItem>('/api/v1/models', payload)
}

/** 更新模型（展示名 / base_url / 能力开关 / 启停 / 排序） */
export function updateModel(id: number, payload: ModelUpdateRequest): Promise<ModelItem> {
  return http.put<ModelItem>(`/api/v1/models/${id}`, payload)
}

/** 删除模型（被 Agent 引用时后端拒绝，40301） */
export function deleteModel(id: number): Promise<null> {
  return http.delete<null>(`/api/v1/models/${id}`)
}

/** 模型连接测试结果（POST /api/v1/models/{id}/test；不含密钥/拓扑） */
export interface ModelTestResult {
  ok: boolean
  reason_code:
    | 'ok'
    | 'not_configured'
    | 'invalid_key'
    | 'model_not_found'
    | 'rate_limited'
    | 'upstream_error'
    | 'unreachable'
    | 'http_error'
    | string
  message: string
  latency_ms: number
}

/** 测试模型连接（最小 chat/completions 调用；由后端执行，不暴露密钥） */
export function testModelConnection(id: number): Promise<ModelTestResult> {
  return http.post<ModelTestResult>(`/api/v1/models/${id}/test`, {})
}
