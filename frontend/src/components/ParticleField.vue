<script setup lang="ts">
/**
 * 本文件用途：登录页背景的「粒子星座」画布（原生 canvas，无第三方依赖）。
 * 主要责任：
 *   1. 缓慢漂浮的粒子 + 近距离连线，营造星链质感；
 *   2. 鼠标靠近时对粒子产生排斥反馈，移开后回归漂浮；
 *   3. 颜色取自主题令牌 --accent / --accent-text（随 data-theme 变化）；
 *   4. DPR 适配、窗口 resize 自适应、document.hidden 暂停、卸载清理。
 * 无障碍：prefers-reduced-motion: reduce 时仅绘制静态一帧，不启动动画。
 */
import { onBeforeUnmount, onMounted, ref } from 'vue'

interface ParticleFieldProps {
  /** 粒子基准数量（按视口面积在 60-90 区间自适应） */
  density?: number
  /** 粒子间连线的最大距离（CSS 像素） */
  link_distance?: number
  /** 鼠标影响半径（CSS 像素） */
  pointer_radius?: number
}

const props = withDefaults(defineProps<ParticleFieldProps>(), {
  density: 72,
  link_distance: 132,
  pointer_radius: 132
})

const canvas_ref = ref<HTMLCanvasElement | null>(null)

interface Particle {
  x: number
  y: number
  vx: number
  vy: number
  r: number
}

type Rgb = [number, number, number]

let ctx: CanvasRenderingContext2D | null = null
let particles: Particle[] = []
let frame_id = 0
let running = false
let reduced_motion = false
let view_width = 0
let view_height = 0
let observer: MutationObserver | null = null

const pointer = { x: -9999, y: -9999, active: false }
/* 令牌读不到时的中性兜底：不预设蓝/紫，避免与黑白主色冲突 */
const FALLBACK_RGB: Rgb = [128, 128, 128]
let accent_rgb: Rgb = FALLBACK_RGB
let accent_text_rgb: Rgb = FALLBACK_RGB

/** 解析 hex / rgb() / rgba() 为 [r,g,b]，解析失败回退中性灰 */
function parse_color(input: string): Rgb {
  const value = input.trim()
  if (!value) return FALLBACK_RGB
  if (value.startsWith('#')) {
    let hex = value.slice(1)
    if (hex.length === 3) {
      hex = hex
        .split('')
        .map((c) => c + c)
        .join('')
    }
    const num = Number.parseInt(hex.slice(0, 6), 16)
    if (Number.isNaN(num)) return FALLBACK_RGB
    return [(num >> 16) & 255, (num >> 8) & 255, num & 255]
  }
  const match = value.match(/rgba?\(([^)]+)\)/i)
  if (match) {
    const parts = match[1].split(',').map((p) => Number.parseFloat(p))
    return [parts[0] || 0, parts[1] || 0, parts[2] || 0]
  }
  return FALLBACK_RGB
}

function rgba(rgb: Rgb, alpha: number): string {
  return `rgba(${rgb[0]}, ${rgb[1]}, ${rgb[2]}, ${alpha})`
}

/** 读取当前主题令牌颜色（随 data-theme 切换） */
function read_theme_colors(): void {
  const styles = getComputedStyle(document.documentElement)
  accent_rgb = parse_color(styles.getPropertyValue('--accent'))
  accent_text_rgb = parse_color(styles.getPropertyValue('--accent-text'))
}

/** 依据视口面积生成粒子（60-90 个） */
function seed_particles(): void {
  const area = view_width * view_height
  const scaled = props.density * Math.min(1.35, Math.max(0.6, area / (1440 * 900)))
  const count = Math.min(90, Math.max(60, Math.round(scaled)))
  particles = Array.from({ length: count }, () => ({
    x: Math.random() * view_width,
    y: Math.random() * view_height,
    vx: (Math.random() - 0.5) * 0.28,
    vy: (Math.random() - 0.5) * 0.28,
    r: Math.random() * 1.6 + 0.8
  }))
}

function resize(): void {
  const canvas = canvas_ref.value
  if (!canvas) return
  const dpr = Math.min(window.devicePixelRatio || 1, 2)
  view_width = canvas.clientWidth || window.innerWidth
  view_height = canvas.clientHeight || window.innerHeight
  canvas.width = Math.round(view_width * dpr)
  canvas.height = Math.round(view_height * dpr)
  if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
  seed_particles()
}

function draw_frame(): void {
  if (!ctx) return
  ctx.clearRect(0, 0, view_width, view_height)

  for (const p of particles) {
    if (pointer.active) {
      const dx = p.x - pointer.x
      const dy = p.y - pointer.y
      const dist_sq = dx * dx + dy * dy
      const radius = props.pointer_radius
      if (dist_sq < radius * radius && dist_sq > 0.01) {
        const dist = Math.sqrt(dist_sq)
        const force = (radius - dist) / radius
        p.vx += (dx / dist) * force * 1.1
        p.vy += (dy / dist) * force * 1.1
      }
    }

    p.x += p.vx
    p.y += p.vy
    p.vx *= 0.986
    p.vy *= 0.986

    if (Math.hypot(p.vx, p.vy) < 0.05) {
      p.vx += (Math.random() - 0.5) * 0.05
      p.vy += (Math.random() - 0.5) * 0.05
    }

    if (p.x < -20) p.x = view_width + 20
    if (p.x > view_width + 20) p.x = -20
    if (p.y < -20) p.y = view_height + 20
    if (p.y > view_height + 20) p.y = -20
  }

  for (let i = 0; i < particles.length; i++) {
    const a = particles[i]
    for (let j = i + 1; j < particles.length; j++) {
      const b = particles[j]
      const dx = a.x - b.x
      const dy = a.y - b.y
      const dist = Math.hypot(dx, dy)
      if (dist < props.link_distance) {
        ctx.strokeStyle = rgba(accent_text_rgb, (1 - dist / props.link_distance) * 0.3)
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.moveTo(a.x, a.y)
        ctx.lineTo(b.x, b.y)
        ctx.stroke()
      }
    }
  }

  for (const p of particles) {
    let alpha = 0.78
    if (pointer.active) {
      const d = Math.hypot(p.x - pointer.x, p.y - pointer.y)
      if (d < props.pointer_radius) alpha += (1 - d / props.pointer_radius) * 0.22
    }
    ctx.fillStyle = rgba(accent_rgb, alpha)
    ctx.beginPath()
    ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2)
    ctx.fill()
  }
}

function loop(): void {
  if (!running) return
  draw_frame()
  frame_id = requestAnimationFrame(loop)
}

function start(): void {
  if (running || reduced_motion) return
  running = true
  frame_id = requestAnimationFrame(loop)
}

function stop(): void {
  running = false
  if (frame_id) cancelAnimationFrame(frame_id)
  frame_id = 0
}

function on_visibility(): void {
  if (document.hidden) stop()
  else start()
}

function on_pointer_move(event: PointerEvent): void {
  const canvas = canvas_ref.value
  if (!canvas) return
  const rect = canvas.getBoundingClientRect()
  pointer.x = event.clientX - rect.left
  pointer.y = event.clientY - rect.top
  pointer.active = true
}

function on_pointer_leave(): void {
  pointer.active = false
  pointer.x = -9999
  pointer.y = -9999
}

onMounted(() => {
  const canvas = canvas_ref.value
  if (!canvas) return
  ctx = canvas.getContext('2d')
  if (!ctx) return

  reduced_motion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  read_theme_colors()
  resize()

  if (reduced_motion) {
    draw_frame()
    return
  }

  observer = new MutationObserver(() => read_theme_colors())
  observer.observe(document.documentElement, {
    attributes: true,
    attributeFilter: ['data-theme']
  })

  window.addEventListener('resize', resize)
  window.addEventListener('pointermove', on_pointer_move, { passive: true })
  window.addEventListener('pointerleave', on_pointer_leave)
  document.addEventListener('visibilitychange', on_visibility)
  start()
})

onBeforeUnmount(() => {
  stop()
  observer?.disconnect()
  observer = null
  window.removeEventListener('resize', resize)
  window.removeEventListener('pointermove', on_pointer_move)
  window.removeEventListener('pointerleave', on_pointer_leave)
  document.removeEventListener('visibilitychange', on_visibility)
  particles = []
  ctx = null
})
</script>

<template>
  <canvas ref="canvas_ref" class="particle-field" aria-hidden="true" />
</template>

<style scoped>
.particle-field {
  position: absolute;
  inset: 0;
  display: block;
  width: 100%;
  height: 100%;
  pointer-events: none;
}
</style>