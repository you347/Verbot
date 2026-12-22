<script setup lang="ts">
/**
 * 本文件用途：P1-B 文件变更审查列表。
 *
 * 每行：变更标记 + 路径 + 写入状态（已写入磁盘 / 已尝试但失败 / 无法确认）+ 增删行数 +
 * 查看差异 / 打开文件 / 打开所在目录 / 来源工具调用。
 * 只读展示，不提供一键回滚 / Git 提交 / 批量接受；无真实差异或来源时禁用并说明原因。
 */
import type { DiffLine } from '@/react/chat/types'
import { parse_unified_diff_text } from '@/react/chat/types'
import type { FileChangeReviewView, FileReviewRow } from './fileChangeReview'

const props = defineProps<{
  review: FileChangeReviewView
}>()

const emit = defineEmits<{
  'open-diff': [path: string, language: string, lines: DiffLine[]]
  'open-file': [path: string]
  'open-directory': [path: string]
  'view-source': [step_order: number | null]
}>()

function diff_disabled_reason(row: FileReviewRow): string {
  if (row.can_diff) return '在右侧打开该文件的差异'
  const base = row.binary
    ? '二进制文件不提供文本差异'
    : row.write_state === 'written'
      ? '该文件没有可读取的差异内容'
      : '仅记录触碰，没有内容差异'
  return row.note ? `${base}（${row.note}）` : base
}

function open_diff(row: FileReviewRow): void {
  if (!row.can_diff || !row.diff_text) return
  const lines = parse_unified_diff_text(row.diff_text)
  if (!lines.length) return
  emit('open-diff', row.path, 'diff', lines)
}
</script>

<template>
  <div class="fcrev" data-file-change-review>
    <div class="fcrev__head">
      <span class="fcrev__title">文件变更 · {{ props.review.total }} 个文件</span>
    </div>
    <p v-if="props.review.source_note" class="fcrev__note" role="status">
      {{ props.review.source_note }}
    </p>
    <ul v-if="props.review.rows.length" class="fcrev__list">
      <li
        v-for="row in props.review.rows"
        :key="row.key"
        class="fcrev__row"
        :class="`is-${row.write_state}`"
        data-change-row
        :data-change-path="row.path"
        :data-write-state="row.write_state"
        :title="row.note || row.path"
      >
        <span class="fcrev__badge" :class="`is-${row.change_type}`" aria-hidden="true">
          {{ row.badge }}
        </span>
        <span class="fcrev__main">
          <span class="fcrev__path" :title="row.path">{{ row.path }}</span>
          <span class="fcrev__meta">
            <span class="fcrev__state" data-write-state-label>{{ row.write_state_label }}</span>
            <span v-if="row.source_label" class="fcrev__source">{{ row.source_label }}</span>
          </span>
        </span>
        <span class="fcrev__stats" aria-hidden="true">
          <span v-if="row.additions_label" class="fcrev__add">{{ row.additions_label }}</span>
          <span v-if="row.deletions_label" class="fcrev__del">{{ row.deletions_label }}</span>
        </span>
        <span class="fcrev__actions">
          <button
            type="button"
            class="fcrev__act"
            data-change-action="diff"
            :disabled="!row.can_diff"
            :title="diff_disabled_reason(row)"
            @click="open_diff(row)"
          >
            查看差异
          </button>
          <button
            type="button"
            class="fcrev__act"
            data-change-action="file"
            :disabled="!row.can_open_file"
            :title="row.can_open_file ? '在右侧打开该文件' : '没有可打开的文件路径'"
            @click="emit('open-file', row.path)"
          >
            打开文件
          </button>
          <button
            type="button"
            class="fcrev__act"
            data-change-action="directory"
            :disabled="!row.can_open_dir"
            :title="row.can_open_dir ? '打开该文件所在目录' : '没有可打开的目录'"
            @click="emit('open-directory', row.path)"
          >
            打开目录
          </button>
          <button
            type="button"
            class="fcrev__act"
            data-change-action="source"
            :disabled="!row.can_view_source"
            :title="row.can_view_source ? `查看来源工具调用（${row.source_label}）` : '没有关联的工具调用记录'"
            @click="emit('view-source', row.source_step_order)"
          >
            来源
          </button>
        </span>
      </li>
    </ul>
    <p v-else class="fcrev__empty">没有可展示的文件变更</p>
  </div>
</template>

<style scoped>
.fcrev {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.fcrev__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.fcrev__title {
  font-size: 13px;
  font-weight: var(--fw-medium, 500);
  line-height: 20px;
  color: var(--text);
}
.fcrev__note {
  margin: 0;
  font-size: 12px;
  line-height: 18px;
  color: var(--st-waiting);
}
.fcrev__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 320px;
  overflow-y: auto;
}
.fcrev__row {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 6px 8px;
  padding: 6px 8px;
  border-radius: var(--radius-sm, 6px);
  transition: background 120ms var(--ease-out);
}
.fcrev__row:hover {
  background: var(--surface-hover);
}
.fcrev__badge {
  flex: none;
  width: 18px;
  height: 18px;
  margin-top: 1px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-xs, 4px);
  background: var(--surface-2);
  font-family: var(--font-mono);
  font-size: 11px;
  font-weight: 600;
  line-height: 1;
  color: var(--text-2);
}
.fcrev__badge.is-modified {
  color: var(--st-running);
  background: var(--st-running-tint);
}
.fcrev__badge.is-added {
  color: var(--st-done);
  background: var(--st-done-tint);
}
.fcrev__badge.is-deleted {
  color: var(--st-error);
  background: var(--st-error-tint);
}
.fcrev__main {
  flex: 1;
  min-width: 140px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.fcrev__path {
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 18px;
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.fcrev__meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 8px;
  font-size: 11px;
  line-height: 16px;
  color: var(--text-3);
}
.fcrev__state {
  flex: none;
  padding: 0 5px;
  border-radius: var(--radius-xs, 4px);
  background: var(--surface-2);
  color: var(--text-2);
}
.fcrev__row.is-written .fcrev__state {
  color: var(--st-done);
  background: var(--st-done-tint);
}
.fcrev__row.is-failed .fcrev__state {
  color: var(--st-error);
  background: var(--st-error-tint);
}
.fcrev__row.is-unconfirmed .fcrev__state {
  color: var(--st-waiting);
  background: var(--st-waiting-tint);
}
.fcrev__source {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  max-width: 220px;
}
.fcrev__stats {
  flex: none;
  display: inline-flex;
  gap: 6px;
  font-family: var(--font-mono);
  font-size: 11px;
  line-height: 18px;
  font-variant-numeric: tabular-nums;
  margin-top: 1px;
}
.fcrev__add {
  color: var(--st-done);
}
.fcrev__del {
  color: var(--st-error);
}
.fcrev__actions {
  flex: none;
  display: inline-flex;
  flex-wrap: wrap;
  gap: 2px;
  align-self: center;
}
.fcrev__act {
  height: 24px;
  padding: 0 6px;
  border: 0;
  border-radius: var(--radius-xs, 4px);
  background: transparent;
  color: var(--text-3);
  font: inherit;
  font-size: 11px;
  line-height: 1;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.fcrev__act:hover:not(:disabled) {
  background: var(--surface-2);
  color: var(--text);
}
.fcrev__act:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}
.fcrev__act:disabled {
  opacity: 0.38;
  cursor: not-allowed;
}
.fcrev__empty {
  margin: 0;
  font-size: 12px;
  color: var(--text-3);
}

@media (max-width: 640px) {
  .fcrev__actions {
    width: 100%;
    padding-left: 26px;
  }
}
</style>
