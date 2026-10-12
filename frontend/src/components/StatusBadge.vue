<script setup lang="ts">
/**
 * 本文件用途：Agent 状态徽章（智能体管理页专用展示元件）。
 * 依据契约：contracts/ws/events.md 5.1 / contracts/openapi/java-api.yaml AgentListItem.status
 * 主要责任：把后端状态枚举渲染为带色圆点徽章，复用 theme.css 的 .badge / .is-* 令牌类。
 * 说明：状态色来自 --st-* 令牌，组件内不硬编码任何色值。
 */

withDefaults(
  defineProps<{
    /** 后端状态枚举（idle / running / waiting_input / done / error 等） */
    status?: string
    /** 覆盖默认标签文案；缺省使用状态原文 */
    label?: string
  }>(),
  {
    status: 'idle',
    label: ''
  }
)

/** 状态原文映射（与后端枚举一致，直接透出便于对照契约） */
const LABELS: Record<string, string> = {
  idle: 'idle',
  running: 'running',
  planning: 'planning',
  executing: 'executing',
  waiting_input: 'waiting_input',
  done: 'done',
  error: 'error',
  retrying: 'retrying'
}
</script>

<template>
  <span class="badge" :class="`is-${status}`">
    <i class="dot" />{{ label || LABELS[status] || status }}
  </span>
</template>