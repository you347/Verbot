<script setup lang="ts">
/**
 * 本文件用途：聊天输入条「＋」的分组菜单。
 *
 * 结构对齐参考图：
 *   上传附件 / Verbot 的文件 / 我的产物
 *   ─────────────
 *   命令（Side Chat / Spec / Plan / Goal / Browser）
 *   插件（跳转插件市场 /marketplace）
 *   技能
 *
 * 数据真实性：
 *   - 文件来自当前任务的工作区（GET /api/v1/files/workspace/list），无任务时禁用；
 *   - 产物来自 GET /api/v1/outputs，技能来自 GET /api/v1/agents/skills；
 *   - 插件入口跳转真实插件市场页面（插件 / 技能 / MCP 统一入口）。
 * 交互：根菜单常驻，悬停/点击展开右侧子菜单；Esc 逐级返回，点击外部关闭。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import type { Attachment } from '@/api/task'
import { listOutputs } from '@/api/resource'
import { listSkills } from '@/api/agent'
import {
  file_extension,
  listWorkspaceFiles,
  type WorkspaceFileEntry
} from '@/api/workspaceFile'

type Panel = 'root' | 'files' | 'outputs' | 'commands' | 'skills'
export type PlusCommand = 'sidechat' | 'spec' | 'plan' | 'goal' | 'browser'

const props = withDefaults(
  defineProps<{
    open: boolean
    /** 锚点：由 ＋ 按钮的 getBoundingClientRect 计算，菜单用 fixed 定位 */
    anchor_left?: number
    anchor_bottom?: number
    /** 当前任务 ID：工作区文件列表按任务归属查询；为空则禁用 */
    task_id?: number | null
    /** 任务工作区容器路径：用于把相对文件路径拼成附件绝对路径 */
    workspace_path?: string
  }>(),
  {
    anchor_left: 12,
    anchor_bottom: 96,
    task_id: null,
    workspace_path: ''
  }
)

const emit = defineEmits<{
  'update:open': [open: boolean]
  attach: [attachment: Attachment]
  'pick-files': []
  command: [command: PlusCommand]
  /** 菜单里的页面入口（当前：插件市场） */
  navigate: [path: string]
}>()

/* ------------------------------ 图标 ------------------------------ */

const ICON = {
  paperclip:
    'M21.44 11.05 12.25 20.24a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48',
  file: ['M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z', 'M14 2v6h6'],
  package: [
    'm7.5 4.27 9 5.15',
    'M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z',
    'm3.3 7 8.7 5 8.7-5',
    'M12 22V12'
  ],
  bolt: 'M13 2 3 14h9l-1 8 10-12h-9z',
  puzzle: [
    'M19.4 14.9a2 2 0 0 0 0 2.8l-1.7 1.7a2 2 0 0 0-2.8 0l-1.2 1.2a2 2 0 0 1-2.8 0l-1.2-1.2a2 2 0 0 0-2.8 0l-1.7-1.7a2 2 0 0 1 0-2.8 2 2 0 0 0 0-2.8L2.5 9.7a2 2 0 0 1 0-2.8l1.7-1.7a2 2 0 0 0 2.8 0l1.2-1.2a2 2 0 0 1 2.8 0l1.2 1.2a2 2 0 0 0 2.8 0l1.7 1.7a2 2 0 0 1 0 2.8 2 2 0 0 0 0 2.8z'
  ],
  book: [
    'M4 19.5A2.5 2.5 0 0 1 6.5 17H20',
    'M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z'
  ],
  chat: 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z',
  scroll: ['M8 2h11a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2', 'M8 2v4', 'M8 10h8', 'M8 14h8', 'M8 18h5'],
  list: ['M8 6h13', 'M8 12h13', 'M8 18h13', 'M3 6h.01', 'M3 12h.01', 'M3 18h.01'],
  target: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z', 'M12 18a6 6 0 1 0 0-12 6 6 0 0 0 0 12z', 'M12 14a2 2 0 1 0 0-4 2 2 0 0 0 0 4z'],
  globe: ['M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z', 'M2 12h20', 'M12 2a15 15 0 0 1 0 20 15 15 0 0 1 0-20z'],
  folder: 'M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z',
  chevron: 'm9 18 6-6-6-6',
  arrow_left: 'm15 18-6-6 6-6'
} as const

/* ------------------------------ 根菜单 ------------------------------ */

const root = ref<HTMLElement | null>(null)
const panel = ref<Panel>('root')

interface RootItem {
  key: string
  label: string
  icon: readonly string[]
  panel?: Panel
  /** 无子菜单时直接执行的动作 */
  action?: 'pick-files' | 'open-marketplace'
  disabled?: boolean
  hint?: string
}

const root_items = computed<RootItem[]>(() => {
  const files_disabled = props.task_id == null
  return [
    { key: 'upload', label: '上传附件', icon: to_list(ICON.paperclip), action: 'pick-files' },
    {
      key: 'files',
      label: 'Verbot 的文件',
      icon: ICON.file,
      panel: 'files',
      disabled: files_disabled,
      hint: files_disabled ? '先选择或创建任务' : ''
    },
    { key: 'outputs', label: '我的产物', icon: ICON.package, panel: 'outputs' },
    { key: 'sep-1', label: '', icon: [], panel: undefined },
    { key: 'commands', label: '命令', icon: to_list(ICON.bolt), panel: 'commands' },
    {
      key: 'plugins',
      label: '插件',
      icon: ICON.puzzle,
      action: 'open-marketplace',
      hint: '插件市场'
    },
    { key: 'skills', label: '技能', icon: ICON.book, panel: 'skills' }
  ]
})

function to_list(path: string | readonly string[]): readonly string[] {
  return typeof path === 'string' ? [path] : path
}

function close(): void {
  emit('update:open', false)
}

function open_panel(next: Panel): void {
  panel.value = next
  if (next === 'files') void load_files(file_path.value)
  else if (next === 'outputs') void load_outputs()
  else if (next === 'skills') void load_skills()
}

function on_root_click(item: RootItem): void {
  if (item.disabled) return
  if (item.action === 'pick-files') {
    emit('pick-files')
    close()
    return
  }
  if (item.action === 'open-marketplace') {
    emit('navigate', '/marketplace')
    close()
    return
  }
  if (item.panel) open_panel(item.panel)
}

/* ------------------------------ 文件子菜单 ------------------------------ */

const file_path = ref('')
const file_parent = ref<string | null>(null)
const file_entries = ref<WorkspaceFileEntry[]>([])
const file_loading = ref(false)
const file_error = ref('')
const file_loaded = ref(false)
const file_seq = ref(0)

async function load_files(path: string): Promise<void> {
  if (props.task_id == null) {
    file_error.value = '先选择或创建任务，才能浏览该任务的工作区文件'
    file_entries.value = []
    return
  }
  const seq = ++file_seq.value
  file_loading.value = true
  file_error.value = ''
  try {
    const data = await listWorkspaceFiles(props.task_id, path)
    if (seq !== file_seq.value) return
    file_path.value = data.path ?? path
    file_parent.value = data.parent_path ?? null
    file_entries.value = [...(data.entries ?? [])].sort((a, b) => {
      if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1
      return a.name.localeCompare(b.name, 'zh-CN')
    })
    file_loaded.value = true
  } catch (error) {
    if (seq !== file_seq.value) return
    file_error.value = error instanceof Error && error.message ? error.message : '工作区文件读取失败'
    file_entries.value = []
  } finally {
    if (seq === file_seq.value) file_loading.value = false
  }
}

function file_parent_label(): string {
  if (!file_path.value) return '工作区根目录'
  const parts = file_path.value.split('/').filter(Boolean)
  return parts[parts.length - 1] || '工作区根目录'
}

function enter_dir(entry: WorkspaceFileEntry): void {
  if (!entry.is_dir) return
  void load_files(entry.path)
}

function go_back(): void {
  if (file_parent.value == null) return
  void load_files(file_parent.value)
}

function attach_file(entry: WorkspaceFileEntry): void {
  const base = props.workspace_path.replace(/\\/g, '/').replace(/\/+$/, '')
  const path = base ? `${base}/${entry.path.replace(/^\/+/, '')}` : entry.path
  emit('attach', { type: 'file', path, name: entry.name })
  close()
}

function size_text(size: number | null | undefined): string {
  if (size == null || !Number.isFinite(size)) return ''
  if (size >= 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`
  if (size >= 1024) return `${Math.round(size / 1024)} KB`
  return `${size} B`
}

/* ------------------------------ 产物子菜单 ------------------------------ */

const outputs = ref<{ id: number; file_name: string; file_type: string | null; file_path: string }[]>([])
const outputs_loading = ref(false)
const outputs_error = ref('')
const outputs_loaded = ref(false)

async function load_outputs(): Promise<void> {
  if (outputs_loaded.value || outputs_loading.value) return
  outputs_loading.value = true
  outputs_error.value = ''
  try {
    const data = await listOutputs({ size: 20 })
    outputs.value = (data.records ?? []).map((item) => ({
      id: item.id,
      file_name: item.file_name,
      file_type: item.file_type,
      file_path: item.file_path
    }))
    outputs_loaded.value = true
  } catch (error) {
    outputs_error.value = error instanceof Error && error.message ? error.message : '产物读取失败'
  } finally {
    outputs_loading.value = false
  }
}

function attach_output(item: (typeof outputs.value)[number]): void {
  emit('attach', { type: 'output', id: item.id, path: item.file_path, name: item.file_name })
  close()
}

/* ------------------------------ 技能子菜单 ------------------------------ */

const skills = ref<{ id: number; name: string; skill_code: string; phase?: string }[]>([])
const skills_loading = ref(false)
const skills_error = ref('')
const skills_loaded = ref(false)

async function load_skills(): Promise<void> {
  if (skills_loaded.value || skills_loading.value) return
  skills_loading.value = true
  skills_error.value = ''
  try {
    const data = await listSkills()
    skills.value = (data ?? []).map((item) => ({
      id: item.id,
      name: item.name,
      skill_code: item.skill_code,
      phase: item.phase
    }))
    skills_loaded.value = true
  } catch (error) {
    skills_error.value = error instanceof Error && error.message ? error.message : '技能读取失败'
  } finally {
    skills_loading.value = false
  }
}

function attach_skill(item: (typeof skills.value)[number]): void {
  emit('attach', { type: 'skill', id: item.id, name: item.name })
  close()
}

/* ------------------------------ 命令子菜单 ------------------------------ */

const commands: { key: PlusCommand; label: string; meta: string; icon: readonly string[] }[] = [
  { key: 'sidechat', label: 'Side Chat', meta: '独立侧边会话', icon: to_list(ICON.bolt) },
  { key: 'spec', label: 'Spec', meta: '需求 / 设计 / 任务', icon: ICON.scroll },
  { key: 'plan', label: 'Plan', meta: '只读调研 + 计划 + 提问', icon: ICON.list },
  { key: 'goal', label: 'Goal', meta: '直接执行到完成（默认）', icon: ICON.target },
  { key: 'browser', label: 'Browser', meta: '打开右侧浏览器', icon: ICON.globe }
]

function run_command(command: PlusCommand): void {
  emit('command', command)
  close()
}

/* ------------------------------ 生命周期 ------------------------------ */

watch(
  () => props.open,
  (open) => {
    if (open) {
      panel.value = 'root'
      return
    }
    panel.value = 'root'
  }
)

watch(
  () => props.task_id,
  () => {
    file_loaded.value = false
    file_path.value = ''
    file_parent.value = null
    file_entries.value = []
    file_error.value = ''
  }
)

function on_window_click(event: MouseEvent): void {
  if (!props.open) return
  const target = event.target as HTMLElement | null
  if (root.value?.contains(target)) return
  if (target?.closest('[data-composer-plus-trigger]')) return
  // 点击菜单外的输入框/发送键也关闭，避免菜单悬空
  close()
}

function on_window_keydown(event: KeyboardEvent): void {
  if (!props.open) return
  if (event.key !== 'Escape') return
  event.preventDefault()
  if (panel.value !== 'root') {
    panel.value = 'root'
    return
  }
  close()
}

onMounted(() => {
  window.addEventListener('click', on_window_click)
  window.addEventListener('keydown', on_window_keydown)
})

onBeforeUnmount(() => {
  window.removeEventListener('click', on_window_click)
  window.removeEventListener('keydown', on_window_keydown)
})
</script>

<template>
  <Teleport to="body">
    <div
      v-if="open"
      ref="root"
      class="pmenu"
      :style="{ left: `${anchor_left}px`, bottom: `${anchor_bottom}px` }"
      role="menu"
      aria-label="添加内容"
    >
      <div class="pmenu__root">
        <template v-for="item in root_items" :key="item.key">
          <div v-if="item.key === 'sep-1'" class="pmenu__sep" role="separator" />
          <button
            v-else
            type="button"
            class="pmenu__row"
            :class="{ 'is-active': item.panel && panel === item.panel, 'is-disabled': item.disabled }"
            role="menuitem"
            :aria-disabled="item.disabled ? 'true' : undefined"
            :title="item.hint || undefined"
            @mouseenter="item.panel && !item.disabled && open_panel(item.panel)"
            @click="on_root_click(item)"
          >
            <span class="pmenu__icon" aria-hidden="true">
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                <path v-for="d in item.icon" :key="d" :d="d" />
              </svg>
            </span>
            <span class="pmenu__label">{{ item.label }}</span>
            <span v-if="item.hint" class="pmenu__hint">{{ item.hint }}</span>
            <svg v-if="item.panel" class="pmenu__chev" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
              <path :d="ICON.chevron" />
            </svg>
          </button>
        </template>
      </div>

      <!-- 子菜单：文件 -->
      <div v-if="panel === 'files'" class="pmenu__sub" role="menu" aria-label="Verbot 的文件">
        <div class="pmenu__subhead">
          <button
            v-if="file_parent !== null"
            type="button"
            class="pmenu__back"
            aria-label="返回上一级"
            @click="go_back"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
              <path :d="ICON.arrow_left" />
            </svg>
          </button>
          <span class="pmenu__subtitle" :title="file_path || '工作区根目录'">
            {{ file_parent_label() }}
          </span>
          <span class="pmenu__submeta">{{ file_entries.length }} 项</span>
        </div>

        <p v-if="file_loading" class="pmenu__note">读取中…</p>
        <p v-else-if="file_error" class="pmenu__note is-error">{{ file_error }}</p>
        <p v-else-if="!file_entries.length" class="pmenu__note">该目录下没有文件</p>
        <template v-else>
          <button
            v-for="entry in file_entries"
            :key="entry.path"
            type="button"
            class="pmenu__row"
            role="menuitem"
            :title="entry.path"
            @click="entry.is_dir ? enter_dir(entry) : attach_file(entry)"
          >
            <span class="pmenu__icon" aria-hidden="true">
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                <path :d="entry.is_dir ? ICON.folder : to_list(ICON.file)[0]" />
                <path v-if="!entry.is_dir" :d="to_list(ICON.file)[1]" />
              </svg>
            </span>
            <span class="pmenu__label">{{ entry.name }}</span>
            <span v-if="entry.is_dir" class="pmenu__chev" aria-hidden="true">›</span>
            <span v-else class="pmenu__meta">{{ file_extension(entry.name) || size_text(entry.size_bytes) }}</span>
          </button>
        </template>
      </div>

      <!-- 子菜单：产物 -->
      <div v-else-if="panel === 'outputs'" class="pmenu__sub" role="menu" aria-label="我的产物">
        <div class="pmenu__subhead">
          <span class="pmenu__subtitle">我的产物</span>
          <span class="pmenu__submeta">{{ outputs.length }} 项</span>
        </div>
        <p v-if="outputs_loading" class="pmenu__note">读取中…</p>
        <p v-else-if="outputs_error" class="pmenu__note is-error">{{ outputs_error }}</p>
        <p v-else-if="!outputs.length" class="pmenu__note">还没有产物</p>
        <button
          v-for="item in outputs"
          :key="item.id"
          type="button"
          class="pmenu__row"
          role="menuitem"
          :title="item.file_name"
          @click="attach_output(item)"
        >
          <span class="pmenu__icon" aria-hidden="true">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <path v-for="d in ICON.package" :key="d" :d="d" />
            </svg>
          </span>
          <span class="pmenu__label">{{ item.file_name }}</span>
          <span class="pmenu__meta">{{ item.file_type || 'file' }}</span>
        </button>
      </div>

      <!-- 子菜单：技能 -->
      <div v-else-if="panel === 'skills'" class="pmenu__sub" role="menu" aria-label="技能">
        <div class="pmenu__subhead">
          <span class="pmenu__subtitle">技能</span>
          <span class="pmenu__submeta">{{ skills.length }} 项</span>
        </div>
        <p v-if="skills_loading" class="pmenu__note">读取中…</p>
        <p v-else-if="skills_error" class="pmenu__note is-error">{{ skills_error }}</p>
        <p v-else-if="!skills.length" class="pmenu__note">还没有可用技能</p>
        <button
          v-for="item in skills"
          :key="item.id"
          type="button"
          class="pmenu__row"
          role="menuitem"
          :title="item.skill_code"
          @click="attach_skill(item)"
        >
          <span class="pmenu__icon" aria-hidden="true">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <path v-for="d in ICON.book" :key="d" :d="d" />
            </svg>
          </span>
          <span class="pmenu__label">{{ item.name }}</span>
          <span class="pmenu__meta">{{ item.skill_code }}</span>
        </button>
      </div>

      <!-- 子菜单：命令 -->
      <div v-else-if="panel === 'commands'" class="pmenu__sub" role="menu" aria-label="命令">
        <button
          v-for="item in commands"
          :key="item.key"
          type="button"
          class="pmenu__row"
          role="menuitem"
          @click="run_command(item.key)"
        >
          <span class="pmenu__icon" aria-hidden="true">
            <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
              <path v-for="d in item.icon" :key="d" :d="d" />
            </svg>
          </span>
          <span class="pmenu__label">{{ item.label }}</span>
          <span class="pmenu__meta">{{ item.meta }}</span>
        </button>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.pmenu {
  position: fixed;
  z-index: 3000;
  display: flex;
  align-items: flex-end;
  gap: 4px;
  max-width: calc(100vw - 16px);
}

.pmenu__root,
.pmenu__sub {
  display: flex;
  flex-direction: column;
  padding: 5px;
  min-width: 208px;
  max-height: min(520px, 70vh);
  overflow: auto;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 13px;
  background: var(--surface-2, #262626);
  box-shadow: var(--shadow-lg, 0 18px 50px rgba(0, 0, 0, 0.45));
}

.pmenu__sub {
  min-width: 224px;
}

.pmenu__root {
  min-width: 216px;
}

.pmenu__row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 34px;
  padding: 0 8px;
  border: none;
  border-radius: 8px;
  background: transparent;
  color: var(--text, #ececec);
  font: inherit;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
  transition: background 120ms ease;
}

.pmenu__row:hover,
.pmenu__row.is-active {
  background: var(--surface-hover, rgba(255, 255, 255, 0.07));
}

.pmenu__row.is-disabled {
  color: var(--text-3, #7a7a7a);
  cursor: not-allowed;
}

.pmenu__row.is-disabled:hover {
  background: transparent;
}

.pmenu__icon {
  display: inline-flex;
  flex: none;
  color: var(--text-2, #b4b4b4);
}

.pmenu__row:hover .pmenu__icon,
.pmenu__row.is-active .pmenu__icon {
  color: var(--text, #ececec);
}

.pmenu__label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pmenu__hint {
  margin-left: auto;
  font-size: 11px;
  color: var(--text-3, #7a7a7a);
}

.pmenu__meta {
  margin-left: auto;
  max-width: 42%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  color: var(--text-3, #7a7a7a);
}

.pmenu__chev {
  flex: none;
  margin-left: auto;
  color: var(--text-3, #7a7a7a);
  font-size: 15px;
  line-height: 1;
}

.pmenu__sep {
  height: 1px;
  margin: 5px 6px;
  background: var(--border, rgba(255, 255, 255, 0.1));
}

.pmenu__subhead {
  display: flex;
  align-items: center;
  gap: 7px;
  min-height: 30px;
  padding: 0 6px;
  margin-bottom: 2px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.pmenu__subtitle {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
  font-weight: 600;
  color: var(--text-2, #b4b4b4);
}

.pmenu__submeta {
  margin-left: auto;
  flex: none;
  font-size: 10px;
  color: var(--text-3, #7a7a7a);
}

.pmenu__back {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 22px;
  height: 22px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.pmenu__back:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.07));
  color: var(--text, #ececec);
}

.pmenu__note {
  margin: 0;
  padding: 8px;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3, #7a7a7a);
}

.pmenu__note.is-error {
  color: var(--st-error, #ff5a47);
}

/* 触屏：菜单行与返回键补到 44px 热区 */
@media (max-width: 767px), (pointer: coarse) {
  .pmenu__row {
    min-height: 44px;
  }
  .pmenu__back {
    width: 44px;
    height: 44px;
  }
}

@media (max-width: 640px) {
  .pmenu {
    align-items: stretch;
    flex-direction: column-reverse;
  }
  .pmenu__root,
  .pmenu__sub {
    min-width: 0;
    width: min(76vw, 280px);
  }
}
</style>
