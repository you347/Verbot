<script setup lang="ts">
/**
 * 本文件用途：思考链的单个步骤项（节点图标 + 标题 + 标签 + 递归子步骤）。
 * 依据：thinking-chain-spec.md §3.2（节点类型）/ §4（步骤内容）/ §4.2（标签）/ §4.3（嵌套）。
 * 说明：纯表现层组件，递归渲染 children；自身不取数。
 */
import { computed, ref, watch } from 'vue'
import type { StepTag, ThinkingStep } from './thinkingChain.types'

const props = withDefaults(
  defineProps<{
    step: ThinkingStep
    /** 是否为同级最后一项（决定是否绘制向下连接线） */
    is_last?: boolean
    /** 嵌套深度（0=主步骤，>0=子步骤，用于缩进与虚线连接） */
    depth?: number
    /** 全局展开/收起思考全文（父级「展开思考」按钮控制） */
    detail_open_all?: boolean
  }>(),
  { is_last: false, depth: 0, detail_open_all: false }
)

/** 「+N more」是否已展开 */
const show_extra = ref(false)

/** 详细内容（模型意图/思考文本）是否展开 */
const detail_open = ref(props.detail_open_all)
watch(
  () => props.detail_open_all,
  (open) => {
    detail_open.value = open
  }
)

/** 是否是模型思考行：无工具且有真实思考全文（TaskStep.output_result） */
const is_reasoning = computed(() => !props.step.tool_name && !!props.step.detail)

/** 思考全文的无障碍文案（展开/收起） */
const detail_toggle_label = computed(() =>
  detail_open.value ? '收起思考内容' : '展开思考内容'
)

/** 当前展示的标签 = 已展示标签 +（展开后的）额外标签 */
const visible_tags = computed<StepTag[]>(() => {
  const base = props.step.tags ?? []
  if (show_extra.value) {
    return [...base, ...(props.step.extraTags ?? [])]
  }
  return base
})

/** 是否显示「+N more」入口 */
const has_more = computed(
  () => !show_extra.value && (props.step.extraTagsCount ?? 0) > 0 && !!props.step.extraTags?.length
)

/** 标签前缀图标（spec §4.2：TS 文字 / ⚛️ React / 🌐 文档） */
function tag_glyph(icon: string): string {
  if (icon === 'ts') return 'TS'
  if (icon === 'react') return '⚛'
  if (icon === 'web') return '🌐'
  return '•'
}

/** 节点无障碍描述 */
function node_aria(step: ThinkingStep): string {
  const status = { pending: '待开始', active: '执行中', completed: '已完成', failed: '失败' }[step.status]
  const type = {
    search: '搜索',
    action: '步骤',
    subaction: '子步骤',
    deadend: '死路',
    running: '运行中',
    finish: '完成'
  }[step.type]
  return `${type}：${step.title}（${status}）`
}

function expand_tags(): void {
  show_extra.value = true
}
</script>

<template>
  <div class="tc-item" :class="[`tc-item--${step.type}`, { 'tc-item--child': depth > 0 }]">
    <!-- 左侧轨道列：节点图标 + 向下连接线 -->
    <div class="tc-item__rail">
      <span class="tc-node" role="img" :class="[`tc-node--${step.icon}`, { 'is-spinning': step.icon === 'spinner' && step.status === 'active' }]" :aria-label="node_aria(step)">
        <svg v-if="step.icon === 'search'" viewBox="0 0 16 16" class="tc-node__svg" aria-hidden="true">
          <circle cx="7" cy="7" r="4.5" fill="none" stroke="currentColor" stroke-width="1.4" />
          <line x1="10.4" y1="10.4" x2="14" y2="14" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" />
        </svg>
        <svg v-else-if="step.icon === 'x'" viewBox="0 0 12 12" class="tc-node__svg" aria-hidden="true">
          <line x1="2" y1="2" x2="10" y2="10" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" />
          <line x1="10" y1="2" x2="2" y2="10" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" />
        </svg>
        <svg v-else-if="step.icon === 'check-circle'" viewBox="0 0 16 16" class="tc-node__svg" aria-hidden="true">
          <circle cx="8" cy="8" r="8" fill="currentColor" />
          <path d="M4.6 8.2 L7 10.5 L11.4 5.9" fill="none" stroke="var(--text-inverse)" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
        <span v-else-if="step.icon === 'spinner'" class="tc-node__ring" />
        <span v-else class="tc-node__dot" :class="{ 'tc-node__dot--hollow': step.icon === 'hollow-dot' }" />
      </span>
      <span v-if="!is_last" class="tc-item__line" aria-hidden="true" />
    </div>

    <!-- 右侧内容区 -->
    <div class="tc-item__body">
      <button
        v-if="step.detail"
        type="button"
        class="tc-item__title tc-item__title--toggle"
        :class="{ 'tc-item__title--think': is_reasoning }"
        :aria-expanded="detail_open"
        :aria-label="detail_toggle_label"
        :title="detail_toggle_label"
        @click="detail_open = !detail_open"
      >
        <span v-if="is_reasoning" class="tc-item__think-prefix">已思考 ·</span>
        <span class="tc-item__title-text">{{ step.title }}</span>
        <svg class="tc-item__chevron" :class="{ 'is-open': detail_open }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m9 6 6 6-6 6" /></svg>
      </button>
      <div v-else class="tc-item__title">{{ step.title }}</div>
      <pre v-if="step.detail && detail_open" class="tc-item__detail">{{ step.detail }}</pre>
      <div v-if="step.subtitle" class="tc-item__subtitle">{{ step.subtitle }}</div>

      <div v-if="visible_tags.length || has_more" class="tc-tags">
        <span v-for="(t, i) in visible_tags" :key="`${t.icon}-${t.label}-${i}`" class="tc-tag">
          <span class="tc-tag__icon" :class="`tc-tag__icon--${t.icon}`">{{ tag_glyph(t.icon) }}</span>
          <span class="tc-tag__label">{{ t.label }}</span>
        </span>
        <button v-if="has_more" type="button" class="tc-tag tc-tag--more" @click="expand_tags">
          +{{ step.extraTagsCount }} more
        </button>
      </div>

      <!-- 递归子步骤 -->
      <div v-if="step.children && step.children.length" class="tc-children">
        <ThinkingStepItem
          v-for="(c, i) in step.children"
          :key="c.id"
          :step="c"
          :is_last="i === step.children.length - 1"
          :depth="depth + 1"
          :detail_open_all="detail_open_all"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.tc-item {
  display: grid;
  grid-template-columns: 22px 1fr;
  animation: tc-draw 220ms ease both;
}
@keyframes tc-draw {
  from {
    opacity: 0;
    transform: translateY(2px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

/* 子步骤：列更窄、整体更淡 */
.tc-item--child {
  grid-template-columns: 18px 1fr;
}

.tc-item__rail {
  position: relative;
  display: flex;
  justify-content: center;
  align-items: flex-start;
}

.tc-item__line {
  position: absolute;
  top: 18px;
  bottom: 0;
  width: 1px;
  background: var(--tc-rail, var(--border, rgba(255, 255, 255, 0.1)));
}
.tc-item--child .tc-item__line {
  background: repeating-linear-gradient(
    to bottom,
    var(--tc-rail, var(--border)) 0 2px,
    transparent 2px 5px
  );
}

/* ---------------------------- 节点图标 ---------------------------- */
.tc-node {
  position: relative;
  z-index: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  margin-top: 3px;
  color: var(--tc-node-default, var(--text-3, #9b9b9b));
}
.tc-node__svg {
  width: 15px;
  height: 15px;
  display: block;
  color: var(--tc-node-default, var(--text-3, #9b9b9b));
}
.tc-node--search .tc-node__svg {
  color: var(--tc-text-secondary, var(--text-2, #b4b4b4));
}
.tc-node--check-circle .tc-node__svg {
  color: var(--st-done, #5b9bff);
}
.tc-node--x .tc-node__svg {
  width: 12px;
  height: 12px;
  color: var(--st-error, #ff5a47);
}

.tc-node__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--tc-node-default, var(--text-3, #9b9b9b));
}
.tc-node__dot--hollow {
  background: transparent;
  border: 1px solid var(--tc-node-hollow-border, var(--border-strong, rgba(255, 255, 255, 0.16)));
  box-sizing: border-box;
}

.tc-node__ring {
  width: 13px;
  height: 13px;
  border-radius: 50%;
  border: 2px solid var(--tc-border-medium, var(--border-strong, rgba(255, 255, 255, 0.16)));
  border-top-color: var(--st-running, #2fd08a);
  box-sizing: border-box;
}
.tc-node.is-spinning .tc-node__ring {
  animation: tc-spin 1s linear infinite;
}

/* ---------------------------- 内容 ---------------------------- */
.tc-item__body {
  min-width: 0;
  padding-bottom: 8px;
}
.tc-item__title {
  font-size: var(--fs-xs, 12px);
  line-height: 1.6;
  color: var(--tc-text-secondary, var(--text-2, #b4b4b4));
  overflow-wrap: anywhere;
}
.tc-item__title--toggle {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  width: 100%;
  padding: 0;
  border: none;
  background: transparent;
  text-align: left;
  font: inherit;
  font-size: var(--fs-xs, 12px);
  line-height: 1.6;
  color: var(--tc-text-secondary, var(--text-2, #b4b4b4));
  cursor: pointer;
}
.tc-item__title--toggle:hover {
  color: var(--text, #ececec);
}
/* 模型思考行：固定前缀「已思考」+ 单行摘要（截断），点击展开全文 */
.tc-item__title--think {
  gap: 4px;
}
.tc-item__think-prefix {
  flex: none;
  color: var(--tc-text-muted, var(--text-3, #9b9b9b));
  font-weight: var(--fw-medium, 500);
}
.tc-item__title-text {
  min-width: 0;
}
.tc-item__title--think .tc-item__title-text {
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.tc-item__chevron {
  flex: none;
  margin-top: 5px;
  color: var(--text-3, #9b9b9b);
  transition: transform 160ms ease;
}
.tc-item__chevron.is-open {
  transform: rotate(90deg);
}
/* L4：模型思考全文 —— 灰底面板，默认收起；失败/展开时可见（与执行树其他层级区隔） */
.tc-item__detail {
  margin: 6px 0 0 8px;
  padding: 10px 12px;
  max-height: 320px;
  overflow: auto;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-2, #2b2b2b);
  color: var(--text-2, #b4b4b4);
  font-family: var(--font-ui, inherit);
  font-size: var(--fs-xs, 12px);
  line-height: 1.7;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.tc-item--child .tc-item__title {
  font-size: var(--fs-xs, 12px);
  color: var(--tc-text-secondary, var(--text-2, #b4b4b4));
}
.tc-item--deadend .tc-item__title {
  color: var(--tc-text-muted, var(--text-3, #9b9b9b));
}
.tc-item__subtitle {
  margin-top: 1px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--tc-text-muted, var(--text-3, #9b9b9b));
}

/* ---------------------------- 标签 ---------------------------- */
.tc-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}
.tc-tag {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 1px 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--tc-tag-bg, var(--surface-2, #2b2b2b));
  border: 1px solid var(--tc-tag-border, var(--border, rgba(255, 255, 255, 0.1)));
  font-size: 12px;
  color: var(--tc-tag-text, var(--text-2, #b4b4b4));
  line-height: 1.4;
}
.tc-tag__icon {
  font-size: 12px;
  color: var(--tc-text-secondary, var(--text-2, #b4b4b4));
  font-weight: 600;
}
.tc-tag__icon--react,
.tc-tag__icon--web {
  font-weight: 400;
}
.tc-tag--more {
  border-style: dashed;
  background: transparent;
  color: var(--tc-text-muted, var(--text-3, #9b9b9b));
  cursor: pointer;
  font: inherit;
  font-size: 12px;
}
.tc-tag:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}

/* ---------------------------- 子步骤缩进 ---------------------------- */
.tc-children {
  margin-top: 8px;
  padding-left: 16px;
  border-left: 1px solid var(--card-border, var(--border, rgba(255, 255, 255, 0.1)));
}

@keyframes tc-spin {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

@media (prefers-reduced-motion: reduce) {
  .tc-item {
    animation: none;
  }
  .tc-node.is-spinning .tc-node__ring {
    animation: none;
  }
}
</style>