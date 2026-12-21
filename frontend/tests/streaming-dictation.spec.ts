// @vitest-environment happy-dom
/**
 * 本文件用途：聊天听写（useDictation）与流式语音共用工具（voiceStream）的单测。
 * 依据：聊天听写与语音页流式识别改造方案（第七节测试方案）。
 * 覆盖：
 *   - 开始听写建立 WebSocket 并实时上行 PCM；
 *   - asr_partial 实时更新（按 seq 去重）；
 *   - asr_final / commit 终稿只触发一次文本插入；
 *   - Esc 取消不插入文本、取消后旧回调失效；
 *   - 连接失败恢复 idle、asr_error 显示错误；
 *   - 停止后等待终稿超时用已收 partial 收口；
 *   - 组件卸载关闭连接并释放麦克风；
 *   - 60 秒上限自动停止；
 *   - 静态门禁：两个入口不再调用整段 POST /api/v1/voice/asr。
 */
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { effectScope } from 'vue'

const audio_mock = vi.hoisted(() => ({
  frame_callback: null as ((frame: ArrayBuffer) => void) | null,
  pcm_start_count: 0,
  pcm_stop_count: 0
}))

vi.mock('@/api/request', () => ({
  getToken: () => 'test-token'
}))

vi.mock('@/api/wsTicket', () => ({
  fetchVoiceTicket: vi.fn(async () => ({ ticket: 'voice-ticket-test', expires_in: 60 }))
}))

vi.mock('@/utils/audio', () => ({
  MAX_RECORDING_MS: 60_000,
  create_pcm_streamer: vi.fn(
    async (_stream: MediaStream, on_frame: (frame: ArrayBuffer) => void) => {
      audio_mock.pcm_start_count += 1
      audio_mock.frame_callback = on_frame
      return {
        sample_rate: 16000,
        stop: vi.fn(async () => {
          audio_mock.pcm_stop_count += 1
        })
      }
    }
  )
}))

import { useDictation } from '@/composables/useDictation'
import { createVoiceStream, type VoiceStreamSession } from '@/utils/voiceStream'

/** 模拟浏览器 WebSocket（只实现本工具用到的字段） */
class FakeWebSocket {
  static instances: FakeWebSocket[] = []

  url: string
  readyState = 0
  onopen: ((event: Event) => void) | null = null
  onmessage: ((event: MessageEvent) => void) | null = null
  onerror: ((event: Event) => void) | null = null
  onclose: ((event: CloseEvent) => void) | null = null
  sent: Array<string | ArrayBuffer> = []
  client_closed = false

  constructor(url: string) {
    this.url = url
    FakeWebSocket.instances.push(this)
  }

  send(data: string | ArrayBuffer): void {
    this.sent.push(data)
  }

  close(): void {
    this.client_closed = true
    this.readyState = 3
  }

  trigger_open(): void {
    this.readyState = 1
    this.onopen?.(new Event('open'))
  }

  trigger_message(payload: unknown): void {
    this.onmessage?.({ data: JSON.stringify(payload) } as MessageEvent)
  }

  trigger_error(): void {
    this.onerror?.(new Event('error'))
  }

  trigger_remote_close(): void {
    this.readyState = 3
    this.onclose?.(new Event('close') as CloseEvent)
  }
}

function latest_socket(): FakeWebSocket {
  const socket = FakeWebSocket.instances[FakeWebSocket.instances.length - 1]
  if (!socket) throw new Error('no websocket created')
  return socket
}

/** 清空微任务队列（让 getUserMedia / connect / finish 的 promise 链推进） */
async function flush_microtasks(): Promise<void> {
  for (let i = 0; i < 12; i += 1) await Promise.resolve()
}

function make_media(): { media: MediaStream; track_stop: ReturnType<typeof vi.fn> } {
  const track_stop = vi.fn()
  const track = { stop: track_stop, kind: 'audio' } as unknown as MediaStreamTrack
  const media = {
    getTracks: () => [track]
  } as unknown as MediaStream
  return { media, track_stop }
}

function install_get_user_media(media: MediaStream): ReturnType<typeof vi.fn> {
  const get_user_media = vi.fn(async () => media)
  Object.defineProperty(navigator, 'mediaDevices', {
    value: { getUserMedia: get_user_media },
    configurable: true,
    writable: true
  })
  return get_user_media
}

/** 启动听写并推进到 recording（返回句柄与当前 socket） */
async function start_dictation(on_final?: (text: string) => void) {
  const scope = effectScope()
  const finals: string[] = []
  const dictation = scope.run(
    () =>
      useDictation({
        on_final: (text) => {
          finals.push(text)
          on_final?.(text)
        }
      })
  )!
  const start_promise = dictation.start()
  await flush_microtasks()
  const socket = latest_socket()
  socket.trigger_open()
  await start_promise
  return { scope, dictation, socket, finals }
}

describe('useDictation 流式听写状态机', () => {
  beforeEach(() => {
    FakeWebSocket.instances = []
    audio_mock.frame_callback = null
    audio_mock.pcm_start_count = 0
    audio_mock.pcm_stop_count = 0
    vi.stubGlobal('WebSocket', FakeWebSocket)
    // 测试环境不驱动真实电平动画
    Object.defineProperty(window, 'AudioContext', {
      value: undefined,
      configurable: true,
      writable: true
    })
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('开始听写后建立 WebSocket、实时发送 PCM 分片并刷新 partial', async () => {
    const { media, track_stop } = make_media()
    const get_user_media = install_get_user_media(media)
    const { scope, dictation, socket } = await start_dictation()

    expect(get_user_media).toHaveBeenCalledTimes(1)
    expect(FakeWebSocket.instances).toHaveLength(1)
    expect(socket.url).toContain('/ws/voice_stream?ticket=voice-ticket-test&session_id=')
    expect(socket.url).not.toContain('test-token')
    expect(dictation.phase.value).toBe('recording')
    expect(audio_mock.pcm_start_count).toBe(1)

    // 采集回调 → WebSocket 二进制上行
    const frame = new ArrayBuffer(1024)
    audio_mock.frame_callback?.(frame)
    expect(socket.sent).toContain(frame)

    // partial 按 seq 实时累积；重复 / 乱序 seq 被丢弃
    socket.trigger_message({ type: 'asr_partial', data: { text: '你好', seq: 1 } })
    expect(dictation.partial.value).toBe('你好')
    socket.trigger_message({ type: 'asr_partial', data: { text: '世界', seq: 2 } })
    expect(dictation.partial.value).toBe('你好世界')
    socket.trigger_message({ type: 'asr_partial', data: { text: '重复', seq: 2 } })
    expect(dictation.partial.value).toBe('你好世界')

    // 听写中不触发插入；只有停止才交付一次
    expect(dictation.is_active.value).toBe(true)
    expect(track_stop).not.toHaveBeenCalled()
    scope.stop()
  })

  it('停止后 commit → 等待 asr_final → 只插入一次终稿，并释放麦克风', async () => {
    const { media, track_stop } = make_media()
    install_get_user_media(media)
    const { scope, dictation, socket, finals } = await start_dictation()

    socket.trigger_message({ type: 'asr_partial', data: { text: '帮我写', seq: 1 } })
    const stop_promise = dictation.stop()
    expect(dictation.phase.value).toBe('uploading')
    await flush_microtasks()

    // commit 已发出
    expect(socket.sent).toContain(JSON.stringify({ type: 'commit' }))
    // 等终稿超时前服务端返回 final
    socket.trigger_message({ type: 'asr_final', data: { text: '帮我写周报' } })
    await stop_promise

    expect(finals).toEqual(['帮我写周报'])
    expect(dictation.phase.value).toBe('idle')
    expect(dictation.partial.value).toBe('')
    expect(track_stop).toHaveBeenCalledTimes(1)
    expect(audio_mock.pcm_stop_count).toBe(1)
    expect(socket.client_closed).toBe(true)
    scope.stop()
  })

  it('录音中服务端 VAD 先断句的终稿会累积，停止后与末句一起交付一次', async () => {
    const { media } = make_media()
    install_get_user_media(media)
    const { scope, dictation, socket, finals } = await start_dictation()

    socket.trigger_message({ type: 'asr_partial', data: { text: '第一句', seq: 1 } })
    socket.trigger_message({ type: 'asr_final', data: { text: '第一句。' } })
    expect(finals).toEqual([])
    expect(dictation.partial.value).toBe('第一句。')

    socket.trigger_message({ type: 'asr_partial', data: { text: '第二句', seq: 2 } })
    expect(dictation.partial.value).toBe('第一句。第二句')

    // 停止时对进行中的末句 commit，等末句终稿后整轮交付一次
    const stop_promise = dictation.stop()
    await flush_microtasks()
    expect(socket.sent).toContain(JSON.stringify({ type: 'commit' }))
    socket.trigger_message({ type: 'asr_final', data: { text: '第二句。' } })
    await stop_promise
    expect(finals).toEqual(['第一句。第二句。'])
    expect(dictation.phase.value).toBe('idle')
    scope.stop()
  })

  it('Esc 取消：释放麦克风、关闭连接、清空临时文本且不插入文字', async () => {
    const { media, track_stop } = make_media()
    install_get_user_media(media)
    const { scope, dictation, socket, finals } = await start_dictation()

    socket.trigger_message({ type: 'asr_partial', data: { text: '不要插入', seq: 1 } })
    // 记录旧连接的消息回调，取消后即使仍被触发也不能回写
    const stale_onmessage = socket.onmessage
    dictation.cancel()

    expect(dictation.phase.value).toBe('idle')
    expect(dictation.partial.value).toBe('')
    expect(socket.client_closed).toBe(true)
    expect(track_stop).toHaveBeenCalledTimes(1)
    expect(audio_mock.pcm_stop_count).toBe(1)

    stale_onmessage?.({ data: JSON.stringify({ type: 'asr_partial', data: { text: '迟到文本', seq: 2 } }) } as MessageEvent)
    expect(dictation.partial.value).toBe('')
    expect(finals).toEqual([])
    scope.stop()
  })

  it('连接失败：恢复 idle 并显示可见错误，释放麦克风', async () => {
    const { media, track_stop } = make_media()
    install_get_user_media(media)
    const scope = effectScope()
    const dictation = scope.run(() => useDictation({ on_final: () => undefined }))!
    const start_promise = dictation.start()
    await flush_microtasks()

    const socket = latest_socket()
    socket.trigger_error()
    await start_promise

    expect(dictation.phase.value).toBe('idle')
    expect(dictation.error.value).toContain('无法连接语音服务')
    expect(track_stop).toHaveBeenCalledTimes(1)
    scope.stop()
  })

  it('服务端 asr_error：显示错误并复位 idle、关闭连接', async () => {
    const { media, track_stop } = make_media()
    install_get_user_media(media)
    const { scope, dictation, socket } = await start_dictation()

    socket.trigger_message({ type: 'asr_error', data: { message: '识别服务繁忙' } })

    expect(dictation.phase.value).toBe('idle')
    expect(dictation.error.value).toContain('识别服务繁忙')
    expect(dictation.partial.value).toBe('')
    expect(track_stop).toHaveBeenCalledTimes(1)
    expect(socket.client_closed).toBe(true)
    scope.stop()
  })

  it('停止后等待终稿超时：用已收到的 partial 收口，不永久等待', async () => {
    vi.useFakeTimers()
    const { media } = make_media()
    install_get_user_media(media)
    const { scope, dictation, socket, finals } = await start_dictation()

    socket.trigger_message({ type: 'asr_partial', data: { text: '超时收口', seq: 1 } })
    const stop_promise = dictation.stop()
    await flush_microtasks()
    // 服务端始终不回 final：推进 4 秒等待终稿超时
    await vi.advanceTimersByTimeAsync(4000)
    await stop_promise

    expect(finals).toEqual(['超时收口'])
    expect(dictation.phase.value).toBe('idle')
    expect(socket.client_closed).toBe(true)
    scope.stop()
  })

  it('组件卸载（scope.stop）关闭连接并释放麦克风', async () => {
    const { media, track_stop } = make_media()
    install_get_user_media(media)
    const { scope, dictation, socket } = await start_dictation()
    socket.trigger_message({ type: 'asr_partial', data: { text: '卸载前', seq: 1 } })

    scope.stop()

    expect(dictation.phase.value).toBe('idle')
    expect(dictation.partial.value).toBe('')
    expect(socket.client_closed).toBe(true)
    expect(track_stop).toHaveBeenCalledTimes(1)
    expect(audio_mock.pcm_stop_count).toBe(1)
  })

  it('60 秒上限自动停止并交付', async () => {
    vi.useFakeTimers()
    const { media, track_stop } = make_media()
    install_get_user_media(media)
    const { scope, dictation, socket, finals } = await start_dictation()

    socket.trigger_message({ type: 'asr_partial', data: { text: '到点自动停', seq: 1 } })
    await vi.advanceTimersByTimeAsync(60_000)
    await flush_microtasks()
    // 自动 stop 后等待终稿 4 秒超时收口
    await vi.advanceTimersByTimeAsync(4000)
    await flush_microtasks()

    expect(finals).toEqual(['到点自动停'])
    expect(dictation.phase.value).toBe('idle')
    expect(track_stop).toHaveBeenCalledTimes(1)
    expect(socket.client_closed).toBe(true)
    scope.stop()
  })
})

describe('voiceStream 共用工具', () => {
  beforeEach(() => {
    FakeWebSocket.instances = []
    vi.stubGlobal('WebSocket', FakeWebSocket)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('解析 partial/final/error 并按 seq 去重，close 后清空回调', async () => {
    const partials: string[] = []
    const finals: string[] = []
    const errors: string[] = []
    const session: VoiceStreamSession = createVoiceStream({
      on_partial: (_delta, full) => partials.push(full),
      on_final: (text) => finals.push(text),
      on_error: (message) => errors.push(message)
    })
    const connect_promise = session.connect()
    await Promise.resolve()
    const socket = latest_socket()
    socket.trigger_open()
    expect(await connect_promise).toEqual({ ok: true })
    expect(session.state).toBe('open')

    socket.trigger_message({ type: 'asr_partial', data: { text: '甲', seq: 1 } })
    socket.trigger_message({ type: 'asr_partial', data: { text: '乙', seq: 2 } })
    socket.trigger_message({ type: 'asr_partial', data: { text: '旧包', seq: 1 } })
    expect(partials).toEqual(['甲', '甲乙'])
    expect(session.get_partial()).toBe('甲乙')

    socket.trigger_message({ type: 'asr_final', data: { text: '甲乙。' } })
    expect(finals).toEqual(['甲乙。'])
    expect(session.get_partial()).toBe('')

    socket.trigger_message({ type: 'asr_error', data: { message: '通道异常' } })
    expect(errors).toEqual(['通道异常'])

    session.close()
    expect(socket.client_closed).toBe(true)
    expect(socket.sent).toContain(JSON.stringify({ type: 'close' }))
    expect(session.state).toBe('closed')
    // close 后旧消息不再触发回调
    socket.trigger_message({ type: 'asr_partial', data: { text: '迟到', seq: 9 } })
    expect(partials).toEqual(['甲', '甲乙'])
  })

  it('异常断线在无 finish 等待时触发 on_remote_close', async () => {
    const remote_closes: number[] = []
    const session = createVoiceStream({
      on_remote_close: () => remote_closes.push(1)
    })
    const connect_promise = session.connect()
    await Promise.resolve()
    const socket = latest_socket()
    socket.trigger_open()
    await connect_promise

    socket.trigger_remote_close()
    expect(remote_closes).toHaveLength(1)
    expect(session.state).toBe('closed')
    expect(session.is_open()).toBe(false)
  })
})

describe('静态门禁：两个入口不再走整段录音 / HTTP 识别', () => {
  const DICTATION_SRC = readFileSync('src/composables/useDictation.ts', 'utf8')
  const VOICE_SRC = readFileSync('src/views/Voice.vue', 'utf8')
  const COMPOSER_SRC = readFileSync('src/components/workbench/ComposerBar.vue', 'utf8')

  it('useDictation 使用流式 WebSocket，不再整段录音 / 上传 / HTTP 识别', () => {
    expect(DICTATION_SRC).toContain('createVoiceStream')
    expect(DICTATION_SRC).toContain('create_pcm_streamer')
    expect(DICTATION_SRC).not.toContain('MediaRecorder')
    expect(DICTATION_SRC).not.toContain('blob_to_wav_16k_mono')
    expect(DICTATION_SRC).not.toContain('encode_base64')
    expect(DICTATION_SRC).not.toContain('recognizeSpeech')
  })

  it('Voice.vue 删除双模式与打字机，始终使用流式识别', () => {
    expect(VOICE_SRC).toContain('createVoiceStream')
    expect(VOICE_SRC).toContain('create_pcm_streamer')
    expect(VOICE_SRC).toContain('按住说话，识别结果实时显示')
    expect(VOICE_SRC).toContain('正在聆听并实时识别…')
    expect(VOICE_SRC).toContain('正在完成识别…')
    expect(VOICE_SRC).not.toContain('streaming_enabled')
    expect(VOICE_SRC).not.toContain('MediaRecorder')
    expect(VOICE_SRC).not.toContain('recognizeSpeech')
    expect(VOICE_SRC).not.toContain('typewriter_text')
    expect(VOICE_SRC).not.toContain('recorded_chunks')
    expect(VOICE_SRC).not.toContain('send_asr')
  })

  it('ComposerBar 灰字区展示真实 partial / 听写状态文案', () => {
    expect(COMPOSER_SRC).toContain('正在听写…')
    expect(COMPOSER_SRC).toContain('正在完成识别…')
    expect(COMPOSER_SRC).toContain('dictation_ghost')
  })
})
