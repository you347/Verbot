// @vitest-environment happy-dom
/**
 * 本文件用途：PET-18 动作 4（stage 2）—— `useSafeZone.collectForbidden()` 的采集口径钉桩。
 * 依据契约：
 *   - doc/电子规划/p4/cards/PET-18-TESTBASE.md §3 动作 4（允许放弃，判据见 V-6）
 *   - doc/电子规划/p4/悬浮助手-升级设计.md §7.1（禁区清单）
 *   - desktop/src-tauri/src/hit.rs 的 4 个 Rust 用例（empty_regions_is_full_passthrough /
 *     hit_and_miss / intersect_is_strict_on_edges / forbidden_scale_conversion）
 * 说明：
 *   - 本文件靠 `// @vitest-environment happy-dom` 起 DOM，不 import 任何 `.vue`
 *     （vitest.config.ts 不加载 @vitejs/plugin-vue，见该文件头注释）；
 *   - happy-dom 的 getBoundingClientRect 恒返回全 0，因此每个用例都显式打桩矩形，
 *     「不可见元素」就是不打桩的那条（全 0 走的是与真实浏览器 display:none 相同的退化路径）；
 *   - **交集/合并的口径不在本层**：collectForbidden 只负责「量出来、报上去」，
 *     重叠矩形的严格边判定在 Rust（hit.rs::intersect_is_strict_on_edges）。
 *     在测试里重写一份相交逻辑等于测自己的代码，故本文件只钉「一命中一矩形、不重不漏、
 *     退化丢弃、外扩与 clamp」这些确属本层的行为，并把 Rust 侧同一口径的用例名写在断言消息里。
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { useSafeZone } from '@/composables/useSafeZone'

interface Box {
  left: number
  top: number
  right: number
  bottom: number
}

function setViewport(w: number, h: number): void {
  Object.defineProperty(window, 'innerWidth', { value: w, configurable: true, writable: true })
  Object.defineProperty(window, 'innerHeight', { value: h, configurable: true, writable: true })
}

/** 给元素打桩 getBoundingClientRect（happy-dom 默认全 0，无法表达「看得见」） */
function setBox(el: Element, box: Box): void {
  const width = box.right - box.left
  const height = box.bottom - box.top
  el.getBoundingClientRect = () =>
    ({
      x: box.left,
      y: box.top,
      left: box.left,
      top: box.top,
      right: box.right,
      bottom: box.bottom,
      width,
      height,
      toJSON: () => ({})
    }) as DOMRect
}

function el(selector: string): Element {
  const found = document.querySelector(selector)
  if (!found) throw new Error(`用例前置失败：DOM 里没有 ${selector}`)
  return found
}

beforeEach(() => {
  document.body.innerHTML = ''
  setViewport(1280, 800)
})

describe('PET-18 动作 4-① · 空命中区', () => {
  it('极小视口 + 空 DOM → 返回空数组（tiny 分支只剩 Composer 与模态框，两者都不存在）', () => {
    setViewport(600, 400)
    const { collectForbidden } = useSafeZone()
    // 与 hit.rs 的 empty_regions_is_full_passthrough 同一口径：没有禁区就没有避让
    expect(collectForbidden()).toEqual([])
  })

  it('常规视口 + 空 DOM → 只剩右上角常量矩形，DOM 无命中时不编造其它矩形', () => {
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden()).toEqual([{ x: 1040, y: 0, w: 240, h: 48 }])
  })

  it('宽度为 0 的视口 → 常量矩形也被丢弃', () => {
    setViewport(0, 800)
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden()).toEqual([])
  })
})

describe('PET-18 动作 4-② · 重叠矩形：一命中一矩形，合并在 Rust 不在本层', () => {
  it('两个互相重叠的模态框 → 各出一份，顺序即 DOM 顺序', () => {
    document.body.innerHTML = '<div role="dialog" id="a"></div><div role="dialog" id="b"></div>'
    setBox(el('#a'), { left: 100, top: 100, right: 300, bottom: 200 })
    setBox(el('#b'), { left: 150, top: 150, right: 400, bottom: 300 })
    const { collectForbidden } = useSafeZone()
    const rects = collectForbidden()
    const dialogs = rects.filter((r) => r.y >= 100)
    expect(dialogs).toEqual([
      { x: 100, y: 100, w: 200, h: 100 },
      { x: 150, y: 150, w: 250, h: 150 }
    ])
  })

  it('贴视口右边缘的元素 → 按边 clamp 后仍保留（严格边口径见 hit.rs::intersect_is_strict_on_edges）', () => {
    document.body.innerHTML = '<div role="dialog" id="edge"></div>'
    // right 正好等于 innerWidth：不算越界，w>0，保留
    setBox(el('#edge'), { left: 1180, top: 100, right: 1280, bottom: 200 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden().some((r) => r.x === 1180 && r.w === 100)).toBe(true)
  })

  it('完全移出视口右侧的元素 → clamp 后 w=0，被丢弃（与 hit.rs 的「边相接不算相交」同向）', () => {
    document.body.innerHTML = '<div role="dialog" id="off"></div>'
    setBox(el('#off'), { left: 1280, top: 100, right: 1380, bottom: 200 })
    const { collectForbidden } = useSafeZone()
    // 只剩常量矩形，off 没进来
    expect(collectForbidden()).toEqual([{ x: 1040, y: 0, w: 240, h: 48 }])
  })
})

describe('PET-18 动作 4-③ · 不可见 / 零尺寸矩形被丢弃', () => {
  it('0×0 元素（未打开的模态框）被丢弃，与 SpeechBubble.vue rect() 的 !r.width||!r.height 同口径', () => {
    document.body.innerHTML = '<div role="dialog" id="hidden"></div>'
    setBox(el('#hidden'), { left: 0, top: 0, right: 0, bottom: 0 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden()).toEqual([{ x: 1040, y: 0, w: 240, h: 48 }])
  })

  it('happy-dom 默认未打桩（全 0 矩形）的元素同样被丢弃', () => {
    document.body.innerHTML = '<div class="composer"></div><aside class="side"></aside>'
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden()).toEqual([{ x: 1040, y: 0, w: 240, h: 48 }])
  })

  it('抽屉收起（整条被 translateX 移出左边界）→ clamp 后 w=0，丢弃', () => {
    document.body.innerHTML = '<aside class="side is-open"></aside>'
    setBox(el('.side.is-open'), { left: -260, top: 0, right: 0, bottom: 800 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden()).toEqual([{ x: 1040, y: 0, w: 240, h: 48 }])
  })

  it('有宽无高（h=0）也丢', () => {
    document.body.innerHTML = '<div role="dialog" id="flat"></div>'
    setBox(el('#flat'), { left: 10, top: 10, right: 200, bottom: 10 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden()).toEqual([{ x: 1040, y: 0, w: 240, h: 48 }])
  })
})

describe('PET-18 动作 4-④ · 外扩 / clamp / 采集顺序', () => {
  it('Composer 上沿外扩 24px（COMPOSER_TOP_GAP）', () => {
    document.body.innerHTML = '<div class="composer"></div>'
    setBox(el('.composer'), { left: 0, top: 700, right: 1280, bottom: 800 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden()[0]).toEqual({ x: 0, y: 676, w: 1280, h: 124 })
  })

  it('超出视口的部分被 clamp 到边界内', () => {
    document.body.innerHTML = '<div role="dialog" id="big"></div>'
    setBox(el('#big'), { left: -50, top: -50, right: 2000, bottom: 1200 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden().some((r) => r.x === 0 && r.y === 0 && r.w === 1280 && r.h === 800)).toBe(true)
  })

  it('顺序固定为 Composer → 模态框 → 左侧栏 → 右上角 → 字幕条', () => {
    document.body.innerHTML =
      '<aside class="side"></aside><div class="composer"></div>' +
      '<div role="dialog"></div><div class="tts-subtitle"></div>'
    setBox(el('.side'), { left: 0, top: 0, right: 260, bottom: 800 })
    setBox(el('.composer'), { left: 0, top: 700, right: 1280, bottom: 800 })
    setBox(el('[role="dialog"]'), { left: 400, top: 200, right: 800, bottom: 500 })
    setBox(el('.tts-subtitle'), { left: 0, top: 600, right: 400, bottom: 640 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden().map((r) => `${r.x},${r.y}`)).toEqual([
      '0,676', // composer（上沿 -24）
      '400,200', // dialog
      '0,0', // sidebar
      '1040,0', // titlebar 常量
      '0,600' // subtitle
    ])
  })

  it('极小视口只保留 Composer + 模态框（侧栏/右上角/字幕条都不报）', () => {
    setViewport(600, 400)
    document.body.innerHTML =
      '<aside class="side"></aside><div class="composer"></div><div class="tts-subtitle"></div>'
    setBox(el('.side'), { left: 0, top: 0, right: 260, bottom: 400 })
    setBox(el('.composer'), { left: 0, top: 300, right: 600, bottom: 400 })
    setBox(el('.tts-subtitle'), { left: 0, top: 200, right: 300, bottom: 240 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden()).toEqual([{ x: 0, y: 276, w: 600, h: 124 }])
  })

  it('侧栏优先取展开态 .side.is-open，命中不到才退回停靠态 .side', () => {
    document.body.innerHTML = '<aside class="side"></aside>'
    setBox(el('.side'), { left: 0, top: 0, right: 260, bottom: 800 })
    const { collectForbidden } = useSafeZone()
    expect(collectForbidden().some((r) => r.w === 260)).toBe(true)
  })

  it('SELECTORS 表与设计 §7.1 逐字对齐（改动选择器必须先改设计）', () => {
    const { SELECTORS } = useSafeZone()
    expect(SELECTORS).toEqual({
      sidebar_open: '.side.is-open',
      sidebar_docked: '.side',
      composer: '.composer',
      dialog: '[role="dialog"]',
      subtitle: '.tts-subtitle'
    })
  })
})
