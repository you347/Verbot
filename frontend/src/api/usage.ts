/**
 * 本文件用途：用量统计读取接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（usage 段，GET /api/v1/usage/summary）
 * 主要责任：拉取窗口内的 token 合计、按 Agent / 按模型 / 按天分布。
 */
import { http } from './request'

export interface UsageTotal {
  input_tokens: number
  output_tokens: number
  llm_calls: number
  /** 其中有多少行是「模型未返回 usage」的估算行 —— 必须让用户看见 */
  estimated_rows: number
}

export interface UsageByAgent {
  agent_id: number | null
  agent_name: string
  input_tokens: number
  output_tokens: number
  llm_calls: number
}

export interface UsageByModel {
  model_name: string
  input_tokens: number
  output_tokens: number
  llm_calls: number
}

export interface UsageByDay {
  date: string
  input_tokens: number
  output_tokens: number
  llm_calls: number
}

export interface UsageSummary {
  days: number
  total: UsageTotal
  by_agent: UsageByAgent[]
  by_model: UsageByModel[]
  by_day: UsageByDay[]
}

/** GET /api/v1/usage/summary */
export function getUsageSummary(days = 7, agent_id?: number): Promise<UsageSummary> {
  return http.get<UsageSummary>('/api/v1/usage/summary', {
    days,
    ...(agent_id ? { agent_id } : {})
  })
}
