/**
 * 本文件用途：PET-24 / G6-D1 —— `PetWindow.vue` 待机低频周期上报的源码门禁。
 * 依据契约：
 *   - doc/电子规划/p4/report/PET-Wave5-G6-真壳验收.md §2 B/J-6（IPC b2→b5 逐字冻结）
 *     与 §3 G6-D1（立卡：PetWindow 低频待机周期上报）；
 *   - PET-20 报告 §6.3（上报节奏明确留在卡外、点名 PetWindow）。
 * 为什么是静态门禁而不是运行时用例：
 *   - PET-18 的 `vitest.config.ts` 明令测试**不得 import `.vue`**（不加载 @vitejs/plugin-vue），
 *     `package.json` / `vitest.config.ts` 也不在本卡白名单 → 无法挂载 PetWindow 去跑 fake timers；
 *   - 因此本文件只钉源码结构不变量（低频、门控、复用节流、清理），**不是运行时/真壳证据**；
 *     250ms 节奏能否让 IPC 跟随 tracker、J-6 <8px 是否达标，留主控 G-6 同帧复测。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const SOURCE = readFileSync(new URL('../src/views/PetWindow.vue', import.meta.url), 'utf8')

function idle_interval_body(): string {
  const match = SOURCE.match(
    /idle_emit_timer = window\.setInterval\(\(\) => \{([\s\S]*?)\}, IDLE_EMIT_INTERVAL\)/
  )
  if (!match) throw new Error('没有找到 idle_emit_timer = setInterval(..., IDLE_EMIT_INTERVAL)')
  return match[1]
}

function unmount_body(): string {
  const match = SOURCE.match(/onBeforeUnmount\(\(\) => \{([\s\S]*?)\n\}\)/)
  if (!match) throw new Error('没有找到 onBeforeUnmount 块')
  return match[1]
}

describe('PET-24 · 待机周期上报间隔', () => {
  it('IDLE_EMIT_INTERVAL 是低频常量（≥200ms，≤5 次/秒，且不逐帧）', () => {
    const match = SOURCE.match(/const IDLE_EMIT_INTERVAL = (\d+)/)
    expect(match).not.toBeNull()
    const value = Number(match?.[1])
    expect(Number.isInteger(value)).toBe(true)
    expect(value).toBeGreaterThanOrEqual(200)
    expect(value).toBeLessThanOrEqual(1000)
  })

  it('全文件只有一个 setInterval，且周期使用 IDLE_EMIT_INTERVAL', () => {
    expect((SOURCE.match(/setInterval\(/g) ?? []).length).toBe(1)
    expect(SOURCE).toContain('let idle_emit_timer = 0')
    expect(idle_interval_body().length).toBeGreaterThan(0)
  })

  it('周期注册在 setup_observer() + 首次 schedule_emit() 之后（挂载顺序）', () => {
    const observer_at = SOURCE.indexOf('setup_observer()\n  schedule_emit()')
    const timer_at = SOURCE.indexOf('idle_emit_timer = window.setInterval(')
    expect(observer_at).toBeGreaterThan(-1)
    expect(timer_at).toBeGreaterThan(observer_at)
  })
})

describe('PET-24 · 门控与复用（不重写节流/dedup）', () => {
  it('回调先做 disposed / visible 门控，隐藏与卸载态不上报', () => {
    const body = idle_interval_body()
    expect(body).toContain('disposed')
    expect(body).toContain('visible.value')
    expect(body.indexOf('disposed')).toBeLessThan(body.indexOf('schedule_emit()'))
    expect(body.indexOf('visible.value')).toBeLessThan(body.indexOf('schedule_emit()'))
  })

  it('回调复用 schedule_emit，不直接 emit_regions / invoke（不绕过 100ms 节流与 last_key 去重）', () => {
    const body = idle_interval_body()
    expect(body).toContain('schedule_emit()')
    expect(body).not.toContain('emit_regions(')
    expect(body).not.toContain('invoke(')
    expect(body).not.toContain('requestAnimationFrame')
  })

  it('既有节流与去重语义原样保留（MIN_INTERVAL=100 / last_key 短路）', () => {
    expect(SOURCE).toContain('const MIN_INTERVAL = 100')
    expect(SOURCE).toContain("if (key === last_key) return")
    expect(SOURCE).toContain('function schedule_emit()')
  })

  it('事件门控的 schedule_emit 调用全部保留（周期是 additive，不替代事件）', () => {
    expect((SOURCE.match(/schedule_emit\(\)/g) ?? []).length).toBeGreaterThanOrEqual(5)
  })
})

describe('PET-24 · 卸载清理', () => {
  it('onBeforeUnmount 清理 idle_emit_timer 并清零，不留孤儿 interval', () => {
    const body = unmount_body()
    expect(body).toContain('window.clearInterval(idle_emit_timer)')
    expect(body).toContain('idle_emit_timer = 0')
  })

  it('清理块位于 disposed = true 之后（先置位再拆定时器）', () => {
    const body = unmount_body()
    expect(body.indexOf('disposed = true')).toBeGreaterThanOrEqual(0)
    expect(body.indexOf('disposed = true')).toBeLessThan(
      body.indexOf('window.clearInterval(idle_emit_timer)')
    )
  })
})