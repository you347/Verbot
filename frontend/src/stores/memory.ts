/**
 * 本文件用途：共享长期记忆的审核状态（R-09 记忆治理）。
 * 依据：doc/电子规划/ag/cards/R-09-MEMORY-GOVERNANCE.md + contracts/openapi/java-api.yaml
 *   （memoryListGlobal 仅 approved / memoryListPendingGlobal / memoryApproveGlobal / memoryRejectGlobal）。
 * 责任：
 *   1. 普通列表只保存 approved（对后端回归做一层防御过滤）；
 *   2. pending 列表独立维护，仅审核区消费；
 *   3. 审核动作按 memory_id 隔离 loading/禁用状态；成功后刷新 pending + approved，
 *      失败保留可读原因（review_error）并刷新回服务端真值。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import {
  approveGlobalMemory,
  filter_approved_memories,
  listGlobalMemories,
  listPendingGlobalMemories,
  memory_review_error_text,
  rejectGlobalMemory,
  type GlobalMemoryItem
} from '@/api/resource'

export type MemoryReviewDecision = 'approve' | 'reject'

export const useMemoryStore = defineStore('memoryReview', () => {
  /** 普通共享列表（仅 approved） */
  const approved = ref<GlobalMemoryItem[]>([])
  /** 待审核列表（仅 pending） */
  const pending = ref<GlobalMemoryItem[]>([])

  const approved_loading = ref(false)
  const pending_loading = ref(false)
  const approved_error = ref('')
  const pending_error = ref('')

  /** 正在审核的 memory_id → 决策（同一行按钮 loading，另一行不受影响） */
  const reviewing = ref<Record<number, MemoryReviewDecision>>({})
  /** 最近一次审核失败的可读原因（成功或重新发起时清空） */
  const review_error = ref('')

  const pending_count = computed(() => pending.value.length)

  function review_action(memory_id: number): MemoryReviewDecision | null {
    return reviewing.value[memory_id] ?? null
  }

  function is_reviewing(memory_id: number): boolean {
    return Boolean(reviewing.value[memory_id])
  }

  /** 加载普通列表：失败保留上一次成功数据 + 显式错误态（不冒充「暂无数据」） */
  async function load_approved(): Promise<void> {
    approved_loading.value = true
    approved_error.value = ''
    try {
      const result = await listGlobalMemories({ page: 1, size: 100 })
      approved.value = filter_approved_memories(result?.records ?? [])
    } catch (error) {
      approved_error.value = memory_review_error_text(error, '共享记忆加载')
    } finally {
      approved_loading.value = false
    }
  }

  /** 加载待审核列表：失败保留上一次数据 + 显式错误态 */
  async function load_pending(): Promise<void> {
    pending_loading.value = true
    pending_error.value = ''
    try {
      const result = await listPendingGlobalMemories({ page: 1, size: 100 })
      pending.value = result?.records ?? []
    } catch (error) {
      pending_error.value = memory_review_error_text(error, '待审核记忆加载')
    } finally {
      pending_loading.value = false
    }
  }

  /** 同时刷新两份列表（首屏 / 审核后） */
  async function load(): Promise<void> {
    await Promise.all([load_approved(), load_pending()])
  }

  /**
   * 批准/拒绝一条待审核记忆。
   * @returns true=服务端已确认；false=失败（原因见 review_error）或该行正在审核中
   */
  async function review(
    memory_id: number,
    decision: MemoryReviewDecision
  ): Promise<boolean> {
    if (reviewing.value[memory_id]) return false
    reviewing.value[memory_id] = decision
    review_error.value = ''
    try {
      if (decision === 'approve') {
        await approveGlobalMemory(memory_id)
      } else {
        await rejectGlobalMemory(memory_id)
      }
      // 服务端已确认：先本地移出 pending（刷新前按钮不再可点），再以服务端列表为准
      pending.value = pending.value.filter((item) => item.id !== memory_id)
      await load()
      return true
    } catch (error) {
      review_error.value = memory_review_error_text(
        error,
        decision === 'approve' ? '批准' : '拒绝'
      )
      // 失败可能是并发审核/已删除：刷新 pending 与 approved，回到服务端真值
      await load()
      return false
    } finally {
      delete reviewing.value[memory_id]
    }
  }

  return {
    approved,
    pending,
    pending_count,
    approved_loading,
    pending_loading,
    approved_error,
    pending_error,
    reviewing,
    review_error,
    review_action,
    is_reviewing,
    load_approved,
    load_pending,
    load,
    review
  }
})