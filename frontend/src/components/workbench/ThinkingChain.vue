<script setup lang="ts">
/**
 * 本文件用途：L2 过程时间轴（宁简勿繁）—— 流式时给阶段标签，完成后收拢为一行。
 * 依据：thinking-chain-spec.md §2（头部）/ §3（时间线）/ §5（状态）/ §7.1（折叠）。
 * 形态要求（02 任务书 B3）：
 *   - 流式时头部显示真实阶段标签（「正在规划」/「正在调用 file_read」），不是空转的「思考中」；
 *   - 完成后自动收拢为一行「已完成 N 步 · 用时 Xs」，可点开；
 *   - 失败步骤不允许被折进去：只要存在失败，就保持展开并写明失败数。
 * 真实性约束：N / 用时 / 阶段全部来自传入的真实步骤与耗时；本组件不取数、不造数。
 * 计时说明：不做秒表自增（那是用定时器"演"进度）；「用时」只取真实 duration_ms 汇总。
 */
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import ThinkingStepItem from './ThinkingStepItem.vue'
import OrbThinking from '@/components/effects/OrbThinking.vue'
import type { ThinkingStep } from './thinkingChain.types'

/**
 * 进行中活动指示器（LeiBox ai-generating 点阵的紧凑适配版，见 components/leibox/ai-generating/）。
 * 异步懒加载：动画代码不进首屏主包；加载中/失败时渲染为空，不影响思考链自身的文案与渲染。
 */
const AgentActivityDots = defineAsyncComponent(
  () => import('@/components/leibox/ai-generating/AgentActivityDots.vue')
)

const props = withDefaults(
  defineProps<{
    /** 时间线步骤（分层，顶层为 root steps） */
    steps: ThinkingStep[]
    /** 是否思考进行中（true 显示真实阶段标签并展开） */
    is_thinking?: boolean
    /** 基础耗时（秒，由真实 duration_ms 汇总） */
    duration?: number
    /** 任务态阶段标签（如「正在规划」；由父级按真实任务状态传入） */
    phase_label?: string
    /**
     * 嵌入模式：只渲染步骤轨道，不渲染自己的折叠头。
     * 供执行树（ExecutionTree）把思考过程作为 L2 组体时使用 —— 组头由执行树统一负责。
     */
    embedded?: boolean
  }>(),
  { is_thinking: false, duration: 0, phase_label: '', embedded: false }
)

/** 折叠/展开（spec §7.1）；支持 v-model:expanded 双向绑定 */
const expanded = defineModel<boolean>('expanded', { default: true })

/** 用户是否手动点过折叠头（手动后不再自动切换，避免打断阅读） */
const user_toggled = ref(false)
function toggle_expanded(): void {
  user_toggled.value = true
  expanded.value = !expanded.value
}

/** 展平全部节点（含子步骤），用于计数与找当前步 */
function flatten(list: ThinkingStep[]): ThinkingStep[] {
  const out: ThinkingStep[] = []
  const walk = (nodes: ThinkingStep[]): void => {
    for (const node of nodes) {
      out.push(node)
      if (node.children?.length) walk(node.children)
    }
  }
  walk(list)
  return out
}

const flat = computed(() => flatten(props.steps))

/** 总步数（真实节点数） */
const total_count = computed(() => flat.value.length)

/** 已完成步数 */
const done_count = computed(
  () => flat.value.filter((s) => s.status === 'completed').length
)

/** 失败步数（失败必须外露） */
const failed_count = computed(() => flat.value.filter((s) => s.status === 'failed').length)

/** 当前执行中的步骤（真实数据；用于阶段标签） */
const active_step = computed(() => flat.value.find((s) => s.status === 'active') ?? null)

/**
 * 头部阶段标签：
 *   进行中 → 父级给的「正在规划」，否则「正在调用 {tool}」/「正在执行」；
 *   已完成 → 「已完成 N 步」。
 */
const head_label = computed(() => {
  if (props.is_thinking) {
    if (props.phase_label) return props.phase_label
    const active = active_step.value
    if (active?.tool_name) return `正在调用 ${active.tool_name}`
    return '正在思考'
  }
  if (failed_count.value > 0 && done_count.value === 0) return '思考失败'
  return `已思考 ${done_count.value} 步`
})

/** 头部右侧读数：失败数优先外露，其次用时 */
const head_meta = computed(() => {
  const parts: string[] = []
  if (failed_count.value > 0) parts.push(`${failed_count.value} 步失败`)
  if (props.is_thinking && total_count.value > 0) {
    parts.push(`${done_count.value}/${total_count.value} 步`)
  }
  if (props.duration > 0) parts.push(`用时 ${props.duration}s`)
  return parts.join(' · ')
})

/** OrbThinking 状态：当前工具名/阶段标签映射；只在 is_thinking 时有意义 */
const orb_state = computed<'working' | 'searching' | 'solving' | 'connecting'>(
  () => {
    const tool = String(active_step.value?.tool_name ?? '').toLowerCase()
    if (tool.includes('search') || tool.includes('browse') || tool.includes('搜索')) {
      return 'searching'
    }
    const phase = String(props.phase_label ?? '')
    if (phase.includes('规划')) return 'solving'
    if (phase.includes('重试')) return 'connecting'
    return 'working'
  }
)
const orb_failed = ref(false)

/** 失败时不允许自动收起 */
const has_failure = computed(() => failed_count.value > 0)

/** 是否存在可展开的详细思考（真实 TaskStep.output_result） */
const has_details = computed(() => flat.value.some((step) => !!step.detail))

/** 一键展开/收起全部思考全文 */
const details_open = ref(false)
function toggle_details(): void {
  details_open.value = !details_open.value
}

// 进行中自动展开；完成后自动收起；存在失败则保持展开（用户手动操作过则不再自动切换）
// 嵌入模式由执行树的 L2 组头控制折叠，本组件不再自行切换。
watch(
  () => [props.is_thinking, has_failure.value] as const,
  ([thinking, failure]) => {
    if (props.embedded || user_toggled.value) return
    expanded.value = thinking || failure
  },
  { immediate: true }
)
</script>

<template>
  <section
    class="chain"
    :class="{
      'is-thinking': is_thinking,
      'is-expanded': expanded,
      'is-failed': has_failure,
      'chain--embedded': embedded
    }"
  >
    <!-- 折叠头：一行小字 + 箭头，无卡片边框（嵌入模式由执行树的组头承担） -->
    <button
      v-if="!embedded"
      type="button"
      class="chain__head"
      :aria-expanded="expanded"
      @click="toggle_expanded"
    >
      <svg class="chain__arrow" :class="{ 'is-collapsed': !expanded }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <path d="m6 9 6 6 6-6" />
      </svg>
      <OrbThinking
        v-if="is_thinking && !orb_failed"
        class="chain__activity"
        :state="orb_state"
        :size="20"
        @error="orb_failed = true"
      />
      <AgentActivityDots
        v-else-if="is_thinking && orb_failed"
        class="chain__activity"
        :size="30"
      />
      <span class="chain__label">{{ head_label }}</span>
      <span v-if="head_meta" class="chain__meta">{{ head_meta }}</span>
      <span
        v-if="has_details"
        class="chain__details-toggle"
        role="button"
        tabindex="0"
        :aria-pressed="details_open"
        @click.stop="toggle_details"
        @keydown.enter.stop="toggle_details"
      >
        {{ details_open ? '收起思考' : '展开思考' }}
      </span>
    </button>

    <!-- 时间线（可折叠；嵌入模式恒展开） -->
    <div class="chain__timeline" :class="{ 'is-collapsed': !embedded && !expanded }">
      <div class="chain__track">
        <ThinkingStepItem
          v-for="(s, i) in steps"
          :key="s.id"
          :step="s"
          :is_last="i === steps.length - 1"
          :detail_open_all="details_open"
        />
      </div>
    </div>
  </section>
</template>

<style scoped>
.chain {
  --tc-text-muted: var(--text-3, #9b9b9b);
  --tc-rail: var(--border, rgba(255, 255, 255, 0.1));

  width: 100%;
  box-sizing: border-box;
  padding: 0;
  background: transparent;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-2, #b4b4b4);
  text-align: left;
}

/* 折叠头：一行灰色小字，hover 才略微加深 */
.chain__head {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px 4px 4px;
  margin-left: -4px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font: inherit;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
  text-align: left;
  transition: background 120ms ease, color 120ms ease;
}
.chain__head:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text-2, #b4b4b4);
}
.chain__arrow {
  display: inline-flex;
  flex: none;
  color: currentColor;
  transition: transform 180ms ease;
}
.chain__arrow.is-collapsed {
  transform: rotate(-90deg);
}
.chain__label {
  font-size: 13px;
  line-height: 20px;
}
.chain__meta {
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3, #9b9b9b);
  opacity: 0.9;
}
/* 一键展开/收起思考全文（真实 output_result） */
.chain__details-toggle {
  margin-left: 2px;
  padding: 0 6px;
  border-radius: 5px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}
.chain__details-toggle:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text-2, #b4b4b4);
}
.chain.is-failed .chain__label,
.chain.is-failed .chain__meta {
  color: var(--st-error, #ff5a47);
}

/* 进行中的活动点阵：颜色取运行态令牌，随主题亮暗切换（点间明暗由组件内部 opacity/scale 完成） */
.chain__activity {
  color: var(--st-running, #2fd08a);
  opacity: 0.92;
}

/* 时间线折叠：grid-template-rows 0fr↔1fr，收起高度严格等于内容高度 */
.chain__timeline {
  display: grid;
  grid-template-rows: 1fr;
  opacity: 1;
  transition:
    grid-template-rows 240ms cubic-bezier(0.1, 0.9, 0.2, 1),
    opacity 180ms ease;
}
.chain__timeline.is-collapsed {
  grid-template-rows: 0fr;
  opacity: 0;
}
.chain__track {
  min-height: 0;
  overflow: hidden;
  padding: 8px 0 4px 8px;
}

/* 嵌入模式：作为执行树的 L2 组体，缩进与折叠交给外层，本组件只出步骤轨道 */
.chain--embedded {
  font-size: var(--fs-xs, 12px);
}
.chain--embedded .chain__track {
  padding: 0;
}

@media (prefers-reduced-motion: reduce) {
  .chain__timeline,
  .chain__arrow {
    transition: none;
  }
}
</style>
