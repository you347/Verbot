<script setup lang="ts">
/**
 * 全局左侧栏（默认 208px，全路由唯一侧栏）：品牌 + 新建任务 + 后台任务计数胶囊 + 项目工作树 + 分组导航 + 底部账号区。
 * 菜单项显示图标 + 名称（title 仍保留给截断文本悬停）；项目工作树保留原有布局。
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
import { useProjectStore } from '@/stores/project'
import { AGENT_STATUS_META, TASK_STATUS_TO_AGENT, status_meta } from '@/utils/status'
import { bar_width, clamp_progress } from '@/utils/format'
import { ApiError } from '@/api/request'
import type { SessionListItem } from '@/api/session'
import AppIcon from './AppIcon.vue'
import SidebarNavItem from './SidebarNavItem.vue'
import ProjectTree from './ProjectTree.vue'
import ProjectPickerDialog from './ProjectPickerDialog.vue'
import ProjectFormDialog from './ProjectFormDialog.vue'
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
const project_store = useProjectStore()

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

// 模型/工具/技能/记忆/语音已收进设置页（P3）；侧栏工作空间只保留智能体/产出/自动化三个高频入口。
const agent_links: NavLink[] = [
  { to: '/agents', label: '智能体', icon: 'sparkle' }
]

/** 一级工作空间入口：产出 / 智能体 / 自动化（schedules） */
const workspace_primary_links: NavLink[] = [
  { to: '/outputs', label: '产出', icon: 'library' },
  { to: '/schedules', label: '自动化', icon: 'clock' }
]

/** 「更多」折叠区：低频入口收进二级，不再参与一级视觉竞争 */
const MORE_OPEN_KEY = 'verbot_side_more_open'
const more_open = ref(localStorage.getItem(MORE_OPEN_KEY) === '1')
const more_links = computed<NavLink[]>(() => {
  const extra: NavLink[] = [
    { to: '/marketplace', label: '插件市场', icon: 'plug' },
    { to: '/usage', label: '用量与额度', icon: 'sparkle' }
  ]
  return [
    ...main_links.filter((n) => n.to !== '/outputs'),
    ...system_links.value.filter((n) => n.to !== '/schedules'),
    ...extra
  ]
})
const more_active = computed(() => more_links.value.some((n) => route.path.startsWith(n.to)))
function toggle_more(): void {
  more_open.value = !more_open.value
  localStorage.setItem(MORE_OPEN_KEY, more_open.value ? '1' : '0')
}
watch(
  () => route.path,
  (path) => {
    if (more_active.value && !more_open.value) more_open.value = true
    if (path === '/outputs' || path === '/agents' || path === '/schedules') more_open.value = false
  }
)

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
    if (['error', 'failed'].includes(String(task.status ?? ''))) ids.add(task.id)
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
  { to: '/messages', label: '消息中心', icon: 'bell', badge: unread_count.value }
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

/**
 * 「＋ 新建任务」：工作区必须来自项目（2026-12-11）。
 * - 已有选中项目 → 直接开新任务；
 * - 有项目但未选 → 弹项目选择；
 * - 一个项目都没有 → 先创建项目。
 */
const project_picker_open = ref(false)
const create_project_open = ref(false)

async function start_new_task(): Promise<void> {
  emit('close')
  ui.closeSide()
  await project_store.load(false, true).catch(() => undefined)
  if (project_store.selected_project_id != null && project_store.selected_project) {
    open_new_task()
    return
  }
  if (!project_store.task_projects.length) {
    create_project_open.value = true
    return
  }
  project_picker_open.value = true
}

/** 进入工作台新任务态（项目已由弹窗/菜单选好） */
function open_new_task(): void {
  if (route.path !== '/dashboard') void router.push('/dashboard')
  ui.openNewTask()
}

/** 项目选择完成 */
function on_project_picked(): void {
  project_picker_open.value = false
  open_new_task()
}

/** 项目创建完成：选中并直接开新任务 */
function on_project_created(_project?: unknown): void {
  create_project_open.value = false
  project_picker_open.value = false
  open_new_task()
}

/** 项目树「创建新任务」：先选中该项目 */
function on_project_new_task(project_id: number): void {
  project_store.select(project_id)
  open_new_task()
}

/** 项目选择弹窗里的「新建项目」 */
function on_create_from_picker(): void {
  project_picker_open.value = false
  create_project_open.value = true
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
  let title: string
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
  <aside class="side" :class="{ 'is-open': open, 'is-collapsed': ui.side_collapsed }" aria-label="主导航">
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
        <button
          type="button"
          class="side__new-btn"
          title="新建任务"
          aria-label="新建任务"
          @click="start_new_task"
        >
          <AppIcon name="plus" :size="16" />
          <span>新建任务</span>
        </button>
      </div>

      <!-- 一级入口：搜索 / 需要我（新建任务在顶部，项目在下方） -->
      <div class="side__group side__group--primary">
        <SidebarNavItem to="/search" label="搜索" icon="search" />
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

      <div class="side__group side__group--projects">
        <ProjectTree
          @new-task="on_project_new_task"
          @create-project="create_project_open = true"
        />
      </div>

      <!-- 工作空间：高频三项常驻，其余低频入口折叠进「更多」 -->
      <div class="side__group side__group--workspace">
        <p class="side__caption">工作空间</p>
        <SidebarNavItem
          v-for="n in workspace_primary_links"
          :key="n.to"
          :to="n.to"
          :label="n.label"
          :icon="n.icon"
        />
        <SidebarNavItem
          v-for="n in agent_links"
          :key="n.to"
          :to="n.to"
          :label="n.label"
          :icon="n.icon"
        />

        <button
          type="button"
          class="side__more-toggle"
          :class="{ 'is-active': more_active }"
          :aria-expanded="more_open"
          aria-controls="side-more-links"
          @click="toggle_more"
        >
          <span class="side__more-label">更多</span>
          <span v-if="!more_open && unread_count" class="side__more-dot" aria-hidden="true" />
          <AppIcon name="chevronDown" :size="13" class="side__more-chev" :class="{ 'is-open': more_open }" />
        </button>
        <div v-show="more_open" id="side-more-links" class="side__more-list">
          <SidebarNavItem
            v-for="n in more_links"
            :key="n.to"
            :to="n.to"
            :label="n.label"
            :icon="n.icon"
            :badge="n.badge"
          />
        </div>
      </div>
    </div>

    <div class="side__foot">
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
    <!-- 侧栏底部只保留账号与主题/退出；用量与其余低频入口已收进「更多」 -->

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

    <!-- 新建任务：先选项目（工作区由项目派生） -->
    <ProjectPickerDialog
      v-model="project_picker_open"
      @picked="on_project_picked"
      @create="on_create_from_picker"
    />
    <ProjectFormDialog v-model="create_project_open" @saved="on_project_created" />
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

/* 桌面端折叠：宽度弹回 0（Q弹过冲在展开时可见）；窄屏抽屉不受影响 */
@media (min-width: 769px) {
  .side {
    overflow: hidden;
    transition:
      width 360ms cubic-bezier(0.22, 1.45, 0.36, 1),
      border-right-width 240ms var(--ease-out);
  }
  .side.is-collapsed {
    width: 0;
    border-right-width: 0;
    /* 收起后不参与键盘焦点；延迟到宽度动画结束再隐藏 */
    visibility: hidden;
    transition:
      width 360ms cubic-bezier(0.22, 1.45, 0.36, 1),
      border-right-width 240ms var(--ease-out),
      visibility 0s 360ms;
  }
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
  display: inline-flex;
}

/* ---------- 导航滚动区 ---------- */
.side__scroll {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  /* 整栏不出滚轮：项目/会话列表在内部滚动 */
  overflow: hidden;
  padding: 4px 10px 8px;
}
.side__group {
  flex: none;
}
.side__group + .side__group {
  margin-top: 2px;
}
/* 项目树占满剩余高度，列表自己滚 */
.side__group--projects {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.side__caption {
  margin: 0;
  padding: 6px 8px 4px;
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

/* 触屏：44px 行高放不下时恢复整栏滚动，避免裁切导航 */
@media (max-width: 767px), (pointer: coarse) {
  .side__scroll {
    overflow-y: auto;
  }
  .side__group--projects {
    flex: none;
  }
}

/* 矮窗口兜底：内容确实放不下时才允许整栏滚动，并压掉非关键说明 */
@media (max-height: 640px) {
  .side__scroll {
    overflow-y: auto;
  }
  .side__group--projects {
    flex: none;
  }
  .side__upgrade-txt i {
    display: none;
  }
  .side__caption {
    padding-top: 4px;
  }
  .side__group + .side__group {
    margin-top: 0;
  }
}

/* ---------- 新建任务（侧栏唯一 primary） ---------- */
.side__new {
  padding: 2px 0 4px;
}
.side__new-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  width: 100%;
  height: 30px;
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
  height: 24px;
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
  padding: 6px 0 4px;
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

/* 勾选行：28px 高，与 SidebarNavItem 的 muted 行同基线附近 */
.pick {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 28px;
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
  padding: 8px 10px 8px;
  border-top: 1px solid var(--shell-border);
}
.side__upgrade {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px;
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
  padding: 6px 0 0;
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
  width: 24px;
  height: 24px;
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

/* 触屏：侧栏可点元素补到 44px 热区（桌面鼠标尺寸不变） */
@media (max-width: 767px), (pointer: coarse) {
  .sbtn {
    width: 44px;
    height: 44px;
  }
  .side__new-btn {
    height: 44px;
  }
  .side__bg {
    height: 44px;
  }
  .side__bulk-toggle,
  .side__bulk-all,
  .side__bulk-del {
    min-height: 44px;
  }
  .pick {
    height: 44px;
  }
  .side__upgrade,
  .acct {
    min-height: 44px;
  }
}

/* ---------- ≤768px：抽屉 ---------- */
@media (max-width: 768px) {
  .side {
    position: fixed;
    top: 0;
    bottom: 0;
    left: 0;
    z-index: 60;
    transform: translateX(-102%) scale(0.985);
    transform-origin: left center;
    /* Q弹：过冲曲线让抽屉打开时向右轻弹一下，收起时顺滑退出 */
    transition:
      transform 360ms cubic-bezier(0.22, 1.45, 0.36, 1),
      box-shadow 240ms var(--ease-out);
    will-change: transform;
    box-shadow: var(--shadow-lg);
  }
  .side.is-open {
    transform: translateX(0) scale(1);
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

/* ==========================================================================
 * v3 产品级设计收敛（Obsidian / Porcelain）：侧栏依靠色差分区、无外框线
 * ========================================================================== */
.side {
  background: var(--shell-bg);
  border-right: 0;
}
@media (min-width: 769px) {
  .side {
    transition:
      width 200ms var(--ease-out),
      border-right-width 200ms var(--ease-out);
  }
  .side.is-collapsed {
    transition:
      width 200ms var(--ease-out),
      border-right-width 200ms var(--ease-out),
      visibility 0s 200ms;
  }
}
.side__brand {
  padding: 0 10px 0 16px;
}
.side__brand-link {
  gap: 9px;
  margin-left: -6px;
  padding: 4px 6px;
  border-radius: var(--radius-md);
}
.side__mark {
  width: 18px;
  height: 18px;
}
.side__name {
  font-size: 15px;
  font-weight: var(--fw-semibold);
}
.side__brand-act .sbtn,
.side__acct .sbtn {
  width: 28px;
  height: 28px;
  border-radius: var(--radius-sm);
  color: var(--text-3);
}
.sbtn:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.side__scroll {
  padding: 6px 10px 10px;
}
.side__group + .side__group {
  margin-top: 10px;
}
.side__new {
  padding: 4px 0 8px;
}
.side__new-btn {
  justify-content: flex-start;
  gap: 10px;
  height: 36px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text);
  font-weight: var(--fw-medium);
  transition:
    background var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.side__new-btn:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
  opacity: 1;
}
.side__caption {
  padding: 8px 10px 4px;
  font-size: 12px;
  font-weight: var(--fw-medium);
  letter-spacing: 0.01em;
  color: var(--text-3);
}
.side__bg {
  width: 100%;
  justify-content: flex-start;
  height: 30px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-3);
}
.side__bg:hover {
  background: var(--surface-hover);
  border-color: transparent;
  color: var(--text-2);
}
.side__bg-chev {
  margin-left: auto;
}
.side__bg-list {
  padding: 2px 0 2px 8px;
}
.side__foot {
  padding: 8px 10px 10px;
  border-top: 1px solid var(--shell-border);
}
.side__acct {
  padding: 2px 0 0;
}
.acct {
  padding: 5px 6px;
  border-radius: var(--radius-md);
}
.acct__avatar {
  width: 22px;
  height: 22px;
  background: var(--brand-tint-strong);
  color: var(--brand);
  font-size: 12px;
}
.acct__name {
  font-size: 13px;
  color: var(--text-2);
}

/* 「更多」折叠区：收拢低频入口，避免一级导航视觉竞争 */
.side__more-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  height: 34px;
  padding: 0 10px;
  border-radius: var(--radius-md);
  font-family: inherit;
  font-size: 14px;
  line-height: 20px;
  color: var(--text-2);
  text-align: left;
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.side__more-toggle:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.side__more-toggle.is-active {
  color: var(--text);
  font-weight: var(--fw-medium);
}
.side__more-label {
  flex: 1;
  min-width: 0;
}
.side__more-chev {
  flex: none;
  color: var(--text-4);
  transition: transform 160ms var(--ease-out);
}
.side__more-chev.is-open {
  transform: rotate(180deg);
}
.side__more-dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--brand);
}
.side__more-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 2px 0 0 9px;
  padding: 2px 0 2px 9px;
  border-left: 1px solid var(--border);
}

</style>