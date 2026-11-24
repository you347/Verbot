/**
 * 本文件用途：WebSocket 客户端（前端唯一实时通道）。
 * 依据契约：contracts/ws/events.md（逐字对齐第 2/3/4/5/6 节）
 *   - 端点：ws://localhost:8000/ws/agent_status?token={JWT}，服务提供方为 Python(FastAPI)，Java 不提供 WS
 *   - 心跳：30 秒（服务端 ping，客户端回复 pong）
 *   - 重连：指数退避 [1000,2000,4000,8000,16000,30000] 毫秒，最多 10 次
 *   - 重连后：调用 GET /api/v1/agents/status 做全量状态恢复
 * 主要责任：
 *   1. 建立 / 关闭连接、心跳保活、指数退避自动重连；
 *   2. 把 6 类事件（agent_status/task_progress/conversation_message/notification/plan_review/tts_request）
 *      分发到对应 Pinia Store；
 *   3. 连接建立/重连成功后触发全量恢复（由 main.ts 注入的具体拉取逻辑，避免本文件耦合业务细节）。
 */
import { getToken } from '@/api/request'
import type { AgentStatus } from '@/api/agent'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import { useSessionStore } from '@/stores/session'
import { useNotificationStore } from '@/stores/notification'

/* -------------------------------------------------------------------------- */
/* 事件类型（data 字段与 contracts/ws/events.md 第 5 节逐字对齐）              */
/* -------------------------------------------------------------------------- */

/** 事件名（snake_case，events.md 第 4 节事件总表） */
export type WsEventType =
  | 'agent_status'
  | 'task_progress'
  | 'conversation_message'
  | 'notification'
  | 'plan_review'
  | 'tts_request'
  | 'tool_permission_request'

/** 操作许可事件（高风险工具执行前） */
export interface ToolPermissionEventData {
  request_id: string
  task_id: number
  agent_id: number
  /** shell_exec / code_exec */
  tool: string
  /** 工具入参（含命令原文） */
  args: Record<string, unknown>
  workspace_path: string
  risk: string
  /** 等待秒数，超时按拒绝 */
  expires_in: number
  reason: string
  /* ---- V2-A1（additive）：审批与参数/策略绑定 + 补拉所需字段 ---- */
  run_id?: string | null
  /** 规范化参数 SHA-256（键排序/UTF-8） */
  args_hash?: string | null
  /** Mandate 策略版本 */
  policy_version?: string | null
  /** 对应任务步骤序号（用于工具卡审批徽标） */
  step_order?: number | null
  /** LLM tool_call_id（用于工具卡审批徽标） */
  tool_call_id?: string | null
  /** 过期时间 ISO 8601（UTC） */
  expires_at?: string | null
}

/** 通用消息信封（events.md 第 3 节） */
export interface WsEnvelope<T> {
  type: WsEventType
  /** ISO 8601，格式 yyyy-MM-ddTHH:mm:ss.SSSZ */
  timestamp: string
  data: T
}

/** events.md 5.1 agent_status */
export interface AgentStatusEventData {
  agent_id: number
  agent_name: string
  status: AgentStatus
  /** 当前任务 ID，idle 时为 null */
  task_id: number | null
  message: string
}

/** events.md 5.2 task_progress */
export interface TaskProgressEventData {
  task_id: number
  agent_id: number
  step_order: number
  total_steps: number
  /** 0-100 */
  progress: number
  step_description: string
  tool_used: string
  /** 步骤类型（search/action/subaction/deadend/running/finish；P2.7） */
  step_type?: string | null
  /** 父步骤 ID（分层/嵌套；P2.7） */
  parent_step_id?: number | null
  /** 步骤标签（文件/来源；P2.7） */
  tags?: { icon: string; label: string; color?: string | null }[] | null
}

/** events.md 5.3 conversation_message 的 metadata 字段 */
export interface ConversationMessageMetadata {
  tool_name?: string
  latency_ms?: number
  /** PET-14：闲聊模式标记（当前后端只会在意图为 chitchat 时带 `"chitchat"`） */
  mode?: string
  /** PET-14：情绪标签，取值白名单 6 个（neutral/happy/excited/sad/worried/shy）；非闲聊不带该字段 */
  emotion?: string
  /** PET-14：标签来源。`rule` = 后端规则分类下发；`frontend_fallback` 只由前端本地记账写入 */
  emotion_source?: string
  [key: string]: unknown
}

/** events.md 5.3 conversation_message */
export interface ConversationMessageEventData {
  task_id: number
  /** 会话 ID（P4.5）；前端按它过滤当前聊天、侧栏刷新 */
  session_id: string
  agent_id: number
  role: string
  content: string
  metadata?: ConversationMessageMetadata
}

/** events.md 5.4 notification */
export interface NotificationEventData {
  notification_type: string
  agent_id: number
  agent_name: string
  title: string
  content: string
  priority: string
}

/** events.md 5.5 plan_review 的步骤项 */
export interface PlanReviewStep {
  /** 步骤序号，从 1 开始 */
  order: number
  description: string
  tool: string
}

/** events.md 5.5 plan_review */
export interface PlanReviewEventData {
  task_id: number
  agent_id: number
  steps: PlanReviewStep[]
}

/**
 * events.md 5.6 tts_request。
 * P4.5/T44-R1 起增加可选 scene；旧后端不传时前端退化为只看总开关。
 */
export interface TtsRequestEventData {
  agent_id: number
  text: string
  session_id: string
  /** 播报场景；缺省表示旧事件，不按 tts_scenes 过滤 */
  scene?: 'error' | 'waiting_input' | 'done' | 'status_change'
}

/** 连接状态（供 UI 显示实时通道在线/离线） */
export type WsConnectionState = 'idle' | 'connecting' | 'open' | 'reconnecting' | 'closed'

/** 数据事件处理器 */
type DataHandler<T> = (data: T, envelope: WsEnvelope<T>) => void

/* -------------------------------------------------------------------------- */
/* 重连策略（events.md 第 6 节给出的官方退避序列）                             */
/* -------------------------------------------------------------------------- */

const RECONNECT_DELAYS_MS = [1000, 2000, 4000, 8000, 16000, 30000] as const
const MAX_RETRIES = 10
/** 心跳间隔 30 秒（events.md 第 2 节） */
const HEARTBEAT_INTERVAL_MS = 30_000

class WsClient {
  private socket: WebSocket | null = null
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  /** 已重试次数（events.md 第 6 节 reconnectStrategy.retries） */
  private retries = 0
  /** 手动关闭标记：为 true 时不再自动重连 */
  private manualClose = false
  private state: WsConnectionState = 'idle'

  private dataHandlers = new Map<WsEventType, Set<DataHandler<never>>>()
  private stateHandlers = new Set<(state: WsConnectionState) => void>()
  /** 全量恢复逻辑（由 main.ts 注入：GET /api/v1/agents/status） */
  private fullRestoreHandler: (() => Promise<void>) | null = null

  /* ------------------------------- 配置注入 ------------------------------- */

  /** 注入「重连后全量恢复」回调（events.md 第 6 节） */
  setFullRestoreHandler(handler: () => Promise<void>): void {
    this.fullRestoreHandler = handler
  }

  /* ------------------------------- 状态查询 ------------------------------- */

  get isConnected(): boolean {
    return this.socket?.readyState === WebSocket.OPEN
  }

  get currentState(): WsConnectionState {
    return this.state
  }

  get retryCount(): number {
    return this.retries
  }

  /* ------------------------------- 事件订阅 ------------------------------- */

  /** 订阅某类事件（例如 Voice 页订阅 tts_request） */
  on<T>(type: WsEventType, handler: DataHandler<T>): void {
    const set = this.dataHandlers.get(type) ?? new Set<DataHandler<never>>()
    set.add(handler as unknown as DataHandler<never>)
    this.dataHandlers.set(type, set)
  }

  /** 取消订阅 */
  off<T>(type: WsEventType, handler: DataHandler<T>): void {
    this.dataHandlers.get(type)?.delete(handler as unknown as DataHandler<never>)
  }

  /** 订阅连接状态变化 */
  onStateChange(handler: (state: WsConnectionState) => void): void {
    this.stateHandlers.add(handler)
  }

  /* ------------------------------- 生命周期 ------------------------------- */

  /**
   * 建立连接（登录成功后调用）。
   * 若本地无 Token 则直接拒绝——实时链路必须带 JWT（events.md 第 2 节）。
   */
  connect(): void {
    const token = getToken()
    if (!token) {
      // 无 Token 不建立连接，登录态由路由守卫负责引导
      return
    }
    if (this.socket && (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)) {
      return
    }

    this.manualClose = false
    this.setState(this.retries > 0 ? 'reconnecting' : 'connecting')

    // 开发期经 Vite 的 /ws 代理（同源 5175）；生产仍用 VITE_WS_URL 或旧默认。
    const baseUrl =
      import.meta.env.VITE_WS_URL ||
      (import.meta.env.DEV
        ? `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws/agent_status`
        : 'ws://localhost:8000/ws/agent_status')
    const url = `${baseUrl}?token=${encodeURIComponent(token)}`

    try {
      this.socket = new WebSocket(url)
    } catch {
      this.scheduleReconnect()
      return
    }

    this.socket.onopen = () => this.handleOpen()
    this.socket.onmessage = (event) => this.handleMessage(event)
    this.socket.onerror = () => {
      // 错误细节交由 onclose 统一处理，避免重复弹窗
    }
    this.socket.onclose = () => this.handleClose()
  }

  /** 主动关闭（登出或组件卸载），不触发自动重连 */
  close(): void {
    this.manualClose = true
    this.stopHeartbeat()
    this.clearReconnectTimer()
    this.retries = 0
    if (this.socket) {
      this.socket.onopen = null
      this.socket.onmessage = null
      this.socket.onerror = null
      this.socket.onclose = null
      if (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING) {
        this.socket.close(1000, 'client logout')
      }
      this.socket = null
    }
    this.setState('closed')
    this.markRealtimeConnected(false)
  }

  /* ------------------------------- 内部实现 ------------------------------- */

  private handleOpen(): void {
    // 连接成功：重置退避计数并启动心跳（events.md 第 6 节 reconnectStrategy.reset）
    const wasReconnect = this.retries > 0
    this.retries = 0
    this.setState('open')
    this.markRealtimeConnected(true)
    this.startHeartbeat()
    // 连接建立与断线重连后均做一次全量恢复：增量通道无法补齐断线期间遗漏的状态
    void this.runFullRestore(wasReconnect)
  }

  private handleClose(): void {
    this.stopHeartbeat()
    this.markRealtimeConnected(false)
    if (this.manualClose) {
      this.setState('closed')
      return
    }
    this.scheduleReconnect()
  }

  /** 指数退避重连（最多 10 次） */
  private scheduleReconnect(): void {
    if (this.retries >= MAX_RETRIES) {
      this.setState('closed')
      // 达到最大重试次数：交由 UI 提示用户手动刷新（不在此处弹窗，避免网络恢复后残留提示）
      return
    }
    const delay = RECONNECT_DELAYS_MS[Math.min(this.retries, RECONNECT_DELAYS_MS.length - 1)]
    this.retries += 1
    this.setState('reconnecting')
    this.clearReconnectTimer()
    this.reconnectTimer = setTimeout(() => this.connect(), delay)
  }

  /** 心跳：每 30 秒发送一次应用层 ping，保持连接与反向代理活性 */
  private startHeartbeat(): void {
    this.stopHeartbeat()
    this.heartbeatTimer = setInterval(() => {
      this.send({ type: 'ping', timestamp: new Date().toISOString(), data: {} })
    }, HEARTBEAT_INTERVAL_MS)
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer !== null) {
      clearInterval(this.heartbeatTimer)
      this.heartbeatTimer = null
    }
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
  }

  /** 发送原始对象（自动序列化） */
  send(payload: Record<string, unknown>): void {
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(payload))
    }
  }

  /** 处理文本帧：区分心跳帧与业务事件帧 */
  private handleMessage(event: MessageEvent): void {
    const raw = typeof event.data === 'string' ? event.data : ''
    if (!raw) return

    // 兼容服务端纯文本心跳帧
    if (raw === 'ping') {
      this.send({ type: 'pong', timestamp: new Date().toISOString(), data: {} })
      return
    }
    if (raw === 'pong') {
      return
    }

    let envelope: WsEnvelope<unknown>
    try {
      envelope = JSON.parse(raw) as WsEnvelope<unknown>
    } catch {
      // 非 JSON 帧忽略，避免脏数据污染业务
      return
    }
    if (!envelope || typeof envelope.type !== 'string') return

    // 应用层心跳：收到 ping 回 pong
    if ((envelope.type as string) === 'ping') {
      this.send({ type: 'pong', timestamp: new Date().toISOString(), data: {} })
      return
    }
    if ((envelope.type as string) === 'pong') {
      return
    }

    this.dispatchToStores(envelope)
    this.emitToHandlers(envelope)
  }

  /** 把事件分发到对应 Pinia Store */
  private dispatchToStores(envelope: WsEnvelope<unknown>): void {
    try {
      switch (envelope.type) {
        case 'agent_status':
          useAgentStore().applyAgentStatus(envelope.data as AgentStatusEventData)
          break
        case 'task_progress': {
          const data = envelope.data as TaskProgressEventData
          useAgentStore().applyTaskProgress(data)
          useTaskStore().applyProgress(data)
          break
        }
        case 'conversation_message': {
          const data = envelope.data as ConversationMessageEventData
          // 会话维度：聊天页消息流（P4.5）
          useSessionStore().applyConversation(data)
          // 任务维度：消息中心（Messages 页仍读 task_store.messages）
          useTaskStore().applyConversation(data)
          break
        }
        case 'notification':
          useNotificationStore().applyNotification(envelope.data as NotificationEventData)
          break
        case 'plan_review':
          useTaskStore().applyPlanReview(envelope.data as PlanReviewEventData)
          break
        case 'tool_permission_request':
          useTaskStore().applyToolPermission(
            envelope.data as ToolPermissionEventData
          )
          break
        case 'tts_request':
          // TODO(P1)：tts_request 由 Voice 页/播报模块通过 on('tts_request') 订阅并播放语音；
          // 骨架不在此处直接播放，避免默认行为与用户播报开关冲突。
          break
        default:
          // 未知事件类型：忽略以保持向前兼容
          break
      }
    } catch {
      // Store 未初始化（如未挂载 Pinia）时静默忽略，避免影响实时链路
    }
  }

  /** 把事件转发给页面级订阅者 */
  private emitToHandlers(envelope: WsEnvelope<unknown>): void {
    const handlers = this.dataHandlers.get(envelope.type)
    if (!handlers) return
    for (const handler of handlers) {
      try {
        ;(handler as unknown as DataHandler<unknown>)(envelope.data, envelope)
      } catch {
        // 单个订阅者异常不影响其他订阅者
      }
    }
  }

  /** 全量恢复：调用 GET /api/v1/agents/status（events.md 第 6 节） */
  private async runFullRestore(wasReconnect: boolean): Promise<void> {
    if (this.fullRestoreHandler) {
      try {
        await this.fullRestoreHandler()
      } catch {
        // 全量恢复失败不阻断增量通道，下次重连会再次尝试
        void wasReconnect
      }
    }
    // V2-A1：重连后补拉当前任务的 pending 审批（映射不到任务时静默跳过）。
    // 不重写重连策略；A3 再统一做事件游标补拉。
    try {
      const store = useTaskStore()
      const taskId = store.current_task?.id
      if (taskId) {
        await store.rehydratePendingApprovals(taskId)
      }
    } catch {
      // 补拉失败不影响实时链路；下次重连/任务加载会重试
    }
  }

  private setState(state: WsConnectionState): void {
    this.state = state
    for (const handler of this.stateHandlers) {
      try {
        handler(state)
      } catch {
        // 忽略订阅者异常
      }
    }
  }

  private markRealtimeConnected(connected: boolean): void {
    try {
      useAgentStore().setRealtimeConnected(connected)
    } catch {
      // Pinia 未就绪时忽略
    }
  }
}

/** 全局单例：全应用共用一条 WebSocket 连接 */
export const wsClient = new WsClient()