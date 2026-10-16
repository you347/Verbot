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
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useAgentStore } from '@/stores/agent'
import { useNotificationStore } from '@/stores/notification'
import { useUiStore } from '@/stores/ui'
import VoiceOrb from '@/components/VoiceOrb.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const agent_store = useAgentStore()
const notification_store = useNotificationStore()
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
const search_text = ref('')

onMounted(() => {
  void notification_store.fetchUnreadCount().catch(() => undefined)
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

function submit_search(): void {
  const q = search_text.value.trim()
  if (!q) return
  void router.push({ name: 'search', query: { q } })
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
  <div class="shell" @click="ui.closeUserMenu()">
    <header v-if="!is_workbench" class="topbar" @click.stop>
      <button class="back-btn" title="返回工作台" @click="router.push({ name: 'dashboard' })">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M19 12H5m0 0 6-6m-6 6 6 6" />
        </svg>
        工作台
      </button>
      <div class="brand">
        <span class="logo">V</span>
        <span class="brand-name">{{ page_title }}</span>
      </div>

      <nav class="nav">
        <RouterLink
          v-for="n in navs"
          :key="n.to"
          :to="n.to"
          class="nav-item"
          :class="{ active: active_nav === n.to }"
        >
          {{ n.label }}
        </RouterLink>
      </nav>

      <div class="right">
        <span class="realtime" :class="{ on: realtime_connected }">
          <i class="dot" />{{ realtime_connected ? '实时在线' : '实时离线' }}
        </span>

        <input
          v-model="search_text"
          class="search mono"
          type="search"
          aria-label="全局搜索"
          placeholder="⌕ 全局搜索…"
          @keyup.enter="submit_search"
        />

        <button
          class="icon-btn"
          :title="ui.theme === 'dark' ? '切换浅色' : '切换深色'"
          :aria-label="ui.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'"
          @click.stop="ui.toggleTheme()"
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

    <main class="main" :class="{ 'is-workbench': is_workbench }">
      <RouterView />
    </main>

    <Transition name="drop">
      <div
        v-if="ui.user_menu_open"
        ref="menu_ref"
        class="menu glass-panel"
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
              {{ realtime_connected ? '实时通道在线' : '实时通道离线' }}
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
          <span class="menu-hint mono">{{ ui.theme === 'dark' ? '深色' : '浅色' }}</span>
        </button>
        <button class="menu-item danger" role="menuitem" @click="handle_logout">退出登录</button>
      </div>
    </Transition>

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
}

.topbar {
  height: 52px;
  flex-shrink: 0;
  display: flex;
  align-items: center;
  gap: 20px;
  padding: 0 20px;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
}

.back-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 6px 10px;
  border-radius: var(--radius-sm);
  font-size: 13px;
  color: var(--text-2);
  border: 1px solid var(--border);
  background: var(--surface-2);
}
.back-btn:hover {
  color: var(--text);
  border-color: var(--text-3);
}
.brand {
  display: flex;
  align-items: center;
  gap: 8px;
}
.logo {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  background: var(--accent);
  color: var(--text-inverse);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-family: var(--font-latin);
  font-weight: 700;
  font-size: 13px;
}
.brand-name {
  font-weight: 600;
}

.nav {
  display: flex;
  align-items: center;
  gap: 4px;
  flex: 1;
}
.nav-item {
  display: inline-flex;
  align-items: center;
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  font-size: 13px;
  transition: color 0.15s, background 0.15s;
}
.nav-item:hover {
  color: var(--text);
}
.nav-item.active {
  color: var(--accent-text);
  background: var(--accent-tint);
}
.right {
  display: flex;
  align-items: center;
  gap: 12px;
}
.realtime {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-3);
}
.realtime .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--st-idle);
}
.realtime.on .dot {
  background: var(--st-running);
  animation: pulse 1.4s ease-in-out infinite;
}
.search {
  width: 200px;
  padding: 7px 12px;
  font-size: 12px;
}
.icon-btn {
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  color: var(--text-2);
}
.icon-btn:hover {
  background: var(--surface-2);
  color: var(--text);
}

.avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--accent);
  color: var(--text-inverse);
  font-size: 12px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.menu {
  position: fixed;
  width: 230px;
  padding: 6px;
  z-index: 80;
}
.menu-list {
  display: flex;
  flex-direction: column;
}
.menu-head {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 4px;
}
.menu-avatar {
  width: 34px;
  height: 34px;
  border-radius: 50%;
  background: var(--accent);
  color: var(--text-inverse);
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.menu-name {
  font-weight: 600;
  font-size: 13px;
}
.menu-sub {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 11px;
  color: var(--text-3);
  margin-top: 2px;
}
.menu-sub .dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-idle);
}
.menu-sub .dot.on {
  background: var(--st-running);
  animation: pulse 1.4s ease-in-out infinite;
}
.menu-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  text-align: left;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  font-size: 13px;
  color: var(--text-2);
}
.menu-item:hover {
  background: var(--surface-2);
  color: var(--text);
}
.menu-item.danger:hover {
  color: var(--st-error);
}
.menu-badge {
  min-width: 16px;
  height: 16px;
  padding: 0 5px;
  border-radius: 999px;
  background: var(--st-error);
  color: var(--text-inverse);
  font-size: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.menu-hint {
  font-size: 11px;
  color: var(--text-3);
}
.menu-sep {
  height: 1px;
  background: var(--border);
  margin: 4px 0;
}

.main {
  flex: 1;
  overflow-y: auto;
  background: var(--bg);
}
.main.is-workbench {
  overflow: hidden;
}
</style>