<script setup lang="ts">
/**
 * 全局左侧栏（272px，全路由唯一侧栏）：品牌 + 新建任务 + 后台任务计数胶囊 + 可折叠会话列表 + 分组导航 + 底部账号区。
 *
 * P4.5 起侧栏一行 = 一个 Session（不是一条任务）：数据源是 GET /api/v1/sessions
 * （见 stores/session.ts），点击进入 /chat/{session_id}，会话内的多轮任务在聊天页
 * 按任务边界渲染卡片。改名 / 置顶 / 删除分别走 PATCH、PATCH、DELETE（右键菜单）；
 * 「批量」打开多选态后可一次删除多个会话（后端只有单项 DELETE，逐个发起并汇总结果）。
 * 后台任务胶囊读 stores/agent 的实时状态（无任务时隐藏），展开后逐条显示进度条。
 * 未读角标读 notification_store.unread_count —— 这里不造任何演示数据。
 * 主题切换与退出登录不在此处实现：分别上抛 toggle-theme / logout，由 AppLayout 处理
 * （主题切换要用 View Transitions 做圆形揭示，逻辑留在壳里）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { useAgentStore } from '@/stores/agent'
import { useAuthStore } from '@/stores/auth'
import { useNotificationStore } from '@/stores/notification'
import { useSessionStore } from '@/stores/session'
import { useTaskStore } from '@/stores/task'
import { useClarifyStore } from '@/stores/clarify'
import { useUiStore } from '@/stores/ui'
import { AGENT_STATUS_META, TASK_STATUS_TO_AGENT, status_meta } from '@/utils/status'
import { bar_width, clamp_progress } from '@/utils/format'
import { ApiError } from '@/api/request'
import type { SessionListItem } from '@/api/session'
import AppIcon from './AppIcon.vue'
import SidebarNavItem from './SidebarNavItem.vue'
import type { IconName } from './icons'

defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: []; 'toggle-theme': [event: MouseEvent]; logout: [] }>()

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const notification = useNotificationStore()
const session_store = useSessionStore()
const agent_store = useAgentStore()
const task_store = useTaskStore()
const clarify_store = useClarifyStore()
const ui = useUiStore()

interface NavLink {
  to: string
  label: string
  icon: IconName
  badge?: number | null
}

const main_links: NavLink[] = [
  { to: '/autonomy', label: '自主中心', icon: 'sliders' },
  { to: '/outputs', label: '产出', icon: 'library' },
  { to: '/reports', label: '简报', icon: 'doc' }
]

const agent_links: NavLink[] = [
  { to: '/agents', label: '智能体管理', icon: 'sparkle' },
  { to: '/models', label: '模型管理', icon: 'grid' },
  { to: '/tools', label: '工具中心', icon: 'sliders' },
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

/**
 * 「需要我」徽标数：任务列表里 stage 以 `person/` 开头的任务
 * + 实时待确认（计划 / 工具审批 / 澄清），按 task_id 去重（同一任务只计一次）。
 * 全部来自既有真实 slice（tasks / plan_review / pendingPermissions / clarify），不造数据；
 * 为 0 时 SidebarNavItem 自动隐藏徽标。
 */
const needs_count = computed(() => {
  const ids = new Set<number>()
  for (const task of task_store.tasks) {
    if (String(task.stage ?? '').startsWith('person/')) ids.add(task.id)
  }
  if (task_store.plan_review) ids.add(task_store.plan_review.task_id)
  for (const perm of task_store.pendingPermissions) ids.add(perm.task_id)
  for (const entry of clarify_store.clarify_by_card_id.values()) {
    if (entry.status === 'awaiting_input' && entry.taskId != null) ids.add(entry.taskId)
  }
  return ids.size
})

const system_links = computed<NavLink[]>(() => [
  { to: '/schedules', label: '定时任务', icon: 'clock' },
  { to: '/messages', label: '消息中心', icon: 'bell', badge: unread_count.value },
  { to: '/usage', label: '用量与成本', icon: 'chart' },
  { to: '/help', label: '帮助', icon: 'help' }
])

/** 会话行的状态点：颜色只取 utils/status.ts 的 --st-* 令牌，状态来自最近一条顶层任务 */
const task_dot = (status: string | null): string => status_meta(status).color

/** 会话标题 tooltip：标题 + 中文状态 + 轮次（status 原文不直接露给用户，不用中点拼接） */
const session_title = (s: SessionListItem): string => {
  const parts = [s.title || '未命名会话', status_meta(s.last_task_status).label]
  if (s.task_count > 1) parts.push(`${s.task_count} 轮`)
  if (s.pinned) parts.push('已置顶')
  return parts.join('  ')
}

/** 「＋ 新建任务」：统一走 ui.openNewTask()；不在工作台时先回工作台再消费 */
function start_new_task(): void {
  emit('close')
  ui.closeSide()
  if (route.path !== '/dashboard') void router.push('/dashboard')
  ui.openNewTask()
}

/** 会话列表折叠态：默认展开，选择记在本地，重开浏览器保持 */
const SESSIONS_OPEN_KEY = 'verbot_side_sessions_open'
const LEGACY_TASKS_OPEN_KEY = 'verbot_side_tasks_open'
const sessions_open = ref(
  (localStorage.getItem(SESSIONS_OPEN_KEY) ?? localStorage.getItem(LEGACY_TASKS_OPEN_KEY)) !== '0'
)
function toggle_sessions(): void {
  sessions_open.value = !sessions_open.value
  localStorage.setItem(SESSIONS_OPEN_KEY, sessions_open.value ? '1' : '0')
}

/* ------------------------------ 后台任务进度 ------------------------------ */

/** 归一化到 Agent 五态：复用 utils/status.ts 的降级表，不另建映射 */
function agent_state(status: string | null | undefined): string {
  const key = String(status ?? '')
  return AGENT_STATUS_META[key] ? key : TASK_STATUS_TO_AGENT[key] ?? ''
}

/**
 * 执行中的后台任务（计数胶囊的数据源）。
 * 取 Agent 实时状态里带 task_id 且未落终态的快照：全量来自启动时的 GET /agents/status，
 * 增量来自 WS 的 agent_status / task_progress，侧栏因此不额外拉接口；无任务时胶囊整体隐藏。
 */
const bg_rows = computed(() =>
  agent_store.realtimeList
    .filter((rt) => {
      if (rt.task_id == null) return false
      const state = agent_state(rt.status)
      return state === 'running' || state === 'waiting_input'
    })
    .map((rt) => {
      const meta = status_meta(rt.status)
      return {
        agent_id: rt.agent_id,
        title: rt.name || agent_store.agentNameMap[rt.agent_id] || `任务 #${rt.task_id}`,
        tip: rt.message ? `${meta.label}  ${rt.message}` : meta.label,
        color: meta.color,
        pct: clamp_progress(rt.progress),
        width: bar_width(rt.progress)
      }
    })
)

/** 明细展开态：默认收起，选择记在本地 */
const BG_OPEN_KEY = 'verbot_side_bg_open'
const bg_open = ref(localStorage.getItem(BG_OPEN_KEY) === '1')
function toggle_bg(): void {
  bg_open.value = !bg_open.value
  localStorage.setItem(BG_OPEN_KEY, bg_open.value ? '1' : '0')
}

/* ------------------------------ 会话右键菜单 ------------------------------ */

const menu = ref<{ visible: boolean; x: number; y: number; item: SessionListItem | null }>({
  visible: false,
  x: 0,
  y: 0,
  item: null
})

function open_menu(event: MouseEvent, item: SessionListItem): void {
  event.preventDefault()
  // 菜单宽约 190px、高约 140px：靠近右/下边缘时向内收，避免被视口裁掉
  const width = 190
  const height = 140
  const x = Math.min(event.clientX, window.innerWidth - width - 8)
  const y = Math.min(event.clientY, window.innerHeight - height - 8)
  menu.value = { visible: true, x, y, item }
}

function close_menu(): void {
  menu.value.visible = false
}

/** 置顶 / 取消置顶（PATCH /sessions/{id}） */
async function act_pin(): Promise<void> {
  const item = menu.value.item
  close_menu()
  if (!item) return
  try {
    await session_store.togglePin(item.session_id, !item.pinned)
    ElMessage.success(item.pinned ? '已取消置顶' : '已置顶')
  } catch (error) {
    ElMessage.error(error instanceof ApiError ? error.message : '操作失败')
  }
}

/** 重命名（PATCH /sessions/{id}，标题去首尾空白后不得为空） */
async function act_rename(): Promise<void> {
  const item = menu.value.item
  close_menu()
  if (!item) return
  let title = ''
  try {
    const result = await ElMessageBox.prompt('请输入新的会话标题', '重命名会话', {
      inputValue: item.title,
      inputPlaceholder: '不超过 200 字',
      inputValidator: (value: string) => (value && value.trim() ? true : '标题不能为空'),
      confirmButtonText: '保存',
      cancelButtonText: '取消'
    })
    title = String((result as { value?: string }).value ?? '').trim()
  } catch {
    // 取消 / 关闭弹窗：不做任何事
    return
  }
  if (!title || title === item.title) return
  try {
    await session_store.renameSession(item.session_id, title)
    ElMessage.success('已重命名')
  } catch (error) {
    ElMessage.error(error instanceof ApiError ? error.message : '重命名失败')
  }
}

/** 删除会话（DELETE /sessions/{id}；会话内仍有非终态任务时后端拒绝） */
async function act_remove(): Promise<void> {
  const item = menu.value.item
  close_menu()
  if (!item) return
  try {
    await ElMessageBox.confirm(
      `删除会话「${item.title || '未命名会话'}」后，会话内的全部任务将一并软删除。确定删除？`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    await session_store.removeSession(item.session_id)
    if (route.params.session_id === item.session_id) void router.push('/dashboard')
    ElMessage.success('已删除')
  } catch (error) {
    ElMessage.error(error instanceof ApiError ? error.message : '删除失败')
  }
}

/* ------------------------------ 会话批量删除 ------------------------------ */

/** 多选态：开启后会话行变成勾选项（不跳转），可全选后一次删除 */
const select_mode = ref(false)
const selected_ids = ref<string[]>([])

const all_selected = computed(
  () =>
    session_store.sessions.length > 0 &&
    selected_ids.value.length === session_store.sessions.length
)

function toggle_select_mode(): void {
  select_mode.value = !select_mode.value
  selected_ids.value = []
  if (select_mode.value) sessions_open.value = true
}

function is_selected(session_id: string): boolean {
  return selected_ids.value.includes(session_id)
}

function toggle_pick(session_id: string): void {
  selected_ids.value = is_selected(session_id)
    ? selected_ids.value.filter((id) => id !== session_id)
    : [...selected_ids.value, session_id]
}

function toggle_pick_all(): void {
  selected_ids.value = all_selected.value
    ? []
    : session_store.sessions.map((s) => s.session_id)
}

/**
 * 批量删除：后端只有单项 DELETE /sessions/{id}，这里逐个发起并汇总结果。
 * 会话内仍有非终态任务时后端会拒绝，失败项留在列表里并提示原因。
 */
async function remove_selected(): Promise<void> {
  const ids = [...selected_ids.value]
  if (!ids.length) return
  try {
    await ElMessageBox.confirm(
      `将删除选中的 ${ids.length} 个会话，会话内的全部任务一并软删除。确定删除？`,
      '批量删除会话',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  const results = await Promise.allSettled(ids.map((id) => session_store.removeSession(id)))
  const ok_ids = ids.filter((_, index) => results[index]?.status === 'fulfilled')
  const first_error = results.find((r): r is PromiseRejectedResult => r.status === 'rejected')
  const failed = ids.length - ok_ids.length
  selected_ids.value = []
  if (!failed) select_mode.value = false
  if (!ok_ids.length) {
    const reason = first_error?.reason
    ElMessage.error(reason instanceof ApiError ? reason.message : '删除失败，请稍后重试')
    return
  }
  if (failed) {
    const reason = first_error?.reason
    ElMessage.warning(
      `已删除 ${ok_ids.length} 个会话，${failed} 个未能删除${
        reason instanceof ApiError ? `：${reason.message}` : ''
      }`
    )
  } else {
    ElMessage.success(`已删除 ${ok_ids.length} 个会话`)
  }
  const current = route.params.session_id
  if (typeof current === 'string' && ok_ids.includes(current)) void router.push('/dashboard')
}

onMounted(() => {
  document.addEventListener('click', close_menu)
  void session_store.fetchSessions()
})

onBeforeUnmount(() => document.removeEventListener('click', close_menu))

/** 其它会话来了实时消息（stores/session 置脏）：侧栏静默刷新一次 */
watch(
  () => session_store.sessions_dirty,
  (dirty) => {
    if (dirty && !session_store.sessions_loading) void session_store.refreshSessions()
  }
)

const theme_label = computed(() =>
  ui.theme === 'dark' ? '切换到浅色主题' : '切换到深色主题'
)
</script>

<template>
  <aside class="side" :class="{ 'is-open': open }" aria-label="主导航">
    <div class="side__brand">
      <RouterLink to="/dashboard" class="side__brand-link" aria-label="Verbot 任务栏">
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
      <div class="side__new">
        <button type="button" class="side__new-btn" @click="start_new_task">
          <AppIcon name="plus" :size="16" />
          <span>新建任务</span>
        </button>
      </div>

      <div class="side__group">
        <SidebarNavItem to="/needs-me" label="需要我" icon="list" :badge="needs_count" />
      </div>

      <div v-if="bg_rows.length" class="side__group">
        <button
          type="button"
          class="side__bg"
          :aria-expanded="bg_open"
          aria-controls="side-bg-tasks"
          :title="bg_open ? '收起后台任务明细' : '展开后台任务明细'"
          @click="toggle_bg"
        >
          <i class="side__bg-dot" />
          <b class="side__bg-num">{{ bg_rows.length }}</b>
          <span class="side__bg-txt">个任务执行中</span>
          <AppIcon
            name="chevronDown"
            :size="12"
            class="side__bg-chev"
            :class="{ 'is-open': bg_open }"
          />
        </button>

        <div v-show="bg_open" id="side-bg-tasks" class="side__bg-list">
          <div v-for="t in bg_rows" :key="t.agent_id" class="bt" :title="t.tip">
            <div class="bt__row">
              <i class="bt__dot" :style="{ background: t.color }" />
              <span class="bt__name">{{ t.title }}</span>
              <span class="bt__pct">{{ t.pct }}%</span>
            </div>
            <div class="bt__bar">
              <i :style="{ width: t.width, background: t.color }" />
            </div>
          </div>
        </div>
      </div>

      <div class="side__group">
        <SidebarNavItem to="/search" label="搜索" icon="search" />
      </div>

      <div class="side__group">
        <div class="side__head">
          <button
            type="button"
            class="side__head-btn"
            :aria-expanded="sessions_open"
            aria-controls="side-sessions"
            @click="toggle_sessions"
          >
            <span>会话</span>
            <i class="side__count" v-if="session_store.sessions.length">
              {{ session_store.sessions.length }}
            </i>
            <AppIcon
              name="chevronDown"
              :size="14"
              class="side__chev"
              :class="{ 'is-closed': !sessions_open }"
            />
          </button>
          <button
            v-if="session_store.sessions.length && sessions_open"
            type="button"
            class="side__bulk-toggle"
            @click="toggle_select_mode"
          >
            {{ select_mode ? '取消' : '批量' }}
          </button>
        </div>

        <div v-show="sessions_open" id="side-sessions" class="side__tasks">
          <div v-if="select_mode" class="side__bulk">
            <button type="button" class="side__bulk-all" @click="toggle_pick_all">
              <span class="pick__box" :class="{ 'is-on': all_selected }">
                <AppIcon v-if="all_selected" name="check" :size="11" />
              </span>
              <span>全选</span>
            </button>
            <button
              type="button"
              class="side__bulk-del"
              :disabled="!selected_ids.length"
              @click="remove_selected"
            >
              删除 {{ selected_ids.length }}
            </button>
          </div>

          <template v-if="select_mode">
            <button
              v-for="s in session_store.sessions"
              :key="s.session_id"
              type="button"
              class="pick"
              :class="{ 'is-on': is_selected(s.session_id) }"
              :title="session_title(s)"
              @click="toggle_pick(s.session_id)"
            >
              <span class="pick__box" :class="{ 'is-on': is_selected(s.session_id) }">
                <AppIcon v-if="is_selected(s.session_id)" name="check" :size="11" />
              </span>
              <span class="pick__dot" :style="{ background: task_dot(s.last_task_status) }" />
              <span class="pick__label">{{ s.title || '未命名会话' }}</span>
            </button>
          </template>
          <template v-else>
            <div
              v-for="s in session_store.sessions"
              :key="s.session_id"
              class="side__row"
              @contextmenu="open_menu($event, s)"
            >
              <SidebarNavItem
                :to="`/chat/${encodeURIComponent(s.session_id)}`"
                :label="s.title || '未命名会话'"
                :dot="task_dot(s.last_task_status)"
                :count="s.task_count"
                :title="session_title(s)"
                muted
              />
            </div>
          </template>

          <p v-if="!session_store.sessions.length" class="side__empty">
            {{ session_store.sessions_loading ? '加载中…' : '还没有会话' }}
          </p>
        </div>
      </div>

      <div class="side__group">
        <p class="side__caption">工作区</p>
        <SidebarNavItem
          v-for="n in main_links"
          :key="n.to"
          :to="n.to"
          :label="n.label"
          :icon="n.icon"
        />
      </div>

      <div class="side__group">
        <p class="side__caption side__caption--row">
          <span>智能体</span>
          <i v-if="agent_store.agents.length" class="side__count">{{ agent_store.agents.length }}</i>
        </p>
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
        <button
          type="button"
          class="acct"
          :title="username"
          aria-haspopup="menu"
          :aria-expanded="ui.user_menu_open"
          @click.stop="ui.toggleUserMenu($event)"
        >
          <span class="acct__avatar">{{ initial }}</span>
          <span class="acct__name">{{ username }}</span>
        </button>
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

    <!-- 会话右键菜单（Teleport 到 body，避免被 side__scroll 的 overflow 裁剪） -->
    <Teleport to="body">
      <div
        v-if="menu.visible"
        class="ctx"
        :style="{ left: `${menu.x}px`, top: `${menu.y}px` }"
        role="menu"
        @click.stop
        @contextmenu.prevent
      >
        <button type="button" class="ctx__item" role="menuitem" @click="act_pin">
          {{ menu.item?.pinned ? '取消置顶' : '置顶会话' }}
        </button>
        <button type="button" class="ctx__item" role="menuitem" @click="act_rename">
          重命名会话
        </button>
        <div class="ctx__sep" />
        <button type="button" class="ctx__item is-danger" role="menuitem" @click="act_remove">
          删除会话
        </button>
      </div>
    </Teleport>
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
  padding: 0 8px 0 14px;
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
  padding: 6px 10px 10px;
}
.side__group + .side__group {
  margin-top: 4px;
}
.side__caption {
  margin: 0;
  padding: 18px 8px 6px;
  font-size: 12px;
  font-weight: var(--fw-medium);
  line-height: 1;
  color: var(--text-3);
}
.side__caption--row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.side__empty {
  margin: 0;
  padding: 6px 8px;
  font-size: 13px;
  color: var(--text-3);
}

/* ---------- 新建任务（侧栏唯一 primary） ---------- */
.side__new {
  padding: 6px 0 4px;
}
.side__new-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 38px;
  padding: 0 12px;
  border: 0;
  border-radius: var(--radius-md);
  background: var(--text);
  color: var(--text-inverse);
  font-family: inherit;
  font-size: 14px;
  font-weight: var(--fw-medium);
  white-space: nowrap;
  cursor: pointer;
  transition: opacity var(--dur-fast) var(--ease-out);
}
.side__new-btn:hover {
  opacity: 0.88;
}
.side__new-btn:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}

/* ---------- 后台任务：计数胶囊 + 可展开进度明细 ---------- */
.side__bg {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  height: 26px;
  padding: 0 9px 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  background: var(--surface-2);
  font-family: inherit;
  font-size: 12px;
  line-height: 1;
  color: var(--text-2);
  white-space: nowrap;
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.side__bg:hover {
  border-color: var(--border-strong);
  background: var(--surface-hover);
  color: var(--text);
}
.side__bg:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
/* 执行中的呼吸点：只用状态色 + 透明环，避免常驻强动效 */
.side__bg-dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-running);
  animation: side-bg-breathe 2.4s var(--ease-in-out) infinite;
}
@keyframes side-bg-breathe {
  0%,
  100% {
    box-shadow: 0 0 0 0 var(--st-running-tint);
  }
  50% {
    box-shadow: 0 0 0 3px var(--st-running-tint);
  }
}
@media (prefers-reduced-motion: reduce) {
  .side__bg-dot {
    animation: none;
  }
}
.side__bg-num {
  flex: none;
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: var(--fw-medium);
  font-variant-numeric: tabular-nums;
  color: var(--text);
}
.side__bg-txt {
  flex: none;
  color: var(--text-3);
}
.side__bg-chev {
  flex: none;
  color: var(--text-4);
  transition: transform var(--dur-fast) var(--ease-out);
}
.side__bg-chev.is-open {
  transform: rotate(180deg);
}

/* 明细：任务多时自己滚，不把下面的导航挤出屏幕 */
.side__bg-list {
  max-height: 30vh;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: 2px 0;
}
.bt {
  padding: 4px 8px 6px;
}
.bt__row {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  line-height: 1.2;
  color: var(--text-2);
}
.bt__dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}
.bt__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.bt__pct {
  flex: none;
  font-family: var(--font-mono);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  color: var(--text-3);
}
.bt__bar {
  height: 2px;
  margin-top: 5px;
  border-radius: var(--radius-pill);
  background: var(--border);
  overflow: hidden;
}
.bt__bar > i {
  display: block;
  height: 100%;
  border-radius: inherit;
  transition: width var(--dur-mid) var(--ease-out);
}

/* ---------- 可折叠任务列表 ---------- */
.side__head {
  display: flex;
  align-items: center;
  gap: 2px;
  padding: 18px 0 6px;
}
.side__head-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: 1;
  min-width: 0;
  height: 20px;
  margin: 0;
  padding: 0 8px;
  background: none;
  border: 0;
  border-radius: var(--radius-sm);
  font-family: inherit;
  font-size: 12px;
  font-weight: var(--fw-medium);
  line-height: 1;
  color: var(--text-3);
  text-align: left;
  cursor: pointer;
}
.side__head-btn > span {
  flex: 1;
  min-width: 0;
  white-space: nowrap;
}
.side__head-btn:hover {
  color: var(--text-2);
}
.side__head-btn:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 2px;
}
/* 「批量 / 取消」：文字按钮，12px、不换行 */
.side__bulk-toggle {
  flex: none;
  height: 20px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: none;
  font-family: inherit;
  font-size: 12px;
  line-height: 1;
  color: var(--text-3);
  white-space: nowrap;
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.side__bulk-toggle:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.side__count {
  flex: none;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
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
/* 列表限高：会话多时自己滚，下面的导航不被挤出屏幕 */
.side__tasks {
  max-height: 44vh;
  overflow-y: auto;
  overscroll-behavior: contain;
}
/* 会话行容器：只承载右键菜单，视觉全部交给 SidebarNavItem */
.side__row {
  display: block;
}

/* ---------- 多选态：全选条 + 会话勾选行 ---------- */
.side__bulk {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 2px 8px 6px;
}
.side__bulk-all {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: 1;
  min-width: 0;
  height: 26px;
  padding: 0;
  border: 0;
  background: none;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-3);
  white-space: nowrap;
  cursor: pointer;
}
.side__bulk-all:hover {
  color: var(--text);
}
.side__bulk-del {
  flex: none;
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--st-error);
  border-radius: var(--radius-sm);
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  line-height: 1;
  color: var(--st-error);
  white-space: nowrap;
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out),
    opacity var(--dur-fast) var(--ease-out);
}
.side__bulk-del:hover:not(:disabled) {
  background: var(--st-error);
  color: var(--text-inverse);
}
.side__bulk-del:disabled {
  opacity: 0.4;
  cursor: default;
}

/* 勾选行：32px 高，与 SidebarNavItem 的 muted 行同高同基线 */
.pick {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 32px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--text-2);
  text-align: left;
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.pick:hover {
  background: var(--surface-hover);
}
.pick.is-on {
  color: var(--text);
}
.pick__box {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-xs, 4px);
  background: var(--surface);
  color: var(--text-inverse);
  transition:
    background var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.pick__box.is-on {
  border-color: var(--accent);
  background: var(--accent);
}
.pick__dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}
.pick__label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

/* ---------- 会话右键菜单 ---------- */
.ctx {
  position: fixed;
  z-index: 200;
  min-width: 172px;
  padding: 4px;
  background: var(--surface-elevated);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-lg);
}
.ctx__item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px;
  border: none;
  border-radius: var(--radius-md);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--text-2);
  text-align: left;
  cursor: pointer;
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.ctx__item:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.ctx__item.is-danger {
  color: var(--st-error);
}
.ctx__sep {
  height: 1px;
  margin: 4px 0;
  background: var(--border);
}

/* ---------- 底部：额度入口 + 账号 ---------- */
.side__foot {
  flex: none;
  padding: 10px 10px 12px;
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
  padding: 10px 0 2px;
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