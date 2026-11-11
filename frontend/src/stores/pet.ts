/**
 * 本文件用途：悬浮助手在「主窗口」侧的状态与命令出口。
 * 依据契约：
 *   - doc/电子规划/p4/悬浮助手-升级设计.md §5.2（命令表）/ §5.3（PetState）
 *   - doc/电子规划/p4/cards/PET-3-SAFEZONE.md 动作 5
 * 主要责任：
 *   1. 保存最近一次派发的状态/文案/等级，以及最近一次安全区上报的统计；
 *   2. 把 dispatch / set_visible / move_to / report_safe_zones 四个动作转成 Tauri 命令；
 *   3. 浏览器态（无 `__TAURI__`）静默 no-op，available=false，绝不抛错、绝不弹窗。
 * 说明：
 *   - 类型一律从 `@/components/pet/types` 取，本文件不重复定义 PetState / Rect；
 *   - 避让、吸附、淡出全在 Rust（PET-1），本 store 只做「转发 + 记账」。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { PetState, Rect } from '@/components/pet/types'

/** 安全区上报体，字段名与设计 §5.2 逐字对齐 */
export interface SafeZonePayload {
  origin: { x: number, y: number }
  scale: number
  viewport: { w: number, h: number }
  forbidden: Rect[]
}

/** pet_move_to 的默认动画时长（设计 §7.3：400ms 平滑，不做瞬移） */
const DEFAULT_MOVE_MS = 400

export const usePetStore = defineStore('pet', () => {
  const visible = ref(false)
  const state = ref<PetState>('idle')
  const text = ref('')
  const level = ref(0)
  /** 最近一次成功上报安全区的本地时间戳（ms）；0 表示尚未上报 */
  const safe_reported_at = ref(0)
  /** 最近一次成功上报的禁区条数 */
  const forbidden_count = ref(0)
  /** Rust 侧命令是否可用（浏览器态恒为 false） */
  const available = ref(false)

  /**
   * 统一守卫 + 统一错误吞掉。
   * 返回 true 表示命令真的调用成功（用于区分「浏览器 no-op」与「Rust 已收到」）。
   */
  async function call(command: string, args?: Record<string, unknown>): Promise<boolean> {
    const t = (window as any).__TAURI__
    if (!t?.core?.invoke) return false
    try {
      await t.core.invoke(command, args)
      available.value = true
      return true
    } catch (err) {
      available.value = false
      console.warn(`[pet] ${command} 调用失败：`, err)
      return false
    }
  }

  /** 派发浮窗状态（idle/listen/think/speak/success/fail/scan/dodge/hide） */
  async function dispatch(
    next_state: PetState,
    next_text?: string,
    next_level?: number,
    turn_id?: string
  ): Promise<void> {
    state.value = next_state
    if (next_text !== undefined) text.value = next_text
    if (next_level !== undefined) level.value = next_level

    const args: Record<string, unknown> = { state: next_state }
    if (next_text !== undefined) args.text = next_text
    if (next_level !== undefined) args.level = next_level
    if (turn_id !== undefined) args.turn_id = turn_id

    await call('pet_dispatch', args)
  }

  /** 显示/隐藏浮窗 */
  async function set_visible(next_visible: boolean): Promise<void> {
    visible.value = next_visible
    await call('pet_set_visible', { visible: next_visible })
  }

  /**
   * 移动浮窗。
   * x / y 为屏幕左上角起算的物理像素（与 Tauri Position::Physical 一致），
   * 既不是 CSS px，原点也不在主窗口；调用方不要先除 scale_factor。
   */
  async function move_to(x: number, y: number, duration_ms: number = DEFAULT_MOVE_MS): Promise<void> {
    await call('pet_move_to', { x, y, duration_ms })
  }

  /** 上报安全区（一次全量，不做增量） */
  async function report_safe_zones(payload: SafeZonePayload): Promise<void> {
    const ok = await call('pet_report_safe_zones', {
      origin: payload.origin,
      scale: payload.scale,
      viewport: payload.viewport,
      forbidden: payload.forbidden
    })
    if (!ok) return
    safe_reported_at.value = Date.now()
    forbidden_count.value = payload.forbidden.length
  }

  return {
    visible,
    state,
    text,
    level,
    safe_reported_at,
    forbidden_count,
    available,
    dispatch,
    set_visible,
    move_to,
    report_safe_zones
  }
})