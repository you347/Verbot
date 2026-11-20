/**
 * 本文件用途：PET-31（Wave7 Lane C）—— `useMotionPlayer` 的钉桩单测。
 * 依据契约：
 *   - doc/电子规划/p4/PET-Wave7-派发说明.md §1.2（clip schema/采样器，B 提供）、§1.3（player API 冻结）；
 *   - doc/电子规划/p4/cards/PET-31-MOTION-PLAYER.md 动作 6（fake now/raf 手动泵帧）。
 * 主要责任：
 *   1. play 门禁：未知 id → false 且 overlay 保持 null；reduced-motion → play 恒 false；
 *   2. 泵帧采样：overlay 恒等于 sample_clip(clip, now-start)，active=true；
 *   3. 结束：t≥duration_ms → active=false、overlay=null、rAF 停止；
 *   4. 打断：play(greet) 中途 play(nod) → overlay 切 nod、start 重置；
 *   5. stop/dispose → idle + 清 rAF（dispose 另摘 visibilitychange 监听）；
 *   6. document hidden 暂停不推进 t，恢复后从暂停点继续。
 * 说明：
 *   - 全程注入 fake now/raf/caf 手动泵帧，不依赖真 rAF / 真壳 / 真 document；
 *   - clip 用本文件自带的最小夹具（只含 §1.1 白名单键）传入 useMotionPlayer，
 *     不替 Lane B 实现 CLIPS，也不依赖其具体内容。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { useMotionPlayer, type MotionPlayerClock } from '@/components/pet/useMotionPlayer'
import { sample_clip, type MotionClip } from '@/components/pet/motionClips'

const FIXTURE_CLIPS: Record<string, MotionClip> = {
  greet: {
    id: 'greet',
    duration_ms: 100,
    tracks: {
      ParamAngleX: [
        { t: 0, v: 0, ease: 'linear' },
        { t: 100, v: 10, ease: 'linear' }
      ],
      ParamMouthForm: [
        { t: 0, v: 0, ease: 'linear' },
        { t: 100, v: 1, ease: 'linear' }
      ]
    }
  },
  nod: {
    id: 'nod',
    duration_ms: 80,
    tracks: {
      ParamAngleY: [
        { t: 0, v: 0, ease: 'linear' },
        { t: 80, v: -8, ease: 'linear' }
      ]
    }
  }
}

interface FakeHarness {
  clock: MotionPlayerClock
  advance(ms: number): void
  pump(): void
  pending(): number
}

/** fake 时钟 + 手动泵帧：pump 只跑当前排队的一批回调（等价一帧），帧内重排的留到下次 */
function make_harness(): FakeHarness {
  let now_ms = 0
  let next_handle = 1
  const queue = new Map<number, () => void>()
  return {
    clock: {
      now: () => now_ms,
      raf: (cb) => {
        const handle = next_handle++
        queue.set(handle, cb)
        return handle
      },
      caf: (handle) => {
        queue.delete(handle)
      }
    },
    advance(ms: number) {
      now_ms += ms
    },
    pump() {
      const batch = [...queue.values()]
      queue.clear()
      for (const cb of batch) cb()
    },
    pending: () => queue.size
  }
}

function make_player(clips: Record<string, MotionClip> = FIXTURE_CLIPS) {
  const harness = make_harness()
  const player = useMotionPlayer(clips, harness.clock)
  return { harness, player }
}

interface FakeDocument extends EventTarget {
  hidden: boolean
  visibilityState: string
}

function install_document(): FakeDocument {
  const doc = Object.assign(new EventTarget(), {
    hidden: false,
    visibilityState: 'visible'
  }) as FakeDocument
  Object.defineProperty(globalThis, 'document', { value: doc, configurable: true })
  return doc
}

function uninstall_document(): void {
  Reflect.deleteProperty(globalThis, 'document')
}

afterEach(() => {
  uninstall_document()
  vi.unstubAllGlobals()
})

describe('PET-31 · play 门禁', () => {
  it('未知 id → false，overlay 保持 null，不建帧', () => {
    const { harness, player } = make_player()

    expect(player.play('wave')).toBe(false)
    expect(player.active.value).toBe(false)
    expect(player.overlay.value).toBeNull()
    expect(harness.pending()).toBe(0)

    harness.advance(100)
    harness.pump()
    expect(player.overlay.value).toBeNull()
  })

  it('未知 id 不打断正在播放的 clip', () => {
    const { harness, player } = make_player()
    player.play('greet')
    harness.advance(20)
    harness.pump()
    const before = player.overlay.value
    expect(before).toEqual(sample_clip(FIXTURE_CLIPS.greet, 20))

    expect(player.play('wave')).toBe(false)
    expect(player.active.value).toBe(true)
    expect(player.overlay.value).toBe(before)
    expect(harness.pending()).toBe(1)
  })

  it('prefers-reduced-motion: reduce → play 恒 false，不演姿势', () => {
    vi.stubGlobal('window', {
      matchMedia: (query: string) => ({ matches: query === '(prefers-reduced-motion: reduce)' })
    })
    const { harness, player } = make_player()

    expect(player.play('greet')).toBe(false)
    expect(player.active.value).toBe(false)
    expect(player.overlay.value).toBeNull()
    expect(harness.pending()).toBe(0)
  })

  it('matchMedia 不匹配 reduce → 正常播放', () => {
    vi.stubGlobal('window', { matchMedia: () => ({ matches: false }) })
    const { harness, player } = make_player()

    expect(player.play('greet')).toBe(true)
    expect(player.active.value).toBe(true)
    expect(harness.pending()).toBe(1)
  })
})

describe('PET-31 · 泵帧采样', () => {
  it('play 后 overlay 随 t=sample_clip(clip,t) 变化，active=true', () => {
    const { harness, player } = make_player()

    expect(player.play('greet')).toBe(true)
    expect(player.active.value).toBe(true)
    expect(player.overlay.value).toBeNull()

    harness.pump()
    expect(player.overlay.value).toEqual(sample_clip(FIXTURE_CLIPS.greet, 0))
    expect(harness.pending()).toBe(1)

    harness.advance(40)
    harness.pump()
    expect(player.overlay.value).toEqual(sample_clip(FIXTURE_CLIPS.greet, 40))
    expect(player.active.value).toBe(true)
    expect(player.overlay.value!.ParamAngleX).toBeGreaterThan(
      sample_clip(FIXTURE_CLIPS.greet, 0).ParamAngleX
    )
  })

  it('t≥duration_ms → active=false、overlay=null、rAF 停止，且不复活', () => {
    const { harness, player } = make_player()
    player.play('greet')
    harness.pump()

    harness.advance(100)
    harness.pump()
    expect(player.active.value).toBe(false)
    expect(player.overlay.value).toBeNull()
    expect(harness.pending()).toBe(0)

    harness.advance(50)
    harness.pump()
    expect(player.overlay.value).toBeNull()
    expect(player.active.value).toBe(false)
  })
})

describe('PET-31 · 打断替换', () => {
  it('play(greet) 中途 play(nod) → overlay 切 nod、start 重置', () => {
    const { harness, player } = make_player()
    player.play('greet')
    harness.advance(30)
    harness.pump()
    expect(player.overlay.value).toEqual(sample_clip(FIXTURE_CLIPS.greet, 30))

    expect(player.play('nod')).toBe(true)
    expect(player.overlay.value).toBeNull()
    expect(player.active.value).toBe(true)
    expect(harness.pending()).toBe(1)

    harness.pump()
    expect(player.overlay.value).toEqual(sample_clip(FIXTURE_CLIPS.nod, 0))

    harness.advance(10)
    harness.pump()
    expect(player.overlay.value).toEqual(sample_clip(FIXTURE_CLIPS.nod, 10))
    expect(Object.keys(player.overlay.value!)).toEqual(['ParamAngleY'])
  })
})

describe('PET-31 · stop / dispose', () => {
  it('stop → idle + 清 rAF；之后可再次 play', () => {
    const { harness, player } = make_player()
    player.play('greet')
    harness.advance(20)
    harness.pump()

    player.stop()
    expect(player.active.value).toBe(false)
    expect(player.overlay.value).toBeNull()
    expect(harness.pending()).toBe(0)

    harness.advance(200)
    harness.pump()
    expect(player.overlay.value).toBeNull()

    expect(player.play('nod')).toBe(true)
    expect(player.active.value).toBe(true)
    expect(harness.pending()).toBe(1)
    harness.pump()
    expect(player.overlay.value).toEqual(sample_clip(FIXTURE_CLIPS.nod, 0))
  })

  it('dispose → idle + 清 rAF + 摘 visibilitychange 监听', () => {
    const doc = install_document()
    const add_spy = vi.spyOn(doc, 'addEventListener')
    const remove_spy = vi.spyOn(doc, 'removeEventListener')
    const { harness, player } = make_player()

    player.play('greet')
    expect(add_spy).toHaveBeenCalledWith('visibilitychange', expect.any(Function))
    harness.pump()
    expect(harness.pending()).toBe(1)

    player.dispose()
    expect(remove_spy).toHaveBeenCalledWith('visibilitychange', expect.any(Function))
    expect(player.active.value).toBe(false)
    expect(player.overlay.value).toBeNull()
    expect(harness.pending()).toBe(0)

    doc.hidden = true
    doc.dispatchEvent(new Event('visibilitychange'))
    expect(harness.pending()).toBe(0)

    player.dispose()
    expect(harness.pending()).toBe(0)
  })
})

describe('PET-31 · document hidden 暂停', () => {
  it('hidden 不推进 t/不采样，恢复后从暂停点继续', () => {
    const doc = install_document()
    const { harness, player } = make_player()
    player.play('greet')
    harness.advance(10)
    harness.pump()
    const before = player.overlay.value
    expect(before).toEqual(sample_clip(FIXTURE_CLIPS.greet, 10))
    expect(harness.pending()).toBe(1)

    doc.hidden = true
    doc.dispatchEvent(new Event('visibilitychange'))
    expect(harness.pending()).toBe(0)

    harness.advance(500)
    harness.pump()
    expect(player.overlay.value).toBe(before)
    expect(player.active.value).toBe(true)

    doc.hidden = false
    doc.dispatchEvent(new Event('visibilitychange'))
    expect(harness.pending()).toBe(1)

    harness.advance(10)
    harness.pump()
    expect(player.overlay.value).toEqual(sample_clip(FIXTURE_CLIPS.greet, 20))
    expect(player.active.value).toBe(true)
    player.dispose()
  })

  it('hidden 时 play：active=true 但不建帧，可见后从 t=0 起播', () => {
    const doc = install_document()
    doc.hidden = true
    const { harness, player } = make_player()

    expect(player.play('greet')).toBe(true)
    expect(player.active.value).toBe(true)
    expect(player.overlay.value).toBeNull()
    expect(harness.pending()).toBe(0)

    harness.advance(200)
    doc.hidden = false
    doc.dispatchEvent(new Event('visibilitychange'))
    expect(harness.pending()).toBe(1)

    harness.advance(10)
    harness.pump()
    expect(player.overlay.value).toEqual(sample_clip(FIXTURE_CLIPS.greet, 10))
    player.dispose()
  })
})