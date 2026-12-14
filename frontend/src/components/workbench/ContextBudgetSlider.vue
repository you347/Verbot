<script setup lang="ts">
/**
 * 会话页聊天框下的最大上下文滑杆。
 *
 * 值属于当前 Agent（agent_configs.max_context_tokens），只影响下一轮任务；
 * 拖动时先更新本地值，父级防抖持久化，失败由父级回滚并提示。
 */
import { computed } from 'vue'
import ContextRangeSliderHost from './ContextRangeSliderHost.vue'

import {
  CONTEXT_MIN_TOKENS,
  context_slider_value,
  context_step,
  context_value_label,
  normalize_context_max
} from '@/utils/contextBudget'

const props = withDefaults(
  defineProps<{
    modelValue: number | null
    /** 当前模型最大上下文窗口（滑杆上限）；缺省 128K */
    maxTokens?: number
    disabled?: boolean
    saving?: boolean
  }>(),
  {
    maxTokens: 128_000,
    disabled: false,
    saving: false
  }
)

const emit = defineEmits<{
  'update:modelValue': [value: number | null]
  change: [value: number | null]
  reset: []
}>()

const slider_max = computed(() => normalize_context_max(props.maxTokens))
const slider_step = computed(() => context_step(props.maxTokens))
const slider_value = computed(() => context_slider_value(props.modelValue, props.maxTokens))
const value_label = computed(() => context_value_label(props.modelValue, props.maxTokens))
/** 视觉只留读数，括号说明进 title，避免输入条下方堆字 */
const short_value_label = computed(() => value_label.value.replace('（模型上限）', ''))
const control_title = computed(() =>
  props.disabled
    ? '先选择 Agent，再设置上下文窗口'
    : `最大上下文 ${value_label.value}，下一轮任务生效`
)
const is_default = computed(() => props.modelValue == null || props.modelValue <= 0)

function on_slider_change(value: number): void {
  emit('update:modelValue', value)
  emit('change', value)
}

function on_reset(): void {
  emit('update:modelValue', null)
  emit('change', null)
  emit('reset')
}
</script>

<template>
  <div class="ctx-budget" :class="{ 'is-disabled': disabled }" data-context-budget>
    <span class="ctx-budget__label">上下文</span>
    <div class="ctx-budget__slider" :title="control_title">
      <ContextRangeSliderHost
        :model-value="slider_value"
        :min="CONTEXT_MIN_TOKENS"
        :max="slider_max"
        :step="slider_step"
        :disabled="disabled"
        :aria-label="`最大上下文：${value_label}`"
        :format="(value: number) => context_value_label(value, maxTokens)"
        @change="on_slider_change"
      />
    </div>
    <span class="ctx-budget__value" :class="{ 'is-default': is_default }">{{ short_value_label }}</span>
    <button
      v-if="!is_default"
      type="button"
      class="ctx-budget__reset"
      :disabled="disabled || saving"
      @click="on_reset"
    >
      跟随模型上限
    </button>
    <span v-if="saving" class="ctx-budget__state">保存中…</span>
  </div>
</template>

<style scoped>
.ctx-budget {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 4px 0;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  user-select: none;
}

.ctx-budget.is-disabled {
  opacity: 0.6;
}

.ctx-budget__label {
  flex: none;
  font-weight: 500;
  color: var(--text-2, #b4b4b4);
}

.ctx-budget__slider {
  width: 168px;
  max-width: 42vw;
  flex: none;
}

.ctx-budget__value {
  min-width: 36px;
  font-variant-numeric: tabular-nums;
  font-weight: 600;
  color: var(--text, #ececec);
}

.ctx-budget__value.is-default {
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}

.ctx-budget__reset {
  flex: none;
  padding: 0;
  border: none;
  background: transparent;
  color: var(--accent, #ececec);
  font-size: 11px;
  cursor: pointer;
}

.ctx-budget__reset:hover:not(:disabled) {
  text-decoration: underline;
}

.ctx-budget__reset:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.ctx-budget__state {
  flex: none;
  color: var(--text-3, #8f8f8f);
}
</style>
