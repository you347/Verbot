<script setup lang="ts">
/**
 * 登录 / 注册提交按钮（纯 Vue）：idle → loading → success / error 四态。
 * 状态由 Vue 的提交状态驱动，文案与图标做 CSS 过渡；不挂 React 岛。
 */
import { computed } from 'vue'

type AuthSubmitState = 'idle' | 'loading' | 'success' | 'error'

const props = withDefaults(
  defineProps<{
    label: string
    state?: AuthSubmitState
    loading_text?: string
    success_text?: string
    error_text?: string
    disabled?: boolean
  }>(),
  {
    state: 'idle',
    loading_text: '处理中…',
    success_text: '完成',
    error_text: '请重试',
    disabled: false
  }
)

const is_busy = computed(() => props.state === 'loading')
const is_disabled = computed(() => props.disabled || is_busy.value)
const state_text = computed(() => {
  if (props.state === 'loading') return props.loading_text
  if (props.state === 'success') return props.success_text
  if (props.state === 'error') return props.error_text
  return props.label
})
</script>

<template>
  <button
    type="submit"
    class="auth-submit-btn"
    :class="`is-${props.state}`"
    :disabled="is_disabled"
    :aria-busy="is_busy"
  >
    <span class="auth-submit-btn__inner" aria-live="polite">
      <svg
        v-if="props.state === 'loading'"
        class="auth-submit-btn__icon is-spin"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        aria-hidden="true"
      >
        <path d="M21 12a9 9 0 1 1-6.2-8.56" />
      </svg>
      <svg
        v-else-if="props.state === 'success'"
        class="auth-submit-btn__icon"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2.2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="M5 12.5l4.5 4.5L19 7.5" />
      </svg>
      <svg
        v-else-if="props.state === 'error'"
        class="auth-submit-btn__icon"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2.2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="M6 6l12 12M18 6 6 18" />
      </svg>
      <Transition name="auth-submit-text" mode="out-in">
        <span :key="state_text" class="auth-submit-btn__label">{{ state_text }}</span>
      </Transition>
    </span>
  </button>
</template>

<style scoped>
.auth-submit-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 100%;
  height: 44px;
  padding: 0 20px;
  border-radius: var(--radius-pill);
  background: var(--accent);
  color: var(--accent-contrast);
  font-family: var(--font-ui);
  font-size: var(--fs-base);
  font-weight: var(--fw-medium);
  transition:
    background var(--dur-fast) ease,
    color var(--dur-fast) ease,
    transform var(--dur-fast) ease;
}

.auth-submit-btn:hover:not(:disabled) {
  background: var(--accent-hover);
}

.auth-submit-btn:active:not(:disabled) {
  transform: scale(0.97);
}

/* 显式禁用：不用 opacity 降对比，改用 surface-2 + text-3（双主题 ≥ 4.5:1），描边保证控件边界 ≥ 3:1 */
.auth-submit-btn:disabled {
  background: var(--surface-2);
  color: var(--text-3);
  box-shadow: inset 0 0 0 1px var(--text-4);
  cursor: not-allowed;
}

/* loading 只是忙碌态：保持主按钮配色的完整对比，用旋转图标 + aria-busy 表达 */
.auth-submit-btn.is-loading:disabled {
  background: var(--accent);
  color: var(--accent-contrast);
  box-shadow: none;
  cursor: progress;
}

.auth-submit-btn__inner {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
}

.auth-submit-btn__icon {
  flex: none;
  width: 16px;
  height: 16px;
}

.auth-submit-btn__icon.is-spin {
  animation: auth-submit-spin 0.8s linear infinite;
}

.auth-submit-btn__label {
  display: inline-block;
  white-space: nowrap;
}

.auth-submit-text-enter-active,
.auth-submit-text-leave-active {
  transition:
    opacity 160ms var(--ease-out),
    transform 160ms var(--ease-out),
    filter 160ms var(--ease-out);
}

.auth-submit-text-enter-from {
  opacity: 0;
  transform: translateY(8px);
  filter: blur(4px);
}

.auth-submit-text-leave-to {
  opacity: 0;
  transform: translateY(-8px);
  filter: blur(4px);
}

@keyframes auth-submit-spin {
  to {
    transform: rotate(360deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .auth-submit-btn__icon.is-spin {
    animation: none;
  }
}
</style>
