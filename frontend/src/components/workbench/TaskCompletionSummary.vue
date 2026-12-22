<script setup lang="ts">
/**
 * 本文件用途：P1-A 任务完成摘要（会话流最后一个任务区域的结果卡）。
 *
 * 结构（路线图）：
 *   状态 + 用时 / 完成内容 / 产出 / 文件变更 / 验证结果 / 后续操作
 * 数据全部来自纯派生模型 completionSummary.ts（真实 TaskDetail / outputs / change evidence /
 * verification / command steps）；本组件只负责展示与上抛动作，不取数、不造数。
 */
import type { OutputItem } from '@/api/resource'
import type { DiffLine } from '@/react/chat/types'
import type { TaskCompletionSummaryView } from './completionSummary'
import CompletionArtifactList from './CompletionArtifactList.vue'
import CompletionVerificationList from './CompletionVerificationList.vue'
import CompletionNextActions from './CompletionNextActions.vue'
import FileChangeReview from './FileChangeReview.vue'

const props = defineProps<{
  summary: TaskCompletionSummaryView
}>()

const emit = defineEmits<{
  'open-output': [output: OutputItem]
  'open-files': []
  'open-changes': []
  'continue-optimize': []
  'view-process': []
  'open-diff': [path: string, language: string, lines: DiffLine[]]
  'open-file': [path: string]
  'open-directory': [path: string]
  'view-source': [step_order: number | null]
}>()

function on_open_output(output: OutputItem): void {
  emit('open-output', output)
}

function on_open_diff(path: string, language: string, lines: DiffLine[]): void {
  emit('open-diff', path, language, lines)
}

function on_open_file(path: string): void {
  emit('open-file', path)
}

function on_open_directory(path: string): void {
  emit('open-directory', path)
}

function on_view_source(step_order: number | null): void {
  emit('view-source', step_order)
}
</script>

<template>
  <section
    class="csum"
    :class="`is-${props.summary.outcome}`"
    data-completion-summary
    :data-outcome="props.summary.outcome"
    aria-label="任务完成摘要"
  >
    <header class="csum__head">
      <span class="csum__status-icon" aria-hidden="true">
        <svg
          v-if="props.summary.icon === 'check'"
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="m5 12 4.5 4.5L19 7" />
        </svg>
        <svg
          v-else-if="props.summary.icon === 'x'"
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.2"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="M6 6l12 12M18 6 6 18" />
        </svg>
        <svg
          v-else
          width="16"
          height="16"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2.2"
          stroke-linecap="round"
        >
          <path d="M6 12h12" />
        </svg>
      </span>
      <h2 class="csum__title">{{ props.summary.title }}</h2>
      <span v-if="props.summary.duration_label" class="csum__duration">
        用时 {{ props.summary.duration_label }}
      </span>
    </header>

    <section class="csum__section">
      <h3 class="csum__label">{{ props.summary.narrative_label }}</h3>
      <p class="csum__text" :class="{ 'is-muted': props.summary.narrative_fallback }">
        {{ props.summary.narrative }}
      </p>
    </section>

    <section class="csum__section">
      <h3 class="csum__label">产出</h3>
      <CompletionArtifactList
        :artifacts="props.summary.outputs"
        :total="props.summary.output_count"
        :state="props.summary.outputs_state"
        :error="props.summary.outputs_error"
        @open="on_open_output"
      />
    </section>

    <section class="csum__section">
      <h3 class="csum__label">文件变更</h3>
      <div class="csum__changes" :class="`is-${props.summary.changes.tone}`" data-completion-changes>
        <ul v-if="props.summary.changes.lines.length" class="csum__change-lines">
          <li
            v-for="line in props.summary.changes.lines"
            :key="line.key"
            class="csum__change-line"
            :data-change-line="line.key"
          >
            <i class="csum__change-dot" :class="`is-${line.key}`" aria-hidden="true" />
            <span>{{ line.label }}</span>
          </li>
        </ul>
        <p
          v-if="props.summary.changes.text_fallback"
          class="csum__change-note"
          :class="{
            'is-warning': props.summary.changes.tone === 'warning',
            'is-error': props.summary.changes.tone === 'error'
          }"
        >
          {{ props.summary.changes.text_fallback }}
        </p>
        <p
          v-for="note in props.summary.changes.notes"
          :key="note"
          class="csum__change-note is-warning"
        >
          {{ note }}
        </p>
        <FileChangeReview
          v-if="props.summary.file_review.rows.length"
          :review="props.summary.file_review"
          @open-diff="on_open_diff"
          @open-file="on_open_file"
          @open-directory="on_open_directory"
          @view-source="on_view_source"
        />
      </div>
    </section>

    <section class="csum__section">
      <h3 class="csum__label">验证结果</h3>
      <CompletionVerificationList :items="props.summary.verifications" />
    </section>

    <CompletionNextActions
      :can_view_changes="props.summary.can_view_changes"
      :can_view_process="props.summary.can_view_process"
      @open-files="emit('open-files')"
      @open-changes="emit('open-changes')"
      @continue-optimize="emit('continue-optimize')"
      @view-process="emit('view-process')"
    />
  </section>
</template>

<style scoped>
.csum {
  display: flex;
  flex-direction: column;
  gap: 16px;
  width: 100%;
  padding: 18px 20px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl, 16px);
  background: var(--surface);
  color: var(--text);
  box-shadow: var(--shadow-sm);
  box-sizing: border-box;
}
.csum.is-failed {
  border-color: color-mix(in srgb, var(--st-error) 26%, var(--border));
}
.csum__head {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.csum__status-icon {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--st-done-tint);
  color: var(--st-done);
}
.csum.is-failed .csum__status-icon {
  background: var(--st-error-tint);
  color: var(--st-error);
}
.csum.is-cancelled .csum__status-icon {
  background: var(--st-idle-tint);
  color: var(--st-idle);
}
.csum__title {
  margin: 0;
  font-size: 15px;
  font-weight: var(--fw-semibold, 600);
  line-height: 22px;
  color: var(--text);
}
.csum__duration {
  margin-left: 2px;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
}
.csum__section {
  display: flex;
  flex-direction: column;
  gap: 5px;
  min-width: 0;
}
.csum__label {
  margin: 0;
  font-size: 12px;
  font-weight: var(--fw-medium, 500);
  line-height: 18px;
  color: var(--text-3);
}
.csum__text {
  margin: 0;
  font-size: 14px;
  line-height: 22px;
  color: var(--text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.csum__text.is-muted {
  color: var(--text-3);
}
.csum__changes {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}
.csum__change-lines {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.csum__change-line {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-2);
}
.csum__change-dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-3);
}
.csum__change-dot.is-added {
  background: var(--st-done);
}
.csum__change-dot.is-deleted {
  background: var(--st-error);
}
.csum__change-dot.is-modified {
  background: var(--st-running);
}
.csum__change-note {
  margin: 0;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
  overflow-wrap: anywhere;
}
.csum__change-note.is-warning {
  color: var(--st-waiting);
}
.csum__change-note.is-error {
  color: var(--st-error);
}

@media (max-width: 640px) {
  .csum {
    padding: 16px 14px 12px;
    gap: 14px;
  }
}
</style>
