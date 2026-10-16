<script setup lang="ts">
/**
 * 本文件用途：AI 思考链可视化组件（时间线 + 折叠头 + 实时计数）。
 * 依据：thinking-chain-spec.md §2（头部）/ §3（时间线）/ §5（状态与动画）/ §7.1（折叠）/ §8（颜色）。
 * 参考结构：spec §12.1（ThinkingChain = Header + Timeline[Track + Step[]]）。
 * 说明：纯表现层组件——`steps` 等全部由外部传入（route A：先用样例数据驱动），组件不取数、不造数；
 *      后端补出分层步骤数据后，仅需把真实数据按其 shape 传入即可，组件零改动。
 */
import { onBeforeUnmount, ref, watch } from 'vue'
import ThinkingStepItem from './ThinkingStepItem.vue'
import type { ThinkingStep } from './thinkingChain.types'

const props = withDefaults(
  defineProps<{
    /** 时间线步骤（分层，顶层为 root steps） */
    steps: ThinkingStep[]
    /** 是否思考进行中（true 显示 “Thinking Ns” 并每秒计数；false 显示 “Thought for Ns”） */
    is_thinking?: boolean
    /** 基础耗时（秒） */
    duration?: number
  }>(),
  { is_thinking: false, duration: 0 }
)

/** 折叠/展开（spec §7.1）；支持 v-model:expanded 双向绑定 */
const expanded = defineModel<boolean>('expanded', { default: true })

/** 时间计数（spec §5.1：每秒更新） */
const elapsed = ref(props.duration)
let timer: number | null = null

function stop_timer(): void {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

function start_timer(): void {
  if (timer !== null) return
  timer = window.setInterval(() => {
    elapsed.value += 1
  }, 1000)
}

// 外部注入的基础耗时变化时同步（计数进行中不打断）
watch(
  () => props.duration,
  (v) => {
    if (timer === null) {
      elapsed.value = v
    }
  }
)

// 思考中 → 从基础耗时起算并每秒计数；完成 → 停止并定格为传入耗时（spec §5.1/§5.2）
watch(
  () => props.is_thinking,
  (v) => {
    if (v) {
      elapsed.value = props.duration
      start_timer()
    } else {
      stop_timer()
      elapsed.value = props.duration
    }
  },
  { immediate: true }
)

onBeforeUnmount(stop_timer)
</script>

<template>
  <section class="tc">
    <!-- 头部：折叠箭头 + 标题 + 时间（spec §2.2） -->
    <button
      type="button"
      class="tc__header"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <span class="tc__arrow" :class="{ 'is-collapsed': !expanded }" aria-hidden="true">
        {{ expanded ? '▼' : '▶' }}
      </span>
      <span class="tc__title">{{ is_thinking ? 'Thinking' : 'Thought for' }}</span>
      <span class="tc__time">{{ elapsed }}s</span>
    </button>

    <!-- 时间线（可折叠） -->
    <div class="tc__timeline" :class="{ 'is-collapsed': !expanded }">
      <div class="tc__track">
        <ThinkingStepItem
          v-for="(s, i) in steps"
          :key="s.id"
          :step="s"
          :is_last="i === steps.length - 1"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
/* 颜色系统（spec §8）作用域内定义，避免污染全局主题 */
.tc {
  --tc-bg-card: #ffffff;
  --tc-bg-hover: #f9fafb;
  --tc-text-primary: #1f2937;
  --tc-text-secondary: #6b7280;
  --tc-text-muted: #9ca3af;
  --tc-text-link: #3b82f6;
  --tc-border-light: #e5e7eb;
  --tc-border-medium: #d1d5db;
  --tc-node-active: #3b82f6;
  --tc-node-default: #9ca3af;
  --tc-node-hollow-border: #d1d5db;
  --tc-tag-bg: #f3f4f6;
  --tc-tag-border: #e5e7eb;
  --tc-tag-text: #374151;
  --tc-rail: #d1d5db;

  max-width: 480px;
  margin: 0 auto;
  box-sizing: border-box;
  padding: 8px 24px 16px;
  background: var(--tc-bg-card);
  border-radius: 12px;
  font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'PingFang SC', 'Microsoft YaHei', sans-serif;
  font-size: 14px;
  line-height: 1.5;
  color: var(--tc-text-primary);
  text-align: left;
}

/* 头部 */
.tc__header {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 10px 0;
  border: none;
  background: transparent;
  font: inherit;
  color: var(--tc-text-primary);
  cursor: pointer;
  text-align: left;
}
.tc__header:hover {
  background: var(--tc-bg-hover);
  border-radius: 8px;
}
.tc__arrow {
  display: inline-flex;
  width: 12px;
  justify-content: center;
  font-size: 9px;
  color: var(--tc-text-muted);
  transition: transform 150ms ease;
}
.tc__arrow.is-collapsed {
  transform: rotate(0deg);
}
.tc__title {
  font-size: 14px;
  font-weight: 500;
  color: var(--tc-text-primary);
}
.tc__time {
  font-size: 12px;
  color: var(--tc-text-muted);
}

/* 时间线 + 折叠动画（spec §11.3） */
.tc__timeline {
  max-height: 1200px;
  opacity: 1;
  overflow: hidden;
  transition: max-height 200ms ease, opacity 200ms ease;
}
.tc__timeline.is-collapsed {
  max-height: 0;
  opacity: 0;
}
.tc__track {
  padding-top: 4px;
}

@media (prefers-reduced-motion: reduce) {
  .tc__timeline,
  .tc__arrow {
    transition: none;
  }
}
</style>