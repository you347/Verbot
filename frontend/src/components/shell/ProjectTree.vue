<script setup lang="ts">
/**
 * 本文件用途：左侧栏「项目 → 对话」两级树（参考图3）。
 * 依据契约：GET /projects、GET /sessions、PATCH/DELETE sessions。
 * 说明：
 *   - 项目行：置顶优先；点击折叠/展开；右键或「…」出菜单（置顶/新建任务/资源管理器/改名/归档/删除）；
 *   - 对话行：缩进一级，点击进入 /chat/{session_id}；右键改名/删除；
 *   - 会话数据来自 session store，项目数据来自 project store，不造演示数据。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ElMessageBox } from 'element-plus'
import { ElMessage } from '@/ui/message'
import { useProjectStore } from '@/stores/project'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { status_meta } from '@/utils/status'
import { resolveWorkspace } from '@/api/workspace'
import { desktop_open_in_explorer } from '@/api/desktop'
import type { ProjectItem } from '@/api/projects'
import type { SessionListItem } from '@/api/session'
import AppIcon from './AppIcon.vue'
import ProjectActiveFx from '@/components/effects/ProjectActiveFx.vue'
import ProjectSearchHost from './ProjectSearchHost.vue'
import ProjectFormDialog from './ProjectFormDialog.vue'

const emit = defineEmits<{
  'new-task': [project_id: number]
  'create-project': []
}>()

const project_store = useProjectStore()
const session_store = useSessionStore()
const ui = useUiStore()
const route = useRoute()
const router = useRouter()

/** 折叠状态：默认全部展开；用户折叠记本地 */
const COLLAPSE_KEY = 'verbot_project_collapsed'
const collapsed = ref<Set<number>>(new Set(read_collapsed()))
function read_collapsed(): number[] {
  try {
    const raw = localStorage.getItem(COLLAPSE_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.filter((n) => typeof n === 'number') : []
  } catch {
    return []
  }
}
function persist_collapsed(): void {
  localStorage.setItem(COLLAPSE_KEY, JSON.stringify([...collapsed.value]))
}
function is_open(project_id: number): boolean {
  return !collapsed.value.has(project_id)
}
function toggle_project(project_id: number): void {
  if (collapsed.value.has(project_id)) collapsed.value.delete(project_id)
  else collapsed.value.add(project_id)
  collapsed.value = new Set(collapsed.value)
  persist_collapsed()
}

const active_session_id = computed(() =>
  typeof route.params.session_id === 'string' ? route.params.session_id : ''
)

/** 当前激活项目：优先当前会话所属项目，回退到项目选择器选中的项目 */
const active_project_id = computed(() => {
  const current = session_store.sessions.find(
    (s) => s.session_id === active_session_id.value
  )
  return current?.project_id ?? project_store.selected_project_id
})

/** 会话状态点颜色（真实 last_task_status） */
const task_dot = (status: string | null): string => status_meta(status).color

const total_sessions = computed(() => session_store.sessions.length)

/* --------------------------- 顶部搜索（Combobox） --------------------------- */
/** 值和类型用前缀区分：project:{id} / session:{session_id} */
const search_groups = computed(() => [
  {
    label: '项目',
    options: project_store.tree.map((group) => ({
      value: `project:${group.project.id}`,
      label: group.project.name,
      hint: group.project.workspace_path || (group.project.is_inbox ? '未归档' : '')
    }))
  },
  {
    label: '对话',
    options: session_store.sessions.map((session) => ({
      value: `session:${session.session_id}`,
      label: session.title || '未命名会话',
      hint: session.last_task_status || ''
    }))
  }
])

function on_search_select(value: string): void {
  if (value.startsWith('project:')) {
    const project_id = Number(value.slice('project:'.length))
    if (!Number.isFinite(project_id)) return
    project_store.select(project_id)
    // 选中项目时顺手展开，避免搜索到却在折叠组里看不到
    if (collapsed.value.has(project_id)) {
      collapsed.value.delete(project_id)
      collapsed.value = new Set(collapsed.value)
      persist_collapsed()
    }
    return
  }
  if (value.startsWith('session:')) {
    const session_id = value.slice('session:'.length)
    const target = session_store.sessions.find((s) => s.session_id === session_id)
    if (target?.project_id != null) project_store.select(target.project_id)
    ui.closeSide()
    void router.push(`/chat/${encodeURIComponent(session_id)}`)
  }
}

/* ------------------------------- 右键菜单 ------------------------------- */
type MenuTarget =
  | { kind: 'project'; project: ProjectItem }
  | { kind: 'session'; session: SessionListItem }

const menu = ref<{ open: boolean; x: number; y: number; target: MenuTarget | null }>({
  open: false,
  x: 0,
  y: 0,
  target: null
})

function open_menu(event: MouseEvent, target: MenuTarget): void {
  menu.value = { open: true, x: event.clientX, y: event.clientY, target }
}
function close_menu(): void {
  menu.value.open = false
}
function on_document_click(): void {
  close_menu()
}
onMounted(() => document.addEventListener('click', on_document_click))
onBeforeUnmount(() => document.removeEventListener('click', on_document_click))

const menu_project = computed(() =>
  menu.value.target?.kind === 'project' ? menu.value.target.project : null
)
const menu_session = computed(() =>
  menu.value.target?.kind === 'session' ? menu.value.target.session : null
)

/* ------------------------------- 项目动作 ------------------------------- */

/** LA-13：编辑分组（名称 + 多文件夹 + 主文件夹 + apply_to），行右侧按钮与菜单共用同一弹窗 */
const edit_dialog_open = ref(false)
const edit_dialog_project = ref<ProjectItem | null>(null)
function open_project_edit(project: ProjectItem): void {
  if (project.is_inbox) return
  edit_dialog_project.value = project
  edit_dialog_open.value = true
}
function on_project_saved(): void {
  void session_store.fetchSessions().catch(() => undefined)
}

async function toggle_pin(project: ProjectItem): Promise<void> {
  try {
    await project_store.update(project.id, { pinned: !project.pinned })
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '更新失败')
  }
}

function new_task(project: ProjectItem): void {
  if (project.is_inbox || project.archived) return
  project_store.select(project.id)
  emit('new-task', project.id)
}

async function open_explorer(project: ProjectItem): Promise<void> {
  if (!project.workspace_path) {
    ElMessage.warning('未归档项目没有工作区')
    return
  }
  try {
    const resolved = await resolveWorkspace(project.workspace_path)
    const host = resolved.host_path || resolved.normalized_path || project.workspace_path
    const result = await desktop_open_in_explorer(host)
    if (result.ok) {
      ElMessage.success('已在资源管理器打开项目文件夹')
      return
    }
    await navigator.clipboard?.writeText(host)
    ElMessage.success(`浏览器模式无法打开资源管理器，路径已复制：${host}`)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '打开失败')
  }
}

async function archive_project(project: ProjectItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `归档后项目「${project.name}」会在侧栏隐藏，对话仍然保留。`,
      '归档项目',
      { confirmButtonText: '归档', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await project_store.update(project.id, { archived: true })
    ElMessage.success('项目已归档')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '归档失败')
  }
}

async function delete_project(project: ProjectItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除项目「${project.name}」后，其下对话会移入「未归档」，不会被删除。`,
      '删除项目',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await project_store.remove(project.id)
    await session_store.fetchSessions().catch(() => undefined)
    ElMessage.success('项目已删除，对话已移入未归档')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '删除失败')
  }
}

/* ------------------------------- 会话动作 ------------------------------- */

async function rename_session(session: SessionListItem): Promise<void> {
  try {
    const { value } = await ElMessageBox.prompt('输入新的会话标题', '重命名对话', {
      inputValue: session.title || '',
      inputPattern: /\S+/,
      inputErrorMessage: '标题不能为空',
      confirmButtonText: '保存',
      cancelButtonText: '取消'
    })
    await session_store.renameSession(session.session_id, value.trim())
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    ElMessage.error(error instanceof Error ? error.message : '重命名失败')
  }
}

async function delete_session(session: SessionListItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除对话「${session.title || '未命名会话'}」？此操作只软删该会话及其任务。`,
      '删除对话',
      { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await session_store.removeSession(session.session_id)
    ElMessage.success('对话已删除')
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '删除失败')
  }
}

/** 项目行菜单动作分发（模板里逐个绑定，避免动态函数丢失 this） */
function menu_action(action: string): void {
  const project = menu_project.value
  const session = menu_session.value
  close_menu()
  if (project) {
    if (action === 'pin') void toggle_pin(project)
    if (action === 'new-task') new_task(project)
    if (action === 'explorer') void open_explorer(project)
    if (action === 'edit') open_project_edit(project)
    if (action === 'archive') void archive_project(project)
    if (action === 'delete') void delete_project(project)
  } else if (session) {
    if (action === 'session-rename') void rename_session(session)
    if (action === 'session-delete') void delete_session(session)
  }
}

watch(
  () => project_store.loaded,
  (loaded) => {
    if (!loaded) void project_store.load().catch(() => undefined)
  },
  { immediate: true }
)
</script>

<template>
  <div class="pt">
    <div class="pt__head">
      <span class="pt__caption">项目</span>
      <button
        type="button"
        class="pt__add"
        title="创建项目"
        aria-label="创建项目"
        @click.stop="emit('create-project')"
      >
        <AppIcon name="plus" :size="14" />
      </button>
    </div>

    <!-- 项目 / 对话搜索：输入即过滤，选中即跳转 -->
    <div class="pt__search">
      <ProjectSearchHost :groups="search_groups" @select="on_search_select" />
    </div>

    <!-- 项目/会话列表独立滚动：侧栏整栏不再出现滚轮 -->
    <div class="pt__list">
      <p v-if="project_store.loading && !project_store.projects.length" class="pt__empty">加载中…</p>

    <div v-for="group in project_store.tree" :key="group.project.id" class="pt__proj">
      <ProjectActiveFx
        :active="active_project_id === group.project.id"
        :current="project_store.selected_project_id === group.project.id && !group.project.is_inbox"
      >
        <div
          class="pt__proj-row"
          :class="{ 'is-inbox': group.project.is_inbox }"
          @click="toggle_project(group.project.id)"
          @contextmenu.prevent="open_menu($event, { kind: 'project', project: group.project })"
        >
          <AppIcon
            name="chevronDown"
            :size="12"
            class="pt__chev"
            :class="{ 'is-closed': !is_open(group.project.id) }"
          />
          <AppIcon :name="group.project.is_inbox ? 'archive' : 'folder'" :size="15" class="pt__ico" />
          <span class="pt__name" :title="group.project.workspace_path || group.project.name">
            {{ group.project.name }}
          </span>
          <span v-if="group.sessions.length" class="pt__count">{{ group.sessions.length }}</span>
          <button
            v-if="!group.project.is_inbox"
            type="button"
            class="pt__edit"
            title="编辑分组"
            aria-label="编辑分组"
            @click.stop="open_project_edit(group.project)"
          >
            <AppIcon name="pencil" :size="13" />
          </button>
          <button
            type="button"
            class="pt__more"
            title="项目菜单"
            aria-label="项目菜单"
            @click.stop="open_menu($event, { kind: 'project', project: group.project })"
          >
            <AppIcon name="more" :size="14" />
          </button>
        </div>
      </ProjectActiveFx>

      <div v-show="is_open(group.project.id)" class="pt__sessions">
        <RouterLink
          v-for="session in group.sessions"
          :key="session.session_id"
          :to="`/chat/${encodeURIComponent(session.session_id)}`"
          class="pt__sess"
          :class="{ 'is-active': session.session_id === active_session_id }"
          :title="session.title || '未命名会话'"
          @click="ui.closeSide()"
          @contextmenu.prevent="open_menu($event, { kind: 'session', session })"
        >
          <i class="pt__dot" :style="{ background: task_dot(session.last_task_status) }" />
          <span class="pt__title">{{ session.title || '未命名会话' }}</span>
          <span v-if="session.pinned" class="pt__pin"><AppIcon name="pin" :size="11" /></span>
        </RouterLink>
        <p v-if="!group.sessions.length && !group.project.is_inbox" class="pt__hint">
          暂无对话
        </p>
      </div>
    </div>

    <p v-if="project_store.loaded && !project_store.projects.length" class="pt__empty">
      还没有项目，点右上角 + 创建一个本地项目
    </p>
  </div>

    <Teleport to="body">
      <div
        v-if="menu.open"
        class="pt-menu"
        :style="{ left: `${menu.x}px`, top: `${menu.y}px` }"
        role="menu"
        @click.stop
        @contextmenu.prevent
      >
        <template v-if="menu_project">
          <button type="button" class="pt-menu__item" role="menuitem" @click="menu_action('pin')">
            <AppIcon name="pin" :size="15" />
            {{ menu_project.pinned ? '取消置顶' : '置顶项目' }}
          </button>
          <button
            v-if="!menu_project.is_inbox"
            type="button"
            class="pt-menu__item"
            role="menuitem"
            @click="menu_action('new-task')"
          >
            <AppIcon name="plus" :size="15" />
            创建新任务
          </button>
          <button
            type="button"
            class="pt-menu__item"
            role="menuitem"
            @click="menu_action('explorer')"
          >
            <AppIcon name="external" :size="15" />
            在资源管理器打开
          </button>
          <template v-if="!menu_project.is_inbox">
            <button type="button" class="pt-menu__item" role="menuitem" @click="menu_action('edit')">
              <AppIcon name="pencil" :size="15" />
              编辑项目
            </button>
            <div class="pt-menu__sep" />
            <button
              type="button"
              class="pt-menu__item"
              role="menuitem"
              @click="menu_action('archive')"
            >
              <AppIcon name="archive" :size="15" />
              归档项目
            </button>
            <button
              type="button"
              class="pt-menu__item is-danger"
              role="menuitem"
              @click="menu_action('delete')"
            >
              <AppIcon name="trash" :size="15" />
              删除
            </button>
          </template>
        </template>
        <template v-else-if="menu_session">
          <button
            type="button"
            class="pt-menu__item"
            role="menuitem"
            @click="menu_action('session-rename')"
          >
            <AppIcon name="pencil" :size="15" />
            重命名对话
          </button>
          <button
            type="button"
            class="pt-menu__item is-danger"
            role="menuitem"
            @click="menu_action('session-delete')"
          >
            <AppIcon name="trash" :size="15" />
            删除对话
          </button>
        </template>
      </div>
    </Teleport>

    <!-- LA-13：编辑分组（名称 + 多文件夹 + 主文件夹 + apply_to） -->
    <ProjectFormDialog
      v-model="edit_dialog_open"
      :project="edit_dialog_project"
      @saved="on_project_saved"
    />
  </div>
</template>

<style scoped>
.pt {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
  min-height: 0;
}
.pt__list {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding-right: 2px;
}
/* 触屏：整栏恢复滚动时，列表不再单独滚动（避免双滚轮） */
@media (max-width: 767px), (pointer: coarse) {
  .pt {
    flex: none;
  }
  .pt__list {
    overflow: visible;
  }
}
.pt__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 8px 4px 10px;
}
.pt__caption {
  font-size: 12px;
  color: var(--text-3, #9aa0ae);
  letter-spacing: 0.4px;
}
.pt__add {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-3, #9aa0ae);
  cursor: pointer;
}
.pt__add:hover {
  background: var(--bg-hover, rgba(255, 255, 255, 0.07));
  color: var(--text-1, #e6e8ee);
}
.pt__proj {
  display: flex;
  flex-direction: column;
}
.pt__search {
  padding: 2px 6px 6px;
}
.pt__proj-row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 26px;
  padding: 3px 8px 3px 6px;
  border-radius: 7px;
  cursor: pointer;
  color: var(--text-2, #c3c7d1);
  user-select: none;
}
.pt__proj-row:hover {
  background: var(--bg-hover, rgba(255, 255, 255, 0.06));
}
.pt__chev {
  flex: none;
  transition: transform 160ms ease;
}
.pt__chev.is-closed {
  transform: rotate(-90deg);
}
.pt__ico {
  flex: none;
  color: var(--text-3, #9aa0ae);
}
.pt__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--vb-font-sidebar-size, 13px);
  font-weight: 600;
}
.pt__count {
  flex: none;
  min-width: 16px;
  padding: 0 4px;
  border-radius: 8px;
  font-size: 11px;
  line-height: 16px;
  text-align: center;
  color: var(--text-3, #9aa0ae);
  background: var(--bg-2, rgba(255, 255, 255, 0.06));
}
.pt__edit,
.pt__more {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-3, #9aa0ae);
  cursor: pointer;
  opacity: 0;
}
.pt__edit:focus-visible,
.pt__more:focus-visible {
  opacity: 1;
  outline: 2px solid var(--accent, #ececec);
  outline-offset: 1px;
}
.pt__proj-row:hover .pt__edit,
.pt__proj-row:hover .pt__more {
  opacity: 1;
}
.pt__edit:hover,
.pt__more:hover {
  background: var(--bg-2, rgba(255, 255, 255, 0.1));
  color: var(--text-1, #e6e8ee);
}
.pt__sessions {
  display: flex;
  flex-direction: column;
  gap: 1px;
  /* 楼梯状：对话相对项目缩进一级（只有两级） */
  padding-left: 22px;
}
.pt__sess {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 24px;
  padding: 3px 8px;
  border-radius: 7px;
  color: var(--text-2, #c3c7d1);
  text-decoration: none;
  font-size: calc(var(--vb-font-sidebar-size, 13px) - 0.5px);
}
.pt__sess:hover {
  background: var(--bg-hover, rgba(255, 255, 255, 0.06));
}
.pt__sess.is-active {
  background: var(--bg-active, rgba(255, 255, 255, 0.1));
  color: var(--text-1, #e6e8ee);
  font-weight: 600;
}
.pt__dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}
.pt__title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.pt__pin {
  flex: none;
  display: inline-flex;
  color: var(--text-3, #9aa0ae);
}
.pt__hint,
.pt__empty {
  margin: 2px 10px 4px;
  font-size: 12px;
  color: var(--text-3, #9aa0ae);
}
.pt-menu {
  position: fixed;
  z-index: 4000;
  min-width: 190px;
  padding: 6px;
  border-radius: 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  background: var(--surface-elevated, #1b1e25);
  box-shadow: var(--shadow-lg, 0 12px 32px rgba(0, 0, 0, 0.35));
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.pt-menu__item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px 10px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--text, #e6e8ee);
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}
.pt-menu__item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
}
.pt-menu__item.is-danger {
  color: var(--st-error, #ff6b6b);
}
.pt-menu__sep {
  height: 1px;
  margin: 4px 2px;
  background: var(--border, rgba(255, 255, 255, 0.1));
}

/* 触屏：树行/菜单补到 44px；更多按钮常显（触屏没有 hover） */
@media (max-width: 767px), (pointer: coarse) {
  .pt__add {
    width: 44px;
    height: 44px;
  }
  .pt__proj-row,
  .pt__sess,
  .pt-menu__item {
    min-height: 44px;
  }
  .pt__edit,
  .pt__more {
    width: 44px;
    height: 44px;
    opacity: 1;
  }
}
</style>
