<script setup lang="ts">
/**
 * 本文件用途：SE-7F 运行中 outbox 队列条 —— composer 上方浮层，拖拽排序 + 3 按钮 + 键盘。
 * 依据契约：
 *   - SE-7F 卡动作 2：max-height 30vh 可滚、>5 折叠「还有 N 条」、⠿/∧/✎/🗑、
 *     idle 时 ∧ disabled + 「当前无运行中任务」、steering 中 ∧=「取消插话」、
 *     injected/sent 的 ✎ disabled + 「撤回至输入框（保留附件与引用）」、
 *     🗑 立即移除 + 5s undo（无二次确认，undo 恢复原 seq）、拖拽期间暂停 flush、
 *     空队列高度 0（绝对定位浮层 → chat scrollTop / composer 位置 delta=0）。
 *   - SE-0 / D58：steer 只在步骤边界生效；pending 显示「将在当前步骤后生效」，
 *     APPLIED 由 conversation_message metadata{steered,queueId,atStep} 驱动（badge「已插话·第N步」）。
 * 边界：
 *   - 不 append 任务消息、不重建 timeline、不写 sessionCards；
 *   - 不新增 WS 事件；键盘 hookup 由主控 G3 在 Dashboard 捕获层调用 handle_keydown。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  status_label,
  useMessageQueueStore,
  type QueueItem
} from '@/stores/messageQueue'
import { steer_bridge, STEER_PENDING_NOTE } from '@/utils/steerBridge'
import { permission_label, sanitize_queue_permission } from '@/utils/permission'
import '@/styles/queue.css'

const props = withDefaults(
  defineProps<{
    /** 当前运行任务 id（steer 端点 /tasks/{id}/steer） */
    task_id?: number | null
    /** 会话最新一轮是否运行中（planning/executing/retrying） */
    run_active?: boolean
    /** run 标识（默认回落 task_id） */
    run_id?: number | string | null
    /** run 状态（error/failed/cancelled → 「任务已停止，N 条待发送」） */
    run_status?: string | null
    /** 折叠阈值（>5 项折叠「还有 N 条」） */
    max_visible?: number
  }>(),
  {
    task_id: null,
    run_active: false,
    run_id: null,
    run_status: null,
    max_visible: 5
  }
)

const emit = defineEmits<{
  /** 撤回成功：父级把 item.payload 全元数据合并进 composer（空=fill / 非空=append） */
  'restore-draft': [item: QueueItem]
  /** 用户点「继续发送」（run fail 后手动 flush；自动 flush 由 G3 在 run 结束时触发） */
  'resume-flush': []
  /** 插话结果（父级可 toast；组件内也有内联提示） */
  'steer-result': [payload: { queueId: string; ok: boolean; reason?: string }]
}>()

const queue = useMessageQueueStore()

onMounted(() => {
  void queue.hydrate()
})
onBeforeUnmount(() => {
  if (undo_timer !== null) {
    clearTimeout(undo_timer)
    undo_timer = null
  }
  if (notice_timer !== null) {
    clearTimeout(notice_timer)
    notice_timer = null
  }
  // 拖拽中被卸载必须解锁，否则 flush 永久暂停
  queue.set_reordering(false)
  queue.flush_persist()
})

const items = computed(() => queue.visible_items)
const queued_count = computed(() => queue.queued_count)
const expanded = ref(false)
const selected_index = ref(0)

/** >5 项折叠：默认只显示前 5 条 + 「还有 N 条」 */
const shown_items = computed(() =>
  expanded.value ? items.value : items.value.slice(0, Math.max(1, props.max_visible))
)
const hidden_count = computed(() => Math.max(0, items.value.length - Math.max(1, props.max_visible)))

/* ------------------------------ 删除 + 5s undo ------------------------------ */

const UNDO_MS = 5000
const undo_id = ref<string | null>(null)
let undo_timer: ReturnType<typeof setTimeout> | null = null

function clear_undo_timer(): void {
  if (undo_timer !== null) {
    clearTimeout(undo_timer)
    undo_timer = null
  }
}

function on_delete(item: QueueItem): void {
  if (item.status !== 'queued') return
  // 只保留一个待撤销项：删除上一条的撤销窗口立即收口（5s 后不可恢复）
  if (undo_id.value && undo_id.value !== item.queueId) {
    queue.purge_drop(undo_id.value)
  }
  const result = queue.drop(item.queueId)
  if (!result.ok) return
  undo_id.value = item.queueId
  clear_undo_timer()
  undo_timer = setTimeout(() => {
    undo_timer = null
    if (undo_id.value) {
      queue.purge_drop(undo_id.value)
      undo_id.value = null
    }
  }, UNDO_MS)
}

function on_undo(): void {
  if (!undo_id.value) return
  queue.undo_drop(undo_id.value)
  undo_id.value = null
  clear_undo_timer()
}

/* ------------------------------ 拖拽（暂停 flush，release 按新序） ------------------------------ */

const drag_id = ref<string | null>(null)
const drag_order = ref<string[]>([])

function item_of(queueId: string): QueueItem | undefined {
  return queue.get(queueId)
}

const display_items = computed<QueueItem[]>(() => {
  if (!drag_id.value) return shown_items.value
  const by_id = new Map(items.value.map((i) => [i.queueId, i]))
  return drag_order.value
    .map((id) => by_id.get(id))
    .filter((i): i is QueueItem => i != null)
})

function on_drag_start(item: QueueItem, event: DragEvent): void {
  if (item.status !== 'queued') return
  drag_id.value = item.queueId
  drag_order.value = items.value.map((i) => i.queueId)
  // 锁 isReordering → store.can_flush=false，flush 暂停
  queue.set_reordering(true)
  event.dataTransfer?.setData('text/plain', item.queueId)
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move'
}

function on_drag_over(target: QueueItem): void {
  if (!drag_id.value || target.status !== 'queued') return
  if (drag_id.value === target.queueId) return
  const list = drag_order.value.filter((id) => id !== drag_id.value)
  const index = list.indexOf(target.queueId)
  list.splice(index < 0 ? list.length : index, 0, drag_id.value as string)
  drag_order.value = list
}

/** 释放：按新序提交 reorder → 解锁 flush（按新 seq 发送） */
function commit_drag(): void {
  if (!drag_id.value) return
  const queued_ids = drag_order.value.filter(
    (id) => item_of(id)?.status === 'queued'
  )
  if (queued_ids.length) queue.reorder(queued_ids)
  drag_id.value = null
  drag_order.value = []
  queue.set_reordering(false)
}

function on_drag_end(): void {
  commit_drag()
}

/* ------------------------------ 3 按钮：steer / recall / delete ------------------------------ */

const busy_id = ref<string | null>(null)
const notice = ref('')
let notice_timer: ReturnType<typeof setTimeout> | null = null

function flash_notice(text: string): void {
  notice.value = text
  if (notice_timer !== null) clearTimeout(notice_timer)
  notice_timer = setTimeout(() => {
    notice_timer = null
    notice.value = ''
  }, 4000)
}

function steer_button_disabled(item: QueueItem): boolean {
  if (busy_id.value === item.queueId) return true
  if (item.status === 'steering') return false // 插话中 → 可「取消插话」
  if (item.status !== 'queued') return true
  return !props.run_active || props.task_id == null
}

function steer_title(item: QueueItem): string {
  if (item.status === 'steering') return '取消插话'
  if (!props.run_active) return '当前无运行中任务'
  if (item.status !== 'queued') return '该消息已不可插话'
  return item.pending ? STEER_PENDING_NOTE : '插话：当前步骤结束后生效（不打断 token 流）'
}

function steer_label(item: QueueItem): string {
  return item.status === 'steering' ? '取消插话' : `将第 ${item.seq} 条提升为插话`
}

function can_recall(item: QueueItem): boolean {
  // 只 queued 可撤回；injected/sent 严禁撤回（附件与引用仍全量恢复）
  return item.status === 'queued' && busy_id.value !== item.queueId
}

function recall_title(item: QueueItem): string {
  if (item.status === 'queued') return '撤回至输入框（保留附件与引用）'
  return `已${status_label(item.status)}，不可撤回`
}

function on_steer(item: QueueItem): void {
  if (item.status === 'steering') {
    const result = queue.cancel_steer(item.queueId)
    if (!result.ok && result.reason) flash_notice(result.reason)
    return
  }
  if (item.status !== 'queued') return
  const task_id = props.task_id
  if (!props.run_active || task_id == null) {
    flash_notice('当前无运行中任务')
    return
  }
  busy_id.value = item.queueId
  void steer_bridge
    .request(task_id, item.queueId, {
      runActive: props.run_active,
      runId: props.run_id ?? task_id
    })
    .then((result) => {
      emit('steer-result', { queueId: item.queueId, ok: result.ok, reason: result.reason })
      if (!result.ok) {
        flash_notice(result.reason ?? '插话未被受理')
      } else if (result.status === 'pending') {
        flash_notice(STEER_PENDING_NOTE)
      } else {
        notice.value = ''
      }
    })
    .finally(() => {
      busy_id.value = null
    })
}

function on_recall(item: QueueItem): void {
  if (!can_recall(item)) return
  const result = queue.recall(item.queueId)
  if (result.ok && result.item) {
    // 队列项已 recalled（终态）；父级负责 mergeIntoComposer 写回 composer（全元数据）
    emit('restore-draft', result.item)
  } else if (result.reason) {
    flash_notice(result.reason)
  }
}

/* ------------------------------ 键盘（G3 在 composer 捕获层调用） ------------------------------ */

/**
 * 处理 composer 键盘（返回 true 表示已消费，G3 据此 preventDefault）：
 * - composer 空 + ↑：撤回最后一条 queued；
 * - Esc：取消最新 steering；
 * - Ctrl/⌘ + ↑/↓：移动选中项（重排 queued）。
 */
function handle_keydown(event: KeyboardEvent, composer_empty: boolean): boolean {
  if (event.key === 'Escape') {
    const steering = queue.steering_items
    if (!steering.length) return false
    const latest = steering[steering.length - 1]
    const result = queue.cancel_steer(latest.queueId)
    if (result.ok) {
      event.preventDefault()
      return true
    }
    return false
  }

  if (
    event.key === 'ArrowUp' &&
    composer_empty &&
    !event.ctrlKey &&
    !event.metaKey &&
    !event.altKey &&
    !event.shiftKey
  ) {
    const queued = queue.queued_items
    if (!queued.length) return false
    event.preventDefault()
    on_recall(queued[queued.length - 1])
    return true
  }

  if ((event.key === 'ArrowUp' || event.key === 'ArrowDown') && (event.ctrlKey || event.metaKey)) {
    const queued = queue.queued_items
    if (queued.length < 2) return false
    event.preventDefault()
    const delta = event.key === 'ArrowUp' ? -1 : 1
    const next_index = Math.max(0, Math.min(queued.length - 1, selected_index.value + delta))
    if (next_index === selected_index.value) return true
    const ids = queued.map((i) => i.queueId)
    const moved = ids.splice(selected_index.value, 1)[0]
    ids.splice(next_index, 0, moved)
    queue.reorder(ids)
    selected_index.value = next_index
    return true
  }
  return false
}

defineExpose({ handle_keydown })

/* ------------------------------ 展示辅助 ------------------------------ */

function select_item(item: QueueItem): void {
  const index = queue.queued_items.findIndex((i) => i.queueId === item.queueId)
  if (index >= 0) selected_index.value = index
}

function item_aria(item: QueueItem, index: number): string {
  const text = item.payload.text.trim() || '（仅附件）'
  const preview = text.length > 40 ? `${text.slice(0, 40)}…` : text
  return `第 ${index + 1} 条，队列序号 ${item.seq}，${status_label(item.status)}：${preview}`
}

function item_text(item: QueueItem): string {
  const text = item.payload.text.trim()
  if (text) return text.replace(/\s+/g, ' ')
  if (item.payload.attachments.length) return `（${item.payload.attachments.length} 个附件）`
  return '（空消息）'
}

/** P0：队列项固化的非危险任务权限（flush 创建新任务时实际下发） */
function item_permission_label(item: QueueItem): string {
  return permission_label(sanitize_queue_permission(item.payload.permission_mode))
}

/** run fail/cancel → 保留 queued 并提示「任务已停止，N 条待发送」+ 手动继续 */
const run_failed = computed(() =>
  ['error', 'failed', 'cancelled'].includes(String(props.run_status ?? ''))
)
const run_stopped_notice = computed(() =>
  run_failed.value && queued_count.value > 0
    ? `任务已停止，${queued_count.value} 条待发送`
    : ''
)
</script>

<template>
  <!-- 空队列不渲染：绝对定位浮层 + height 0 挂载位 → composer 位置 delta=0 -->
  <section
    v-if="items.length"
    class="se-queue-bar"
    data-se-queue-bar
    role="region"
    aria-label="待发送队列"
  >
    <div class="se-queue-bar__head">
      <span class="se-queue-bar__title">队列</span>
      <span class="se-queue-bar__hint">{{ queued_count }} 条待发送</span>
    </div>

    <ul class="se-queue-bar__list" role="list" aria-label="队列项">
      <li
        v-for="(item, index) in display_items"
        :key="item.queueId"
        class="se-queue-bar__item"
        :class="{
          'is-selected': index === selected_index,
          'is-steering': item.status === 'steering',
          'is-applied': item.status === 'injected'
        }"
        role="listitem"
        :aria-label="item_aria(item, index)"
        :aria-selected="index === selected_index"
        @click="select_item(item)"
        @dragover.prevent="on_drag_over(item)"
        @drop.prevent="commit_drag"
      >
        <span
          class="se-queue-bar__drag"
          draggable="true"
          aria-hidden="true"
          title="拖拽排序（拖拽期间暂停自动发送）"
          @dragstart="on_drag_start(item, $event)"
          @dragend="on_drag_end"
        >⠿</span>
        <span class="se-queue-bar__seq" aria-hidden="true">{{ item.seq }}</span>
        <span class="se-queue-bar__text" :title="item.payload.text || '（仅附件）'">{{
          item_text(item)
        }}</span>
        <span
          class="se-queue-bar__perm"
          :title="`新任务权限：${item_permission_label(item)}（完全访问不随队列继承）`"
        >{{ item_permission_label(item) }}</span>

        <span
          v-if="item.status === 'steering' && item.pending"
          class="se-queue-bar__badge"
        >{{ STEER_PENDING_NOTE }}</span>
        <span v-else-if="item.status === 'steering'" class="se-queue-bar__badge">插话中…</span>
        <span
          v-else-if="item.status === 'injected'"
          class="se-queue-bar__badge is-applied"
        >已插话·第{{ item.injectedAt ?? '?' }}步</span>

        <button
          type="button"
          class="se-queue-bar__btn"
          :disabled="steer_button_disabled(item)"
          :title="steer_title(item)"
          :aria-label="steer_label(item)"
          @click.stop="on_steer(item)"
        >∧</button>
        <button
          type="button"
          class="se-queue-bar__btn"
          :disabled="!can_recall(item)"
          :title="recall_title(item)"
          :aria-label="recall_title(item)"
          @click.stop="on_recall(item)"
        >✎</button>
        <button
          type="button"
          class="se-queue-bar__btn is-danger"
          :disabled="item.status !== 'queued'"
          title="删除（5 秒内可撤销）"
          :aria-label="`删除第 ${item.seq} 条（5 秒内可撤销）`"
          @click.stop="on_delete(item)"
        >🗑</button>
      </li>
    </ul>

    <button
      v-if="hidden_count > 0"
      type="button"
      class="se-queue-bar__more"
      @click="expanded = !expanded"
    >{{ expanded ? '收起' : `还有 ${hidden_count} 条` }}</button>

    <div v-if="run_stopped_notice" class="se-queue-bar__notice" role="status">
      <span>{{ run_stopped_notice }}</span>
      <button type="button" class="se-queue-bar__notice-act" @click="emit('resume-flush')">
        继续发送
      </button>
    </div>

    <div v-if="notice" class="se-queue-bar__hint" role="status">{{ notice }}</div>

    <div v-if="undo_id" class="se-queue-bar__undo" role="status">
      <span>已删除 1 条</span>
      <button type="button" class="se-queue-bar__undo-act" @click="on_undo">撤销</button>
      <span class="se-queue-bar__undo-timer">5 秒内有效</span>
    </div>
  </section>
</template>