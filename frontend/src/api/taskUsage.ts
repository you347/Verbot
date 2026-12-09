/**
 * 本文件用途：单任务 LLM 用量（右栏「成本」块）只读查询 API client。
 * 依据契约：contracts/openapi/java-api.yaml#/api/v1/usage/tasks/{task_id}（owner-only，只读）。
 * 主要责任：
 *   1. 拉取单个任务的 llm_usage 真实合计（input/output/llm_calls/estimated_rows）；
 *   2. 透传 top 调用摘要（1..10，默认 3）与按模型聚合，字段一律 snake_case；
 *   3. 参数非法（task_id 非正整数 / top 越界）直接抛错，不发请求。
 * 真实性约束：
 *   - 所有数字直接来自 llm_usage SUM；cached_* 未上报时后端返回 null，前端不得写 0；
 *   - estimated_rows>0 表示有模型未返回 usage 的估算行，必须由组件展示；
 *   - 接口不提供上下文构成，前端不得伪造。
 */
import { http } from './request'

/* -------------------------------------------------------------------------- */
/* 类型（与 OpenAPI 一致，snake_case）                                          */
/* -------------------------------------------------------------------------- */

/** Top 调用摘要（按 input_tokens 倒序；不含 prompt / 工具参数正文） */
export interface TopCall {
  id: number
  model_name: string
  input_tokens: number
  output_tokens: number
  llm_calls: number
  /** 单次耗时；后端未记录时为 null（不显示） */
  duration_ms: number | null
  success: boolean
  /** 该行 token 是否为估算值 */
  is_estimated: boolean
  /** 缓存命中输入 token；未上报为 null（不写 0） */
  cached_input_tokens: number | null
  created_at: string
}

/** 按模型聚合 */
export interface ByModel {
  model_name: string
  input_tokens: number
  output_tokens: number
  llm_calls: number
  estimated_rows: number
}

/** GET /api/v1/usage/tasks/{task_id} 响应 data */
export interface TaskUsageData {
  task_id: number
  /** 任务预算；null = 未设预算（不限制），组件显示「未设预算」 */
  token_budget: number | null
  input_tokens: number
  output_tokens: number
  llm_calls: number
  /** 模型未返回 usage 的估算行数（前端必须可见） */
  estimated_rows: number
  /** round(input_tokens / llm_calls)；无调用时为 null */
  average_input_tokens: number | null
  /** 缓存命中输入 token；未上报为 null（不写 0） */
  cached_input_tokens: number | null
  /** 缓存写入 token；未上报为 null（不写 0） */
  cache_creation_input_tokens: number | null
  top_calls: TopCall[]
  by_model: ByModel[]
}

/* -------------------------------------------------------------------------- */
/* 契约常量                                                                    */
/* -------------------------------------------------------------------------- */

/** Top 调用默认条数（契约默认 3） */
export const TASK_USAGE_TOP_DEFAULT = 3
/** Top 调用硬上限（契约 maximum 10） */
export const TASK_USAGE_TOP_MAX = 10
/** 用量服务不可达的业务码（503 / 50001） */
export const TASK_USAGE_UNAVAILABLE_CODE = 50001
/** 任务不存在 / 不属于当前用户 / 已软删（404 / 40401） */
export const TASK_USAGE_NOT_FOUND_CODE = 40401

/* -------------------------------------------------------------------------- */
/* 参数校验（非法直接抛错，不发请求）                                          */
/* -------------------------------------------------------------------------- */

/** task_id 必须是正整数（契约 int64） */
export function is_valid_task_id(value: unknown): boolean {
  return typeof value === 'number' && Number.isInteger(value) && value > 0
}

/** top 必须是 1..10 的整数（缺省用默认值；越界抛错，不静默裁剪） */
function resolve_top(top: number | undefined): number {
  if (top == null) return TASK_USAGE_TOP_DEFAULT
  if (!Number.isInteger(top) || top < 1 || top > TASK_USAGE_TOP_MAX) {
    throw new Error(`top 必须是 1..${TASK_USAGE_TOP_MAX} 的整数`)
  }
  return top
}

/* -------------------------------------------------------------------------- */
/* 接口                                                                        */
/* -------------------------------------------------------------------------- */

/**
 * 读取单个任务的 LLM 用量（owner-only）。
 *
 * - 默认 silent：503/404/网络失败由「成本」块内联展示原因 + 重试，不弹全局错误；
 * - task_id / top 非法时直接抛错，不发请求。
 */
export async function getTaskUsage(
  taskId: number,
  top: number = TASK_USAGE_TOP_DEFAULT
): Promise<TaskUsageData> {
  if (!is_valid_task_id(taskId)) throw new Error('非法任务 ID')
  const resolved_top = resolve_top(top)
  return http.get<TaskUsageData>(
    `/api/v1/usage/tasks/${taskId}`,
    { top: resolved_top },
    { silent: true }
  )
}