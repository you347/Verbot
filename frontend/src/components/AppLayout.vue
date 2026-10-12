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
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useAgentStore } from '@/stores/agent'
import { useNotificationStore } from '@/stores/notification'
import { useUiStore } from '@/stores/ui'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const agent_store = useAgentStore()
const notification_store = useNotificationStore()
const ui = useUiStore()

/** 顶部主导航（与设计稿一致；消息为独立按钮） */
const navs = [
  { to: '/agents', label: '智能体管理' },
  { to: '/tasks', label: '任务' },
  { to: '/outputs', label: '产出' },
  { to: '/skills', label: 'Skill' },
  { to: '/profile', label: '个人中心' }
]

const avatar_menu = ref(false)

const active_nav = computed(() => {
  if (route.path.startsWith('/agents')) return '/agents'
  if (route.path.startsWith('/tasks')) return '/tasks'
  return route.path
})

const username = computed(() => auth.profile?.username ?? '未登录')
const unread_count = computed(() => notification_store.unread_count)
const realtime_connected = computed(() => agent_store.realtime_connected)
const search_text = ref('')

onMounted(() => {
  void notification_store.fetchUnreadCount().catch(() => undefined)
})

function handle_logout(): void {
  avatar_menu.value = false
  auth.logout()
  void router.replace({ name: 'login' })
}

function go(name: string): void {
  avatar_menu.value = false
  void router.push({ name })
}

function submit_search(): void {
  const q = search_text.value.trim()
  if (!q) return
  void router.push({ name: 'search', query: { q } })
}
</script>

<template>
  <div class="shell" @click="avatar_menu = false">
    <header class="topbar" @click.stop>
      <div class="brand">
        <span class="logo">V</span>
        <span class="brand-name">智能体管理</span>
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

        <RouterLink
          to="/messages"
          class="nav-item"
          :class="{ active: route.path.startsWith('/messages') }"
        >
          消息<em v-if="unread_count" class="unread">{{ unread_count > 99 ? '99+' : unread_count }}</em>
        </RouterLink>
      </nav>

      <div class="right">
        <span class="realtime" :class="{ on: realtime_connected }">
          <i class="dot" />{{ realtime_connected ? '实时在线' : '实时离线' }}
        </span>

        <input
          v-model="search_text"
          class="search mono"
          placeholder="⌕ 全局搜索…"
          @keyup.enter="submit_search"
        />

        <button
          class="icon-btn"
          :title="ui.theme === 'dark' ? '切换浅色' : '切换深色'"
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

        <div class="avatar-wrap">
          <button class="avatar" :title="username" @click.stop="avatar_menu = !avatar_menu">
            {{ (username || 'U').slice(0, 1).toUpperCase() }}
          </button>
          <Transition name="drop">
            <div v-if="avatar_menu" class="menu glass-panel" @click.stop>
              <div class="menu-head">
                <div class="menu-name">{{ username }}</div>
                <div class="menu-sub mono">{{ realtime_connected ? '实时通道在线' : '实时通道离线' }}</div>
              </div>
              <button class="menu-item" @click="go('profile')">个人中心</button>
              <button class="menu-item" @click="go('memory')">全局记忆</button>
              <button class="menu-item" @click="go('voice')">桌面语音助手</button>
              <button class="menu-item" @click="go('help')">帮助</button>
              <div class="menu-sep" />
              <button class="menu-item danger" @click="handle_logout">退出登录</button>
            </div>
          </Transition>
        </div>
      </div>
    </header>

    <main class="main">
      <RouterView />
    </main>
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
  color: #fff;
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
.unread {
  font-style: normal;
  margin-left: 5px;
  min-width: 16px;
  height: 16px;
  padding: 0 4px;
  border-radius: 999px;
  background: var(--st-error);
  color: #fff;
  font-size: 10px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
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

.avatar-wrap {
  position: relative;
}
.avatar {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--accent);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}
.menu {
  position: absolute;
  top: 40px;
  right: 0;
  width: 190px;
  padding: 6px;
  z-index: 60;
}
.menu-head {
  padding: 8px 10px 10px;
  border-bottom: 1px solid var(--border);
  margin-bottom: 4px;
}
.menu-name {
  font-weight: 600;
  font-size: 13px;
}
.menu-sub {
  font-size: 11px;
  color: var(--text-3);
  margin-top: 2px;
}
.menu-item {
  display: block;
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
</style>