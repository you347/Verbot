/**
 * 本文件用途：PET-19 —— 任务状态 → 浮窗状态的订阅与映射（不挂载组件）。
 * 依据契约：
 *   - contracts/ws/events.md §5.1（agent_status.data.metadata.pet_state，PET-19 追加）
 *   - doc/电子规划/p4/report/PET-14-报告.md §4.6（业务态生产者为 0 的缺口）
 * 主要责任：
 *   1. 从 `agent_status.data.metadata.pet_state` 读取 success/fail/idle 三档；
 *   2. 成功/告警先确保浮窗可见（set_visible(true)）再 dispatch；
 *   3. 展示结束后的「空闲超时」由本地定时器 dispatch('idle') 产生（后端无空闲计时器）。
 * 说明：
 *   - PetState 词表没有 `alert`：任务告警对应既有 `fail`（设计 §8.3 fail → error 表情）；
 *   - 未携带 metadata 的 agent_status（running/waiting_input/取消收口等）一律忽略，
 *     避免把「取消」误判成成功；
 *   - 纯映射函数可直接单测；WS 订阅放在 bindPetTaskState()，由 session store 生命周期调用。
 */
import { usePetStore } from '@/stores/pet'
import type { PetState } from '@/components/pet/types'
import type { AgentStatusEventData } from '@/ws/client'

/** 后端在 `agent_status.data.metadata` 里携带的字段名 */
export const PET_STATE_METADATA_KEY = 'pet_state'

/** 本卡消费的三档（PetState 子集；「告警」= 既有 fail，词表无 alert） */
export type PetTaskState = 'success' | 'fail' | 'idle'

/** 三档的完整清单（顺序即测试与文档口径） */
export const PET_TASK_STATES: readonly PetTaskState[] = ['success', 'fail', 'idle']

/** 成功/告警的展示保持时长；到点回落 idle（本地「空闲超时」） */
export const PET_TASK_STATE_HOLD_MS = 3000

/** 可注入的浮窗目标：Pinia store 与测试替身都满足该形状 */
export interface PetTaskStateTarget {
  readonly state: PetState
  dispatch(state: PetState, text?: string, level?: number, turn_id?: string): Promise<void>
  set_visible(visible: boolean): Promise<void>
}

/** events.md 5.1 的 agent_status data + PET-19 的可选 metadata */
export interface PetTaskStateEventData extends AgentStatusEventData {
  metadata?: { [key: string]: unknown } | null
}

/** 解析 metadata.pet_state；非法/缺失/未知取值一律 null（不猜、不回落） */
export function pet_state_from_metadata(metadata: unknown): PetTaskState | null {
  if (metadata === null || typeof metadata !== 'object') return null
  const raw = (metadata as Record<string, unknown>)[PET_STATE_METADATA_KEY]
  if (typeof raw !== 'string') return null
  const value = raw.trim()
  return (PET_TASK_STATES as readonly string[]).includes(value)
    ? (value as PetTaskState)
    : null
}

/** 从整条 agent_status.data 解析；没有 metadata 即 null（取消等业务状态不得误触发） */
export function pet_state_from_event(data: unknown): PetTaskState | null {
  if (data === null || typeof data !== 'object') return null
  return pet_state_from_metadata((data as { metadata?: unknown }).metadata)
}

/** 气泡文案：成功/告警沿用后端 message（已截断）；idle 清空气泡 */
export function pet_bubble_text(state: PetTaskState, message: unknown): string {
  if (state === 'idle') return ''
  return typeof message === 'string' ? message : ''
}

/** 可见性：成功/告警先叫醒浮窗；idle 不改可见性（隐藏由用户/hide 语义决定） */
export function pet_visible_for(state: PetTaskState): boolean | null {
  return state === 'idle' ? null : true
}

/**
 * 应用一条任务状态事件（纯编排，可注入替身）。
 * @returns 命中的三档状态；未命中返回 null（调用方据此决定是否启动空闲定时器）
 */
export async function apply_pet_task_event(
  data: unknown,
  pet: PetTaskStateTarget
): Promise<PetTaskState | null> {
  const state = pet_state_from_event(data)
  if (state === null) return null

  const record = data as { message?: unknown, task_id?: unknown }
  const visible = pet_visible_for(state)
  if (visible !== null) await pet.set_visible(visible)
  const turn_id = typeof record.task_id === 'number' ? String(record.task_id) : undefined
  await pet.dispatch(state, pet_bubble_text(state, record.message), undefined, turn_id)
  return state
}

let idle_timer: ReturnType<typeof setTimeout> | null = null

/**
 * 空闲超时：`HOLD_MS` 后若浮窗仍停在我们派的 success/fail，才回 idle。
 * 期间若情绪/其他业务态改写了 `state`，不抢回（避免把新演出提前掐掉）。
 */
export function schedule_pet_idle(
  pet: PetTaskStateTarget,
  delay_ms: number = PET_TASK_STATE_HOLD_MS
): void {
  if (idle_timer !== null) clearTimeout(idle_timer)
  idle_timer = setTimeout(() => {
    idle_timer = null
    if (pet.state !== 'success' && pet.state !== 'fail') return
    void pet.dispatch('idle', '')
  }, Math.max(0, delay_ms))
}

/** 取消未触发的空闲定时器（测试隔离 / 生命周期收尾） */
export function cancel_pet_idle(): void {
  if (idle_timer !== null) {
    clearTimeout(idle_timer)
    idle_timer = null
  }
}

let bound = false

/**
 * 订阅 agent_status（幂等）。
 * 动态 import wsClient：wsClient ↔ session store ↔ 本模块存在引用环，
 * 延迟到调用期解析，避免模块求值期的半初始化绑定。
 */
export async function bindPetTaskState(): Promise<void> {
  if (bound) return
  bound = true
  try {
    const { wsClient } = await import('@/ws/client')
    wsClient.on<PetTaskStateEventData>('agent_status', (data) => {
      const pet = usePetStore()
      void apply_pet_task_event(data, pet)
        .then((state) => {
          if (state !== null) schedule_pet_idle(pet)
        })
        .catch(() => {
          // 浮窗是装饰：映射/IPC 失败不得影响实时链路
        })
    })
  } catch {
    bound = false
    console.warn('[pet] 任务状态订阅失败（浮窗不随任务状态变化）')
  }
}