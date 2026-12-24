/**
 * 语音唤醒跨端消费判定（纯函数，供 Voice.vue 与单测共用）。
 *
 * 与 Python `app/services/wake_arbitration.py::is_ui_ready_for_command` 语义对齐：
 * 只有「语音页在线 + 唤醒消费开关开启 + 页面可见 + 未在按压说话/识别中」时，
 * 前端才认领队列指令；其余情况交由守护直接走 Java `/internal/wake/execute` 建单兜底。
 */

export interface WakeUiStateSnapshot {
  listening: boolean
  voicePageOpen: boolean
  visible: boolean
  busy: boolean
}

export function shouldConsumeWakeOnPage(state: WakeUiStateSnapshot): boolean {
  return Boolean(
    state.listening &&
      state.voicePageOpen &&
      state.visible &&
      !state.busy
  )
}

export interface WakeAckPlan {
  ok: boolean
  task_id?: number | null
  state?: string
}

/**
 * 前端认领后的 ack 计划：
 * - autosubmit=true 且拿到非空 taskId → `ok:true, task_id`（守护写跨端幂等键）；
 * - autosubmit=true 但 taskId 为 null（建单失败）→ `ok:false`（立即释放给守护触发 Java 兜底）；
 * - autosubmit=false → `ok:true, state:'prefilled'`（终态，不再触发 Java 兜底）。
 */
export function buildWakeAckPlan(autosubmit: boolean, taskId: number | null): WakeAckPlan {
  if (!autosubmit) return { ok: true, state: 'prefilled' }
  if (taskId !== null && Number.isFinite(taskId) && taskId > 0) {
    return { ok: true, task_id: taskId }
  }
  return { ok: false }
}
