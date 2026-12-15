<script setup lang="ts">
/**
 * 登录 / 注册字段（纯 Vue）：v-model + 右侧动作事件。
 * 结构对齐原 beUI Input：标签 + 44px 胶囊输入框（左图标 / 错误 / 成功勾 / 右侧动作）+ 预留错误行。
 * 纯 Vue 实现，不挂 React 岛；颜色全部取 theme.css 令牌。
 */
import { computed } from 'vue'

type AuthFieldIcon = 'user' | 'lock' | 'phone' | 'mail' | 'shield'

const props = withDefaults(
  defineProps<{
    id: string
    label: string
    modelValue?: string
    type?: 'text' | 'password' | 'tel' | 'email'
    icon?: AuthFieldIcon
    autocomplete?: string
    maxlength?: number
    inputmode?: 'text' | 'numeric' | 'tel' | 'email'
    placeholder?: string
    error?: string
    success?: boolean
    right?: 'none' | 'password' | 'send'
    revealed?: boolean
    send_label?: string
    send_seconds?: number
    send_disabled?: boolean
  }>(),
  {
    modelValue: '',
    type: 'text',
    icon: undefined,
    autocomplete: undefined,
    maxlength: undefined,
    inputmode: undefined,
    placeholder: undefined,
    error: '',
    success: false,
    right: 'none',
    revealed: false,
    send_label: '发送验证码',
    send_seconds: 0,
    send_disabled: false
  }
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  'right-click': []
}>()

const counting = computed(() => props.right === 'send' && props.send_seconds > 0)
const send_is_disabled = computed(() => props.send_disabled || counting.value)
const error_message = computed(() => (typeof props.error === 'string' ? props.error : ''))
const has_error = computed(() => Boolean(props.error))
const error_id = computed(() => `${props.id}-error`)

/** 右侧有发送按钮时，成功勾与按钮并排显示，不能把发送入口顶掉 */
const show_check_in_right = computed(() => props.success && props.right === 'none')
const show_check_with_send = computed(() => props.success && props.right === 'send')

const input_class = computed(() => ({
  'has-icon': Boolean(props.icon),
  'has-action': props.right !== 'none' || props.success,
  'has-send': props.right === 'send'
}))

function on_input(event: Event): void {
  emit('update:modelValue', (event.target as HTMLInputElement).value)
}
</script>

<template>
  <div class="auth-field" :data-auth-field="props.id">
    <label class="auth-field__label" :for="props.id">{{ props.label }}</label>

    <div
      class="auth-field__box"
      :class="{ 'is-error': has_error, 'is-success': props.success }"
      :data-state="has_error ? 'error' : props.success ? 'success' : 'idle'"
    >
      <span v-if="props.icon" class="auth-field__left" aria-hidden="true">
        <svg
          v-if="props.icon === 'user'"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <circle cx="12" cy="8" r="3.6" />
          <path d="M4.5 20c.9-3.6 3.8-5.6 7.5-5.6s6.6 2 7.5 5.6" />
        </svg>
        <svg
          v-else-if="props.icon === 'lock'"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <rect x="4.5" y="10" width="15" height="10.5" rx="2.6" />
          <path d="M8 10V7.6a4 4 0 0 1 8 0V10" />
        </svg>
        <svg
          v-else-if="props.icon === 'phone'"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <rect x="6.5" y="2.8" width="11" height="18.4" rx="2.8" />
          <path d="M10.6 18.2h2.8" />
        </svg>
        <svg
          v-else-if="props.icon === 'mail'"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <rect x="3.2" y="5.2" width="17.6" height="13.6" rx="2.8" />
          <path d="m4.4 7 7.6 5.6L19.6 7" />
        </svg>
        <svg
          v-else
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="M12 3.2 19 6v5.4c0 4.2-2.8 7.4-7 9.4-4.2-2-7-5.2-7-9.4V6l7-2.8Z" />
          <path d="m9 12.2 2.2 2.2L15.4 10" />
        </svg>
      </span>

      <input
        :id="props.id"
        class="auth-field__input"
        :class="input_class"
        :type="props.type"
        :value="props.modelValue"
        :autocomplete="props.autocomplete"
        :maxlength="props.maxlength"
        :inputmode="props.inputmode"
        :placeholder="props.placeholder"
        :aria-invalid="has_error || undefined"
        :aria-describedby="error_message ? error_id : undefined"
        @input="on_input"
      />

      <!-- 发送验证码：成功勾与按钮并排，保证有效手机号/邮箱仍能点发送 -->
      <span v-if="props.right === 'send'" class="auth-field__right">
        <svg
          v-if="show_check_with_send"
          class="auth-field__check"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.5"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M5 12.5l4.5 4.5L19 7.5" />
        </svg>
        <button
          type="button"
          class="auth-field__send"
          :disabled="send_is_disabled"
          @click="emit('right-click')"
        >
          <template v-if="counting">
            <span class="auth-field__count">{{ props.send_seconds }}</span>s
          </template>
          <template v-else>{{ props.send_label }}</template>
        </button>
      </span>

      <!-- 密码可见性切换 -->
      <span v-else-if="props.right === 'password'" class="auth-field__right">
        <button
          type="button"
          class="auth-field__eye"
          :aria-label="props.revealed ? '隐藏密码' : '显示密码'"
          :aria-pressed="props.revealed"
          @click="emit('right-click')"
        >
          <svg
            v-if="props.revealed"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M4 4.4 20 20" />
            <path
              d="M9.6 5.9A10.6 10.6 0 0 1 12 5.8c6 0 9.6 6.2 9.6 6.2a17 17 0 0 1-2.6 3.4M6.3 7.6A16.6 16.6 0 0 0 2.4 12S6 18.2 12 18.2c1.2 0 2.3-.2 3.3-.7"
            />
          </svg>
          <svg
            v-else
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M2.4 12S6 5.8 12 5.8 21.6 12 21.6 12 18 18.2 12 18.2 2.4 12 2.4 12Z" />
            <circle cx="12" cy="12" r="2.8" />
          </svg>
        </button>
      </span>

      <!-- 无右侧动作时的成功勾 -->
      <span v-else-if="show_check_in_right" class="auth-field__right auth-field__right--check">
        <svg
          class="auth-field__check"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.5"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <path d="M5 12.5l4.5 4.5L19 7.5" />
        </svg>
      </span>
    </div>

    <div class="auth-field__error-slot">
      <Transition name="auth-field-error">
        <p v-if="error_message" :id="error_id" class="auth-field__error" role="alert">
          {{ error_message }}
        </p>
      </Transition>
    </div>
  </div>
</template>

<style scoped>
.auth-field {
  display: flex;
  flex-direction: column;
}

.auth-field__label {
  display: block;
  margin-bottom: 6px;
  padding: 0 4px;
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  line-height: 16px;
  color: var(--text-2);
}

.auth-field__box {
  position: relative;
  height: 44px;
  border: 1px solid var(--text-4);
  border-radius: var(--radius-pill);
  background: var(--surface);
  overflow: hidden;
  transition:
    border-color var(--dur-mid) ease,
    box-shadow var(--dur-mid) ease;
}

.auth-field__box:hover {
  border-color: var(--text-2);
}

.auth-field__box:focus-within {
  border-color: var(--vb-cyan-strong);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--vb-cyan) 22%, transparent);
}

.auth-field__box.is-error {
  border-color: var(--st-error);
  animation: auth-field-shake 450ms ease;
}

.auth-field__box.is-error:hover,
.auth-field__box.is-error:focus-within {
  border-color: var(--st-error);
}

.auth-field__box.is-error:focus-within {
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--st-error) 22%, transparent);
}

.auth-field__left {
  position: absolute;
  left: 12px;
  top: 50%;
  display: flex;
  align-items: center;
  width: 16px;
  height: 16px;
  color: var(--text-3);
  transform: translateY(-50%);
  pointer-events: none;
}

.auth-field__left svg {
  width: 16px;
  height: 16px;
}

.auth-field__input {
  display: block;
  width: 100%;
  height: 100%;
  min-width: 0;
  margin: 0;
  padding: 0 14px;
  border: 0;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  color: var(--text);
  font-family: inherit;
  font-size: var(--fs-md);
  line-height: 24px;
  caret-color: var(--accent);
}

.auth-field__input.has-icon {
  padding-left: 40px;
}

.auth-field__input.has-action {
  padding-right: 40px;
}

.auth-field__input.has-send {
  padding-right: 112px;
}

.auth-field__input::placeholder {
  color: var(--text-3);
}

.auth-field__input:hover,
.auth-field__input:focus {
  border: 0;
  background: transparent;
  box-shadow: none;
  outline: none;
}

.auth-field__right {
  position: absolute;
  top: 0;
  right: 0;
  display: flex;
  align-items: center;
  gap: 4px;
  height: 100%;
}

.auth-field__right--check {
  padding-right: 14px;
}

.auth-field__check {
  flex: none;
  width: 18px;
  height: 18px;
  color: var(--st-running);
}

.auth-field__eye {
  display: grid;
  place-items: center;
  width: 44px;
  height: 100%;
  color: var(--text-3);
  transition: color var(--dur-fast) ease;
}

.auth-field__eye:hover {
  color: var(--text);
}

.auth-field__eye svg {
  width: 16px;
  height: 16px;
}

.auth-field__send {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  height: 32px;
  margin-right: 4px;
  padding: 0 12px;
  border-radius: var(--radius-pill);
  color: var(--text-2);
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  white-space: nowrap;
  transition:
    background var(--dur-fast) ease,
    color var(--dur-fast) ease;
}

.auth-field__send:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--text);
}

.auth-field__send:disabled {
  /* 禁用/倒计时不再用 opacity 压对比：--text-3 在双主题仍 ≥ 4.5:1 */
  background: transparent;
  color: var(--text-3);
  cursor: not-allowed;
}

.auth-field__count {
  font-variant-numeric: tabular-nums;
}

.auth-field__error-slot {
  min-height: 16px;
  margin-top: 6px;
}

.auth-field__error {
  margin: 0;
  padding: 0 4px;
  font-size: var(--fs-xs);
  line-height: 16px;
  color: var(--st-error);
}

.auth-field-error-enter-active,
.auth-field-error-leave-active {
  transition:
    opacity 200ms ease,
    transform 200ms ease,
    filter 200ms ease;
}

.auth-field-error-enter-from,
.auth-field-error-leave-to {
  opacity: 0;
  transform: translateY(-4px);
  filter: blur(4px);
}

@keyframes auth-field-shake {
  0%,
  100% {
    transform: translateX(0);
  }
  20% {
    transform: translateX(-6px);
  }
  40% {
    transform: translateX(6px);
  }
  60% {
    transform: translateX(-4px);
  }
  80% {
    transform: translateX(4px);
  }
}

@media (prefers-reduced-motion: reduce) {
  .auth-field__box.is-error {
    animation: none;
  }
}
</style>
