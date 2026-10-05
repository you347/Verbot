<script setup lang="ts">
/**
 * 本文件用途：进度条组件（任务进度 / Agent 面板通用）。
 * 依据契约：
 *   - contracts/ws/events.md 5.2（task_progress.progress：0-100 整数）
 *   - contracts/openapi/java-api.yaml（AgentRealtimeStatus.progress：0-100）
 * 主要责任：把 0-100 的进度值安全地渲染为进度条（含越界裁剪）。
 */
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    /** 进度百分比 0-100 */
    progress?: number
    /** 是否显示右侧百分比数字 */
    show_text?: boolean
    /** 状态：error 时切换为异常色 */
    status?: string
  }>(),
  {
    progress: 0,
    show_text: true,
    status: 'running'
  }
)

/** 越界裁剪，避免后端异常值导致 UI 溢出 */
const safe_progress = computed(() => {
  const value = Number(props.progress)
  if (Number.isNaN(value)) return 0
  return Math.min(100, Math.max(0, Math.round(value)))
})

const bar_status = computed(() =>
  props.status === 'error' ? 'exception' : props.status === 'done' ? 'success' : undefined
)
</script>

<template>
  <div class="progress-bar">
    <el-progress
      :percentage="safe_progress"
      :status="bar_status"
      :show-text="show_text"
      :stroke-width="8"
    />
  </div>
</template>

<style scoped>
.progress-bar {
  width: 100%;
}
</style>