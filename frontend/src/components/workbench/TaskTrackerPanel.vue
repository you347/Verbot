<script setup lang="ts">
/**
 * 本文件用途：右侧任务追踪面板（360px）—— L4 产物层：步骤统计 / 产出文件 / 预算 / 操作区。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml#TaskDetail（steps / token_budget / tokens_used / budget_exceeded /
 *     result_summary / error_message / plan_steps）
 *   - contracts/openapi/java-api.yaml#OutputItem（产出文件：file_name / file_type / file_size）
 * 真实性约束：
 *   - 所有计数、进度、预算均来自真实 TaskDetail / steps / outputs，不用定时器推进；
 *   - `budget_exceeded=true` 直接读字段（不猜 work_report 摘要），红条 + 固定文案；
 *   - 产出列表来自 `GET /api/v1/outputs` 按 task_id 过滤，空就是空（不造条目）；
 *   - 改计划入口只在 planning 态可用；接口未就绪时由弹窗提示「该功能尚未开放」，不伪造成功。
 */
import { computed } from 'vue'
import { format_datetime } from '@/utils/format'
import type { OutputItem } from '@/api/resource'
import type { WorkbenchStep, WorkbenchTaskHeader } from './types'

const props = withDefaults(
  defineProps<{
    /** 当前任务（null = 空态） */
    task?: WorkbenchTaskHeader | null
    /** 当前任务执行步骤（真实 TaskDetail.steps） */
    steps?: WorkbenchStep[]
    /** 当前任务的产出文件（真实 GET /outputs 按 task_id 过滤） */
    outputs?: OutputItem[]
    /** 产出列表加载失败信息（可见，不静默） */
    outputs_error?: string
    /** 停止的两个瞬间 */
    stop_phase?: 'idle' | 'requested' | 'stopped' | 'failed'
    /** 是否可停止 / 可重试 */
    can_stop?: boolean
    can_retry?: boolean
    /** <1080px 时以抽屉形态出现（加遮罩由父级负责） */
    overlay?: boolean
    loading?: boolean
  }>(),
  {
    task: null,
    steps: () => [],
    outputs: () => [],
    outputs_error: '',
    stop_phase: 'idle',
    can_stop: false,
    can_retry: false,
    overlay: false,
    loading: false
  }
)

const emit = defineEmits<{
  stop: []
  retry: []
  edit_plan: []
  preview: [output: OutputItem]
  close: []
}>()

/* ------------------------------ 步骤统计 ------------------------------ */

const total = computed(() => props.steps.length)
const done_count = computed(() => props.steps.filter((s) => String(s.status) === 'done').length)
const skipped_count = computed(
  () => props.steps.filter((s) => String(s.status) === 'skipped').length
)
const failed_count = computed(
  () => props.steps.filter((s) => ['error', 'failed'].includes(String(s.status))).length
)
const active_count = computed(
  () =>
    props.steps.filter((s) => ['executing', 'running', 'pending'].includes(String(s.status)))
      .length
)

/** 已收口步数（完成 + 跳过）；宽度由真实计数得出，不是计时器动画 */
const settled = computed(() => done_count.value + skipped_count.value)
const settled_pct = computed(() =>
  total.value > 0 ? Math.round((settled.value / total.value) * 100) : 0
)

/* ------------------------------ 预算 ------------------------------ */

const budget_limit = computed(() => Number(props.task?.token_budget ?? 0))
const tokens_used = computed(() => Number(props.task?.tokens_used ?? 0))
const budget_pct = computed(() => {
  if (!budget_limit.value || budget_limit.value <= 0) return 0
  return Math.min(100, Math.round((tokens_used.value / budget_limit.value) * 100))
})
const budget_over = computed(
  () => props.task?.budget_exceeded === true || (budget_limit.value > 0 && budget_pct.value >= 100)
)

/** token 读数：过万折成 k */
function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

/* ------------------------------ 产出 ------------------------------ */

/** 文件大小读数（真实 file_size；null 不显示） */
function fmt_size(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return ''
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`
  return `${bytes} B`
}

/* ------------------------------ 操作 ------------------------------ */

const status = computed(() => String(props.task?.status ?? ''))

/** 改计划只在 planning 态可用（契约硬约束：仅 planning 可改） */
const plan_editable = computed(() => status.value === 'planning')

const stop_text = computed(() => {
  if (props.stop_phase === 'requested') return '停止请求已发出…'
  if (props.stop_phase === 'failed') return '停止失败，可重试'
  return '停止任务'
})
</script>

<template>
  <aside class="tracker" :class="{ 'is-overlay': overlay }">
    <header class="tracker__head">
      <span class="tracker__title">任务追踪</span>
      <button
        v-if="overlay"
        type="button"
        class="tracker__close"
        aria-label="关闭任务追踪"
        @click="emit('close')"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
          <path d="m6 6 12 12M18 6 6 18" />
        </svg>
      </button>
    </header>

    <div class="tracker__scroll">
      <div v-if="loading" class="tracker__hint">加载中…</div>

      <!-- 无任务：明确的空态 -->
      <div v-else-if="!task" class="tracker__empty">
        <p>尚未选择任务。</p>
        <p class="tracker__empty-sub">选择或创建一个任务后，这里显示步骤、产出与预算。</p>
      </div>

      <template v-else>
        <!-- 任务信息 -->
        <section class="sect">
          <h3 class="sect__title">任务</h3>
          <dl class="kv">
            <div>
              <dt>Agent</dt>
              <dd>{{ task.agent_name || '—' }}</dd>
            </div>
            <div>
              <dt>模式</dt>
              <dd>{{ task.command_mode === 'plan' ? '计划优先' : '自主完成' }}</dd>
            </div>
            <div class="kv__wide">
              <dt>工作区</dt>
              <dd class="mono" :title="task.workspace_path || '未设置'">{{ task.workspace_path || '未设置' }}</dd>
            </div>
            <div>
              <dt>开始</dt>
              <dd>{{ format_datetime(task.started_at, '—') }}</dd>
            </div>
            <div>
              <dt>完成</dt>
              <dd>{{ format_datetime(task.completed_at, '—') }}</dd>
            </div>
          </dl>
        </section>

        <!-- 步骤统计：成功 / 跳过 / 失败（真实计数） -->
        <section class="sect">
          <h3 class="sect__title">
            步骤统计
            <span class="sect__hint">{{ total }} 步</span>
          </h3>
          <div class="stats">
            <div class="stat">
              <b>{{ done_count }}</b>
              <span>成功</span>
            </div>
            <div class="stat">
              <b>{{ skipped_count }}</b>
              <span>跳过</span>
            </div>
            <div class="stat" :class="{ 'is-error': failed_count > 0 }">
              <b>{{ failed_count }}</b>
              <span>失败</span>
            </div>
            <div class="stat">
              <b>{{ active_count }}</b>
              <span>进行中</span>
            </div>
          </div>
          <div class="progress" role="progressbar" :aria-valuenow="settled_pct" aria-valuemin="0" aria-valuemax="100" :aria-label="`已收口 ${settled_pct}%`">
            <i :style="{ width: `${settled_pct}%` }" />
          </div>
          <p class="sect__note">已收口 {{ settled }} / {{ total }} 步 · {{ settled_pct }}%</p>
        </section>

        <!-- 预算：budget_exceeded 直接读字段，红条 + 明确文案 -->
        <section class="sect">
          <h3 class="sect__title">
            预算
            <span class="sect__hint">{{ budget_limit > 0 ? `${budget_pct}%` : '未设置' }}</span>
          </h3>
          <template v-if="budget_limit > 0">
            <div class="budget" :class="{ 'is-over': budget_over }">
              <i :style="{ width: `${budget_pct}%` }" />
            </div>
            <p class="sect__note">
              {{ fmt_tokens(tokens_used) }} / {{ fmt_tokens(budget_limit) }} tokens
            </p>
            <p v-if="budget_over" class="alert">
              {{ task.budget_exceeded === true ? '预算已用尽，无法在此续跑' : '已触及预算上限（100%）' }}
            </p>
            <p v-else-if="budget_pct >= 80" class="warn">已用超过 80%，接近上限。</p>
          </template>
          <p v-else class="sect__note">该任务未设置 token 预算（null = 不限制）。</p>
        </section>

        <!-- 产出文件：来自 GET /outputs，按 task_id 过滤；点开用 OutputPreview（只读引用） -->
        <section class="sect">
          <h3 class="sect__title">
            产出文件
            <span class="sect__hint">{{ outputs.length }} 个</span>
          </h3>
          <div v-if="outputs_error" class="alert">{{ outputs_error }}</div>
          <div v-else-if="!outputs.length" class="sect__note">本次任务尚未产生文件。</div>
          <ul v-else class="files">
            <li v-for="o in outputs" :key="o.id">
              <button type="button" class="file" :title="o.file_name" @click="emit('preview', o)">
                <span class="file__type">{{ o.file_type || 'file' }}</span>
                <span class="file__name">{{ o.file_name }}</span>
                <span v-if="o.file_size" class="file__size">{{ fmt_size(o.file_size) }}</span>
              </button>
            </li>
          </ul>
        </section>

        <!-- 操作区 -->
        <section class="sect sect--acts">
          <h3 class="sect__title">操作</h3>
          <div class="acts">
            <button
              v-if="can_stop"
              type="button"
              class="act act--danger"
              :disabled="stop_phase === 'requested'"
              @click="emit('stop')"
            >
              {{ stop_text }}
            </button>
            <button v-if="can_retry" type="button" class="act" @click="emit('retry')">重试任务</button>
            <button
              type="button"
              class="act"
              :disabled="!plan_editable"
              :title="plan_editable ? '修改计划步骤' : '仅 planning 状态可改计划'"
              @click="emit('edit_plan')"
            >
              改计划
            </button>
          </div>
          <p class="sect__note">
            {{ plan_editable ? '计划尚未开始执行，可修改后再确认。' : '计划一旦开始执行即锁定。' }}
          </p>
        </section>
      </template>
    </div>
  </aside>
</template>

<style scoped>
/* 360px 的 L4 面板：独立滚动，块与块之间用发丝线分隔（不堆卡片） */
.tracker {
  width: 360px;
  flex: none;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg, #212121);
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.tracker.is-overlay {
  height: 100%;
  box-shadow: var(--shadow-lg, 0 12px 32px rgba(0, 0, 0, 0.4));
}

.tracker__head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: var(--topbar-h, 52px);
  padding: 0 12px 0 16px;
}
.tracker__title {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-2, #b4b4b4);
}
.tracker__close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}
.tracker__close:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}

.tracker__scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 0 16px 20px;
}

.tracker__hint {
  padding: 8px 0;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
.tracker__empty {
  padding: 24px 0;
  text-align: center;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}
.tracker__empty-sub {
  margin-top: 6px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  line-height: 1.6;
}

/* 分区：标题 12px + 顶部发丝线 */
.sect {
  padding: 14px 0;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.sect__title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin: 0 0 10px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}
.sect__hint {
  font-size: 12px;
  font-weight: 400;
  color: var(--text-3, #9b9b9b);
}
.sect__note {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}

/* 键值表 */
.kv {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 12px;
  margin: 0;
}
.kv > div {
  min-width: 0;
}
.kv__wide {
  grid-column: 1 / -1;
}
.kv dt {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.kv dd {
  margin: 2px 0 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text, #ececec);
}
.mono {
  font-family: var(--font-mono);
  font-size: 12px;
}

/* 步骤统计：4 格数字 */
.stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
}
.stat {
  padding: 8px;
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
  text-align: center;
}
.stat b {
  display: block;
  font-size: 16px;
  font-weight: 600;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}
.stat span {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.stat.is-error b {
  color: var(--st-error, #ff5a47);
}

/* 进度：宽度由真实「已收口步数 / 总步数」得出 */
.progress {
  height: 4px;
  margin-top: 10px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.progress i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--accent, #ececec);
}

/* 预算：超限红条 */
.budget {
  height: 6px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.budget i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--accent, #ececec);
}
.budget.is-over i {
  background: var(--st-error, #ff5a47);
}
.alert {
  margin: 8px 0 0;
  padding: 8px 10px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  font-size: 12px;
  line-height: 1.5;
  color: var(--st-error, #ff5a47);
}
.warn {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--st-waiting, #e3a72f);
}

/* 产出文件列表 */
.files {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.file {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 8px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
}
.file:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.file__type {
  flex: none;
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 16px;
  color: var(--text-3, #9b9b9b);
  text-transform: lowercase;
}
.file__name {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text, #ececec);
}
.file__size {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 操作区 */
.acts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.act {
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.act:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.act:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.act--danger {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}
.act--danger:hover:not(:disabled) {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
}

@media (max-width: 1080px) {
  .tracker {
    width: min(360px, 92vw);
  }
}

@media (prefers-reduced-motion: reduce) {
  .act,
  .progress i,
  .budget i,
  .file {
    transition: none;
  }
}
</style>
