// @vitest-environment happy-dom
/**
 * 本文件用途：V2-A6 前端 WS ticket 门禁（V-4）。
 * 覆盖：
 *   1. 连接前调用 Java 取 ticket，WS URL 只带 `?ticket=`，不含用户 JWT；
 *   2. 每次重连重新取 ticket（不复用旧票）；
 *   3. 取 ticket 失败进入指数退避、状态可见（wsSyncState.error），不会无限快速重试；
 *   4. 旧后端 404 → 明确提示版本不匹配，默认不回退 URL JWT；
 *   5. 构建期显式开关 VITE_WS_ALLOW_JWT_QUERY=true 时才允许旧 token 回退；
 *   6. ticket 不写 localStorage/sessionStorage/console。
 *
 * 说明：这里 mock `@/api/wsTicket` 与全局 WebSocket，验证的是 ws/client.ts 的编排；
 * 真实网络/E2E 由主控在重启服务后执行（见 A6 报告「未实测」）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/api/wsTicket', () => ({
  fetchWsTicket: vi.fn()
}))

import { fetchWsTicket } from '@/api/wsTicket'
import { ApiError } from '@/api/request'
import { wsClient, wsSyncState } from '@/ws/client'

const mocked_fetch = vi.mocked(fetchWsTicket)
const USER_JWT = 'jwt-user-secret'

class FakeWebSocket {
  static readonly CONNECTING = 0
  static readonly OPEN = 1
  static readonly CLOSING = 2
  static readonly CLOSED = 3
  static instances: FakeWebSocket[] = []

  url: string
  readyState = FakeWebSocket.CONNECTING
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null
  sent: string[] = []

  constructor(url: string | URL) {
    this.url = String(url)
    FakeWebSocket.instances.push(this)
  }

  send(data: string): void {
    this.sent.push(data)
  }

  close(): void {
    this.readyState = FakeWebSocket.CLOSED
  }

  /** 测试辅助：模拟握手成功 */
  open(): void {
    this.readyState = FakeWebSocket.OPEN
    this.onopen?.()
  }

  /** 测试辅助：模拟服务端/网络关闭 */
  serverClose(): void {
    this.readyState = FakeWebSocket.CLOSED
    this.onclose?.()
  }
}

/** 让 async 链路（fetch → openSocket）跑完 */
async function flush(): Promise<void> {
  for (let i = 0; i < 8; i += 1) await Promise.resolve()
}

/** 内存 Storage（Node 26 的全局 localStorage 实验实现不可用，测试自带桩） */
function create_storage(): Storage {
  const data = new Map<string, string>()
  return {
    get length() {
      return data.size
    },
    clear: () => data.clear(),
    getItem: (key: string) => data.get(key) ?? null,
    key: (index: number) => [...data.keys()][index] ?? null,
    removeItem: (key: string) => {
      data.delete(key)
    },
    setItem: (key: string, value: string) => {
      data.set(key, String(value))
    }
  }
}

let local_storage: Storage
let session_storage: Storage

function reset_sync_state(): void {
  wsSyncState.connection = 'idle'
  wsSyncState.phase = 'idle'
  wsSyncState.reason = ''
  wsSyncState.last_sync_at = null
  wsSyncState.error = ''
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  vi.stubGlobal('WebSocket', FakeWebSocket)
  vi.stubEnv('VITE_WS_URL', 'ws://ws.test/ws/agent_status')
  local_storage = create_storage()
  session_storage = create_storage()
  vi.stubGlobal('localStorage', local_storage)
  vi.stubGlobal('sessionStorage', session_storage)
  local_storage.setItem('verbot_token', USER_JWT)
  FakeWebSocket.instances = []
  wsClient.close()
  reset_sync_state()
  mocked_fetch.mockResolvedValue({ ticket: 'tk-1', expires_in: 60 })
})

afterEach(() => {
  wsClient.close()
  vi.useRealTimers()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

describe('V2-A6 ws client：ticket 获取与 URL', () => {
  it('连接前取 ticket，URL 只带 ?ticket=，不含用户 JWT', async () => {
    wsClient.connect()
    await flush()

    expect(mocked_fetch).toHaveBeenCalledTimes(1)
    expect(FakeWebSocket.instances).toHaveLength(1)
    const url = FakeWebSocket.instances[0].url
    expect(url).toContain('ticket=tk-1')
    expect(url).not.toContain('token=')
    expect(url).not.toContain(USER_JWT)
  })

  it('每次重连重新取 ticket，不复用上一张', async () => {
    wsClient.connect()
    await flush()
    FakeWebSocket.instances[0].open()

    mocked_fetch.mockResolvedValue({ ticket: 'tk-2', expires_in: 60 })
    FakeWebSocket.instances[0].serverClose()
    expect(wsClient.currentState).toBe('reconnecting')

    await vi.advanceTimersByTimeAsync(1000)
    await flush()

    expect(mocked_fetch).toHaveBeenCalledTimes(2)
    expect(FakeWebSocket.instances).toHaveLength(2)
    expect(FakeWebSocket.instances[1].url).toContain('ticket=tk-2')
    expect(FakeWebSocket.instances[1].url).not.toContain('ticket=tk-1')
  })

  it('无用户 Token 时既不取 ticket 也不建连接', async () => {
    local_storage.removeItem('verbot_token')
    wsClient.connect()
    await flush()
    expect(mocked_fetch).not.toHaveBeenCalled()
    expect(FakeWebSocket.instances).toHaveLength(0)
  })
})

describe('V2-A6 ws client：失败可见与退避', () => {
  it('取 ticket 失败进入 reconnecting + 可见错误，并按退避重试', async () => {
    mocked_fetch.mockRejectedValue(new Error('network down'))
    wsClient.connect()
    await flush()

    expect(FakeWebSocket.instances).toHaveLength(0)
    expect(wsClient.currentState).toBe('reconnecting')
    expect(wsClient.retryCount).toBe(1)
    expect(wsSyncState.phase).toBe('failed')
    expect(wsSyncState.error).toContain('network down')

    await vi.advanceTimersByTimeAsync(1000)
    await flush()
    expect(mocked_fetch).toHaveBeenCalledTimes(2)
    expect(wsClient.retryCount).toBe(2)
    expect(wsSyncState.error).toContain('network down')
  })

  it('旧后端 404：提示版本不匹配，默认不回退 URL JWT', async () => {
    mocked_fetch.mockRejectedValue(new ApiError(40401, '资源不存在'))
    wsClient.connect()
    await flush()

    expect(FakeWebSocket.instances).toHaveLength(0)
    expect(wsSyncState.error).toContain('版本不匹配')
    expect(wsClient.currentState).toBe('reconnecting')
  })

  it('仅构建期显式开关允许旧 ?token= 回退（迁移窗口）', async () => {
    vi.stubEnv('VITE_WS_ALLOW_JWT_QUERY', 'true')
    mocked_fetch.mockRejectedValue(new ApiError(40401, '资源不存在'))
    wsClient.connect()
    await flush()

    expect(FakeWebSocket.instances).toHaveLength(1)
    const url = FakeWebSocket.instances[0].url
    expect(url).toContain(`token=${USER_JWT}`)
    expect(url).not.toContain('ticket=')
  })
})

describe('V2-A6 ws client：不落明文', () => {
  it('ticket 不写 localStorage/sessionStorage/console', async () => {
    const local_set = vi.spyOn(local_storage, 'setItem')
    const session_set = vi.spyOn(session_storage, 'setItem')
    const console_log = vi.spyOn(console, 'log').mockImplementation(() => undefined)
    const console_info = vi.spyOn(console, 'info').mockImplementation(() => undefined)
    const console_warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    const console_error = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const console_debug = vi.spyOn(console, 'debug').mockImplementation(() => undefined)

    mocked_fetch.mockResolvedValue({ ticket: 'tk-plaintext-secret', expires_in: 60 })
    wsClient.connect()
    await flush()
    FakeWebSocket.instances[0]?.open()

    const storage_values = [...local_set.mock.calls, ...session_set.mock.calls]
      .map((call) => String(call[1]))
      .join('|')
    expect(storage_values).not.toContain('tk-plaintext-secret')

    const console_values = [
      console_log,
      console_info,
      console_warn,
      console_error,
      console_debug
    ]
      .flatMap((spy) => spy.mock.calls.flat().map((value) => String(value)))
      .join('|')
    expect(console_values).not.toContain('tk-plaintext-secret')

    expect(JSON.stringify(wsSyncState)).not.toContain('tk-plaintext-secret')

    for (const spy of [console_log, console_info, console_warn, console_error, console_debug]) {
      spy.mockRestore()
    }
    local_set.mockRestore()
    session_set.mockRestore()
  })
})

describe('V2-A6 ws client：1008 策略拒绝不得无限重连', () => {
  /** 模拟服务端「先 accept 再 close 1008」：onopen 已触发，随后带关闭码关闭 */
  function serverCloseWithCode(socket: FakeWebSocket, code: number, reason: string): void {
    ;(socket.onclose as unknown as (event: { code: number; reason: string }) => void)?.({ code, reason })
  }

  it('握手成功后被 1008 拒绝：进入终态、不再取票、不再建新连接', async () => {
    wsClient.connect()
    await flush()

    const socket = FakeWebSocket.instances[0]
    socket.open()
    await flush()
    socket.readyState = FakeWebSocket.CLOSED
    serverCloseWithCode(socket, 1008, 'ticket auth failed')

    expect(wsClient.currentState).toBe('closed')
    expect(wsSyncState.phase).toBe('failed')
    expect(wsSyncState.reason).toBe('rejected')
    expect(wsSyncState.error).toBeTruthy()

    const tickets_before = mocked_fetch.mock.calls.length
    await vi.advanceTimersByTimeAsync(35_000)
    await flush()

    expect(FakeWebSocket.instances).toHaveLength(1)
    expect(mocked_fetch.mock.calls.length).toBe(tickets_before)
  })

  it('普通异常关闭仍然按退避重连（1008 特判不误伤）', async () => {
    wsClient.connect()
    await flush()

    const socket = FakeWebSocket.instances[0]
    socket.open()
    await flush()
    mocked_fetch.mockResolvedValue({ ticket: 'tk-2', expires_in: 60 })
    socket.readyState = FakeWebSocket.CLOSED
    serverCloseWithCode(socket, 1006, '')

    expect(wsClient.currentState).toBe('reconnecting')
    await vi.advanceTimersByTimeAsync(1000)
    await flush()
    expect(FakeWebSocket.instances.length).toBeGreaterThan(1)
  })
})