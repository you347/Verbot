<script setup lang="ts">
/**
 * 本文件用途：创建 / 编辑分组（项目）弹窗（LA-13，§18）。
 * 依据契约：POST /api/v1/projects（name + workspace_path + folders）、
 *           PATCH /api/v1/projects/{id}（name / folders + apply_to）。
 * 规则：
 *   - 新建：名称 + 多文件夹列表（首个为主文件夹，可改选主文件夹、追加/移除）；
 *   - 编辑：名称 + 文件夹集合；仅改名不弹迁移策略，文件夹变化时必须二选一
 *     （new_sessions_only 默认 / active_sessions）；
 *   - 恰好一个主文件夹（镜像 workspace_path），集合非空、不重复、≤8；
 *   - 系统「未归档」不可编辑（入口层隐藏，提交层由后端拒绝）。
 */
import { computed, ref, watch } from 'vue'
import { ElMessage } from '@/ui/message'
import { useProjectStore } from '@/stores/project'
import type {
  ProjectFolder,
  ProjectFoldersApplyTo,
  ProjectItem,
  ProjectUpdateRequest
} from '@/api/projects'
import WorkspacePicker from '@/components/WorkspacePicker.vue'
import { is_desktop } from '@/api/desktop'
import { pick_directory_native } from '@/api/folderPicker'
import { resolveWorkspace } from '@/api/workspace'
import AppIcon from './AppIcon.vue'

const props = defineProps<{
  modelValue: boolean
  /** 传入时为编辑模式；null/缺省为新建模式 */
  project?: ProjectItem | null
}>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  saved: [project: ProjectItem]
}>()

const project_store = useProjectStore()

const MAX_FOLDERS = 8

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value)
})

const editing = computed(() => props.project != null)
const title = computed(() => (editing.value ? '编辑分组' : '创建本地项目'))

const name = ref('')
const original_name = ref('')
const folders = ref<ProjectFolder[]>([])
const original_folders = ref<ProjectFolder[]>([])
const apply_to = ref<ProjectFoldersApplyTo>('new_sessions_only')
const saving = ref(false)
/** 打开目录树的初始路径 */
const picker_initial = ref('')
const picker_open = ref(false)

const primary_folder = computed(() => folders.value.find((f) => f.primary) ?? null)

function normalize_folders(project: ProjectItem | null | undefined): ProjectFolder[] {
  if (!project) return []
  if (Array.isArray(project.folders) && project.folders.length) {
    return project.folders.map((f) => ({ path: f.path, primary: Boolean(f.primary) }))
  }
  if (project.workspace_path) {
    return [{ path: project.workspace_path, primary: true }]
  }
  return []
}

function signature(list: ProjectFolder[]): string {
  const primary = list.find((f) => f.primary)?.path ?? ''
  const paths = list
    .map((f) => f.path)
    .slice()
    .sort()
  return `${primary}|${paths.join('|')}`
}

const folders_changed = computed(
  () => signature(folders.value) !== signature(original_folders.value)
)
const name_changed = computed(() => name.value.trim() !== original_name.value.trim())
const dirty = computed(() =>
  editing.value ? name_changed.value || folders_changed.value : true
)

const can_submit = computed(
  () =>
    !saving.value &&
    name.value.trim().length > 0 &&
    folders.value.length > 0 &&
    folders.value.length <= MAX_FOLDERS &&
    primary_folder.value != null &&
    dirty.value
)

watch(
  () => [props.modelValue, props.project] as const,
  ([open]) => {
    if (!open) return
    const project = props.project
    if (project) {
      const initial = normalize_folders(project)
      name.value = project.name
      original_name.value = project.name
      folders.value = initial
      original_folders.value = initial.map((f) => ({ ...f }))
    } else {
      name.value = ''
      original_name.value = ''
      folders.value = []
      original_folders.value = []
    }
    apply_to.value = 'new_sessions_only'
    picker_open.value = false
    picker_initial.value = ''
  },
  { immediate: true }
)

function folder_basename(path: string): string {
  const parts = path.replace(/\\/g, '/').split('/').filter(Boolean)
  return parts[parts.length - 1] ?? ''
}

/** 选择文件夹：追加到集合；首个自动成为主文件夹（新建时名称空则取文件夹名） */
function on_folder_selected(path: string): void {
  picker_open.value = false
  const normalized = path.trim()
  if (!normalized) return
  if (folders.value.some((f) => f.path === normalized)) {
    ElMessage.warning('该文件夹已经在项目里了')
    return
  }
  if (folders.value.length >= MAX_FOLDERS) {
    ElMessage.warning(`最多关联 ${MAX_FOLDERS} 个文件夹`)
    return
  }
  const is_first = folders.value.length === 0
  folders.value = [...folders.value, { path: normalized, primary: is_first }]
  if (!editing.value && !name.value.trim() && is_first) {
    name.value = folder_basename(normalized)
  }
}

async function open_picker(): Promise<void> {
  if (folders.value.length >= MAX_FOLDERS) {
    ElMessage.warning(`最多关联 ${MAX_FOLDERS} 个文件夹`)
    return
  }
  // 桌面端：打开系统资源管理器（原生文件夹选择器），与工作区选择保持一致；
  // 浏览器端拿不到宿主绝对路径，才回退服务端目录树。
  if (is_desktop()) {
    const native = await pick_directory_native('选择文件夹')
    if (!native.ok) {
      ElMessage.error('系统文件夹选择器不可用，请重启桌面端后重试')
      return
    }
    if (!native.path) return
    let path = native.path
    try {
      const resolved = await resolveWorkspace(path)
      if (resolved?.normalized_path) path = resolved.normalized_path
    } catch (error) {
      ElMessage.error(error instanceof Error ? error.message : '文件夹路径校验失败')
      return
    }
    on_folder_selected(path)
    return
  }
  picker_initial.value = primary_folder.value?.path ?? ''
  picker_open.value = true
}

function set_primary(index: number): void {
  folders.value = folders.value.map((folder, idx) => ({
    ...folder,
    primary: idx === index
  }))
}

function remove_folder(index: number): void {
  const next = folders.value.filter((_, idx) => idx !== index)
  if (next.length && !next.some((f) => f.primary)) {
    next[0] = { ...next[0], primary: true }
  }
  folders.value = next
}

async function submit(): Promise<void> {
  if (!can_submit.value) return
  const trimmed_name = name.value.trim()
  const primary = primary_folder.value
  if (!primary) return
  saving.value = true
  try {
    if (editing.value && props.project) {
      const payload: ProjectUpdateRequest = {}
      if (name_changed.value) payload.name = trimmed_name
      if (folders_changed.value) {
        payload.folders = folders.value.map((f) => ({ path: f.path, primary: f.primary }))
        payload.apply_to = apply_to.value
      }
      const updated = await project_store.update(props.project.id, payload)
      ElMessage.success(
        folders_changed.value
          ? apply_to.value === 'active_sessions'
            ? '分组已更新，进行中的会话已同步迁移'
            : '分组已更新，仅对新建会话生效'
          : '分组已更新'
      )
      visible.value = false
      emit('saved', updated)
      return
    }
    const project = await project_store.create({
      name: trimmed_name,
      workspace_path: primary.path,
      folders: folders.value.map((f) => ({ path: f.path, primary: f.primary }))
    })
    ElMessage.success(`项目「${project.name}」已创建`)
    visible.value = false
    emit('saved', project)
  } catch (error) {
    ElMessage.error(
      error instanceof Error
        ? error.message
        : editing.value
          ? '保存分组失败'
          : '创建项目失败'
    )
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="title"
    width="560px"
    append-to-body
    :close-on-click-modal="!saving"
  >
    <div class="pf-form">
      <label class="pf-form__label" for="project-form-name">名称</label>
      <el-input
        id="project-form-name"
        v-model="name"
        maxlength="100"
        placeholder="输入项目名称"
        clearable
      >
        <template #prefix>
          <AppIcon name="folder" :size="16" />
        </template>
      </el-input>

      <div class="pf-form__head-row">
        <label class="pf-form__label">文件夹（{{ folders.length }}/{{ MAX_FOLDERS }}）</label>
        <button
          type="button"
          class="pf-form__add"
          :disabled="folders.length >= MAX_FOLDERS || saving"
          @click="open_picker"
        >
          <AppIcon name="folder" :size="14" />
          添加文件夹
        </button>
      </div>

      <div class="pf-form__folder">
        <div v-if="!folders.length" class="pf-form__empty">
          <button type="button" class="pf-form__folder-btn" @click="open_picker">
            <AppIcon name="folder" :size="28" />
            <b>添加本地文件夹</b>
            <span>首个文件夹将作为主文件夹，产物默认落在这里</span>
          </button>
        </div>

        <ul v-else class="pf-form__list">
          <li v-for="(folder, index) in folders" :key="folder.path" class="pf-form__item">
            <label class="pf-form__primary" :title="folder.primary ? '主文件夹' : '设为主文件夹'">
              <input
                type="radio"
                :name="editing ? 'edit-project-primary-folder' : 'create-project-primary-folder'"
                :checked="folder.primary"
                @change="set_primary(index)"
              />
              <span>{{ folder.primary ? '主' : '从' }}</span>
            </label>
            <div class="pf-form__item-main">
              <span class="pf-form__item-path" :title="folder.path">{{ folder.path }}</span>
              <span class="pf-form__item-tag">
                {{ folder.primary ? '主文件夹 · 产物默认落盘' : '关联文件夹 · 可读写' }}
              </span>
            </div>
            <button
              type="button"
              class="pf-form__remove"
              :disabled="folders.length <= 1 || saving"
              title="移除文件夹（不删除本地文件）"
              @click="remove_folder(index)"
            >
              移除
            </button>
          </li>
        </ul>
        <p class="pf-form__hint">
          主文件夹恰好一个（镜像为项目工作区）；关联文件夹同样可读写，任务相对路径默认落主文件夹。
        </p>
      </div>

      <div v-if="editing && folders_changed" class="pf-form__apply">
        <span class="pf-form__label">变更生效范围</span>
        <el-radio-group v-model="apply_to" :disabled="saving">
          <el-radio label="new_sessions_only">仅新建会话</el-radio>
          <el-radio label="active_sessions">同时迁移进行中的会话</el-radio>
        </el-radio-group>
        <p class="pf-form__hint">
          「进行中会话」指该分组下最新任务状态属于 planning / executing / waiting_input / retrying
          的会话；空闲与已结束会话保持原工作区。
        </p>
      </div>
      <p v-else-if="editing" class="pf-form__hint">
        未修改文件夹集合；仅改名不会迁移任何会话。
      </p>
    </div>

    <template #footer>
      <el-button :disabled="saving" @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!can_submit" @click="submit">
        {{ editing ? '保存' : '创建项目' }}
      </el-button>
    </template>

    <WorkspacePicker
      v-model="picker_open"
      :initial-path="picker_initial"
      @select="on_folder_selected"
    />
  </el-dialog>
</template>

<style scoped>
.pf-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.pf-form__label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-1, #e6e8ee);
}
.pf-form__head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.pf-form__add {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border: 1px solid var(--line, rgba(255, 255, 255, 0.12));
  border-radius: 6px;
  background: transparent;
  color: var(--text-2, #c3c7d1);
  font-size: 12px;
  cursor: pointer;
}
.pf-form__add:hover:not(:disabled) {
  background: var(--bg-hover, rgba(255, 255, 255, 0.05));
}
.pf-form__add:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.pf-form__folder {
  border: 1px solid var(--line, rgba(255, 255, 255, 0.12));
  border-radius: 10px;
  padding: 14px;
  background: var(--bg-2, rgba(255, 255, 255, 0.02));
}
.pf-form__folder-btn {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 14px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.pf-form__folder-btn:hover {
  background: var(--bg-hover, rgba(255, 255, 255, 0.05));
}
.pf-form__folder-btn b {
  font-size: 14px;
  font-weight: 600;
}
.pf-form__folder-btn span {
  font-size: 12px;
  color: var(--text-3, #9aa0ae);
}
.pf-form__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.pf-form__item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--bg-1, rgba(0, 0, 0, 0.2));
}
.pf-form__primary {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 12px;
  color: var(--text-2, #c3c7d1);
  cursor: pointer;
  white-space: nowrap;
}
.pf-form__primary input {
  accent-color: var(--accent, #ececec);
}
.pf-form__item-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.pf-form__item-path {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-2, #c3c7d1);
}
.pf-form__item-tag {
  font-size: 11px;
  color: var(--text-3, #9aa0ae);
}
.pf-form__remove {
  border: 0;
  background: transparent;
  color: var(--danger, #e06c75);
  font-size: 12px;
  cursor: pointer;
  white-space: nowrap;
}
.pf-form__remove:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.pf-form__hint {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-3, #9aa0ae);
}
.pf-form__apply {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding-top: 2px;
}
</style>
