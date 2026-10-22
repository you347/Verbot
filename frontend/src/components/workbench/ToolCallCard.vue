<script setup lang="ts">
/**
 * 本文件用途：工作台工具调用卡（中栏会话流内）—— 工具名 + 目标 + 沙箱说明 + 进度。
 * 依据契约：
 *   - contracts/ws/events.md 5.2（task_progress：step_description / tool_used / progress）
 *   - contracts/openapi/java-api.yaml（TaskStep：tool_used / description / duration_ms）
 * 参考实现：fronted_example/src/components/ToolCallCard.vue（布局与视觉权威）
 * 真实性约束：
 *   - 工具名（tool）、目标（step 描述）、耗时（duration_ms）、进度（progress）均来自真实数据；
 *   - 沙箱说明为「系统策略描述」（SandboxGuard 路径白名单校验，见 ai-python/app/safety/sandbox_guard.py），
 *     不代表单次调用的具体结果，避免伪造运行结果。
 */
import StatusBadge from '@/components/StatusBadge.vue'

withDefaults(
  defineProps<{
    /** 工具名（真实：TaskStep.tool_used） */
    tool: string
    /** 目标/步骤描述（真实：TaskStep.description） */
    target?: string
    /** 步骤状态（真实：TaskStep.status） */
    status?: string
    /** 耗时毫秒（真实：TaskStep.duration_ms）；null 表示未知 */
    duration_ms?: number | null
    /** 实时进度 0-100（真实：WS task_progress.progress，仅当前步骤） */
    progress?: number | null
  }>(),
  {
    target: '',
    status: 'executing',
    duration_ms: null,
    progress: null
  }
)

/** 沙箱策略说明（系统固定策略，非单次调用结果） */
const SANDBOX_NOTE = '沙箱说明：SandboxGuard 路径白名单校验 · 工作区内读写'
</script>

<template>
  <div class="tool card">
    <div class="tool__head">
      <span class="tool__name mono">⌁ {{ tool }}</span>
      <span class="tool__target">{{ target || '—' }}</span>
      <span class="tool__right">
        <StatusBadge :status="status" />
        <span v-if="duration_ms != null" class="tool__elapsed mono">
          {{ Math.round(duration_ms / 1000) }}s
        </span>
      </span>
    </div>
    <div class="tool__body">
      <div class="tool__line mono">{{ SANDBOX_NOTE }}</div>
      <div v-if="progress != null" class="tool__bar">
        <i :style="{ width: `${Math.min(100, Math.max(0, Math.round(progress)))}%` }" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.tool {
  overflow: hidden;
}
.tool__head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--border);
}
.tool__name {
  color: var(--accent-text);
  font-size: var(--fs-xs);
  flex-shrink: 0;
}
.tool__target {
  flex: 1;
  font-size: var(--fs-sm);
  color: var(--text-2);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.tool__right {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-shrink: 0;
}
.tool__elapsed {
  font-size: var(--fs-xs);
  color: var(--text-3);
}
.tool__body {
  padding: var(--sp-3) var(--sp-3);
  font-size: var(--fs-xs);
  line-height: var(--lh-loose);
}
.tool__line {
  color: var(--text-3);
}
.tool__bar {
  height: 4px;
  border-radius: var(--radius-xs);
  background: var(--border);
  margin-top: var(--sp-2);
  overflow: hidden;
}
.tool__bar i {
  display: block;
  height: 100%;
  background: var(--accent);
  border-radius: var(--radius-xs);
}
</style>