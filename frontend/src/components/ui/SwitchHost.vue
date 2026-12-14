<script setup lang="ts">
/**
 * 全局开关的 Vue 薄壳：v-model 布尔值，行为与 el-switch 等价。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    modelValue?: boolean
    disabled?: boolean
    label?: string
    ariaLabel?: string
  }>(),
  { modelValue: false, disabled: false, label: '', ariaLabel: '' }
)

const emit = defineEmits<{ 'update:modelValue': [value: boolean] }>()

const load_switch = () => import('@/react/beui-host/adapters/SwitchField')

const island_props = computed(() => ({
  checked: props.modelValue,
  disabled: props.disabled,
  label: props.label || undefined,
  aria_label: props.ariaLabel || props.label || undefined,
  on_checked_change: (next: boolean) => emit('update:modelValue', next)
}))
</script>

<template>
  <ReactIsland :module="load_switch" :component-props="island_props" />
</template>
