/**
 * 本文件用途：运行中插话（steer）HTTP 客户端 —— SE-0 冻结端点 POST /api/v1/tasks/{id}/steer。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml#/paths/~1api~1v1~1tasks~1{task_id}~1steer（SE-0 动作 3 / ADR D58）
 *   - TaskSteerRequest（client_message_id / queue_id / version / payload，wire 一律 snake_case）
 *   - TaskSteerData（ok / accepted / pending / reason / at_step）
 * 边界：
 *   - 只走既有 api/request 统一鉴权/错误码；不新增 WS 事件、不改 metadata 语义；
 *   - 客户端 camelCase ↔ wire snake_case 只在本文件边界映射（D58 R11）。
 */
import { http } from '@/api/request'
import type { Attachment, CommandMode } from '@/api/task'

export type SteerMode = CommandMode
export type SteerPermission = 'default' | 'auto' | 'ask'

/** 客户端 payload（字段与 SE-2 ComposerDraft 对齐；cursor/updatedAt 不入 wire） */
export interface SteerPayload {
  text: string
  attachments: Attachment[]
  mentions: { type: 'output' | 'skill'; id: number; path?: string | null; name?: string | null }[]
  slashCommand?: { name: string; args?: string }
  workspace: string
  model: string
  mode: SteerMode
  permission: SteerPermission
}

/** POST /tasks/{id}/steer 客户端请求体（camelCase） */
export interface SteerRequest {
  clientMessageId: string
  queueId: string
  version: number
  payload: SteerPayload
}

/** wire 请求体（snake_case，与 contracts 字段逐字一致） */
export interface SteerWireRequest {
  client_message_id: string
  queue_id: string
  version: number
  payload: {
    text: string
    attachments?: Attachment[]
    mentions?: SteerPayload['mentions']
    slash_command?: { name: string; args?: string }
    workspace?: string
    model?: string
    mode?: SteerMode
    permission?: SteerPermission
  }
}

/** wire 响应 data（TaskSteerData；字段可选以兼容只返回 ok 的实现） */
export interface SteerWireData {
  ok?: boolean | null
  accepted?: boolean | null
  pending?: boolean | null
  reason?: string | null
  at_step?: number | null
}

/** 客户端归一化结果（steerBridge 消费） */
export interface SteerResult {
  ok: boolean
  accepted: boolean
  pending: boolean
  reason?: string
  atStep: number | null
}

/** camelCase → snake_case（边界唯一映射点） */
export function to_steer_wire(body: SteerRequest): SteerWireRequest {
  const payload = body.payload
  return {
    client_message_id: body.clientMessageId,
    queue_id: body.queueId,
    version: body.version,
    payload: {
      text: payload.text,
      attachments: (payload.attachments ?? []).map((a) => ({ ...a })),
      mentions: (payload.mentions ?? []).map((m) => ({ ...m })),
      ...(payload.slashCommand ? { slash_command: { ...payload.slashCommand } } : {}),
      workspace: payload.workspace,
      model: payload.model,
      mode: payload.mode,
      permission: payload.permission
    }
  }
}

/** snake_case → camelCase；空 data 视为未受理（不伪造成功） */
export function from_steer_data(data: SteerWireData | null | undefined): SteerResult {
  const accepted = data?.accepted === true
  return {
    ok: data?.ok !== false && accepted,
    accepted,
    pending: data?.pending === true,
    reason: data?.reason ?? (accepted ? undefined : '插话未被受理'),
    atStep: typeof data?.at_step === 'number' ? data.at_step : null
  }
}

/**
 * 运行中插话：POST /api/v1/tasks/{task_id}/steer。
 * silent=true：拒绝原因由 steerBridge/QueueBar 以内联提示呈现，避免与统一 ElMessage 重复。
 */
export function postSteer(task_id: number, body: SteerRequest): Promise<SteerResult> {
  return http
    .post<SteerWireData>(`/api/v1/tasks/${task_id}/steer`, to_steer_wire(body), { silent: true })
    .then(from_steer_data)
}