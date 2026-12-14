<script setup lang="ts">
/**
 * 登录 / 注册提交按钮的 Vue 薄壳：只传状态与文案，动效在 React 侧。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    label: string
    state?: 'idle' | 'loading' | 'success' | 'error'
    loading_text?: string
    success_text?: string
    error_text?: string
    disabled?: boolean
  }>(),
  {
    state: 'idle',
    loading_text: '处理中…',
    success_text: '完成',
    error_text: '请重试',
    disabled: false
  }
)

const load_submit = () => import('@/react/beui-host/adapters/AuthSubmit')

const island_props = computed(() => ({
  label: props.label,
  state: props.state,
  loading_text: props.loading_text,
  success_text: props.success_text,
  error_text: props.error_text,
  disabled: props.disabled
}))
</script>

<template>
  <ReactIsland :module="load_submit" :component-props="island_props" />
</template>
