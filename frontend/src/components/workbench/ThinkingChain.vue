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

/** 用户是否手动点过折叠头（手动后不再自动收起，避免打断阅读） */
const user_toggled = ref(false)
function toggle_expanded(): void {
  user_toggled.value = true
  expanded.value = !expanded.value
}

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
// 同时：进行中自动展开、完成后自动收起（参考 DeepSeek；用户手动操作过则不再自动切换）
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
    if (!user_toggled.value) {
      expanded.value = v
    }
  },
  { immediate: true }
)

onBeforeUnmount(stop_timer)
</script>

<template>
  <section class="tc" :class="{ 'is-thinking': is_thinking, 'is-expanded': expanded }">
    <!-- 折叠头：参考 DeepSeek 的紧凑样式（灰色小字 + 箭头，无卡片边框） -->
    <button
      type="button"
      class="tc__header"
      :aria-expanded="expanded"
      @click="toggle_expanded"
    >
      <span class="tc__arrow" :class="{ 'is-collapsed': !expanded }" aria-hidden="true">
        <svg viewBox="0 0 12 12" width="10" height="10" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
          <path d="M3 4.5 6 7.5 9 4.5" />
        </svg>
      </span>
      <span v-if="is_thinking" class="tc__pulse" aria-hidden="true" />
      <span class="tc__label">{{ is_thinking ? '思考中' : '已深度思考' }}</span>
      <span class="tc__time">（用时 {{ elapsed }} 秒）</span>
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
/* 参考 DeepSeek：无白底卡片、不居中、跟随主题变量，作为助手消息上方的紧凑区块 */
.tc {
  --tc-node-active: var(--accent);
  --tc-node-default: var(--text-4);
  --tc-text-primary: var(--text);
  --tc-text-secondary: var(--text-2);
  --tc-text-muted: var(--text-3);
  --tc-text-link: var(--accent);
  --tc-border-light: var(--border);
  --tc-border-medium: var(--border-strong);
  --tc-node-hollow-border: var(--border-strong);
  --tc-tag-bg: var(--surface-2);
  --tc-tag-border: var(--border);
  --tc-tag-text: var(--text-2);
  --tc-rail: var(--border-strong);

  width: 100%;
  box-sizing: border-box;
  padding: 0;
  background: transparent;
  font-size: var(--fs-sm);
  line-height: var(--lh-tight);
  color: var(--tc-text-secondary);
  text-align: left;
}

/* 折叠头：一行灰色小字，hover 才略微加深 */
.tc__header {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-1) var(--sp-2) var(--sp-1) var(--sp-1);
  margin-left: calc(var(--sp-1) * -1);
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  font: inherit;
  font-size: var(--fs-sm);
  color: var(--tc-text-muted);
  cursor: pointer;
  text-align: left;
  transition: background 140ms ease, color 140ms ease;
}
.tc__header:hover {
  background: var(--surface-2, rgba(127, 127, 127, 0.1));
  color: var(--tc-text-secondary);
}
.tc__arrow {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  color: var(--tc-text-muted);
  transition: transform 180ms ease;
}
.tc__arrow.is-collapsed {
  transform: rotate(-90deg);
}
.tc__label {
  font-size: var(--fs-sm);
}
.tc__time {
  font-size: var(--fs-xs);
  color: var(--tc-text-muted);
  opacity: 0.9;
}

/* 进行中的呼吸点（替代整块卡片的高亮） */
.tc__pulse {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--tc-node-active);
  animation: tc-pulse 1.2s ease-in-out infinite;
}
@keyframes tc-pulse {
  0%, 100% { opacity: 0.35; transform: scale(0.85); }
  50% { opacity: 1; transform: scale(1); }
}

/* 时间线折叠：grid-template-rows 0fr↔1fr，不是 max-height 猜一个够大的值。
 * max-height: 1600px 的动画时长是假的 —— 真实内容远短于 1600px 时，
 * 视觉上早就收完了，transition 还在跑；内容超过 1600px 时又收不干净。 */
.tc__timeline {
  display: grid;
  grid-template-rows: 1fr;
  opacity: 1;
  transition:
    grid-template-rows 260ms var(--ease-over),
    opacity 180ms var(--ease-out);
  padding-left: var(--sp-1);
}
.tc__timeline.is-collapsed {
  grid-template-rows: 0fr;
  opacity: 0;
}
.tc__track {
  min-height: 0;
  overflow: hidden;
  padding: var(--sp-1) 0 2px var(--sp-2);
  border-left: 1px solid var(--tc-border-light);
  margin-left: var(--sp-1);
}

@media (prefers-reduced-motion: reduce) {
  .tc__timeline,
  .tc__arrow {
    transition: none;
  }
  .tc__pulse {
    animation: none;
    opacity: 1;
  }
}
</style>