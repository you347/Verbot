<script setup lang="ts">
/**
 * 本文件用途：登录后的主框架（Verbot 左侧栏外壳）。
 * 依据：
 *   - doc/前端重构/01-基座与外壳-任务书.md §2.1/§2.4（顶栏 → 272px 左侧栏）
 *   - contracts/ws/events.md 5.4 —— 通知未读角标
 * 主要责任：
 *   1. 组合左侧栏与内容区（≤768px 时侧栏转抽屉，顶栏给汉堡）；
 *   2. 深/浅主题切换：从按钮位置圆形揭开（View Transitions API，降级为交叉淡化）；
 *   3. 主区滚动标尺（--scroll-progress）；
 *   4. 用户菜单（侧栏底部使用，故保留在壳里）；
 *   5. 底部状态栏：API 探针 / 实时通道 / 执行中任务。
 * 说明：左侧栏（AppSidebar）全路由常驻，/dashboard 与 /chat/:session_id 由工作台页
 *       承载两栏（中栏会话流 + 右栏任务追踪），主区不接管滚动。
 */
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'

/** 计划确认按需加载（见模板注释） */
const PlanReviewDialog = defineAsyncComponent(
  () => import('@/components/PlanReviewDialog.vue')
)

/** 操作许可同理：只有真收到高风险工具请求时才加载 */
const ToolPermissionDialog = defineAsyncComponent(
  () => import('@/components/ToolPermissionDialog.vue')
)
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useAgentStore } from '@/stores/agent'
import { useNotificationStore } from '@/stores/notification'
import { useUiStore } from '@/stores/ui'
import CommandPalette from '@/components/CommandPalette.vue'
import NotificationPanel from '@/components/NotificationPanel.vue'
import AppSidebar from '@/components/shell/AppSidebar.vue'
import SafeZoneReporter from '@/components/shell/SafeZoneReporter.vue'
import AppIcon from '@/components/shell/AppIcon.vue'
import GooeyDock from '@/components/effects/GooeyDock.vue'
import TeamPresenceDock from '@/components/effects/TeamPresenceDock.vue'

import { useHealthStore } from '@/stores/health'
import { useTaskStore } from '@/stores/task'
import { useTtsStore } from '@/stores/tts'
import { wsClient, type TtsRequestEventData } from '@/ws/client'
import { install_verbot_bridge } from '@/react/host/bridge'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const agent_store = useAgentStore()
const notification_store = useNotificationStore()
const health = useHealthStore()
const task_store = useTaskStore()
const ui = useUiStore()
const tts = useTtsStore()

/** 快捷键文案（macOS 用 ⌘） */
const SETTINGS_SHORTCUT = /mac/i.test(navigator.platform) ? '⌘,' : 'Ctrl,'

/** 设置入口：统一进 /settings（P3） */
function open_settings(): void {
  ui.closeUserMenu()
  void router.push('/settings')
}

function open_messages(): void {
  ui.closeUserMenu()
  void router.push('/messages')
}

const username = computed(() => auth.profile?.username ?? '未登录')
/** 移动端顶栏标题：跟随当前路由的 meta.title */
const page_title = computed(() => (route.meta.title as string | undefined) ?? 'Verbot')
/** 工作台路由（/dashboard 与 /chat/:session_id）：两栏工作区，main 不滚动（内部各区自己滚） */
const is_workbench = computed(
  () => route.path.startsWith('/dashboard') || route.path.startsWith('/chat/')
)
/**
 * 工作台只抑制「当前任务」的全局弹窗：它已由中栏内联卡接管。
 * 其他后台任务的计划/审批仍走全局弹窗，避免用户切到别的任务后漏掉。
 * current_task 未加载时宁可不抑制（弹窗兜底），也不静默吞掉审批。
 */
const pending_plan_is_current = computed(() => {
  const pending = task_store.plan_review
  const current = task_store.current_task
  return !!pending && !!current && pending.task_id === current.id
})
const pending_tool_is_current = computed(() => {
  const pending = task_store.tool_permission
  const current = task_store.current_task
  return !!pending && !!current && pending.task_id === current.id
})
const unread_count = computed(() => notification_store.unread_count)
const realtime_connected = computed(() => agent_store.realtime_connected)
/** macOS 上把快捷键提示写成 ⌘K，其余写 Ctrl K */
const is_mac = /mac/i.test(navigator.platform) || /mac/i.test(navigator.userAgent)

/** 液态坞「新建任务」：在工作台就地打开；其他页面先回工作台 */
function dock_new_task(): void {
  ui.openNewTask()
  if (!is_workbench.value) void router.push('/dashboard')
}

/**
 * 左侧栏关闭按钮：
 *   - ≤768px：关闭抽屉；
 *   - >768px：折叠/展开桌面侧栏（Q弹过渡）。
 */
function on_sidebar_close(): void {
  if (typeof window !== 'undefined' && window.matchMedia('(max-width: 768px)').matches) {
    ui.closeSide()
    return
  }
  ui.toggleSideCollapsed()
}

/** 抽屉开关在 ui store（工作台顶栏的侧栏按钮也用它，仅 ≤768px 生效） */
watch(
  () => route.fullPath,
  () => {
    ui.closeSide()
  }
)

/**
 * 换图纸：主题切换时从按钮位置圆形揭开新主题。
 *
 * 用 View Transitions API（Chrome/Edge 支持）；不支持时退回 160ms 交叉淡化。
 * 这里不做"假动画"—— 动画必须由真实的主题切换驱动，否则只是闪一下。
 */
function swap_theme(event: MouseEvent): void {
  const target = event.currentTarget as HTMLElement | null
  const rect = target?.getBoundingClientRect()
  const root = document.documentElement
  const x = rect ? rect.left + rect.width / 2 : window.innerWidth / 2
  const y = rect ? rect.top + rect.height / 2 : 0
  // 半径取到最远角，保证圆形能盖满整个视口
  const r = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y))
  root.style.setProperty('--swap-x', `${x}px`)
  root.style.setProperty('--swap-y', `${y}px`)
  root.style.setProperty('--swap-r', `${Math.ceil(r)}px`)

  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  const doc = document as Document & {
    startViewTransition?: (cb: () => void) => { finished: Promise<void> }
  }

  if (!reduce && typeof doc.startViewTransition === 'function') {
    doc.startViewTransition(() => ui.toggleTheme())
    return
  }

  // 降级：给根元素加一次性类，让颜色过渡而不是硬切
  root.classList.add('is-theme-swapping')
  ui.toggleTheme()
  window.setTimeout(() => root.classList.remove('is-theme-swapping'), 200)
}

/* ------------------------------ 滚动标尺 ------------------------------ */
const main_ref = ref<HTMLElement | null>(null)
/** 0–1，主滚动区的纵向进度 */
const scroll_progress = ref(0)

/**
 * 用 rAF 节流：滚动事件每帧最多算一次，
 * 直接写 CSS 变量（--scroll-progress）而不改 transform，避免和 Vue 的 diff 打架。
 */
let scroll_raf = 0

function on_main_scroll(): void {
  if (scroll_raf) return
  scroll_raf = requestAnimationFrame(() => {
    scroll_raf = 0
    const el = main_ref.value
    if (!el) return
    const max = el.scrollHeight - el.clientHeight
    const next = max > 0 ? Math.min(1, Math.max(0, el.scrollTop / max)) : 0
    scroll_progress.value = next
    el.style.setProperty('--scroll-progress', String(next))
  })
}

/** 执行中任务数（真实：任务列表里的运行态） */
const running_count = computed(() => task_store.runningTasks.length)

/** API 探针的语气：绿=可用 / 黄=未探过 / 红=失败 */
const api_tone = computed(() => {
  if (health.api_ok === null) return 'is-off'
  return health.api_ok ? 'is-ok' : 'is-bad'
})
const api_title = computed(() => {
  if (health.api_ok === null) return '正在探测后端'
  if (!health.api_ok) return '后端连接失败（最近一次探测）'
  return `后端可用，最近一次往返 ${health.api_latency ?? '—'}ms`
})

/**
 * 全局播报：tts_request 在壳里**只订阅这一处**（Voice 页不再订阅，避免双播）。
 * 关闭播报时 store 只记录请求、不合成不播放；失败由 store 弹可见提示。
 */
function handle_tts_request(data: TtsRequestEventData): void {
  void tts.handle_request(data)
}

/* --------------------------- 左侧栏拖拽伸缩（P3） --------------------------- */
const side_dragging = ref(false)

function start_side_resize(event: PointerEvent): void {
  if (window.innerWidth <= 768) return
  event.preventDefault()
  side_dragging.value = true
  const start_x = event.clientX
  const start_width = ui.sidebar_width
  const on_move = (move_event: PointerEvent): void => {
    ui.setSidebarWidth(start_width + (move_event.clientX - start_x))
  }
  const on_up = (): void => {
    side_dragging.value = false
    window.removeEventListener('pointermove', on_move)
    window.removeEventListener('pointerup', on_up)
  }
  window.addEventListener('pointermove', on_move)
  window.addEventListener('pointerup', on_up)
}

/** 双击复位左侧栏宽度 */
function reset_side_width(): void {
  ui.setSidebarWidth(208)
}

/** Ctrl/⌘ + , 打开设置（P3） */
function on_global_keydown(event: KeyboardEvent): void {
  if ((event.ctrlKey || event.metaKey) && event.key === ',') {
    event.preventDefault()
    open_settings()
  }
}

onMounted(() => {
  window.addEventListener('keydown', on_global_keydown)
  void notification_store.fetchUnreadCount().catch(() => undefined)
  // 状态栏探针：登录后的页面才挂载，所以在这里启停即可
  health.start()
  if (!task_store.tasks.length) void task_store.fetchTasks().catch(() => undefined)
  // 播报设置以 user_settings 为准；订阅随壳挂载/卸载成对出现
  void tts.init()
  wsClient.on<TtsRequestEventData>('tts_request', handle_tts_request)
  // 迁移期能力桥：React 页面需要 Pinia / vue-router 的动作从这里走
  install_verbot_bridge({
    open_new_task_with_prefill: (text) => {
      ui.composer_prefill = text
      ui.openNewTask()
      void router.push('/dashboard')
    },
    navigate: (path) => void router.push(path),
    theme: () => (ui.theme === 'light' ? 'light' : 'dark')
  })
})

onUnmounted(() => {
  window.removeEventListener('keydown', on_global_keydown)
  health.stop()
  wsClient.off<TtsRequestEventData>('tts_request', handle_tts_request)
  tts.stop()
})

function handle_logout(): void {
  ui.closeUserMenu()
  // 先停播再清会话：登出后不应还有 Agent 声音在响
  tts.reset()
  void auth.logout()
  void router.replace({ name: 'login' })
}

/** 用户菜单容器引用（打开后聚焦首项用） */
const menu_ref = ref<HTMLElement | null>(null)

/** 打开用户菜单后聚焦第一个菜单项（无障碍：键盘可直接操作） */
watch(
  () => ui.user_menu_open,
  async (open) => {
    if (!open) return
    await nextTick()
    menu_ref.value?.querySelector<HTMLElement>('.menu-item')?.focus()
  }
)

/** 用户菜单键盘操作：Esc 关闭，上下方向键循环移动焦点 */
function on_menu_keydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    ui.closeUserMenu()
    return
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  const items = Array.from(
    (event.currentTarget as HTMLElement).querySelectorAll<HTMLElement>('.menu-item')
  )
  if (!items.length) return
  event.preventDefault()
  const current = items.indexOf(document.activeElement as HTMLElement)
  const delta = event.key === 'ArrowDown' ? 1 : -1
  const next = current === -1 ? 0 : (current + delta + items.length) % items.length
  items[next]?.focus()
}
</script>

<template>
  <div
    class="shell"
    :class="{ 'is-resizing': side_dragging }"
    :style="{ '--shell-w': `${ui.sidebar_width}px` }"
    @click="ui.closeUserMenu(); ui.closeNotification()"
  >
    <!-- 图框：视口内两枚定位角标（工程制图的图纸边界，本项目保留的身份装置） -->
    <div class="frame" aria-hidden="true" />

    <AppSidebar
      :open="ui.side_open"
      @close="on_sidebar_close"
      @toggle-theme="swap_theme"
      @logout="handle_logout"
    />

    <!-- 桌面端侧栏折叠后的展开把手：工作台用顶栏开关，其他页面用左上角把手 -->
    <Transition name="side-handle">
      <button
        v-if="ui.side_collapsed && !is_workbench"
        type="button"
        class="side-handle"
        title="展开侧栏"
        aria-label="展开侧栏"
        @click="ui.toggleSideCollapsed()"
      >
        <AppIcon name="panelLeft" :size="18" />
      </button>
    </Transition>

    <!-- 左侧栏拖拽手柄：200–360px，双击复位（≤768px 隐藏） -->
    <div
      class="side-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整左侧栏宽度"
      title="拖动调整左侧栏宽度，双击复位"
      @pointerdown="start_side_resize"
      @dblclick="reset_side_width"
    />

    <div v-if="ui.side_open" class="scrim" aria-hidden="true" @click="ui.closeSide()" />

    <div class="body">
      <!-- 移动端顶栏：桌面端侧栏常驻，这里只在 ≤768px 出现（工作台由 SessionTopBar 自带汉堡） -->
      <header v-if="!is_workbench" class="mbar">
        <button
          type="button"
          class="mbar__btn"
          aria-label="打开导航"
          :aria-expanded="ui.side_open"
          @click.stop="ui.openSide()"
        >
          <AppIcon name="panelLeft" :size="18" />
        </button>
        <span class="mbar__title">{{ page_title }}</span>
      </header>

      <main
        ref="main_ref"
        class="main"
        :class="{ 'is-workbench': is_workbench }"
        @scroll.passive="on_main_scroll"
      >
        <!-- 滚动标尺：长清单里回答"我在哪"（见 styles/motion.css） -->
        <div class="scroll-dimension" :class="{ 'is-active': scroll_progress > 0.01 }" aria-hidden="true" />
        <!-- vue-router 4.1+ 不再允许 RouterView 直接放在 Transition 里：用插槽取到组件再包。
             不加 :key —— 同一组件换参数（打开任务详情）应该复用实例，不该整页重挂。 -->
        <RouterView v-slot="{ Component }">
          <Transition name="page" mode="out-in">
            <component :is="Component" />
          </Transition>
        </RouterView>
      </main>

      <!-- 团队在场坞（运行中 Agent/子 Agent 头像，点击进入多 Agent 面板） -->
      <TeamPresenceDock />
      <!-- 液态快捷坞（新建任务 / 语音助手 / 帮助） -->
      <GooeyDock
        @new-task="dock_new_task"
        @voice="router.push('/voice')"
        @help="router.push('/help')"
      />

      <!-- 底部状态栏：服务可达性 / 实时通道 / 执行中任务 / 快捷键提示 -->
      <footer class="statusbar mono">
        <span class="statusbar__item" :class="api_tone" :title="api_title">
          <i class="statusbar__dot" />API
          <b v-if="health.api_latency != null">{{ health.api_latency }}ms</b>
          <b v-else>{{ health.api_ok === null ? '探测中' : '连接失败' }}</b>
        </span>
        <span class="statusbar__item" :class="realtime_connected ? 'is-ok' : 'is-off'">
          <i class="statusbar__dot" />实时通道
          <b>{{ realtime_connected ? '已连接' : '未连接' }}</b>
        </span>
        <span class="statusbar__item">
          <i class="statusbar__dot" />执行中
          <b>{{ running_count }}</b>
        </span>
        <span v-if="unread_count" class="statusbar__item is-warn">
          <i class="statusbar__dot" />未读
          <b>{{ unread_count }}</b>
        </span>
        <span class="statusbar__right">
          <button type="button" class="statusbar__act" @click.stop="ui.openPalette()">
            <span class="statusbar__kbd">{{ is_mac ? '⌘K' : 'Ctrl K' }}</span>命令面板
          </button>
          <span class="statusbar__sep" />
          <span>{{ username }}</span>
          <span class="statusbar__sep" />
          <span>LOCAL</span>
        </span>
      </footer>
    </div>

    <div v-if="ui.user_menu_open" class="menu-scrim" aria-hidden="true" @click="ui.closeUserMenu()" />
    <Transition name="drop">
      <div
        v-if="ui.user_menu_open"
        ref="menu_ref"
        class="menu"
        role="menu"
        aria-label="用户菜单"
        :style="ui.userMenuStyle()"
        @click.stop
        @keydown="on_menu_keydown"
      >
        <div class="menu-head">
          <span class="menu-avatar">{{ (username || 'U').slice(0, 1).toUpperCase() }}</span>
          <div class="menu-id">
            <div class="menu-name">{{ username }}</div>
            <div class="menu-sub mono">
              <i class="dot" :class="{ on: realtime_connected }" />
              {{ realtime_connected ? 'LIVE' : 'OFFLINE' }}
            </div>
          </div>
        </div>
        <div class="menu-list">
          <button class="menu-item" role="menuitem" @click="open_settings">
            <span>设置</span>
            <span class="menu-hint mono">{{ SETTINGS_SHORTCUT }}</span>
          </button>
          <button class="menu-item" role="menuitem" @click="open_messages">
            <span>消息</span>
            <span v-if="unread_count" class="menu-badge">
              {{ unread_count > 99 ? '99+' : unread_count }}
            </span>
          </button>
          <button class="menu-item" role="menuitem" @click="ui.toggleTheme()">
            <span>主题</span>
            <span class="menu-hint mono">{{ ui.theme === 'dark' ? 'DARK' : 'LIGHT' }}</span>
          </button>
        </div>
        <div class="menu-sep" />
        <button class="menu-item danger" role="menuitem" @click="handle_logout">退出登录</button>
      </div>
    </Transition>

    <!-- 命令面板（Ctrl/⌘ + K） -->
    <CommandPalette />

    <!-- 通知中心 -->
    <NotificationPanel />

    <!--
      计划确认（plan_review 是 WS 事件，可能在任何页面到达）。
      条件挂载 + 异步加载：绝大多数会话不会出现计划确认，
      没必要为它把 Element Plus 弹窗拖进首屏包。

      Wave 2：工作台（/dashboard、/chat/:id）改用中栏内联计划卡（InlinePlanCard），
      这里抑制全局弹窗，保证同一任务同一时刻只有一个可见的计划入口；
      非工作台没有中栏，仍由本弹窗兜底。
    -->
    <!-- Plan 模式的只读计划只在中栏展示，不弹全局确认框 -->
    <PlanReviewDialog
      v-if="
        task_store.plan_review &&
        !task_store.plan_review.readonly &&
        !(is_workbench && pending_plan_is_current)
      "
    />

    <!--
      操作许可（高风险工具执行前，可能在任何页面到达）。
      工作台（/dashboard、/chat/:id）改用中栏内联审批卡（InlineToolApproval），
      这里抑制全局弹窗，避免同一请求出现两个审批入口；
      非工作台没有中栏，仍由本弹窗兜底。
    -->
    <ToolPermissionDialog
      v-if="task_store.tool_permission && !(is_workbench && pending_tool_is_current)"
    />

    <!-- 安全区上报（纯副作用，不渲染可见节点）：把禁区矩形交给 Rust 做避让 -->
    <SafeZoneReporter />
  </div>
</template>

<style scoped>
.shell {
  height: 100vh;
  /* 移动浏览器动态视口：优先 dvh，旧内核回退 100vh */
  height: 100dvh;
  display: flex;
  flex-direction: row;
  overflow: hidden;
  background: var(--bg);
  position: relative;
}

/* 左侧栏拖拽手柄（P3）：视觉上是 1px 分隔线，命中区域 6px */
.side-resizer {
  flex: none;
  width: 6px;
  margin-left: -3px;
  z-index: 20;
  cursor: col-resize;
  background: transparent;
  position: relative;
}
.side-resizer::after {
  content: '';
  position: absolute;
  left: 2.5px;
  top: 0;
  bottom: 0;
  width: 1px;
  background: transparent;
  transition: background 120ms ease;
}
.side-resizer:hover::after,
.shell.is-resizing .side-resizer::after {
  background: var(--accent, #ececec);
}
.shell.is-resizing {
  user-select: none;
  cursor: col-resize;
}
@media (max-width: 768px) {
  .side-resizer {
    display: none;
  }
}

/* 内容区：顶栏 + 主区 + 状态栏，纵向排布，独立滚动 */
.body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

/* 抽屉遮罩（仅 ≤768px 出现） */
.scrim {
  display: none;
  position: fixed;
  inset: 0;
  z-index: 55;
  background: rgba(0, 0, 0, 0.3);
  animation: scrim-fade 220ms var(--ease-out);
}
@keyframes scrim-fade {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

/* 桌面端侧栏折叠后的展开把手：非工作台页面固定在左上角（工作台用顶栏开关） */
.side-handle {
  display: none;
  position: fixed;
  left: 8px;
  top: 12px;
  z-index: 56;
  width: 32px;
  height: 32px;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--glass-bg);
  backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  color: var(--text-2);
  box-shadow: var(--shadow-md);
  cursor: pointer;
}
.side-handle:hover {
  color: var(--text);
  background: var(--surface-hover);
}
.side-handle-enter-active,
.side-handle-leave-active {
  transition:
    opacity 180ms var(--ease-out),
    transform 320ms cubic-bezier(0.22, 1.45, 0.36, 1);
}
.side-handle-enter-from,
.side-handle-leave-to {
  opacity: 0;
  transform: translateX(-10px) scale(0.9);
}
@media (min-width: 769px) {
  .side-handle {
    display: inline-flex;
  }
}

/* 移动端顶栏：52px，桌面端整体隐藏 */
.mbar {
  display: none;
  flex: none;
  align-items: center;
  gap: 8px;
  height: var(--topbar-h);
  padding: 0 8px;
  border-bottom: 1px solid var(--border);
  background: var(--bg);
}
.mbar__btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  /* 仅移动端出现：直接给 44px 触控热区 */
  width: 44px;
  height: 44px;
  flex: none;
  border-radius: var(--radius-md);
  color: var(--text-2);
  transition: background var(--dur-fast) var(--ease-out);
}
.mbar__btn:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.mbar__title {
  font-size: 14px;
  font-weight: var(--fw-medium);
  color: var(--text);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* 用户菜单遮罩：只负责接外部点击，不改变视觉（不是 ≤768px 抽屉遮罩 .scrim） */
.menu-scrim {
  position: fixed;
  inset: 0;
  z-index: 79;
  background: transparent;
}

/* ---------- 用户菜单（工作台左栏也触发它，故保留在外壳里） ---------- */
.menu {
  position: fixed;
  width: 226px;
  padding: var(--sp-1);
  z-index: 80;
  background: var(--surface-elevated);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
}
.menu-list {
  display: flex;
  flex-direction: column;
}
.menu-head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2);
  border-bottom: 1px solid var(--border);
  margin-bottom: var(--sp-1);
}
.menu-avatar {
  width: 30px;
  height: 30px;
  border-radius: var(--radius-pill);
  background: var(--accent);
  color: var(--accent-contrast);
  font-family: var(--font-latin);
  font-weight: var(--fw-semibold);
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.menu-name {
  font-weight: var(--fw-semibold);
  font-size: var(--fs-sm);
}
.menu-sub {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  font-size: var(--fs-nano);
  letter-spacing: 0.12em;
  color: var(--text-3);
  margin-top: 2px;
}
.menu-sub .dot {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--st-idle);
}
.menu-sub .dot.on {
  background: var(--st-running);
}
.menu-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  text-align: left;
  padding: var(--sp-2) var(--sp-2);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text-2);
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.menu-item:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.menu-item.danger:hover {
  color: var(--st-error);
}
.menu-badge {
  min-width: 15px;
  height: 15px;
  padding: 0 var(--sp-1);
  border-radius: var(--radius-pill);
  background: var(--st-error);
  color: var(--text-inverse);
  font-family: var(--font-mono);
  font-size: var(--fs-micro);
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.menu-hint {
  font-size: var(--fs-nano);
  letter-spacing: 0.12em;
  color: var(--text-3);
}
.menu-sep {
  height: 1px;
  background: var(--border);
  margin: var(--sp-1) 0;
}

/* 底部状态栏：26px，常驻玻璃浮层，全等宽小字 */
.statusbar {
  position: relative;
  flex: none;
  height: 26px;
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: 0 var(--sp-3);
  border-top: 1px solid var(--border);
  background: var(--glass-bg);
  backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-3);
  user-select: none;
}
.statusbar__item {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  color: var(--text-3);
}
.statusbar__item b {
  font-weight: var(--fw-medium);
  color: var(--text-2);
}
.statusbar__dot {
  width: 5px;
  height: 5px;
  flex: none;
  border-radius: 50%;
  background: var(--st-idle);
}
.statusbar__item.is-ok .statusbar__dot {
  background: var(--st-running);
}
.statusbar__item.is-ok b {
  color: var(--st-running);
}
.statusbar__item.is-bad .statusbar__dot {
  background: var(--st-error);
}
.statusbar__item.is-bad b {
  color: var(--st-error);
}
.statusbar__item.is-warn .statusbar__dot {
  background: var(--st-waiting);
}
.statusbar__item.is-warn b {
  color: var(--st-waiting);
}
.statusbar__right {
  margin-left: auto;
  display: inline-flex;
  align-items: center;
  gap: var(--sp-2);
  color: var(--text-4);
}
.statusbar__act {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  font: inherit;
  color: var(--text-3);
  padding: 1px var(--sp-1);
  border-radius: var(--radius-sm);
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.statusbar__act:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.statusbar__kbd {
  padding: 0 var(--sp-1);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  color: var(--text-3);
}
.statusbar__sep {
  width: 1px;
  height: 10px;
  background: var(--border);
}

.main {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  background: var(--bg);
}
.main.is-workbench {
  overflow: hidden;
}

/* ---------- 页面转场 ---------- */
.page-enter-active,
.page-leave-active {
  transition:
    opacity 160ms var(--ease-out),
    transform 160ms var(--ease-out);
}
.page-enter-from,
.page-leave-to {
  opacity: 0;
  transform: translateY(5px);
}

/* ---------- 断点 ---------- */
/* 768 以下：侧栏转抽屉，顶栏出汉堡 */
@media (max-width: 768px) {
  .scrim {
    display: block;
  }
  .mbar {
    display: flex;
  }
  .statusbar__right {
    display: none;
  }
}

/* 触屏：用户菜单项补到 44px 触控热区 */
@media (max-width: 767px), (pointer: coarse) {
  .menu-item {
    min-height: 44px;
  }
}

/* 1080 以下：状态栏只留三档核心读数，避免挤成碎片 */
@media (max-width: 1080px) {
  .statusbar {
    gap: var(--sp-2);
  }
  .statusbar__right {
    gap: var(--sp-1);
  }
}

@media (prefers-reduced-motion: reduce) {
  .page-enter-active,
  .page-leave-active {
    transition: none;
  }
  .scrim {
    animation: none;
  }
  .side-handle-enter-active,
  .side-handle-leave-active {
    transition: none;
  }
}
</style>
