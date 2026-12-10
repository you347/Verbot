<script setup lang="ts">
/**
 * 本文件用途：L3 工具调用卡（中栏会话流内）—— 每次工具调用一张独立卡片。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml#TaskStep（tool_used / description / status / duration_ms / tags /
 *     input_params / output_result）
 *   - contracts/ws/events.md 5.2（task_progress 只带步序/描述/工具/进度，不带参数与结果）
 * 真实性约束（硬红线）：
 *   - 工具名 / 描述 / 状态 / 耗时 / 参数 / 结果全部来自 task_steps 与 WS 事件；
 *   - `input_params` 已是 JSON 对象，直接格式化渲染，**不再 JSON.parse**；
 *   - `output_result` 一个字段承担「成功结果」与「失败原因」两种语义，按 status 决定标签；
 *   - `null` 字段整块不渲染 —— 不留「暂无数据」的空壳，也不用 description 冒充参数；
 *   - 执行中的步骤可能还没有参数/结果（契约已知边界）：那就只渲染骨架，不填假文本。
 * 关于「重试」：后端没有针对单步的重试接口，故卡片不出现重试按钮（不做点了没反应的假按钮）。
 */
import { computed, ref, watch } from 'vue'
import { status_meta } from '@/utils/status'
import type { TaskStepVerification } from '@/api/task'
import { useJobStore } from '@/stores/job'
import { useTaskStore } from '@/stores/task'
import { verification_view } from './verification'
import JobOutput from './JobOutput.vue'
import BorderBeam from '@/components/leibox/border-beam/BorderBeam.vue'
import type { WorkbenchStep } from './types'

const props = withDefaults(
  defineProps<{
    /** 工具名（真实：TaskStep.tool_used） */
    tool: string
    /** 步骤描述（真实：TaskStep.description） */
    description?: string
    /** 步骤状态（真实：TaskStep.status：pending/executing/running/done/error/failed/skipped） */
    status?: string
    /** 耗时毫秒（真实：TaskStep.duration_ms）；null 表示未知 */
    duration_ms?: number | null
    /** 实时进度 0-100（真实：WS task_progress.progress，仅当前步骤） */
    progress?: number | null
    /** 步骤序号（真实：TaskStep.step_order） */
    step_order?: number | null
    /** 步骤总数（真实：WS task_progress.total_steps；详情里没有该字段时不传） */
    total_steps?: number | null
    /** 步骤标签（真实：TaskStep.tags，渲染为小 chip） */
    tags?: WorkbenchStep['tags']
    /** 工具输入参数（真实：TaskStep.input_params，已是对象） */
    input_params?: Record<string, unknown> | null
    /** 工具执行结果 / 失败原因（真实：TaskStep.output_result） */
    output_result?: string | null
    /**
     * 写后校验（R-11）：canonical verification_result 的短投影或 TaskStep.verification。
     * 缺失（null）= 没有校验信息，整块不渲染；有状态无证据时只显示状态/原因。
     */
    verification?: TaskStepVerification | null
    /**
     * H3B-F：可选的后台 Job ID（父组件已知时直接传入）。
     * 未传时仅从真实输出摘要/JobStore 中解析，不猜测。
     */
    job_id?: string | null
    /**
     * 外观变体：
     *   - card（默认）：独立卡片（边框 + 底色），供 MultiAgentPanel / TaskTrackerPanel 等复用；
     *   - flat：执行树内的 L3 工具行，去边框/底色，只留左引导线（层级由外层缩进表达）。
     */
    variant?: 'card' | 'flat'
  }>(),
  {
    description: '',
    status: 'executing',
    duration_ms: null,
    progress: null,
    step_order: null,
    total_steps: null,
    tags: null,
    input_params: null,
    output_result: null,
    verification: null,
    job_id: null,
    variant: 'card'
  }
)

/** 状态元数据（颜色/中文标签唯一来源：utils/status.ts） */
const meta = computed(() => status_meta(String(props.status)))

/**
 * 状态文案：步骤被跳过（工具未绑定 / 被策略拦截）时说「已跳过」。
 * 不能沿用 Agent 五态降级出的「空闲」—— 那会被误读成「没在执行」，而实际是有意跳过。
 */
const status_label = computed(() =>
  String(props.status) === 'skipped' ? '已跳过' : meta.value.label
)

/** 失败/被拒：原因必须外露，不折叠 */
const is_failed = computed(() =>
  ['error', 'failed', 'rejected', 'denied', 'timeout'].includes(String(props.status))
)

/** 已完成（结果显示） */
const is_done = computed(() => ['done', 'completed', 'skipped'].includes(String(props.status)))

/** 执行中（呼吸点 + 进度条） */
const is_active = computed(() =>
  ['pending', 'executing', 'running'].includes(String(props.status))
)

/** 整卡折叠：完成默认收起；执行中/失败自动展开（失败必须外露） */
const card_open = ref(false)
watch(
  () => [is_failed.value, is_active.value] as const,
  ([failed, active]) => {
    if (failed || active) card_open.value = true
  },
  { immediate: true }
)

function toggle_card(): void {
  card_open.value = !card_open.value
}

/** 参数区是否展开（默认折叠） */
const params_open = ref(false)

/** 参数格式化 JSON：字段已反序列化为对象，直接 stringify */
const params_text = computed(() => {
  if (props.input_params == null) return ''
  try {
    return JSON.stringify(props.input_params, null, 2)
  } catch {
    // 循环引用等极端情况：退回字符串化，绝不编造
    return String(props.input_params)
  }
})

/** 是否有参数可展示（null → 整块不渲染） */
const has_params = computed(() => params_text.value.length > 0)

/** 是否有结果可展示（null/空串 → 整块不渲染） */
const has_result = computed(
  () => props.output_result != null && String(props.output_result).trim().length > 0
)

/** 结果标签：失败时写「错误」，成功时写「结果」 */
const result_label = computed(() => (is_failed.value ? '错误' : '结果'))

/** 成功结果超过阈值就截断（失败原因永不截断） */
const RESULT_LIMIT = 360
const result_open = ref(false)

const result_truncated = computed(() => {
  if (!has_result.value || is_failed.value) return false
  const text = String(props.output_result)
  return text.length > RESULT_LIMIT || text.split('\n').length > 6
})

/** 展示的结果文本：失败全文；成功超长先截断，可展开 */
const result_text = computed(() => {
  const text = String(props.output_result ?? '')
  if (!result_truncated.value || result_open.value) return text
  return `${text.slice(0, RESULT_LIMIT)}…`
})

/** 耗时读数：<1s 用 ms，其余一位小数秒；0/未知不显示（执行中还没有真实耗时） */
const duration_text = computed(() => {
  if (props.duration_ms == null || !Number.isFinite(props.duration_ms)) return ''
  const ms = Number(props.duration_ms)
  if (ms <= 0) return ''
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`
})

/** 步序读数：仅当有真实 step_order 时展示 */
const step_text = computed(() => {
  if (props.step_order == null) return ''
  if (props.total_steps != null && props.total_steps > 0) {
    return `步骤 ${props.step_order}/${props.total_steps}`
  }
  return `步骤 ${props.step_order}`
})

/** 进度百分比（仅真实 WS progress；夹到 0-100） */
const progress_pct = computed(() => {
  if (props.progress == null || !Number.isFinite(props.progress)) return null
  return Math.min(100, Math.max(0, Math.round(props.progress)))
})

/** 写后校验视图：null → 整块不渲染；has_evidence=false → 只显示状态/原因（优雅降级） */
const verify = computed(() => verification_view(props.verification))
// 写后校验失败也必须自动展开，不能因「工具状态 done」而藏在折叠区里。
watch(
  () => verify.value?.tone,
  (tone) => {
    if (tone === 'failed') card_open.value = true
  },
  { immediate: true }
)

/* -------------------------------------------------------------------------- */
/* H3B-F：后台 Job 入口（最小）                                                */
/*   真实来源只有两类：显式 job_id prop、输出摘要/JSON 中真实出现的 job_id；    */
/*   若输出明确说明「已提交后台执行」，回退到 JobStore 中同任务同工具的最新 Job。 */
/* -------------------------------------------------------------------------- */

const UUID_PATTERN =
  '[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'
const UUID_RE = new RegExp(`^${UUID_PATTERN}$`)

const job_store = useJobStore()
const task_store = useTaskStore()
const job_output_open = ref(false)

/** 从 JSON 对象（可嵌套 data）里取真实 job_id；不猜、不补造 */
function job_id_from_value(value: unknown, depth = 0): string {
  if (depth > 3 || value == null) return ''
  if (Array.isArray(value)) {
    for (const item of value) {
      const found = job_id_from_value(item, depth + 1)
      if (found) return found
    }
    return ''
  }
  if (typeof value === 'object') {
    const record = value as Record<string, unknown>
    const direct = typeof record.job_id === 'string' ? record.job_id.trim() : ''
    if (direct && UUID_RE.test(direct)) return direct
    if ('data' in record) return job_id_from_value(record.data, depth + 1)
  }
  return ''
}

/** 从输出摘要提取 job_id（JSON 优先，其次 job_id=.../job_id: ... 文本） */
function extract_job_id(text: string): string {
  const trimmed = text.trim()
  if (!trimmed) return ''
  if (trimmed.startsWith('{') || trimmed.startsWith('[')) {
    try {
      const found = job_id_from_value(JSON.parse(trimmed))
      if (found) return found
    } catch {
      // 非 JSON：继续文本匹配
    }
  }
  const match = trimmed.match(
    new RegExp(`"?job_id"?\\s*[=:]\\s*"?(${UUID_PATTERN})`, 'i')
  )
  return match?.[1] ?? ''
}

const background_hint = computed(() =>
  /后台(执行|任务)/.test(String(props.output_result ?? ''))
)

// 结果明确是后台提交但本地尚无 Job 列表时，按当前任务补拉一次（真实 API，不伪造）
watch(
  () => [background_hint.value, task_store.current_task?.id ?? null] as const,
  ([hint, task_id]) => {
    if (!hint || task_id == null) return
    if (job_store.jobsForTask(task_id).length > 0) return
    void job_store.fetchJobs(task_id)
  },
  { immediate: true }
)

const resolved_job_id = computed(() => {
  const explicit = typeof props.job_id === 'string' ? props.job_id.trim() : ''
  if (explicit && UUID_RE.test(explicit)) return explicit
  const parsed = extract_job_id(String(props.output_result ?? ''))
  if (parsed) return parsed
  // 工具结果摘要明确是后台提交时，才回退到 JobStore；同任务同工具必须唯一才链接
  // （避免同一会话多个任务/多次同名工具调用时把入口指到错误的 Job）
  if (!background_hint.value) return ''
  const task_id = task_store.current_task?.id ?? null
  if (task_id == null) return ''
  const candidates = job_store
    .jobsForTask(task_id)
    .filter((job) => !props.tool || job.tool === props.tool)
  return candidates.length === 1 ? candidates[0].job_id : ''
})
</script>

<template>
  <article class="tcard" :class="{ 'is-failed': is_failed, 'is-active': is_active, 'tcard--flat': variant === 'flat' }">
    <!-- 执行中的流光边框：比任务卡更细更慢，避免一屏多卡同时闪（flat 无边框，不加载） -->
    <BorderBeam v-if="is_active && variant !== 'flat'" :size="1.5" :duration="3" data-border-beam />
    <header
      class="tcard__head"
      role="button"
      tabindex="0"
      :aria-expanded="card_open"
      @click="toggle_card"
      @keydown.enter="toggle_card"
      @keydown.space.prevent="toggle_card"
    >
      <svg class="tcard__chevron" :class="{ 'is-open': card_open }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m9 6 6 6-6 6" /></svg>
      <span
        class="tcard__dot"
        :class="{ 'tcard__dot--pulse': is_active }"
        :style="{ backgroundColor: meta.color }"
        :aria-label="meta.label"
        role="img"
      />

      <span class="tcard__tool" :title="tool">{{ tool || '未知工具' }}</span>

      <!-- 右侧元信息列：步序 · 耗时 · 状态（耗时定宽，多卡纵向扫读时对齐） -->
      <span class="tcard__meta">
        <span v-if="step_text" class="tcard__step">{{ step_text }}</span>
        <span v-if="duration_text" class="tcard__dur">{{ duration_text }}</span>
        <span class="tcard__status">{{ status_label }}</span>
      </span>
    </header>

    <div v-show="card_open" class="tcard__body">
    <p v-if="description" class="tcard__desc">{{ description }}</p>

    <!-- 标签：真实 TaskStep.tags -->
    <div v-if="tags && tags.length" class="tcard__tags">
      <span v-for="(t, i) in tags" :key="`${t.icon}-${t.label}-${i}`" class="tcard__tag">
        {{ t.label }}
      </span>
    </div>

    <!-- 写后校验（R-11）：状态 + 短证据（path/size/hash 前 12/probe_at/format/exit_code/表数） -->
    <div
      v-if="verify"
      class="tcard__section tcard__verify"
      :class="`is-${verify.tone}`"
      data-r11-verify
    >
      <div class="tcard__verify-head">
        <span class="tcard__verify-badge">{{ verify.label }}</span>
        <span class="tcard__verify-title">写后校验</span>
        <span v-if="verify.blocks_completion === true" class="tcard__verify-block">阻断完成</span>
      </div>
      <p v-if="verify.reason" class="tcard__verify-reason">{{ verify.reason }}</p>
      <dl v-if="verify.refs.length" class="tcard__verify-refs">
        <div v-for="item in verify.refs" :key="`verify-${item.label}`">
          <dt>{{ item.label }}</dt>
          <dd><code>{{ item.value }}</code></dd>
        </div>
      </dl>
      <p v-else class="tcard__verify-empty">无证据明细（仅校验状态）</p>
    </div>

    <!-- 实时进度条：只有 WS 真的推了 progress 才出现 -->
    <div v-if="is_active && progress_pct != null" class="tcard__bar" role="progressbar" :aria-valuenow="progress_pct" aria-valuemin="0" aria-valuemax="100">
      <i :style="{ width: `${progress_pct}%` }" />
    </div>

    <!-- 参数：默认折叠；null 时整块不渲染 -->
    <div v-if="has_params" class="tcard__section">
      <button
        type="button"
        class="tcard__toggle"
        :aria-expanded="params_open"
        @click="params_open = !params_open"
      >
        <svg class="tcard__chevron" :class="{ 'is-open': params_open }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <path d="m9 6 6 6-6 6" />
        </svg>
        参数
        <span class="tcard__hint">输入</span>
      </button>
      <pre v-if="params_open" class="tcard__pre">{{ params_text }}</pre>
    </div>

    <!-- 结果 / 错误：失败时永不折叠；null 时整块不渲染 -->
    <div v-if="has_result" class="tcard__section" :class="{ 'tcard__section--error': is_failed }">
      <div class="tcard__label" :class="{ 'is-error': is_failed }">{{ result_label }}</div>
      <pre class="tcard__pre tcard__pre--result" :class="{ 'is-error': is_failed }">{{ result_text }}</pre>
      <button
        v-if="result_truncated"
        type="button"
        class="tcard__more"
        @click="result_open = !result_open"
      >
        {{ result_open ? '收起' : '展开全部' }}
      </button>
    </div>

    <!-- H3B-F：后台 Job 入口（仅当真实拿到 job_id 时渲染；输出正文走 JobOutput/HTTP） -->
    <div v-if="resolved_job_id" class="tcard__section tcard__job" data-h3b-tool-job>
      <button
        type="button"
        class="tcard__toggle"
        :aria-expanded="job_output_open"
        data-h3b-tool-job-toggle
        @click="job_output_open = !job_output_open"
      >
        {{ job_output_open ? '收起后台任务' : '查看后台任务' }}
      </button>
      <JobOutput v-if="job_output_open" :job_id="resolved_job_id" />
    </div>

    <!-- 执行中且尚无结果：只留一个真实的状态说明，不填占位假文本 -->
    <p v-if="!has_result && is_active" class="tcard__pending">
      工具执行中：参数与结果会在任务详情刷新后显示。
    </p>
    </div>
  </article>
</template>

<style scoped>
/*
 * L3 卡：一张独立的工具调用记录。
 * 头部一行（状态点 + 工具名 + 步序 + 状态 + 耗时），下面是描述 / 标签 / 进度 / 参数 / 结果。
 * 几何用 01 的令牌（radius-lg 12px / border / surface），颜色带兜底。
 */
.tcard {
  /* 流光边框（BorderBeam）的定位父级：只铺边不占位 */
  position: relative;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  background: var(--surface, #262626);
  overflow: hidden;
  transition: border-color 160ms ease;
}
/* 失败/执行中在卡片边缘就可见（失败仍自动展开，见脚本） */
.tcard.is-failed {
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 38%, var(--border, rgba(255, 255, 255, 0.1)));
}
.tcard.is-active {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.16));
}

.tcard__head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 38px;
  padding: 7px 12px;
  cursor: pointer;
  user-select: none;
  transition: background 120ms ease;
}
.tcard__head:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.05));
}
.tcard__head:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: -2px;
}
.tcard__head:hover .tcard__chevron {
  color: var(--text-2, #b4b4b4);
}
.tcard__chevron {
  flex: none;
  color: var(--text-4, #7a7a7a);
  transition: transform 160ms ease, color 120ms ease;
}
.tcard__chevron.is-open {
  transform: rotate(90deg);
}
/* 展开区整体压暗 2.5%：折叠态是标题行，展开态是明细层，层级一眼可分 */
.tcard__body {
  padding: 0;
  background: color-mix(in srgb, var(--text) 2.5%, transparent);
}

.tcard__dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
}
.tcard__dot--pulse {
  animation: tcard-pulse 1.4s ease-in-out infinite;
}
@keyframes tcard-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.35;
    transform: scale(0.8);
  }
}

.tcard__tool {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 500;
  color: var(--text, #ececec);
}

/* 右侧元信息：小字、定宽、等宽数字 —— 多张卡纵向扫读时列对齐 */
.tcard__meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: none;
  margin-left: auto;
}
.tcard__step {
  flex: none;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--text-3, #9b9b9b);
}

.tcard__status {
  flex: none;
  padding: 2px 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2, #2b2b2b);
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.tcard.is-failed .tcard__status {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.16));
  color: var(--st-error, #ff5a47);
}
.tcard.is-active .tcard__status {
  background: var(--surface-3, #303030);
  color: var(--text, #ececec);
}

.tcard__dur {
  flex: none;
  min-width: 48px;
  text-align: right;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.tcard__desc {
  margin: 0;
  padding: 2px 12px 11px;
  font-size: 14px;
  line-height: 1.55;
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}

.tcard__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0 12px 10px;
}
.tcard__tag {
  padding: 1px 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.tcard__bar {
  height: 3px;
  margin: 2px 12px 10px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.tcard__bar i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--accent, #ececec);
  transition: width 200ms ease;
}

.tcard__section {
  padding: 10px 12px 12px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.tcard__section--error {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.1));
}

/* R-11：写后校验状态 + 短证据（失败/未验证沿用既有状态色令牌） */
.tcard__verify {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.tcard__verify.is-failed {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.1));
}
.tcard__verify.is-unverified {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.12));
}
.tcard__verify-head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.tcard__verify-title {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.tcard__verify-badge {
  padding: 1px 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2, #2b2b2b);
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.tcard__verify.is-verified .tcard__verify-badge {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}
.tcard__verify.is-failed .tcard__verify-badge {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.16));
  color: var(--st-error, #ff5a47);
}
.tcard__verify.is-unverified .tcard__verify-badge {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}
.tcard__verify.is-skipped .tcard__verify-badge {
  color: var(--text-3, #9b9b9b);
}
.tcard__verify-block {
  margin-left: auto;
  font-size: 11px;
  color: var(--st-error, #ff5a47);
}
.tcard__verify.is-unverified .tcard__verify-block {
  color: var(--st-waiting, #e3a72f);
}
.tcard__verify-reason {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}
.tcard__verify.is-failed .tcard__verify-reason {
  color: var(--st-error, #ff5a47);
}
.tcard__verify-refs {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 2px 0 0;
}
.tcard__verify-refs > div {
  display: flex;
  gap: 8px;
  min-width: 0;
  font-size: 11px;
}
.tcard__verify-refs dt {
  flex: none;
  min-width: 52px;
  color: var(--text-3, #9b9b9b);
}
.tcard__verify-refs dd {
  min-width: 0;
  margin: 0;
}
.tcard__verify-refs code {
  font-family: var(--font-mono);
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}
.tcard__verify-empty {
  margin: 0;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.tcard__toggle {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 3px 6px;
  margin-left: -6px;
  border: none;
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.tcard__toggle:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}
.tcard__toggle:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}
.tcard__chevron {
  transition: transform 160ms ease;
}
.tcard__chevron.is-open {
  transform: rotate(90deg);
}
.tcard__hint {
  color: var(--text-3, #9b9b9b);
  font-weight: 400;
}

.tcard__label {
  display: block;
  margin-bottom: 2px;
  font-size: 12px;
  font-weight: 500;
  letter-spacing: 0.01em;
  color: var(--text-3, #9b9b9b);
}
.tcard__label.is-error {
  color: var(--st-error, #ff5a47);
  font-weight: 600;
}

/* 代码/参数块：比展开区再深一档 + 发丝描边，与正文清晰分层 */
.tcard__pre {
  margin: 6px 0 0;
  padding: 8px 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: color-mix(in srgb, var(--text) 5%, var(--surface, #262626));
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 220px;
  overflow-y: auto;
}
.tcard__pre--result {
  max-height: 160px;
}
.tcard__pre.is-error {
  color: var(--st-error, #ff5a47);
  background: color-mix(in srgb, var(--st-error, #ff5a47) 7%, var(--surface, #262626));
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 34%, var(--border, rgba(255, 255, 255, 0.1)));
}

.tcard__more {
  margin-top: 6px;
  padding: 0;
  border: none;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--accent-text, #ececec);
  cursor: pointer;
}
.tcard__more:hover {
  text-decoration: underline;
}

.tcard__pending {
  margin: 0;
  padding: 0 12px 10px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}

/* ==================== flat：执行树内的 L3 工具行（无卡片边框） ==================== */
/* 层级由执行树的缩进与左引导线表达，避免“一层套一层盒子”；默认 card 外观不变。 */
.tcard--flat {
  border: none;
  border-radius: 0;
  background: transparent;
  overflow: visible;
}
.tcard--flat .tcard__head {
  min-height: 0;
  padding: 2px 0;
}
.tcard--flat .tcard__head:hover {
  background: transparent;
}
.tcard--flat .tcard__tool {
  font-size: var(--fs-xs, 12px);
}
/* L1 组头已给总步数，L3 行不再重复“步骤 N/M” */
.tcard--flat .tcard__step {
  display: none;
}
.tcard--flat .tcard__meta {
  gap: 6px;
}
.tcard--flat .tcard__body {
  background: transparent;
}
.tcard--flat .tcard__desc {
  padding: 1px 0 6px 12px;
  font-size: var(--fs-xs, 12px);
}
.tcard--flat .tcard__tags {
  padding: 0 0 6px 12px;
}
/* L4：参数 / 结果 / 写后校验再深一级（+16px），用左引导线代替卡片 */
.tcard--flat .tcard__section {
  border-top: none;
  margin-left: 6px;
  padding: 4px 0 6px 10px;
  border-left: 1px solid var(--card-border, var(--border, rgba(255, 255, 255, 0.1)));
}
.tcard--flat .tcard__section--error {
  background: transparent;
}
.tcard--flat .tcard__pre {
  margin-top: 4px;
  max-height: 200px;
}
.tcard--flat .tcard__pending {
  padding: 0 0 4px 12px;
  font-size: var(--fs-xs, 12px);
}

@media (prefers-reduced-motion: reduce) {
  .tcard__dot--pulse,
  .tcard__bar i,
  .tcard__chevron {
    animation: none;
    transition: none;
  }
}
</style>
