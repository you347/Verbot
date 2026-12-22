<script setup lang="ts">
/**
 * 本文件用途：会话顶栏（52px）—— 会话标题 + 共 N 轮 + 八态状态条 + 追踪面板开关。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml#TaskStatus（created/planning/executing/waiting_input/retrying/
 *     done/error/cancelled）
 *   - 02 任务书 §2.4（八态映射）/ §2.8（几何：h-52 / px-12 / 左标题 14px·500 / 右操作 32px）
 * 真实性约束：
 *   - 阶段标签与步序只来自真实 task.status / steps / WS task_progress；
 *   - 停止/重试已下沉到当前轮任务卡（TaskCard），顶栏不再持有动作按钮，只显示会话标题与实时状态；
 *   - budget_exceeded=true 时直接读该字段，文案固定为「预算已用尽，无法在此续跑」。
 *   - V2-A3：同步状态（离线/重连中/恢复中/已同步时间/失败重试）只读 wsSyncState，
 *     不新增弹窗、不改布局 IA；失败重试是用户显式操作（只读补拉，不写业务接口）。
 */
import { computed } from 'vue'
import AgentAvatar from '@/components/effects/AgentAvatar.vue'
import {
  derive_agent_avatar_state,
  is_agent_avatar_type,
  type AgentAvatarState,
  type AgentAvatarType
} from '@/components/effects/agentAvatarTypes'
import { wsClient, wsSyncState } from '@/ws/client'
import type { WorkbenchTaskHeader } from './types'

const props = withDefaults(
  defineProps<{
    /** 当前任务（null = 空态「新任务」）；仅用于八态状态条与步序，不再决定标题 */
    header?: WorkbenchTaskHeader | null
    /** 会话标题（所有对话集中在一个会话页；顶栏显示会话名而非单任务名） */
    session_title?: string | null
    /** 本会话轮次数（任务卡数）；0 时不显示「共 N 轮」 */
    round_count?: number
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
    /** 当前执行 Agent（用于顶栏头像；null=不显示） */
    agent?: {
      id: number
      name: string
      avatar_type?: string | null
      avatar_color?: string | null
      state?: AgentAvatarState
    } | null
  }>(),
  {
    header: null,
    agent: null,
    session_title: null,
    round_count: 0,
    live_step_order: null,
    total_steps: 0,
    tracker_visible: true,
    show_tracker: true,
    show_menu: true
  }
)

const emit = defineEmits<{
  toggle_tracker: []
  toggle_sidebar: []
  reset_session: []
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
    case 'paused':
      return { key: 'paused', tone: 'waiting', label: '已暂停', detail: '可从安全边界恢复' }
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

/** 标题：会话名优先；无会话名时退回当前任务标题；都无则「新任务」 */
const title = computed(
  () => props.session_title || props.header?.title || '新任务'
)

/** 顶栏 Agent 头像：配置体型优先，状态优先用父级显式值 */
const agent_avatar_type = computed<AgentAvatarType | null>(() =>
  is_agent_avatar_type(props.agent?.avatar_type) ? props.agent.avatar_type : null
)
const agent_avatar_state = computed<AgentAvatarState>(
  () => props.agent?.state ?? derive_agent_avatar_state(props.header?.status)
)

/* ------------------------------------------------------------------ */
/* V2-A3：实时通道同步状态（离线/重连中/恢复中/已同步/失败重试）        */
/* ------------------------------------------------------------------ */

/** ISO 时间 → HH:mm:ss（本地时区；非法时间返回空串，不伪造） */
function sync_clock(iso: string | null): string {
  if (!iso) return ''
  const date = new Date(iso)
  if (!Number.isFinite(date.getTime())) return ''
  return date.toLocaleTimeString('zh-CN', {
    hour12: false,
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit'
  })
}

/** 状态条视图：与 wsSyncState（ws/client.ts）单一来源，不在组件里猜状态 */
const sync_view = computed(() => {
  if (wsSyncState.browser_offline) {
    return {
      key: 'offline',
      tone: 'offline',
      label: '离线',
      title: '本机网络已断开；网络恢复后会自动重连并补拉缺失数据',
      retry: false
    }
  }
  const connection = wsSyncState.connection
  if (connection === 'idle') {
    return { key: 'hidden', tone: 'idle', label: '', title: '', retry: false }
  }
  if (connection === 'closed') {
    return {
      key: 'offline',
      tone: 'offline',
      label: '离线',
      title: '实时通道已断开；重连成功后会自动补拉',
      retry: false
    }
  }
  if (connection === 'connecting' || connection === 'reconnecting') {
    return {
      key: 'reconnecting',
      tone: 'reconnecting',
      label: '重连中',
      title: '实时通道重连中',
      retry: false
    }
  }
  if (wsSyncState.phase === 'syncing') {
    return {
      key: 'syncing',
      tone: 'syncing',
      label: '恢复中',
      title: `正在从服务端补拉数据（${wsSyncState.reason}）`,
      retry: false
    }
  }
  if (wsSyncState.phase === 'failed') {
    return {
      key: 'failed',
      tone: 'failed',
      label: '同步失败',
      title: wsSyncState.error || '同步失败，点击重试',
      retry: true
    }
  }
  if (wsSyncState.last_sync_at) {
    const clock = sync_clock(wsSyncState.last_sync_at)
    return {
      key: 'synced',
      tone: 'synced',
      label: '已同步',
      title: `消息/步骤/计划/待审批已与权威数据对齐${clock ? ` · ${clock}` : ''}`,
      retry: false
    }
  }
  return { key: 'online', tone: 'online', label: '实时在线', title: '实时通道在线', retry: false }
})

/** 用户显式点击「重试」才重发只读恢复请求，不自动循环 */
function on_sync_retry(): void {
  wsClient.retryRealtimeSync()
}
</script>

<template>
  <header class="topbar">
    <div class="topbar__left">
      <!-- 桌面端折叠左侧栏 / 窄屏打开左栏抽屉：同一个顶部开关 -->
      <button type="button" class="tb-icon topbar__menu" aria-label="切换侧栏" title="切换侧栏" @click="emit('toggle_sidebar')">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
          <rect x="3" y="4" width="18" height="16" rx="2" />
          <path d="M9 4v16" />
        </svg>
      </button>

      <AgentAvatar
        v-if="agent"
        class="topbar__agent"
        :agent-id="agent.id"
        :name="agent.name"
        :type="agent_avatar_type"
        :color="agent.avatar_color || null"
        :state="agent_avatar_state"
        :size="28"
      />

      <div class="topbar__title-wrap">
        <span class="topbar__title" :title="title">{{ title }}</span>
        <span v-if="round_count > 0" class="topbar__id">共 {{ round_count }} 轮</span>
      </div>
    </div>

    <div class="topbar__right">
      <!-- V2-A3：实时同步状态（离线/重连中/恢复中/已同步时间/失败重试）；不新增弹窗、不改布局 IA -->
      <span
        v-if="sync_view.key !== 'hidden' && sync_view.key !== 'online'"
        class="sync"
        :class="`sync--${sync_view.tone}`"
        role="status"
        aria-live="polite"
        :title="sync_view.title"
      >
        <i class="sync__dot" aria-hidden="true" />
        <span class="sync__label">{{ sync_view.label }}</span>
        <button
          v-if="sync_view.retry"
          type="button"
          class="sync__retry"
          title="重新同步消息/步骤/计划/待审批"
          @click="on_sync_retry"
        >
          重试
        </button>
      </span>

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

      <!-- 重置会话：清空本地持久化并回到初始空态 -->
      <button
        type="button"
        class="tb-reset"
        title="清空当前会话的本地消息记录并回到初始状态"
        @click="emit('reset_session')"
      >
        重置会话
      </button>

      <!-- 追踪面板开关（≥1320 内嵌 / <1320 抽屉） -->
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
  </header>
</template>

<style scoped>
/* 几何照 clone：h-52 / 左右 16px 内距（与右栏追踪面板标题同基线） */
.topbar {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  height: var(--topbar-h, 52px);
  flex: none;
  padding: 0 16px;
}

.topbar__left,
.topbar__right {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.topbar__agent {
  flex: none;
  margin-right: 2px;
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
  background: var(--vb-cyan-tint);
  color: var(--vb-cyan);
}
.tb-reset {
  flex: none;
  height: 28px;
  padding: 0 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease, border-color 120ms ease;
}
.tb-reset:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
  border-color: var(--border-strong, rgba(255, 255, 255, 0.22));
}
.topbar__menu {
  /* 桌面端也显示：作为左侧栏折叠开关的顶部入口 */
  display: inline-flex;
}

/* V2-A3 同步状态胶囊：与八态状态条并列，仅展示真实连接/恢复状态 */
.sync {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 24px;
  max-width: 220px;
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
}
.sync__dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
}
.sync__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.sync--synced {
  color: var(--st-running, #2fd08a);
  border-color: color-mix(in srgb, var(--st-running, #2fd08a) 30%, transparent);
}
.sync--syncing,
.sync--reconnecting {
  color: var(--st-waiting, #e3a72f);
  border-color: color-mix(in srgb, var(--st-waiting, #e3a72f) 30%, transparent);
}
.sync--syncing .sync__dot,
.sync--reconnecting .sync__dot {
  animation: now-pulse 1.4s ease-in-out infinite;
}
.sync--failed {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 36%, transparent);
}
.sync--offline {
  color: var(--text-3, #9b9b9b);
}
.sync__retry {
  flex: none;
  padding: 0;
  border: none;
  background: transparent;
  color: inherit;
  font-size: 11px;
  text-decoration: underline;
  cursor: pointer;
}
.sync__retry:hover {
  color: var(--text, #ececec);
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

/* 窄屏：本页左栏变抽屉，露汉堡 */
@media (max-width: 767px) {
  .topbar__menu {
    display: inline-flex;
  }
  .now {
    max-width: 190px;
  }
  .sync {
    max-width: 150px;
  }
}
@media (max-width: 520px) {
  .now__detail {
    display: none;
  }
}

/* 触屏：顶栏图标与同步重试补到 44px 热区 */
@media (max-width: 767px), (pointer: coarse) {
  .tb-icon {
    width: 44px;
    height: 44px;
  }
  .sync {
    /* 胶囊随重试按钮一起长到 44px，避免按钮溢出 24px 的旧高度 */
    height: auto;
    min-height: 44px;
  }
  .sync__retry {
    display: inline-flex;
    align-items: center;
    min-height: 44px;
    padding: 0 4px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .now--running .now__dot {
    animation: none;
  }
}
</style>
