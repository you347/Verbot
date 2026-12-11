<script setup lang="ts">
/**
 * 用量与成本（设置型：左侧分组锚点 200px + 右侧单列 max 720）。
 * 依据契约：contracts/openapi/java-api.yaml（usage 段）
 * 数据全部来自 GET /api/v1/usage/summary；不折算金额（本机没有单价表）。
 */
import { computed, onMounted, ref } from 'vue'
import { getUsageSummary, type UsageSummary } from '@/api/usage'
import { getSettings } from '@/api/auth'
import { useAgentStore } from '@/stores/agent'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import SettingsLayout from '@/components/pages/SettingsLayout.vue'

const agent_store = useAgentStore()

const GROUPS = [
  { id: 'overview', label: '概览' },
  { id: 'trend', label: '每日趋势' },
  { id: 'agents', label: '按 Agent' },
  { id: 'models', label: '按模型' }
]

const usage = ref<UsageSummary | null>(null)
const loading = ref(false)
const days = ref(7)
const agent_id = ref<number | null>(null)
const budget = ref<number | null>(null)

const RANGES = [
  { label: '7 天', value: 7 },
  { label: '30 天', value: 30 },
  { label: '90 天', value: 90 }
]

onMounted(async () => {
  await Promise.all([agent_store.fetchAgents().catch(() => undefined), load_budget(), load()])
})

async function load(): Promise<void> {
  loading.value = true
  try {
    usage.value = await getUsageSummary(days.value, agent_id.value ?? undefined)
  } catch {
    // 统一错误提示
  } finally {
    loading.value = false
  }
}

/** 单任务预算来自用户设置；0 / null 表示不限制 */
async function load_budget(): Promise<void> {
  try {
    const settings = await getSettings()
    budget.value = settings.default_token_budget ?? null
  } catch {
    budget.value = null
  }
}

function switch_range(value: number): void {
  if (days.value === value) return
  days.value = value
  void load()
}

/** 千分位 + 紧凑单位：看板上读数要能一眼比大小 */
function fmt_num(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

const total_tokens = computed(() => {
  const t = usage.value?.total
  return (t?.input_tokens ?? 0) + (t?.output_tokens ?? 0)
})

const has_data = computed(() => (usage.value?.total.llm_calls ?? 0) > 0)

/** 补齐窗口内没有数据的日期，趋势线才不会出现「凭空断档」 */
const series = computed(() => {
  const map = new Map((usage.value?.by_day ?? []).map((d) => [d.date, d]))
  const rows: { date: string; label: string; total: number; calls: number }[] = []
  const today = new Date()
  for (let i = days.value - 1; i >= 0; i -= 1) {
    const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - i)
    const key = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(
      d.getDate()
    ).padStart(2, '0')}`
    const hit = map.get(key)
    rows.push({
      date: key,
      label: key.slice(5).replace('-', '/'),
      total: (hit?.input_tokens ?? 0) + (hit?.output_tokens ?? 0),
      calls: hit?.llm_calls ?? 0
    })
  }
  return rows
})

const max_day_total = computed(() => Math.max(1, ...series.value.map((d) => d.total)))

function bar_height(total: number): string {
  if (total <= 0) return '0%'
  return `${Math.max(4, Math.round((total / max_day_total.value) * 100))}%`
}

/* -------- 今日 / 本月：只用窗口内的真实行累加，窗口盖不住本月就如实改称呼 -------- */
const today_total = computed(() => series.value[series.value.length - 1]?.total ?? 0)

const month_key = computed(() => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
})

/** 窗口起点是否已覆盖到本月 1 号 —— 只有覆盖了才敢叫「本月」 */
const covers_month = computed(() => (series.value[0]?.date ?? '') <= `${month_key.value}-01`)

const month_total = computed(() =>
  (usage.value?.by_day ?? [])
    .filter((row) => row.date.startsWith(month_key.value))
    .reduce((sum, row) => sum + row.input_tokens + row.output_tokens, 0)
)

const period_label = computed(() => (covers_month.value ? '本月' : `近 ${days.value} 天`))
const period_total = computed(() => (covers_month.value ? month_total.value : total_tokens.value))

/* -------- 预算条：只拿真实数字算比例，并写清楚柱子量的是什么 -------- */
const avg_call_tokens = computed(() => {
  const calls = usage.value?.total.llm_calls ?? 0
  if (calls <= 0) return 0
  return Math.round(total_tokens.value / calls)
})

const budget_limit = computed(() => (budget.value && budget.value > 0 ? budget.value : null))

const budget_ratio = computed(() => {
  const limit = budget_limit.value
  if (!limit) return 0
  return Math.min(100, Math.round((avg_call_tokens.value / limit) * 100))
})

const input_share = computed(() => {
  const total = total_tokens.value
  if (total <= 0) return 0
  return Math.round(((usage.value?.total.input_tokens ?? 0) / total) * 100)
})

/** 按 Agent 的占比（按总 token 算，不按调用次数 —— 一次长上下文比十次短问答更贵） */
function share(row_tokens: number): string {
  if (total_tokens.value <= 0) return '0%'
  return `${Math.round((row_tokens / total_tokens.value) * 100)}%`
}

function row_tokens(input: number, output: number): number {
  return (input ?? 0) + (output ?? 0)
}
</script>

<template>
  <SettingsLayout
    title="用量与成本"
    :desc="`近 ${days} 天 · 数据来自每次模型调用的 usage 回调`"
    :groups="GROUPS"
    embedded
  >
    <template #actions>
      <el-select
        v-model="agent_id"
        placeholder="全部 Agent"
        clearable
        class="us-select"
        @change="load"
      >
        <el-option
          v-for="agent in agent_store.agents"
          :key="agent.id"
          :label="agent.name"
          :value="agent.id"
        />
      </el-select>
      <div class="us-range">
        <button
          v-for="r in RANGES"
          :key="r.value"
          v-ripple
          type="button"
          class="us-range__btn"
          :class="{ 'is-on': days === r.value }"
          @click="switch_range(r.value)"
        >
          {{ r.label }}
        </button>
      </div>
    </template>

    <Skeleton v-if="loading" type="list" :rows="4" />
    <EmptyState
      v-else-if="!has_data"
      mark="▦"
      title="还没有用量数据"
      desc="每次模型调用都会记一条 token 用量。跑一个任务后，这里会出现趋势与分布"
    />

    <template v-else>
      <!-- ==================== 概览 ==================== -->
      <section id="overview" class="sp-sec">
        <h2 class="sp-sec__title">概览</h2>

        <div class="us-stats">
          <div class="us-stat">
            <span class="us-stat__label">输入 token</span>
            <strong class="us-stat__value">{{ fmt_num(usage?.total.input_tokens) }}</strong>
          </div>
          <div class="us-stat">
            <span class="us-stat__label">输出 token</span>
            <strong class="us-stat__value">{{ fmt_num(usage?.total.output_tokens) }}</strong>
          </div>
          <div class="us-stat">
            <span class="us-stat__label">调用次数</span>
            <strong class="us-stat__value">{{ fmt_num(usage?.total.llm_calls) }}</strong>
          </div>
          <div class="us-stat" :class="{ 'is-warn': (usage?.total.estimated_rows ?? 0) > 0 }">
            <span class="us-stat__label">估算行</span>
            <strong class="us-stat__value">{{ fmt_num(usage?.total.estimated_rows) }}</strong>
            <span class="us-stat__note">
              {{
                (usage?.total.estimated_rows ?? 0) > 0
                  ? '模型未返回 usage，这些行不含 token 数'
                  : '全部为实测值'
              }}
            </span>
          </div>
        </div>

        <div class="us-split">
          <div class="us-split__head">
            <span>输入占 {{ input_share }}%</span>
            <span>输出占 {{ 100 - input_share }}%</span>
          </div>
          <div
            class="us-split__bar"
            :title="`输入 ${fmt_num(usage?.total.input_tokens)} · 输出 ${fmt_num(usage?.total.output_tokens)}`"
          >
            <span class="us-split__fill us-split__fill--in" :style="{ width: `${input_share}%` }" />
            <span
              class="us-split__fill us-split__fill--out"
              :style="{ width: `${100 - input_share}%` }"
            />
          </div>
        </div>

        <div class="us-period">
          <div class="us-period__cell">
            <span class="us-period__label">今日</span>
            <strong class="us-period__value">{{ fmt_num(today_total) }}</strong>
            <span class="us-period__unit">token</span>
          </div>
          <div class="us-period__cell">
            <span class="us-period__label">{{ period_label }}</span>
            <strong class="us-period__value">{{ fmt_num(period_total) }}</strong>
            <span class="us-period__unit">token</span>
          </div>
        </div>
        <p v-if="!covers_month" class="us-note">
          当前窗口只覆盖 {{ days }} 天，尚未覆盖到本月 1 号，因此不写「本月」——改成同口径的「近
          {{ days }} 天」，避免把不完整的区间当整月。
        </p>

        <div class="us-budget">
          <div class="us-budget__head">
            <span class="us-budget__title">预算护栏 · 单任务</span>
            <span class="us-budget__value">
              {{
                budget_limit ? `${fmt_num(budget_limit)} token / 任务` : '未设置（不限制）'
              }}
            </span>
          </div>
          <div
            class="us-budget__bar"
            :title="`平均单次调用 ${fmt_num(avg_call_tokens)} token ÷ 单任务预算 ${fmt_num(budget_limit ?? 0)}`"
          >
            <span class="us-budget__fill" :style="{ width: `${budget_ratio}%` }" />
          </div>
          <p class="us-note">
            <template v-if="budget_limit">
              柱长 = 平均单次调用 {{ fmt_num(avg_call_tokens) }} token ÷ 单任务预算，当前
              {{ budget_ratio }}%。这是新建任务时的护栏，不是本月配额。
            </template>
            <template v-else>
              尚未设置单任务预算 —— 新建任务时不会拦截超额消耗。
              <router-link class="us-link" to="/profile#prefs">去个人中心设置</router-link>
            </template>
          </p>
        </div>
      </section>

      <!-- ==================== 每日趋势 ==================== -->
      <section id="trend" class="sp-sec">
        <h2 class="sp-sec__title">每日趋势</h2>
        <div class="us-block__head">
          <span class="us-block__hint">近 {{ days }} 天</span>
          <span class="us-block__hint">峰值 {{ fmt_num(max_day_total) }}</span>
        </div>
        <div class="us-chart">
          <div v-for="d in series" :key="d.date" class="us-chart__col">
            <div class="us-chart__track">
              <div
                class="us-chart__bar"
                :style="{ height: bar_height(d.total) }"
                :title="`${d.date} · ${fmt_num(d.total)} token · ${d.calls} 次调用`"
              />
            </div>
            <span class="us-chart__label">{{ d.label }}</span>
          </div>
        </div>
      </section>

      <!-- ==================== 按 Agent ==================== -->
      <section id="agents" class="sp-sec">
        <h2 class="sp-sec__title">按 Agent</h2>
        <div class="us-block__head">
          <span class="us-block__hint">{{ usage?.by_agent.length ?? 0 }} 个</span>
        </div>
        <div class="us-table">
          <div class="us-table__head">
            <span>Agent</span>
            <span>输入</span>
            <span>输出</span>
            <span>调用</span>
            <span>占比</span>
          </div>
          <div v-for="row in usage?.by_agent" :key="row.agent_id ?? row.agent_name" class="us-table__row">
            <span class="us-table__name">{{ row.agent_name }}</span>
            <span class="us-num">{{ fmt_num(row.input_tokens) }}</span>
            <span class="us-num">{{ fmt_num(row.output_tokens) }}</span>
            <span class="us-num">{{ fmt_num(row.llm_calls) }}</span>
            <span class="us-share">
              <span class="us-share__bar">
                <span
                  class="us-share__fill"
                  :style="{ width: share(row_tokens(row.input_tokens, row.output_tokens)) }"
                />
              </span>
              <span class="us-share__num">
                {{ share(row_tokens(row.input_tokens, row.output_tokens)) }}
              </span>
            </span>
          </div>
        </div>
      </section>

      <!-- ==================== 按模型 ==================== -->
      <section id="models" class="sp-sec">
        <h2 class="sp-sec__title">按模型</h2>
        <div class="us-block__head">
          <span class="us-block__hint">{{ usage?.by_model.length ?? 0 }} 个</span>
        </div>
        <div class="us-table us-table--model">
          <div class="us-table__head">
            <span>模型</span>
            <span>输入</span>
            <span>输出</span>
            <span>调用</span>
          </div>
          <div v-for="row in usage?.by_model" :key="row.model_name" class="us-table__row">
            <span class="us-table__name">{{ row.model_name }}</span>
            <span class="us-num">{{ fmt_num(row.input_tokens) }}</span>
            <span class="us-num">{{ fmt_num(row.output_tokens) }}</span>
            <span class="us-num">{{ fmt_num(row.llm_calls) }}</span>
          </div>
        </div>
        <p class="us-note">
          未折算金额：本机没有维护各模型单价表，任何「估算成本」都会是编的。要看钱，先补一张价格表。
        </p>
      </section>
    </template>
  </SettingsLayout>
</template>

<style scoped>
/* ============ 分组 ============ */
.sp-sec {
  display: flex;
  flex-direction: column;
  gap: 12px;
  scroll-margin-top: 16px;
}
.sp-sec__title {
  margin: 0;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 13px;
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--text-3, #9b9b9b);
}

/* ============ 标题区操作 ============ */
.us-select {
  width: 160px;
}
:deep(.pg-head__actions .el-select__wrapper) {
  min-height: 36px;
  border-radius: var(--radius-md, 8px);
}
:deep(.pg-head__actions .el-select__placeholder) {
  font-size: 13px;
}
.us-range {
  display: inline-flex;
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
}
.us-range__btn {
  height: 30px;
  padding: 0 12px;
  border: none;
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  transition:
    color var(--dur-fast, 110ms) var(--ease-out, ease),
    background var(--dur-fast, 110ms) var(--ease-out, ease);
}
.us-range__btn:hover {
  color: var(--text, #ececec);
}
.us-range__btn.is-on {
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
  font-weight: 600;
}

/* ============ 四读数 ============ */
.us-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}
.us-stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  min-width: 0;
}
.us-stat__label {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.us-stat__value {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 20px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}
.us-stat__note {
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}
.us-stat.is-warn .us-stat__value {
  color: var(--st-waiting, #d0a215);
}

/* ============ 输入/输出 构成条 ============ */
.us-split {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.us-split__head {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.us-split__bar {
  display: flex;
  height: 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #333333);
  overflow: hidden;
}
.us-split__fill {
  display: block;
  height: 100%;
}
.us-split__fill--in {
  background: var(--accent, #ececec);
}
.us-split__fill--out {
  background: color-mix(in srgb, var(--accent, #ececec) 38%, transparent);
}

/* ============ 今日 / 本月 ============ */
.us-period {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}
.us-period__cell {
  display: flex;
  align-items: baseline;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  min-width: 0;
}
.us-period__label {
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
.us-period__value {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 18px;
  font-weight: 600;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}
.us-period__unit {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* ============ 预算条 ============ */
.us-budget {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
}
.us-budget__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.us-budget__title {
  font-size: 13px;
  font-weight: 500;
  color: var(--text, #ececec);
}
.us-budget__value {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 13px;
  color: var(--text-2, #5d5d5d);
  font-variant-numeric: tabular-nums;
}
.us-budget__bar {
  height: 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #333333);
  overflow: hidden;
}
.us-budget__fill {
  display: block;
  height: 100%;
  min-width: 0;
  border-radius: var(--radius-pill, 999px);
  background: var(--accent, #ececec);
  transition: width var(--dur-mid, 190ms) var(--ease-out, ease);
}

/* ============ 提示 ============ */
.us-note {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}
.us-link {
  color: var(--accent-text, #ececec);
  text-decoration: underline;
  text-underline-offset: 2px;
}

/* ============ 区块头 ============ */
.us-block__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.us-block__hint {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* ============ 柱状图：纯 flex，避免为一个简单趋势引入图表库 ============ */
.us-chart {
  display: flex;
  align-items: flex-end;
  gap: 4px;
  height: 132px;
  padding: 0 0 2px;
  box-shadow: inset 0 -1px 0 var(--border, rgba(255, 255, 255, 0.1));
}
.us-chart__col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  gap: 4px;
  height: 100%;
}
.us-chart__track {
  flex: 1;
  display: flex;
  align-items: flex-end;
  border-radius: var(--radius-xs, 4px);
  overflow: hidden;
}
.us-chart__bar {
  width: 100%;
  border-radius: var(--radius-xs, 4px) var(--radius-xs, 4px) 0 0;
  background: color-mix(in srgb, var(--accent, #ececec) 68%, transparent);
  transition: background var(--dur-fast, 110ms) var(--ease-out, ease);
}
.us-chart__col:hover .us-chart__bar {
  background: var(--accent, #ececec);
}
.us-chart__label {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  text-align: center;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
}

/* ============ 表格：发丝线分隔，数字右对齐等宽 ============ */
.us-table {
  width: 100%;
}
.us-table__head,
.us-table__row {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) repeat(3, minmax(56px, 0.7fr)) minmax(88px, 1fr);
  align-items: center;
  gap: 12px;
  padding: 8px 0;
}
.us-table--model .us-table__head,
.us-table--model .us-table__row {
  grid-template-columns: minmax(0, 1.6fr) repeat(3, minmax(56px, 0.7fr));
}
.us-table__head {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.us-table__head span:not(:first-child),
.us-table__row span:not(:first-child) {
  text-align: right;
}
.us-table__row {
  font-size: 13px;
  color: var(--text-2, #5d5d5d);
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.us-table__row:hover {
  background: var(--surface-hover, #2f2f2f);
}
.us-table__name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text, #ececec);
}
.us-num {
  font-family: var(--font-mono, ui-monospace, monospace);
  font-variant-numeric: tabular-nums;
}
.us-share {
  display: flex;
  align-items: center;
  gap: 8px;
  justify-content: flex-end;
}
.us-share__bar {
  flex: 1;
  max-width: 64px;
  height: 4px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #333333);
  overflow: hidden;
}
.us-share__fill {
  display: block;
  height: 100%;
  border-radius: var(--radius-pill, 999px);
  background: var(--accent, #ececec);
}
.us-share__num {
  flex: none;
  font-family: var(--font-mono, ui-monospace, monospace);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

@media (max-width: 720px) {
  .us-stats,
  .us-period {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .us-table__head,
  .us-table__row {
    grid-template-columns: minmax(0, 1.4fr) repeat(2, minmax(48px, 0.7fr));
  }
  .us-table__head span:nth-child(3),
  .us-table__row span:nth-child(3) {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .us-range__btn,
  .us-chart__bar,
  .us-budget__fill {
    transition: none;
  }
}
</style>