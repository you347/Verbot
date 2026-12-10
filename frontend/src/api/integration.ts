/**
 * 本文件用途：第二右栏集成接口（Kwey / DayMind 状态、派发、任务、只读终端）。
 * 依据契约：contracts/openapi/java-api.yaml（2026-12-10 additive：/api/v1/integrations/*、/terminal/exec）
 * 说明：外部服务不可达时后端降级为 reachable=false，不伪造成功；派发失败返回可读 detail。
 */
import { http } from './request'

export interface IntegrationTargetStatus {
  configured: boolean
  reachable: boolean
  detail: string
}

export interface IntegrationStatusData {
  python: IntegrationTargetStatus
  kwey: IntegrationTargetStatus
  daymind: IntegrationTargetStatus
  kwey_base_url?: string | null
  daymind_base_url?: string | null
  checked_at?: string | null
}

export type DispatchTarget = 'kwey' | 'daymind'

export interface DispatchItem {
  id: number
  task_id: number
  target: DispatchTarget
  title: string
  /** created / pending / completed / failed */
  status: string
  external_ref?: string | null
  detail?: string | null
  created_at: string
  updated_at?: string | null
}

export interface DispatchCreateRequest {
  task_id: number
  target: DispatchTarget
  title: string
  content?: string
}

export interface DayMindTaskItem {
  id: string
  title: string
  date: string
  time: string
  completed: boolean
}

export interface DayMindTasksData {
  configured: boolean
  tasks: DayMindTaskItem[]
  error?: string
}

export interface KweyNoteData {
  ok: boolean
  path: string
  detail?: string
  note?: { content: string; path: string }
}

export interface TerminalExecResult {
  ok: boolean
  exit_code: number
  stdout: string
  stderr: string
  timed_out: boolean
  truncated: boolean
  elapsed_ms: number
  timeout_s: number
  read_only: boolean
}

/** 集成状态（Python 不可用时也返回结构，不抛 503） */
export function getIntegrationStatus(): Promise<IntegrationStatusData> {
  return http.get<IntegrationStatusData>('/api/v1/integrations/status', undefined, {
    silent: true
  })
}

/** 从当前会话派发到 Kwey/DayMind */
export function dispatchIntegration(
  payload: DispatchCreateRequest
): Promise<DispatchItem> {
  return http.post<DispatchItem>('/api/v1/integrations/dispatch', payload)
}

/** 派发记录（传 task_id 只看当前任务） */
export function listDispatches(task_id?: number | null): Promise<DispatchItem[]> {
  return http.get<DispatchItem[]>('/api/v1/integrations/dispatches', {
    ...(task_id != null ? { task_id } : {})
  })
}

/** DayMind 任务快照（状态轮询） */
export function listDayMindTasks(): Promise<DayMindTasksData> {
  return http.get<DayMindTasksData>('/api/v1/integrations/daymind/tasks', undefined, {
    silent: true
  })
}

/** Kwey 笔记详情（只读） */
export function getKweyNote(path: string): Promise<KweyNoteData> {
  return http.get<KweyNoteData>('/api/v1/integrations/kwey/note', { path }, { silent: true })
}

/** 只读终端（工作区由 task_id 在服务端解析） */
export function execTerminal(
  task_id: number,
  command: string,
  timeout_s = 30
): Promise<TerminalExecResult> {
  return http.post<TerminalExecResult>('/api/v1/terminal/exec', {
    task_id,
    command,
    timeout_s
  })
}
