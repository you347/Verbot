/**
 * 本文件用途：SE-5 轮次锚点导航（↑/↓ 逐轮、isJumping 锁、stick-to-bottom）。
 * 依据契约：
 *   - SE-5 卡动作 4：data-round/data-message-id 锚点；scrollIntoView smooth + flash 1.2s；
 *     isJumping 锁（scrollend 或 600ms 超时解锁）；±80px 吸底；新消息计数；不偷滚动焦点。
 *   - 锚点真源 = message-id（像素只作 DOM 当前位置）；与 SE-4 minimap 复用同一锚点属性。
 * 边界：
 *   - 滚动跟随的「流式增高」仍由 ConversationPanel 既有 useStreamFollow 负责；
 *     本 composable 只在「消息条数增加」时判断吸底/计数，不复制 ResizeObserver 跟随；
 *   - 键盘只在可编辑元素/修饰键/已 preventDefault 之外生效，避免抢输入法/命令面板。
 */
import { onBeforeUnmount, ref, watch, type Ref } from 'vue'

export interface TurnAnchor {
  round: number
  /** user 消息落库 id（>0）；id<=0 的临时轮为 null，只用于 round 锚点 */
  message_id: number | null
  title: string
}

export interface TurnNavOptions {
  /** 会话滚动容器（.stream）；由 Dashboard 从 ConversationPanel 暴露的 scroll_el 获取 */
  get_scroll_el: () => HTMLElement | null
  /** 当前轮次锚点（Dashboard 按 buildTurnIndex 口径 + user 消息 id 生成） */
  turns: () => readonly TurnAnchor[]
  /** 消息条数（用于吸底/新消息计数） */
  message_count?: () => number
  /** 消息流尾部指纹：只有 tail 变化才算「新到」；prepend 旧页（tail 不变）不计数 */
  tail_key?: () => string | null
  /** 会话切换键：变化时重置计数与吸底态 */
  context_key?: () => string | null | undefined
}

export interface TurnNav {
  is_jumping: Ref<boolean>
  at_bottom: Ref<boolean>
  new_count: Ref<number>
  current_round: Ref<number>
  bind(): void
  dispose(): void
  jump_to_round(round: number): boolean
  jump_to_message(message_id: number): boolean
  /** outline 点击：按任务卡 data-task-id 锚点滚动 + 闪光（不改路由/不重渲/不增删 DOM 子节点） */
  jump_to_task(task_id: number, round?: number): boolean
  next_turn(): boolean
  prev_turn(): boolean
  jump_to_bottom(): void
}

export const STICK_BOTTOM_PX = 80
export const JUMP_UNLOCK_MS = 600
export const JUMP_FLASH_MS = 1200

const FLASH_CLASS = 'se-anchor-flash'

function is_editable_target(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  if (!el) return false
  const tag = el.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (el.isContentEditable) return true
  return !!el.closest('[contenteditable="true"], [role="textbox"]')
}

function reduced_motion(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true
}

export function useTurnNav(options: TurnNavOptions): TurnNav {
  const is_jumping = ref(false)
  const at_bottom = ref(true)
  const new_count = ref(0)
  const current_round = ref(1)

  let el: HTMLElement | null = null
  let unlock_timer = 0
  let flash_timer = 0
  let scrollend_el: HTMLElement | null = null
  let scroll_raf = 0
  let disposed = false
  /** 锚点节点缓存：滚动时只做读取，不逐轮 querySelector（大会话性能） */
  let anchor_nodes: { turn: TurnAnchor; node: HTMLElement }[] = []

  function distance_to_bottom(target: HTMLElement): number {
    return target.scrollHeight - target.scrollTop - target.clientHeight
  }

  function sync_state(): void {
    if (!el) return
    at_bottom.value = distance_to_bottom(el) <= STICK_BOTTOM_PX
    if (at_bottom.value) new_count.value = 0
  }

  function on_scroll(): void {
    // jumping 期间抑制 cursor/索引写回（B7），避免平滑滚动中途抖动
    if (is_jumping.value || scroll_raf) return
    scroll_raf = requestAnimationFrame(() => {
      scroll_raf = 0
      sync_state()
      if (el && !at_bottom.value) current_round.value = round_at_viewport()?.round ?? current_round.value
    })
  }

  function resolve_anchor(anchor: TurnAnchor): HTMLElement | null {
    if (!el) return null
    if (anchor.message_id != null) {
      const by_id = el.querySelector<HTMLElement>(`[data-message-id="${anchor.message_id}"]`)
      if (by_id) return by_id
    }
    return el.querySelector<HTMLElement>(`[data-round="${anchor.round}"]`)
  }

  function round_at_viewport(): TurnAnchor | null {
    if (!el) return null
    const top = el.getBoundingClientRect().top
    let hit: TurnAnchor | null = null
    for (const { turn, node } of anchor_nodes) {
      if (node.getBoundingClientRect().top - top <= 8) hit = turn
      else break
    }
    return hit ?? options.turns()[0] ?? null
  }

  function rebuild_anchor_nodes(): void {
    anchor_nodes = []
    if (!el) return
    for (const turn of options.turns()) {
      const node = resolve_anchor(turn)
      if (node) anchor_nodes.push({ turn, node })
    }
  }

  function release_jump(): void {
    if (unlock_timer) {
      window.clearTimeout(unlock_timer)
      unlock_timer = 0
    }
    if (scrollend_el) {
      scrollend_el.removeEventListener('scrollend', release_jump as EventListener)
      scrollend_el = null
    }
    is_jumping.value = false
    sync_state()
  }

  function flash(node: HTMLElement): void {
    node.classList.remove(FLASH_CLASS)
    // 强制重启动画（同一节点连续跳转也要重新亮一次）
    void node.offsetWidth
    node.classList.add(FLASH_CLASS)
    if (flash_timer) window.clearTimeout(flash_timer)
    flash_timer = window.setTimeout(() => node.classList.remove(FLASH_CLASS), JUMP_FLASH_MS)
  }

  function jump_to_node(node: HTMLElement | null, round: number): boolean {
    if (!el || !node) return false
    is_jumping.value = true
    current_round.value = round
    if (unlock_timer) window.clearTimeout(unlock_timer)
    flash(node)
    const behavior: ScrollBehavior = reduced_motion() ? 'auto' : 'smooth'
    node.scrollIntoView({ behavior, block: 'start' })
    // 单一锁：scrollend 或 600ms 超时，先到先解锁（对齐 SE-5 契约）
    if (scrollend_el) scrollend_el.removeEventListener('scrollend', release_jump as EventListener)
    scrollend_el = el
    el.addEventListener('scrollend', release_jump as EventListener, { once: true })
    unlock_timer = window.setTimeout(release_jump, JUMP_UNLOCK_MS)
    return true
  }

  function jump_to_round(round: number): boolean {
    const anchor = options.turns().find((t) => t.round === round)
    if (!anchor) return false
    return jump_to_node(resolve_anchor(anchor), round)
  }

  function jump_to_message(message_id: number): boolean {
    const anchor = options.turns().find((t) => t.message_id === message_id)
    if (anchor) return jump_to_round(anchor.round)
    if (!el) return false
    return jump_to_node(el.querySelector<HTMLElement>(`[data-message-id="${message_id}"]`), current_round.value)
  }

  /**
   * outline 跳转：直接寻址任务卡（data-task-id），复用同一套 isJumping 锁 + flash 1.2s。
   * 只滚动 + 加/减高亮 class，不增删任何 DOM 子节点、不改路由、不触发视图切换。
   */
  function jump_to_task(task_id: number, round?: number): boolean {
    if (!el) return false
    const node = el.querySelector<HTMLElement>(`[data-task-id="${task_id}"]`)
    return jump_to_node(node, round ?? current_round.value)
  }

  function next_turn(): boolean {
    const turns = options.turns()
    if (!turns.length) return false
    const current = round_at_viewport()?.round ?? 1
    const target = turns.find((t) => t.round > current) ?? turns[turns.length - 1]
    return jump_to_round(target.round)
  }

  function prev_turn(): boolean {
    const turns = options.turns()
    if (!turns.length) return false
    const current = round_at_viewport()?.round ?? 1
    const before = turns.filter((t) => t.round < current)
    const target = before.length ? before[before.length - 1] : turns[0]
    return jump_to_round(target.round)
  }

  function jump_to_bottom(): void {
    if (!el) return
    const behavior: ScrollBehavior = reduced_motion() ? 'auto' : 'smooth'
    el.scrollTo({ top: el.scrollHeight, behavior })
    new_count.value = 0
    at_bottom.value = true
  }

  function on_keydown(event: KeyboardEvent): void {
    if (event.defaultPrevented) return
    if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
    if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return
    if (is_editable_target(event.target)) return
    if (!el || !options.turns().length) return
    // 弹窗打开时不动（tool permission / 命令面板等自己的方向键语义优先）
    if (document.querySelector('[aria-modal="true"]')) return
    const handled = event.key === 'ArrowDown' ? next_turn() : prev_turn()
    if (handled) event.preventDefault()
  }

  function bind(): void {
    const next = options.get_scroll_el()
    if (el === next) {
      sync_state()
      return
    }
    el?.removeEventListener('scroll', on_scroll)
    el = next
    if (!el) return
    el.addEventListener('scroll', on_scroll, { passive: true })
    sync_state()
    rebuild_anchor_nodes()
    current_round.value = round_at_viewport()?.round ?? 1
  }

  function dispose(): void {
    if (disposed) return
    disposed = true
    el?.removeEventListener('scroll', on_scroll)
    if (scrollend_el) scrollend_el.removeEventListener('scrollend', release_jump as EventListener)
    if (unlock_timer) window.clearTimeout(unlock_timer)
    if (flash_timer) window.clearTimeout(flash_timer)
    if (scroll_raf) cancelAnimationFrame(scroll_raf)
    window.removeEventListener('keydown', on_keydown)
    el = null
    scrollend_el = null
    anchor_nodes = []
  }

  window.addEventListener('keydown', on_keydown)

  watch(
    () => [options.tail_key?.() ?? null, options.message_count?.() ?? 0] as const,
    ([tail, count], [prev_tail, prev_count]) => {
      // 会话切换/首屏：只建基线，不把历史加载算成「新消息」
      if (prev_tail == null && tail != null) {
        rebuild_anchor_nodes()
        return
      }
      const appended = options.tail_key
        ? tail !== prev_tail
        : count > prev_count
      const prepended = !appended && count > prev_count
      if (prepended) {
        // loadOlderMessages：内容向上长，锚点位置变了但「尾部没新消息」
        rebuild_anchor_nodes()
        if (!is_jumping.value) sync_state()
        return
      }
      if (!appended || !el || is_jumping.value) return
      rebuild_anchor_nodes()
      // 尾部指纹变化但条数没增（id 0→>0 落库替换）：不是新消息，只重建锚点
      if (count <= prev_count) return
      if (at_bottom.value) {
        // ±80px 内自动吸底（>40 的窄带由本导航补位；≤40 仍由既有 useStreamFollow 负责）
        el.scrollTo({ top: el.scrollHeight, behavior: 'auto' })
      } else {
        new_count.value += count - prev_count
      }
    }
  )

  watch(
    () => options.turns().map((t) => `${t.round}:${t.message_id ?? 'tmp'}`).join('|'),
    () => {
      rebuild_anchor_nodes()
      if (el && !is_jumping.value) current_round.value = round_at_viewport()?.round ?? current_round.value
    }
  )

  watch(
    () => options.context_key?.() ?? null,
    () => {
      new_count.value = 0
      at_bottom.value = true
      bind()
      rebuild_anchor_nodes()
    }
  )

  onBeforeUnmount(dispose)

  return {
    is_jumping,
    at_bottom,
    new_count,
    current_round,
    bind,
    dispose,
    jump_to_round,
    jump_to_message,
    jump_to_task,
    next_turn,
    prev_turn,
    jump_to_bottom
  }
}