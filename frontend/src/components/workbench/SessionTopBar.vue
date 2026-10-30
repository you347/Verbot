<script setup lang="ts">
/**
 * 本文件用途：会话顶栏（52px）—— 八态状态条 + 停止 / 重试 + 追踪面板开关。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml#TaskStatus（created/planning/executing/waiting_input/retrying/
 *     done/error/cancelled）
 *   - 02 任务书 §2.4（八态映射）/ §2.8（几何：h-52 / px-12 / 左标题 14px·500 / 右操作 32px）
 * 真实性约束：
 *   - 阶段标签与步序只来自真实 task.status / steps / WS task_progress；
 *   - 停止是**两个瞬间**：requested（请求已发出）→ stopped（收到 task.status=cancelled 回执）；
 *     本组件只渲染父级传入的 stop_phase，不自己造过渡；
 *   - budget_exceeded=true 时直接读该字段，文案固定为「预算已用尽，无法在此续跑」。
 */
import { computed } from 'vue'
import type { WorkbenchTaskHeader } from './types'

const props = withDefaults(
  defineProps<{
    /** 当前任务（null = 空态「新任务」） */
    header?: WorkbenchTaskHeader | null
    /** 停止的两个瞬间（父级按真实回执切换） */
    stop_phase?: 'idle' | 'requested' | 'stopped' | 'failed'
    /** 停止请求失败原因（可见，不吞掉） */
    stop_error?: string
    /** 任务是否可停止（非终态） */
    can_stop?: boolean
    /** 任务是否可重试（error / cancelled / done） */
    can_retry?: boolean
    /** 实时步序（WS task_progress.step_order） */
    live_step_order?: number | null
    /** 步骤总数（真实 steps 数量） */
    total_steps?: number
    /** 追踪面板当前是否显示 */
    tracker_visible?: boolean
    /** 是否显示追踪面板开关（任务抽屉里隐藏） */
    show_tracker?: boolean
    /** 是否显示窄屏侧栏开关（任务抽屉里隐藏） */
    show_menu?: boolean
  }>(),
  {
    header: null,
    stop_phase: 'idle',
    stop_error: '',
    can_stop: false,
    can_retry: false,
    live_step_order: null,
    total_steps: 0,
    tracker_visible: true,
    show_tracker: true,
    show_menu: true
  }
)

const emit = defineEmits<{
  stop: []
  retry: []
  toggle_tracker: []
  toggle_sidebar: []
}>()

/** 八态映射：唯一定义处（标签与色调，不依赖别处猜测） */
interface StateView {
  key: string
  tone: 'idle' | 'running' | 'waiting' | 'done' | 'error'
  label: string
  detail: string
}

const state_view = computed<StateView>(() => {
  const h = props.header
  // 预算叫停优先于 status：引擎可能落成 waiting_input，也可能改成 error；文案都必须是一样的
  if (h?.budget_exceeded === true) {
    return { key: 'budget', tone: 'error', label: '预算已用尽，无法在此续跑', detail: '' }
  }
  const status = String(h?.status ?? '')
  const order = props.live_step_order
  const total = props.total_steps

  switch (status) {
    case 'created':
      return { key: 'queued', tone: 'idle', label: '已创建', detail: '等待开始' }
    case 'planning':
      return { key: 'planning', tone: 'running', label: '正在规划', detail: '计划待确认' }
    case 'executing': {
      const detail =
        order != null && total > 0 ? `第 ${order}/${total} 步` : total > 0 ? `共 ${total} 步` : ''
      return { key: 'running', tone: 'running', label: '执行中', detail }
    }
    case 'waiting_input':
      // budget_exceeded=true 已在函数开头优先拦截；这里只可能是真正等用户说话
      return { key: 'awaiting', tone: 'waiting', label: '等待你的输入', detail: '' }
    case 'retrying': {
      const n = Math.max(1, Number(h?.retry_count ?? 1))
      return { key: 'retrying', tone: 'running', label: `第 ${n} 次重试中`, detail: '' }
    }
    case 'done':
      // 不写步数：plan 的 total_steps（WS）与 task_steps 实际条数可能不同，写哪个都会误导
      return { key: 'done', tone: 'done', label: '已完成', detail: '' }
    case 'error':
      return { key: 'failed', tone: 'error', label: '执行失败', detail: '原因见会话流' }
    case 'cancelled':
      return { key: 'aborted', tone: 'idle', label: '已停止', detail: h?.completed_at ? '已收到停止回执' : '' }
    default:
      return { key: 'unknown', tone: 'idle', label: status || '无任务', detail: '' }
  }
})

/** 停止按钮文案（两个瞬间 + 失败） */
const stop_text = computed(() => {
  if (props.stop_phase === 'requested') return '停止请求已发出'
  if (props.stop_phase === 'failed') return '停止请求失败'
  return '停止'
})

/** 是否显示「已安全停止」标记（仅 stopped 时） */
const show_stopped = computed(() => props.stop_phase === 'stopped')

/** 标题：空态写「新任务」 */
const title = computed(() => props.header?.title || (props.header ? `任务 #${props.header.id}` : '新任务'))
</script>

<template>
  <header class="topbar">
    <div class="topbar__left">
      <!-- 窄屏：本页左栏变抽屉，按钮由父级挂载 -->
      <button type="button" class="tb-icon topbar__menu" aria-label="打开侧栏" @click="emit('toggle_sidebar')">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <path d="M9 4v16" />
        </svg>
      </button>

      <div class="topbar__title-wrap">
        <span class="topbar__title" :title="title">{{ title }}</span>
        <span v-if="header" class="topbar__id">任务 #{{ header.id }}</span>
      </div>
    </div>

    <div class="topbar__right">
      <!-- 八态状态条：颜色/文案都来自真实任务状态（空态不显示伪造的「无任务」状态） -->
      <span
        v-if="header"
        class="now"
        :class="`now--${state_view.tone}`"
        role="status"
        aria-live="polite"
        :title="`${state_view.label}${state_view.detail ? ' · ' + state_view.detail : ''}`"
      >
        <i class="now__dot" aria-hidden="true" />
        <span class="now__label">{{ state_view.label }}</span>
        <span v-if="state_view.detail" class="now__detail">{{ state_view.detail }}</span>
      </span>

      <span v-if="show_stopped" class="stopped">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="m5 12 4.5 4.5L19 7" />
        </svg>
        已安全停止
      </span>

      <!-- 停止：先「请求已发出」，收到 cancelled 回执后才由父级切到 stopped -->
      <button
        v-if="can_stop"
        type="button"
        class="tb-btn tb-btn--stop"
        :class="{ 'is-pending': stop_phase === 'requested' }"
        :disabled="stop_phase === 'requested'"
        :title="stop_text"
        @click="emit('stop')"
      >
        <span class="tb-btn__square" aria-hidden="true" />
        {{ stop_text }}
      </button>

      <button
        v-if="can_retry"
        type="button"
        class="tb-btn"
        title="重试任务"
        @click="emit('retry')"
      >
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
          <path d="M4 4v5h5M20 20v-5h-5" />
          <path d="M20 9A8 8 0 0 0 5.6 5.6M4 15a8 8 0 0 0 14.4 3.4" />
        </svg>
        重试
      </button>

      <!-- 追踪面板开关（≥1080 内嵌 / <1080 抽屉） -->
      <button
        v-if="show_tracker"
        type="button"
        class="tb-icon"
        :class="{ 'is-on': tracker_visible }"
        :aria-label="tracker_visible ? '收起任务追踪' : '展开任务追踪'"
        :aria-pressed="tracker_visible"
        title="任务追踪"
        @click="emit('toggle_tracker')"
      >
        <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <path d="M15 4v16" />
        </svg>
      </button>
    </div>

    <!-- 停止请求失败：可见错误（不吞） -->
    <p v-if="stop_phase === 'failed' && stop_error" class="topbar__error">{{ stop_error }}</p>
  </header>
</template>

<style scoped>
/* 几何照 clone：h-52 / px-12 / 左右两端 */
.topbar {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  height: var(--topbar-h, 52px);
  flex: none;
  padding: 0 12px;
}

.topbar__left,
.topbar__right {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.topbar__title-wrap {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}
.topbar__title {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}
.topbar__id {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 图标按钮 32×32 / 圆角 8 */
.tb-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  padding: 0;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.tb-icon:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.tb-icon.is-on {
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.topbar__menu {
  display: none;
}

/* 八态状态条：胶囊 30px */
.now {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  max-width: 320px;
  padding: 0 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  white-space: nowrap;
}
.now__dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: 50%;
  background: var(--text-3, #9b9b9b);
}
.now__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.now__detail {
  flex: none;
  color: var(--text-3, #9b9b9b);
}
.now--running {
  color: var(--st-running, #2fd08a);
  border-color: color-mix(in srgb, var(--st-running, #2fd08a) 34%, transparent);
  background: var(--st-running-tint, rgba(47, 208, 138, 0.12));
}
.now--running .now__dot {
  background: var(--st-running, #2fd08a);
  animation: now-pulse 1.4s ease-in-out infinite;
}
.now--running .now__detail {
  color: var(--text-2, #b4b4b4);
}
.now--waiting {
  color: var(--st-waiting, #e3a72f);
  border-color: color-mix(in srgb, var(--st-waiting, #e3a72f) 34%, transparent);
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.12));
}
.now--waiting .now__dot {
  background: var(--st-waiting, #e3a72f);
}
.now--done {
  color: var(--st-done, #5b9bff);
  border-color: color-mix(in srgb, var(--st-done, #5b9bff) 34%, transparent);
  background: var(--st-done-tint, rgba(91, 155, 255, 0.12));
}
.now--done .now__dot {
  background: var(--st-done, #5b9bff);
}
.now--error {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 40%, transparent);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.12));
}
.now--error .now__dot {
  background: var(--st-error, #ff5a47);
}
@keyframes now-pulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.35;
  }
}

/* 已安全停止：绿色确认标记（只在真实回执之后出现） */
.stopped {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 28px;
  padding: 0 10px;
  border-radius: var(--radius-pill, 999px);
  background: var(--st-done-tint, rgba(91, 155, 255, 0.12));
  font-size: 12px;
  color: var(--st-done, #5b9bff);
}

/* 操作按钮：32px 高胶囊 */
.tb-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease, border-color 120ms ease;
}
.tb-btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.tb-btn:disabled {
  opacity: 0.7;
  cursor: default;
}
.tb-btn--stop {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}
.tb-btn--stop:hover:not(:disabled) {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  color: var(--st-error, #ff5a47);
}
.tb-btn--stop.is-pending {
  animation: now-pulse 1.6s ease-in-out infinite;
}
.tb-btn__square {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  background: currentColor;
}

.topbar__error {
  position: absolute;
  left: 12px;
  bottom: -22px;
  z-index: 5;
  margin: 0;
  font-size: 12px;
  color: var(--st-error, #ff5a47);
}

/* 窄屏：本页左栏变抽屉，露汉堡 */
@media (max-width: 767px) {
  .topbar__menu {
    display: inline-flex;
  }
  .now {
    max-width: 190px;
  }
}
@media (max-width: 520px) {
  .now__detail,
  .tb-btn span:not(.tb-btn__square),
  .tb-btn {
    font-size: 12px;
  }
  .now__detail {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .now--running .now__dot,
  .tb-btn--stop.is-pending {
    animation: none;
  }
}
</style>
