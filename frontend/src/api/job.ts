/**
 * 本文件用途：Harness 后台 Job 公共 API 封装（H3B-F）。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml  /api/v1/jobs*、JobPublic / JobListData /
 *     JobOutputData / JobCancelData / JobState
 *   - doc/电子规划/ag/design/R-Batch3B-规划.md  B3B-1 / B3B-2 / B3B-3
 * 主要责任：
 *   1. 手写公共 DTO 类型（只含契约字段，不出现 worker_id / fencing_token /
 *      container_name / spool_ref / lease_expires_at 等内部字段）；
 *   2. 列表 / 详情 / 输出游标 / 取消 / 人工重试五个只读或受控写入口；
 *   3. 输出与详情轮询使用 silent，避免后台轮询失败反复弹全局错误提示。
 * 说明：Job 是独立于 Task 的实体；前端不把它塞进 TaskStore（B3B-1）。
 */
import { http } from './request'

/* -------------------------------------------------------------------------- */
/* 类型定义（逐字段对齐 java-api.yaml，公共 DTO 禁止内部字段）                   */
/* -------------------------------------------------------------------------- */

/** Job 状态词表（与 harness_jobs.state 一致） */
export type JobState =
  | 'queued'
  | 'running'
  | 'cancel_requested'
  | 'succeeded'
  | 'failed'
  | 'timed_out'
  | 'cancelled'
  | 'cancel_failed'
  | 'unknown'

/** 终态集合（终态不可回退；unknown 非终态但禁止自动重跑） */
export const TERMINAL_JOB_STATES: readonly JobState[] = [
  'succeeded',
  'failed',
  'timed_out',
  'cancelled',
  'cancel_failed'
] as const

/** 是否终态（未知/缺省按非终态处理，不伪造收口） */
export function isTerminalJobState(state: string | null | undefined): boolean {
  return (TERMINAL_JOB_STATES as readonly string[]).includes(String(state ?? ''))
}

/** 仅 failed/timed_out 可人工重试；未知及其它状态一律不展示重试入口 */
export function isRetryableJobState(state: string | null | undefined): boolean {
  return state === 'failed' || state === 'timed_out'
}

/** 输出流（stdout/stderr 各自独立字节游标） */
export type JobStream = 'stdout' | 'stderr'

/** 公共 Job 视图（列表项与详情共用；JobPublic） */
export interface JobPublic {
  job_id: string
  task_id: number
  /** 运行实例 ID（task_runs.run_id，可空） */
  run_id?: string | null
  /** 原 Job ID；非空表示人工重试创建的新 Job */
  retry_of_job_id?: string | null
  /** 人工重试层数；0=原始 Job */
  retry_depth?: number
  /** 执行 Agent ID（Java 从 tasks 行解析，可空） */
  agent_id?: number | null
  /** 工具编码（如 shell_exec / code_exec） */
  tool: string
  state: JobState
  /** 已领取次数（每次 claim +1） */
  attempt_no: number
  /** 本 Job 超时（秒） */
  timeout_seconds: number
  /** 进程退出码；未取到/非进程退出为 null */
  exit_code?: number | null
  /** 是否因超时收口 */
  timed_out: boolean
  /** 是否被取消收口 */
  cancelled: boolean
  /** 输出是否曾因配额截断 */
  truncated: boolean
  /** stdout 已落盘字节数（非正文） */
  stdout_bytes: number
  /** stderr 已落盘字节数（非正文） */
  stderr_bytes: number
  /** 失败分类码（脱敏） */
  error_code?: string | null
  /** 脱敏错误摘要（不含宿主路径/命令原文） */
  error_message?: string | null
  /** 进入 cancel_requested 的时间 */
  cancel_requested_at?: string | null
  created_at: string
  /** 首次进入 running 的时间 */
  started_at?: string | null
  /** 终态收口时间 */
  finished_at?: string | null
  /** 输出保留截止时间；过期后读取返回 410 */
  output_retention_until?: string | null
}

/** GET /api/v1/jobs 查询参数 */
export interface JobListQuery {
  /** 按任务 ID 过滤（只能查本人任务） */
  task_id?: number
  state?: JobState
  limit?: number
  /** 上一页 next_cursor 原样回传（opaque）；空=从头 */
  cursor?: string | null
}

/** GET /api/v1/jobs 响应 data */
export interface JobListData {
  jobs: JobPublic[]
  /** 下一页游标；null/缺省表示没有更多 */
  next_cursor?: string | null
}

/** GET /api/v1/jobs/{job_id}/output 查询参数 */
export interface JobOutputQuery {
  stream?: JobStream
  /** 字节偏移（上一页 next_cursor 原样回传） */
  cursor?: number
  /** 本次最多返回字节数（1..65536） */
  max_bytes?: number
}

/** GET /api/v1/jobs/{job_id}/output 响应 data（JobOutputData） */
export interface JobOutputData {
  job_id: string
  stream: JobStream
  /** 本次输出文本（可空串；按 UTF-8 字符边界截取） */
  chunk: string
  /** 下一页字节偏移 */
  next_cursor: number
  /** true 仅当 Job 终态且 next_cursor >= total_bytes */
  eof: boolean
  /** 该流是否曾因配额截断（不代表本 chunk 被截断） */
  truncated: boolean
  /** 该流当前总字节数 */
  total_bytes: number
}

/** POST /api/v1/jobs/{job_id}/cancel 响应 data（JobCancelData） */
export interface JobCancelData {
  job_id: string
  state: JobState
  /** 是否已确认取消（仅 state=cancelled 时为 true） */
  confirmed: boolean
}

/** POST /api/v1/jobs/{job_id}/retry 响应 data（JobRetryData） */
export interface JobRetryData {
  /** 新创建并排队执行的 Job；原 Job 保持不变 */
  job: JobPublic
  /** 原 Job ID */
  retried_from: string
  /** 新 Job 的人工重试层数（1..3） */
  retry_depth: number
}

/* -------------------------------------------------------------------------- */
/* 展示辅助（不改变数据语义；未知值不冒充任何真实状态）                         */
/* -------------------------------------------------------------------------- */

/** Job 状态中文标签（未知/缺省统一「状态未知」） */
export function jobStateLabel(state: string | null | undefined): string {
  switch (state) {
    case 'queued':
      return '排队中'
    case 'running':
      return '执行中'
    case 'cancel_requested':
      return '取消请求中'
    case 'succeeded':
      return '成功'
    case 'failed':
      return '失败'
    case 'timed_out':
      return '超时'
    case 'cancelled':
      return '已取消'
    case 'cancel_failed':
      return '取消失败'
    case 'unknown':
      return '状态未知'
    default:
      return '状态未知'
  }
}

/* -------------------------------------------------------------------------- */
/* 接口                                                                       */
/* -------------------------------------------------------------------------- */

/**
 * 查询当前用户的 Job 列表（按任务过滤）。
 *
 * 后台轮询/抽屉打开时调用；失败不弹全局提示，由 JobStore 记录错误并展示。
 */
export function listJobs(query: JobListQuery = {}): Promise<JobListData> {
  return http.get<JobListData>('/api/v1/jobs', { ...query }, { silent: true })
}

/** 查询单个 Job 详情（断线恢复的权威状态源） */
export function getJob(job_id: string): Promise<JobPublic> {
  return http.get<JobPublic>(`/api/v1/jobs/${encodeURIComponent(job_id)}`, undefined, {
    silent: true
  })
}

/**
 * 按字节游标读取 Job 输出（增量，UTF-8 安全）。
 *
 * HTTP 是输出恢复真源；WS `job_output_available` 只是提示，不携带正文。
 */
export function getJobOutput(
  job_id: string,
  query: JobOutputQuery = {}
): Promise<JobOutputData> {
  return http.get<JobOutputData>(
    `/api/v1/jobs/${encodeURIComponent(job_id)}/output`,
    { stream: 'stdout', cursor: 0, ...query },
    { silent: true }
  )
}

/**
 * 取消 Job。
 *
 * queued → cancelled（confirmed=true）；running → cancel_requested（confirmed=false）；
 * 只有 cancelled 才 confirmed=true，前端不得提前显示「已安全停止」。
 */
export function cancelJob(job_id: string): Promise<JobCancelData> {
  return http.post<JobCancelData>(`/api/v1/jobs/${encodeURIComponent(job_id)}/cancel`)
}

/**
 * 人工重试已失败/超时的 Job（创建新 Job，不修改原 Job）。
 *
 * 仅 failed/timed_out 可重试；409 为 JOB_NOT_RETRYABLE/JOB_RETRY_LIMIT。
 * 错误由 JobStore 内联展示，故请求层静默，避免重复全局提示。
 */
export function retryJob(job_id: string): Promise<JobRetryData> {
  return http.post<JobRetryData>(
    `/api/v1/jobs/${encodeURIComponent(job_id)}/retry`,
    undefined,
    { silent: true }
  )
}