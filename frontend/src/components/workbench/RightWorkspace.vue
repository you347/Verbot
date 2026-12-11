<script setup lang="ts">
/**
 * 右栏工作区：浏览器式标签容器。
 *
 * 标签类型：任务摘要 / 文件浏览 / 文件预览 / 产出预览 / 内嵌浏览器 / 侧边对话 /
 * 代码变更 / 终端 / 部署站点。空态展示「从这里开始」入口；顶部固定「+」「文件夹」
 * 「第二侧栏」按钮；文件/产出/网页标签右键可「在外部打开」（桌面独立窗口）。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import TaskTrackerPanel from './TaskTrackerPanel.vue'
import WorkspaceFileBrowser from './WorkspaceFileBrowser.vue'
import WorkspaceFileView from './WorkspaceFileView.vue'
import OutputFileView from './OutputFileView.vue'
import BrowserTab from './BrowserTab.vue'
import SideChatTab from './SideChatTab.vue'
import TerminalTab from './TerminalTab.vue'
import DeploySitesTab from './DeploySitesTab.vue'
import ChangeEvidencePanel from './ChangeEvidencePanel.vue'
import { downloadWorkspaceFile, file_basename } from '@/api/workspaceFile'
import { resolveWorkspace } from '@/api/workspace'
import {
  desktop_open_in_explorer,
  desktop_open_preview_window,
  is_desktop
} from '@/api/desktop'
import { download_blob, download_error_message, save_blob, type OutputItem } from '@/api/resource'
import type {
  WorkbenchMessage,
  WorkbenchStep,
  WorkbenchTaskHeader
} from './types'

const props = withDefaults(
  defineProps<{
    task?: WorkbenchTaskHeader | null
    steps?: WorkbenchStep[]
    outputs?: OutputItem[]
    outputs_error?: string
    stop_phase?: 'idle' | 'requested' | 'stopped' | 'failed'
    can_stop?: boolean
    can_retry?: boolean
    loading?: boolean
    messages?: WorkbenchMessage[]
    agent_id?: number | null
    workspace_path?: string
    /** 窄屏抽屉形态：宽度 100%、无左边框 */
    overlay?: boolean
  }>(),
  {
    task: null,
    steps: () => [],
    outputs: () => [],
    outputs_error: '',
    stop_phase: 'idle',
    can_stop: false,
    can_retry: false,
    loading: false,
    messages: () => [],
    agent_id: null,
    workspace_path: '',
    overlay: false
  }
)

const emit = defineEmits<{
  stop: []
  retry: []
  edit_plan: []
  preview: [output: OutputItem]
  close: []
  'open-insights': []
  'open-workspace': []
}>()

type TabKind =
  | 'task'
  | 'files'
  | 'file'
  | 'output'
  | 'browser'
  | 'sidechat'
  | 'changes'
  | 'terminal'
  | 'sites'

interface WorkspaceTab {
  id: string
  kind: TabKind
  title: string
  closable: boolean
  file_task_id?: number
  file_path?: string
  browser_url?: string
  output?: OutputItem
}

/* ------------------------------ 宽度 / 拖拽（P3） ------------------------------ */
const RW_WIDTH_KEY = 'verbot.tracker.width'
const RW_MIN_WIDTH = 320
const RW_MAX_WIDTH = 900
const RW_DEFAULT_WIDTH = 420

function read_rw_width(): number {
  const raw = Number(localStorage.getItem(RW_WIDTH_KEY))
  if (Number.isFinite(raw) && raw >= RW_MIN_WIDTH && raw <= RW_MAX_WIDTH) return raw
  return RW_DEFAULT_WIDTH
}

const rw_width = ref(read_rw_width())

function start_resize(event: PointerEvent): void {
  if (props.overlay) return
  event.preventDefault()
  const start_x = event.clientX
  const start_width = rw_width.value
  const on_move = (move_event: PointerEvent): void => {
    const next = start_width + (start_x - move_event.clientX)
    rw_width.value = Math.max(RW_MIN_WIDTH, Math.min(RW_MAX_WIDTH, Math.round(next)))
  }
  const on_up = (): void => {
    window.removeEventListener('pointermove', on_move)
    window.removeEventListener('pointerup', on_up)
    try {
      localStorage.setItem(RW_WIDTH_KEY, String(rw_width.value))
    } catch {
      /* 隐私模式：只失去持久化 */
    }
  }
  window.addEventListener('pointermove', on_move)
  window.addEventListener('pointerup', on_up)
}

function reset_rw_width(): void {
  rw_width.value = RW_DEFAULT_WIDTH
  try {
    localStorage.setItem(RW_WIDTH_KEY, String(RW_DEFAULT_WIDTH))
  } catch {
    /* 只失去持久化 */
  }
}

const tabs = ref<WorkspaceTab[]>([])
const active_id = ref('')
const menu_open = ref(false)
const ctx = ref<{ x: number; y: number; tab_id: string } | null>(null)

const active_tab = computed(() => tabs.value.find((tab) => tab.id === active_id.value) ?? null)

function find_tab(id: string): WorkspaceTab | undefined {
  return tabs.value.find((tab) => tab.id === id)
}

function add_tab(tab: WorkspaceTab, activate = true): void {
  const existing = find_tab(tab.id)
  if (existing) {
    if (activate) active_id.value = existing.id
    return
  }
  tabs.value.push(tab)
  if (activate) active_id.value = tab.id
}

function close_tab(id: string): void {
  const index = tabs.value.findIndex((tab) => tab.id === id)
  if (index < 0) return
  tabs.value.splice(index, 1)
  if (active_id.value === id) {
    const fallback = tabs.value[index] ?? tabs.value[index - 1] ?? null
    active_id.value = fallback?.id ?? ''
  }
}

function close_others(id: string): void {
  tabs.value = tabs.value.filter((tab) => tab.id === id)
  active_id.value = tabs.value[0]?.id ?? ''
}

function close_all(): void {
  tabs.value = []
  active_id.value = ''
}

/* ------------------------------ 打开入口 ------------------------------ */

function open_task_tab(): void {
  if (!props.task) {
    ElMessage.info('选择或创建一个任务后再打开任务摘要')
    return
  }
  add_tab({ id: 'task', kind: 'task', title: '任务摘要', closable: true })
}

function open_files_tab(): void {
  if (!props.task) {
    ElMessage.info('选择或创建一个任务后再浏览工作区文件')
    return
  }
  add_tab({
    id: 'files',
    kind: 'files',
    title: '文件',
    closable: true,
    file_task_id: props.task.id
  })
}

function open_changes_tab(): void {
  if (!props.task) {
    ElMessage.info('选择或创建一个任务后再查看代码变更')
    return
  }
  add_tab({ id: 'changes', kind: 'changes', title: '代码变更', closable: true })
}

function open_terminal_tab(): void {
  if (!props.task) {
    ElMessage.info('选择或创建一个任务后再打开终端')
    return
  }
  add_tab({ id: 'terminal', kind: 'terminal', title: '终端', closable: true })
}

function open_sites_tab(): void {
  if (!props.task) {
    ElMessage.info('选择或创建一个任务后再部署站点')
    return
  }
  add_tab({ id: 'sites', kind: 'sites', title: '部署站点', closable: true })
}

function open_side_chat(): void {
  add_tab({ id: 'sidechat', kind: 'sidechat', title: '侧边对话', closable: true })
}

function open_browser(url?: string): void {
  if (url) {
    const id = `browser:${url}`
    add_tab({ id, kind: 'browser', title: '浏览器', closable: true, browser_url: url })
    return
  }
  add_tab({ id: 'browser:new', kind: 'browser', title: '浏览器', closable: true })
}

function open_file(path: string, task_id: number | null = props.task?.id ?? null): void {
  if (task_id == null) {
    ElMessage.info('请先选择任务')
    return
  }
  const id = `file:${task_id}:${path}`
  add_tab({
    id,
    kind: 'file',
    title: file_basename(path),
    closable: true,
    file_task_id: task_id,
    file_path: path
  })
}

function open_output(output: OutputItem): void {
  add_tab({
    id: `output:${output.id}`,
    kind: 'output',
    title: output.file_name || `产出 #${output.id}`,
    closable: true,
    output
  })
}

/** 会话文字里的链接：http(s) → 浏览器标签；路径 → 工作区文件标签 */
function open_link(raw: string): void {
  const text = (raw || '').trim()
  if (!text) return
  if (/^https?:\/\//i.test(text)) {
    open_browser(text)
    return
  }
  const workspace = props.workspace_path || props.task?.workspace_path || ''
  let path = text.replace(/\\/g, '/')
  if (workspace) {
    const normalized_workspace = workspace.replace(/\\/g, '/').replace(/\/$/, '')
    if (path.startsWith(normalized_workspace + '/')) {
      path = path.slice(normalized_workspace.length + 1)
    }
  }
  while (path.startsWith('./')) path = path.slice(2)
  if (path.startsWith('/')) {
    ElMessage.warning('该文件不在当前工作区内')
    return
  }
  open_file(path)
}

defineExpose({
  open_task_tab,
  open_files_tab,
  open_changes_tab,
  open_terminal_tab,
  open_sites_tab,
  open_side_chat,
  open_browser,
  open_file,
  open_output,
  open_link
})

/* ------------------------------ 工作区 / 外部打开 ------------------------------ */

async function host_path(): Promise<string> {
  const workspace = props.task?.workspace_path || props.workspace_path
  if (!workspace) return ''
  try {
    const resolved = await resolveWorkspace(workspace)
    return resolved.host_path || resolved.normalized_path || workspace
  } catch {
    return workspace
  }
}

async function on_open_workspace(): Promise<void> {
  const path = await host_path()
  if (!path) {
    ElMessage.info('当前任务没有工作区路径')
    return
  }
  if (is_desktop()) {
    const result = await desktop_open_in_explorer(path)
    if (result.ok) {
      ElMessage.success('已在资源管理器打开工作区')
    } else {
      ElMessage.error(result.error || '打开资源管理器失败')
    }
    return
  }
  try {
    await navigator.clipboard.writeText(path)
    ElMessage.success(`浏览器模式无法打开资源管理器，路径已复制：${path}`)
  } catch {
    ElMessage.info(`工作区路径：${path}`)
  }
}

function origin(): string {
  return window.location.origin
}

async function open_external(tab: WorkspaceTab): Promise<void> {
  menu_open.value = false
  ctx.value = null
  let url = ''
  if (tab.kind === 'browser' && tab.browser_url) {
    url = tab.browser_url
  } else if (tab.kind === 'file' && tab.file_task_id != null && tab.file_path) {
    const query = new URLSearchParams({
      type: 'file',
      task_id: String(tab.file_task_id),
      path: tab.file_path
    })
    url = `${origin()}/preview?${query.toString()}`
  } else if (tab.kind === 'output' && tab.output) {
    const query = new URLSearchParams({
      type: 'output',
      output_id: String(tab.output.id),
      file_name: tab.output.file_name || '',
      file_type: tab.output.file_type || ''
    })
    url = `${origin()}/preview?${query.toString()}`
  } else {
    ElMessage.info('该标签没有可外部打开的地址')
    return
  }
  await open_external_url(url, tab.title || 'Verbot 预览')
}

async function open_external_url(url: string, title = 'Verbot 预览'): Promise<void> {
  const result = await desktop_open_preview_window(url, title)
  if (!result.ok) {
    ElMessage.error(result.error || '打开外部窗口失败')
  }
}

async function download_file(tab: WorkspaceTab): Promise<void> {
  if (tab.file_task_id == null || !tab.file_path) return
  try {
    const blob = await downloadWorkspaceFile(tab.file_task_id, tab.file_path, true)
    save_blob(blob, file_basename(tab.file_path))
  } catch (e) {
    ElMessage.error(download_error_message(e))
  }
}

async function download_output(tab: WorkspaceTab): Promise<void> {
  if (!tab.output) return
  try {
    const blob = await download_blob(tab.output)
    save_blob(blob, tab.output.file_name)
  } catch (e) {
    ElMessage.error(download_error_message(e))
  }
}

/* ------------------------------ 右键菜单 ------------------------------ */

function on_context(event: MouseEvent, tab: WorkspaceTab): void {
  event.preventDefault()
  ctx.value = { x: event.clientX, y: event.clientY, tab_id: tab.id }
}

function close_context(): void {
  ctx.value = null
}

const ctx_tab = computed(() =>
  ctx.value ? tabs.value.find((tab) => tab.id === ctx.value?.tab_id) ?? null : null
)

const ctx_can_external = computed(() =>
  ['browser', 'file', 'output'].includes(ctx_tab.value?.kind ?? '')
)

/* ------------------------------ 生命周期 ------------------------------ */

function on_global_click(event: MouseEvent): void {
  const target = event.target as HTMLElement | null
  if (menu_open.value && !target?.closest('[data-rw-menu]')) {
    menu_open.value = false
  }
  if (ctx.value) close_context()
}

watch(
  () => props.task?.id ?? null,
  (id) => {
    if (id != null) {
      if (!tabs.value.some((tab) => tab.kind === 'task')) {
        open_task_tab()
      }
    } else {
      // 回到空态：关闭任务摘要，让「从这里开始」重新出现
      close_tab('task')
    }
  },
  { immediate: true }
)

onMounted(() => {
  window.addEventListener('click', on_global_click)
})

onBeforeUnmount(() => {
  window.removeEventListener('click', on_global_click)
})
</script>

<template>
  <aside
    class="rw"
    :class="{ 'is-overlay': overlay }"
    :style="overlay ? undefined : { width: `${rw_width}px` }"
  >
    <div
      v-if="!overlay"
      class="rw__resize"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整右侧栏宽度"
      title="拖动调整右侧栏宽度，双击复位"
      @pointerdown="start_resize"
      @dblclick="reset_rw_width"
    />
    <div class="rw__head">
      <div class="rw__tabs" role="tablist" aria-label="右侧栏标签">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          role="tab"
          class="rw__tab"
          :class="{ 'is-active': tab.id === active_id }"
          :aria-selected="tab.id === active_id"
          :title="tab.title"
          @click="active_id = tab.id"
          @contextmenu="on_context($event, tab)"
        >
          <span class="rw__tab-title">{{ tab.title }}</span>
          <span
            v-if="tab.closable"
            class="rw__tab-close"
            role="button"
            aria-label="关闭标签"
            @click.stop="close_tab(tab.id)"
          >×</span>
        </button>
      </div>

      <div class="rw__actions" data-rw-menu>
        <button
          type="button"
          class="rw__icon"
          title="打开工作区（资源管理器）"
          @click="on_open_workspace"
        >
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
          </svg>
        </button>
        <button
          type="button"
          class="rw__icon"
          title="新增标签"
          @click.stop="menu_open = !menu_open"
        >
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
            <path d="M12 5v14M5 12h14" />
          </svg>
        </button>
        <button
          type="button"
          class="rw__icon"
          title="打开第二侧栏"
          @click="emit('open-insights')"
        >
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <rect x="3" y="4" width="18" height="16" rx="2" />
            <path d="M15 4v16" />
          </svg>
        </button>
        <button type="button" class="rw__icon" title="收起右侧栏" @click="emit('close')">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="m9 6 6 6-6 6" />
          </svg>
        </button>

        <!-- 「+」菜单：与空态同一套入口 -->
        <div v-if="menu_open" class="rw__menu" @click.stop>
          <button type="button" class="rw__menu-item" @click="menu_open = false; open_task_tab()">▤ 任务摘要</button>
          <button type="button" class="rw__menu-item" @click="menu_open = false; open_files_tab()">◫ 文件</button>
          <button type="button" class="rw__menu-item" @click="menu_open = false; open_browser()">◎ 浏览器</button>
          <button type="button" class="rw__menu-item" @click="menu_open = false; open_side_chat()">✎ 侧边对话</button>
          <button type="button" class="rw__menu-item" @click="menu_open = false; open_changes_tab()">⇄ 代码变更</button>
          <button type="button" class="rw__menu-item" @click="menu_open = false; open_terminal_tab()">›_ 终端</button>
          <button type="button" class="rw__menu-item" @click="menu_open = false; open_sites_tab()">◇ 部署站点</button>
        </div>
      </div>
    </div>

    <!-- 空态：从这里开始 -->
    <div v-if="!tabs.length" class="rw__start">
      <p class="rw__start-title">从这里开始</p>
      <p class="rw__start-hint">任务摘要、文件、浏览器与更多工具，都会以标签页在这里打开。</p>
      <div class="rw__start-grid">
        <button type="button" class="rw__start-item" @click="open_task_tab()">
          <b>▤</b><span>任务摘要</span>
        </button>
        <button type="button" class="rw__start-item" @click="open_files_tab()">
          <b>◫</b><span>文件</span>
        </button>
        <button type="button" class="rw__start-item" @click="open_browser()">
          <b>◎</b><span>浏览器</span>
        </button>
        <button type="button" class="rw__start-item" @click="open_side_chat()">
          <b>✎</b><span>侧边对话</span>
        </button>
        <button type="button" class="rw__start-item" @click="open_changes_tab()">
          <b>⇄</b><span>代码变更</span>
        </button>
        <button type="button" class="rw__start-item" @click="open_terminal_tab()">
          <b>›_</b><span>终端</span>
        </button>
        <button type="button" class="rw__start-item" @click="open_sites_tab()">
          <b>◇</b><span>部署站点</span>
        </button>
      </div>
    </div>

    <!-- 标签内容：全部挂载，v-show 切换，保留终端/对话状态 -->
    <div v-else class="rw__body">
      <div
        v-for="tab in tabs"
        v-show="tab.id === active_id"
        :key="tab.id"
        class="rw__pane"
        role="tabpanel"
      >
        <TaskTrackerPanel
          v-if="tab.kind === 'task'"
          embedded
          :task="task"
          :steps="steps"
          :outputs="outputs"
          :outputs_error="outputs_error"
          :stop_phase="stop_phase"
          :can_stop="can_stop"
          :can_retry="can_retry"
          :loading="loading"
          :messages="messages"
          @stop="emit('stop')"
          @retry="emit('retry')"
          @edit_plan="emit('edit_plan')"
          @preview="open_output"
        />
        <WorkspaceFileBrowser
          v-else-if="tab.kind === 'files' && tab.file_task_id != null"
          :task_id="tab.file_task_id"
          @open-file="(path) => open_file(path, tab.file_task_id)"
          @open-workspace="on_open_workspace"
        />
        <WorkspaceFileView
          v-else-if="tab.kind === 'file' && tab.file_task_id != null && tab.file_path"
          :task_id="tab.file_task_id"
          :path="tab.file_path"
          @download="download_file(tab)"
        />
        <OutputFileView
          v-else-if="tab.kind === 'output' && tab.output"
          :output="tab.output"
          @download="download_output(tab)"
        />
        <BrowserTab
          v-else-if="tab.kind === 'browser'"
          :initial_url="tab.browser_url"
          @external-open="(url) => open_external({ ...tab, browser_url: url })"
        />
        <SideChatTab
          v-else-if="tab.kind === 'sidechat'"
          :agent_id="agent_id"
          :workspace_path="workspace_path || task?.workspace_path || ''"
        />
        <ChangeEvidencePanel
          v-else-if="tab.kind === 'changes' && task"
          :task_id="task.id"
        />
        <TerminalTab
          v-else-if="tab.kind === 'terminal' && task"
          :task_id="task.id"
        />
        <DeploySitesTab
          v-else-if="tab.kind === 'sites' && task"
          :task_id="task.id"
          :task_title="task.title"
          @open-site="open_browser"
          @external-open="(url) => open_external_url(url, '站点预览')"
        />
      </div>
    </div>

    <!-- 右键菜单 -->
    <Teleport to="body">
      <div
        v-if="ctx && ctx_tab"
        class="rw__ctx"
        :style="{ left: `${ctx.x}px`, top: `${ctx.y}px` }"
        @click.stop
      >
        <button
          v-if="ctx_can_external"
          type="button"
          class="rw__ctx-item"
          @click="open_external(ctx_tab)"
        >在外部打开</button>
        <button type="button" class="rw__ctx-item" @click="close_tab(ctx_tab.id); close_context()">关闭</button>
        <button type="button" class="rw__ctx-item" @click="close_others(ctx_tab.id); close_context()">关闭其他</button>
        <button type="button" class="rw__ctx-item" @click="close_all(); close_context()">关闭全部</button>
      </div>
    </Teleport>
  </aside>
</template>

<style scoped>
.rw {
  position: relative;
  width: 420px;
  flex: none;
  min-height: 0;
  display: flex;
  flex-direction: column;
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: var(--bg, #212121);
}
/* 右侧栏左缘拖拽手柄（P3）：命中区 6px，hover 显示 1px 高亮线 */
.rw__resize {
  position: absolute;
  left: -3px;
  top: 0;
  bottom: 0;
  width: 6px;
  z-index: 6;
  cursor: col-resize;
}
.rw__resize::after {
  content: '';
  position: absolute;
  left: 2.5px;
  top: 0;
  bottom: 0;
  width: 1px;
  background: transparent;
  transition: background 120ms ease;
}
.rw__resize:hover::after {
  background: var(--accent, #ececec);
}

.rw.is-overlay {
  width: 100%;
  height: 100%;
  border-left: none;
}

.rw__head {
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
  height: var(--topbar-h, 52px);
  padding: 0 8px 0 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.rw__tabs {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 2px;
  overflow-x: auto;
  scrollbar-width: none;
}

.rw__tabs::-webkit-scrollbar {
  display: none;
}

.rw__tab {
  flex: none;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 168px;
  height: 28px;
  padding: 0 8px 0 10px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}

.rw__tab:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text-2, #b4b4b4);
}

.rw__tab.is-active {
  border-color: var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface-2, #2b2b2b);
  color: var(--text, #ececec);
}

.rw__tab-title {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.rw__tab-close {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 15px;
  height: 15px;
  border-radius: 4px;
  font-size: 13px;
  line-height: 1;
  color: inherit;
  opacity: 0.55;
}

.rw__tab-close:hover {
  background: var(--surface-3, #303030);
  opacity: 1;
}

.rw__actions {
  position: relative;
  flex: none;
  display: flex;
  align-items: center;
  gap: 1px;
}

.rw__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}

.rw__icon:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.rw__menu {
  position: absolute;
  top: 32px;
  right: 0;
  z-index: 30;
  min-width: 148px;
  padding: 4px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  border-radius: 8px;
  background: var(--surface, #262626);
  box-shadow: var(--shadow-lg, 0 12px 32px rgba(0, 0, 0, 0.4));
}

.rw__menu-item {
  display: block;
  width: 100%;
  padding: 6px 9px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  text-align: left;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.rw__menu-item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.rw__start {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 24px 18px;
}

.rw__start-title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.rw__start-hint {
  margin: 0 0 8px;
  max-width: 290px;
  font-size: 11px;
  line-height: 1.7;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}

.rw__start-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 6px;
  width: 100%;
  max-width: 320px;
}

.rw__start-item {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: 10px 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 8px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.rw__start-item:hover {
  border-color: var(--border-strong, rgba(255, 255, 255, 0.18));
  background: var(--surface-hover, rgba(255, 255, 255, 0.06));
  color: var(--text, #ececec);
}

.rw__start-item b {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}

.rw__body {
  flex: 1;
  min-height: 0;
  display: flex;
  overflow: hidden;
}

.rw__pane {
  flex: 1;
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.rw__ctx {
  position: fixed;
  z-index: 3000;
  min-width: 132px;
  padding: 4px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  border-radius: 8px;
  background: var(--surface, #262626);
  box-shadow: var(--shadow-lg, 0 12px 32px rgba(0, 0, 0, 0.4));
}

.rw__ctx-item {
  display: block;
  width: 100%;
  padding: 6px 9px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  text-align: left;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.rw__ctx-item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}
</style>
