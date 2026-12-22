<script setup lang="ts">
/**
 * 本文件用途：P1-A 完成摘要「后续操作」行。
 * 查看差异 / 查看执行过程在没有真实证据时禁用并说明原因，避免死按钮或假入口。
 */
withDefaults(
  defineProps<{
    can_view_changes?: boolean
    can_view_process?: boolean
  }>(),
  { can_view_changes: false, can_view_process: false }
)

const emit = defineEmits<{
  'open-files': []
  'open-changes': []
  'continue-optimize': []
  'view-process': []
}>()
</script>

<template>
  <div class="csum-actions" data-completion-actions>
    <button
      type="button"
      class="csum-action"
      data-next-action="files"
      title="在右侧文件面板查看工作区文件"
      @click="emit('open-files')"
    >
      查看文件
    </button>
    <button
      type="button"
      class="csum-action"
      data-next-action="changes"
      :disabled="!can_view_changes"
      :title="can_view_changes ? '在右侧查看本次任务的文件变更' : '本次任务没有可查看的文件变更证据'"
      @click="emit('open-changes')"
    >
      查看差异
    </button>
    <button
      type="button"
      class="csum-action"
      data-next-action="continue"
      title="把后续指令填入输入框（不会自动发送）"
      @click="emit('continue-optimize')"
    >
      继续优化
    </button>
    <button
      type="button"
      class="csum-action"
      data-next-action="process"
      :disabled="!can_view_process"
      :title="can_view_process ? '回到本次任务的执行过程' : '本次任务没有可查看的执行步骤'"
      @click="emit('view-process')"
    >
      查看执行过程
    </button>
  </div>
</template>

<style scoped>
.csum-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.csum-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  line-height: 18px;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    border-color 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.csum-action:hover:not(:disabled) {
  background: var(--surface-hover);
  border-color: var(--border-strong);
  color: var(--text);
}
.csum-action:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}
.csum-action:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
</style>
