/**
 * 本文件用途：采集「不可被浮窗遮挡」的禁区矩形（安全区）。
 * 依据契约：
 *   - doc/电子规划/p4/悬浮助手-升级设计.md §5.2（上报体）/ §5.4（坐标系）/ §7.1（禁区清单）
 *   - doc/电子规划/p4/cards/PET-3-SAFEZONE.md 动作 1 / 2 / 6
 * 主要责任：
 *   1. 用固定选择器表读取真实 DOM 的 getBoundingClientRect；
 *   2. 按禁区规则外扩（Composer 上沿 +24px）、clamp 到当前视口、丢弃退化矩形；
 *   3. 极小窗口（<640 × <480）只保留 Composer 与模态框两类。
 * 说明：
 *   - 坐标一律相对主窗口客户区左上角，单位 CSS 逻辑像素；本卡 origin 固定 (0, 0)；
 *   - 本层只负责「量出来、报上去」。避让/吸附/躲闪/淡出全部在 Rust（PET-1），前端不得实现；
 *   - 选择器拿不到时只 console.warn 一次（Set 去重），绝不猜一个假矩形。
 */
import type { Rect } from '@/components/pet/types'

/** 禁区选择器表。改这里之前先改设计 §7.1，并通知 PET-1 同步 Rust 侧口径 */
export const SELECTORS = {
  /** 左侧栏展开态（≤768px 抽屉打开）：同时具备 .side 与 .is-open */
  sidebar_open: '.side.is-open',
  /** 左侧栏停靠态（>768px 常驻展开）：AppSidebar 根类名，见下方 collect_sidebar 说明 */
  sidebar_docked: '.side',
  /** 输入条根元素（ComposerBar.vue 根类名），上沿额外外扩 24px */
  composer: '.composer',
  /** 模态框：全部收集（PlanReviewDialog / ToolPermissionDialog 等） */
  dialog: '[role="dialog"]',
  /** TTS 字幕条：仓库中暂无可命中容器，查不到直接跳过，不编造 */
  subtitle: '.tts-subtitle'
} as const

/** Composer 上沿外扩量（给输入框上方的建议条/工具栏留出安全间距） */
const COMPOSER_TOP_GAP = 24
/** 主窗口右上角窗口控制区：不依赖 DOM，恒定 240 × 48 */
const TITLEBAR_SLOT = { w: 240, h: 48 } as const
/** 极小窗口阈值：低于此值只报 Composer + 模态框 */
const MIN_VIEWPORT_W = 640
const MIN_VIEWPORT_H = 480

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max)
}

export function useSafeZone() {
  /** 已告警过的选择器键，避免每次重算都刷屏 */
  const warned = new Set<string>()

  function warn_once(key: string, message: string): void {
    if (warned.has(key)) return
    warned.add(key)
    console.warn(`[safe-zone] ${message}，已跳过该禁区`)
  }

  /**
   * 量一个元素并规整成视口内的 Rect：
   * 先减去上沿外扩，再四边 clamp 到 [0, innerWidth] × [0, innerHeight]，
   * 最后丢弃 w<=0 或 h<=0 的退化矩形。
   * 退化分两种，都静默丢弃、不告警：
   *   - 隐藏模态框（display:none / 未打开，0×0）——属正常态；
   *   - 抽屉收起时侧栏被 translateX(-100%) 移出视口——也属正常态。
   */
  function measure(el: Element | null, top_gap = 0): Rect | null {
    if (!el) return null
    const box = el.getBoundingClientRect()
    const vw = window.innerWidth
    const vh = window.innerHeight
    const left = clamp(box.left, 0, vw)
    const right = clamp(box.right, 0, vw)
    const top = clamp(box.top - top_gap, 0, vh)
    const bottom = clamp(box.bottom, 0, vh)
    const rect: Rect = { x: left, y: top, w: right - left, h: bottom - top }
    if (!Number.isFinite(rect.w) || !Number.isFinite(rect.h)) return null
    if (rect.w <= 0 || rect.h <= 0) return null
    return rect
  }

  /**
   * 左侧栏。真实 DOM 有两种形态（以 AppSidebar.vue 实测为准，不是设计稿拍脑袋）：
   *   - >768px：桌面停靠态，.side 恒在（260 × 满高），没有「收起」这个概念；
   *   - ≤768px：抽屉态，展开时追加 .is-open，收起时 transform: translateX(-100%) 移出视口。
   * 所以先取展开态，再退回停靠态；离屏抽屉会被 clamp 成 w=0 自动丢弃。
   */
  function collect_sidebar(): Rect | null {
    const el =
      document.querySelector(SELECTORS.sidebar_open) ?? document.querySelector(SELECTORS.sidebar_docked)
    if (!el) {
      warn_once(
        'missing:sidebar',
        `选择器 "${SELECTORS.sidebar_open}" / "${SELECTORS.sidebar_docked}" 均未命中`
      )
      return null
    }
    return measure(el)
  }

  /** Composer：查询可能短暂失败（路由切换中），跳过而不是崩 */
  function collect_composer(): Rect | null {
    const el = document.querySelector(SELECTORS.composer)
    if (!el) {
      warn_once('missing:composer', `选择器 "${SELECTORS.composer}" 未命中`)
      return null
    }
    return measure(el, COMPOSER_TOP_GAP)
  }

  function collect_dialogs(): Rect[] {
    const out: Rect[] = []
    document.querySelectorAll(SELECTORS.dialog).forEach((el) => {
      const rect = measure(el)
      if (rect) out.push(rect)
    })
    return out
  }

  /** 右上角窗口控制区：纯常量，不查 DOM */
  function titlebar_rect(): Rect | null {
    const vw = window.innerWidth
    if (!Number.isFinite(vw) || vw <= 0) return null
    const w = Math.min(vw, TITLEBAR_SLOT.w)
    return { x: vw - w, y: 0, w, h: TITLEBAR_SLOT.h }
  }

  /**
   * 全量采集禁区矩形。
   * 顺序固定为：Composer → 模态框 → 左侧栏 → 右上角 → 字幕条（极小窗口只留前两组）。
   */
  function collectForbidden(): Rect[] {
    const vw = window.innerWidth
    const vh = window.innerHeight
    const tiny = vw < MIN_VIEWPORT_W || vh < MIN_VIEWPORT_H
    const out: Rect[] = []

    const composer = collect_composer()
    if (composer) out.push(composer)

    out.push(...collect_dialogs())

    if (tiny) return out

    const sidebar = collect_sidebar()
    if (sidebar) out.push(sidebar)

    const titlebar = titlebar_rect()
    if (titlebar) out.push(titlebar)

    const subtitle = measure(document.querySelector(SELECTORS.subtitle))
    if (subtitle) out.push(subtitle)

    return out
  }

  return { collectForbidden, SELECTORS }
}