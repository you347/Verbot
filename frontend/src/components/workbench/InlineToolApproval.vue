<script setup lang="ts">
/**
 * 本文件用途：工作台内联工具审批卡（Wave 1 Lane C）。
 * 依据：`contracts/ws/events.md` 5.10 tool_permission_request 与既有 ToolPermissionDialog 的按钮语义。
 * 主要责任：
 *   1. 在会话流末尾就地展示**当前任务**的待审批请求，不再用全屏模态遮罩打断阅读；
 *   2. 每条请求独立操作：拒绝 / 本任务内允许 / 允许一次；提交中禁用；失败可重试；过期只读。
 *
 * 接线方式（重要，测试据此写）：
 * - 数据由父级（ConversationPanel）按 task_id 过滤后经 `requests` prop 传入，本组件不取数；
 * - 动作**直接调用 task store**（respondToolPermission / retryToolPermission），
 *   因此父级 ConversationPanel 保持只读（不写审批状态、不回执），
 *   测试用真实 store + 桩掉 `@/api/task` 即可断言回执与重试。
 * - 倒计时到点只在本地把卡片降级为「已过期」只读（不写 store）；
 *   真正的过期收口仍由 store 的 expireToolPermission / 补拉负责，避免两处各写一遍状态机。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  useTaskStore,
  type ToolPermissionDecision,
  type ToolPermissionRequest,
  type ToolPermissionStatus
} from '@/stores/task'

const props = withDefaults(
  defineProps<{
    /** 当前任务的审批请求（父级按 task_id 过滤；可含 failed / expired） */
    requests?: ToolPermissionRequest[]
    /** 归属任务（回执时带上，避免不同任务的同名 request_id 串台） */
    task_id?: number | null
    /** 其他任务的待审批条数（只用于底部提示，不在此处操作） */
    other_tasks_count?: number
  }>(),
  {
    requests: () => [],
    task_id: null,
    other_tasks_count: 0
  }
)

const task_store = useTaskStore()

/** 每秒刷新一次：只驱动剩余秒数与本地过期降级，不轮询接口 */
const now = ref(Date.now())
let timer: number | null = null

const ACTIVE_STATUSES: ToolPermissionStatus[] = ['requested', 'submitting', 'failed']

/** 按过期时间升序（同一时刻按到达顺序），与服务端队列口径一致 */
const ordered = computed(() =>
  [...props.requests].sort(
    (a, b) => a.expires_at_ms - b.expires_at_ms || a.received_at - b.received_at
  )
)

function key_of(request: ToolPermissionRequest): string {
  return `${request.task_id}:${request.request_id}`
}

/** 每条请求各自的剩余秒数（按服务端 expires_at 折算） */
function remaining(request: ToolPermissionRequest): number {
  const left = Math.ceil((request.expires_at_ms - now.value) / 1000)
  return Math.max(0, left)
}

/** 倒计时归零后本地降级为过期（只读，不改 store） */
function locally_expired(request: ToolPermissionRequest): boolean {
  if (request.status !== 'requested' && request.status !== 'failed') return false
  return remaining(request) <= 0
}

function display_status(request: ToolPermissionRequest): ToolPermissionStatus {
  return locally_expired(request) ? 'expired' : request.status
}

function label_of(status?: ToolPermissionStatus): string {
  switch (status) {
    case 'requested':
      return '待审批'
    case 'submitting':
      return '提交中'
    case 'approved':
      return '已允许'
    case 'denied':
      return '已拒绝'
    case 'failed':
      return '提交失败'
    case 'expired':
      return '已过期'
    default:
      return '待审批'
  }
}

/** 命令优先；没有 command/code 时回退到参数 JSON 原文 */
function args_text(request: ToolPermissionRequest): string {
  const args = (request.args ?? {}) as Record<string, unknown>
  const raw = args.command ?? args.code
  if (typeof raw === 'string' && raw.trim()) return raw
  try {
    return JSON.stringify(args, null, 2)
  } catch {
    return String(args)
  }
}

function risk_label(raw_risk: unknown): string {
  const raw = String(raw_risk ?? '').trim()
  if (!raw) return '未标注'
  const map: Record<string, string> = {
    low: '低',
    medium: '中',
    high: '高',
    critical: '极高',
    dangerous: '危险'
  }
  return map[raw.toLowerCase()] ? `${map[raw.toLowerCase()]}（${raw}）` : raw
}

/** 活动（可操作或提交中）请求条数；本地已过期的计入过期数 */
const queue_count = computed(
  () =>
    ordered.value.filter(
      (item) => ACTIVE_STATUSES.includes(item.status) && !locally_expired(item)
    ).length
)
const expired_count = computed(() => ordered.value.length - queue_count.value)

/** 未过期的活动请求才显示按钮行（submitting 也显示，但禁用） */
function show_actions(request: ToolPermissionRequest): boolean {
  return ACTIVE_STATUSES.includes(request.status) && !locally_expired(request)
}

/** 提交中 / 已收口 / 本地过期 → 三按钮禁用（防重复点击） */
function actions_disabled(request: ToolPermissionRequest): boolean {
  if (locally_expired(request)) return true
  return request.status !== 'requested' && request.status !== 'failed'
}

/** 回执用 task_id：优先 props（父级即当前任务），回退请求自带 */
function task_id_of(request: ToolPermissionRequest): number {
  return props.task_id ?? request.task_id
}

async function decide(
  request: ToolPermissionRequest,
  decision: ToolPermissionDecision
): Promise<void> {
  // 只有 requested / failed 可提交；submitting 与终态、本地过期一律忽略（与全局弹窗一致）。
  if (request.status !== 'requested' && request.status !== 'failed') return
  if (locally_expired(request)) return
  // 不吞错：失败原因由 store 写回对应请求，卡片内展示并可重试。
  await task_store.respondToolPermission(request.request_id, decision, task_id_of(request))
}

async function retry(request: ToolPermissionRequest): Promise<void> {
  if (request.status !== 'failed') return
  await task_store.retryToolPermission(request.request_id, task_id_of(request))
}

function tick(): void {
  now.value = Date.now()
}

onMounted(() => {
  timer = window.setInterval(tick, 1000)
})

onBeforeUnmount(() => {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
})
</script>

<template>
  <section v-if="ordered.length" class="ia" data-inline-approval aria-label="本任务操作许可">
    <header class="ia__head">
      <span class="ia__title">操作许可 · 本任务</span>
      <span v-if="queue_count > 1" class="ia__count" data-inline-count>
        还有 {{ queue_count - 1 }} 个待审批
      </span>
      <span v-if="expired_count > 0" class="ia__count is-expired" data-inline-expired-count>
        已过期 {{ expired_count }} 个
      </span>
    </header>

    <article
      v-for="item in ordered"
      :key="key_of(item)"
      class="ia__card"
      :class="`is-${display_status(item)}`"
      :data-request-id="item.request_id"
    >
      <div class="ia__row">
        <span class="ia__tool mono">{{ item.tool || 'tool' }}</span>
        <span class="ia__status" :class="`is-${display_status(item)}`" data-inline-status>
          {{ label_of(display_status(item)) }}
        </span>
        <span class="ia__remain mono" :class="{ 'is-urgent': remaining(item) <= 15 }">
          剩余 {{ remaining(item) }}s
        </span>
      </div>

      <pre class="ia__args mono" data-inline-args>{{ args_text(item) }}</pre>

      <dl class="ia__meta">
        <div>
          <dt>工作区</dt>
          <dd class="mono" :title="item.workspace_path">{{ item.workspace_path || '—' }}</dd>
        </div>
        <div>
          <dt>风险</dt>
          <dd class="mono" :class="{ 'is-risk': !!item.risk }">{{ risk_label(item.risk) }}</dd>
        </div>
      </dl>

      <p v-if="display_status(item) === 'submitting'" class="ia__hint">正在提交，请勿重复点击…</p>

      <p v-if="item.reason" class="ia__hint">服务端说明：{{ item.reason }}</p>

      <!-- 失败保留原请求 + 原因 + 重试（不吞错） -->
      <p v-if="item.status === 'failed'" class="ia__hint ia__hint--error" data-inline-error>
        提交失败：{{ item.error || '未知错误' }}
        <button type="button" class="ia__retry" data-inline-retry @click="retry(item)">重试</button>
      </p>

      <!-- 过期只读：不给按钮，明确该命令不会执行 -->
      <p
        v-if="display_status(item) === 'expired'"
        class="ia__hint ia__hint--error"
        data-inline-expired
      >
        审批已过期（{{ item.error || '已超时' }}），该命令不会执行。
      </p>

      <div v-if="show_actions(item)" class="ia__acts">
        <button
          type="button"
          class="ia__btn ia__btn--deny"
          data-inline-decide="deny"
          :disabled="actions_disabled(item)"
          @click="decide(item, 'deny')"
        >
          拒绝
        </button>
        <button
          type="button"
          class="ia__btn"
          data-inline-decide="allow_task"
          :disabled="actions_disabled(item)"
          @click="decide(item, 'allow_task')"
        >
          本任务内允许
        </button>
        <button
          type="button"
          class="ia__btn ia__btn--primary"
          data-inline-decide="allow_once"
          :disabled="actions_disabled(item)"
          @click="decide(item, 'allow_once')"
        >
          允许一次
        </button>
      </div>
    </article>

    <p v-if="other_tasks_count > 0" class="ia__other" data-inline-other-hint>
      其他任务的待审批见「需要我」（{{ other_tasks_count }} 条）。
    </p>
  </section>
</template>

<style scoped>
/* 内联卡不使用遮罩：占用会话流末尾，随消息一起滚动 */
.ia {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  padding: var(--sp-3);
  border-radius: var(--radius-lg, 12px);
  border: 1px solid color-mix(in srgb, var(--st-waiting, #e3a72f) 40%, transparent);
  background: color-mix(in srgb, var(--st-waiting, #e3a72f) 8%, var(--surface, #262626));
}

.ia__head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sp-2);
}
.ia__title {
  font-size: var(--fs-sm, 13px);
  font-weight: var(--fw-semibold, 600);
  color: var(--text, #ececec);
}
.ia__count {
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--st-waiting, #e3a72f) 42%, transparent);
  color: var(--st-waiting, #e3a72f);
  font-size: var(--fs-micro, 11px);
  line-height: 1.6;
}
.ia__count.is-expired {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}

.ia__card {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  padding: var(--sp-3);
  border-radius: var(--radius-md, 10px);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface-2, rgba(255, 255, 255, 0.04));
}
.ia__card.is-failed {
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}
.ia__card.is-expired {
  opacity: 0.75;
}

.ia__row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sp-2);
  min-width: 0;
}
.ia__tool {
  flex: none;
  padding: 1px 8px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid color-mix(in srgb, var(--st-waiting, #e3a72f) 42%, transparent);
  font-size: var(--fs-micro, 11px);
  font-weight: var(--fw-semibold, 600);
  color: var(--st-waiting, #e3a72f);
}
.ia__status {
  flex: none;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  color: var(--text-2, #b4b4b4);
  font-size: var(--fs-micro, 11px);
}
.ia__status.is-submitting {
  color: var(--st-waiting, #e3a72f);
  border-color: color-mix(in srgb, var(--st-waiting, #e3a72f) 42%, transparent);
}
.ia__status.is-failed,
.ia__status.is-expired {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}
.ia__remain {
  margin-left: auto;
  flex: none;
  font-size: var(--fs-micro, 11px);
  font-variant-numeric: tabular-nums;
  color: var(--text-3, #9b9b9b);
}
.ia__remain.is-urgent {
  color: var(--st-error, #ff5a47);
}

/* 命令/参数：原文展示，限高可滚动（长命令不撑爆中栏） */
.ia__args {
  margin: 0;
  max-height: 148px;
  overflow-y: auto;
  padding: var(--sp-2);
  border-radius: var(--radius-sm, 6px);
  background: var(--surface, #262626);
  font-size: var(--fs-xs, 12px);
  line-height: 1.65;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.ia__meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--sp-2) var(--sp-4);
  margin: 0;
}
.ia__meta div {
  min-width: 0;
}
.ia__meta dt {
  font-size: var(--fs-micro, 11px);
  color: var(--text-3, #9b9b9b);
}
.ia__meta dd {
  margin: 1px 0 0;
  max-width: 34em;
  font-size: var(--fs-micro, 11px);
  color: var(--text-2, #b4b4b4);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ia__meta dd.is-risk {
  color: var(--st-waiting, #e3a72f);
}

.ia__hint {
  margin: 0;
  font-size: var(--fs-xs, 12px);
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}
.ia__hint--error {
  color: var(--st-error, #ff5a47);
}
.ia__retry {
  margin-left: 8px;
  padding: 1px 10px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid color-mix(in srgb, var(--st-error, #ff5a47) 45%, transparent);
  background: transparent;
  color: var(--st-error, #ff5a47);
  font-size: var(--fs-xs, 12px);
  cursor: pointer;
}
.ia__retry:hover {
  background: var(--st-error-tint);
}

.ia__acts {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--sp-2);
}
.ia__btn {
  padding: 5px 12px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  background: var(--surface, #262626);
  color: var(--text-2, #b4b4b4);
  font-size: var(--fs-xs, 12px);
  font-weight: var(--fw-medium, 500);
  cursor: pointer;
  transition:
    color var(--dur-fast, 120ms) var(--ease-out, ease),
    border-color var(--dur-fast, 120ms) var(--ease-out, ease),
    background var(--dur-fast, 120ms) var(--ease-out, ease);
}
.ia__btn:hover {
  color: var(--text, #ececec);
  border-color: var(--border-accent, rgba(255, 255, 255, 0.28));
}
.ia__btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.ia__btn--deny {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 38%, transparent);
}
.ia__btn--deny:hover {
  background: var(--st-error-tint);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 58%, transparent);
}
.ia__btn--primary {
  color: var(--accent-contrast, #fff);
  background: var(--accent, #4f7cff);
  border-color: transparent;
}
.ia__btn--primary:hover {
  background: var(--accent-hover, #3f6cf0);
  border-color: transparent;
}

.ia__other {
  margin: 0;
  font-size: var(--fs-micro, 11px);
  color: var(--text-3, #9b9b9b);
}

@media (prefers-reduced-motion: reduce) {
  .ia__btn {
    transition: none;
  }
}
</style>