/**
 * 点击与指针反馈指令集（"明显有手感"）
 *
 * 设计原则：手感来自"立刻响应 + 有物理量"，不是弹跳花活。
 *   - 所有位移 ≤ 8px，所有时长 ≤ 320ms；
 *   - 全部走 CSS 变量驱动，避免 JS 直写 transform 与 :active 打架；
 *   - prefers-reduced-motion 下全部降级为无动效。
 *
 * 用法：
 *   <button v-ripple class="btn btn-primary">创建任务</button>
 *   <button v-magnetic="7">…</button>
 *   <div v-tilt="5">…</div>
 *   <div v-glow>…</div>
 */

import type { Directive } from 'vue'

type Cleanup = () => void

const prefersReduced = (): boolean =>
  typeof window !== 'undefined' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

/**
 * 把清理函数挂在元素上，unmounted 时统一执行。
 *
 * 必须是"数组"而不是单个函数：同一个元素常常同时挂 v-tilt 与 v-glow，
 * 若后挂的指令覆盖前者，前者的 pointermove 监听会被提前移除（倾斜静默失效）。
 */
interface FxHost {
  __fxCleanups?: Cleanup[]
}

function setCleanup(el: HTMLElement, fn: Cleanup): void {
  const host = el as unknown as FxHost
  if (!host.__fxCleanups) host.__fxCleanups = []
  host.__fxCleanups.push(fn)
}

function runCleanup(el: HTMLElement): void {
  const host = el as unknown as FxHost
  host.__fxCleanups?.forEach((fn) => fn())
  delete host.__fxCleanups
}

/* ---------------------------------------------------------------- ripple */
/** 点击涟漪：从指针落点扩散一圈，像墨点落在纸上 */
export const vRipple: Directive<HTMLElement> = {
  mounted(el) {
    el.classList.add('fx-ripple-host')

    const onDown = (e: PointerEvent): void => {
      if (prefersReduced()) return
      const rect = el.getBoundingClientRect()
      const size = Math.max(rect.width, rect.height) * 2.4
      const ink = document.createElement('span')
      ink.className = 'fx-ripple'
      ink.style.width = `${size}px`
      ink.style.height = `${size}px`
      ink.style.left = `${e.clientX - rect.left - size / 2}px`
      ink.style.top = `${e.clientY - rect.top - size / 2}px`
      el.appendChild(ink)
      ink.addEventListener('animationend', () => ink.remove(), { once: true })
    }

    el.addEventListener('pointerdown', onDown)
    setCleanup(el, () => el.removeEventListener('pointerdown', onDown))
  },
  unmounted: runCleanup,
}

/* -------------------------------------------------------------- magnetic */
/** 磁吸：指针在元素内时，元素朝指针偏移一点（上限 strength px） */
export const vMagnetic: Directive<HTMLElement, number | undefined> = {
  mounted(el, binding) {
    const strength = binding.value ?? 6
    el.classList.add('fx-magnetic')

    const onMove = (e: PointerEvent): void => {
      if (prefersReduced()) return
      const r = el.getBoundingClientRect()
      const nx = (e.clientX - r.left - r.width / 2) / (r.width / 2)
      const ny = (e.clientY - r.top - r.height / 2) / (r.height / 2)
      el.style.setProperty('--fx-mx', `${(nx * strength).toFixed(2)}px`)
      el.style.setProperty('--fx-my', `${(ny * strength).toFixed(2)}px`)
    }
    const onLeave = (): void => {
      el.style.setProperty('--fx-mx', '0px')
      el.style.setProperty('--fx-my', '0px')
    }

    el.addEventListener('pointermove', onMove)
    el.addEventListener('pointerleave', onLeave)
    setCleanup(el, () => {
      el.removeEventListener('pointermove', onMove)
      el.removeEventListener('pointerleave', onLeave)
    })
  },
  unmounted: runCleanup,
}

/* ------------------------------------------------------------------ tilt */
/** 3D 倾斜：卡片朝指针轻微翻转（角度上限 deg），松开回正 */
export const vTilt: Directive<HTMLElement, number | undefined> = {
  mounted(el, binding) {
    const max = binding.value ?? 3
    el.classList.add('fx-tilt')

    const onMove = (e: PointerEvent): void => {
      if (prefersReduced()) return
      const r = el.getBoundingClientRect()
      const nx = (e.clientX - r.left) / r.width - 0.5
      const ny = (e.clientY - r.top) / r.height - 0.5
      el.style.setProperty('--fx-ry', `${(nx * max * 2).toFixed(2)}deg`)
      el.style.setProperty('--fx-rx', `${(-ny * max * 2).toFixed(2)}deg`)
      el.style.setProperty('--fx-gx', `${((nx + 0.5) * 100).toFixed(1)}%`)
      el.style.setProperty('--fx-gy', `${((ny + 0.5) * 100).toFixed(1)}%`)
    }
    const onLeave = (): void => {
      el.style.setProperty('--fx-ry', '0deg')
      el.style.setProperty('--fx-rx', '0deg')
    }

    el.addEventListener('pointermove', onMove)
    el.addEventListener('pointerleave', onLeave)
    setCleanup(el, () => {
      el.removeEventListener('pointermove', onMove)
      el.removeEventListener('pointerleave', onLeave)
    })
  },
  unmounted: runCleanup,
}

/* ------------------------------------------------------------------ glow */
/** 光标光斑：一圈很淡的蓝光跟着指针在表面内侧走 */
export const vGlow: Directive<HTMLElement> = {
  mounted(el) {
    el.classList.add('fx-glow')

    const onMove = (e: PointerEvent): void => {
      if (prefersReduced()) return
      const r = el.getBoundingClientRect()
      el.style.setProperty('--fx-gx', `${(((e.clientX - r.left) / r.width) * 100).toFixed(1)}%`)
      el.style.setProperty('--fx-gy', `${(((e.clientY - r.top) / r.height) * 100).toFixed(1)}%`)
    }
    el.addEventListener('pointermove', onMove)
    setCleanup(el, () => el.removeEventListener('pointermove', onMove))
  },
  unmounted: runCleanup,
}

/* ----------------------------------------------------------------- press */
/** 按下时给父级加 .is-pressed，便于整行/整卡做联动反馈 */
export const vPress: Directive<HTMLElement> = {
  mounted(el) {
    const onDown = (): void => el.classList.add('is-pressed')
    const onUp = (): void => el.classList.remove('is-pressed')
    el.addEventListener('pointerdown', onDown)
    el.addEventListener('pointerup', onUp)
    el.addEventListener('pointerleave', onUp)
    el.addEventListener('pointercancel', onUp)
    setCleanup(el, () => {
      el.removeEventListener('pointerdown', onDown)
      el.removeEventListener('pointerup', onUp)
      el.removeEventListener('pointerleave', onUp)
      el.removeEventListener('pointercancel', onUp)
    })
  },
  unmounted: runCleanup,
}

/** 全局注册入口 */
export function registerInteractionDirectives(app: {
  directive: (name: string, d: Directive<HTMLElement, never>) => void
}): void {
  app.directive('ripple', vRipple as never)
  app.directive('magnetic', vMagnetic as never)
  app.directive('tilt', vTilt as never)
  app.directive('glow', vGlow as never)
  app.directive('press', vPress as never)
}
