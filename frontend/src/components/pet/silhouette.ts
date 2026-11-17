/**
 * 本文件用途：PET-20 —— 从当前渲染帧量出 Live2D 的真实 alpha 包围盒，
 * 给命中区（hit_regions 的矩形列表）提供实测坐标，替掉写死的 55% 宽 / 90% 高。
 * 依据：doc/电子规划/p4/report/PET-Wave4-G5-真壳验收.md §2 J-6 / §3 D-5
 *   （固定百分比与逐帧轮廓恒偏 2~25 CSS px，下沿恒越界）。
 * 边界：
 *   - 只读 DOM 里 canvas 的像素，不接触 VoiceAvatar / pixi 实例（Lane 边界：本卡不改那两处）；
 *   - 对外仍只产出 Rect（x/y/w/h，viewport CSS 像素），`pet_report_hit_regions` 的 payload 形状不变，
 *     desktop/src-tauri/src/hit.rs 无感；
 *   - 采样默认 200ms 一次 + 姿势变化失效，不逐帧读回：12MB 模型逐帧读 alpha 会把渲染拖掉帧。
 * 测试：frontend/tests/silhouette.spec.ts 用 mock RGBA 帧钉 alpha_bbox / bbox_to_css_rect /
 *   节流器三块纯逻辑；read_alpha_frame 的 DOM 路径在 node 里不可达，只能交给真壳（G-6）复测。
 */
import type { Rect } from '@/components/pet/types'

export interface AlphaFrame {
  /** RGBA8888 连续像素，长度 = width * height * 4，alpha 在每像素第 4 字节 */
  data: Uint8ClampedArray | Uint8Array
  width: number
  height: number
}

export interface AlphaBBox {
  /** 像素坐标：left/top 含、right/bottom 不含 */
  left: number
  top: number
  right: number
  bottom: number
}

export interface CanvasMapping {
  /** canvas 左上角的 viewport CSS 坐标 */
  origin_x: number
  origin_y: number
  /** canvas 的 CSS 尺寸（不是 backing store 尺寸） */
  css_width: number
  css_height: number
}

export interface FrameSample {
  frame: AlphaFrame
  mapping: CanvasMapping
}

/** 低于该 alpha 的像素算透明（模型贴图边缘的抗锯齿残留不参与包围盒） */
export const DEFAULT_ALPHA_THRESHOLD = 8
/** 稳态采样间隔：5 次/秒；待机呼吸/微摆在这个尺度内的位移远小于 8px 判据 */
export const SAMPLE_INTERVAL_MS = 200
/** 姿势变化触发的最短重采间隔，防止状态抖动把采样打成逐帧 */
export const MIN_SAMPLE_GAP_MS = 100
/** 采样外扩：覆盖两次采样之间的轮廓增长 + 降采样取整误差 */
export const SAMPLE_PAD_CSS = 2
/** 小于该边长的 bbox 视为坏帧（半帧渲染/只剩眼睛），保留上一次结果 */
export const MIN_SIDE_CSS = 4
/** 读回时降采样的最长边（px）：精度约 1~2 CSS px，成本降到全分辨率的一成以下 */
export const SAMPLE_MAX_SIDE = 480

/**
 * 纯函数：在一帧 RGBA 数据里找 alpha > threshold 的紧包围盒。
 * 无命中返回 null；数据长度与声明尺寸不符也返回 null（读回边界防御）。
 */
export function alpha_bbox(
  frame: AlphaFrame,
  threshold: number = DEFAULT_ALPHA_THRESHOLD
): AlphaBBox | null {
  const { data, width, height } = frame
  if (width <= 0 || height <= 0 || data.length < width * height * 4) return null
  let left = width
  let top = height
  let right = -1
  let bottom = -1
  for (let y = 0; y < height; y++) {
    const row = y * width * 4
    for (let x = 0; x < width; x++) {
      if (data[row + x * 4 + 3] > threshold) {
        if (x < left) left = x
        if (x > right) right = x
        if (y < top) top = y
        bottom = y
      }
    }
  }
  return right < 0 ? null : { left, top, right: right + 1, bottom: bottom + 1 }
}

/**
 * 纯函数：把降采样帧里的 bbox 换算成 viewport CSS 矩形（四舍五入到整数像素，
 * 与改造前 `Math.round` 的口径一致）。pad 向四边外扩。
 */
export function bbox_to_css_rect(
  box: AlphaBBox,
  frame_width: number,
  frame_height: number,
  mapping: CanvasMapping,
  pad: number = SAMPLE_PAD_CSS
): Rect {
  if (frame_width <= 0 || frame_height <= 0) return { x: 0, y: 0, w: 0, h: 0 }
  const sx = mapping.css_width / frame_width
  const sy = mapping.css_height / frame_height
  const x0 = Math.round(mapping.origin_x + box.left * sx - pad)
  const y0 = Math.round(mapping.origin_y + box.top * sy - pad)
  const x1 = Math.round(mapping.origin_x + box.right * sx + pad)
  const y1 = Math.round(mapping.origin_y + box.bottom * sy + pad)
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 }
}

/** 量 canvas 的 CSS 位置与尺寸；布局未就绪（0 尺寸）返回 null */
export function measure_canvas(canvas: HTMLCanvasElement): CanvasMapping | null {
  const r = canvas.getBoundingClientRect()
  if (!r.width || !r.height) return null
  return { origin_x: r.left, origin_y: r.top, css_width: r.width, css_height: r.height }
}

/**
 * 从当前帧读 alpha：
 *   1. 首选 2D 画布 drawImage 降采样 + getImageData（一次拷贝，成本与采样面积成正比）；
 *   2. 2D 路径不可用/抛错时回退 WebGL readPixels（全分辨率，读回后翻转 Y 轴）。
 * pixi 默认 `preserveDrawingBuffer: false`，读回必须在渲染后的同一个 rAF 回合内做；
 * 调用方（PetStage 的 tracker 循环）负责这个时序，读到空帧时 tracker 保留上一次好值。
 */
export function read_alpha_frame(
  canvas: HTMLCanvasElement,
  max_side: number = SAMPLE_MAX_SIDE
): AlphaFrame | null {
  if (!canvas.width || !canvas.height) return null
  try {
    const scale = Math.min(1, max_side / Math.max(canvas.width, canvas.height))
    const w = Math.max(1, Math.round(canvas.width * scale))
    const h = Math.max(1, Math.round(canvas.height * scale))
    const off = document.createElement('canvas')
    off.width = w
    off.height = h
    const ctx = off.getContext('2d', { willReadFrequently: true })
    if (ctx) {
      ctx.clearRect(0, 0, w, h)
      ctx.drawImage(canvas, 0, 0, w, h)
      const img = ctx.getImageData(0, 0, w, h)
      const frame: AlphaFrame = { data: img.data, width: w, height: h }
      // 全透明多半是 WebGL 缓冲已被合成清除（preserveDrawingBuffer=false）而不是模型隐身：
      // 同一个 rAF 回合里再试一次 readPixels，仍失败就把空帧交回 tracker 当坏帧处理
      if (has_alpha(frame)) return frame
      return read_webgl_frame(canvas) ?? frame
    }
  } catch {
    /* 2D 读回失败：走 WebGL 回退 */
  }
  return read_webgl_frame(canvas)
}

function has_alpha(frame: AlphaFrame): boolean {
  for (let i = 3; i < frame.data.length; i += 4) {
    if (frame.data[i] > 0) return true
  }
  return false
}

function read_webgl_frame(canvas: HTMLCanvasElement): AlphaFrame | null {
  let gl: WebGLRenderingContext | WebGL2RenderingContext | null = null
  try {
    gl =
      (canvas.getContext('webgl2') as WebGL2RenderingContext | null) ??
      (canvas.getContext('webgl') as WebGLRenderingContext | null)
  } catch {
    return null
  }
  if (!gl) return null
  const w = canvas.width
  const h = canvas.height
  if (!w || !h) return null
  const data = new Uint8Array(w * h * 4)
  try {
    gl.readPixels(0, 0, w, h, gl.RGBA, gl.UNSIGNED_BYTE, data)
  } catch {
    return null
  }
  // readPixels 原点在左下，翻成图像坐标（上左）后与 2D 路径同口径
  const row = w * 4
  const flipped = new Uint8Array(data.length)
  for (let y = 0; y < h; y++) {
    flipped.set(data.subarray((h - 1 - y) * row, (h - y) * row), y * row)
  }
  return { data: flipped, width: w, height: h }
}

export interface SilhouetteTrackerOptions {
  /** 取一帧：由调用方负责找 canvas、量位置、读像素；读不到返回 null */
  sample: () => FrameSample | null
  now?: () => number
  interval_ms?: number
  min_gap_ms?: number
  pad_css?: number
  min_side_css?: number
  alpha_threshold?: number
}

export interface SilhouetteStats {
  ticks: number
  samples: number
  rejects: number
  last_sample_at: number
}

export interface SilhouetteTracker {
  /** 每帧调一次（便宜的门闩，不采样就返回缓存）；返回当前可用的实测矩形 */
  tick(now?: number): Rect | null
  /** 姿势/表情变化时调用：下一次 tick 提前重采（仍受 min_gap_ms 限制） */
  invalidate(): void
  /** 缩放/窗口尺寸变化时调用：旧矩形立即作废，等下一次重采 */
  reset(): void
  readonly current: Rect | null
  readonly stats: SilhouetteStats
}

/**
 * 节流采样器。门闩逻辑：
 *   - 还没有任何好值 → 每 interval_ms 重试；
 *   - 有值且被 invalidate → 过了 min_gap_ms 就重采；
 *   - 稳态 → 每 interval_ms 重采。
 * 采样失败/空帧/过小 bbox 一律保留上一次好值（模型短暂全透明不该把命中区清零）。
 */
export function create_silhouette_tracker(options: SilhouetteTrackerOptions): SilhouetteTracker {
  const {
    sample,
    now = () => performance.now(),
    interval_ms = SAMPLE_INTERVAL_MS,
    min_gap_ms = MIN_SAMPLE_GAP_MS,
    pad_css = SAMPLE_PAD_CSS,
    min_side_css = MIN_SIDE_CSS,
    alpha_threshold = DEFAULT_ALPHA_THRESHOLD
  } = options

  let rect: Rect | null = null
  let dirty = true
  let last_sample_at = Number.NEGATIVE_INFINITY
  let ticks = 0
  let samples = 0
  let rejects = 0

  function tick(at: number = now()): Rect | null {
    ticks++
    const interval = rect !== null && dirty ? min_gap_ms : interval_ms
    if (at - last_sample_at < interval) return rect
    dirty = false
    last_sample_at = at
    samples++
    let taken: FrameSample | null = null
    try {
      taken = sample()
    } catch {
      taken = null
    }
    const box = taken ? alpha_bbox(taken.frame, alpha_threshold) : null
    if (!taken || !box) {
      rejects++
      return rect
    }
    const candidate = bbox_to_css_rect(box, taken.frame.width, taken.frame.height, taken.mapping, pad_css)
    if (candidate.w <= 0 || candidate.h <= 0 || candidate.w < min_side_css || candidate.h < min_side_css) {
      rejects++
      return rect
    }
    rect = candidate
    return rect
  }

  return {
    tick,
    invalidate: () => {
      dirty = true
    },
    reset: () => {
      rect = null
      dirty = true
      last_sample_at = Number.NEGATIVE_INFINITY
    },
    get current() {
      return rect
    },
    get stats() {
      return { ticks, samples, rejects, last_sample_at }
    }
  }
}