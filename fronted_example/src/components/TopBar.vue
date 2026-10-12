<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useStore } from '../store'
import { notifications } from '../data/mock'
import MessagePanel from './MessagePanel.vue'

const route = useRoute()
const store = useStore()

const navs = [
  { to: '/agents', label: '智能体管理' },
  { to: '/workbench', label: '任务' },
  { to: '/outputs', label: '产出' },
  { to: '/skills', label: 'Skill' },
  { to: '/profile', label: '个人中心' }
]

const unread = computed(() => notifications.filter(n => n.unread).length)
</script>

<template>
  <header class="topbar">
    <div class="brand">
      <span class="logo">V</span>
      <span class="name">智能体管理</span>
    </div>

    <nav class="nav">
      <router-link
        v-for="n in navs"
        :key="n.to"
        :to="n.to"
        class="nav-item"
        :class="{ active: route.path === n.to }"
      >{{ n.label }}</router-link>

      <div class="msg-wrap">
        <button class="nav-item msg-btn" @click="store.toggleMessages">
          消息<em v-if="unread" class="unread">{{ unread }}</em>
        </button>
        <Transition name="drop">
          <MessagePanel v-if="store.state.messageOpen" />
        </Transition>
      </div>
    </nav>

    <div class="right">
      <div class="search mono">⌕ 全局搜索…</div>
      <button class="theme-btn" :title="store.state.theme === 'dark' ? '切换浅色' : '切换深色'" @click="store.toggleTheme">
        <svg v-if="store.state.theme === 'dark'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/></svg>
        <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z"/></svg>
      </button>
      <div class="avatar" />
    </div>
  </header>
</template>

<style scoped>
.topbar {
  height: 52px;
  display: flex;
  align-items: center;
  gap: 20px;
  padding: 0 20px;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  flex-shrink: 0;
}
.brand { display: flex; align-items: center; gap: 8px; }
.logo {
  width: 24px; height: 24px; border-radius: 6px;
  background: var(--accent); color: #fff;
  display: inline-flex; align-items: center; justify-content: center;
  font-family: var(--font-latin); font-weight: 700; font-size: 13px;
}
.name { font-weight: 600; }
.nav { display: flex; align-items: center; gap: 4px; flex: 1; }
.nav-item {
  padding: 6px 12px;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  text-decoration: none;
  font-size: 13px;
}
.nav-item:hover { color: var(--text); }
.nav-item.active { color: var(--accent-text); background: var(--accent-tint); }
.msg-wrap { position: relative; }
.msg-btn { position: relative; }
.unread {
  font-style: normal;
  margin-left: 4px;
  min-width: 16px; height: 16px;
  border-radius: 999px;
  background: var(--st-error); color: #fff;
  font-size: 10px;
  display: inline-flex; align-items: center; justify-content: center;
  padding: 0 4px;
}
.right { display: flex; align-items: center; gap: 12px; }
.search {
  width: 220px;
  padding: 7px 12px;
  font-size: 12px;
  color: var(--text-3);
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}
.theme-btn {
  width: 32px; height: 32px;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: var(--radius-sm);
  color: var(--text-2);
}
.theme-btn:hover { background: var(--surface-2); color: var(--text); }
.avatar { width: 28px; height: 28px; border-radius: 50%; background: var(--accent); }
</style>
