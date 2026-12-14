<script setup lang="ts">
/**
 * 弧形选择器的 Vue 薄壳：滚动即预览，Vue 侧防抖后才真正切换。
 * 模型 / 执行 Agent / 权限模式共用。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

export interface ModelArcOption {
  value: string
  label: string
  disabled?: boolean
}

const props = withDefaults(
  defineProps<{
    options: ModelArcOption[]
    value?: string
    aria_label?: string
    visible_count?: number
  }>(),
  { value: '', aria_label: '切换当前 Agent 的模型', visible_count: 7 }
)
const emit = defineEmits<{ change: [value: string] }>()

const load_picker = () => import('@/react/beui-host/adapters/ModelArcPicker')

const island_props = computed(() => ({
  options: props.options,
  value: props.value,
  aria_label: props.aria_label,
  visible_count: props.visible_count,
  onChange: (value: string) => emit('change', value)
}))
</script>

<template>
  <ReactIsland :module="load_picker" :component-props="island_props" />
</template>
