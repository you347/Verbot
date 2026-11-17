/**
 * 本文件用途：PET-20 —— `components/pet/silhouette.ts` 的纯逻辑钉桩。
 * 依据契约：
 *   - doc/电子规划/p4/report/PET-Wave4-G5-真壳验收.md §2 J-6 / §3 D-5（命中区必须来自实测轮廓）；
 *   - 卡 PET-20 动作 3：用 mock pixi texture 数据钉 bbox 提取，不挂载 SFC、不拉 Live2D。
 * mock 口径：
 *   - `make_frame()` 按 RGBA8888 连续缓冲区构造「一张降采样后的 pixi 纹理帧」：
 *     透明底 + 指定 alpha 的实心块，等价于真壳 2D/WebGL 读回拿到的 `ImageData`；
 *   - canvas 位置/尺寸用 `CanvasMapping` 直接给定，等价于 `canvas.getBoundingClientRect()`；
 *   - 节流器的时钟由 `tick(now)` 注入，不依赖真实计时器与 rAF。
 * 不在本层验证：`read_alpha_frame`（document/canvas 在 node 里不可达）与真壳轮廓偏差，均留 G-6。
 */
import { describe, expect, it } from 'vitest'
import {
  alpha_bbox,
  bbox_to_css_rect,
  create_silhouette_tracker,
  DEFAULT_ALPHA_THRESHOLD,
  MIN_SAMPLE_GAP_MS,
  SAMPLE_INTERVAL_MS,
  type AlphaFrame,
  type CanvasMapping,
  type FrameSample
} from '@/components/pet/silhouette'

interface Box {
  left: number
  top: number
  right: number
  bottom: number
}

/** 造一帧 RGBA 数据：默认全透明，alpha_of 决定每个像素的 alpha */
function make_frame(
  width: number,
  height: number,
  alpha_of: (x: number, y: number) => number = () => 0
): AlphaFrame {
  const data = new Uint8ClampedArray(width * height * 4)
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      data[(y * width + x) * 4 + 3] = alpha_of(x, y)
    }
  }
  return { data, width, height }
}

/** mock 一张 Live2D 纹理帧：透明画布上有一块 alpha 不透明的角色轮廓 */
function texture_frame(width: number, height: number, box: Box, alpha = 255): AlphaFrame {
  return make_frame(width, height, (x, y) =>
    x >= box.left && x < box.right && y >= box.top && y < box.bottom ? alpha : 0
  )
}

const MAPPING: CanvasMapping = { origin_x: 0, origin_y: 0, css_width: 100, css_height: 100 }

function sample_of(frame: AlphaFrame, mapping: CanvasMapping = MAPPING): FrameSample {
  return { frame, mapping }
}

describe('alpha_bbox：从 mock 纹理帧提取紧包围盒', () => {
  it('找到描边内的紧包围盒，right/bottom 为不含边界', () => {
    const frame = texture_frame(64, 48, { left: 12, top: 7, right: 40, bottom: 33 })
    expect(alpha_bbox(frame)).toEqual({ left: 12, top: 7, right: 40, bottom: 33 })
  })

  it('低于/等于阈值的 alpha 不算命中（抗锯齿残留不撑大包围盒）', () => {
    const frame = make_frame(20, 20, (x, y) => {
      if (x === 2 && y === 2) return DEFAULT_ALPHA_THRESHOLD - 4
      if (x === 3 && y === 3) return DEFAULT_ALPHA_THRESHOLD
      if (x === 10 && y === 12) return DEFAULT_ALPHA_THRESHOLD + 1
      return 0
    })
    expect(alpha_bbox(frame)).toEqual({ left: 10, top: 12, right: 11, bottom: 13 })
  })

  it('全透明帧返回 null（模型未渲染 / 读到空帧）', () => {
    expect(alpha_bbox(make_frame(32, 32))).toBeNull()
  })

  it('单像素命中返回 1×1 包围盒', () => {
    const frame = make_frame(3, 3, (x, y) => (x === 1 && y === 1 ? 255 : 0))
    expect(alpha_bbox(frame)).toEqual({ left: 1, top: 1, right: 2, bottom: 2 })
  })

  it('尺寸非法或数据长度不足返回 null（读回边界防御）', () => {
    expect(alpha_bbox({ data: new Uint8ClampedArray(0), width: 0, height: 0 })).toBeNull()
    expect(alpha_bbox({ data: new Uint8ClampedArray(8), width: 10, height: 10 })).toBeNull()
  })

  it('threshold 可调：0 时只认 alpha > 0', () => {
    const frame = make_frame(8, 8, (x, y) => (x === 1 && y === 1 ? 1 : 0))
    expect(alpha_bbox(frame, 0)).toEqual({ left: 1, top: 1, right: 2, bottom: 2 })
    expect(alpha_bbox(make_frame(8, 8), 0)).toBeNull()
  })
})

describe('bbox_to_css_rect：帧像素 → viewport CSS 矩形', () => {
  it('合并降采样与 DPR：只用一个「CSS / 帧像素」比例', () => {
    const mapping: CanvasMapping = { origin_x: 10, origin_y: 20, css_width: 540, css_height: 780 }
    const box = { left: 27, top: 39, right: 162, bottom: 273 }
    expect(bbox_to_css_rect(box, 270, 390, mapping, 0)).toEqual({ x: 64, y: 98, w: 270, h: 468 })
  })

  it('pad 向四边外扩（覆盖两次采样间的轮廓增长）', () => {
    const mapping: CanvasMapping = { origin_x: 10, origin_y: 20, css_width: 540, css_height: 780 }
    const box = { left: 27, top: 39, right: 162, bottom: 273 }
    expect(bbox_to_css_rect(box, 270, 390, mapping, 2)).toEqual({ x: 62, y: 96, w: 274, h: 472 })
  })

  it('四舍五入后矩形闭合（x+w 等于右边界，不留 1px 缝）', () => {
    const mapping: CanvasMapping = { origin_x: 0, origin_y: 0, css_width: 300, css_height: 300 }
    const box = { left: 1, top: 1, right: 3, bottom: 3 }
    expect(bbox_to_css_rect(box, 200, 200, mapping, 0)).toEqual({ x: 2, y: 2, w: 3, h: 3 })
  })

  it('非法帧尺寸返回零矩形（由 tracker 当坏帧丢弃）', () => {
    expect(bbox_to_css_rect({ left: 0, top: 0, right: 1, bottom: 1 }, 0, 10, MAPPING, 0)).toEqual({
      x: 0,
      y: 0,
      w: 0,
      h: 0
    })
  })
})

describe('create_silhouette_tracker：200ms 节流与失败保留', () => {
  function good_sampler(box: Box = { left: 10, top: 20, right: 40, bottom: 60 }): {
    sample: () => FrameSample
    calls: () => number
  } {
    const frame = texture_frame(100, 100, box)
    let calls = 0
    return {
      sample: () => {
        calls++
        return sample_of(frame)
      },
      calls: () => calls
    }
  }

  it('首帧立即采样，间隔内重复 tick 不重复读回', () => {
    const g = good_sampler()
    const t = create_silhouette_tracker({ sample: g.sample, interval_ms: SAMPLE_INTERVAL_MS, pad_css: 0 })
    for (let now = 0; now < 200; now += 16) t.tick(now)
    expect(g.calls()).toBe(1)
    t.tick(200)
    expect(g.calls()).toBe(2)
  })

  it('60fps 跑 1 秒只采样约 5 次，不是逐帧', () => {
    const g = good_sampler()
    const t = create_silhouette_tracker({ sample: g.sample, interval_ms: SAMPLE_INTERVAL_MS, pad_css: 0 })
    for (let now = 0; now <= 960; now += 16) t.tick(now)
    expect(g.calls()).toBe(5)
    expect(t.stats.ticks).toBe(61)
    expect(t.stats.samples).toBe(5)
  })

  it('invalidate 提前重采，但受 min_gap_ms 约束', () => {
    const g = good_sampler()
    const t = create_silhouette_tracker({ sample: g.sample, interval_ms: SAMPLE_INTERVAL_MS, pad_css: 0 })
    t.tick(0)
    expect(g.calls()).toBe(1)
    t.invalidate()
    t.tick(MIN_SAMPLE_GAP_MS - 1)
    expect(g.calls()).toBe(1)
    t.tick(MIN_SAMPLE_GAP_MS)
    expect(g.calls()).toBe(2)
  })

  it('稳态下 invalidate 不会把采样打成逐帧', () => {
    const g = good_sampler()
    const t = create_silhouette_tracker({ sample: g.sample, pad_css: 0 })
    t.tick(0)
    for (let now = 16; now < MIN_SAMPLE_GAP_MS; now += 16) {
      t.invalidate()
      t.tick(now)
    }
    expect(g.calls()).toBe(1)
  })

  it('采样失败时保留上一次好值并累计 rejects', () => {
    const good = texture_frame(100, 100, { left: 10, top: 20, right: 40, bottom: 60 })
    let calls = 0
    const t = create_silhouette_tracker({
      sample: () => {
        calls++
        return calls === 1 ? sample_of(good) : null
      },
      pad_css: 0
    })
    expect(t.tick(0)).toEqual({ x: 10, y: 20, w: 30, h: 40 })
    expect(t.tick(200)).toEqual({ x: 10, y: 20, w: 30, h: 40 })
    expect(t.tick(400)).toEqual({ x: 10, y: 20, w: 30, h: 40 })
    expect(t.stats.rejects).toBe(2)
    expect(t.stats.samples).toBe(3)
  })

  it('首次采样失败时 current 为 null，并按 interval 重试', () => {
    let calls = 0
    const t = create_silhouette_tracker({
      sample: () => {
        calls++
        return null
      }
    })
    t.tick(0)
    t.tick(100)
    expect(calls).toBe(1)
    expect(t.current).toBeNull()
    t.tick(200)
    expect(calls).toBe(2)
  })

  it('过小的 bbox（半帧渲染/只剩眼睛）按坏帧丢弃', () => {
    const tiny = texture_frame(100, 100, { left: 10, top: 10, right: 12, bottom: 12 })
    const t = create_silhouette_tracker({ sample: () => sample_of(tiny), pad_css: 0, min_side_css: 4 })
    expect(t.tick(0)).toBeNull()
    expect(t.stats.rejects).toBe(1)
  })

  it('reset 清空旧矩形并在下一次 tick 立即重采', () => {
    const g = good_sampler()
    const t = create_silhouette_tracker({ sample: g.sample, pad_css: 0 })
    t.tick(0)
    expect(t.current).not.toBeNull()
    t.reset()
    expect(t.current).toBeNull()
    t.tick(0)
    expect(g.calls()).toBe(2)
    expect(t.current).toEqual({ x: 10, y: 20, w: 30, h: 40 })
  })

  it('输出矩形只含 x/y/w/h 且全部为整数（IPC 契约不变）', () => {
    const mapping: CanvasMapping = { origin_x: 3.4, origin_y: 7.8, css_width: 101.6, css_height: 99.2 }
    const frame = texture_frame(100, 100, { left: 11, top: 13, right: 57, bottom: 83 })
    const t = create_silhouette_tracker({ sample: () => sample_of(frame, mapping) })
    const r = t.tick(0)
    expect(r).not.toBeNull()
    expect(Object.keys(r as object).sort()).toEqual(['h', 'w', 'x', 'y'])
    for (const v of Object.values(r as unknown as Record<string, number>)) {
      expect(Number.isInteger(v)).toBe(true)
      expect(Number.isFinite(v)).toBe(true)
    }
  })
})