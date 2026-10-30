/**
 * 本文件用途：聊天消息流的「智能跟随」。
 * 主要责任：
 *   1. 只有贴着底部时才跟着新消息滚动，用户手动上滑后不再强行拖回视线；
 *   2. 离底超过 SHOW_BTN_THRESHOLD 时给一个「跳至最新」出口；
 *   3. 流式输出/思考链逐行增高时同样跟随（滚动高度变了但并没有新消息）。
 * 注意事项：
 *   - 跟随用 auto 而不是 smooth。html 上有 `scroll-behavior: smooth`，平滑滚动途中的中间位置
 *     会把 scrollBottom 顶出阈值，把自己判成「用户上滑了」，跟随当场断掉；
 *   - 因此自己发起的滚动要打 programmatic 标记，滚动事件里见到标记就不重新判定，落到底再解除；
 *   - 元素可能在 v-if 两分支间整体替换（会话流 / 通知流），所以绑定走 watch(el_ref)，
 *     而不是在 onMounted 里一次性挂监听。
 */
import { onBeforeUnmount, ref, watch, type Ref } from 'vue'

/** 判定「贴着底」的容差 */
const SCROLL_BOTTOM_THRESHOLD = 40
/** 判定「值得给一个跳回按钮」的距离 */
const SHOW_BTN_THRESHOLD = 120

export function useStreamFollow(el_ref: Ref<HTMLElement | null>) {
  const at_bottom = ref(true)
  const show_jump = ref(false)
  /** 正在执行我们自己发起的滚动（平滑滚动期间不参与判定） */
  let programmatic = false
  let ro: ResizeObserver | null = null
  let bound: HTMLElement | null = null

  /** 离底距离：0 表示正贴底 */
  function scroll_bottom(el: HTMLElement): number {
    return el.scrollHeight - el.scrollTop - el.clientHeight
  }

  function on_scroll(): void {
    if (!bound) return
    const distance = scroll_bottom(bound)
    if (programmatic) {
      if (distance <= SCROLL_BOTTOM_THRESHOLD) programmatic = false
      return
    }
    at_bottom.value = distance <= SCROLL_BOTTOM_THRESHOLD
    show_jump.value = distance > SHOW_BTN_THRESHOLD
  }

  function to_bottom(smooth: boolean): void {
    if (!bound) return
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    const behavior: ScrollBehavior = smooth && !reduce ? 'smooth' : 'auto'
    programmatic = behavior === 'smooth'
    bound.scrollTo({ top: bound.scrollHeight, behavior })
    at_bottom.value = true
    show_jump.value = false
    if (behavior === 'auto') programmatic = false
  }

  /** 新消息到达 / 内容增高时调用：贴底才跟 */
  function follow_if_attached(): void {
    if (at_bottom.value) to_bottom(false)
  }

  /** 「跳至最新」按钮 */
  function jump_to_latest(): void {
    to_bottom(true)
  }

  function unbind(): void {
    bound?.removeEventListener('scroll', on_scroll)
    ro?.disconnect()
    ro = null
    bound = null
    // 元素整体换掉（切来源）后，旧流遗留的「离底」状态不能接着显示按钮
    at_bottom.value = true
    show_jump.value = false
  }

  watch(
    el_ref,
    (el) => {
      unbind()
      if (!el) return
      bound = el
      el.addEventListener('scroll', on_scroll, { passive: true })
      // 流式输出只改变内容高度，不产生 scroll 事件；盯住内容层才能持续贴底
      const content = el.firstElementChild
      if (content && 'ResizeObserver' in window) {
        ro = new ResizeObserver(() => follow_if_attached())
        ro.observe(content)
      }
      on_scroll()
      follow_if_attached()
    },
    { flush: 'post' }
  )

  onBeforeUnmount(unbind)

  return { at_bottom, show_jump, follow_if_attached, jump_to_latest }
}
