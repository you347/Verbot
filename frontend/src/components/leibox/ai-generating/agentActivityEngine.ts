/**
 * 来源声明（必须保留）：本文件改编自 LeiBox 官方「ai-generating」Vue 组件
 *   原组件：AiImageGenerationEngine.js / AiImageGeneration.vue（LeiBox，https://leibox.pantoria.cn/ai/packages/ai-generating）
 *   设计参考：LeiBox ai-generating 点阵加载动画（原设计为「AI is designing the poster」点阵场）。
 * 版权归 LeiBox / 原组件作者所有；本文件仅按 Verbot 的紧凑场景做形态裁剪。
 *
 * 适配差异（相对原组件）：
 *   1. 原 20×20 点阵 + 标题 + 卡片底 + 阴影 → 10×10 点阵、容器透明、无文案、无阴影；
 *   2. 颜色不再写死 RGB（原 base/active 双色插值），改用 currentColor + opacity/scale，
 *      点阵继承外部主题文字色，明暗主题共用一套，不会出现白底卡片；
 *   3. 保留 motion-runtime.ts 的通用生命周期（Shadow DOM、rAF 统一回收、离屏/减少动态降级），
 *      不引入 iframe / eval / 第三方依赖；
 *   4. 新增 paused：暂停时停帧并保留最后一帧；减少动态时只画一帧静态位形，不再排帧。
 */
import { createSurface } from './motion-runtime'
import type { MotionController, MotionOptions, SurfaceConfig } from './motion-runtime'

/** 点阵列数（圆形场，约 10×10） */
const COLUMNS = 10
/** 点阵行数 */
const ROWS = 10
/** 逻辑画布边长：外部按 size 缩放，逻辑坐标固定 100，保证任何尺寸下点距一致 */
const BOX = 100
/** 点距（逻辑单位） */
const PITCH = BOX / COLUMNS
/** 光斑影响半径（逻辑单位） */
const EFFECT_RADIUS = PITCH * 3.4
/** 未激活点的缩放 */
const MIN_SCALE = 0.55
/** 未激活点的透明度 */
const MIN_OPACITY = 0.14
/** 光斑中心的透明度 */
const MAX_OPACITY = 0.9
/** 静态位形取样时间（ms）：减少动态/暂停时用一帧固定构图，避免空白 */
const STATIC_TIME = 2400

/** 两个游走光斑（沿用原组件参数形态，半径按 100 逻辑画布收敛） */
const ORBS = [
  { rx: 44, ry: 33, sx: 0.7, sy: 1.1, px: 0, py: 0, pulse_speed: 0 },
  { rx: 33, ry: 45, sx: -1.2, sy: 0.8, px: 2, py: 1.5, pulse_speed: 0.35 }
]

const DOT_SIZE = PITCH * 0.62

const SURFACE: SurfaceConfig = {
  markup: '<div class="stage"><div class="grid" id="activity-grid"></div></div>',
  css: `:host{display:block;color:inherit}
.motion-body{display:flex;align-items:center;justify-content:center;background:transparent}
.stage{width:${BOX}px;height:${BOX}px;display:flex;align-items:center;justify-content:center;background:transparent}
.grid{display:grid;grid-template-columns:repeat(${COLUMNS},${PITCH}px);grid-template-rows:repeat(${ROWS},${PITCH}px);place-items:center}
.dot{width:${DOT_SIZE}px;height:${DOT_SIZE}px;border-radius:50%;background-color:currentColor;opacity:${MIN_OPACITY};transform:translateZ(0) scale(${MIN_SCALE});will-change:transform,opacity;backface-visibility:hidden}`,
  width: BOX,
  height: BOX,
  responsive: false
}

export interface AgentActivityDotsOptions extends MotionOptions {
  /** 暂停：停帧但保留当前位形（如离屏、宿主未激活） */
  paused?: boolean
}

export interface AgentActivityDotsHandle extends Omit<MotionController, 'update'> {
  /** 同步选项（paused / reducedMotion / height），暂停态下只补画静态位形 */
  update(options: AgentActivityDotsOptions): void
  /** 启停动画（不销毁 DOM，恢复时从当前位置继续） */
  setPaused(paused: boolean): void
}

interface Dot {
  el: HTMLDivElement
  x: number
  y: number
}

export function mountAgentActivityDots(
  target: HTMLElement,
  options: AgentActivityDotsOptions = {}
): AgentActivityDotsHandle {
  const scope = createSurface(target, SURFACE, { height: BOX, reducedMotion: options.reducedMotion })
  const owner = target.ownerDocument

  let paused = options.paused === true
  let stopped = false
  let frame_id = 0
  let dots: Dot[] = []

  /** 按时间点采样两个光斑，逐点写 opacity / scale（只用这两个属性，不写颜色） */
  function paint(timestamp: number): void {
    const time = timestamp * 0.0012
    const focus = ORBS.map((orb) => ({
      x: Math.sin(time * orb.sx + orb.px) * orb.rx,
      y: Math.cos(time * orb.sy + orb.py) * orb.ry,
      weight: orb.pulse_speed > 0 ? (Math.sin(time * orb.pulse_speed) + 1) / 2 : 1
    }))

    for (const dot of dots) {
      let intensity = 0
      for (const orb of focus) {
        const dx = orb.x - dot.x
        const dy = orb.y - dot.y
        const distance = Math.sqrt(dx * dx + dy * dy)
        if (distance >= EFFECT_RADIUS) continue
        intensity += Math.pow(1 - distance / EFFECT_RADIUS, 1.4) * orb.weight
      }
      const level = Math.min(1, intensity)
      dot.el.style.opacity = (MIN_OPACITY + (MAX_OPACITY - MIN_OPACITY) * level).toFixed(3)
      dot.el.style.transform = `translateZ(0) scale(${(MIN_SCALE + (1 - MIN_SCALE) * level).toFixed(3)})`
    }
  }

  function tick(timestamp: number): void {
    frame_id = 0
    if (stopped || paused) return
    paint(timestamp)
    frame_id = scope.requestAnimationFrame(tick)
  }

  function stop_frames(): void {
    if (frame_id) scope.cancelAnimationFrame(frame_id)
    frame_id = 0
  }

  function start_frames(): void {
    if (stopped || paused || frame_id) return
    // 减少动态：只画一帧静态位形，不排帧（motion-runtime 也会兜住迟到帧）
    if (scope.reduced()) {
      paint(STATIC_TIME)
      return
    }
    frame_id = scope.requestAnimationFrame(tick)
  }

  /** 一次性铺点：坐标按画布中心对称，与原组件同一套取点方式 */
  function build(): void {
    if (dots.length) return
    const grid = scope.root.getElementById('activity-grid')
    if (!grid) return
    for (let row = 0; row < ROWS; row++) {
      for (let col = 0; col < COLUMNS; col++) {
        const el = owner.createElement('div')
        el.className = 'dot'
        grid.appendChild(el)
        dots.push({
          el,
          x: (col - (COLUMNS - 1) / 2) * PITCH,
          y: (row - (ROWS - 1) / 2) * PITCH
        })
      }
    }
  }

  // 原组件用 DOMContentLoaded 延迟取点；motion-runtime 的 ready() 会在已加载页面里立即补齐
  scope.ready()
  build()
  if (paused || scope.reduced()) paint(STATIC_TIME)
  else start_frames()

  return {
    element: scope.element,
    root: scope.root,
    setPaused(next: boolean) {
      if (stopped) return
      paused = next
      if (paused) {
        stop_frames()
        if (!dots.length) paint(STATIC_TIME)
      } else {
        start_frames()
      }
    },
    update(next: AgentActivityDotsOptions) {
      if (stopped) return
      if (typeof next.paused === 'boolean') paused = next.paused
      scope.controller.update({ height: BOX, reducedMotion: next.reducedMotion })
      if (paused || scope.reduced()) {
        stop_frames()
        paint(STATIC_TIME)
      } else {
        start_frames()
      }
    },
    destroy() {
      if (stopped) return
      stopped = true
      stop_frames()
      dots = []
      scope.controller.destroy()
    }
  }
}