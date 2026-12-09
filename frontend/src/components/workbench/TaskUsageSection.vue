<script setup lang="ts">
/**
 * 本文件用途：右栏「成本」块 —— 只展示 llm_usage 能证明的单任务 LLM 用量。
 * 依据契约：contracts/openapi/java-api.yaml#/api/v1/usage/tasks/{task_id}
 *   （input/output/llm_calls/estimated_rows / average_input_tokens / cached_* / top_calls）。
 * 四态：
 *   1. loading：读取中；
 *   2. error：503（用量服务不可达）/ 404（任务不存在或无权查看）/ 网络失败——
 *      统一「成本数据暂不可用」+ 真实原因 + 重试，不伪装成「没有调用」；
 *   3. empty：真实无调用记录（llm_calls=0），明确「暂无调用记录」，不造行；
 *   4. data：已用/预算、调用次数、平均单次输入、估算行提示、Top 调用列表。
 * 真实性约束：
 *   - 只消费接口返回字段；缓存字段（cached_*）为 null 时整行不渲染，不写 0；
 *   - token_budget 为 null → 「未设预算 · 已用 X」，不伪造预算入口；
 *   - estimated_rows>0 必须可见（提示哪些 token 是估算值）；
 *   - 不绘制上下文构成（接口没有按段埋点，不伪造）。
 */
import { computed, ref, watch } from 'vue'
import { format_time_hm } from '@/utils/format'
import { ApiError } from '@/api/request'
import {
  TASK_USAGE_NOT_FOUND_CODE,
  TASK_USAGE_UNAVAILABLE_CODE,
  getTaskUsage,
  is_valid_task_id,
  type TaskUsageData,
  type TopCall
} from '@/api/taskUsage'

const props = defineProps<{
  /** 当前任务 ID（正整数；非法时不发请求） */
  task_id: number
  /** 当前任务状态：run 完成/进入终态时重拉，避免显示上一轮 run 的旧成本 */
  task_status?: string
}>()

/* ------------------------------ 状态 ------------------------------ */

type Phase = 'loading' | 'error' | 'empty' | 'data'

const phase = ref<Phase>('loading')
const usage = ref<TaskUsageData | null>(null)
const error_text = ref('')
const invalid_id = ref(false)

/** 过期响应守卫：任务切换后旧请求的结果直接丢弃 */
let load_seq = 0

/* ------------------------------ 读数 ------------------------------ */

/** 已用 = 输入 + 输出（llm_usage SUM，真实合计） */
const total_tokens = computed(() => {
  const data = usage.value
  if (!data) return 0
  return (Number(data.input_tokens) || 0) + (Number(data.output_tokens) || 0)
})

/** 预算：null / 0 均视为未设预算（与 P0-A 预算块口径一致） */
const budget = computed(() => {
  const value = usage.value?.token_budget
  if (value == null) return null
  const n = Number(value)
  return Number.isFinite(n) && n > 0 ? n : null
})

/** 已用占预算百分比（真实比值；超 100% 原样展示，不裁剪成 100） */
const budget_pct = computed(() => {
  if (budget.value == null || budget.value <= 0) return null
  return Math.round((total_tokens.value / budget.value) * 100)
})

const average = computed(() => {
  const value = usage.value?.average_input_tokens
  return value == null ? null : Number(value)
})

const cached = computed(() => {
  const value = usage.value?.cached_input_tokens
  return value == null ? null : Number(value)
})

const cache_creation = computed(() => {
  const value = usage.value?.cache_creation_input_tokens
  return value == null ? null : Number(value)
})

const estimated_rows = computed(() => Number(usage.value?.estimated_rows ?? 0))

const top_calls = computed<TopCall[]>(() => usage.value?.top_calls ?? [])

const empty_text = computed(() =>
  invalid_id.value ? '任务 ID 非法，未发起查询。' : '暂无调用记录'
)

/* ------------------------------ 格式化 ------------------------------ */

/** token 读数：10k 以上折成 k，1M 以上折成 M（与用量页口径一致） */
function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (!Number.isFinite(n)) return '0'
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (Math.abs(n) >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

/** title 上的精确值（不折算、不加单位） */
function exact(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  return Number.isFinite(n) ? n.toLocaleString('zh-CN') : '0'
}

/** 单次耗时：只有接口给了 duration_ms 才显示 */
function fmt_duration(ms: number | null | undefined): string {
  if (ms == null) return ''
  const n = Number(ms)
  if (!Number.isFinite(n)) return ''
  if (n < 1000) return `${Math.round(n)} ms`
  return `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)} s`
}

/* ------------------------------ 错误文案 ------------------------------ */

function describe_error(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === TASK_USAGE_UNAVAILABLE_CODE || error.code === 503) {
      return '用量服务暂不可达，可稍后重试。'
    }
    if (error.code === TASK_USAGE_NOT_FOUND_CODE || error.code === 404) {
      return '任务不存在或无权查看（404），不展示虚构数据。'
    }
    if (error.code === -1) {
      return '网络异常，未能读取成本数据，可重试。'
    }
    return error.message || '成本数据加载失败，可重试。'
  }
  if (error instanceof Error && error.message) return error.message
  return '成本数据加载失败，可重试。'
}

/* ------------------------------ 读取 ------------------------------ */

async function load(): Promise<void> {
  const task_id = props.task_id
  const seq = ++load_seq

  // 参数非法：不发请求，给明确空态（不伪造数据）
  if (!is_valid_task_id(task_id)) {
    usage.value = null
    error_text.value = ''
    invalid_id.value = true
    phase.value = 'empty'
    return
  }

  invalid_id.value = false
  usage.value = null
  error_text.value = ''
  phase.value = 'loading'

  try {
    const data = await getTaskUsage(task_id)
    if (seq !== load_seq) return
    usage.value = data
    phase.value = Number(data.llm_calls) > 0 ? 'data' : 'empty'
  } catch (error) {
    if (seq !== load_seq) return
    usage.value = null
    error_text.value = describe_error(error)
    phase.value = 'error'
  }
}

watch(
  [() => props.task_id, () => props.task_status],
  () => {
    void load()
  },
  { immediate: true }
)
</script>

<template>
  <section class="usage" data-wb-usage :data-usage-state="phase">
    <h3 class="usage__title">
      成本
      <span class="usage__hint">llm_usage</span>
    </h3>

    <!-- 1. loading -->
    <p v-if="phase === 'loading'" class="usage__note" data-usage-loading>
      正在读取成本数据…
    </p>

    <!-- 2. error：503 / 404 / 网络失败 → 统一标题 + 真实原因 + 重试 -->
    <div v-else-if="phase === 'error'" class="usage__error" data-usage-error>
      <p class="usage__error-title" data-usage-error-title>成本数据暂不可用</p>
      <p class="usage__error-msg">{{ error_text }}</p>
      <button type="button" class="usage__retry" data-usage-retry @click="load">重试</button>
    </div>

    <!-- 3. empty：真实无调用记录（不造行） -->
    <p v-else-if="phase === 'empty'" class="usage__empty" data-usage-empty>
      {{ empty_text }}
    </p>

    <!-- 4. data -->
    <template v-else-if="usage">
      <p class="usage__used" data-usage-total :title="`${exact(total_tokens)} tokens`">
        <template v-if="budget != null">
          已用 {{ fmt_tokens(total_tokens) }} / {{ fmt_tokens(budget) }} tokens
          <span v-if="budget_pct != null" class="usage__pct" data-usage-budget-pct>（{{ budget_pct }}%）</span>
        </template>
        <template v-else>未设预算 · 已用 {{ fmt_tokens(total_tokens) }} tokens</template>
      </p>

      <div class="usage__stats">
        <div class="usage__stat">
          <b data-usage-calls :title="exact(usage.llm_calls)">{{ fmt_tokens(usage.llm_calls) }}</b>
          <span>调用次数</span>
        </div>
        <div v-if="average != null" class="usage__stat">
          <b data-usage-avg :title="`${exact(average)} tokens`">{{ fmt_tokens(average) }}</b>
          <span>平均单次输入</span>
        </div>
      </div>

      <!-- 缓存字段：null 整行不渲染（不写 0） -->
      <dl v-if="cached != null || cache_creation != null" class="usage__kv">
        <div v-if="cached != null" data-usage-cached>
          <dt>缓存输入</dt>
          <dd :title="`${exact(cached)} tokens`">{{ fmt_tokens(cached) }}</dd>
        </div>
        <div v-if="cache_creation != null" data-usage-cache-creation>
          <dt>缓存写入</dt>
          <dd :title="`${exact(cache_creation)} tokens`">{{ fmt_tokens(cache_creation) }}</dd>
        </div>
      </dl>

      <!-- 估算行：estimated_rows>0 必须可见 -->
      <p v-if="estimated_rows > 0" class="usage__warn" data-usage-estimated>
        其中 {{ estimated_rows }} 行模型未返回 usage，token 为估算值。
      </p>

      <!-- Top 调用：模型 / input/output / 耗时 / 失败 / 估算 -->
      <div v-if="top_calls.length" class="usage__top" data-usage-top>
        <p class="usage__subtitle">Top 调用 · 按输入 token 倒序</p>
        <ul class="usage__calls">
          <li v-for="call in top_calls" :key="call.id" class="usage__call" data-usage-call>
            <div class="usage__call-head">
              <span class="usage__model" :title="call.model_name">{{ call.model_name || '未知模型' }}</span>
              <span v-if="!call.success" class="usage__tag is-error" data-usage-call-failed>失败</span>
              <span v-if="call.is_estimated" class="usage__tag is-warn" data-usage-call-estimated>估算</span>
              <span v-if="call.duration_ms != null" class="usage__dur" data-usage-call-duration>
                {{ fmt_duration(call.duration_ms) }}
              </span>
            </div>
            <div class="usage__call-meta">
              <span :title="`${exact(call.input_tokens)} tokens`">in {{ fmt_tokens(call.input_tokens) }}</span>
              <span :title="`${exact(call.output_tokens)} tokens`">out {{ fmt_tokens(call.output_tokens) }}</span>
              <span
                v-if="call.cached_input_tokens != null"
                :title="`${exact(call.cached_input_tokens)} tokens`"
              >缓存 {{ fmt_tokens(call.cached_input_tokens) }}</span>
              <span v-if="call.created_at" class="usage__time">{{ format_time_hm(call.created_at) }}</span>
            </div>
          </li>
        </ul>
      </div>
      <p v-else class="usage__note" data-usage-top-empty>暂无可展示的单次调用明细。</p>
    </template>
  </section>
</template>

<style scoped>
/* 420px 右栏内的成本块：紧凑、沿用 tracker 的发丝线分区口径 */
.usage {
  padding: 12px 0;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 12px;
  line-height: 18px;
  color: var(--text-2, #b4b4b4);
}

.usage__title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  line-height: 18px;
  color: var(--text-3, #9b9b9b);
}
.usage__hint {
  font-size: 11px;
  font-weight: 400;
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  color: var(--text-3, #9b9b9b);
}

.usage__note,
.usage__empty {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}
.usage__empty {
  padding: 6px 0;
}

/* 错误：红边 + 明确标题 + 重试 */
.usage__error {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 9px 11px;
  border: 1px solid color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.12));
}
.usage__error-title {
  margin: 0;
  font-size: 12px;
  font-weight: 600;
  color: var(--st-error, #ff5a47);
}
.usage__error-msg {
  margin: 0;
  line-height: 1.5;
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}
.usage__retry {
  align-self: flex-start;
  padding: 3px 10px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-2, #2b2b2b);
  font-family: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
  cursor: pointer;
}
.usage__retry:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}

.usage__used {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 20px;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
  overflow-wrap: anywhere;
}
.usage__pct {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 两格数字：调用次数 / 平均单次输入 */
.usage__stats {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 6px;
}
.usage__stat {
  padding: 7px 8px;
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
  text-align: center;
}
.usage__stat b {
  display: block;
  font-size: 15px;
  font-weight: 600;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}
.usage__stat span {
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

/* 缓存字段：仅非 null 时渲染 */
.usage__kv {
  display: flex;
  flex-direction: column;
  margin: 8px 0 0;
}
.usage__kv > div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  padding: 3px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.08));
}
.usage__kv > div:last-child {
  border-bottom: 0;
}
.usage__kv dt {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.usage__kv dd {
  margin: 0;
  font-size: 12px;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}

.usage__warn {
  margin: 8px 0 0;
  padding: 6px 9px;
  border-radius: var(--radius-sm, 6px);
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.14));
  font-size: 11px;
  line-height: 1.5;
  color: var(--st-waiting, #e3a72f);
}

/* Top 调用列表 */
.usage__top {
  margin-top: 10px;
}
.usage__subtitle {
  margin: 0 0 6px;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}
.usage__calls {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.usage__call {
  padding: 6px 8px;
  border-radius: var(--radius-sm, 6px);
  background: var(--surface, #262626);
}
.usage__call-head {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.usage__model {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Menlo, monospace);
  font-size: 12px;
  color: var(--text, #ececec);
}
.usage__tag {
  flex: none;
  padding: 0 5px;
  border-radius: var(--radius-pill, 999px);
  font-size: 10px;
  line-height: 15px;
}
.usage__tag.is-error {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.16));
  color: var(--st-error, #ff5a47);
}
.usage__tag.is-warn {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}
.usage__dur {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.usage__call-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 2px;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.usage__time {
  margin-left: auto;
}
</style>