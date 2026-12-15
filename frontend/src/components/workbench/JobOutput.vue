<script setup lang="ts">
/**
 * 本文件用途：Harness 后台 Job 增量输出面板（H3B-F）。
 * 依据：
 *   - contracts/openapi/java-api.yaml#JobOutputData / /api/v1/jobs/{job_id}/output
 *   - doc/电子规划/ag/cards/H3B-F-FRONTEND-JOB-UI.md 动作 3
 * 约束：
 *   - 输出正文只来自 HTTP 游标 API（JobStore），WS 只触发补拉；
 *   - stdout/stderr 页签、自动滚动开关、truncated/eof 标记、手动刷新；
 *   - 长文本不做完整虚拟化，但只渲染末尾窗口，避免大输出卡死。
 */
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { ElMessageBox } from 'element-plus'
import { ElMessage } from '@/ui/message'
import { useJobStore } from '@/stores/job'
import { isRetryableJobState, jobStateLabel, type JobStream } from '@/api/job'

/** 单次渲染的最大字符数（存储层另有 1M 上限；这里只限制 DOM 节点文本） */
const JOB_OUTPUT_DISPLAY_LIMIT = 200_000
/** 人工重试会重复执行副作用，确认文案在两个 Job 入口保持一致 */
const JOB_RETRY_CONFIRM_MESSAGE =
  '将创建新后台任务并重新执行，可能重复副作用。原 Job 保持不变，确定继续？'

const props = defineProps<{ job_id: string }>()

const store = useJobStore()
const active_stream = ref<JobStream>('stdout')
const auto_scroll = ref(true)
const body_ref = ref<HTMLElement | null>(null)

const job = computed(() => store.jobs.get(props.job_id) ?? null)
const state_label = computed(() => jobStateLabel(job.value?.state))
const stream_state = computed(() => store.streamOf(props.job_id, active_stream.value))
const truncated = computed(() => stream_state.value?.truncated === true)
const eof = computed(() => stream_state.value?.eof === true)
const expired = computed(() => stream_state.value?.expired === true)
const loading = computed(() => stream_state.value?.loading === true)
const stream_error = computed(() => stream_state.value?.error ?? '')
const job_error = computed(() => store.jobErrorOf(props.job_id))
const retry_error = computed(() => store.retryErrorOf(props.job_id))
const can_retry = computed(() => isRetryableJobState(job.value?.state))
const retrying = computed(() => store.isJobRetrying(props.job_id))
const omitted_chars = computed(() => stream_state.value?.omitted_chars ?? 0)

/** 只渲染末尾窗口：截断只影响 DOM，不影响 JobStore 的 cursor 语义 */
const display_text = computed(() => {
  const text = stream_state.value?.text ?? ''
  if (text.length <= JOB_OUTPUT_DISPLAY_LIMIT) return text
  const omitted = text.length - JOB_OUTPUT_DISPLAY_LIMIT
  return `…（仅渲染末尾 ${JOB_OUTPUT_DISPLAY_LIMIT} 字符，前 ${omitted} 字符未显示）\n${text.slice(
    text.length - JOB_OUTPUT_DISPLAY_LIMIT
  )}`
})

function fmt_bytes(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (!Number.isFinite(n) || n <= 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}

function stream_bytes(stream: JobStream): number {
  if (!job.value) return 0
  return stream === 'stdout' ? job.value.stdout_bytes : job.value.stderr_bytes
}

/** 切换流：立即按本地 cursor 补拉该流（stdout/stderr 各自独立游标） */
function select_stream(stream: JobStream): void {
  active_stream.value = stream
  void store.pullOutput(props.job_id, stream)
}

/** 手动刷新当前流（不重置 cursor；缺口由 store 检测并重载） */
function refresh(): void {
  void store.pullOutput(props.job_id, active_stream.value)
}

/** 明确确认重复副作用后才提交人工重试；取消/关闭确认框不产生请求 */
async function retry(): Promise<void> {
  if (!can_retry.value || retrying.value) return
  try {
    await ElMessageBox.confirm(JOB_RETRY_CONFIRM_MESSAGE, '确认重试后台任务', {
      confirmButtonText: '确认重试',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return
  }
  const result = await store.retryJob(props.job_id)
  if (result) ElMessage.success(`已创建新后台任务（重试层数 ${result.retry_depth}）`)
}

/** 自动滚动：仅当开关打开且文本增长时滚到底部 */
async function scroll_to_bottom(): Promise<void> {
  if (!auto_scroll.value) return
  await nextTick()
  const el = body_ref.value
  if (el) el.scrollTop = el.scrollHeight
}

watch(
  () => [stream_state.value?.text.length ?? 0, active_stream.value, auto_scroll.value],
  () => {
    void scroll_to_bottom()
  }
)

onMounted(() => {
  void store.openJob(props.job_id)
  void scroll_to_bottom()
})

watch(
  () => props.job_id,
  (job_id) => {
    active_stream.value = 'stdout'
    if (job_id) void store.openJob(job_id)
  }
)
</script>

<template>
  <section class="jobout" data-job-output>
    <header class="jobout__head">
      <span class="jobout__tool">{{ job?.tool || '后台任务' }}</span>
      <span class="jobout__state" :class="`is-${job?.state ?? 'unknown'}`">
        {{ state_label }}
      </span>
      <span v-if="job?.exit_code != null" class="jobout__exit">exit {{ job.exit_code }}</span>
      <button
        v-if="can_retry"
        type="button"
        class="jobout__retry"
        :disabled="retrying"
        data-job-retry
        @click="retry"
      >{{ retrying ? '提交中…' : '重试' }}</button>
      <button
        type="button"
        class="jobout__refresh"
        :disabled="loading"
        data-job-output-refresh
        @click="refresh"
      >{{ loading ? '读取中…' : '刷新' }}</button>
    </header>

    <p v-if="job?.retry_of_job_id" class="jobout__retry-origin" data-job-retry-origin>
      重试层数 {{ job.retry_depth ?? 0 }} · 来源 Job {{ job.retry_of_job_id }}
    </p>

    <div class="jobout__tabs">
      <button
        type="button"
        class="jobout__tab"
        :class="{ 'is-active': active_stream === 'stdout' }"
        data-job-output-tab="stdout"
        @click="select_stream('stdout')"
      >stdout · {{ fmt_bytes(stream_bytes('stdout')) }}</button>
      <button
        type="button"
        class="jobout__tab"
        :class="{ 'is-active': active_stream === 'stderr' }"
        data-job-output-tab="stderr"
        @click="select_stream('stderr')"
      >stderr · {{ fmt_bytes(stream_bytes('stderr')) }}</button>
      <label class="jobout__auto">
        <input v-model="auto_scroll" type="checkbox" data-job-output-auto-scroll />
        自动滚动
      </label>
    </div>

    <p v-if="truncated" class="jobout__mark is-warn" data-job-output-truncated>
      该输出流曾因配额被截断（本块内容可能不完整）
    </p>
    <p v-if="eof && !expired" class="jobout__mark" data-job-output-eof>该输出流已读完（EOF）</p>
    <p v-if="expired" class="jobout__mark is-error" data-job-output-expired>
      输出已过期清理（410），正文不可再读取
    </p>
    <p v-if="omitted_chars > 0" class="jobout__mark is-warn">
      本地仅保留末尾输出（已省略前 {{ omitted_chars.toLocaleString('zh-CN') }} 字符）
    </p>
    <p v-if="retry_error" class="jobout__mark is-error" data-job-retry-error>
      {{ retry_error }}
    </p>
    <p v-if="stream_error" class="jobout__mark is-error">{{ stream_error }}</p>
    <p v-else-if="job_error" class="jobout__mark is-error">{{ job_error }}</p>

    <pre ref="body_ref" class="jobout__text" data-job-output-text>{{ display_text }}</pre>
    <p v-if="!display_text && !loading" class="jobout__empty">暂无输出</p>
  </section>
</template>

<style scoped>
.jobout {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 8px;
  padding: 8px 10px;
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.2));
  border-radius: 8px;
  background: var(--surface-2, rgba(0, 0, 0, 0.12));
}

.jobout__head {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  font-size: 12px;
}

.jobout__tool {
  font-family: var(--font-mono, monospace);
  color: var(--text-1, #e6e6e6);
}

.jobout__state {
  padding: 0 6px;
  border-radius: 999px;
  background: var(--surface-3, rgba(127, 127, 127, 0.16));
  color: var(--text-2, #b4b4b4);
}
.jobout__state.is-running,
.jobout__state.is-cancel_requested {
  color: var(--st-running, #2fd08a);
}
.jobout__state.is-succeeded {
  color: var(--st-done, #5b9bff);
}
.jobout__state.is-failed,
.jobout__state.is-timed_out,
.jobout__state.is-cancel_failed {
  color: var(--st-error, #ff5a47);
}
.jobout__state.is-cancelled,
.jobout__state.is-unknown {
  color: var(--text-3, #9b9b9b);
}

.jobout__exit {
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.jobout__refresh,
.jobout__retry {
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.3));
  border-radius: 999px;
  background: transparent;
  color: var(--text-1, #e6e6e6);
  font-size: 12px;
  padding: 2px 10px;
  cursor: pointer;
}
.jobout__refresh {
  margin-left: auto;
}
.jobout__refresh:disabled,
.jobout__retry:disabled {
  opacity: 0.5;
  cursor: progress;
}

.jobout__retry-origin {
  margin: 0;
  color: var(--text-3, #9b9b9b);
  font-size: 11px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.jobout__tabs {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  font-size: 12px;
}

.jobout__tab {
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.25));
  border-radius: 999px;
  background: transparent;
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
  padding: 2px 10px;
  cursor: pointer;
}
.jobout__tab.is-active {
  border-color: color-mix(in srgb, var(--vb-cyan) 45%, transparent);
  background: var(--vb-cyan-tint);
  color: var(--vb-cyan);
}

.jobout__auto {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-left: auto;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}

.jobout__mark {
  margin: 0;
  font-size: 11px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}
.jobout__mark.is-warn {
  color: var(--st-waiting, #e3a72f);
}
.jobout__mark.is-error {
  color: var(--st-error, #ff5a47);
}

.jobout__text {
  margin: 0;
  padding: 8px 10px;
  max-height: 320px;
  overflow: auto;
  border-radius: 6px;
  background: var(--surface-1, #1e1f22);
  font-family: var(--font-mono, monospace);
  font-size: 11px;
  line-height: 1.55;
  color: var(--text-2, #b4b4b4);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.jobout__empty {
  margin: 0;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}
</style>