<script setup lang="ts">
/**
 * 工作区文件浏览器（右栏「文件」标签）。
 *
 * - 数据源：GET /api/v1/files/workspace/list（后端按 tasks.user_id 校验归属）；
 * - 目录在前、名称升序；点击文件 emit open-file(path)，由外层开新标签渲染；
 * - 不造文件、不隐藏真实条目；单层超限时显示截断提示。
 */
import { computed, onMounted, ref, watch } from 'vue'
import {
  listWorkspaceFiles,
  type WorkspaceFileEntry
} from '@/api/workspaceFile'

const props = defineProps<{
  task_id: number
}>()

const emit = defineEmits<{
  'open-file': [path: string]
  'open-workspace': []
}>()

const path = ref('')
const entries = ref<WorkspaceFileEntry[]>([])
const loading = ref(false)
const error = ref('')
const truncated = ref(false)
let load_seq = 0

const breadcrumbs = computed(() => {
  const parts = path.value.split('/').filter(Boolean)
  const items = [{ label: '工作区', path: '' }]
  let acc = ''
  for (const part of parts) {
    acc = acc ? `${acc}/${part}` : part
    items.push({ label: part, path: acc })
  }
  return items
})

async function load(target = path.value): Promise<void> {
  const seq = ++load_seq
  loading.value = true
  error.value = ''
  try {
    const data = await listWorkspaceFiles(props.task_id, target)
    if (seq !== load_seq) return
    path.value = data.path
    entries.value = data.entries ?? []
    truncated.value = data.truncated === true
  } catch (e) {
    if (seq !== load_seq) return
    entries.value = []
    error.value = e instanceof Error ? e.message : '读取目录失败'
  } finally {
    if (seq === load_seq) loading.value = false
  }
}

function enter(entry: WorkspaceFileEntry): void {
  if (entry.is_dir) {
    void load(entry.path)
    return
  }
  emit('open-file', entry.path)
}

function go_up(): void {
  if (!path.value) return
  const index = path.value.lastIndexOf('/')
  void load(index < 0 ? '' : path.value.slice(0, index))
}

function fmt_size(bytes: number | null | undefined): string {
  const value = Number(bytes ?? 0)
  if (value <= 0) return ''
  if (value >= 1024 * 1024) return `${(value / 1024 / 1024).toFixed(1)} MB`
  if (value >= 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${value} B`
}

function icon_of(entry: WorkspaceFileEntry): string {
  if (entry.is_dir) return 'dir'
  const ext = entry.name.split('.').pop()?.toLowerCase() ?? ''
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'ico'].includes(ext)) return 'image'
  if (['html', 'htm'].includes(ext)) return 'html'
  if (['md', 'txt', 'log'].includes(ext)) return 'text'
  if (['js', 'ts', 'vue', 'py', 'java', 'go', 'rs', 'css', 'json', 'yaml', 'yml'].includes(ext)) {
    return 'code'
  }
  if (['docx', 'xlsx', 'pdf'].includes(ext)) return 'doc'
  return 'file'
}

onMounted(() => {
  void load('')
})

watch(
  () => props.task_id,
  () => {
    path.value = ''
    void load('')
  }
)
</script>

<template>
  <div class="fb">
    <div class="fb__bar">
      <button type="button" class="fb__icon-btn" title="上一级" :disabled="!path" @click="go_up">
        ↑
      </button>
      <div class="fb__crumbs" role="navigation" aria-label="工作区路径">
        <template v-for="(crumb, index) in breadcrumbs" :key="crumb.path">
          <span v-if="index > 0" class="fb__sep">/</span>
          <button
            type="button"
            class="fb__crumb"
            :class="{ 'is-current': index === breadcrumbs.length - 1 }"
            @click="load(crumb.path)"
          >{{ crumb.label }}</button>
        </template>
      </div>
      <button type="button" class="fb__icon-btn" title="刷新" :disabled="loading" @click="load()">
        ⟳
      </button>
      <button type="button" class="fb__icon-btn" title="在资源管理器打开" @click="emit('open-workspace')">
        ▣
      </button>
    </div>

    <div class="fb__body">
      <div v-if="loading" class="fb__hint">加载中…</div>
      <div v-else-if="error" class="fb__error">
        <span>{{ error }}</span>
        <button type="button" @click="load()">重试</button>
      </div>
      <div v-else-if="!entries.length" class="fb__hint">空目录</div>
      <ul v-else class="fb__list">
        <li v-for="entry in entries" :key="entry.path">
          <button type="button" class="fb__row" :class="{ 'is-dir': entry.is_dir }" @click="enter(entry)">
            <span class="fb__icon" :data-kind="icon_of(entry)" aria-hidden="true">
              <template v-if="entry.is_dir">▸</template>
              <template v-else-if="icon_of(entry) === 'image'">▧</template>
              <template v-else-if="icon_of(entry) === 'html'">◇</template>
              <template v-else-if="icon_of(entry) === 'code'">⌘</template>
              <template v-else>▤</template>
            </span>
            <span class="fb__name" :title="entry.name">{{ entry.name }}</span>
            <span v-if="entry.size_bytes" class="fb__size">{{ fmt_size(entry.size_bytes) }}</span>
          </button>
        </li>
      </ul>
      <p v-if="truncated" class="fb__hint">目录条目过多，仅显示前 1000 项。</p>
    </div>
  </div>
</template>

<style scoped>
.fb {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.fb__bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 8px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.fb__icon-btn {
  flex: none;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--text-3, #9b9b9b);
  font-size: 13px;
  cursor: pointer;
}

.fb__icon-btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.fb__icon-btn:disabled {
  opacity: 0.4;
  cursor: default;
}

.fb__crumbs {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 2px;
  overflow-x: auto;
  white-space: nowrap;
  scrollbar-width: none;
}

.fb__crumbs::-webkit-scrollbar {
  display: none;
}

.fb__crumb {
  flex: none;
  padding: 2px 5px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.fb__crumb:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.fb__crumb.is-current {
  color: var(--text, #ececec);
  font-weight: 500;
}

.fb__sep {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.fb__body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 4px;
}

.fb__list {
  list-style: none;
  margin: 0;
  padding: 0;
}

.fb__row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-height: 32px;
  padding: 4px 8px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  text-align: left;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.fb__row:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.fb__icon {
  flex: none;
  width: 18px;
  text-align: center;
  color: var(--text-3, #9b9b9b);
}

.fb__icon[data-kind='dir'] {
  color: var(--accent, #4f7cff);
}

.fb__icon[data-kind='html'] {
  color: #e3a72f;
}

.fb__icon[data-kind='image'] {
  color: #22b8a6;
}

.fb__icon[data-kind='code'] {
  color: #7a5af8;
}

.fb__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.fb__row.is-dir .fb__name {
  color: var(--text, #ececec);
}

.fb__size {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.fb__hint {
  margin: 0;
  padding: 14px 10px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}

.fb__error {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 16px 10px;
  font-size: 12px;
  color: var(--st-error, #ff5a47);
}

.fb__error button {
  height: 26px;
  padding: 0 10px;
  border: 1px solid currentColor;
  border-radius: 999px;
  background: transparent;
  color: inherit;
  font: inherit;
  cursor: pointer;
}
</style>
