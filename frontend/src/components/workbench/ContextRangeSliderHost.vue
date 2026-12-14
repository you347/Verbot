<script setup lang="ts">
/**
 * 最大上下文滑杆的 Vue 薄壳：拖动即同步值，change 交给父级防抖保存。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    modelValue: number
    min: number
    max: number
    step: number
    disabled?: boolean
    ariaLabel?: string
    format?: (value: number) => string
  }>(),
  { disabled: false, ariaLabel: '最大上下文', format: undefined }
)
const emit = defineEmits<{
  'update:modelValue': [value: number]
  change: [value: number]
}>()

const load_slider = () => import('@/react/beui-host/adapters/ContextRangeSlider')

const island_props = computed(() => ({
  value: props.modelValue,
  min: props.min,
  max: props.max,
  step: props.step,
  disabled: props.disabled,
  aria_label: props.ariaLabel,
  format: props.format,
  on_change: (value: number) => {
    emit('update:modelValue', value)
    emit('change', value)
  }
}))
</script>

<template>
  <ReactIsland :module="load_slider" :component-props="island_props" />
</template>
