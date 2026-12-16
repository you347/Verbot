<script setup lang="ts">
/**
 * 本文件用途：执行树 —— 渐进式树状思考链（L1 总览 → L2 阶段组 → L3 步骤/工具 → L4 原始输出）。
 * 依据：
 *   - thinking-chain-spec.md（节点形体/标签/嵌套）
 *   - 执行树 L0–L4 规范（左侧引导线、字号阶梯、工具分组计数、失败自动展开、pinned 保护）
 * 数据来源：全部由父级传入（TaskDetail.steps + WS 增量 + 审批/校验投影），本组件不取数、不造数。
 * 折叠规则：
 *   - 运行中展开、完成收起；失败组永不自动收起；
 *   - 用户手动点过展开/收起的节点标记 pinned，后续自动规则不再切换；
 *   - 全部展开/收起同样视为手动操作（pinned）。
 */
import { computed, ref, watch } from 'vue'
import CommandBlock from './CommandBlock.vue'
import ToolCallCard from './ToolCallCard.vue'
import {
  derive_execution_groups,
  derive_phase_label,
  execution_counts,
  is_command_tool,
  is_tool_step,
  summarize_execution_counts
} from './executionTree'
import type { ToolPermissionRequest } from '@/stores/task'
import type { TaskStepVerification } from '@/api/task'
import type { WorkbenchStep } from './types'

/** 工具卡渲染项：步骤 + 对应审批（父级按 tool_call_id / step_order 映射；映射不到为 null） */
export interface ExecutionCard {
  step: WorkbenchStep
  approval: ToolPermissionRequest | null
}

const props = withDefaults(
  defineProps<{
    /** 当前任务执行步骤（TaskDetail.steps，含 input_params / output_result） */
    steps?: WorkbenchStep[]
    /** 工具卡渲染项（含审批徽标；顺序与父级一致） */
    cards?: ExecutionCard[]
    /** 写后校验：step_order → verification（事件未加载时为空 Map） */
    verifications?: Map<number, TaskStepVerification>
    /** 是否仍在执行（驱动 L1 文案与自动展开） */
    is_thinking?: boolean
    /** 父级给出的兜底阶段文案（任务状态为 planning/retrying 时） */
    phase_label?: string
    /** 运行中兜底耗时（秒，父级按 started_at 计算的真实经过时间） */
    duration?: number
    /** 实时进度所在步骤序号 */
    live_step_order?: number | null
    /** 实时进度 0-100 */
    live_progress?: number | null
    /** 步骤总数（真实 TaskDetail.steps.length） */
    total_steps?: number
  }>(),
  {
    steps: () => [],
    cards: () => [],
    verifications: () => new Map(),
    is_thinking: false,
    phase_label: '',
    duration: 0,
    live_step_order: null,
    live_progress: null,
    total_steps: 0
  }
)

/** L2 阶段组（纯派生） */
const groups = computed(() =>
  derive_execution_groups(props.steps, props.cards, props.is_thinking)
)

/** 总步数 / 失败步数（真实计数，用于 L1 meta） */
const total_count = computed(() =>
  groups.value.reduce((sum, group) => sum + group.total_count, 0)
)
const failed_count = computed(() =>
  groups.value.reduce((sum, group) => sum + group.failed_count, 0)
)

/** 总耗时：各步骤 duration_ms 求和；运行中无耗时时用父级真实经过时间兜底 */
const total_duration = computed(() => {
  const sum_ms = props.steps.reduce(
    (sum, step) => sum + (Number.isFinite(step.duration_ms) ? Number(step.duration_ms) : 0),
    0
  )
  if (sum_ms > 0) return Math.round(sum_ms / 1000)
  return props.duration
})

/** 整条执行链的真实工具计数（顶部摘要用） */
const summary_counts = computed(() => execution_counts(props.steps))
/** 截图同款顶部摘要：「已修改 1 个文件，执行 14 条命令」 */
const summary_text = computed(() => summarize_execution_counts(summary_counts.value))

/** L1 标题：运行中显示当前意图（任务态 planning/retrying 优先）；失败外露；完成汇总动作 */
const head_label = computed(() => {
  if (props.is_thinking) {
    const derived = derive_phase_label(props.steps, true)
    if (props.phase_label && (!derived || derived === '正在思考')) return props.phase_label
    return derived || '正在思考'
  }
  if (failed_count.value > 0) return `执行链 · ${failed_count.value} 步失败`
  return summary_text.value || `已完成 ${total_count.value} 步`
})

/** 模型真实思考块（无工具步骤的 output_result 原文；缺失时回退描述） */
const reasoning_blocks = computed(() =>
  [...props.steps]
    .sort((a, b) => a.step_order - b.step_order || a.id - b.id)
    .filter((step) => !is_tool_step(step))
    .map((step) => {
      const raw = String(step.output_result ?? '').trim()
      return {
        id: step.id,
        text: raw || String(step.description ?? '').trim()
      }
    })
    .filter((item) => item.text.length > 0)
)

/** 顶层「思考」块折叠态（默认展开，对齐截图；用户可收起） */
const think_open = ref(true)
function toggle_think(): void {
  think_open.value = !think_open.value
}

/** 树体只渲染含工具卡的组（思考已统一收进顶部「思考」块，避免重复） */
const visible_groups = computed(() =>
  groups.value.filter((group) => group.cards.length > 0 || group.failed_count > 0)
)

/** 该步骤是否渲染为命令执行块（shell_exec / code_exec） */
function is_command_step(step: WorkbenchStep): boolean {
  return is_command_tool(step.tool_used)
}

/** L1 右侧读数：只放真实读数 */
const head_meta = computed(() =>
  total_duration.value > 0 ? `用时 ${total_duration.value}s` : ''
)

/* ------------------------------ 折叠状态 ------------------------------ */
/** L1 折叠（用户手动后 pinned） */
const tree_open = ref(true)
const tree_pinned = ref(false)
/** L2 每组的展开态与 pinned（key = group.id） */
const group_open = ref<Record<string, boolean>>({})
const group_pinned = ref<Record<string, boolean>>({})

/** 运行中/失败时展开；完成后收起（用户手动过则不干预） */
watch(
  () => [props.is_thinking, failed_count.value] as const,
  ([thinking, failed]) => {
    if (tree_pinned.value) return
    tree_open.value = thinking || failed > 0
  },
  { immediate: true }
)

/** 组状态签名：任务身份 + 活动/失败变化时重算默认展开态（不含文案，避免无谓刷新） */
const group_signature = computed(
  () =>
    `${props.steps[0]?.id ?? 0}|` +
    groups.value
      .map((group) => `${group.id}:${group.active ? 1 : 0}:${group.failed_count}`)
      .join('|')
)

watch(
  group_signature,
  () => {
    for (const group of groups.value) {
      if (group_pinned.value[group.id]) continue
      group_open.value[group.id] = group.active || group.failed_count > 0
    }
  },
  { immediate: true }
)

/** 切换任务时重置折叠/ pinned（组 id 会重复，不能跨任务继承） */
watch(
  () => props.steps[0]?.id ?? null,
  () => {
    tree_pinned.value = false
    group_pinned.value = {}
    const open: Record<string, boolean> = {}
    let failed = 0
    for (const group of groups.value) {
      open[group.id] = group.active || group.failed_count > 0
      failed += group.failed_count
    }
    group_open.value = open
    tree_open.value = props.is_thinking || failed > 0
  }
)

function group_is_open(group_id: string): boolean {
  return group_open.value[group_id] ?? true
}

function toggle_tree(): void {
  tree_pinned.value = true
  tree_open.value = !tree_open.value
}

function toggle_group(group_id: string): void {
  group_pinned.value = { ...group_pinned.value, [group_id]: true }
  group_open.value = { ...group_open.value, [group_id]: !group_is_open(group_id) }
}

/** 全部展开：视为用户手动操作（pinned），后续事件不再自动收起 */
function expand_all(): void {
  tree_pinned.value = true
  tree_open.value = true
  const open: Record<string, boolean> = {}
  const pinned: Record<string, boolean> = {}
  for (const group of groups.value) {
    open[group.id] = true
    pinned[group.id] = true
  }
  group_open.value = open
  group_pinned.value = pinned
}

/** 全部收起：同上，失败组也尊重用户选择（pinned 优先于自动规则） */
function collapse_all(): void {
  tree_pinned.value = true
  tree_open.value = false
  const open: Record<string, boolean> = {}
  const pinned: Record<string, boolean> = {}
  for (const group of groups.value) {
    open[group.id] = false
    pinned[group.id] = true
  }
  group_open.value = open
  group_pinned.value = pinned
}

/** 审批徽标文案（与 ToolPermissionDialog 同口径，只读展示） */
function approval_label(status: string): string {
  switch (status) {
    case 'submitting':
      return '审批提交中'
    case 'failed':
      return '审批提交失败'
    case 'approved':
      return '审批已允许'
    case 'denied':
      return '审批已拒绝'
    case 'expired':
      return '审批已过期'
    default:
      return '待审批'
  }
}
</script>

<template>
  <div
    class="tree"
    :class="{
      'is-thinking': is_thinking,
      'is-expanded': tree_open,
      'is-failed': failed_count > 0
    }"
  >
    <!-- L1：执行链总览 -->
    <div class="tree__head">
      <button
        type="button"
        class="tree__toggle"
        :aria-expanded="tree_open"
        @click="toggle_tree"
      >
        <svg class="tree__chevron" :class="{ 'is-open': tree_open }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="m9 6 6 6-6 6" />
        </svg>
        <span v-if="is_thinking" class="tree__pulse" aria-hidden="true" />
        <span class="tree__label">{{ head_label }}</span>
        <span v-if="head_meta" class="tree__meta">{{ head_meta }}</span>
      </button>
      <div class="tree__acts">
        <button type="button" class="tree__act" @click="expand_all">全部展开</button>
        <button type="button" class="tree__act" @click="collapse_all">全部收起</button>
      </div>
    </div>

    <!-- 树体：左侧引导线表达层级，不再套卡片 -->
    <div class="tree__body" :class="{ 'is-collapsed': !tree_open }">
      <div class="tree__inner">
        <!-- 思考块：汇总模型真实思考原文（截图同款「思考」折叠块） -->
        <section v-if="reasoning_blocks.length" class="think" :class="{ 'is-open': think_open }">
          <button
            type="button"
            class="think__head"
            :aria-expanded="think_open"
            @click="toggle_think"
          >
            <svg class="think__chevron" :class="{ 'is-open': think_open }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="m9 6 6 6-6 6" />
            </svg>
            <span class="think__icon" aria-hidden="true">
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">
                <path d="M8 1.8v12.4M3.2 4.2l9.6 7.6M12.8 4.2l-9.6 7.6" />
                <circle cx="8" cy="8" r="1.5" fill="currentColor" stroke="none" />
              </svg>
            </span>
            <span class="think__label">思考</span>
            <span class="think__meta">{{ reasoning_blocks.length }} 段</span>
          </button>
          <div class="think__body" :class="{ 'is-collapsed': !think_open }">
            <div class="think__inner">
              <div
                v-for="item in reasoning_blocks"
                :key="`think-${item.id}`"
                class="think__block"
              >{{ item.text }}</div>
            </div>
          </div>
        </section>

        <section
          v-for="group in visible_groups"
          :key="group.id"
          class="tnode"
          :class="[
            `tnode--${group.phase}`,
            { 'is-active': group.active, 'is-failed': group.failed, 'is-repair': group.repair }
          ]"
        >
          <!-- L2：阶段组头（状态图标列 + 阶段 chip + 标题 + 计数 + 耗时） -->
          <button
            type="button"
            class="tnode__head"
            :aria-expanded="group_is_open(group.id)"
            @click="toggle_group(group.id)"
          >
            <span class="tnode__status" aria-hidden="true">
              <span v-if="group.failed" class="tnode__mark is-failed">✕</span>
              <span v-else-if="group.active" class="tnode__pulse" />
              <span v-else-if="group.done" class="tnode__mark is-done">✓</span>
              <span v-else class="tnode__hollow" />
            </span>
            <span class="tnode__chip">{{ group.phase_label }}</span>
            <span class="tnode__title">{{ group.title }}</span>
            <span v-if="group.counts_text" class="tnode__count">{{ group.counts_text }}</span>
            <span class="tnode__meta">
              <span v-if="group.failed_count > 0" class="tnode__fail">
                × {{ group.failed_count }} 步失败
              </span>
              <span v-if="group.duration_text" class="tnode__dur">{{ group.duration_text }}</span>
            </span>
            <svg class="tnode__chevron" :class="{ 'is-open': group_is_open(group.id) }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true">
              <path d="m9 6 6 6-6 6" />
            </svg>
          </button>

          <!-- 组体：L3 步骤 / 工具行；L4 由子组件内部承载 -->
          <div class="tnode__body" :class="{ 'is-collapsed': !group_is_open(group.id) }">
            <div class="tnode__inner">
              <!-- 工具行（L3）：每次工具调用一行（flat 变体：无边框卡片，只留左引导线） -->
              <template v-if="group.cards.length">
                <div v-for="card in group.cards" :key="card.step.id" class="tnode__tool">
                  <span
                    v-if="card.approval"
                    class="tnode__approval"
                    :class="`is-${card.approval.status}`"
                    data-v2a1-approval-badge
                  >
                    {{ approval_label(card.approval.status) }}
                  </span>
                  <!-- 命令执行：渲染截图同款终端命令块（$ command + 输出） -->
                  <CommandBlock
                    v-if="is_command_step(card.step)"
                    :tool="card.step.tool_used"
                    :description="card.step.description"
                    :status="card.step.status"
                    :duration_ms="card.step.duration_ms"
                    :progress="live_step_order === card.step.step_order ? live_progress : null"
                    :input_params="card.step.input_params"
                    :output_result="card.step.output_result"
                    :tags="card.step.tags"
                    :verification="verifications.get(card.step.step_order) ?? null"
                  />
                  <ToolCallCard
                    v-else
                    variant="flat"
                    :tool="card.step.tool_used"
                    :description="card.step.description"
                    :status="card.step.status"
                    :duration_ms="card.step.duration_ms"
                    :progress="live_step_order === card.step.step_order ? live_progress : null"
                    :step_order="card.step.step_order"
                    :total_steps="total_steps"
                    :tags="card.step.tags"
                    :input_params="card.step.input_params"
                    :output_result="card.step.output_result"
                    :verification="verifications.get(card.step.step_order) ?? null"
                  />
                </div>
              </template>
            </div>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped>
/*
 * 层级几何（4px 网格）：
 *   L1 头部 0；L2 组 16px（margin 4 + padding 12 + 1px 引导线）；
 *   L3 32px（组体再 +16）；L4 48px（工具卡 section 再 +16）。
 * 字号阶梯：L1 14 / L2 13 / L3 12 / L4 12 mono。
 */
.tree {
  width: 100%;
  min-width: 0;
  font-size: var(--fs-base, 14px);
  line-height: 1.5;
  color: var(--text-2, #b4b4b4);
  text-align: left;
}

/* ------------------------------ L1 ------------------------------ */
.tree__head {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.tree__toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  padding: 4px 8px 4px 4px;
  margin-left: -4px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font: inherit;
  font-size: var(--fs-base, 14px);
  font-weight: var(--fw-medium, 500);
  color: var(--text, #ececec);
  cursor: pointer;
  text-align: left;
  transition: background 120ms ease, color 120ms ease;
}
.tree__toggle:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}
.tree__toggle:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}
.tree__chevron {
  flex: none;
  color: var(--text-4, #7a7a7a);
  transition: transform 180ms ease;
}
.tree__chevron.is-open {
  transform: rotate(90deg);
}
.tree__pulse {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-running, #2fd08a);
  animation: tree-pulse 1.4s ease-in-out infinite;
}
.tree__label {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.tree__meta {
  flex: none;
  font-size: var(--fs-xs, 12px);
  font-weight: var(--fw-normal, 400);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.tree.is-failed .tree__label {
  color: var(--st-error, #ff5a47);
}
.tree__acts {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  flex: none;
  margin-left: auto;
}
.tree__act {
  padding: 2px 8px;
  border: none;
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  font-family: inherit;
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.tree__act:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text-2, #b4b4b4);
}
.tree__act:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}

/* ------------------------------ 折叠（grid 过渡） ------------------------------ */
.tree__body {
  display: grid;
  grid-template-rows: 1fr;
  opacity: 1;
  transition:
    grid-template-rows 240ms cubic-bezier(0.1, 0.9, 0.2, 1),
    opacity 180ms ease;
}
.tree__body.is-collapsed {
  grid-template-rows: 0fr;
  opacity: 0;
}
.tree__inner {
  min-height: 0;
  overflow: hidden;
  margin-left: 4px;
  padding-left: 12px;
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  padding-top: 2px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

/* ------------------------------ 思考块（截图同款） ------------------------------ */
.think {
  min-width: 0;
  margin-bottom: 4px;
}
.think__head {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 8px 3px 2px;
  border: none;
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  font: inherit;
  text-align: left;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.think__head:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.06));
  color: var(--text, #ececec);
}
.think__head:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}
.think__chevron {
  flex: none;
  color: var(--text-4, #7a7a7a);
  transition: transform 160ms ease;
}
.think__chevron.is-open {
  transform: rotate(90deg);
}
.think__icon {
  flex: none;
  display: inline-flex;
  align-items: center;
  color: var(--text-3, #9b9b9b);
}
.think__label {
  font-size: var(--fs-sm, 13px);
  font-weight: var(--fw-medium, 500);
  color: var(--text, #ececec);
}
.think__meta {
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
}
.think__body {
  display: grid;
  grid-template-rows: 1fr;
  opacity: 1;
  transition:
    grid-template-rows 220ms cubic-bezier(0.1, 0.9, 0.2, 1),
    opacity 160ms ease;
}
.think__body.is-collapsed {
  grid-template-rows: 0fr;
  opacity: 0;
}
.think__inner {
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 4px 0 2px;
}
.think__block {
  padding: 12px 14px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  background: var(--surface-2, #2b2b2b);
  color: var(--text-2, #b4b4b4);
  font-size: var(--fs-sm, 13px);
  line-height: 1.75;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 360px;
  overflow-y: auto;
}

/* ------------------------------ L2 ------------------------------ */
.tnode {
  min-width: 0;
}
.tnode__head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  min-width: 0;
  padding: 3px 4px 3px 0;
  border: none;
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 120ms ease;
}
.tnode__head:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.06));
}
.tnode__head:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}

/* 状态图标列定宽：耗时沿右边缘垂直对齐，扫读成列 */
.tnode__status {
  flex: none;
  width: 14px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.tnode__mark {
  font-size: var(--fs-xs, 12px);
  line-height: 1;
}
.tnode__mark.is-done {
  color: var(--st-done, #5b9bff);
}
.tnode__mark.is-failed {
  color: var(--st-error, #ff5a47);
}
.tnode__pulse {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--st-running, #2fd08a);
  animation: tree-pulse 1.4s ease-in-out infinite;
}
.tnode__hollow {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  box-sizing: border-box;
}

.tnode__chip {
  flex: none;
  padding: 1px 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-size: var(--fs-xs, 12px);
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}
.tnode__title {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: var(--fs-sm, 13px);
  font-weight: var(--fw-medium, 500);
  color: var(--text-2, #b4b4b4);
}
.tnode.is-active .tnode__title {
  color: var(--text, #ececec);
}
.tnode__count {
  flex: 0 1 auto;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.tnode__meta {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex: none;
  margin-left: auto;
}
.tnode__fail {
  font-size: var(--fs-xs, 12px);
  color: var(--st-error, #ff5a47);
}
.tnode__dur {
  min-width: 44px;
  text-align: right;
  font-size: var(--fs-xs, 12px);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.tnode__chevron {
  flex: none;
  color: var(--text-4, #7a7a7a);
  transition: transform 160ms ease;
}
.tnode__chevron.is-open {
  transform: rotate(90deg);
}

/* 失败组：整行标红（错误必须成为页面上最重要的信息） */
.tnode.is-failed .tnode__title,
.tnode.is-failed .tnode__chip {
  color: var(--st-error, #ff5a47);
}
.tnode.is-failed .tnode__chip {
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}

/* ------------------------------ 组体（L3） ------------------------------ */
.tnode__body {
  display: grid;
  grid-template-rows: 1fr;
  opacity: 1;
  transition:
    grid-template-rows 220ms cubic-bezier(0.1, 0.9, 0.2, 1),
    opacity 160ms ease;
}
.tnode__body.is-collapsed {
  grid-template-rows: 0fr;
  opacity: 0;
}
.tnode__inner {
  min-height: 0;
  overflow: hidden;
  margin-left: 4px;
  padding-left: 12px;
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  padding-top: 2px;
  padding-bottom: 4px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.tnode__tool {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.tnode__approval {
  align-self: flex-start;
  padding: 1px 8px;
  border: 1px solid color-mix(in srgb, var(--st-waiting, #e3a72f) 42%, transparent);
  border-radius: var(--radius-pill, 999px);
  font-size: var(--fs-xs, 12px);
  line-height: 1.5;
  color: var(--st-waiting, #e3a72f);
}
.tnode__approval.is-failed,
.tnode__approval.is-expired {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}

@keyframes tree-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.35;
    transform: scale(0.82);
  }
}

@media (prefers-reduced-motion: reduce) {
  .tree__body,
  .tnode__body,
  .tree__chevron,
  .tnode__chevron,
  .tree__toggle,
  .tnode__head,
  .tree__act {
    transition: none;
  }
  .tree__pulse,
  .tnode__pulse {
    animation: none;
  }
}
</style>
