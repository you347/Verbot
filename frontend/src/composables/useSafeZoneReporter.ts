/**
 * 本文件用途：安全区上报的生命周期编排（触发 → 120ms 去抖 → 全量上报）。
 * 依据契约：
 *   - doc/电子规划/p4/悬浮助手-升级设计.md §5.2（上报体）/ §7.2（重算时机）
 *   - doc/电子规划/p4/cards/PET-3-SAFEZONE.md 动作 3 / 4 / 10
 * 主要责任：
 *   1. 监听 resize / visibilitychange / 路由切换 / ui.side_open / DPR 变化 / body 子树变更 /
 *      Tauri 窗口聚焦（最小化恢复）/ 侧栏过渡结束；
 *   2. 各类触发统一收敛到 120ms 去抖，到点后做一次全量上报（不做增量）；
 *   3. 卸载时把监听、观察者、定时器全部退订干净。
 * 说明：
 *   - 这里只「触发」，几何计算全在 useSafeZone 的 collectForbidden()；
 *   - 不做任何避让/吸附/淡出，那些属于 Rust（PET-1）；
 *   - 上报走 stores/pet.ts，浏览器态（无 `__TAURI__`）自动 no-op，不会抛错。
 */
import { onBeforeUnmount, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useSafeZone } from '@/composables/useSafeZone'
import { usePetStore } from '@/stores/pet'
import { useUiStore } from '@/stores/ui'

/** 去抖窗口：布局抖动期（侧栏动画、模态框过渡）合并成一次上报 */
const DEBOUNCE_MS = 120

export function useSafeZoneReporter() {
  const router = useRouter()
  const ui = useUiStore()
  const pet = usePetStore()
  const { collectForbidden, SELECTORS } = useSafeZone()

  let timer: number | null = null
  let observer: MutationObserver | null = null
  let dpr_media: MediaQueryList | null = null
  let unhook_route: (() => void) | null = null
  let unlisten_focus: (() => void) | null = null
  let disposed = false

  /** 组织上报体，字段名与设计 §5.2 逐字对齐，单位 CSS 逻辑像素 */
  function build_payload() {
    return {
      origin: { x: 0, y: 0 },
      scale: window.devicePixelRatio,
      viewport: { w: window.innerWidth, h: window.innerHeight },
      forbidden: collectForbidden()
    }
  }

  function flush(): void {
    timer = null
    if (disposed) return
    const payload = build_payload()
    if (import.meta.env.DEV) {
      console.info(
        `[safe-zone] forbidden=${payload.forbidden.length} viewport=${payload.viewport.w}x${payload.viewport.h} dpr=${payload.scale}`,
        JSON.stringify(payload.forbidden)
      )
    }
    void pet.report_safe_zones(payload)
  }

  function schedule(): void {
    if (disposed) return
    if (timer !== null) window.clearTimeout(timer)
    timer = window.setTimeout(flush, DEBOUNCE_MS)
  }

  function on_resize(): void {
    schedule()
  }

  function on_visibility(): void {
    if (document.visibilityState === 'visible') schedule()
  }

  /**
   * 窗口最小化不会改变内容尺寸，resize / visibilitychange 都可能不触发，
   * 所以再订阅 Tauri 的窗口聚焦事件；恢复后必定重报一次，不沿用最小化前的旧值。
   */
  function bind_tauri_focus(): void {
    const t = (
      window as unknown as {
        __TAURI__?: {
          event?: { listen?: (name: string, handler: () => void) => Promise<() => void> }
        }
      }
    ).__TAURI__
    if (!t?.event?.listen) return
    void t.event
      .listen('tauri://focus', () => schedule())
      .then((off) => {
        if (disposed) {
          off()
          return
        }
        unlisten_focus = off
      })
      .catch(() => {})
  }

  /**
   * ≤768px 抽屉靠 transform 过渡（200ms）开合：class 变化后 120ms 去抖会落在动画中途，
   * 量到的是半遮挡侧栏。等 transitionend 落定后再补报一次，关闭后才会回落到 2 条。
   */
  function on_transition_end(event: TransitionEvent): void {
    if (event.propertyName !== 'transform') return
    const target = event.target
    if (target instanceof Element && target.matches(SELECTORS.sidebar_docked)) schedule()
  }

  /** DPR 变化不能一次绑定到底，每次变化后按新 DPR 重建 media query */
  function bind_dpr(): void {
    unbind_dpr()
    dpr_media = window.matchMedia(`(resolution: ${window.devicePixelRatio}dppx)`)
    dpr_media.addEventListener('change', on_dpr_change)
  }

  function unbind_dpr(): void {
    if (!dpr_media) return
    dpr_media.removeEventListener('change', on_dpr_change)
    dpr_media = null
  }

  function on_dpr_change(): void {
    bind_dpr()
    schedule()
  }

  /** 侧栏展开/收起（收起态不算安全区，由 collectForbidden 判定） */
  watch(() => ui.side_open, () => schedule())

  onMounted(() => {
    disposed = false

    window.addEventListener('resize', on_resize)
    document.addEventListener('visibilitychange', on_visibility)
    document.addEventListener('transitionend', on_transition_end)
    unhook_route = router.afterEach(() => schedule())
    bind_dpr()
    bind_tauri_focus()

    if (document.body) {
      observer = new MutationObserver(() => schedule())
      observer.observe(document.body, {
        childList: true,
        subtree: true,
        attributes: true,
        attributeFilter: ['class', 'style']
      })
    }

    schedule()
  })

  onBeforeUnmount(() => {
    disposed = true

    if (timer !== null) {
      window.clearTimeout(timer)
      timer = null
    }

    window.removeEventListener('resize', on_resize)
    document.removeEventListener('visibilitychange', on_visibility)
    document.removeEventListener('transitionend', on_transition_end)

    if (unlisten_focus) {
      unlisten_focus()
      unlisten_focus = null
    }

    if (unhook_route) {
      unhook_route()
      unhook_route = null
    }

    unbind_dpr()

    if (observer) {
      observer.disconnect()
      observer = null
    }
  })
}