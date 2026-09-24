<script setup lang="ts">
/**
 * 本文件用途：Agent 状态指示灯（面板、卡片、列表通用）。
 * 依据契约：
 *   - contracts/ws/events.md 5.1（status 枚举：idle/running/waiting_input/error/done）
 *   - contracts/mqtt/topics.md 3.4（LED 状态对照表，颜色与语义保持一致）
 * 主要责任：按状态渲染颜色圆点，running 时带呼吸动画。
 * 说明：颜色取自 styles/variables.css 的设计令牌，组件内不硬编码色值。
 */
import { computed } from 'vue'
import type { AgentStatus } from '@/api/agent'

const props = withDefaults(
  defineProps<{
    /** Agent 状态（枚举见 events.md 5.1） */
    status?: AgentStatus | string
    /** 是否在圆点右侧显示中文状态文案 */
    show_text?: boolean
  }>(),
  {
    status: 'idle',
    show_text: false
  }
)

/** 状态 -> 颜色令牌 / 中文标签映射 */
const STATUS_META: Record<string, { color: string; label: string }> = {
  idle: { color: 'var(--verbot-status-idle)', label: '空闲' },
  running: { color: 'var(--verbot-status-running)', label: '执行中' },
  waiting_input: { color: 'var(--verbot-status-waiting-input)', label: '等待输入' },
  error: { color: 'var(--verbot-status-error)', label: '错误' },
  done: { color: 'var(--verbot-status-done)', label: '已完成' }
}

const meta = computed(
  () =>
    STATUS_META[String(props.status)] ?? {
      color: 'var(--verbot-color-text-secondary)',
      label: String(props.status)
    }
)

const isRunning = computed(() => props.status === 'running')
</script>

<template>
  <span class="status-dot" :title="meta.label">
    <span
      class="status-dot__dot"
      :class="{ 'status-dot__dot--pulse': isRunning }"
      :style="{ backgroundColor: meta.color }"
    />
    <span v-if="show_text" class="status-dot__label">{{ meta.label }}</span>
  </span>
</template>

<style scoped>
.status-dot {
  display: inline-flex;
  align-items: center;
  gap: var(--verbot-space-xs);
}

.status-dot__dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  flex: 0 0 auto;
}

.status-dot__dot--pulse {
  animation: status-dot-pulse 1.4s ease-in-out infinite;
}

.status-dot__label {
  font-size: 12px;
  color: var(--verbot-color-text-secondary);
}

@keyframes status-dot-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.45;
    transform: scale(0.8);
  }
}
</style>