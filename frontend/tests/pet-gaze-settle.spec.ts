/**
 * 本文件用途：PET-29 / Wave7 Lane A —— `VoiceAvatar.vue`「演出/鼠标牵引分离 + settle + overlay 消费」
 * 的源码门禁。
 * 依据契约：
 *   - doc/电子规划/p4/cards/PET-29-GAZE-SETTLE.md（动作 1~7 / 验收 V-1）
 *   - doc/电子规划/p4/PET-Wave7-派发说明.md §1.1（20 键白名单 + 物理参数禁表）、
 *     §1.4（inject 通道）、§1.5（合并顺序 / performing / settle / overlay 归还）
 * 为什么是静态门禁而不是运行时用例：
 *   - PET-18 的 `vitest.config.ts` 明令测试**不得 import `.vue`**（不加载 @vitejs/plugin-vue）；
 *   - 因此本文件用 node:fs 读 SFC 源码做结构与保留项断言（范式同 `pet-idle-emit.spec.ts`），
 *     **不是运行时/真壳证据**。V-2/V-3（真壳 pointer/settle/overlay 残值）由主控跑。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const SOURCE = readFileSync(new URL('../src/components/VoiceAvatar.vue', import.meta.url), 'utf8')

describe('PET-29 · 冻结通道与 performing', () => {
  it('两个 inject 通道用字符串常量（不放 Symbol/types.ts）且带默认值', () => {
    expect(SOURCE).toContain("const PET_MOTION_ACTIVE_KEY = 'pet:motion-active'")
    expect(SOURCE).toContain("const PET_MOTION_OVERLAY_KEY = 'pet:motion-overlay'")
    expect(SOURCE).toContain('inject<Ref<boolean>>(PET_MOTION_ACTIVE_KEY, ref(false))')
    expect(SOURCE).toContain(
      'inject<Ref<Record<string, number> | null>>(PET_MOTION_OVERLAY_KEY, ref(null))'
    )
    // 通道 key 必须是字符串字面量：排除用 Symbol 定义（头注释里提到 Symbol 不算）
    expect(SOURCE).not.toMatch(/=\s*Symbol\(/)
  })

  it('performing 严格按契约三项取或（emotion / state / motion_active）', () => {
    expect(SOURCE).toMatch(
      /pet_emotion\.value !== 'neutral' \|\| props\.state !== 'idle' \|\| motion_active\.value/
    )
  })
})

describe('PET-29 · gaze 门控（非演出保持原语义）', () => {
  it('pointer 块被 performing 否判包裹（唯一入口）', () => {
    expect(SOURCE).toContain('if (!performing_now && pointer.active) {')
    expect(SOURCE).not.toContain('if (pointer.active) {')
  })

  it('非演出时的 gaze 计算逐字保留（0.35/0.75/0.55/10/7 原样）', () => {
    expect(SOURCE).toContain(
      'target.ParamEyeBallX = (target.ParamEyeBallX ?? 0) * 0.35 + pointer.x * 0.75'
    )
    expect(SOURCE).toContain(
      'target.ParamEyeBallY = (target.ParamEyeBallY ?? 0) * 0.35 + pointer.y * 0.55'
    )
    expect(SOURCE).toContain('target.ParamAngleX = pointer.x * 10')
    expect(SOURCE).toContain('target.ParamAngleY = pointer.y * 7')
  })

  it('演出中 gaze 归零分支存在（pose 没写则 0，防指针残值）', () => {
    expect(SOURCE).toContain('if (performing_now) {')
    expect(SOURCE).toContain('target.ParamAngleX = pose.ParamAngleX ?? 0')
    expect(SOURCE).toContain('target.ParamAngleY = pose.ParamAngleY ?? 0')
    expect(SOURCE).toContain('target.ParamEyeBallX = pose.ParamEyeBallX ?? 0')
    expect(SOURCE).toContain('target.ParamEyeBallY = pose.ParamEyeBallY ?? 0')
  })
})

describe('PET-29 · settle（SETTLE_MS=180，复用 frame 时钟）', () => {
  it('存在 SETTLE_MS=180 与上升沿记时', () => {
    expect(SOURCE).toContain('const SETTLE_MS = 180')
    expect(SOURCE).toContain('if (performing_now && !was_performing) settle_until = now + SETTLE_MS')
    expect(SOURCE).toContain('const settling = performing_now && now < settle_until')
  })

  it('settle 期间目标 = base idle（不含 emotion/overlay），之后才合并演出层', () => {
    expect(SOURCE).toContain("...pose_of(settling ? 'idle' : props.state)")
    expect(SOURCE).toContain('const pose = settling ? base : compose_motion(compose_pose(base))')
  })

  it('settle 复用现有 frame 时钟，没有在 frame 内另起循环', () => {
    const frame_body = SOURCE.slice(
      SOURCE.indexOf('function frame(): void {'),
      SOURCE.indexOf('function stop_loop')
    )
    expect(frame_body.length).toBeGreaterThan(0)
    expect(frame_body).not.toContain('requestAnimationFrame')
    expect((SOURCE.match(/function start_loop\(/g) ?? []).length).toBe(1)
  })
})

describe('PET-29 · overlay 合并顺序与归还', () => {
  it('合并顺序 pose_of→expression_of→emotion_of→overlay（调用嵌套即顺序）', () => {
    expect(SOURCE).toContain('compose_motion(compose_pose(base))')
    expect(SOURCE.indexOf('function compose_pose')).toBeLessThan(
      SOURCE.indexOf('function compose_motion')
    )
    expect(SOURCE.indexOf('const EMOTION_KEYS')).toBeLessThan(SOURCE.indexOf('const MOTION_KEYS'))
  })

  it('overlay 最后写入目标（同帧覆盖同名键）且只认 20 键白名单', () => {
    expect(SOURCE).toContain('pose[id] = value')
    expect(SOURCE).toContain('if (!(id in current) || !Number.isFinite(value)) continue')
  })

  it('overlay 为 null / 本帧未写某键时归还 base，防残值', () => {
    expect(SOURCE).toContain('const MOTION_KEYS = new Set<string>()')
    expect(SOURCE).toContain('const overlay = motion_overlay.value ?? {}')
    expect(SOURCE).toContain('for (const id of MOTION_KEYS)')
    expect(SOURCE).toContain('if (!(id in overlay)) pose[id] = pose[id] ?? 0')
  })
})

describe('PET-29 · 既有行为保留（不回归）', () => {
  it('excited 减幅摆动原样', () => {
    expect(SOURCE).toContain("if (pet_emotion.value === 'excited' && !reduced_motion) {")
    expect(SOURCE).toContain('target.ParamAngleZ = 14 + Math.sin(t * 7) * 12')
  })

  it('口型 / 眨眼 / 缓动 0.14 原样', () => {
    expect(SOURCE).toContain("if (props.state === 'speaking') {")
    expect(SOURCE).toContain('Math.sin(t * 11.3)')
    expect(SOURCE).toContain('props.level')
    expect(SOURCE).toContain('const blink_value = tick_blink(now)')
    expect(SOURCE).toContain('const next = current[id] + (to - current[id]) * 0.14')
  })

  it('EMOTION_KEYS 归还与 POSTURE_PARAMS/reduced-motion 语义原样', () => {
    expect(SOURCE).toContain('const EMOTION_KEYS')
    expect(SOURCE).toContain('for (const id of EMOTION_KEYS) {')
    expect(SOURCE).toContain('if (!(id in emotion)) pose[id] = base[id] ?? 0')
    expect(SOURCE).toContain('const POSTURE_PARAMS')
    expect(SOURCE).toContain('emotion_of(pet_emotion.value, !reduced_motion)')
  })

  it('未引入物理输出参数与任何 *2 参数（§1.1 禁表）', () => {
    expect(SOURCE).not.toMatch(
      /\bParam(?:33|34|35|81|82|83|84|43|10|11|12|6|5|7|8|9)\b/
    )
    expect(SOURCE).not.toMatch(/Param[A-Za-z]*2\b/)
  })
})