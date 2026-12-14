<script setup lang="ts">
/**
 * 思考强度滑杆的 Vue 薄壳：只回传档位下标。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    labels: string[]
    value: number
    disabled?: boolean
  }>(),
  { disabled: false }
)
const emit = defineEmits<{ change: [value: number] }>()

const load_slider = () => import('@/react/beui-host/adapters/LevelRangeSlider')

const island_props = computed(() => ({
  labels: props.labels,
  value: props.value,
  disabled: props.disabled,
  on_change: (value: number) => emit('change', value)
}))
</script>

<template>
  <ReactIsland :module="load_slider" :component-props="island_props" />
</template>
