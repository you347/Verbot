<script setup lang="ts">
/**
 * 本文件用途：操作许可面板（高风险工具执行前的人工确认）。
 * 依据契约：contracts/ws/events.md 5.7 tool_permission_request
 * 主要责任：把「模型想在本机执行的命令」原文摆到用户面前，让用户决定允许一次 / 本任务内允许 / 拒绝。
 *
 * 设计取舍：
 * - 只显示命令与工作区，不显示模型的自述——用户要判断的是**这条命令**能不能跑；
 * - Esc 与超时都按拒绝处理（安全默认），不提供"点击外部关闭"（避免误关等于默认允许）；
 * - 三个按钮的视觉权重不同：拒绝是描边、允许一次是主色、本任务内允许是次级，
 *   因为"一直允许"风险最高，不该是最显眼的那个。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useTaskStore } from '@/stores/task'

const task_store = useTaskStore()

const remaining = ref(0)
let timer: number | null = null

const pending = computed(() => task_store.tool_permission)

/** shell_exec 传 command、code_exec 传 code；都没有时退回整个入参 */
const command_text = computed(() => {
  const args = pending.value?.args ?? {}
  const raw = (args as Record<string, unknown>).command ?? (args as Record<string, unknown>).code
  if (typeof raw === 'string' && raw.trim()) return raw
  return JSON.stringify(args, null, 2)
})

const tool_label = computed(() => pending.value?.tool ?? '')

/**
 * 风险等级：优先展示服务端给的 `risk` 原文（不臆测）。
 * 常见取值做中文映射；未知取值原样显示并标注「服务端原文」。
 */
const risk_label = computed(() => {
  const raw = String(pending.value?.risk ?? '').trim()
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

function start_countdown(): void {
  stop_countdown()
  remaining.value = pending.value?.expires_in ?? 120
  timer = window.setInterval(() => {
    remaining.value -= 1
    if (remaining.value <= 0) {
      // 到点自动拒绝：无人值守时"不做"才是安全默认
      void decide('deny')
    }
  }, 1000)
}

function stop_countdown(): void {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

async function decide(decision: 'allow_once' | 'allow_task' | 'deny'): Promise<void> {
  stop_countdown()
  await task_store.respondToolPermission(decision).catch(() => undefined)
}

function on_keydown(event: KeyboardEvent): void {
  if (!pending.value) return
  if (event.key === 'Escape') {
    event.preventDefault()
    void decide('deny')
  }
}

watch(
  () => pending.value?.request_id,
  (id) => {
    if (id) {
      start_countdown()
    } else {
      stop_countdown()
    }
  }
)

onMounted(() => {
  window.addEventListener('keydown', on_keydown)
  if (pending.value) start_countdown()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', on_keydown)
  stop_countdown()
})
</script>

<template>
  <Teleport to="body">
    <Transition name="tp-fade">
      <div v-if="pending" class="tp-mask" role="dialog" aria-modal="true" aria-label="操作许可">
        <section class="tp">
          <header class="tp__head">
            <div>
              <p class="tp__eyebrow mono">操作许可 · 任务 № {{ pending.task_id }}</p>
              <h3 class="tp__title">Agent 请求在本机执行命令</h3>
            </div>
            <span class="tp__tool mono">{{ tool_label }}</span>
          </header>

          <div class="tp__body">
            <pre class="tp__cmd mono">{{ command_text }}</pre>

            <dl class="tp__meta">
              <div>
                <dt class="mono">工作区</dt>
                <dd class="mono" :title="pending.workspace_path">{{ pending.workspace_path || '—' }}</dd>
              </div>
              <div>
                <dt>风险等级</dt>
                <dd class="mono" :class="{ 'is-risk': !!pending.risk }">{{ risk_label }}</dd>
              </div>
              <div>
                <dt>剩余</dt>
                <dd class="mono" :class="{ 'is-urgent': remaining <= 15 }">{{ remaining }}s</dd>
              </div>
            </dl>

            <p v-if="pending.reason" class="tp__hint tp__hint--reason">
              服务端说明：{{ pending.reason }}
            </p>

            <p class="tp__hint">
              拒绝后该命令不会执行，Agent 会收到"已拒绝"并继续往下走。
              超时（{{ pending.expires_in }}s）同样按拒绝处理。
            </p>
          </div>

          <footer class="tp__foot">
            <button v-ripple type="button" class="tp__btn tp__btn--deny" @click="decide('deny')">
              拒绝
            </button>
            <button v-ripple type="button" class="tp__btn" @click="decide('allow_task')">
              本任务内允许
            </button>
            <button v-ripple type="button" class="tp__btn tp__btn--primary" @click="decide('allow_once')">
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
