<script setup lang="ts">
/**
 * 本文件用途：命令执行块（shell_exec / code_exec 的真实命令 + 终端输出）。
 *
 * 视觉对齐「命令已执行 + 说明」标题行 + 终端代码块（`$ command` + stdout/stderr），
 * 输出超长时折叠为固定高度 + 底部渐隐 +「展开全部」。
 * 真实性约束：命令取自 TaskStep.input_params（command/source），输出取自真实
 * TaskStep.output_result；缺失时按状态如实降级，不伪造命令或输出。
 */
import { computed, ref, watch } from 'vue'
import { status_meta } from '@/utils/status'
import type { TaskStepVerification } from '@/api/task'
import { verification_view } from './verification'
import type { WorkbenchStep } from './types'

const props = withDefaults(
  defineProps<{
    tool: string
    description?: string
    status?: string
    duration_ms?: number | null
    progress?: number | null
    input_params?: Record<string, unknown> | null
    output_result?: string | null
    verification?: TaskStepVerification | null
    tags?: WorkbenchStep['tags']
  }>(),
  {
    description: '',
    status: 'executing',
    duration_ms: null,
    progress: null,
    input_params: null,
    output_result: null,
    verification: null,
    tags: null
  }
)

const meta = computed(() => status_meta(String(props.status)))
const is_failed = computed(() =>
  ['error', 'failed', 'rejected', 'denied', 'timeout'].includes(String(props.status))
)
const is_active = computed(() =>
  ['pending', 'executing', 'running'].includes(String(props.status))
)

/** 标题动词：命令 / 代码（按真实工具名区分） */
const noun = computed(() => (String(props.tool) === 'code_exec' ? '代码' : '命令'))
const action_label = computed(() => {
  if (is_failed.value) return `${noun.value}执行失败`
  if (is_active.value) return `${noun.value}执行中`
  return `${noun.value}已执行`
})
const status_label = computed(() =>
  String(props.status) === 'skipped' ? '已跳过' : meta.value.label
)

/** 说明文案：过滤后端占位描述（执行工具 shell_exec），有真实意图才展示 */
const description_text = computed(() => {
  const text = String(props.description ?? '').trim()
  if (!text) return ''
  if (text === `执行工具 ${props.tool}` || text === '执行工具 shell_exec' || text === '执行工具 code_exec') {
    return ''
  }
  return text
})

/** 真实命令：shell_exec 取 command；code_exec 取 source（无 command 时） */
const command_text = computed(() => {
  const params = props.input_params || {}
  const raw = params.command ?? params.source ?? ''
  return String(raw ?? '').trim()
})
const has_command = computed(() => command_text.value.length > 0)

/** 真实输出（stdout/stderr，后端已拼好） */
const output_text = computed(() => String(props.output_result ?? '').trim())
const has_output = computed(() => output_text.value.length > 0)

/** 折叠态：命令块默认展开（截图同款可见命令与输出） */
const card_open = ref(true)
watch(
  () => [is_failed.value, is_active.value] as const,
  ([failed, active]) => {
    if (failed || active) card_open.value = true
  },
  { immediate: true }
)

/** 输出过长时折叠 + 渐隐，底部「展开全部」 */
const output_expanded = ref(false)
const OUTPUT_LIMIT = 640
const output_long = computed(() => {
  if (!has_output.value) return false
  return output_text.value.length > OUTPUT_LIMIT || output_text.value.split('\n').length > 10
})

const duration_text = computed(() => {
  if (props.duration_ms == null || !Number.isFinite(props.duration_ms)) return ''
  const ms = Number(props.duration_ms)
  if (ms <= 0) return ''
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`
})

const progress_pct = computed(() => {
  if (props.progress == null || !Number.isFinite(props.progress)) return null
  return Math.min(100, Math.max(0, Math.round(props.progress)))
})

/** 写后校验短投影（与 ToolCallCard 同口径；缺失不渲染） */
const verify = computed(() => verification_view(props.verification))
watch(
  () => verify.value?.tone,
  (tone) => {
    if (tone === 'failed') card_open.value = true
  },
  { immediate: true }
)
</script>

<template>
  <article class="cmd" :class="{ 'is-failed': is_failed, 'is-active': is_active }">
    <button
      type="button"
      class="cmd__head"
      :aria-expanded="card_open"
      @click="card_open = !card_open"
    >
      <svg class="cmd__chevron" :class="{ 'is-open': card_open }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="m9 6 6 6-6 6" />
      </svg>
      <span class="cmd__icon" aria-hidden="true">
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round">
          <rect x="1.5" y="2.5" width="13" height="11" rx="2" />
          <path d="M4.5 6.2 6.8 8l-2.3 1.8M8.4 10h3" />
        </svg>
      </span>
      <span class="cmd__action">{{ action_label }}</span>
      <span v-if="description_text" class="cmd__desc">{{ description_text }}</span>
      <span class="cmd__meta">
        <span v-if="duration_text" class="cmd__dur">{{ duration_text }}</span>
        <span class="cmd__status">{{ status_label }}</span>
      </span>
    </button>

    <div v-show="card_open" class="cmd__body">
      <div v-if="verify" class="cmd__verify" :class="`is-${verify.tone}`" data-r11-verify>
        <span class="cmd__verify-badge">{{ verify.label }}</span>
        <span class="cmd__verify-title">写后校验</span>
        <span v-if="verify.blocks_completion === true" class="cmd__verify-block">阻断完成</span>
        <p v-if="verify.reason" class="cmd__verify-reason">{{ verify.reason }}</p>
      </div>

      <div v-if="is_active && progress_pct != null" class="cmd__bar" role="progressbar" :aria-valuenow="progress_pct" aria-valuemin="0" aria-valuemax="100">
        <i :style="{ width: `${progress_pct}%` }" />
      </div>

      <div v-if="has_command || has_output" class="cmd__term">
        <div v-if="has_command" class="cmd__line">
          <span class="cmd__prompt" aria-hidden="true">$</span>
          <code class="cmd__cmd">{{ command_text }}</code>
        </div>
        <div v-if="has_output" class="cmd__out-wrap" :class="{ 'is-clamped': !output_expanded && output_long }">
          <pre class="cmd__out" :class="{ 'is-error': is_failed }">{{ output_text }}</pre>
          <div v-if="!output_expanded && output_long" class="cmd__fade" aria-hidden="true" />
        </div>
        <p v-else-if="is_active" class="cmd__pending">命令执行中，输出会在完成后显示。</p>
        <button
          v-if="output_long"
          type="button"
          class="cmd__expand"
          :aria-expanded="output_expanded"
          @click="output_expanded = !output_expanded"
        >
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" :class="{ 'is-up': output_expanded }">
            <path d="m6 9 6 6 6-6" />
          </svg>
          <span>{{ output_expanded ? '收起' : '展开全部' }}</span>
        </button>
      </div>

      <p v-if="!has_command && !has_output && is_active" class="cmd__pending">
        命令执行中：命令与输出会在任务详情刷新后显示。
      </p>

      <div v-if="tags && tags.length" class="cmd__tags">
        <span v-for="(t, i) in tags" :key="`${t.icon}-${t.label}-${i}`" class="cmd__tag">{{ t.label }}</span>
      </div>
    </div>
  </article>
</template>

<style scoped>
.cmd {
  min-width: 0;
  border: none;
  background: transparent;
}
.cmd__head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-width: 0;
  padding: 2px 0;
  border: none;
  background: transparent;
  font: inherit;
  text-align: left;
  cursor: pointer;
  color: var(--text-2, #b4b4b4);
  transition: color 120ms ease;
}
.cmd__head:hover {
  color: var(--text, #ececec);
}
.cmd__head:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
  border-radius: var(--radius-sm, 6px);
}
.cmd__chevron {
  flex: none;
  color: var(--text-4, #7a7a7a);
  transition: transform 160ms ease;
}
.cmd__chevron.is-open {
  transform: rotate(90deg);
}
.cmd__icon {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  color: var(--text-3, #9b9b9b);
}
.cmd__action {
  flex: none;
  font-size: var(--fs-sm, 13px);
  font-weight: var(--fw-medium, 500);
  color: var(--text, #ececec);
}
.cmd.is-failed .cmd__action {
  color: var(--st-error, #ff5a47);
}
.cmd__desc {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: var(--fs-sm, 13px);
  color: var(--text-2, #b4b4b4);
}
.cmd__meta {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  flex: none;
  margin-left: auto;
}
.cmd__dur {
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.cmd__status {
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
}
.cmd.is-failed .cmd__status {
  color: var(--st-error, #ff5a47);
}

.cmd__body {
  margin: 4px 0 6px 4px;
  padding-left: 10px;
  border-left: 1px solid var(--card-border, var(--border, rgba(255, 255, 255, 0.1)));
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* 终端命令 + 输出块（截图同款：浅底圆角、等宽字体、$ 前缀） */
.cmd__term {
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 10px);
  background: var(--surface-2, #2b2b2b);
  overflow: hidden;
}
.cmd__line {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px 4px;
  font-family: var(--font-mono);
  font-size: var(--fs-xs, 12px);
  line-height: 1.65;
}
.cmd__prompt {
  flex: none;
  color: var(--st-waiting, #e3a72f);
  user-select: none;
}
.cmd__cmd {
  min-width: 0;
  font-family: inherit;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.cmd__out-wrap {
  position: relative;
}
.cmd__out-wrap.is-clamped {
  max-height: 172px;
  overflow: hidden;
}
.cmd__out {
  margin: 0;
  padding: 4px 12px 10px;
  font-family: var(--font-mono);
  font-size: var(--fs-xs, 12px);
  line-height: 1.7;
  color: var(--text-2, #b4b4b4);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.cmd__out.is-error {
  color: var(--st-error, #ff5a47);
}
.cmd__fade {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 48px;
  pointer-events: none;
  background: linear-gradient(
    to bottom,
    transparent,
    var(--surface-2, #2b2b2b) 92%
  );
}
.cmd__expand {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  width: 100%;
  padding: 4px 0 6px;
  border: none;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.08));
  background: transparent;
  font: inherit;
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.cmd__expand:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.06));
  color: var(--text-2, #b4b4b4);
}
.cmd__expand svg {
  transition: transform 160ms ease;
}
.cmd__expand svg.is-up {
  transform: rotate(180deg);
}
.cmd__pending {
  margin: 0;
  padding: 8px 12px;
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
}
.cmd__bar {
  height: 3px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.cmd__bar i {
  display: block;
  height: 100%;
  background: var(--accent, #ececec);
  transition: width 200ms ease;
}
.cmd__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.cmd__tag {
  padding: 1px 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
}
.cmd__verify {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-2, #2b2b2b);
  font-size: var(--fs-xs, 12px);
}
.cmd__verify-badge {
  font-weight: 500;
  color: var(--text-2, #b4b4b4);
}
.cmd__verify.is-failed .cmd__verify-badge,
.cmd__verify.is-failed .cmd__verify-reason {
  color: var(--st-error, #ff5a47);
}
.cmd__verify-title {
  color: var(--text-3, #9b9b9b);
}
.cmd__verify-block {
  margin-left: auto;
  color: var(--st-error, #ff5a47);
}
.cmd__verify-reason {
  flex-basis: 100%;
  margin: 0;
  color: var(--text-2, #b4b4b4);
}
@media (prefers-reduced-motion: reduce) {
  .cmd__chevron,
  .cmd__expand svg,
  .cmd__bar i {
    transition: none;
  }
}
</style>
