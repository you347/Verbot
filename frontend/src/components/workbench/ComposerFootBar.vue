<script setup lang="ts">
/**
 * 本文件用途：Composer 底部次级区（P3 Composer 拆分第一批）。
 * 包含「压缩上下文」按钮与脚注（快捷键 / 权限语义提示）。
 *
 * 纯展示：文案全部由 ComposerBar 按真实状态计算后传入，本组件只渲染并上抛点击。
 */
const props = defineProps<{
  /** 当前会话标识（为空表示还没进入会话，不显示压缩入口） */
  session_id: string | null
  /** 会话压缩执行中 */
  compact_busy: boolean
  /** 会话压缩禁用（如任务进行中，自动压缩接管） */
  compact_disabled: boolean
  /** 压缩禁用原因（按钮 title 与旁注） */
  compact_hint: string
  /** 脚注主句（快捷键 + 提交语义提示） */
  foot_lead: string
  /** 脚注权限提示（与实际权限语义一致） */
  permission_note: string
}>()

const emit = defineEmits<{
  /** 压缩当前会话上下文（父级调用 POST /sessions/{id}/compact） */
  'compact-context': []
}>()
</script>

<template>
  <div v-if="props.session_id" class="composer__compact">
    <button
      type="button"
      class="composer__compact-btn"
      :disabled="props.compact_disabled || props.compact_busy"
      :title="props.compact_hint || '把更早的对话压成结构化摘要，后续轮次上下文更小'"
      @click="emit('compact-context')"
    >
      {{ props.compact_busy ? '压缩中…' : '压缩上下文' }}
    </button>
    <span v-if="props.compact_hint" class="composer__compact-hint">
      {{ props.compact_hint }}
    </span>
  </div>

  <!-- 脚注：真实提示（不是装饰文案）；空态补快捷键，会话态只留当前语义 -->
  <p class="composer__foot">
    {{ props.foot_lead
    }}<span v-if="props.foot_lead" class="composer__foot-note"> · </span
    ><span class="composer__foot-note">{{ props.permission_note }}</span>
  </p>
</template>

<style scoped>
/* 会话上下文压缩：与上下文滑杆同一条信息带，弱化为次级操作 */
.composer__compact {
  display: flex;
  align-items: center;
  gap: var(--sp-2, 8px);
  margin-top: var(--sp-1, 4px);
  padding: 0 6px;
}

.composer__compact-btn {
  height: 24px;
  padding: 0 10px;
  border: 0.5px solid color-mix(in srgb, var(--border) 85%, transparent);
  border-radius: var(--radius-full, 999px);
  background: transparent;
  color: var(--text-2);
  font-size: var(--fs-xs, 12px);
  line-height: 1;
  cursor: pointer;
  transition: color 160ms var(--ease-out), background 160ms var(--ease-out);
}

.composer__compact-btn:hover:not(:disabled) {
  background: color-mix(in srgb, var(--accent) 12%, transparent);
  color: var(--text);
}

.composer__compact-btn:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.composer__compact-hint {
  color: var(--text-3, var(--text-2));
  font-size: var(--fs-xs, 12px);
}

/* 脚注：12px --text-3（v3 覆盖早期 4px/1.2 行高） */
.composer__foot {
  margin: 6px 0 0;
  padding: 0 6px;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
  text-align: center;
}
.composer__foot-note {
  color: var(--text-3, #9b9b9b);
  opacity: 0.85;
}
</style>
