<script setup lang="ts">
/**
 * 提问板的 Vue 薄壳：open 双向绑定，卡片内容由 React 抽屉内嵌 ClarifyCard。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    open?: boolean
    clarify?: Record<string, unknown> | null
    /** 当前任务命令模式（Plan 只读任务在提问板显示「切回执行模式并继续」） */
    task_command_mode?: string | null
  }>(),
  { open: false, clarify: null, task_command_mode: null }
)
const emit = defineEmits<{ 'update:open': [value: boolean] }>()

const load_sheet = () => import('@/react/beui-host/adapters/ClarifySheet')

const island_props = computed(() => ({
  open: props.open,
  clarify: props.clarify,
  task_command_mode: props.task_command_mode,
  on_open_change: (next: boolean) => emit('update:open', next)
}))
</script>

<template>
  <ReactIsland :module="load_sheet" :component-props="island_props" />
</template>
