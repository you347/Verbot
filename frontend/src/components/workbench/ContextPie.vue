<script setup lang="ts">
/**
 * 上下文构成饼图（右栏「上下文」小节）。
 *
 * 真实性约束：后端没有上下文 token 分段埋点，这里只统计**前端真实可见**的字符数
 * （对话消息 / 工具结果 / 工具参数 / 技能名），按字符数近似占比并明确标注，
 * 不伪造 token 数值、不在无数据时渲染空饼。
 */
import { computed } from 'vue'

export interface ContextSlice {
  key: string
  label: string
  chars: number
  color: string
}

const props = defineProps<{
  slices: ContextSlice[]
}>()

const total = computed(() =>
  props.slices.reduce((sum, slice) => sum + Math.max(0, slice.chars), 0)
)

const visible_slices = computed(() =>
  props.slices.filter((slice) => slice.chars > 0)
)

const percent = (chars: number): string => {
  if (total.value <= 0) return '0%'
  const value = (chars / total.value) * 100
  if (value > 0 && value < 1) return '<1%'
  return `${Math.round(value)}%`
}

/** conic-gradient 分段（真实比例；total=0 时整圆为底色） */
const gradient = computed(() => {
  if (total.value <= 0) return 'var(--surface-3, #303030)'
  let cursor = 0
  const stops: string[] = []
  for (const slice of visible_slices.value) {
    const start = cursor
    cursor += (slice.chars / total.value) * 100
    stops.push(`${slice.color} ${start.toFixed(2)}% ${cursor.toFixed(2)}%`)
  }
  return `conic-gradient(${stops.join(', ')})`
})

const total_label = computed(() =>
  total.value >= 10000 ? `${(total.value / 10000).toFixed(1)} 万字符` : `${total.value} 字符`
)
</script>

<template>
  <div class="ctx-pie">
    <div v-if="total > 0" class="ctx-pie__chart-wrap">
      <div class="ctx-pie__chart" :style="{ background: gradient }" role="img" :aria-label="`上下文构成，共 ${total_label}`">
        <div class="ctx-pie__hole">
          <b>{{ total_label }}</b>
          <span>近似总量</span>
        </div>
      </div>
    </div>
    <p v-else class="ctx-pie__empty">暂无可统计的上下文内容</p>

    <ul v-if="visible_slices.length" class="ctx-pie__legend">
      <li v-for="slice in visible_slices" :key="slice.key" class="ctx-pie__item">
        <i class="ctx-pie__dot" :style="{ background: slice.color }" aria-hidden="true" />
        <span class="ctx-pie__label">{{ slice.label }}</span>
        <span class="ctx-pie__pct">{{ percent(slice.chars) }}</span>
        <span class="ctx-pie__chars">{{ slice.chars }} 字符</span>
      </li>
    </ul>
    <p class="ctx-pie__note">按可见文本字符数近似统计（非 token 精确值）</p>
  </div>
</template>

<style scoped>
.ctx-pie {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.ctx-pie__chart-wrap {
  display: flex;
  justify-content: center;
}

.ctx-pie__chart {
  position: relative;
  width: 132px;
  height: 132px;
  border-radius: 50%;
}

.ctx-pie__hole {
  position: absolute;
  inset: 26px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  border-radius: 50%;
  background: var(--bg, #212121);
  text-align: center;
}

.ctx-pie__hole b {
  font-size: 12px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.ctx-pie__hole span {
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.ctx-pie__legend {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.ctx-pie__item {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}

.ctx-pie__dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: 2px;
}

.ctx-pie__label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.ctx-pie__pct {
  flex: none;
  font-variant-numeric: tabular-nums;
  color: var(--text, #ececec);
}

.ctx-pie__chars {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.ctx-pie__empty {
  margin: 0;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}

.ctx-pie__note {
  margin: 0;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  opacity: 0.8;
}
</style>
