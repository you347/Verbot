/**
 * 本文件用途：跨组件的「改计划」信号。
 *
 * 为什么需要它：PlanReviewDialog 挂在 AppLayout 全局（plan_review 是 WS 事件，可能在任何页面到达），
 * 而「改计划」按钮在 Dashboard 右侧追踪面板里。两者没有父子关系，又不允许改 stores/**。
 * 所以用一个极小的模块级信号：追踪面板点击 → request_plan_edit() → 全局弹窗监听后进入编辑态。
 * 说明：这只是 UI 意图的转发，不携带任何任务数据，也不产生假的计划内容。
 */
import { ref } from 'vue'

/** 递增计数：每次变化代表一次「进入编辑计划」请求 */
export const plan_edit_tick = ref(0)

/** 请求打开计划编辑态（仅当全局弹窗确实存在待确认计划时才有效） */
export function request_plan_edit(): void {
  plan_edit_tick.value += 1
}
