/**
 * 本文件用途：分屏（Split Pane）面板的拖拽控制。
 * 主要责任：
 *   1. pointer 拖拽改宽，过阻尼零回弹，拖拽期间由调用方给对侧挂遮罩（dragging 标志）；
 *   2. 双击手柄 → 强制 50/50；
 *   3. Escape（手柄聚焦时）→ 复位到初始宽度；
 *   4. 松手时本侧占比超过 COLLAPSE_RATIO（默认 82%）→ 调用 on_collapse 收起对侧；
 *   5. 手柄键盘微调 ←/→（role="separator" + aria-valuenow 要求的能力，不是附加装饰）。
 * 注意事项：
 *   - Escape 只在手柄上吃掉，别处照旧冒泡 —— 面板自己的「Esc 关闭」不能被抢；
 *   - 用 setPointerCapture 而不是裸 window 监听：指针滑出窗口也不会丢 pointerup；
 *   - 上限按视口比例而不是写死像素：写死的 max 会让「拖过头自动收起」这条规则永远触发不到。
 */
import { onBeforeUnmount, onMounted, ref, type Ref } from 'vue'

/** 松手后判定「挤爆了」的占比 */
const COLLAPSE_RATIO = 0.82
/** 允许拖到的最大占比（给对侧留一条可点的边） */
const MAX_RATIO = 0.92
/** 键盘微调步长，对齐 4px 网格 */
const KEY_STEP_PX = 16

export interface SplitPaneOptions {
  /** 面板宽度（px），受控写入 */
  width: Ref<number>;
  /** 初始 / 复位宽度 */
  initial: number;
  /** 最小宽度 */
  min: number;
  /** right = 面板贴右边（width = innerWidth - clientX）；left = 面板贴左边 */
  edge: 'left' | 'right';
  /** 松手后占比超阈值时的收起动作 */
  on_collapse?: () => void;
  /** 每次落定后的持久化 */
  on_commit?: (px: number) => void;
}

export function useSplitPane(options: SplitPaneOptions) {
  const { width, initial, min, edge, on_collapse, on_commit } = options
  /** 拖拽中：调用方据此挂遮罩 */
  const dragging = ref(false)
  /** 手柄元素（pointer capture、Escape 与方向键的归属都在它身上） */
  const grip_ref = ref<HTMLElement | null>(null)
  /** 当前视口下的上限，给 clamp 与 aria-valuemax 用 */
  const max = ref(Math.round(window.innerWidth * MAX_RATIO))

  function sync_max(): void {
    max.value = Math.round(window.innerWidth * MAX_RATIO)
  }

  onMounted(() => window.addEventListener('resize', sync_max))
  onBeforeUnmount(() => {
    window.removeEventListener('resize', sync_max)
    // 拖拽中途组件被卸载（比如路由切走）时，不能让 window 上的 pointermove 留下来
    window.removeEventListener('pointermove', on_move)
  })

  function clamp(px: number): number {
    return Math.min(max.value, Math.max(min, Math.round(px)))
  }

  function width_from_pointer(client_x: number): number {
    return edge === 'right' ? window.innerWidth - client_x : client_x
  }

  function on_move(event: PointerEvent): void {
    width.value = clamp(width_from_pointer(event.clientX))
  }

  function stop_resize(event: PointerEvent): void {
    dragging.value = false
    // 每次按下只挂一组监听，收尾必须成对摘掉（否则 pointermove 会逐次叠加）
    window.removeEventListener('pointermove', on_move)
    grip_ref.value?.releasePointerCapture?.(event.pointerId)
    // 拖过头就当作「我要的是整屏」—— 收起对侧，而不是留一条 12px 的缝
    if (width.value / window.innerWidth > COLLAPSE_RATIO) {
      on_collapse?.()
      return
    }
    on_commit?.(width.value)
  }

  function start_resize(event: PointerEvent): void {
    event.preventDefault()
    dragging.value = true
    grip_ref.value?.setPointerCapture?.(event.pointerId)
    window.addEventListener('pointermove', on_move)
    window.addEventListener('pointerup', stop_resize, { once: true })
  }

  /** 双击手柄：左右均分 */
  function reset_to_half(): void {
    width.value = clamp(Math.round(window.innerWidth / 2))
    on_commit?.(width.value)
  }

  /** Escape 复位 / ←→ 微调，绑在手柄上 */
  function on_grip_keydown(event: KeyboardEvent): void {
    if (event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      width.value = clamp(initial)
      on_commit?.(width.value)
      return
    }
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault()
      event.stopPropagation()
      const grow = (event.key === 'ArrowRight') === (edge === 'left')
      width.value = clamp(width.value + (grow ? KEY_STEP_PX : -KEY_STEP_PX))
      on_commit?.(width.value)
    }
  }

  return { dragging, grip_ref, max, start_resize, reset_to_half, on_grip_keydown }
}
