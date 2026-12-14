<script setup lang="ts">
/**
 * 长按操作按钮的 Vue 薄壳：按住完成才 emit complete。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    label: string
    holdingLabel?: string
    completeLabel?: string
    holdDuration?: number
    disabled?: boolean
  }>(),
  {
    holdingLabel: '继续按住…',
    completeLabel: '已完成',
    holdDuration: 1200,
    disabled: false
  }
)
const emit = defineEmits<{ complete: [] }>()

const load_hold = () => import('@/react/beui-host/adapters/HoldAction')

const island_props = computed(() => ({
  label: props.label,
  holding_label: props.holdingLabel,
  complete_label: props.completeLabel,
  hold_duration: props.holdDuration,
  disabled: props.disabled,
  on_complete: () => emit('complete')
}))
</script>

<template>
  <ReactIsland :module="load_hold" :component-props="island_props" />
</template>
