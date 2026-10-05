<script setup lang="ts">
/**
 * 本文件用途：登录后的主框架（侧边导航 + 顶栏 + 内容区）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 —— 页面清单（菜单项与路由一一对应，路径 snake_case）
 *   - contracts/ws/events.md 5.4 —— 通知未读角标
 * 主要责任：
 *   1. 渲染导航菜单与路由出口；
 *   2. 顶栏展示实时通道在线状态与未读通知数；
 *   3. 提供个人中心入口与退出登录。
 * 说明：未读数量在挂载时通过 HTTP 拉取一次真实值，后续由 WebSocket notification 事件累加。
 */
import { computed, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useAgentStore } from '@/stores/agent'
import { useNotificationStore } from '@/stores/notification'
import StatusDot from '@/components/StatusDot.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const agent_store = useAgentStore()
const notification_store = useNotificationStore()

/** 导航菜单（index 为路由路径，与 router/index.ts 一致） */
const menus = [
  { index: '/dashboard', label: '工作台' },
  { index: '/agents', label: '智能体' },
  { index: '/tasks', label: '任务' },
  { index: '/messages', label: '消息' },
  { index: '/outputs', label: '产出' },
  { index: '/skills', label: '技能' },
  { index: '/memory', label: '记忆' },
  { index: '/search', label: '搜索' },
  { index: '/voice', label: '语音助手' }
]

/** 当前激活菜单：详情页归属到列表页 */
const active_menu = computed(() => {
  if (route.path.startsWith('/agents')) return '/agents'
  if (route.path.startsWith('/tasks')) return '/tasks'
  return route.path
})

const page_title = computed(() => (route.meta.title as string | undefined) ?? '工作台')
const username = computed(() => auth.profile?.username ?? '未登录')
const unread_count = computed(() => notification_store.unread_count)
const realtime_connected = computed(() => agent_store.realtime_connected)

onMounted(() => {
  // 拉取一次真实未读数，避免刷新后角标丢失
  void notification_store.fetchUnreadCount().catch(() => undefined)
})

function handle_logout(): void {
  // 清理本地会话并断开 WebSocket（见 stores/auth.ts clearSession）
  auth.logout()
  void router.replace({ name: 'login' })
}

function handle_user_command(command: string): void {
  if (command === 'logout') {
    handle_logout()
    return
  }
  if (command === 'profile') void router.push({ name: 'profile' })
  if (command === 'help') void router.push({ name: 'help' })
}
</script>

<template>
  <el-container class="app-layout">
    <el-aside class="app-layout__aside" width="220px">
      <div class="app-layout__brand">
        <span class="app-layout__brand-name">Verbot</span>
        <span class="app-layout__brand-sub">沃博特 · 多智能体助手</span>
      </div>
      <el-menu
        class="app-layout__menu"
        :default-active="active_menu"
        router
        background-color="transparent"
        text-color="#c9d1e6"
        active-text-color="#ffffff"
      >
        <el-menu-item v-for="menu in menus" :key="menu.index" :index="menu.index">
          {{ menu.label }}
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header class="app-layout__header" height="56px">
        <h1 class="app-layout__title">{{ page_title }}</h1>

        <div class="app-layout__header-right">
          <span class="app-layout__realtime">
            <StatusDot :status="realtime_connected ? 'running' : 'error'" />
            <span class="app-layout__realtime-text">
              {{ realtime_connected ? '实时通道在线' : '实时通道离线' }}
            </span>
          </span>

          <el-badge :value="unread_count" :hidden="unread_count === 0" class="app-layout__badge">
            <el-button size="small" @click="router.push({ name: 'messages' })">消息</el-button>
          </el-badge>

          <el-dropdown @command="handle_user_command">
            <span class="app-layout__user">
              {{ username }}
              <span class="app-layout__user-caret">▾</span>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">个人中心</el-dropdown-item>
                <el-dropdown-item command="help">帮助</el-dropdown-item>
                <el-dropdown-item divided command="logout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <el-main class="app-layout__main">
        <!-- 业务页面出口；工作台/任务/语音等页面结构见 src/views -->
        <RouterView />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.app-layout {
  height: 100vh;
}

.app-layout__aside {
  background: var(--verbot-color-sidebar);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.app-layout__brand {
  display: flex;
  flex-direction: column;
  padding: var(--verbot-space-md);
  border-bottom: 1px solid rgba(255, 255, 255, 0.08);
}

.app-layout__brand-name {
  color: #ffffff;
  font-size: 18px;
  font-weight: 700;
  letter-spacing: 0.5px;
}

.app-layout__brand-sub {
  color: #8a97b8;
  font-size: 12px;
}

.app-layout__menu {
  border-right: none;
  flex: 1;
  overflow-y: auto;
}

.app-layout__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--verbot-space-md);
  background: var(--verbot-color-surface);
  border-bottom: 1px solid var(--verbot-color-border);
}

.app-layout__title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
}

.app-layout__header-right {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-md);
}

.app-layout__realtime {
  display: inline-flex;
  align-items: center;
  gap: var(--verbot-space-xs);
}

.app-layout__realtime-text {
  font-size: 12px;
  color: var(--verbot-color-text-secondary);
}

.app-layout__user {
  display: inline-flex;
  align-items: center;
  gap: var(--verbot-space-xs);
  cursor: pointer;
  color: var(--verbot-color-text);
  font-size: 13px;
  outline: none;
}

.app-layout__user-caret {
  font-size: 10px;
  color: var(--verbot-color-text-secondary);
}

.app-layout__main {
  background: var(--verbot-color-bg);
  padding: 0;
  overflow-y: auto;
}
</style>