/**
 * 本文件用途：PET-19 动作 3 —— `usePetTaskState` 的映射纯函数钉桩（stage 1）。
 * 依据契约：
 *   - contracts/ws/events.md §5.1（agent_status.data.metadata.pet_state，PET-19 追加）
 *   - PET-18 测试底座（node 环境、零 DOM、不 import .vue）
 * 主要责任：
 *   1. metadata.pet_state 只认 success/fail/idle；缺失/非法一律 null（不猜、不回落）；
 *   2. 成功/告警先 set_visible(true) 再 dispatch；idle 只 dispatch、不抢可见性；
 *   3. 空闲超时：保持 3s 后回 idle；期间被情绪/业务态改写则不抢回；重排只触发一次。
 * 说明：
 *   - PetState 词表没有 `alert`：任务告警映射到既有 `fail`，本用例显式钉住「alert → null」；
 *   - 不挂载组件、不实例化 Pinia：`apply_pet_task_event` 接受注入的替身目标。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  PET_STATE_METADATA_KEY,
  PET_TASK_STATES,
  PET_TASK_STATE_HOLD_MS,
  apply_pet_task_event,
  cancel_pet_idle,
  pet_bubble_text,
  pet_state_from_event,
  pet_state_from_metadata,
  pet_visible_for,
  schedule_pet_idle
} from '@/composables/usePetTaskState'
import type { PetState } from '@/components/pet/types'

interface Call {
  op: 'dispatch' | 'set_visible'
  state?: PetState
  text?: string
  turn_id?: string
  visible?: boolean
}

/** 可注入的浮窗替身：记录调用顺序，不触碰 Tauri / Pinia */
class FakePet {
  state: PetState = 'idle'
  calls: Call[] = []

  async dispatch(
    state: PetState,
    text?: string,
    _level?: number,
    turn_id?: string
  ): Promise<void> {
    this.state = state
    this.calls.push({ op: 'dispatch', state, text, turn_id })
  }

  async set_visible(visible: boolean): Promise<void> {
    this.calls.push({ op: 'set_visible', visible })
  }
}

function agent_status_event(
  pet_state?: unknown,
  message = '任务完成',
  task_id: number | null = 42
): Record<string, unknown> {
  return {
    agent_id: 3,
    agent_name: '宠物助手',
    status: 'done',
    task_id,
    message,
    ...(pet_state === undefined ? {} : { metadata: { pet_state } })
  }
}

afterEach(() => {
  cancel_pet_idle()
  vi.useRealTimers()
})

describe('PET-19 · pet_state_from_metadata 只认三档真实词表', () => {
  it('success / fail / idle 原样通过（含首尾空格）', () => {
    expect(pet_state_from_metadata({ pet_state: 'success' })).toBe('success')
    expect(pet_state_from_metadata({ pet_state: 'fail' })).toBe('fail')
    expect(pet_state_from_metadata({ pet_state: ' idle ' })).toBe('idle')
  })

  it.each([
    ['alert（词表无此值）', 'alert'],
    ['agent_status 的 done', 'done'],
    ['情绪态 emo_happy', 'emo_happy'],
    ['空串', ''],
    ['大写 SUCCESS', 'SUCCESS'],
    ['数字', 1],
    ['布尔', true],
    ['对象', {}],
    ['数组', []]
  ])('%s → null（不猜、不回落）', (_name, value) => {
    expect(pet_state_from_metadata({ pet_state: value })).toBeNull()
  })

  it('metadata 缺失 / 非对象 → null', () => {
    expect(pet_state_from_metadata(undefined)).toBeNull()
    expect(pet_state_from_metadata(null)).toBeNull()
    expect(pet_state_from_metadata('success')).toBeNull()
  })

  it('词表常量恰好是 success/fail/idle，且不含 alert', () => {
    expect(PET_TASK_STATES).toEqual(['success', 'fail', 'idle'])
    expect(PET_TASK_STATES).not.toContain('alert')
    expect(PET_STATE_METADATA_KEY).toBe('pet_state')
    expect(PET_TASK_STATE_HOLD_MS).toBe(3000)
  })
})

describe('PET-19 · pet_state_from_event 从整条 agent_status.data 读取', () => {
  it('读取 data.metadata.pet_state', () => {
    expect(pet_state_from_event(agent_status_event('success'))).toBe('success')
  })

  it('没有 metadata → null（取消收口的 done 不得误判成 success）', () => {
    expect(pet_state_from_event(agent_status_event())).toBeNull()
  })

  it('非对象 data → null', () => {
    expect(pet_state_from_event(null)).toBeNull()
    expect(pet_state_from_event('x')).toBeNull()
  })
})

describe('PET-19 · apply_pet_task_event 映射到 dispatch / set_visible', () => {
  it('success：先 set_visible(true)，再 dispatch(success, message, turn_id)', async () => {
    const pet = new FakePet()
    const state = await apply_pet_task_event(agent_status_event('success', '任务完成', 42), pet)

    expect(state).toBe('success')
    expect(pet.calls).toEqual([
      { op: 'set_visible', visible: true },
      { op: 'dispatch', state: 'success', text: '任务完成', turn_id: '42' }
    ])
  })

  it('fail：告警映射既有 fail（PetState 无 alert）', async () => {
    const pet = new FakePet()
    const state = await apply_pet_task_event(
      agent_status_event('fail', '任务执行出错：RuntimeError', 88),
      pet
    )

    expect(state).toBe('fail')
    expect(pet.calls).toEqual([
      { op: 'set_visible', visible: true },
      { op: 'dispatch', state: 'fail', text: '任务执行出错：RuntimeError', turn_id: '88' }
    ])
  })

  it(`idle：只 dispatch('idle', '')，不调用 set_visible`, async () => {
    const pet = new FakePet()
    pet.state = 'success'
    const state = await apply_pet_task_event(agent_status_event('idle', 'Agent 已就绪', null), pet)

    expect(state).toBe('idle')
    expect(pet.calls).toEqual([{ op: 'dispatch', state: 'idle', text: '', turn_id: undefined }])
  })

  it('缺少 metadata：返回 null 且零调用', async () => {
    const pet = new FakePet()
    expect(await apply_pet_task_event(agent_status_event(), pet)).toBeNull()
    expect(pet.calls).toEqual([])
  })

  it('message 非字符串：气泡文案为空串', async () => {
    const pet = new FakePet()
    await apply_pet_task_event(
      { metadata: { pet_state: 'fail' }, message: { leak: true }, task_id: 1 },
      pet
    )
    expect(pet.calls[1]).toEqual({ op: 'dispatch', state: 'fail', text: '', turn_id: '1' })
  })
})

describe('PET-19 · 气泡文案与可见性纯函数', () => {
  it('success/fail 沿用 message；idle 恒清空', () => {
    expect(pet_bubble_text('success', '任务完成')).toBe('任务完成')
    expect(pet_bubble_text('fail', '出错了')).toBe('出错了')
    expect(pet_bubble_text('idle', '不该显示')).toBe('')
  })

  it('可见性：success/fail 叫醒，idle 不改变', () => {
    expect(pet_visible_for('success')).toBe(true)
    expect(pet_visible_for('fail')).toBe(true)
    expect(pet_visible_for('idle')).toBeNull()
  })
})

describe('PET-19 · 空闲超时（本地计时器）', () => {
  it('保持 HOLD_MS 后从 success 回落 idle', async () => {
    vi.useFakeTimers()
    const pet = new FakePet()
    pet.state = 'success'
    schedule_pet_idle(pet)

    await vi.advanceTimersByTimeAsync(PET_TASK_STATE_HOLD_MS - 1)
    expect(pet.calls).toEqual([])

    await vi.advanceTimersByTimeAsync(1)
    expect(pet.calls).toEqual([
      { op: 'dispatch', state: 'idle', text: '', turn_id: undefined }
    ])
  })

  it('期间被情绪态改写 → 不抢回 idle', async () => {
    vi.useFakeTimers()
    const pet = new FakePet()
    pet.state = 'success'
    schedule_pet_idle(pet)
    pet.state = 'emo_happy' // 模拟情绪演出先到

    await vi.advanceTimersByTimeAsync(PET_TASK_STATE_HOLD_MS)
    expect(pet.calls).toEqual([])
  })

  it('连续 success 重排计时器：只回一次 idle', async () => {
    vi.useFakeTimers()
    const pet = new FakePet()
    pet.state = 'success'
    schedule_pet_idle(pet)
    await vi.advanceTimersByTimeAsync(1000)

    pet.state = 'success'
    schedule_pet_idle(pet) // 新的成功事件重排
    await vi.advanceTimersByTimeAsync(PET_TASK_STATE_HOLD_MS)

    expect(pet.calls.filter((c) => c.op === 'dispatch')).toEqual([
      { op: 'dispatch', state: 'idle', text: '', turn_id: undefined }
    ])
  })

  it('cancel_pet_idle 后不再触发', async () => {
    vi.useFakeTimers()
    const pet = new FakePet()
    pet.state = 'fail'
    schedule_pet_idle(pet)
    cancel_pet_idle()

    await vi.advanceTimersByTimeAsync(PET_TASK_STATE_HOLD_MS)
    expect(pet.calls).toEqual([])
  })
})