/**
 * 本文件用途：WebSocket 短期一次性 ticket 的 HTTP 客户端（V2-A6）。
 * 依据契约：contracts/openapi/java-api.yaml → POST /api/v1/ws-ticket；
 *           contracts/ws/events.md §2（V2-A6 鉴权段）。
 *
 * 安全约束：
 *   - ticket 只用于当前这一次 WS 连接 URL 的 `?ticket=`，**不写 localStorage /
 *     sessionStorage / console**，也不缓存跨连接复用；
 *   - 失败静默（silent），由 ws/client.ts 统一进入退避与可见错误，避免后台重连
 *     每次失败都弹 toast；
 *   - 用户 JWT 不存在本地状态里，仅由 axios 请求拦截器注入 Authorization 头。
 */
import { http } from './request'

/** POST /api/v1/ws-ticket 响应 data（字段与 java-api.yaml 逐字对齐） */
export interface WsTicketData {
  /** 短期一次性 ticket（HS256 JWT，scope=ws，≤60s） */
  ticket: string
  /** ticket 有效期（秒），服务端硬上限 60 */
  expires_in: number
}

/**
 * 取一张新的 WS ticket。
 *
 * 每次调用都会向 Java 申请新 ticket；重连必须重新调用，禁止复用上一张
 * （服务端一次性消费 jti，复用会 1008）。
 */
export async function fetchWsTicket(): Promise<WsTicketData> {
  const data = await http.post<WsTicketData>('/api/v1/ws-ticket', undefined, { silent: true })
  if (!data || typeof data.ticket !== 'string' || !data.ticket.trim()) {
    throw new Error('服务端未返回有效的 WS ticket')
  }
  return {
    ticket: data.ticket,
    expires_in: Number.isFinite(Number(data.expires_in)) ? Number(data.expires_in) : 0
  }
}

/** POST /api/v1/voice-ticket 响应 data（与 ws-ticket 同形，scope=voice_stream，≤60s） */
export type VoiceTicketData = WsTicketData

/**
 * 取一张新的流式语音独立短票（#2）。
 *
 * 与 `fetchWsTicket` 类似：每次连接/重连都重新申请，禁止缓存复用；
 * 语音 WS URL 只带 `?ticket=`，不再暴露长期用户 JWT。
 */
export async function fetchVoiceTicket(): Promise<VoiceTicketData> {
  const data = await http.post<VoiceTicketData>('/api/v1/voice-ticket', undefined, {
    silent: true
  })
  if (!data || typeof data.ticket !== 'string' || !data.ticket.trim()) {
    throw new Error('服务端未返回有效的语音短票')
  }
  return {
    ticket: data.ticket,
    expires_in: Number.isFinite(Number(data.expires_in)) ? Number(data.expires_in) : 0
  }
}