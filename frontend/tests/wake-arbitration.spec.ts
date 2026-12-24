import { describe, expect, it } from 'vitest'

import {
  buildWakeAckPlan,
  shouldConsumeWakeOnPage,
} from '../src/utils/wakeArbitration'

describe('语音唤醒跨端消费判定', () => {
  it('语音页在线、可见、监听开启且非忙时才在前端消费', () => {
    expect(
      shouldConsumeWakeOnPage({
        listening: true,
        voicePageOpen: true,
        visible: true,
        busy: false,
      })
    ).toBe(true)
  })

  it('任一条件不满足（离开页面/不可见/未开监听/按压说话中）都交给 Java 兜底', () => {
    const base = { listening: true, voicePageOpen: true, visible: true, busy: false }
    expect(shouldConsumeWakeOnPage({ ...base, voicePageOpen: false })).toBe(false)
    expect(shouldConsumeWakeOnPage({ ...base, visible: false })).toBe(false)
    expect(shouldConsumeWakeOnPage({ ...base, listening: false })).toBe(false)
    expect(shouldConsumeWakeOnPage({ ...base, busy: true })).toBe(false)
  })

  it('ack 计划：prefill 是终态不兜底；autosubmit 失败释放给 Java；成功带 task_id', () => {
    expect(buildWakeAckPlan(false, null)).toEqual({ ok: true, state: 'prefilled' })
    expect(buildWakeAckPlan(true, null)).toEqual({ ok: false })
    expect(buildWakeAckPlan(true, 0)).toEqual({ ok: false })
    expect(buildWakeAckPlan(true, 128)).toEqual({ ok: true, task_id: 128 })
  })
})
