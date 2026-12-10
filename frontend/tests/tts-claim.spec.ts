/**
 * 本文件用途：跨页面 TTS 播报去重（utils/ttsClaim）单测。
 * 覆盖：并发认领只有一个页面胜出、TTL 内重复认领被拒、不同指纹互不影响、
 *       storage 不可用时放行。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { claim_tts_playback, tts_event_fingerprint } from '@/utils/ttsClaim'

class MemoryStorage implements Storage {
  private map = new Map<string, string>()
  get length(): number {
    return this.map.size
  }
  clear(): void {
    this.map.clear()
  }
  getItem(key: string): string | null {
    return this.map.get(key) ?? null
  }
  key(index: number): string | null {
    return [...this.map.keys()][index] ?? null
  }
  removeItem(key: string): void {
    this.map.delete(key)
  }
  setItem(key: string, value: string): void {
    this.map.set(key, value)
  }
}

function fingerprint(text = '任务完成，请查看结果'): string {
  return tts_event_fingerprint(1, 'session-1', 'done', text)
}

describe('ttsClaim · 跨页面播报去重', () => {
  it('两个页面并发认领同一请求：只有一个胜出', async () => {
    const storage = new MemoryStorage()
    const results = await Promise.all([
      claim_tts_playback(fingerprint(), { storage, wait_ms: 20 }),
      claim_tts_playback(fingerprint(), { storage, wait_ms: 20 })
    ])
    expect(results.filter(Boolean)).toHaveLength(1)
  })

  it('TTL 内重复认领被拒，超过 TTL 后可再次播报', async () => {
    const storage = new MemoryStorage()
    const now = 1_000_000
    await expect(
      claim_tts_playback(fingerprint(), { storage, now: () => now, wait_ms: 0 })
    ).resolves.toBe(true)
    await expect(
      claim_tts_playback(fingerprint(), { storage, now: () => now + 100, wait_ms: 0 })
    ).resolves.toBe(false)
    await expect(
      claim_tts_playback(fingerprint(), { storage, now: () => now + 5000, wait_ms: 0 })
    ).resolves.toBe(true)
  })

  it('不同文本/会话的播报互不影响', async () => {
    const storage = new MemoryStorage()
    await expect(
      claim_tts_playback(fingerprint('A'), { storage, now: () => 1000, wait_ms: 0 })
    ).resolves.toBe(true)
    await expect(
      claim_tts_playback(fingerprint('B'), { storage, now: () => 1000, wait_ms: 0 })
    ).resolves.toBe(true)
    await expect(
      claim_tts_playback(tts_event_fingerprint(1, 'session-2', 'done', 'A'), {
        storage,
        now: () => 1000,
        wait_ms: 0
      })
    ).resolves.toBe(true)
  })

  it('storage 不可用（隐私模式）时放行，不阻断播报', async () => {
    await expect(
      claim_tts_playback(fingerprint(), { storage: null, wait_ms: 0 })
    ).resolves.toBe(true)
  })

  it('tts store 消费 tts_request 前先做跨页认领（源码门禁）', () => {
    const source = readFileSync(new URL('../src/stores/tts.ts', import.meta.url), 'utf8')
    expect(source).toContain('claim_tts_playback(fingerprint)')
    expect(source).toContain('tts_event_fingerprint(')
  })
})
