/**
 * 本文件用途：流式语音识别 WebSocket 的最小共用封装（聊天听写 / 语音页共用）。
 * 依据契约：contracts/ws/events.md §5.7 —— `WS /ws/voice_stream`。
 * 主要责任：
 *   1. 拼接 WebSocket URL 与 JWT、生成 session_id；
 *   2. 建立连接并处理连接超时 / 失败；
 *   3. 上行 PCM 分片、commit、close；
 *   4. 解析 asr_partial（按 seq 去重并累积）/ asr_final / asr_error；
 *   5. 停止后等待终稿（超时 / 断线都能收口），关闭时清理回调避免旧会话回写。
 * 说明：
 *   - 音频采集继续使用 utils/audio.ts 的 create_pcm_streamer()，本文件只管连接与协议；
 *   - 不引入第三方依赖、不新增后端接口；
 *   - 直连 Python :8000（把 http(s) 换成 ws(s)），与 api/voice.ts 同源。
 */

import { getToken } from '@/api/request'
import { fetchVoiceTicket } from '@/api/wsTicket'

/** 连接超时默认值（毫秒） */
const DEFAULT_CONNECT_TIMEOUT_MS = 8000
/** 停止后等待终稿的默认超时（毫秒） */
const DEFAULT_FINISH_TIMEOUT_MS = 4000

/** WebSocket readyState 常量（避免测试环境没有全局 WebSocket 类） */
const WS_OPEN = 1

/** 流式会话状态 */
export type VoiceStreamState = 'idle' | 'connecting' | 'open' | 'closed'

/** 结束等待的结果：收到终稿 / 等待超时 / 连接已断 */
export type VoiceStreamFinishResult = 'final' | 'timeout' | 'closed'

/** 建立连接的结果 */
export interface VoiceStreamConnectResult {
  ok: boolean
  error?: string
}

/** 会话事件回调 */
export interface VoiceStreamHandlers {
  /** 当前句增量：delta 为本次增量，full 为当前句累积文本 */
  on_partial?: (delta: string, full: string) => void
  /** 收到该句终稿（可能因服务端 VAD 自动断句而多次触发） */
  on_final?: (text: string) => void
  /** 服务端 asr_error / 识别错误 */
  on_error?: (message: string) => void
  /** 非主动关闭（异常断线），且当前没有 finish() 正在等待时触发 */
  on_remote_close?: () => void
}

/** 创建流式会话的选项 */
export interface VoiceStreamOptions extends VoiceStreamHandlers {
  connect_timeout_ms?: number
  finish_timeout_ms?: number
}

/** 流式会话句柄 */
export interface VoiceStreamSession {
  readonly session_id: string
  readonly state: VoiceStreamState
  /** 当前句已累积的 partial 文本 */
  get_partial(): string
  is_open(): boolean
  connect(): Promise<VoiceStreamConnectResult>
  send_frame(frame: ArrayBuffer): void
  commit(): void
  /** 发送 commit 并等待终稿；无论结果如何都会关闭连接（幂等） */
  finish(timeout_ms?: number): Promise<VoiceStreamFinishResult>
  /** 关闭连接并清理回调（幂等；会清空 partial） */
  close(): void
}

/** 生成一次识别一个的 session_id */
function new_session_id(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  return `voice-${Date.now()}`
}

/** 流式语音 WebSocket 基址（直连 Python；安装版优先用运行时端口配置） */
function ws_base_url(): string {
  const runtime_py =
    typeof window !== 'undefined' ? window.__VERBOT_CONFIG__?.pyBase : undefined
  return (runtime_py || import.meta.env.VITE_PY_BASE_URL || 'http://localhost:8000')
    .replace(/^http/i, 'ws')
    .replace(/\/$/, '')
}

/** 摘除所有回调，避免旧连接的回调继续写入 */
function detach_socket(socket: WebSocket): void {
  socket.onopen = null
  socket.onmessage = null
  socket.onerror = null
  socket.onclose = null
}

/**
 * 建立一份流式语音会话。
 * 注意：每个入口各自创建一份，不复用全局单例，避免两个页面互相覆盖回调。
 */
export function createVoiceStream(options: VoiceStreamOptions = {}): VoiceStreamSession {
  const session_id = new_session_id()

  let state: VoiceStreamState = 'idle'
  let ws: WebSocket | null = null
  /** 当前句已累积的增量文本 */
  let partial = ''
  /** 已处理的最大 partial 序号（丢弃乱序 / 重复包） */
  let last_seq = 0
  /** finish() 的等待句柄：由 asr_final / 断线 / 超时调用 */
  let finish_waiter: ((result: VoiceStreamFinishResult, close_after: boolean) => void) | null = null
  let finish_timer: ReturnType<typeof setTimeout> | null = null

  function send_json(socket: WebSocket, payload: Record<string, unknown>): boolean {
    if (socket.readyState !== WS_OPEN) return false
    try {
      socket.send(JSON.stringify(payload))
      return true
    } catch {
      return false
    }
  }

  /** 处理下行事件：asr_partial / asr_final / asr_error（契约 §5.7.2） */
  function handle_message(socket: WebSocket, event: MessageEvent): void {
    if (ws !== socket) return
    let payload: { type?: string; data?: Record<string, unknown> }
    try {
      payload = JSON.parse(String(event.data))
    } catch {
      return
    }
    const data = (payload.data ?? {}) as { text?: string; message?: string; seq?: number }

    switch (payload.type) {
      case 'asr_partial': {
        const seq = typeof data.seq === 'number' ? data.seq : null
        if (seq !== null && seq <= last_seq) return
        if (seq !== null) last_seq = seq
        const delta = typeof data.text === 'string' ? data.text : ''
        if (!delta) return
        partial += delta
        options.on_partial?.(delta, partial)
        return
      }
      case 'asr_final': {
        const text = typeof data.text === 'string' ? data.text : ''
        // 先通知业务层追加终稿，再清空当前句
        if (text) options.on_final?.(text)
        partial = ''
        if (finish_waiter) finish_waiter('final', true)
        return
      }
      case 'asr_error': {
        const message = typeof data.message === 'string' ? data.message : ''
        options.on_error?.(message || '请稍后重试')
        // 服务端报错后不会再给终稿：让正在等待的 finish() 立即收口
        if (finish_waiter) finish_waiter('closed', false)
        return
      }
      default:
        return
    }
  }

  /** 非主动关闭（异常断线）：清理状态并通知等待方或业务层 */
  function handle_socket_closed(socket: WebSocket): void {
    if (ws !== socket) return
    ws = null
    state = 'closed'
    if (finish_timer !== null) {
      clearTimeout(finish_timer)
      finish_timer = null
    }
    const waiter = finish_waiter
    finish_waiter = null
    if (waiter) {
      waiter('closed', false)
    } else {
      options.on_remote_close?.()
    }
  }

  function attach_runtime_handlers(socket: WebSocket): void {
    socket.onmessage = (event) => handle_message(socket, event)
    socket.onerror = () => handle_socket_closed(socket)
    socket.onclose = () => handle_socket_closed(socket)
  }

  async function connect(): Promise<VoiceStreamConnectResult> {
    if (state === 'open' && ws) return { ok: true }

    const token = getToken()
    if (!token) {
      state = 'closed'
      return {
        ok: false,
        error: '登录已失效，请重新登录后再使用语音识别'
      }
    }

    // #2：连接前换取独立语音短票（scope=voice_stream，≤60s 一次性），URL 不出现长期 JWT
    let ticket = ''
    try {
      const ticket_data = await fetchVoiceTicket()
      ticket = ticket_data.ticket
    } catch {
      state = 'closed'
      return {
        ok: false,
        error: '无法获取语音连接凭证，请稍后重试或重新登录'
      }
    }

    const url =
      `${ws_base_url()}/ws/voice_stream?ticket=${encodeURIComponent(ticket)}` +
      `&session_id=${encodeURIComponent(session_id)}`

    state = 'connecting'
    let socket: WebSocket
    try {
      socket = new WebSocket(url)
    } catch {
      state = 'closed'
      return {
        ok: false,
        error: '无法连接语音服务（请确认 Python 服务已启动）'
      }
    }
    ws = socket

    return new Promise<VoiceStreamConnectResult>((resolve) => {
      let settled = false
      const timeout_ms = options.connect_timeout_ms ?? DEFAULT_CONNECT_TIMEOUT_MS
      const timer = setTimeout(() => {
        settle({ ok: false, error: '连接语音服务超时，请稍后重试' })
      }, timeout_ms)

      function settle(result: VoiceStreamConnectResult): void {
        if (settled) return
        settled = true
        clearTimeout(timer)
        if (!result.ok) {
          detach_socket(socket)
          try {
            socket.close()
          } catch {
            /* 已关闭则忽略 */
          }
          if (ws === socket) {
            ws = null
            state = 'closed'
          }
        }
        resolve(result)
      }

      socket.onopen = () => {
        if (settled) return
        if (ws !== socket) {
          settle({ ok: false, error: '语音连接已取消' })
          return
        }
        state = 'open'
        attach_runtime_handlers(socket)
        settle({ ok: true })
      }
      socket.onerror = () => {
        settle({ ok: false, error: '无法连接语音服务（请确认 Python 服务已启动）' })
      }
      socket.onclose = () => {
        settle({ ok: false, error: '无法连接语音服务（请确认 Python 服务已启动）' })
      }
    })
  }

  function send_frame(frame: ArrayBuffer): void {
    const socket = ws
    if (!socket || state !== 'open' || socket.readyState !== WS_OPEN) return
    try {
      socket.send(frame)
    } catch {
      /* 连接已断则忽略 */
    }
  }

  function commit(): void {
    const socket = ws
    if (!socket || state !== 'open' || socket.readyState !== WS_OPEN) return
    send_json(socket, { type: 'commit' })
  }

  function finish(timeout_ms?: number): Promise<VoiceStreamFinishResult> {
    const socket = ws
    if (!socket || state !== 'open' || socket.readyState !== WS_OPEN) {
      close()
      return Promise.resolve('closed')
    }
    if (finish_waiter) {
      return new Promise<VoiceStreamFinishResult>((resolve) => {
        const existing = finish_waiter
        finish_waiter = (result, close_after) => {
          existing?.(result, close_after)
          resolve(result)
        }
      })
    }
    if (!partial) {
      // 没有进行中的句子：后端 commit 不会回 final；已收到的终稿已通过 on_final 交付
      send_json(socket, { type: 'commit' })
      close()
      return Promise.resolve('final')
    }
    return new Promise<VoiceStreamFinishResult>((resolve) => {
      let settled = false
      const ms = timeout_ms ?? options.finish_timeout_ms ?? DEFAULT_FINISH_TIMEOUT_MS
      const settle = (result: VoiceStreamFinishResult, close_after: boolean): void => {
        if (settled) return
        settled = true
        if (finish_timer !== null) {
          clearTimeout(finish_timer)
          finish_timer = null
        }
        finish_waiter = null
        if (close_after) close()
        resolve(result)
      }
      finish_waiter = settle
      finish_timer = setTimeout(() => settle('timeout', true), ms)
      if (!send_json(socket, { type: 'commit' })) settle('closed', true)
    })
  }

  function close(): void {
    if (finish_timer !== null) {
      clearTimeout(finish_timer)
      finish_timer = null
    }
    const waiter = finish_waiter
    finish_waiter = null
    if (waiter) waiter('closed', false)

    const socket = ws
    ws = null
    state = 'closed'
    partial = ''
    last_seq = 0
    if (!socket) return
    detach_socket(socket)
    if (socket.readyState === WS_OPEN) {
      try {
        socket.send(JSON.stringify({ type: 'close' }))
      } catch {
        /* 连接已断则忽略 */
      }
    }
    try {
      socket.close()
    } catch {
      /* 已关闭则忽略 */
    }
  }

  return {
    session_id,
    get state() {
      return state
    },
    get_partial: () => partial,
    is_open: () => state === 'open' && ws !== null && ws.readyState === WS_OPEN,
    connect,
    send_frame,
    commit,
    finish,
    close
  }
}
