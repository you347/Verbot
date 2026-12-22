<script setup lang="ts">
/**
 * 本文件用途：Wave 1 Lane A「需要我」聚合页（真实数据，不造 fixture）。
 *
 * 数据来源（全部为既有真实 slice，不新增任何映射）：
 *   1. 任务列表 taskStore.tasks（fetchTasks({page:1,size:50})）：按后端派生 stage 归组；
 *      - person/answer        → 待你回答
 *      - person/recovery /    → 待恢复 / 已暂停
 *        person/paused
 *      - status=planning      → 计划待确认（与实时 plan_review 去重合并）
 *   2. 待确认计划 taskStore.plan_review（WS plan_review / plan_updated）
 *   3. 工具待审批 taskStore.pendingPermissions（WS tool_permission_request）
 *   4. 澄清待确认 stores/clarify 的 entries（status=awaiting_input 且 taskId 非空）
 *
 * 边界：
 *   - stage 中文标签一律走 api/task.ts 的 stageLabel，颜色走 utils/status.ts 的 status_meta，
 *     本页不自造阶段映射；
 *   - 实时 slice（plan_review / pendingPermissions / clarify）只覆盖「已加载/已推送」的任务，
 *     跨任务的待审批需由任务加载或 WS 推送补齐，本页不额外扇出请求；
 *   - 任务行点击：有 session_id 去 /chat/{session_id}?task={id}，否则 /dashboard?task={id}。
 */
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { stageLabel, type TaskListItem } from '@/api/task'
import { listOutputs } from '@/api/resource'
import { useTaskStore } from '@/stores/task'
import { useClarifyStore } from '@/stores/clarify'
import { useNotificationStore } from '@/stores/notification'
import { status_meta } from '@/utils/status'
import PageHeader from '@/components/pages/PageHeader.vue'

const router = useRouter()
const task_store = useTaskStore()
const clarify_store = useClarifyStore()
const notification_store = useNotificationStore()

/** 刷新失败原因：非空即展示在页面上，不静默吞错 */
const load_error = ref('')

/* ------------------------------ P2-B 个人收件箱数据 ------------------------------ */

/** 已完成任务关联的产出数量（真实 GET /outputs；与任务列表一样允许失败降级，不造数） */
const outputs_by_task = ref<Map<number, number>>(new Map())

/** 「等待验收」本地已检查集合：点击行进入任务后不再重复提醒（只记本地偏好） */
const ACCEPTED_KEY = 'verbot.inbox.accepted'
function read_accepted(): Set<number> {
  try {
    const raw = localStorage.getItem(ACCEPTED_KEY)
    const parsed = raw ? (JSON.parse(raw) as unknown) : []
    if (!Array.isArray(parsed)) return new Set()
    return new Set(parsed.filter((n): n is number => typeof n === 'number' && Number.isFinite(n)))
  } catch {
    return new Set()
  }
}
const accepted_ids = ref<Set<number>>(read_accepted())
function persist_accepted(): void {
  try {
    localStorage.setItem(ACCEPTED_KEY, JSON.stringify([...accepted_ids.value]))
  } catch {
    // 隐私模式：仅本次页面内生效
  }
}
function mark_accepted(task_id: number): void {
  if (accepted_ids.value.has(task_id)) return
  const next = new Set(accepted_ids.value)
  next.add(task_id)
  accepted_ids.value = next
  persist_accepted()
}

async function fetch_inbox_sources(): Promise<void> {
  const [outputs_result] = await Promise.allSettled([
    listOutputs({ page: 1, size: 100 }),
    notification_store.fetchNotifications({ page: 1, size: 20 })
  ])
  if (outputs_result.status === 'fulfilled') {
    const map = new Map<number, number>()
    for (const output of outputs_result.value.records ?? []) {
      if (output.is_deleted || output.task_id == null) continue
      map.set(output.task_id, (map.get(output.task_id) ?? 0) + 1)
    }
    outputs_by_task.value = map
  } else {
    outputs_by_task.value = new Map()
  }
}

/** 顶部「刷新」：任务列表 + 产出/通知来源；失败可见，不静默 */
async function refresh(): Promise<void> {
  load_error.value = ''
  try {
    await Promise.all([
      task_store.fetchTasks({ page: 1, size: 50 }),
      fetch_inbox_sources()
    ])
  } catch (error) {
    load_error.value = error instanceof Error && error.message ? error.message : '刷新失败，请稍后重试'
  }
}

onMounted(() => {
  void refresh()
})

/* ------------------------------ 行模型（统一渲染） ------------------------------ */

interface NeedsRow {
  key: string
  task_id?: number | null
  session_id?: string | null
  title: string
  detail: string
  sub?: string
  /** 状态点颜色（来自 status_meta 的 --st-* 令牌） */
  tone: string
  /** 自定义跳转目标（通知等非任务行） */
  to?: string
  /** 点击后执行的轻量副作用（标记已读 / 验收） */
  on_click?: () => void
  /** 排序时间戳（等待验收按完成时间倒序） */
  time?: number
}

/** 从已加载任务列表里补出会话标识（实时 slice 只带 task_id） */
function session_of(task_id: number): string | null {
  return task_store.tasks.find((t) => t.id === task_id)?.session_id ?? null
}

/** 任务标题：列表里找不到时用「任务 #id」占位，不伪造标题 */
function task_title(task_id: number): string {
  return task_store.tasks.find((t) => t.id === task_id)?.title || `任务 #${task_id}`
}

/** 把一条任务列表项转成行（stage 中文标签走既有 stageLabel） */
function task_row(task: TaskListItem): NeedsRow {
  return {
    key: `task-${task.id}`,
    task_id: task.id,
    session_id: task.session_id ?? null,
    title: task.title || `任务 #${task.id}`,
    detail: stageLabel(task.stage),
    tone: status_meta(task.status).color
  }
}

/** 行点击目标：自定义目标优先；任务行有 session_id 进聊天页并带 ?task=，否则回工作台 */
function row_to(row: NeedsRow): string {
  if (row.to) return row.to
  if (row.task_id == null) return '/needs-me'
  return row.session_id
    ? `/chat/${encodeURIComponent(row.session_id)}?task=${row.task_id}`
    : `/dashboard?task=${row.task_id}`
}

function on_row_click(row: NeedsRow): void {
  row.on_click?.()
}

/* ---------------------------------- 分组 ---------------------------------- */

/** 待你回答（person/answer） */
const answer_rows = computed<NeedsRow[]>(() =>
  task_store.tasks.filter((t) => t.stage === 'person/answer').map(task_row)
)

/**
 * 计划待确认：status=planning 的任务 ∪ 实时 plan_review 对应任务（按 task_id 去重）。
 * plan_review 只带 task_id，标题/会话标识从已加载列表里回填。
 */
const plan_rows = computed<NeedsRow[]>(() => {
  const by_id = new Map<number, NeedsRow>()
  for (const task of task_store.tasks) {
    if (task.status === 'planning') {
      by_id.set(task.id, { ...task_row(task), detail: '计划已生成，等待你确认', tone: 'var(--st-waiting)' })
    }
  }
  const live = task_store.plan_review
  if (live && !live.readonly && !by_id.has(live.task_id)) {
    by_id.set(live.task_id, {
      key: `plan-${live.task_id}`,
      task_id: live.task_id,
      session_id: session_of(live.task_id),
      title: task_title(live.task_id),
      detail: `${live.steps?.length ?? 0} 步计划待确认`,
      tone: 'var(--st-waiting)'
    })
  }
  return [...by_id.values()]
})

/** 工具待审批（live pendingPermissions，按 task_id:request_id 稳定） */
const permission_rows = computed<NeedsRow[]>(() =>
  task_store.pendingPermissions.map((perm) => ({
    key: `perm-${perm.task_id}-${perm.request_id}`,
    task_id: perm.task_id,
    session_id: session_of(perm.task_id),
    title: task_title(perm.task_id),
    detail: `工具 ${perm.tool} · 风险 ${perm.risk || '未标注'}`,
    sub: perm.workspace_path || undefined,
    tone: 'var(--st-error)'
  }))
)

/** 澄清待确认（awaiting_input 且 taskId 非空） */
const clarify_rows = computed<NeedsRow[]>(() => {
  const rows: NeedsRow[] = []
  for (const entry of clarify_store.clarify_by_card_id.values()) {
    if (entry.status !== 'awaiting_input' || entry.taskId == null) continue
    rows.push({
      key: `clarify-${entry.cardId}`,
      task_id: entry.taskId,
      session_id: session_of(entry.taskId),
      title: task_title(entry.taskId),
      detail: `澄清待确认 · ${entry.questions.length} 个问题 · 第 ${entry.round} 轮`,
      tone: 'var(--st-waiting)'
    })
  }
  return rows
})

/** 执行异常：失败任务 + 待恢复 / 已暂停（同一任务只出现一次） */
const exception_rows = computed<NeedsRow[]>(() => {
  const rows: NeedsRow[] = []
  for (const task of task_store.tasks) {
    const status = String(task.status ?? '')
    const is_error = status === 'error' || status === 'failed'
    const is_recovery = task.stage === 'person/recovery' || task.stage === 'person/paused'
    if (!is_error && !is_recovery) continue
    const recovery_label = task.stage === 'person/paused' ? '任务已暂停，等待你恢复' : '执行中断，等待你恢复'
    const detail = is_error
      ? task.stage && task.stage.startsWith('person/')
        ? `执行失败 · ${recovery_label}`
        : '执行异常，请查看失败原因'
      : recovery_label
    rows.push({
      ...task_row(task),
      detail,
      tone: is_error ? 'var(--st-error)' : 'var(--st-waiting)'
    })
  }
  return rows
})

/** 等待验收：已完成且真实有产出、未在本地标记已检查的任务 */
const pending_acceptance_rows = computed<NeedsRow[]>(() => {
  const rows: NeedsRow[] = []
  for (const task of task_store.tasks) {
    if (!['done', 'completed'].includes(String(task.status ?? ''))) continue
    const output_count = outputs_by_task.value.get(task.id) ?? 0
    if (output_count <= 0 || accepted_ids.value.has(task.id)) continue
    const time = Date.parse(task.completed_at ?? task.created_at) || 0
    rows.push({
      ...task_row(task),
      key: `review-${task.id}`,
      detail: `已生成 ${output_count} 个产出，请检查`,
      tone: 'var(--st-done)',
      time,
      on_click: () => mark_accepted(task.id)
    })
  }
  return rows.sort((a, b) => (b.time ?? 0) - (a.time ?? 0))
})

/** 普通通知：未读通知（个人收件箱最末优先级） */
const notification_rows = computed<NeedsRow[]>(() =>
  notification_store.notifications
    .filter((item) => !item.is_read)
    .slice(0, 10)
    .map((item) => ({
      key: `notify-${item.id}-${item.created_at}`,
      title: item.title || '通知',
      detail: item.content || '',
      tone: 'var(--st-idle)',
      to: '/messages',
      on_click: () => {
        if (item.id > 0) {
          void notification_store.markRead(item.id).catch(() => undefined)
        }
      }
    }))
)

/**
 * 个人待办收件箱分组（固定优先级）：
 * 等待确认 → 等待补充 → 执行异常 → 等待验收 → 普通通知。
 * 只渲染有真实数据来源且非空的组。
 */
const groups = computed(() =>
  [
    { key: 'confirm', title: '等待确认', rows: [...plan_rows.value, ...permission_rows.value] },
    { key: 'supplement', title: '等待补充', rows: [...clarify_rows.value, ...answer_rows.value] },
    { key: 'exception', title: '执行异常', rows: exception_rows.value },
    { key: 'review', title: '等待验收', rows: pending_acceptance_rows.value },
    { key: 'notifications', title: '普通通知', rows: notification_rows.value }
  ].filter((group) => group.rows.length > 0)
)

const has_any = computed(() => groups.value.length > 0)

/** 返回工作台（空态里的「去工作台」入口） */
function go_dashboard(): void {
  void router.push('/dashboard')
}
</script>

<template>
  <div class="verbot-page needs">
    <PageHeader title="需要我" desc="个人工作收件箱：等待确认、等待补充、执行异常、等待验收与最近通知">
      <button
        type="button"
        class="needs__refresh"
        :disabled="task_store.loading"
        @click="refresh"
      >
        {{ task_store.loading ? '刷新中…' : '刷新' }}
      </button>
    </PageHeader>

    <div class="needs__body">
      <p v-if="load_error" class="needs__error" role="alert">
        刷新失败：{{ load_error }}
        <button type="button" class="needs__retry" @click="refresh">重试</button>
      </p>
      <p v-else-if="task_store.loading && !has_any" class="needs__loading">正在加载需要你处理的事项…</p>

      <div v-if="has_any" class="needs__groups">
        <section
          v-for="group in groups"
          :key="group.key"
          class="grp"
          :data-group="group.key"
          :aria-label="group.title"
        >
          <header class="grp__head">
            <h2 class="grp__title">{{ group.title }}</h2>
            <span class="grp__n">{{ group.rows.length }}</span>
          </header>
          <ul class="grp__list">
            <li v-for="row in group.rows" :key="row.key" class="grp__item">
              <RouterLink :to="row_to(row)" class="nrow" @click="on_row_click(row)">
                <i class="nrow__dot" :style="{ background: row.tone }" aria-hidden="true" />
                <span class="nrow__body">
                  <span class="nrow__title">{{ row.title }}</span>
                  <span class="nrow__detail">{{ row.detail }}</span>
                  <span v-if="row.sub" class="nrow__sub">{{ row.sub }}</span>
                </span>
                <span class="nrow__go" aria-hidden="true">前往</span>
              </RouterLink>
            </li>
          </ul>
        </section>
      </div>

      <div
        v-else-if="!task_store.loading && !load_error"
        class="needs__empty"
      >
        <p class="needs__empty-title">目前没有需要你处理的事项</p>
        <p class="needs__empty-desc">
          等待确认的计划/审批、等待补充的澄清/回答、执行异常、等待验收的产出与未读通知都会出现在这里。
        </p>
        <button type="button" class="needs__to-dashboard" @click="go_dashboard">回到工作台</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.verbot-page.needs {
  padding: 0;
  gap: 0;
}

.needs__body {
  display: flex;
  flex-direction: column;
  gap: 20px;
  width: 100%;
  max-width: 920px;
  margin: 0 auto;
  padding: 24px var(--sp-6, 24px) 64px;
  box-sizing: border-box;
}

/* 顶部刷新按钮：与页头右侧主操作同为 36px 高 */
.needs__refresh {
  height: 36px;
  padding: 0 var(--sp-4, 16px);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  font-family: inherit;
  font-size: 13px;
  color: var(--text);
  white-space: nowrap;
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.needs__refresh:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--surface-hover);
}
.needs__refresh:disabled {
  opacity: 0.55;
  cursor: default;
}
.needs__refresh:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

/* 加载 / 失败：可见，不静默 */
.needs__loading {
  margin: 0;
  padding: 12px 14px;
  border-radius: var(--radius-md);
  background: var(--surface-2);
  font-size: 13px;
  color: var(--text-3);
}
.needs__error {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 0;
  padding: 12px 14px;
  border: 1px solid var(--st-error);
  border-radius: var(--radius-md);
  background: var(--st-error-tint);
  font-size: 13px;
  color: var(--text);
}
.needs__retry {
  flex: none;
  height: 28px;
  padding: 0 12px;
  border: 1px solid var(--st-error);
  border-radius: var(--radius-sm);
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--st-error);
  cursor: pointer;
}
.needs__retry:hover {
  background: var(--st-error);
  color: var(--text-inverse);
}

.needs__groups {
  display: flex;
  flex-direction: column;
  gap: 18px;
}

/* 分组卡片：色差 + 圆角，无边框（沿用 --surface / --shadow-card） */
.grp {
  background: var(--surface);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-card);
  padding: 6px 6px 10px;
}
.grp__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 12px 8px;
}
.grp__title {
  margin: 0;
  font-size: 14px;
  font-weight: var(--fw-semibold);
  color: var(--text);
}
.grp__n {
  flex: none;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-pill);
  background: var(--surface-2);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  font-variant-numeric: tabular-nums;
  color: var(--text-2);
}
.grp__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.grp__item {
  margin: 0;
}

/* 行：36px+，hover/active 用色阶表达 */
.nrow {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 12px;
  border-radius: var(--radius-md);
  color: var(--text);
  transition: background var(--dur-fast) var(--ease-out);
}
.nrow:hover {
  background: var(--surface-hover);
}
.nrow:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: -2px;
}
.nrow__dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.nrow__body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.nrow__title {
  font-size: 14px;
  line-height: 1.3;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.nrow__detail {
  font-size: 12px;
  line-height: 1.3;
  color: var(--text-3);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.nrow__sub {
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 1.3;
  color: var(--text-4);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.nrow__go {
  flex: none;
  font-size: 12px;
  color: var(--text-4);
}

/* 空态 */
.needs__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 72px var(--sp-4);
  text-align: center;
}
.needs__empty-title {
  margin: 0;
  font-size: 15px;
  font-weight: var(--fw-medium);
  color: var(--text);
}
.needs__empty-desc {
  margin: 0;
  max-width: 420px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-3);
}
.needs__to-dashboard {
  margin-top: 6px;
  height: 34px;
  padding: 0 16px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  font-family: inherit;
  font-size: 13px;
  color: var(--text);
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.needs__to-dashboard:hover {
  border-color: var(--border-strong);
  background: var(--surface-hover);
}

@media (prefers-reduced-motion: reduce) {
  .needs__refresh,
  .nrow,
  .needs__to-dashboard {
    transition: none;
  }
}
</style>