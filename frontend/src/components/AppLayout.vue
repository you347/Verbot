<script setup lang="ts">
/**
 * 本文件用途：登录后的主框架（Verbot 顶部导航壳）。
 * 依据契约：
 *   - 本地Agent系统前端页面.pdf（顶部导航：品牌 + 智能体管理/任务/产出/消息/Skill/个人中心 + 全局搜索 + 主题切换 + 头像）
 *   - fronted_example/src/components/TopBar.vue（参考实现外壳）
 *   - contracts/ws/events.md 5.4 —— 通知未读角标
 * 主要责任：
 *   1. 渲染顶部导航与内容区出口；
 *   2. 提供深/浅主题切换（stores/ui）与实时通道状态；
 *   3. 消息未读角标（HTTP 拉一次 + WebSocket notification 事件累加）；
 *   4. 头像菜单：个人中心 / 全局记忆 / 语音助手 / 全局搜索 / 帮助 / 退出。
 * 说明：未改造页面仍走 Element Plus 与 @/styles/index.css；本壳使用 @/styles/theme.css 令牌。
 */
import { computed, defineAsyncComponent, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'

/** 计划确认按需加载（见模板注释） */
const PlanReviewDialog = defineAsyncComponent(
  () => import('@/components/PlanReviewDialog.vue')
)
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useAgentStore } from '@/stores/agent'
import { useNotificationStore } from '@/stores/notification'
import { useUiStore } from '@/stores/ui'
import VoiceOrb from '@/components/VoiceOrb.vue'
import CommandPalette from '@/components/CommandPalette.vue'
import NotificationPanel from '@/components/NotificationPanel.vue'

import { useHealthStore } from '@/stores/health'
import { useTaskStore } from '@/stores/task'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const agent_store = useAgentStore()
const notification_store = useNotificationStore()
const health = useHealthStore()
const task_store = useTaskStore()
const ui = useUiStore()

/** 顶部主导航（与设计稿一致；消息/技能/个人中心已收敛到头像弹窗） */
const navs = [
  { to: '/agents', label: '智能体管理' },
  { to: '/tasks', label: '任务' },
  { to: '/outputs', label: '产出' }
]

/** 头像弹窗内的二级入口（消息/技能/个人中心等） */
const menu_items = [
  { name: 'messages', label: '消息' },
  { name: 'skills', label: '技能' },
  { name: 'profile', label: '个人中心' },
  { name: 'memory', label: '全局记忆' },
  { name: 'voice', label: '桌面语音助手' },
  { name: 'help', label: '帮助' }
]

const active_nav = computed(() => {
  if (route.path.startsWith('/agents')) return '/agents'
  if (route.path.startsWith('/tasks')) return '/tasks'
  return route.path
})

const username = computed(() => auth.profile?.username ?? '未登录')
/** 页眉标题：跟随当前路由的 meta.title（动态页面名） */
const page_title = computed(() => (route.meta.title as string | undefined) ?? 'Verbot')
/** 工作台（/dashboard）为独立三栏布局：隐藏顶栏，由页面自身渲染左栏导航 */
const is_workbench = computed(() => route.path.startsWith('/dashboard'))
const unread_count = computed(() => notification_store.unread_count)
const realtime_connected = computed(() => agent_store.realtime_connected)
/** macOS 上把快捷键提示写成 ⌘K，其余写 Ctrl K */
const is_mac = /mac/i.test(navigator.platform) || /mac/i.test(navigator.userAgent)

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

onMounted(() => {
  void notification_store.fetchUnreadCount().catch(() => undefined)
  // 状态栏探针：登录后的页面才挂载，所以在这里启停即可
  health.start()
  if (!task_store.tasks.length) void task_store.fetchTasks().catch(() => undefined)
})

onUnmounted(() => {
  health.stop()
})

function handle_logout(): void {
  ui.closeUserMenu()
  auth.logout()
  void router.replace({ name: 'login' })
}

function go(name: string): void {
  ui.closeUserMenu()
  void router.push({ name })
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
  <div class="shell" @click="ui.closeUserMenu(); ui.closeNotification()">
    <!-- 图框：视口内一圈细线 + 四角刻线（工程制图的图纸边界） -->
    <div class="frame" aria-hidden="true" />

    <header v-if="!is_workbench" class="topbar" @click.stop>
      <button class="back-btn" title="返回工作台" @click="router.push({ name: 'dashboard' })">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M19 12H5m0 0 6-6m-6 6 6 6" />
        </svg>
        工作台
      </button>

      <div class="brand">
        <span class="logo" aria-hidden="true" />
        <span class="brand-name">Verbot</span>
        <span class="brand-tag mono">CONSOLE</span>
      </div>

      <nav class="nav">
        <RouterLink
          v-for="(n, i) in navs"
          :key="n.to"
          :to="n.to"
          class="nav-item"
          :class="{ active: active_nav === n.to }"
        >
          <span class="nav-no mono">{{ String(i + 1).padStart(2, '0') }}</span>
          {{ n.label }}
        </RouterLink>
      </nav>

      <div class="right">
        <span class="realtime" :class="{ on: realtime_connected }">
          <i class="dot" />{{ realtime_connected ? '实时在线' : '实时离线' }}
        </span>

        <button
          class="bell"
          :class="{ 'has-unread': unread_count > 0 }"
          type="button"
          :aria-label="`通知${unread_count ? `，${unread_count} 条未读` : ''}`"
          @click.stop="ui.toggleNotification()"
        >
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
            <path d="M18 8a6 6 0 1 0-12 0c0 6-2 7-2 7h16s-2-1-2-7" />
            <path d="M13.7 20a2 2 0 0 1-3.4 0" />
          </svg>
          <span v-if="unread_count" class="bell__badge mono">{{ unread_count > 99 ? '99+' : unread_count }}</span>
        </button>

        <button class="search-trigger" type="button" aria-label="打开命令面板" @click.stop="ui.openPalette()">
          <span class="search-trigger__glyph mono" aria-hidden="true">⌕</span>
          <span class="search-trigger__text">搜索或跳转…</span>
          <span class="search-trigger__kbd mono">{{ is_mac ? '⌘K' : 'Ctrl K' }}</span>
        </button>

        <button
          class="icon-btn"
          :title="ui.theme === 'dark' ? '切换浅色' : '切换深色'"
          :aria-label="ui.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'"
          @click.stop="swap_theme"
        >
          <svg v-if="ui.theme === 'dark'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4" />
          </svg>
          <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z" />
          </svg>
        </button>

        <button
          class="avatar"
          :title="username"
          aria-haspopup="menu"
          :aria-expanded="ui.user_menu_open"
          aria-label="用户菜单"
          @click.stop="ui.toggleUserMenu($event)"
        >
          {{ (username || 'U').slice(0, 1).toUpperCase() }}
        </button>
      </div>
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
        <button type="button" class="statusbar__act" @click="ui.openPalette()">
          <span class="statusbar__kbd">{{ is_mac ? '⌘K' : 'Ctrl K' }}</span>命令面板
        </button>
        <span class="statusbar__sep" />
        <span>{{ username }}</span>
        <span class="statusbar__sep" />
        <span>LOCAL</span>
      </span>
    </footer>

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
          <button v-for="m in menu_items" :key="m.name" class="menu-item" role="menuitem" @click="go(m.name)">
            <span>{{ m.label }}</span>
            <span v-if="m.name === 'messages' && unread_count" class="menu-badge">
              {{ unread_count > 99 ? '99+' : unread_count }}
            </span>
          </button>
        </div>
        <div class="menu-sep" />
        <button class="menu-item" role="menuitem" @click="ui.toggleTheme()">
          <span>外观</span>
          <span class="menu-hint mono">{{ ui.theme === 'dark' ? 'DARK' : 'LIGHT' }}</span>
        </button>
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
    -->
    <PlanReviewDialog v-if="task_store.plan_review" />

    <!-- 全局语音助手「加速球」浮窗（浏览器内浮动；仅登录后的页面可见） -->
    <VoiceOrb />
  </div>
</template>

<style scoped>
.shell {
  height: 100vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg);
  position: relative;
}

/* 图框角标：全局装置，定义在 styles/theme.css（此处不再重复定义，避免同名规则打架） */

/* 顶栏：玻璃导航 + 发丝收口（2px 墨线版退役，分隔靠色差与阴影） */
.topbar {
  position: relative;
  height: 54px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: var(--sp-4);
  padding: 0 var(--sp-5);
  background: var(--glass-bg);
  backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  -webkit-backdrop-filter: blur(var(--glass-blur)) saturate(180%);
  border-bottom: var(--line-hair) solid var(--border);
  box-shadow: var(--shadow-sm);
  z-index: 30;
}

.back-btn {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-1) var(--sp-2);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text-2);
  border: 1px solid var(--border-strong);
  transition:
    color var(--dur-mid) var(--ease-out),
    border-color var(--dur-mid) var(--ease-out),
    transform var(--dur-fast) var(--ease-out);
}
.back-btn:hover {
  color: var(--text);
  border-color: var(--text-3);
}
.back-btn:active {
  transform: translateY(1px);
}

.brand {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  padding-right: var(--sp-1);
  flex: none;
}
.logo {
  width: 22px;
  height: 22px;
  flex: none;
  align-self: center;
  background-color: var(--accent);
  -webkit-mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
  mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
}
.brand-name {
  font-family: var(--font-latin);
  font-weight: var(--fw-bold);
  font-size: var(--fs-lg);
  letter-spacing: 0.01em;
}
.brand-tag {
  font-size: var(--fs-nano);
  letter-spacing: 0.2em;
  color: var(--text-3);
}

/* 导航：带编号，像图纸的图号索引。
   min-width:0 + 自身横向滚动，保证窄屏时是"划着看"而不是逐字竖排。 */
.nav {
  display: flex;
  align-items: stretch;
  gap: 2px;
  flex: 1;
  min-width: 0;
  height: 100%;
  overflow-x: auto;
  scrollbar-width: none;
}
.nav::-webkit-scrollbar {
  width: 0;
  height: 0;
}
.nav-item {
  position: relative;
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: var(--sp-2);
  padding: 0 var(--sp-3);
  white-space: nowrap;
  color: var(--text-2);
  font-size: var(--fs-sm);
  transition:
    color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out);
}
.nav-no {
  font-size: var(--fs-nano);
  color: var(--text-4);
  letter-spacing: 0.06em;
  transition: color var(--dur-mid) var(--ease-out);
}
.nav-item:hover {
  color: var(--text);
  background: var(--surface-2);
}
.nav-item:hover .nav-no {
  color: var(--text-3);
}
/* 选中：底部 2px 主色指示条（圆角端点）+ 文字转实色。
   贴在 bottom:0 而不是 -2px —— nav 现在会横向滚动，越界的伪元素会被裁掉。 */
.nav-item.active {
  color: var(--text);
  font-weight: var(--fw-medium);
}
.nav-item.active::after {
  content: '';
  position: absolute;
  left: 10px;
  right: 10px;
  bottom: 0;
  height: 2px;
  border-radius: 2px;
  background: var(--accent);
}
.nav-item.active .nav-no {
  color: var(--accent);
}

.right {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex: none;
}
.realtime {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-1);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  color: var(--text-3);
}
.realtime .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-idle);
}
.realtime.on .dot {
  background: var(--st-running);
  animation: pulse 1.4s ease-in-out infinite;
}
/* 搜索触发器：长得像输入框，但实际是命令面板入口 */
.search-trigger {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  width: 216px;
  height: 30px;
  padding: 0 var(--sp-2) 0 var(--sp-2);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text-3);
  transition:
    box-shadow 200ms ease,
    border-color 200ms ease,
    background 200ms ease,
    color 200ms ease;
}
.search-trigger:hover {
  border-color: color-mix(in srgb, var(--text) 22%, transparent);
  color: var(--text-2);
  background: var(--surface-elevated);
}
.search-trigger__glyph {
  font-size: var(--fs-xs);
  flex: none;
}
.search-trigger__text {
  flex: 1;
  min-width: 0;
  text-align: left;
  font-size: var(--fs-xs);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.search-trigger__kbd {
  flex: none;
  padding: 1px var(--sp-1);
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  letter-spacing: 0.06em;
  color: var(--text-4);
}

/* 通知铃铛 */
.bell {
  position: relative;
  width: 30px;
  height: 30px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  transition:
    background var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out);
}
.bell:hover {
  background: var(--surface-2);
  color: var(--text);
}
.bell.has-unread {
  color: var(--text);
}
.bell__badge {
  position: absolute;
  top: 2px;
  right: 1px;
  min-width: 13px;
  height: 13px;
  padding: 0 var(--sp-1);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  background: var(--st-error);
  color: var(--accent-contrast);
  font-size: var(--fs-nano);
  line-height: 1;
}
.icon-btn {
  width: 30px;
  height: 30px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  transition:
    background var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out);
}
.icon-btn:hover {
  background: var(--surface-2);
  color: var(--text);
}

/* 头像 */
.avatar {
  width: 27px;
  height: 27px;
  border-radius: var(--radius-md);
  background: var(--accent);
  color: var(--accent-contrast);
  font-family: var(--font-latin);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  transition: transform var(--dur-fast) var(--ease-out);
}
.avatar:active {
  transform: scale(0.94);
}

.menu {
  position: fixed;
  width: 226px;
  padding: var(--sp-1);
  z-index: 80;
  background: var(--surface-elevated);
  border: none;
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
  border-radius: var(--radius-md);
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
  background: var(--surface-2);
  color: var(--text);
}
.menu-item.danger:hover {
  color: var(--st-error);
}
.menu-badge {
  min-width: 15px;
  height: 15px;
  padding: 0 var(--sp-1);
  border-radius: var(--radius-sm);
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
  transition: background var(--dur-fast) var(--ease-out), color var(--dur-fast) var(--ease-out);
}
.statusbar__act:hover {
  background: var(--surface-2);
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

/* ---------- 窄屏让位 ----------
 * 顶栏的可读优先级只有三档：导航 > 搜索 > 其余。
 * 实时状态与返回按钮在状态栏和导航里已有等价物，窄屏时先退场，
 * 而不是把每一档都压成看不懂的碎片。 */
@media (max-width: 1180px) {
  .topbar {
    gap: var(--sp-3);
  }
  .brand-tag,
  .realtime {
    display: none;
  }
  .search-trigger {
    width: 168px;
  }
}
@media (max-width: 960px) {
  /* 只收文字、留箭头：返回工作台是功能，不能因为窄屏就消失 */
  .back-btn {
    gap: 0;
    padding: var(--sp-1) var(--sp-2);
    font-size: 0;
  }
  .nav-item {
    padding: 0 var(--sp-2);
  }
  .search-trigger {
    width: 92px;
  }
  .search-trigger__text {
    display: none;
  }
}
</style>
