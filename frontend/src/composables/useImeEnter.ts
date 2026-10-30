/**
 * 本文件用途：中文输入法（IME）安全回车的判定逻辑，供所有"回车即提交"的输入口复用。
 * 主要责任：
 *   1. 选字（Composing）期间的 Enter 一律不算提交 —— 它的意思是"确认候选词"；
 *   2. compositionend 之后 500ms 宽限期内同样拦下 Enter —— Safari/Firefox 会在
 *      确认候选词那一下派发不带 isComposing 的 keydown，只查 isComposing 会漏。
 * 注意事项：宽限期用时间戳比较而不是 setTimeout 置标志位。后台标签页的定时器会被节流，
 *   用定时器的话拦截窗口会被无声拉长，用户表现为"回车突然失灵"。
 */

/** 选字结束后的拦截宽限期 */
const IME_GRACE_MS = 500

export function useImeEnter() {
  /** 最近一次 compositionend 的时刻；0 表示从未进入过选字 */
  let composed_at = 0

  /** 这一帧按键是否来自输入法（选字中，或刚选完字的宽限期内） */
  function is_ime_busy(event: KeyboardEvent): boolean {
    if (event.isComposing || event.keyCode === 229) return true
    return composed_at > 0 && Date.now() - composed_at < IME_GRACE_MS
  }

  /** 绑到输入元素的 @compositionend 上（native input/textarea 直接绑；el-input 绑到会冒泡的父元素） */
  function on_composition_end(): void {
    composed_at = Date.now()
  }

  return { is_ime_busy, on_composition_end }
}
