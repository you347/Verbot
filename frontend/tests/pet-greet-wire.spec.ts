/**
 * 本文件用途：PET-32 / Wave7 Lane D —— `PetWindow.vue`「动作 player 接线 + 启动 greet 一次性」源码门禁。
 * 依据契约：
 *   - doc/电子规划/p4/cards/PET-32-MOTION-WIRE-GREET.md（动作 1~6 / 验收 V-1）
 *   - doc/电子规划/p4/PET-Wave7-派发说明.md §1.3（player API）/ §1.4（inject 通道）/ §1.6（greet 仅一次/mount）
 * 为什么是静态门禁而不是运行时用例：
 *   - PET-18 的 `vitest.config.ts` 明令测试**不得 import `.vue`**（不加载 @vitejs/plugin-vue），
 *     `package.json` / `vitest.config.ts` 也不在本卡白名单 → 无法挂载 PetWindow 跑 fake timers；
 *   - 因此本文件用 node:fs 读 SFC 源码钉结构不变量（范式同 `pet-idle-emit.spec.ts`），**不是运行时/真壳证据**；
 *     V-2（真壳 reload→greet 可见、motion_active gaze 暂停、overlay 归还、toggle 不重播）由主控跑。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const SOURCE = readFileSync(new URL('../src/views/PetWindow.vue', import.meta.url), 'utf8')

function unmount_body(): string {
  const match = SOURCE.match(/onBeforeUnmount\(\(\) => \{([\s\S]*?)\n\}\)/)
  if (!match) throw new Error('没有找到 onBeforeUnmount 块')
  return match[1]
}

function pet_visible_body(): string {
  const match = SOURCE.match(/function on_pet_visible\(payload: unknown\): void \{([\s\S]*?)\n\}/)
  if (!match) throw new Error('没有找到 on_pet_visible 块')
  return match[1]
}

describe('PET-32 · player 实例化与 provide 通道', () => {
  it('import useMotionPlayer(C) 与 CLIPS(B)', () => {
    expect(SOURCE).toMatch(
      /import\s*\{[^}]*useMotionPlayer[^}]*\}\s*from\s*'@\/components\/pet\/useMotionPlayer'/
    )
    expect(SOURCE).toMatch(/import\s*\{[^}]*CLIPS[^}]*\}\s*from\s*'@\/components\/pet\/motionClips'/)
  })

  it('setup 内实例化 player = useMotionPlayer(CLIPS)', () => {
    expect(SOURCE).toContain('const player = useMotionPlayer(CLIPS)')
  })

  it('provide 两个冻结字符串通道，指向 player.active / player.overlay', () => {
    expect(SOURCE).toContain("provide('pet:motion-active', player.active)")
    expect(SOURCE).toContain("provide('pet:motion-overlay', player.overlay)")
  })

  it('通道 key 是字符串字面量，不用 Symbol（types.ts 零运行时）', () => {
    expect(SOURCE).not.toMatch(/=\s*Symbol\(/)
  })
})

describe('PET-32 · 启动 greet 仅一次/mount', () => {
  it('greeted 一次性守卫存在，play(\'greet\') 在 !greeted 分支内', () => {
    expect(SOURCE).toMatch(/let greeted = false/)
    expect(SOURCE).toMatch(/if \(!greeted\) \{\s*greeted = true\s*player\.play\('greet'\)\s*\}/)
  })

  it('greet 挂在 mount 自叫醒处（pet_set_visible 仍在），不在 on_pet_visible 重播', () => {
    expect(SOURCE).toContain("invoke('pet_set_visible', { visible: true })")
    // 自叫醒 invoke 之后才是 greet 守卫（同一 onMounted 尾部）
    expect(SOURCE.indexOf("invoke('pet_set_visible', { visible: true })")).toBeLessThan(
      SOURCE.indexOf("player.play('greet')")
    )
    // visible toggle 回调体内不含 play('greet')（后续 toggle 不重播）
    expect(pet_visible_body()).not.toContain("play('greet')")
  })
})

describe('PET-32 · 卸载清理', () => {
  it('onBeforeUnmount 含 player.dispose()（清 rAF + visibility 监听，无孤儿）', () => {
    expect(unmount_body()).toContain('player.dispose()')
  })
})

describe('PET-32 · 既有行为不回归', () => {
  it('情绪 provide / 冷却 / 回落 / try_emotion 字符串仍在', () => {
    expect(SOURCE).toContain("const PET_EMOTION_KEY = 'pet:emotion'")
    expect(SOURCE).toContain('provide<Ref<PetEmotion>>(PET_EMOTION_KEY, pet_emotion)')
    expect(SOURCE).toContain('const EMOTION_HOLD_MS = 1600')
    expect(SOURCE).toContain('const EMOTION_COOLDOWN_MS = 10_000')
    expect(SOURCE).toContain('function try_emotion(')
    expect(SOURCE).toContain('function fall_back_to_idle(')
  })

  it('命中区上报 / 低频待机 / 尺寸档位 / 穿透自叫醒字符串仍在', () => {
    expect(SOURCE).toContain("invoke('pet_report_hit_regions', { regions })")
    expect(SOURCE).toContain('const IDLE_EMIT_INTERVAL = 250')
    expect(SOURCE).toContain('const MIN_INTERVAL = 100')
    expect(SOURCE).toContain('const PET_RATIOS: readonly number[] = [0.3, 0.5, 1, 1.5]')
    expect(SOURCE).toContain("invoke('pet_set_visible', { visible: true })")
  })

  it('未引入物理输出参数与任何 *2 参数（§1.1 禁表，D 不写参数）', () => {
    expect(SOURCE).not.toMatch(/\bParam(?:33|34|35|81|82|83|84|43|10|11|12|6|5|7|8|9)\b/)
    expect(SOURCE).not.toMatch(/Param[A-Za-z]*2\b/)
  })
})