<script setup lang="ts">
/**
 * 本文件用途：操作许可面板（高风险工具执行前的人工确认）。
 * 依据契约：contracts/ws/events.md 5.10 tool_permission_request（V2-A1 additive 字段）
 * 主要责任：把「模型想在本机执行的命令」原文摆到用户面前，让用户决定允许一次 / 本任务内允许 / 拒绝。
 *
 * V2-A1 变更：
 * - 不再假设「同一时刻只有一个工具在等」：展示队列（还有 N 个待审批），按各自 expires_at 倒计时；
 * - 提交中禁用按钮（防重复点击）；失败显示原因并允许重试；404/410 标记 expired 不再重试；
 * - 不再 `.catch(() => undefined)` 吞错；错误由 store 记在对应请求上（一个请求失败不影响其它请求）。
 *
 * 设计取舍：
 * - 只显示命令与工作区，不显示模型的自述——用户要判断的是**这条命令**能不能跑；
 * - Esc 与超时都按拒绝处理（安全默认），不提供"点击外部关闭"（避免误关等于默认允许）；
 * - 三个按钮的视觉权重不同：拒绝是描边、允许一次是主色、本任务内允许是次级。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  useTaskStore,
  type ToolPermissionDecision,
  type ToolPermissionRequest,
  type ToolPermissionStatus
} from '@/stores/task'

const task_store = useTaskStore()

const now = ref(Date.now())
let timer: number | null = null
const selected_key = ref<string | null>(null)

const queue = computed(() => task_store.pendingPermissions)
const queue_count = computed(() => queue.value.length)
const expired_requests = computed(() => task_store.expiredPermissions)
const expired_count = computed(() => expired_requests.value.length)

function key_of(request: ToolPermissionRequest): string {
  return `${request.task_id}:${request.request_id}`
}

const current = computed<ToolPermissionRequest | null>(() => {
  if (!queue.value.length) return null
  return (
    queue.value.find((item) => key_of(item) === selected_key.value) ?? queue.value[0] ?? null
  )
})

const command_text = computed(() => {
  const args = current.value?.args ?? {}
  const raw = (args as Record<string, unknown>).command ?? (args as Record<string, unknown>).code
  if (typeof raw === 'string' && raw.trim()) return raw
  return JSON.stringify(args, null, 2)
})

const tool_label = computed(() => current.value?.tool ?? '')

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

/** 每条请求各自的剩余秒数（按服务端 expires_at / 事件 expires_in 计算） */
function remaining(request: ToolPermissionRequest): number {
  const left = Math.ceil((request.expires_at_ms - now.value) / 1000)
  return Math.max(0, left)
}

const risk_label = computed(() => {
  const raw = String(current.value?.risk ?? '').trim()
  if (!raw) return '未标注'
  const map: Record<string, string> = {
    low: '低',
    medium: '中',
    high: '高',
    critical: '极高',
    dangerous: '危险'
  }
  return map[raw.toLowerCase()] ? `${map[raw.toLowerCase()]}（${raw}）` : raw
})

const is_submitting = computed(() => current.value?.status === 'submitting')

/** 提交中 / 已收口（expired 等）时三按钮全部禁用（防重复点击） */
const actions_disabled = computed(() => {
  const request = current.value
  if (!request) return true
  return request.status !== 'requested' && request.status !== 'failed'
})

watch(
  () => current.value && key_of(current.value),
  (key) => {
    if (key) selected_key.value = key
  }
)

function tick(): void {
  now.value = Date.now()
  for (const request of queue.value) {
    if (request.status === 'requested' || request.status === 'failed') {
      if (remaining(request) <= 0) {
        // 本地展示过期；服务端 Python 超时会按 deny 收口，不需要再发 HTTP。
        task_store.expireToolPermission(request.request_id, request.task_id)
      }
    }
  }
}

function start_timer(): void {
  stop_timer()
  timer = window.setInterval(tick, 1000)
}

function stop_timer(): void {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

async function decide(decision: ToolPermissionDecision): Promise<void> {
  const request = current.value
  if (!request || is_submitting.value) return
  // 只有 requested / failed 可再次提交；submitting 与 terminal 一律忽略。
  if (request.status !== 'requested' && request.status !== 'failed') return
  // 不在组件里吞错：store 会把失败原因写回对应请求，其它请求继续排队。
  await task_store.respondToolPermission(request.request_id, decision, request.task_id)
}

async function retry_current(): Promise<void> {
  const request = current.value
  if (!request) return
  await task_store.retryToolPermission(request.request_id, request.task_id)
}

function select_request(request: ToolPermissionRequest): void {
  selected_key.value = key_of(request)
}

function on_keydown(event: KeyboardEvent): void {
  if (!current.value) return
  if (event.key === 'Escape') {
    event.preventDefault()
    void decide('deny')
  }
}

onMounted(() => {
  window.addEventListener('keydown', on_keydown)
  start_timer()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', on_keydown)
  stop_timer()
})
</script>

<template>
  <Teleport to="body">
    <Transition name="tp-fade">
      <div v-if="current" class="tp-mask" role="dialog" aria-modal="true" aria-label="操作许可">
        <section class="tp" data-v2a1-dialog>
          <header class="tp__head">
            <div>
              <p class="tp__eyebrow mono">操作许可 · 任务 № {{ current.task_id }}</p>
              <h3 class="tp__title">Agent 请求在本机执行命令</h3>
            </div>
            <span class="tp__tool mono">{{ tool_label }}</span>
          </header>

          <!-- V2-A1：并发审批队列（活动请求可切换；过期项只读计数，不提供重试） -->
          <div
            v-if="queue_count > 1 || expired_count > 0"
            class="tp__queue"
            data-v2a1-queue
          >
            <div class="tp__queue-head">
              <span data-v2a1-queue-count>
                还有 {{ queue_count > 0 ? queue_count - 1 : 0 }} 个待审批
              </span>
              <span v-if="expired_count > 0" class="tp__queue-expired" data-v2a1-expired-count>
                已过期 {{ expired_count }} 个
              </span>
            </div>
            <div v-if="queue_count > 1" class="tp__queue-list">
              <button
                v-for="item in queue"
                :key="key_of(item)"
                type="button"
                class="tp__queue-item"
                :class="{
                  'is-active': !!current && key_of(item) === key_of(current),
                  'is-submitting': item.status === 'submitting'
                }"
                :data-request-id="item.request_id"
                @click="select_request(item)"
              >
                <span class="tp__queue-tool mono">{{ item.tool }}</span>
                <span class="tp__queue-status" :class="`is-${item.status}`">
                  {{ label_of(item.status) }}
                </span>
              </button>
            </div>
            <div v-if="expired_count > 0" class="tp__queue-list tp__queue-list--expired">
              <span
                v-for="item in expired_requests"
                :key="key_of(item)"
                class="tp__queue-item is-expired"
                :title="item.error || '已超时'"
              >
                <span class="tp__queue-tool mono">{{ item.tool }}</span>
                <span class="tp__queue-status is-expired">已过期</span>
              </span>
            </div>
          </div>

          <div class="tp__body">
            <pre class="tp__cmd mono">{{ command_text }}</pre>

            <dl class="tp__meta">
              <div>
                <dt class="mono">工作区</dt>
                <dd class="mono" :title="current.workspace_path">{{ current.workspace_path || '—' }}</dd>
              </div>
              <div>
                <dt>风险等级</dt>
                <dd class="mono" :class="{ 'is-risk': !!current.risk }">{{ risk_label }}</dd>
              </div>
              <div>
                <dt>剩余</dt>
                <dd class="mono" :class="{ 'is-urgent': remaining(current) <= 15 }">
                  {{ remaining(current) }}s
                </dd>
              </div>
            </dl>

            <!-- V2-A1：当前请求自己的状态（requested/submitting/failed/expired） -->
            <p class="tp__state">
              <span class="tp__status" :class="`is-${current.status}`" data-v2a1-status>
                {{ label_of(current.status) }}
              </span>
              <span v-if="is_submitting" class="tp__state-hint">正在提交，请勿重复点击…</span>
            </p>

            <p v-if="current.reason" class="tp__hint tp__hint--reason">
              服务端说明：{{ current.reason }}
            </p>

            <!-- 失败保留原请求 + 原因 + 重试（不吞错） -->
            <p v-if="current.status === 'failed'" class="tp__hint tp__hint--error" data-v2a1-error>
              提交失败：{{ current.error || '未知错误' }}
              <button type="button" class="tp__retry" data-v2a1-retry @click="retry_current()">
                重试
              </button>
            </p>

            <p v-if="current.status === 'expired'" class="tp__hint tp__hint--error" data-v2a1-expired>
              审批已过期（{{ current.error || '已超时' }}），该命令不会执行。
            </p>

            <p class="tp__hint">
              拒绝后该命令不会执行，Agent 会收到"已拒绝"并继续往下走。
              超时（{{ current.expires_in }}s）同样按拒绝处理。
            </p>
          </div>

          <footer class="tp__foot">
            <button
              v-ripple
              type="button"
              class="tp__btn tp__btn--deny"
              :disabled="actions_disabled"
              @click="decide('deny')"
            >
              拒绝
            </button>
            <button
              v-ripple
              type="button"
              class="tp__btn"
              :disabled="actions_disabled"
              @click="decide('allow_task')"
            >
              本任务内允许
            </button>
            <button
              v-ripple
              type="button"
              class="tp__btn tp__btn--primary"
              :disabled="actions_disabled"
              @click="decide('allow_once')"
            >
              允许一次
            </button>
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.tp-mask {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--sp-4);
  background: color-mix(in srgb, #000 42%, transparent);
  backdrop-filter: blur(3px);
}

.tp {
  width: min(560px, 94vw);
  max-height: 88vh;
  display: flex;
  flex-direction: column;
  border-radius: var(--radius-lg, 12px);
  background: var(--surface-elevated, #303030);
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  box-shadow: var(--shadow-lg, 0 12px 32px rgba(0, 0, 0, 0.4));
  overflow: hidden;
}

.tp__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-4) var(--sp-5) var(--sp-3);
  border-bottom: 1px solid var(--border);
}
.tp__eyebrow {
  margin: 0 0 4px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.tp__title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--text, #ececec);
}
.tp__tool {
  flex: none;
  padding: 2px 8px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid color-mix(in srgb, var(--st-waiting, #e3a72f) 42%, transparent);
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  color: var(--st-waiting, #e3a72f);
}

.tp__body {
  padding: var(--sp-4) var(--sp-5);
  overflow-y: auto;
}

/* V2-A1：并发审批队列（活动请求可切换；过期项只读计数） */
.tp__queue {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: var(--sp-3) var(--sp-5);
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
}
.tp__queue-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.tp__queue-expired {
  color: var(--st-error, #ff5a47);
}
.tp__queue-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.tp__queue-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid var(--border);
  background: var(--surface);
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
  cursor: pointer;
}
.tp__queue-item:hover {
  border-color: var(--border-accent);
  color: var(--text);
}
.tp__queue-item.is-active {
  border-color: var(--accent);
  color: var(--text);
}
.tp__queue-item.is-expired,
.tp__queue-item.is-expired:hover {
  cursor: default;
  color: var(--text-3, #9b9b9b);
  border-color: var(--border);
}
.tp__queue-status {
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--surface-3);
  color: var(--text-2, #b4b4b4);
  font-size: 11px;
}
.tp__queue-status.is-submitting {
  color: var(--st-waiting, #e3a72f);
}
.tp__queue-status.is-failed,
.tp__queue-status.is-expired {
  color: var(--st-error, #ff5a47);
}

/* V2-A1：当前请求状态与失败重试 */
.tp__state {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 10px 0 0;
  font-size: 12px;
}
.tp__status {
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid var(--border-strong);
  color: var(--text-2, #b4b4b4);
}
.tp__status.is-submitting {
  color: var(--st-waiting, #e3a72f);
  border-color: color-mix(in srgb, var(--st-waiting, #e3a72f) 42%, transparent);
}
.tp__status.is-failed,
.tp__status.is-expired {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}
.tp__state-hint {
  color: var(--text-3, #9b9b9b);
}
.tp__hint--error {
  color: var(--st-error, #ff5a47);
}
.tp__retry {
  margin-left: 8px;
  padding: 2px 10px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid color-mix(in srgb, var(--st-error, #ff5a47) 45%, transparent);
  background: transparent;
  color: var(--st-error, #ff5a47);
  font-size: 12px;
  cursor: pointer;
}
.tp__retry:hover {
  background: var(--st-error-tint);
}
.tp__btn:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.tp__btn--primary:disabled {
  background: var(--accent);
}

.tp__cmd {
  margin: 0;
  padding: var(--sp-3);
  border-radius: var(--radius-md);
  background: var(--surface-2);
  font-size: var(--fs-xs);
  line-height: 1.65;
  color: var(--text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 220px;
  overflow-y: auto;
}

.tp__meta {
  display: grid;
  grid-template-columns: 1fr 1fr auto;
  gap: var(--sp-3);
  margin: var(--sp-3) 0 0;
}
.tp__meta div {
  min-width: 0;
}
.tp__meta dt {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.tp__meta dd {
  margin: 2px 0 0;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tp__meta dd.is-urgent {
  color: var(--st-error, #ff5a47);
}
.tp__meta dd.is-risk {
  color: var(--st-waiting, #e3a72f);
}

.tp__hint {
  margin: 12px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}
.tp__hint--reason {
  color: var(--text-2, #b4b4b4);
}

.tp__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: var(--sp-2);
  padding: var(--sp-3) var(--sp-5);
  border-top: 1px solid var(--border);
  background: var(--surface-2);
}
.tp__btn {
  padding: 6px 14px;
  border-radius: var(--radius-sm);
  border: 1px solid var(--border-strong);
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  color: var(--text-2);
  background: var(--surface);
  transition:
    color var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out),
    background var(--dur-fast) var(--ease-out);
}
.tp__btn:hover {
  color: var(--text);
  border-color: var(--border-accent);
}
.tp__btn--deny {
  color: var(--st-error);
  border-color: color-mix(in srgb, var(--st-error) 38%, transparent);
}
.tp__btn--deny:hover {
  color: var(--st-error);
  background: var(--st-error-tint);
  border-color: color-mix(in srgb, var(--st-error) 58%, transparent);
}
.tp__btn--primary {
  color: var(--accent-contrast);
  background: var(--accent);
  border-color: transparent;
}
.tp__btn--primary:hover {
  background: var(--accent-hover);
  border-color: transparent;
}

.tp-fade-enter-active,
.tp-fade-leave-active {
  transition: opacity var(--dur-fast) var(--ease-out);
}
.tp-fade-enter-from,
.tp-fade-leave-to {
  opacity: 0;
}

@media (prefers-reduced-motion: reduce) {
  .tp-fade-enter-active,
  .tp-fade-leave-active {
    transition: none;
  }
}
</style>
