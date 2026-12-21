<script setup lang="ts">
/**
 * 本文件用途：SE-5 任务卡（时间线内联折叠/展开）。
 * 依据契约：
 *   - SE-5 卡动作 2；ADR D58（cards 仓字段/version/superseded 派生/内容保留不删）。
 *   - 标题 = 「第 N 轮 · 意图摘要(buildTurnIndex title) · 卡 title」，禁用户原始首句。
 * 边界：
 *   - 只读 sessionCards 仓的单个 card（cards.get(cardId)）→ card:changed 只重渲本卡；
 *   - 任务事件只 patch 本卡，不 append 消息；superseded 只灰显/禁按钮，内容仍可展开；
 *   - clarify 扩展点：metadata.clarify 存在时由父级传入 clarify prop，本卡提供 #clarify 插槽（SE-6F 即插）。
 */
import { computed, defineAsyncComponent, ref, watch } from 'vue'
import { status_meta } from '@/utils/status'
import { ElMessage } from '@/ui/message'
import { submitTaskFeedback } from '@/api/task'
import {
  card_id_of,
  is_superseded,
  is_superseded_status,
  useSessionCardsStore
} from '@/stores/sessionCards'
import type { WorkbenchTaskCard } from './types'
import BorderBeam from '@/components/leibox/border-beam/BorderBeam.vue'
import OrbThinking from '@/components/effects/OrbThinking.vue'

/**
 * 执行中活动指示器（LeiBox ai-generating 点阵的紧凑适配版，与思考链同一个组件）。
 * 异步懒加载，仅当前轮处于执行态时渲染；加载失败时只是缺少装饰，不影响卡片。
 */
const AgentActivityDots = defineAsyncComponent(
  () => import('@/components/leibox/ai-generating/AgentActivityDots.vue')
)

const props = withDefaults(
  defineProps<{
    task?: WorkbenchTaskCard | null
    task_id: number
    round: number
    /** buildTurnIndex 清洗后的轮次标题（父级传入；本卡不读原始用户首句） */
    turn_title?: string
    /** metadata.clarify（存在才渲染 #clarify 插槽，触发条件由父级判断） */
    clarify?: Record<string, unknown> | null
    /** 是否当前任务轮（父级按 selected_task_id 判定） */
    is_current?: boolean
    /** 停止/重试下沉到当前轮卡片（页头不再持有）；仅 is_current 时渲染 */
    can_stop?: boolean
    can_retry?: boolean
    /** AA-18：执行中可暂停 / 暂停后可恢复 */
    can_pause?: boolean
    can_resume?: boolean
    stop_phase?: 'idle' | 'requested' | 'stopped' | 'failed'
    stop_error?: string
  }>(),
  {
    task: null,
    turn_title: '',
    clarify: null,
    is_current: false,
    can_stop: false,
    can_retry: false,
    can_pause: false,
    can_resume: false,
    stop_phase: 'idle',
    stop_error: ''
  }
)

const emit = defineEmits<{
  stop: []
  retry: []
  pause: []
  resume: []
}>()

const cards_store = useSessionCardsStore()
/** 只依赖自己的 key：别的卡 patch 不会触发本卡重渲 */
const card = computed(() => cards_store.get_card_for_task(props.task_id))

const expanded = ref(false)
const superseded = computed(
  () => is_superseded(card.value) || is_superseded_status(props.task?.status)
)
const status = computed(() => String(card.value?.status ?? props.task?.status ?? 'created'))
const meta = computed(() => status_meta(status.value))
const steps = computed(() => card.value?.steps ?? [])
const done_steps = computed(() => steps.value.filter((s) => s.status === 'done').length)

const title = computed(() => {
  const parts = [props.round > 0 ? `第 ${props.round} 轮` : '未编号轮']
  const intent = String(props.turn_title ?? '').trim()
  if (intent) parts.push(intent)
  const card_title = String(props.task?.title ?? card.value?.title ?? '').trim()
  if (card_title && card_title !== intent) parts.push(card_title)
  return parts.join(' · ')
})

const progress_label = computed(() => {
  if (steps.value.length) return `${done_steps.value}/${steps.value.length}`
  const p = Number(card.value?.progress ?? 0)
  return p > 0 ? `${Math.round(p)}%` : ''
})

const elapsed_label = computed(() => {
  const t = props.task
  if (!t) return ''
  const start = new Date(t.started_at ?? t.created_at).getTime()
  const end = t.completed_at ? new Date(t.completed_at).getTime() : Date.now()
  if (!Number.isFinite(start) || !Number.isFinite(end)) return ''
  const seconds = Math.max(0, Math.round((end - start) / 1000))
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  return `${minutes}m ${seconds % 60}s`
})

const failed = computed(() => ['error', 'failed'].includes(status.value))

/**
 * 活动指示器只在「当前轮 + 执行中（executing/running）+ 未失败」时出现：
 * 历史轮与终态一律不显示，避免已完成卡片还在跳动。
 */
const running_now = computed(
  () => !failed.value && ['executing', 'running'].includes(status.value)
)
const show_activity = computed(
  () => props.is_current && !superseded.value && running_now.value
)

/** OrbThinking 状态：真实任务状态映射；不显示时返回 null */
const orb_state = computed<'working' | 'solving' | 'connecting' | 'breathing' | null>(() => {
  if (!props.is_current || superseded.value) return null
  if (status.value === 'planning') return 'solving'
  if (status.value === 'executing' || status.value === 'running') return 'working'
  if (status.value === 'retrying') return 'connecting'
  if (status.value === 'waiting_input' || status.value === 'paused') return 'breathing'
  return null
})
/** OrbThinking 岛加载失败时退回原 AgentActivityDots */
const orb_failed = ref(false)

/** 停止两个瞬间的文案（与页头/追踪面板同一口径，不自己造过渡） */
const stop_text = computed(() => {
  if (props.stop_phase === 'requested') return '停止请求已发出'
  if (props.stop_phase === 'failed') return '停止请求失败'
  return '停止'
})
const show_stopped = computed(() => props.is_current && props.stop_phase === 'stopped')
/** 只有当前轮才显示停止/重试（历史轮 terminal，动作无意义） */
const show_live_acts = computed(
  () => props.is_current && !superseded.value && (props.can_stop || props.can_pause || props.can_resume || props.can_retry || show_stopped.value)
)

/* ---------------------- LA-11 / D1：任务完成处显式评价 ---------------------- */
const feedback_submitting = ref(false)
const feedback_choice = ref<'' | 'useful' | 'not_useful'>('')
const feedback_note = ref('')
/** 仅已完成（done）且未被 superseded 的任务显示「有用 / 没用」 */
const can_feedback = computed(() => status.value === 'done' && !superseded.value)
watch(
  () => props.task_id,
  () => {
    feedback_choice.value = ''
    feedback_note.value = ''
  }
)
async function send_feedback(useful: boolean): Promise<void> {
  if (feedback_submitting.value || feedback_choice.value) return
  feedback_submitting.value = true
  try {
    const data = await submitTaskFeedback(props.task_id, useful)
    if (data.disabled) {
      feedback_note.value = '学习反馈未开启（learning_feedback_enabled=false）'
      return
    }
    if (data.duplicate) {
      feedback_choice.value = data.signal === 'explicit_negative' ? 'not_useful' : 'useful'
      feedback_note.value = '本次任务已完成过评价'
      return
    }
    if (data.no_recall) {
      feedback_note.value = '本任务未召回记忆，评分未作用于任何记忆'
      return
    }
    feedback_choice.value = useful ? 'useful' : 'not_useful'
    feedback_note.value = data.applied > 0 ? `已记录（影响 ${data.applied} 条记忆）` : '已记录'
    ElMessage.success(useful ? '感谢反馈：已记为有用' : '感谢反馈：已记为没用')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '提交评价失败')
  } finally {
    feedback_submitting.value = false
  }
}
</script>

<template>
  <section
    class="se-task-card se-anchor"
    :class="{ 'is-current': is_current, 'is-superseded': superseded, 'is-failed': failed }"
    data-se-task-card
    :data-task-id="task_id"
    :data-superseded="superseded ? 'true' : 'false'"
    :data-card-id="card_id_of(task_id)"
  >
    <!-- 运行中流光边框：仅 is_current && running_now && !superseded，纯装饰，覆盖在边框内侧不遮正文 -->
    <BorderBeam v-if="show_activity" data-se-border-beam />
    <!-- 头部一行：折叠按钮（flex:1）+ 当前轮停止/重试（兄弟节点，绝不嵌进 button 里） -->
    <div class="se-task-card__head-row">
      <button
        type="button"
        class="se-task-card__head"
        :aria-expanded="expanded"
        :aria-label="`${title}（${meta.label}）`"
        @click="expanded = !expanded"
      >
        <span class="se-task-card__dot" :style="{ background: meta.color }" aria-hidden="true" />
        <span class="se-task-card__title">{{ title }}</span>
        <OrbThinking
          v-if="orb_state && !orb_failed"
          class="se-task-card__activity"
          :state="orb_state"
          :size="20"
          data-se-activity
          @error="orb_failed = true"
        />
        <AgentActivityDots
          v-else-if="show_activity || orb_failed"
          class="se-task-card__activity"
          :size="24"
          data-se-activity
        />
        <span
          v-if="superseded"
          class="se-task-card__badge"
          data-se-superseded-badge
          aria-label="已作废"
        >已作废</span>
        <span
          v-else
          class="se-task-card__status"
          :style="{ color: meta.color, background: meta.tint }"
        >{{ meta.label }}</span>
        <span v-if="progress_label" class="se-task-card__progress">{{ progress_label }}</span>
        <span v-if="elapsed_label" class="se-task-card__elapsed">{{ elapsed_label }}</span>
        <span class="se-task-card__arrow" :class="{ 'is-open': expanded }" aria-hidden="true">▾</span>
      </button>

      <div v-if="show_live_acts" class="se-task-card__live-acts" data-se-live-acts>
        <span v-if="show_stopped" class="se-task-card__stopped">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="m5 12 4.5 4.5L19 7" />
          </svg>
          已安全停止
        </span>
        <button
          v-if="can_pause"
          type="button"
          class="se-task-card__act"
          title="在安全边界暂停本轮任务"
          data-aa18-pause
          @click="emit('pause')"
        >
          ⏸ 暂停
        </button>
        <button
          v-if="can_resume"
          type="button"
          class="se-task-card__act"
          title="从安全边界恢复本轮任务"
          data-aa18-resume
          @click="emit('resume')"
        >
          ▶ 恢复
        </button>
        <button
          v-if="can_stop"
          type="button"
          class="se-task-card__act se-task-card__act--stop"
          :class="{ 'is-pending': stop_phase === 'requested' }"
          :disabled="stop_phase === 'requested'"
          :title="stop_text"
          @click="emit('stop')"
        >
          <span class="se-task-card__act-square" aria-hidden="true" />
          {{ stop_text }}
        </button>
        <button
          v-if="can_retry"
          type="button"
          class="se-task-card__act"
          title="重试本轮任务"
          @click="emit('retry')"
        >
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <path d="M4 4v5h5M20 20v-5h-5" />
            <path d="M20 9A8 8 0 0 0 5.6 5.6M4 15a8 8 0 0 0 14.4 3.4" />
          </svg>
          重试
        </button>
      </div>
    </div>

    <p v-if="is_current && stop_phase === 'failed' && stop_error" class="se-task-card__stop-error">
      {{ stop_error }}
    </p>

    <!-- LA-11 / D1：任务完成后的轻量显式评价（有用 / 没用） -->
    <div v-if="can_feedback" class="se-task-card__feedback" data-se-task-feedback>
      <span class="se-task-card__feedback-label">本次结果对你有帮助吗？</span>
      <button
        type="button"
        class="se-task-card__feedback-btn"
        :class="{ 'is-active': feedback_choice === 'useful' }"
        :disabled="feedback_submitting || feedback_choice !== ''"
        data-se-feedback="useful"
        @click="send_feedback(true)"
      >
        有用
      </button>
      <button
        type="button"
        class="se-task-card__feedback-btn"
        :class="{ 'is-active': feedback_choice === 'not_useful' }"
        :disabled="feedback_submitting || feedback_choice !== ''"
        data-se-feedback="not_useful"
        @click="send_feedback(false)"
      >
        没用
      </button>
      <span v-if="feedback_note" class="se-task-card__feedback-note">{{ feedback_note }}</span>
    </div>

    <!-- 澄清状态条常显：不折叠、不依赖展开，直接外露题干与状态 -->
    <div v-if="clarify && $slots.clarify" class="se-task-card__clarify" data-se-slot="clarify">
      <slot name="clarify" :clarify="clarify" :card="card" :task="task" />
    </div>

    <div v-show="expanded" class="se-task-card__body" data-se-task-card-body>
      <ol v-if="steps.length" class="se-task-card__steps">
        <li
          v-for="step in steps"
          :key="step.step_order"
          class="se-task-card__step"
          :class="`is-${step.status}`"
        >
          <span class="se-task-card__step-order">{{ step.step_order }}</span>
          <span class="se-task-card__step-desc">{{ step.description }}</span>
          <span v-if="step.tool_used" class="se-task-card__step-tool">{{ step.tool_used }}</span>
          <span class="se-task-card__step-status">{{ step.status }}</span>
        </li>
      </ol>
      <p v-else class="se-task-card__empty">
        暂无实时步骤记录。
      </p>

      <p v-if="failed" class="se-task-card__error">
        本轮执行失败，错误详情见上方消息与步骤。
      </p>
    </div>
  </section>
</template>

<style scoped>
.se-task-card {
  /* 流光边框（BorderBeam）以本卡为定位父级：绝对铺满、不吃指针事件 */
  position: relative;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-2);
  color: var(--text);
  overflow: hidden;
  transition: border-color 160ms ease, background 160ms ease;
}

/* 当前轮：与消息流里的轮次分隔卡同一套青色语义 */
.se-task-card.is-current {
  border-color: color-mix(in srgb, var(--vb-cyan) 38%, var(--border));
}

.se-task-card.is-superseded {
  opacity: 0.62;
  filter: grayscale(0.4);
}

/* 头部一行：折叠按钮占满剩余宽度，停止/重试作为兄弟节点靠右（不嵌进 button） */
.se-task-card__head-row {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
}

.se-task-card__head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex: 1;
  min-width: 0;
  padding: var(--sp-2) var(--sp-3);
  border: 0;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 120ms ease;
}
.se-task-card__head:hover {
  background: var(--surface-hover);
}
.se-task-card__head:focus-visible {
  outline: 2px solid color-mix(in srgb, var(--vb-cyan) 55%, transparent);
  outline-offset: -2px;
}

/* 当前轮停止/重试：几何照 SessionTopBar .tb-btn，缩到卡内 28px */
.se-task-card__live-acts {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: none;
  padding-right: var(--sp-3);
}

.se-task-card__act {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill);
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-2);
  cursor: pointer;
  white-space: nowrap;
  transition: background 120ms ease, color 120ms ease, border-color 120ms ease;
}
.se-task-card__act:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.se-task-card__act:disabled {
  opacity: 0.7;
  cursor: default;
}
.se-task-card__act--stop {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}
.se-task-card__act--stop:hover:not(:disabled) {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  color: var(--st-error, #ff5a47);
}
.se-task-card__act--stop.is-pending {
  animation: se-act-pulse 1.6s ease-in-out infinite;
}
.se-task-card__act-square {
  width: 7px;
  height: 7px;
  border-radius: 2px;
  background: currentColor;
}

.se-task-card__stopped {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  height: 28px;
  padding: 0 10px;
  border-radius: var(--radius-pill);
  background: var(--st-done-tint);
  font-size: 12px;
  color: var(--st-done);
  white-space: nowrap;
}

.se-task-card__stop-error {
  margin: 0;
  padding: 0 var(--sp-3) var(--sp-2);
  font-size: 12px;
  color: var(--st-error);
}

/* LA-11 / D1 显式评价（轻量一行，双主题变量） */
.se-task-card__feedback {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  padding: 0 var(--sp-3) var(--sp-2);
}
.se-task-card__feedback-label {
  font-size: 12px;
  color: var(--text-3);
}
.se-task-card__feedback-btn {
  height: 24px;
  padding: 0 9px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill);
  background: transparent;
  color: var(--text-2);
  font-family: inherit;
  font-size: 12px;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease, border-color 120ms ease;
}
.se-task-card__feedback-btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text);
}
.se-task-card__feedback-btn:focus-visible {
  outline: 2px solid color-mix(in srgb, var(--vb-cyan) 55%, transparent);
  outline-offset: 1px;
}
.se-task-card__feedback-btn:disabled {
  cursor: default;
  opacity: 0.55;
}
.se-task-card__feedback-btn.is-active {
  opacity: 1;
  border-color: color-mix(in srgb, var(--vb-cyan) 60%, transparent);
  color: var(--vb-cyan);
}
.se-task-card__feedback-note {
  font-size: 11px;
  color: var(--text-3);
}

@keyframes se-act-pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.4;
  }
}

.se-task-card__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex: none;
}

.se-task-card__title {
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1;
  min-width: 0;
}

/* 执行中活动点阵：颜色取运行态令牌，随主题亮暗切换（点间明暗由组件内部 opacity/scale 完成） */
.se-task-card__activity {
  color: var(--st-running, #2fd08a);
  opacity: 0.92;
}

.se-task-card__badge {
  padding: 1px var(--sp-2);
  border-radius: var(--radius-pill);
  font-size: 11px;
  background: var(--surface-3);
  color: var(--text-3);
}

.se-task-card__status {
  padding: 1px var(--sp-2);
  border-radius: var(--radius-pill);
  font-size: 11px;
}

.se-task-card__progress,
.se-task-card__elapsed {
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.se-task-card__arrow {
  color: var(--text-3, #9b9b9b);
  transition: transform 160ms ease;
}

.se-task-card__arrow.is-open {
  transform: rotate(180deg);
}

.se-task-card__body {
  padding: var(--sp-1) var(--sp-3) var(--sp-3);
  border-top: 1px solid var(--border);
}

.se-task-card__steps {
  list-style: none;
  margin: var(--sp-2) 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}

.se-task-card__step {
  display: flex;
  gap: var(--sp-2);
  align-items: baseline;
  font-size: 12px;
}

.se-task-card__step.is-running .se-task-card__step-desc {
  color: var(--text-1, inherit);
}

.se-task-card__step.is-error .se-task-card__step-desc,
.se-task-card__step.is-failed .se-task-card__step-desc {
  color: var(--st-error, #ff5a47);
}

.se-task-card__step-order {
  min-width: 16px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.se-task-card__step-desc {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.se-task-card__step-tool,
.se-task-card__step-status {
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.se-task-card__empty,
.se-task-card__error {
  margin: var(--sp-2) 0;
  font-size: 12px;
  color: var(--text-3);
}

.se-task-card__error {
  color: var(--st-error);
}

.se-task-card__clarify {
  padding: 0 var(--sp-3) var(--sp-2);
}

/* 触屏：卡内停止/重试补到 44px 热区 */
@media (max-width: 767px), (pointer: coarse) {
  .se-task-card__act {
    height: 44px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .se-task-card,
  .se-task-card__head {
    transition: none;
  }
  .se-task-card__arrow {
    transition: none;
  }
  .se-task-card__act--stop.is-pending {
    animation: none;
  }
}
</style>