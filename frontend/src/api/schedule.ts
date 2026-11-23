/**
 * 本文件用途：定时任务接口封装。
 * 依据契约：contracts/openapi/java-api.yaml（schedule 段）
 * 主要责任：模板 CRUD、启用/暂停、立即运行一次。
 */
import { http } from './request'

export type ScheduleKind = 'daily' | 'weekly' | 'interval'

export interface ScheduledTaskItem {
  id: number
  name: string
  agent_id: number
  input_text: string
  command_mode: 'plan' | 'goal'
  workspace_path: string
  token_budget: number | null
  schedule_kind: ScheduleKind
  schedule_hour: number | null
  schedule_minute: number
  /** 1=周一 … 7=周日 */
  schedule_weekday: number | null
  interval_minutes: number | null
  enabled: boolean
  next_run_at: string
  last_run_at: string | null
  last_task_id: number | null
  run_count: number
  created_at: string
  /** 最近一次派发结果：succeeded / failed；null=从未派发（WB-4 additive） */
  last_status: ScheduleLastStatus | null
  /** 最近一次派发失败原因（≤500 字符）；成功时为 null（WB-4 additive） */
  last_error: string | null
  /** 最近一次派发尝试时间；null=从未派发（WB-4 additive） */
  last_attempt_at: string | null
}

/** 最近一次派发结果（scheduled_tasks.last_status，WB-4） */
export type ScheduleLastStatus = 'succeeded' | 'failed'

export interface ScheduledTaskCreateRequest {
  name: string
  agent_id: number
  input_text: string
  command_mode: 'plan' | 'goal'
  workspace_path: string
  token_budget?: number | null
  schedule_kind: ScheduleKind
  schedule_hour?: number | null
  schedule_minute?: number | null
  schedule_weekday?: number | null
  interval_minutes?: number | null
  enabled?: boolean
}

export type ScheduledTaskUpdateRequest = Partial<
  Omit<ScheduledTaskCreateRequest, 'agent_id'>
>

export function listSchedules(): Promise<ScheduledTaskItem[]> {
  return http.get<ScheduledTaskItem[]>('/api/v1/schedules')
}

export function createSchedule(
  payload: ScheduledTaskCreateRequest
): Promise<ScheduledTaskItem> {
  return http.post<ScheduledTaskItem>('/api/v1/schedules', payload)
}

export function updateSchedule(
  id: number,
  payload: ScheduledTaskUpdateRequest
): Promise<ScheduledTaskItem> {
  return http.put<ScheduledTaskItem>(`/api/v1/schedules/${id}`, payload)
}

export function deleteSchedule(id: number): Promise<null> {
  return http.delete<null>(`/api/v1/schedules/${id}`)
}

export function runScheduleNow(id: number): Promise<ScheduledTaskItem> {
  return http.post<ScheduledTaskItem>(`/api/v1/schedules/${id}/run`)
}
