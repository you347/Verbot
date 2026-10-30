<script setup lang="ts">
/**
 * 左侧栏（260px）：品牌 + 新建 + 可折叠任务列表 + 分组导航 + 底部账号区。
 *
 * 任务中心不再是一个独立页面入口：任务列表本身就是侧栏里可以下拉/收起的一块，
 * 一行一个任务，点进去就是该任务的聊天区。数据来源全部为真实 store：
 * 任务读 task_store.tasks（接口返回，最多取 20 条），未读角标读 notification_store.unread_count
 * —— 这里不造任何演示数据。
 * 主题切换与退出登录不在此处实现：分别上抛 toggle-theme / logout，由 AppLayout 处理
 * （主题切换要用 View Transitions 做圆形揭示，逻辑留在壳里）。
 */
import { computed, ref } from 'vue'
import { RouterLink } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { useNotificationStore } from '@/stores/notification'
import { useTaskStore } from '@/stores/task'
import { useUiStore } from '@/stores/ui'
import { status_meta } from '@/utils/status'
import type { TaskListItem } from '@/api/task'
import AppIcon from './AppIcon.vue'
import SidebarNavItem from './SidebarNavItem.vue'
import type { IconName } from './icons'

defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: []; 'toggle-theme': [event: MouseEvent]; logout: [] }>()

const auth = useAuthStore()
const notification = useNotificationStore()
const task_store = useTaskStore()
const ui = useUiStore()

interface NavLink {
  to: string
  label: string
  icon: IconName
  badge?: number | null
}

const main_links: NavLink[] = [
  { to: '/dashboard', label: '工作台', icon: 'grid' },
  { to: '/outputs', label: '产出', icon: 'library' },
  { to: '/reports', label: '简报', icon: 'doc' }
]

const agent_links: NavLink[] = [
  { to: '/agents', label: '智能体管理', icon: 'sparkle' },
  { to: '/skills', label: '技能中心', icon: 'code' },
  { to: '/memory', label: '记忆管理', icon: 'archive' },
  { to: '/voice', label: '语音助手', icon: 'mic' }
]

const username = computed(() => auth.profile?.username ?? '未登录')
const initial = computed(() => (username.value || 'U').slice(0, 1).toUpperCase())
const unread_count = computed(() => notification.unread_count)
const unread_text = computed(() =>
  unread_count.value > 99 ? '99+' : String(unread_count.value)
)

const system_links = computed<NavLink[]>(() => [
  { to: '/schedules', label: '定时任务', icon: 'clock' },
  { to: '/messages', label: '消息中心', icon: 'bell', badge: unread_count.value },
  { to: '/usage', label: '用量与成本', icon: 'chart' },
  { to: '/help', label: '帮助', icon: 'help' }
])

/** 任务行的状态点：颜色只取 utils/status.ts 的 --st-* 令牌，状态真实 */
const task_dot = (status: string): string => status_meta(status).color

/** 任务行提示：标题 + 中文状态名（status 原文不直接露给用户） */
const task_title = (t: TaskListItem, turns = 1): string =>
  `${t.title || `任务 #${t.id}`} · ${status_meta(t.status).label}${turns > 1 ? ` · ${turns} 轮` : ''}`

/** 排序用的时间戳：解析不出就退化到 id（后端 id 自增，方向一致） */
const time_of = (t: TaskListItem): number => Date.parse(t.created_at) || t.id

type SessionedTask = TaskListItem & { session_id?: string | null }

/**
 * 侧栏的一行 = 一个聊天会话（不是一条任务记录）。
 *
 * 后端还没下发 session_id，这里用 `session_id ?? String(id)` 兜底：现阶段每条任务
 * 各自成行，与改造前一致；02/后端把 session_id 打通之后，同一个聊天区的多轮会
 * 自动并成一行并显示轮次，这里不需要再改。
 * 不用 title 兜底合并——库里已有同名的独立任务，按标题并会把两个真任务并掉。
 */
const sessions = computed(() => {
  const map = new Map<string, { key: string; latest: SessionedTask; count: number }>()
  for (const raw of task_store.tasks) {
    const t = raw as SessionedTask
    const key = t.session_id ?? String(t.id)
    const hit = map.get(key)
    if (!hit) {
      map.set(key, { key, latest: t, count: 1 })
      continue
    }
    hit.count += 1
    if (time_of(t) > time_of(hit.latest)) hit.latest = t
  }
  const list = [...map.values()]
  list.sort((a, b) => Number(Boolean(b.latest.pinned)) - Number(Boolean(a.latest.pinned)))
  return list.slice(0, 20)
})

/** 任务列表折叠态：默认展开，选择记在本地，重开浏览器保持 */
const TASKS_OPEN_KEY = 'verbot_side_tasks_open'
const tasks_open = ref(localStorage.getItem(TASKS_OPEN_KEY) !== '0')
function toggle_tasks() {
  tasks_open.value = !tasks_open.value
  localStorage.setItem(TASKS_OPEN_KEY, tasks_open.value ? '1' : '0')
}

const theme_label = computed(() =>
  ui.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'
)
</script>

<template>
  <aside class="side" :class="{ 'is-open': open }" aria-label="主导航">
    <div class="side__brand">
      <RouterLink to="/dashboard" class="side__brand-link" aria-label="Verbot 工作台">
        <span class="side__mark" aria-hidden="true" />
        <span class="side__name">Verbot</span>
      </RouterLink>
      <div class="side__brand-act">
        <button
          type="button"
          class="sbtn"
          :aria-label="unread_count ? `通知中心，${unread_count} 条未读` : '通知中心'"
          title="通知中心"
          @click.stop="ui.toggleNotification()"
        >
          <AppIcon name="bell" :size="18" />
          <span v-if="unread_count" class="sbtn__badge">{{ unread_text }}</span>
        </button>
        <button type="button" class="sbtn side__close" aria-label="收起侧栏" @click="emit('close')">
          <AppIcon name="panelLeft" :size="18" />
        </button>
      </div>
    </div>

    <div class="side__scroll">
      <div class="side__group">
        <SidebarNavItem to="/tasks?new=1" label="新建任务" icon="pencil" />
        <SidebarNavItem to="/search" label="搜索" icon="search" />
      </div>

      <div class="side__group">
        <button
          type="button"
          class="side__head"
          :aria-expanded="tasks_open"
          aria-controls="side-tasks"
          @click="toggle_tasks"
        >
          <span>任务</span>
          <i class="side__count" v-if="sessions.length">{{ sessions.length }}</i>
          <AppIcon
            name="chevronDown"
            :size="14"
            class="side__chev"
            :class="{ 'is-closed': !tasks_open }"
          />
        </button>
        <div v-show="tasks_open" id="side-tasks" class="side__tasks">
          <SidebarNavItem
            v-for="s in sessions"
            :key="s.key"
            :to="`/tasks/${s.latest.id}`"
            :label="s.latest.title || `任务 #${s.latest.id}`"
            :dot="task_dot(s.latest.status)"
            :count="s.count"
            :title="task_title(s.latest, s.count)"
            muted
          />
          <p v-if="!sessions.length" class="side__empty">还没有任务</p>
        </div>
      </div>

      <div class="side__group">
        <SidebarNavItem
          v-for="n in main_links"
          :key="n.to"
          :to="n.to"
          :label="n.label"
          :icon="n.icon"
        />
      </div>

      <div class="side__group">
        <p class="side__caption">智能体</p>
        <SidebarNavItem
          v-for="n in agent_links"
          :key="n.to"
          :to="n.to"
          :label="n.label"
          :icon="n.icon"
        />
      </div>

      <div class="side__group">
        <p class="side__caption">系统</p>
        <SidebarNavItem
          v-for="n in system_links"
          :key="n.to"
          :to="n.to"
          :label="n.label"
          :icon="n.icon"
          :badge="n.badge"
        />
      </div>
    </div>

    <div class="side__foot">
      <RouterLink to="/usage" class="side__upgrade">
        <AppIcon name="sparkle" :size="18" />
        <span class="side__upgrade-txt">
          <b>用量与额度</b>
          <i>查看本月消耗与限额</i>
        </span>
      </RouterLink>

      <div class="side__acct">
        <RouterLink to="/profile" class="acct" :title="username">
          <span class="acct__avatar">{{ initial }}</span>
          <span class="acct__name">{{ username }}</span>
        </RouterLink>
        <button
          type="button"
          class="sbtn"
          :aria-label="theme_label"
          :title="theme_label"
          @click="emit('toggle-theme', $event)"
        >
          <AppIcon :name="ui.theme === 'dark' ? 'sun' : 'moon'" :size="18" />
        </button>
        <button type="button" class="sbtn" aria-label="退出登录" title="退出登录" @click="emit('logout')">
          <AppIcon name="logout" :size="18" />
        </button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.side {
  flex: none;
  display: flex;
  flex-direction: column;
  width: var(--shell-w);
  height: 100%;
  background: var(--shell-bg);
  border-right: 1px solid var(--shell-border);
}

/* ---------- 品牌区 52px ---------- */
.side__brand {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: var(--topbar-h);
  padding: 0 8px 0 12px;
}
.side__brand-link {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  color: var(--text);
  border-radius: var(--radius-md);
}
.side__mark {
  width: 20px;
  height: 20px;
  flex: none;
  background-color: var(--text);
  -webkit-mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
  mask: url('@/assets/brand/verbot-mark.png') center / contain no-repeat;
}
.side__name {
  font-family: var(--font-latin);
  font-size: 16px;
  font-weight: var(--fw-bold);
  letter-spacing: 0.01em;
  white-space: nowrap;
}
.side__brand-act {
  display: flex;
  align-items: center;
  gap: 2px;
}

/* ---------- 图标按钮（32×32，圆形） ---------- */
.sbtn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
  border-radius: var(--radius-pill);
  color: var(--text-2);
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.sbtn:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.sbtn__badge {
  position: absolute;
  top: 1px;
  right: 1px;
  min-width: 15px;
  height: 15px;
  padding: 0 4px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-pill);
  background: var(--st-error);
  color: var(--text-inverse);
  font-family: var(--font-mono);
  font-size: var(--fs-nano);
  line-height: 1;
}
/* 抽屉模式才有"收起"按钮 */
.side__close {
  display: none;
}

/* ---------- 导航滚动区 ---------- */
.side__scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 4px 8px 8px;
}
.side__group + .side__group {
  margin-top: 2px;
}
.side__caption {
  margin: 0;
  padding: 16px 8px 4px;
  font-size: 12px;
  font-weight: var(--fw-medium);
  line-height: 1;
  color: var(--text-3);
}
.side__empty {
  margin: 0;
  padding: 6px 8px;
  font-size: 13px;
  color: var(--text-3);
}

/* ---------- 可折叠任务列表 ---------- */
.side__head {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  margin: 0;
  padding: 16px 8px 4px;
  background: none;
  border: 0;
  border-radius: var(--radius-md);
  font-size: 12px;
  font-weight: var(--fw-medium);
  line-height: 1;
  color: var(--text-3);
  text-align: left;
  cursor: pointer;
}
.side__head > span {
  flex: 1;
  min-width: 0;
}
.side__head:hover {
  color: var(--text-2);
}
.side__head:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
.side__count {
  font-family: var(--font-mono);
  font-size: var(--fs-micro);
  font-style: normal;
  font-variant-numeric: tabular-nums;
  color: var(--text-4);
}
.side__chev {
  flex: none;
  color: var(--text-4);
  transition: transform var(--dur-fast) var(--ease-out);
}
.side__chev.is-closed {
  transform: rotate(-90deg);
}
/* 列表限高：任务多时自己滚，下面的导航不被挤出屏幕 */
.side__tasks {
  max-height: 44vh;
  overflow-y: auto;
  overscroll-behavior: contain;
}

/* ---------- 底部：额度入口 + 账号 ---------- */
.side__foot {
  flex: none;
  padding: 8px;
  border-top: 1px solid var(--shell-border);
}
.side__upgrade {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px;
  border-radius: var(--radius-md);
  color: var(--text);
  transition: background var(--dur-fast) var(--ease-out);
}
.side__upgrade:hover {
  background: var(--surface-hover);
}
.side__upgrade-txt {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.side__upgrade-txt b {
  font-size: 14px;
  font-weight: var(--fw-medium);
  line-height: 1.2;
}
.side__upgrade-txt i {
  font-size: 12px;
  font-style: normal;
  line-height: 1.2;
  color: var(--text-3);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.side__acct {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 4px 0 0;
}
.acct {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 0;
  padding: 4px;
  border-radius: var(--radius-md);
  color: var(--text);
  transition: background var(--dur-fast) var(--ease-out);
}
.acct:hover {
  background: var(--surface-hover);
}
.acct__avatar {
  width: 26px;
  height: 26px;
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-pill);
  background: var(--accent);
  color: var(--accent-contrast);
  font-family: var(--font-latin);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
}
.acct__name {
  min-width: 0;
  font-size: 14px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* ---------- ≤768px：抽屉 ---------- */
@media (max-width: 768px) {
  .side {
    position: fixed;
    top: 0;
    bottom: 0;
    left: 0;
    z-index: 60;
    transform: translateX(-100%);
    transition: transform 200ms var(--ease-out);
    box-shadow: var(--shadow-lg);
  }
  .side.is-open {
    transform: none;
  }
  .side__close {
    display: inline-flex;
  }
}

@media (prefers-reduced-motion: reduce) {
  .side {
    transition: none;
  }
}
</style>