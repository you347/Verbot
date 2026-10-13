<script setup lang="ts">
/**
 * 本文件用途：工作台底部输入条（Composer）—— Ctrl+Enter 发送、模式切换、工作区/附件 chips。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（TaskCreateRequest：agent_id/input_text/command_mode/workspace_path/attachments）
 *   - contracts/ws/events.md（提交后由实时事件填充会话）
 * 参考实现：fronted_example/src/views/WorkbenchView.vue 的 composer（布局与视觉权威）
 * 真实性约束：
 *   - 发送即调用真实接口（父级决定：等待输入任务走 POST /tasks/{id}/input，否则走 POST /tasks 创建任务）；
 *   - 附件上传接口当前契约未提供：附件 chip 仅展示已有真实附件，"+ 添加文件" 为不可用占位并给出说明。
 */
import { ref } from 'vue'
import type { Attachment } from '@/api/task'

defineProps<{
  /** 可选执行 Agent（真实：GET /api/v1/agents） */
  agents: { id: number; name: string }[]
  /** 当前任务已有附件（真实：TaskDetail.attachments） */
  attachments: Attachment[]
  /** 是否禁用发送 */
  disabled?: boolean
  /** 提交中 */
  submitting?: boolean
  /** 提交语义提示（由父级按场景给出） */
  hint: string
  /** 提交按钮文案 */
  submit_label?: string
}>()

const emit = defineEmits<{ submit: [text: string] }>()

/** 双向绑定：执行 Agent / 工作区 / 命令模式 */
const agent_id = defineModel<number | null>('agent_id', { default: null })
const workspace_path = defineModel<string>('workspace_path', { default: '' })
const mode = defineModel<'plan' | 'goal'>('mode', { default: 'plan' })
/** 输入文本（可被父级预填，如首页建议 chips） */
const text = defineModel<string>('text', { default: '' })

/** 附件展示名（真实路径优先，退化为附件 ID） */
function attachment_label(item: Attachment): string {
  if (item.path) {
    const parts = item.path.split(/[\\/]/)
    return parts[parts.length - 1] || item.path
  }
  return item.id != null ? `附件 #${item.id}` : item.type
}

function submit(): void {
  const value = text.value.trim()
  if (!value) return
  emit('submit', value)
  text.value = ''
}
</script>

<template>
  <div class="composer">
    <div class="composer__ctx">
      <span class="composer__ctx-label mono">上下文</span>
      <span class="chip mono">
        工作区
        <input v-model="workspace_path" class="composer__ws" placeholder="工作区路径" />
      </span>
      <span v-for="(a, i) in attachments" :key="i" class="chip mono">{{ attachment_label(a) }}</span>
      <span class="composer__add" title="附件上传接口当前契约未提供，暂不可用">+ 添加文件</span>
    </div>

    <div class="composer__box">
      <textarea
        v-model="text"
        rows="2"
        placeholder="描述任务…（Ctrl+Enter 发送）"
        @keydown.enter.ctrl.prevent="submit"
      />
      <div class="composer__bar">
        <div class="composer__modes">
          <select v-model="agent_id" class="composer__select" title="执行 Agent（真实：Agent 列表）">
            <option :value="null" disabled>选择执行 Agent</option>
            <option v-for="a in agents" :key="a.id" :value="a.id">{{ a.name }}</option>
          </select>
          <button class="mode" :class="{ on: mode === 'plan' }" @click="mode = 'plan'">
            <span class="mono">plan</span> 计划优先
          </button>
          <button class="mode" :class="{ on: mode === 'goal' }" @click="mode = 'goal'">
            <span class="mono">goal</span> 自主完成
          </button>
        </div>
        <div class="composer__acts">
          <button
            class="btn btn-primary composer__send"
            :disabled="disabled || submitting"
            @click="submit"
          >
            {{ submitting ? '提交中…' : (submit_label || '发送') }}
          </button>
        </div>
      </div>
      <div class="composer__hint">{{ hint }}</div>
    </div>
  </div>
</template>

<style scoped>
.composer {
  border-top: 1px solid var(--border);
  padding: 10px 0 14px;
  flex-shrink: 0;
}
.composer__ctx {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 11px;
  color: var(--text-3);
  margin-bottom: 8px;
}
.composer__ctx-label {
  color: var(--text-3);
}
.composer__ws {
  width: 130px;
  background: transparent;
  border: none;
  padding: 0;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--accent-text);
}
.composer__ws:focus {
  border: none;
}
.composer__add {
  color: var(--text-3);
  opacity: 0.6;
  cursor: not-allowed;
}

.composer__box {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 10px 12px;
}
.composer__box textarea {
  width: 100%;
  background: none;
  border: none;
  padding: 2px 0;
  resize: none;
}
.composer__bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 6px;
  flex-wrap: wrap;
}
.composer__modes {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.composer__select {
  padding: 5px 8px;
  font-size: 12px;
  border-radius: var(--radius-sm);
}
.mode {
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  color: var(--text-3);
  border: 1px solid transparent;
}
.mode.on {
  background: var(--accent-tint);
  color: var(--accent-text);
}
.composer__acts {
  display: flex;
  align-items: center;
  gap: 8px;
}
.composer__send {
  padding: 7px 18px;
}
.composer__send:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.composer__hint {
  margin-top: 8px;
  font-size: 11px;
  color: var(--text-3);
  line-height: 1.5;
}
</style>