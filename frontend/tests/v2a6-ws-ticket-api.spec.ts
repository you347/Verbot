// @vitest-environment node
/**
 * 本文件用途：V2-A6 `frontend/src/api/wsTicket.ts` 契约门禁。
 * 覆盖：POST /api/v1/ws-ticket（silent）、响应 data 校验、空 ticket 抛错。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { http } from '@/api/request'
import { fetchVoiceTicket, fetchWsTicket } from '@/api/wsTicket'

afterEach(() => {
  vi.restoreAllMocks()
})

describe('V2-A6 fetchWsTicket', () => {
  it('POST /api/v1/ws-ticket（silent），返回 ticket/expires_in', async () => {
    const spy = vi.spyOn(http, 'post').mockResolvedValue({ ticket: 'tk-1', expires_in: 60 })
    await expect(fetchWsTicket()).resolves.toEqual({ ticket: 'tk-1', expires_in: 60 })
    expect(spy).toHaveBeenCalledWith('/api/v1/ws-ticket', undefined, { silent: true })
  })

  it('响应缺少 ticket 时抛错（不把空票放进 URL）', async () => {
    vi.spyOn(http, 'post').mockResolvedValue({ ticket: '   ', expires_in: 60 })
    await expect(fetchWsTicket()).rejects.toThrow('服务端未返回有效的 WS ticket')
  })

  it('expires_in 非法时归零（仅展示用途，不参与鉴权判断）', async () => {
    vi.spyOn(http, 'post').mockResolvedValue({ ticket: 'tk-1', expires_in: 'oops' })
    await expect(fetchWsTicket()).resolves.toEqual({ ticket: 'tk-1', expires_in: 0 })
  })

  it('语音独立短票走 POST /api/v1/voice-ticket（silent），空票抛错', async () => {
    const spy = vi
      .spyOn(http, 'post')
      .mockResolvedValue({ ticket: 'voice-tk', expires_in: 60 })
    await expect(fetchVoiceTicket()).resolves.toEqual({ ticket: 'voice-tk', expires_in: 60 })
    expect(spy).toHaveBeenCalledWith('/api/v1/voice-ticket', undefined, { silent: true })

    vi.spyOn(http, 'post').mockResolvedValue({ ticket: ' ', expires_in: 60 })
    await expect(fetchVoiceTicket()).rejects.toThrow('服务端未返回有效的语音短票')
  })
})