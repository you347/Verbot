/**
 * 本文件用途：PET-30（Wave 7 Lane B）`motionClips.ts` 的纯函数单测。
 * 依据契约：
 *   - doc/电子规划/p4/PET-Wave7-派发说明.md §1.1（20 键白名单 + 物理输出禁表）/ §1.2（schema + 采样语义）
 *   - doc/电子规划/p4/cards/PET-30-MOTION-CLIPS.md 动作 5
 * 边界：
 *   - 只测纯数据与纯采样器，不 import 任何 `.vue`（PET-18 vitest 配置禁令）；
 *   - 不碰物理输出参数，不做真壳/视觉验证（留主控）；本文件同时用源码门禁钉住「零 IO/零 LLM/零组件依赖」。
 * 采样约定由用例钉死：帧间取**区间起点帧**的 ease（缺省 linear）；末帧 t === duration_ms、末帧 v === 0。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import { CLIPS, sample_clip } from '@/components/pet/motionClips'
import type { ClipKeyframe, MotionClip } from '@/components/pet/motionClips'

/** §1.1 白名单：VoiceAvatar `current` 的 20 键（逐字） */
const WHITELIST = [
  'ParamMouthOpenY', 'ParamMouthForm', 'ParamEyeLOpen', 'ParamEyeROpen',
  'ParamEyeLSmile', 'ParamEyeRSmile', 'ParamAngleX', 'ParamAngleY',
  'ParamAngleZ', 'ParamEyeBallX', 'ParamEyeBallY', 'ParamBrowLForm',
  'ParamBrowRForm', 'ParamBrowLAngle', 'ParamBrowRAngle', 'Param37',
  'Param38', 'ParamBreath', 'ParamBodyAngleX', 'ParamBodyAngleZ'
] as const
const WHITELIST_SET = new Set<string>(WHITELIST)

/** §1.1 禁表：物理输出参数（手/袖/发/披风）与任何 *2 */
const FORBIDDEN = [
  'Param6', 'Param5', 'Param7', 'Param33', 'Param34', 'Param35',
  'Param81', 'Param82', 'Param83', 'Param84',
  'Param8', 'Param9', 'Param10', 'Param11', 'Param12', 'Param43'
]
const FORBIDDEN_SET = new Set(FORBIDDEN)

function values(clip: MotionClip, name: string): number[] {
  return (clip.tracks[name] ?? []).map((key) => key.v)
}

describe('PET-30 · sample_clip 采样边界', () => {
  const boundary: MotionClip = {
    id: 'boundary',
    duration_ms: 300,
    tracks: {
      ParamAngleY: [
        { t: 100, v: 10, ease: 'linear' },
        { t: 200, v: 20, ease: 'in' },
        { t: 300, v: 0 }
      ],
      ParamBodyAngleZ: [{ t: 50, v: 5 }]
    }
  }

  it('t < 首帧 / t = 0 / t = 首帧 → 首帧值', () => {
    expect(sample_clip(boundary, -100)).toEqual({ ParamAngleY: 10, ParamBodyAngleZ: 5 })
    expect(sample_clip(boundary, 0)).toEqual({ ParamAngleY: 10, ParamBodyAngleZ: 5 })
    expect(sample_clip(boundary, 100).ParamAngleY).toBe(10)
  })

  it('帧间按起点帧 ease 插值（linear / in）', () => {
    expect(sample_clip(boundary, 150).ParamAngleY).toBeCloseTo(15, 8)
    expect(sample_clip(boundary, 200).ParamAngleY).toBe(20)
    // 200(v=20, ease=in) → 300(v=0)：u=0.25 → 20 - 20*0.25² = 18.75
    expect(sample_clip(boundary, 225).ParamAngleY).toBeCloseTo(18.75, 8)
  })

  it('t = 末帧 / t > 末帧 / t ≥ duration → 末帧值', () => {
    expect(sample_clip(boundary, 300).ParamAngleY).toBe(0)
    expect(sample_clip(boundary, 400).ParamAngleY).toBe(0)
    expect(sample_clip(boundary, boundary.duration_ms).ParamAngleY).toBe(0)
  })

  it('单帧轨在任意时刻恒为该值（含 duration 之后）', () => {
    expect(sample_clip(boundary, 0).ParamBodyAngleZ).toBe(5)
    expect(sample_clip(boundary, 300).ParamBodyAngleZ).toBe(5)
    expect(sample_clip(boundary, 9999).ParamBodyAngleZ).toBe(5)
  })

  it('空 tracks → 空对象', () => {
    expect(sample_clip({ id: 'empty', duration_ms: 0, tracks: {} }, 123)).toEqual({})
  })

  it('四种 ease 的中段/四分点曲线可区分', () => {
    const build = (ease: ClipKeyframe['ease']): MotionClip => ({
      id: `ease-${ease ?? 'linear'}`,
      duration_ms: 100,
      tracks: { ParamAngleY: [{ t: 0, v: 0, ease }, { t: 100, v: 10 }] }
    })
    const at = (ease: ClipKeyframe['ease'], t: number): number =>
      sample_clip(build(ease), t).ParamAngleY
    expect(at(undefined, 50)).toBeCloseTo(5, 8)
    expect(at('linear', 50)).toBeCloseTo(5, 8)
    expect(at('in', 50)).toBeCloseTo(2.5, 8)
    expect(at('out', 50)).toBeCloseTo(7.5, 8)
    expect(at('inout', 50)).toBeCloseTo(5, 8)
    expect(at(undefined, 25)).toBeCloseTo(2.5, 8)
    expect(at('in', 25)).toBeCloseTo(0.625, 8)
    expect(at('out', 25)).toBeCloseTo(4.375, 8)
    expect(at('inout', 25)).toBeCloseTo(1.25, 8)
    expect(at('in', 75)).toBeCloseTo(5.625, 8)
    expect(at('out', 75)).toBeCloseTo(9.375, 8)
    expect(at('inout', 75)).toBeCloseTo(8.75, 8)
  })

  it('ease 属于区间起点帧：终点帧的 ease 不参与本段插值', () => {
    const clip: MotionClip = {
      id: 'start-ease',
      duration_ms: 100,
      tracks: {
        ParamAngleY: [
          { t: 0, v: 0, ease: 'out' },
          { t: 100, v: 10, ease: 'in' }
        ]
      }
    }
    // 若误用终点帧的 in，t=25 会是 0.625；按起点帧 out 应为 4.375
    expect(sample_clip(clip, 25).ParamAngleY).toBeCloseTo(4.375, 8)
  })
})

describe('PET-30 · CLIPS 数据不变量', () => {
  it('至少含 greet/nod/bow/sway，且每个 clip.id 与键名一致', () => {
    for (const id of ['greet', 'nod', 'bow', 'sway']) {
      expect(CLIPS[id], `缺少 clip: ${id}`).toBeDefined()
    }
    for (const [key, clip] of Object.entries(CLIPS)) {
      expect(clip.id).toBe(key)
    }
  })

  it('tracks 键 ⊂ 20 键白名单：无物理输出、无 *2', () => {
    for (const clip of Object.values(CLIPS)) {
      for (const name of Object.keys(clip.tracks)) {
        expect(WHITELIST_SET.has(name), `${clip.id}.${name} 不在 §1.1 白名单`).toBe(true)
        expect(FORBIDDEN_SET.has(name), `${clip.id}.${name} 是物理输出禁表参数`).toBe(false)
        expect(name).not.toMatch(/2$/)
      }
    }
  })

  it('每轨关键帧严格递增、数值有限、t ≥ 0，末帧 t === duration_ms', () => {
    for (const clip of Object.values(CLIPS)) {
      expect(clip.duration_ms).toBeGreaterThan(0)
      for (const [name, keys] of Object.entries(clip.tracks)) {
        expect(keys.length, `${clip.id}.${name} 不得为空轨`).toBeGreaterThan(0)
        for (const [i, key] of keys.entries()) {
          expect(Number.isFinite(key.t), `${clip.id}.${name}[${i}].t`).toBe(true)
          expect(Number.isFinite(key.v), `${clip.id}.${name}[${i}].v`).toBe(true)
          expect(key.t).toBeGreaterThanOrEqual(0)
          if (i > 0) {
            expect(key.t, `${clip.id}.${name} 时间戳必须严格递增`).toBeGreaterThan(keys[i - 1].t)
          }
        }
        expect(keys[keys.length - 1].t, `${clip.id}.${name} 末帧 t 应等于 duration`).toBe(
          clip.duration_ms
        )
      }
    }
  })

  it('每轨末帧 v === 0，且 t=duration / t>duration 采样全为 0（无残值）', () => {
    for (const clip of Object.values(CLIPS)) {
      for (const [name, keys] of Object.entries(clip.tracks)) {
        expect(keys[keys.length - 1].v, `${clip.id}.${name} 末帧未回基线`).toBe(0)
      }
      const at_end = sample_clip(clip, clip.duration_ms)
      expect(Object.keys(at_end).sort()).toEqual(Object.keys(clip.tracks).sort())
      for (const [name, v] of Object.entries(at_end)) {
        expect(v, `${clip.id}.${name} 在 duration 处有残值`).toBe(0)
      }
      for (const v of Object.values(sample_clip(clip, clip.duration_ms + 5000))) {
        expect(v).toBe(0)
      }
    }
  })

  it('CLIPS 里的 keyframes 全部可采样且结果为有限数', () => {
    for (const clip of Object.values(CLIPS)) {
      for (let t = 0; t <= clip.duration_ms; t += 50) {
        for (const [name, v] of Object.entries(sample_clip(clip, t))) {
          expect(Number.isFinite(v), `${clip.id}.${name}@${t}ms`).toBe(true)
        }
      }
    }
  })
})

describe('PET-30 · greet / nod / bow / sway 语义', () => {
  it('greet：微笑 + 鞠躬（负向 AngleY）+ 身体双向摆动 + 呼吸，时长 2000~2400ms', () => {
    const greet = CLIPS.greet
    expect(greet.duration_ms).toBeGreaterThanOrEqual(2000)
    expect(greet.duration_ms).toBeLessThanOrEqual(2400)
    expect(values(greet, 'ParamMouthForm')).toContain(0.7)
    expect(values(greet, 'ParamEyeLSmile')).toContain(0.8)
    expect(values(greet, 'ParamEyeRSmile')).toContain(0.8)
    expect(values(greet, 'ParamBrowLForm')).toContain(0.2)
    expect(values(greet, 'ParamBrowRForm')).toContain(0.2)
    expect(values(greet, 'Param37')).toContain(0.3)

    const angle_y = values(greet, 'ParamAngleY')
    expect(Math.min(...angle_y)).toBeLessThanOrEqual(-12)
    expect(angle_y[angle_y.length - 1]).toBe(0)

    const body_z = values(greet, 'ParamBodyAngleZ')
    expect(Math.max(...body_z)).toBeGreaterThan(0)
    expect(Math.min(...body_z)).toBeLessThan(0)
    const body_x = values(greet, 'ParamBodyAngleX')
    expect(Math.max(...body_x)).toBeGreaterThan(0)
    expect(Math.min(...body_x)).toBeLessThan(0)
    expect(Math.max(...values(greet, 'ParamBreath'))).toBeGreaterThan(0)

    // 中段同时满足「笑脸在」与「身体在鞠躬」
    const mid = sample_clip(greet, 600)
    expect(mid.ParamMouthForm).toBeCloseTo(0.7, 8)
    expect(mid.ParamAngleY).toBeLessThan(0)
  })

  it('nod：AngleY 两次小幅负向振荡后回 0，时长 800~1000ms', () => {
    const nod = CLIPS.nod
    expect(nod.duration_ms).toBeGreaterThanOrEqual(800)
    expect(nod.duration_ms).toBeLessThanOrEqual(1000)
    const angle_y = values(nod, 'ParamAngleY')
    expect(angle_y.filter((v) => v < 0).length).toBeGreaterThanOrEqual(2)
    expect(Math.min(...angle_y)).toBeGreaterThanOrEqual(-8)
    expect(angle_y[angle_y.length - 1]).toBe(0)
  })

  it('bow：AngleY ≤ -14° 且有保持段，BodyAngleZ 微倾，时长 1300~1500ms', () => {
    const bow = CLIPS.bow
    expect(bow.duration_ms).toBeGreaterThanOrEqual(1300)
    expect(bow.duration_ms).toBeLessThanOrEqual(1500)
    const angle_y = values(bow, 'ParamAngleY')
    expect(Math.min(...angle_y)).toBeLessThanOrEqual(-14)
    expect(angle_y.filter((v) => v <= -15).length).toBeGreaterThanOrEqual(2)
    expect(angle_y[angle_y.length - 1]).toBe(0)
    expect(values(bow, 'ParamBodyAngleZ').some((v) => v !== 0)).toBe(true)
  })

  it('sway：BodyAngleZ 与 AngleZ 均左右交替（≥2 次换向），时长 1500~1700ms', () => {
    const sway = CLIPS.sway
    expect(sway.duration_ms).toBeGreaterThanOrEqual(1500)
    expect(sway.duration_ms).toBeLessThanOrEqual(1700)
    for (const name of ['ParamBodyAngleZ', 'ParamAngleZ']) {
      const signs = values(sway, name)
        .filter((v) => v !== 0)
        .map((v) => Math.sign(v))
      expect(signs.length, `${name} 缺少摆动关键帧`).toBeGreaterThanOrEqual(3)
      expect(new Set(signs).size, `${name} 只有单向摆动`).toBe(2)
      let flips = 0
      for (let i = 1; i < signs.length; i += 1) {
        if (signs[i] !== signs[i - 1]) flips += 1
      }
      expect(flips, `${name} 换向次数不足`).toBeGreaterThanOrEqual(2)
    }
  })

  it('bob（可选）：只做头部/呼吸的小幅起伏（白名单无 BodyY，不承诺真跳）', () => {
    const bob = CLIPS.bob
    expect(bob).toBeDefined()
    expect(Math.max(...values(bob, 'ParamAngleY').map((v) => Math.abs(v)))).toBeLessThanOrEqual(6)
    expect(Math.max(...values(bob, 'ParamBreath'))).toBeGreaterThan(0)
  })
})

describe('PET-30 · 纯函数与零依赖（C/D 可直接 import）', () => {
  it('同输入多次调用结果深相等、对象为新引用、入参不被修改', () => {
    const clip = CLIPS.greet
    const before = JSON.stringify(clip)
    const a = sample_clip(clip, 777)
    const b = sample_clip(clip, 777)
    expect(a).toEqual(b)
    expect(a).not.toBe(b)
    expect(JSON.stringify(clip)).toBe(before)
  })

  it('源码门禁：零 import（不依赖 .vue/组件/运行时库）', () => {
    const source = readFileSync(
      new URL('../src/components/pet/motionClips.ts', import.meta.url),
      'utf8'
    )
    expect(source).not.toMatch(/^\s*import\b/m)
    expect(source).not.toMatch(/\brequire\(/)
  })

  it('源码门禁：无 IO / 时钟 / 随机 / 定时器 / 日志副作用', () => {
    const source = readFileSync(
      new URL('../src/components/pet/motionClips.ts', import.meta.url),
      'utf8'
    )
    for (const token of [
      'fetch(',
      'XMLHttpRequest',
      'localStorage',
      'sessionStorage',
      'readFile',
      'Date.now',
      'performance.now',
      'Math.random',
      'setTimeout',
      'setInterval',
      'console.'
    ]) {
      expect(source.includes(token), `模块不应出现 ${token}`).toBe(false)
    }
  })
})