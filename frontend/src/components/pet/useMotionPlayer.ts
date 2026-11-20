/**
 * 本文件用途：PET-31（Wave7 Lane C）—— 动作时间线 runner。
 * 把 B 的 MotionClip 随真实时间采样成 overlay（Record<string, number>|null），供 VoiceAvatar（Lane A）消费；
 * 同时暴露 active 给 gaze 门控。runner 独立于 avatar frame，自有 rAF。
 * 依据：doc/电子规划/p4/PET-Wave7-派发说明.md §1.3（API 冻结）
 *   / doc/电子规划/p4/cards/PET-31-MOTION-PLAYER.md 动作 1-6。
 * 边界：
 *   - 不 import 任何 .vue / 组件（D 负责集成），只 import vue 的 ref 与 motionClips（B 冻结 schema）；
 *   - 不实现 clips 内容 / 采样器（Lane B 的 motionClips.ts），不碰物理输出参数（§1.1 禁表）；
 *   - 时钟与调度可注入（now/raf/caf），单测手动泵帧，不依赖真 rAF；
 *   - prefers-reduced-motion: reduce 时 play 恒 false（不演姿势）；
 *   - document hidden 暂停（不推进 t），可见后从暂停点继续；dispose 清 rAF 并置 idle。
 */
import { ref, type Ref } from 'vue'
import { CLIPS, sample_clip, type MotionClip } from './motionClips'

export interface MotionPlayer {
  active: Ref<boolean>
  overlay: Ref<Record<string, number> | null>
  play(id: string): boolean
  stop(): void
  dispose(): void
}

export interface MotionPlayerClock {
  now?: () => number
  raf?: (cb: () => void) => number
  caf?: (handle: number) => void
}

const REDUCED_MOTION_QUERY = '(prefers-reduced-motion: reduce)'

function prefers_reduced_motion(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia(REDUCED_MOTION_QUERY).matches
  )
}

function get_document(): Document | null {
  return typeof document === 'undefined' ? null : document
}

export function useMotionPlayer(
  clips: Record<string, MotionClip> = CLIPS,
  clock: MotionPlayerClock = {}
): MotionPlayer {
  const now = clock.now ?? (() => performance.now())
  const raf = clock.raf ?? ((cb: () => void) => requestAnimationFrame(cb))
  const caf = clock.caf ?? ((handle: number) => cancelAnimationFrame(handle))

  const active = ref(false)
  const overlay = ref<Record<string, number> | null>(null)

  let clip: MotionClip | null = null
  let start = 0
  let handle: number | null = null
  let paused = false
  let paused_at = 0
  let listening_doc: Document | null = null

  function cancel_frame(): void {
    if (handle !== null) {
      caf(handle)
      handle = null
    }
  }

  function schedule_frame(): void {
    handle = raf(frame)
  }

  function idle(): void {
    cancel_frame()
    active.value = false
    overlay.value = null
    clip = null
    paused = false
  }

  function on_visibility(): void {
    const doc = get_document()
    if (!doc) return
    if (doc.hidden) {
      if (active.value && !paused) {
        paused = true
        paused_at = now()
        cancel_frame()
      }
    } else if (paused) {
      // 把隐藏时长从时间轴上整体后移，恢复后 t 从暂停点继续
      paused = false
      start += now() - paused_at
      if (active.value && handle === null) schedule_frame()
    }
  }

  function listen(doc: Document): void {
    if (listening_doc === doc) return
    unlisten()
    doc.addEventListener('visibilitychange', on_visibility)
    listening_doc = doc
  }

  function unlisten(): void {
    if (!listening_doc) return
    listening_doc.removeEventListener('visibilitychange', on_visibility)
    listening_doc = null
  }

  function frame(): void {
    handle = null
    const current = clip
    if (!current) return
    const t = now() - start
    overlay.value = sample_clip(current, t)
    if (t >= current.duration_ms) {
      idle()
      return
    }
    schedule_frame()
  }

  function play(id: string): boolean {
    const next = clips[id]
    if (!next) return false
    if (prefers_reduced_motion()) return false

    const doc = get_document()
    if (doc) listen(doc)
    cancel_frame()
    clip = next
    start = now()
    overlay.value = null
    active.value = true
    paused = false
    if (doc?.hidden) {
      paused = true
      paused_at = start
      return true
    }
    schedule_frame()
    return true
  }

  function stop(): void {
    idle()
  }

  function dispose(): void {
    idle()
    unlisten()
  }

  return { active, overlay, play, stop, dispose }
}