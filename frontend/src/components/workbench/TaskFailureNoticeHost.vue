<script setup lang="ts">
/**
 * 任务失败提示的 Vue 薄壳：把真实错误字段透传给 React 适配器
 * （beUI Alert + Collapsible），Vue 侧不重写错误文案。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
import type { WorkbenchStep } from './types'

const props = withDefaults(
  defineProps<{
    error?: string
    failed_step?: WorkbenchStep | null
    result_summary?: string | null
  }>(),
  { error: '', failed_step: null, result_summary: '' }
)

const load_notice = () => import('@/react/beui-host/adapters/TaskFailureNotice')

const island_props = computed(() => ({
  error: props.error,
  failedStep: props.failed_step
    ? {
        step_order: props.failed_step.step_order,
        tool: props.failed_step.tool_used,
        description: props.failed_step.description,
        output: props.failed_step.output_result ?? ''
      }
    : null,
  resultSummary: props.result_summary ?? ''
}))
</script>

<template>
  <ReactIsland
    v-if="error || failed_step"
    :module="load_notice"
    :component-props="island_props"
  />
</template>
