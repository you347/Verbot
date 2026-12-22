<script setup lang="ts">
/**
 * 本文件用途：P1-A 完成摘要「产出」区 —— 只渲染真实 output 记录，点击由父级打开产出预览。
 * 数据真实性：不补假文件、不把文件变更当产出；加载失败单独展示错误，不伪装成「无产出」。
 */
import { computed } from 'vue'
import type { OutputItem } from '@/api/resource'
import type { CompletionArtifactView } from './completionSummary'

const props = withDefaults(
  defineProps<{
    artifacts?: CompletionArtifactView[]
    total?: number
    state?: 'ready' | 'error'
    error?: string
    /** 摘要里最多直接列出的产出数（其余显示「还有 N 个产出」） */
    max_visible?: number
  }>(),
  { artifacts: () => [], total: 0, state: 'ready', error: '', max_visible: 6 }
)

const emit = defineEmits<{ open: [output: OutputItem] }>()

const visible = computed(() => props.artifacts.slice(0, Math.max(1, props.max_visible)))
const hidden_count = computed(() => Math.max(0, props.total - visible.value.length))
</script>

<template>
  <div class="csum-artifacts" data-completion-artifacts>
    <ul v-if="state === 'ready' && visible.length" class="csum-artifacts__list">
      <li v-for="artifact in visible" :key="artifact.key">
        <button
          type="button"
          class="csum-artifact"
          :title="artifact.path || artifact.name"
          data-artifact-item
          @click="emit('open', artifact.item)"
        >
          <svg
            class="csum-artifact__icon"
            width="15"
            height="15"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.7"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M7 3h7l4 4v14H7z" />
            <path d="M14 3v4h4" />
          </svg>
          <span class="csum-artifact__name">{{ artifact.name }}</span>
          <span v-if="artifact.file_type" class="csum-artifact__type">{{ artifact.file_type }}</span>
          <span v-if="artifact.size_label" class="csum-artifact__size">{{ artifact.size_label }}</span>
        </button>
      </li>
      <li v-if="hidden_count > 0" class="csum-artifacts__more">还有 {{ hidden_count }} 个产出</li>
    </ul>
    <p v-else-if="state === 'error'" class="csum-empty is-error" role="status">
      产出列表加载失败：{{ error || '未知错误' }}
    </p>
    <p v-else class="csum-empty">本次任务没有产出文件</p>
  </div>
</template>

<style scoped>
.csum-artifacts {
  min-width: 0;
}
.csum-artifacts__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.csum-artifact {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 32px;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  color: var(--text);
  font: inherit;
  font-size: 13px;
  line-height: 20px;
  text-align: left;
  cursor: pointer;
  transition: background 120ms var(--ease-out), color 120ms var(--ease-out);
}
.csum-artifact:hover {
  background: var(--surface-hover);
}
.csum-artifact:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}
.csum-artifact__icon {
  flex: none;
  color: var(--text-3);
}
.csum-artifact__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.csum-artifact__type,
.csum-artifact__size {
  flex: none;
  font-size: 11px;
  line-height: 18px;
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
}
.csum-artifacts__more {
  padding: 4px 8px;
  font-size: 12px;
  color: var(--text-3);
}
.csum-empty {
  margin: 0;
  padding: 4px 2px;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-3);
}
.csum-empty.is-error {
  color: var(--st-error);
}
</style>
