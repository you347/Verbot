/**
 * 本文件用途：学习适应指标 HTTP 封装（LA-15）。
 * 依据契约：contracts/openapi/java-api.yaml（learning/metrics、learning/metrics/trends）
 * 说明：仅聚合计数/比率，不含记忆正文；owner-scoped，用户侧 JWT。
 */
import { http } from './request'

export interface LearningMetricsData {
  window: string
  since: string
  generated_at: string
  total_tasks: number
  completed_tasks: number
  completion_rate: number
  rework_rate: number
  intervention_rate: number
  fake_completion_count: number
  memory_feedback_count: number
  memory_recall_useful_rate: number
  memory_contradiction_rate: number
  skill_draft_total: number
  skill_draft_approved: number
  skill_draft_adoption_rate: number
  total_tokens: number
  reflection_tokens: number
  reflection_cost_ratio: number
}

export interface LearningTrendPoint {
  date: string
  total_tasks: number
  completed_tasks: number
  completion_rate: number
  rework_rate: number
  intervention_rate: number
  feedback_total: number
  memory_recall_useful_rate: number
  memory_contradiction_rate: number
}

export interface LearningTrendsData {
  days: number
  since: string
  generated_at: string
  degraded: boolean
  degrade_reason: string | null
  degraded_at: string | null
  points: LearningTrendPoint[]
}

/** 学习适应窗口聚合指标（window 形如 7d/30d，最大 90 天） */
export function fetchLearningMetrics(window = '7d'): Promise<LearningMetricsData> {
  return http.get<LearningMetricsData>('/api/v1/learning/metrics', { window })
}

/** 长期趋势 + 当前自动降级状态（days 1..90，缺省 30） */
export function fetchLearningTrends(days = 30): Promise<LearningTrendsData> {
  return http.get<LearningTrendsData>('/api/v1/learning/metrics/trends', { days })
}
