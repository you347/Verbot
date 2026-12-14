<script setup lang="ts">
/**
 * 滑动确认按钮的 Vue 薄壳：滑块拖过阈值才 emit complete。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{ label: string; completeLabel?: string }>(),
  { completeLabel: '已提交' }
)
const emit = defineEmits<{ complete: [] }>()

const load_slide = () => import('@/react/beui-host/adapters/SlideAction')

const island_props = computed(() => ({
  label: props.label,
  complete_label: props.completeLabel,
  on_complete: () => emit('complete')
}))
</script>

<template>
  <ReactIsland :module="load_slide" :component-props="island_props" />
</template>
