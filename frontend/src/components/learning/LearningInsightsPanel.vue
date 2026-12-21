<script setup lang="ts">
/**
 * 本文件用途：学习适应指标看板（LA-15；挂载在「记忆」页顶部，不新增导航入口）。
 * 数据来源：GET /api/v1/learning/metrics 与 /api/v1/learning/metrics/trends（均为真实接口）。
 * 约束：只展示聚合计数/比率；无样本时显示「—」而非伪造 0%；降级状态原样展示原因与时间。
 */
import { computed, onMounted, ref, watch } from 'vue'
import {
  fetchLearningMetrics,
  fetchLearningTrends,
  type LearningMetricsData,
  type LearningTrendsData
} from '@/api/learning'
import { ApiError } from '@/api/request'

const props = withDefaults(defineProps<{ default_days?: number }>(), { default_days: 14 })

const days = ref<number>(props.default_days === 30 ? 30 : 14)
const metrics = ref<LearningMetricsData | null>(null)
const trends = ref<LearningTrendsData | null>(null)
const loading = ref(false)
const error_text = ref('')

function percent(value: number | null | undefined): string {
  const numeric = typeof value === 'number' && Number.isFinite(value) ? value : 0
  return `${(numeric * 100).toFixed(1)}%`
}

function error_message(error: unknown): string {
  if (error instanceof ApiError) {
    return `学习指标加载失败（${error.code}）：${error.message || '未知原因'}`
  }
  return `学习指标加载失败：${error instanceof Error ? error.message : '未知错误'}`
}

const tiles = computed(() => {
  const m = metrics.value
  if (!m) return []
  return [
    {
      key: 'completion',
      label: '任务完成率',
      value: m.total_tasks > 0 ? percent(m.completion_rate) : '—',
      hint: `完成 ${m.completed_tasks}/${m.total_tasks}`
    },
    {
      key: 'rework',
      label: '返工率',
      value: m.total_tasks > 0 ? percent(m.rework_rate) : '—',
      hint: '同任务重复执行占比'
    },
    {
      key: 'intervention',
      label: '人工介入率',
      value: m.total_tasks > 0 ? percent(m.intervention_rate) : '—',
      hint: '停止/纠正等介入'
    },
    {
      key: 'recall_useful',
      label: '记忆有效率',
      value: m.memory_feedback_count > 0 ? percent(m.memory_recall_useful_rate) : '—',
      hint: `反馈 ${m.memory_feedback_count} 条`
    },
    {
      key: 'contradiction',
      label: '记忆矛盾率',
      value: m.memory_feedback_count > 0 ? percent(m.memory_contradiction_rate) : '—',
      hint: '反向/纠正反馈'
    },
    {
      key: 'skill_adoption',
      label: '技能草案采纳率',
      value: m.skill_draft_total > 0 ? percent(m.skill_draft_adoption_rate) : '—',
      hint: `采纳 ${m.skill_draft_approved}/${m.skill_draft_total}`
    },
    {
      key: 'reflection_cost',
      label: '反思 Token 占比',
      value: m.total_tokens > 0 ? percent(m.reflection_cost_ratio) : '—',
      hint: `${m.reflection_tokens}/${m.total_tokens}`
    }
  ]
})

const has_activity = computed(() =>
  (trends.value?.points ?? []).some((point) => point.total_tasks > 0 || point.feedback_total > 0)
)

function bar_height(rate: number, total: number): string {
  if (total <= 0) return '0%'
  const numeric = Number.isFinite(rate) ? Math.max(0, Math.min(1, rate)) : 0
  return `${Math.max(4, Math.round(numeric * 100))}%`
}

function bar_title(point: {
  date: string
  total_tasks: number
  completed_tasks: number
  completion_rate: number
}): string {
  if (point.total_tasks <= 0) return `${point.date}：无任务`
  return `${point.date}：完成 ${point.completed_tasks}/${point.total_tasks}（${percent(point.completion_rate)}）`
}

async function load(): Promise<void> {
  loading.value = true
  error_text.value = ''
  try {
    const [metrics_data, trends_data] = await Promise.all([
      fetchLearningMetrics(`${days.value}d`),
      fetchLearningTrends(days.value)
    ])
    metrics.value = metrics_data
    trends.value = trends_data
  } catch (error) {
    error_text.value = error_message(error)
  } finally {
    loading.value = false
  }
}

watch(days, () => {
  void load()
})

onMounted(() => {
  void load()
})
</script>

<template>
  <section class="li" data-se-learning-insights aria-label="学习适应指标">
    <div class="li__head">
      <div class="li__title-wrap">
        <span class="li__title">学习适应指标</span>
        <span v-if="trends" class="li__meta num">
          近 {{ trends.days }} 天 · 生成于 {{ trends.generated_at }}
        </span>
      </div>
      <div class="li__actions">
        <select v-model.number="days" class="li__select" aria-label="统计窗口" :disabled="loading">
          <option :value="14">近 14 天</option>
          <option :value="30">近 30 天</option>
        </select>
        <button type="button" class="li__btn" :disabled="loading" @click="load">
          {{ loading ? '加载中…' : '刷新' }}
        </button>
      </div>
    </div>

    <div v-if="trends?.degraded" class="li__degraded" data-se-learning-degraded>
      <b>已自动降级</b>
      <span>
        原因：{{ trends.degrade_reason || '指标异常' }}
        <template v-if="trends.degraded_at"> · 时间：{{ trends.degraded_at }}</template>
      </span>
    </div>

    <div v-if="error_text" class="li__error" data-se-learning-error>
      <span>{{ error_text }}</span>
      <button type="button" class="li__btn" :disabled="loading" @click="load">重试</button>
    </div>

    <template v-else>
      <div v-if="tiles.length" class="li__tiles" data-se-learning-tiles>
        <div v-for="tile in tiles" :key="tile.key" class="li__tile" :data-se-tile="tile.key">
          <span class="li__tile-label">{{ tile.label }}</span>
          <b class="li__tile-value num">{{ tile.value }}</b>
          <span class="li__tile-hint">{{ tile.hint }}</span>
        </div>
      </div>
      <div v-else-if="loading" class="li__loading">正在加载学习指标…</div>
      <div v-else class="li__loading">暂无学习指标数据</div>

      <div v-if="trends" class="li__chart-wrap">
        <div class="li__chart-head">
          <span>每日任务完成率</span>
          <span v-if="!has_activity" class="li__chart-empty">近 {{ trends.days }} 天暂无任务与反馈</span>
        </div>
        <div
          class="li__chart"
          role="img"
          :aria-label="`近 ${trends.days} 天每日任务完成率趋势`"
          data-se-learning-trend
        >
          <div
            v-for="point in trends.points"
            :key="point.date"
            class="li__bar-col"
            :data-date="point.date"
            :title="bar_title(point)"
          >
            <span
              class="li__bar"
              :class="{ 'is-empty': point.total_tasks <= 0 }"
              :style="{ height: bar_height(point.completion_rate, point.total_tasks) }"
            ></span>
          </div>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.li {
  margin-bottom: 16px;
  padding: 14px 16px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-2, rgba(255, 255, 255, 0.02));
}

.li__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}

.li__title-wrap {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}

.li__title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.li__meta {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.li__actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.li__select {
  height: 30px;
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-1, transparent);
  color: var(--text, #ececec);
  font-size: 12px;
}

.li__btn {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  color: var(--text-2, #c3c7d1);
  font-size: 12px;
  cursor: pointer;
}

.li__btn:hover:not(:disabled) {
  background: var(--surface-3, #303030);
  color: var(--text, #ececec);
}

.li__btn:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.li__degraded {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  padding: 8px 12px;
  border: 1px solid color-mix(in srgb, var(--warning, #d7a14a) 45%, transparent);
  border-radius: var(--radius-sm, 6px);
  background: color-mix(in srgb, var(--warning, #d7a14a) 12%, transparent);
  font-size: 12px;
  color: var(--text, #ececec);
}

.li__degraded b {
  color: var(--warning, #d7a14a);
}

.li__error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid color-mix(in srgb, var(--st-error) 40%, transparent);
  border-radius: var(--radius-sm, 6px);
  background: var(--st-error-tint);
  font-size: 13px;
  color: var(--text, #ececec);
}

.li__loading {
  padding: 10px 0;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.li__tiles {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(128px, 1fr));
  gap: 8px;
  margin-bottom: 12px;
}

.li__tile {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-1, rgba(255, 255, 255, 0.015));
}

.li__tile-label {
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.li__tile-value {
  font-size: 17px;
  font-weight: 600;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}

.li__tile-hint {
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.li__chart-wrap {
  padding-top: 6px;
}

.li__chart-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 6px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.li__chart-empty {
  font-size: 11px;
}

.li__chart {
  display: flex;
  align-items: flex-end;
  gap: 2px;
  height: 58px;
  padding: 4px 2px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  overflow-x: auto;
}

.li__bar-col {
  flex: 1 1 0;
  min-width: 4px;
  height: 100%;
  display: flex;
  align-items: flex-end;
}

.li__bar {
  display: block;
  width: 100%;
  border-radius: 2px 2px 0 0;
  background: var(--success, #4ec9b0);
  opacity: 0.85;
}

.li__bar.is-empty {
  background: var(--border-strong, rgba(255, 255, 255, 0.16));
  opacity: 0.5;
}
</style>
