// @vitest-environment happy-dom
/**
 * 前端崩溃上报单测：脱敏、限流/去重、payload 形状、fetch 静默失败。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  __reset_crash_reporter_state_for_test,
  build_crash_payload,
  report_frontend_crash,
  sanitize_crash_text
} from '@/utils/crashReporter'

beforeEach(() => {
  __reset_crash_reporter_state_for_test()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('crashReporter · 脱敏与 payload', () => {
  it('遮蔽 JWT / Bearer / password / token / sk-* 并截断', () => {
    const raw =
      'Authorization: Bearer abc.def.ghi password=topsecret token=abc123 sk-1234567890abcdef ' +
      'eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyX2lkIjo1fQ.signature123 ' +
      'x'.repeat(5000)
    const cleaned = sanitize_crash_text(raw, 400)
    expect(cleaned).not.toContain('topsecret')
    expect(cleaned).not.toContain('abc123')
    expect(cleaned).not.toContain('sk-1234567890abcdef')
    expect(cleaned).not.toContain('eyJhbGciOiJIUzI1NiJ9')
    expect(cleaned.length).toBeLessThanOrEqual(420)
  })

  it('遮蔽公开渲染路径里的 capability token 与 ticket 参数', () => {
    const raw =
      '/api/v1/public-workspace/MToxMjM6MTc5.abcDEF123/index.html ' +
      '/api/v1/public-sites/deadbeef0123456789abcdef01234567 ' +
      'ws://localhost:8000/ws/agent_status?ticket=tkt-123456'
    const cleaned = sanitize_crash_text(raw)
    expect(cleaned).not.toContain('MToxMjM6MTc5.abcDEF123')
    expect(cleaned).not.toContain('deadbeef0123456789abcdef01234567')
    expect(cleaned).not.toContain('tkt-123456')
    expect(cleaned).toContain('/api/v1/public-workspace/<redacted-token>/index.html')
    expect(cleaned).toContain('/api/v1/public-sites/<redacted-token>')
  })

  it('payload 只含路径（不含 query）与 UA/时间戳', () => {
    window.history.replaceState({}, '', '/dashboard?token=secret#frag')
    const payload = build_crash_payload('window_onerror', 'boom token=abc', 'stack password=x')
    expect(payload.route).toBe('/dashboard')
    expect(payload.message).not.toContain('abc')
    expect(payload.stack).not.toContain('password=x')
    expect(payload.source).toBe('window_onerror')
    expect(payload.occurred_at).toMatch(/^\d{4}-\d{2}-\d{2}T/)
  })
})

describe('crashReporter · 上报与限流', () => {
  it('POST 到 Java /api/v1/telemetry/crash 且携带 CSRF 头', async () => {
    const fetch_mock = vi.fn(async () => new Response(JSON.stringify({ code: 200 }), { status: 200 }))
    const ok = await report_frontend_crash(
      'window_onerror',
      new Error('boom token=secret'),
      '',
      fetch_mock as unknown as typeof fetch
    )
    expect(ok).toBe(true)
    expect(fetch_mock).toHaveBeenCalledTimes(1)
    const [url, init] = fetch_mock.mock.calls[0] as unknown as [string, RequestInit]
    expect(url).toContain('/api/v1/telemetry/crash')
    expect((init.headers as Record<string, string>)['X-Verbot-CSRF']).toBe('1')
    expect(init.credentials).toBe('omit')
    const body = JSON.parse(String(init.body))
    expect(body.message).not.toContain('secret')
  })

  it('同消息 10 秒内去重；每分钟最多 8 条', async () => {
    const fetch_mock = vi.fn(async () => new Response(null, { status: 200 }))
    const f = fetch_mock as unknown as typeof fetch
    await report_frontend_crash('window_onerror', new Error('same'), '', f)
    await report_frontend_crash('window_onerror', new Error('same'), '', f)
    expect(fetch_mock).toHaveBeenCalledTimes(1)

    for (let i = 0; i < 20; i++) {
      await report_frontend_crash('window_onerror', new Error(`unique-${i}`), '', f)
    }
    expect(fetch_mock.mock.calls.length).toBeLessThanOrEqual(8)
  })

  it('fetch 抛错时静默返回 false', async () => {
    const fetch_mock = vi.fn(async () => {
      throw new Error('network down')
    })
    const ok = await report_frontend_crash(
      'unhandled_rejection',
      new Error('boom'),
      '',
      fetch_mock as unknown as typeof fetch
    )
    expect(ok).toBe(false)
  })
})
