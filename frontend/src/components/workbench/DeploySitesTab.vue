<script setup lang="ts">
/**
 * 部署站点标签：把当前任务工作区发布为只读静态站点。
 *
 * 真实口径：发布只登记 token → 工作区映射，不复制文件；站点始终反映工作区当前内容。
 * 入口文件必须存在（后端校验），失败原因原样展示。
 */
import { onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  createSite,
  deleteSite,
  listSites,
  site_absolute_url,
  type SiteItem
} from '@/api/site'

const props = defineProps<{
  task_id: number
  task_title?: string
}>()

const emit = defineEmits<{
  'open-site': [url: string]
  'external-open': [url: string]
}>()

const sites = ref<SiteItem[]>([])
const loading = ref(false)
const error = ref('')
const name = ref('')
const entry = ref('index.html')
const publishing = ref(false)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    sites.value = await listSites(props.task_id)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '读取站点失败'
  } finally {
    loading.value = false
  }
}

async function publish(): Promise<void> {
  if (publishing.value) return
  publishing.value = true
  try {
    const site = await createSite({
      task_id: props.task_id,
      name: name.value.trim() || undefined,
      entry_path: entry.value.trim() || undefined
    })
    sites.value = [site, ...sites.value]
    ElMessage.success('站点已发布')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '发布失败')
  } finally {
    publishing.value = false
  }
}

async function remove(site: SiteItem): Promise<void> {
  try {
    await ElMessageBox.confirm(
      `删除站点「${site.name}」后链接立即失效（不会删除工作区文件）。`,
      '删除站点',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    await deleteSite(site.id)
    sites.value = sites.value.filter((item) => item.id !== site.id)
    ElMessage.success('已删除')
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '删除失败')
  }
}

function fmt_time(value: string): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('zh-CN', { hour12: false })
}

onMounted(() => {
  name.value = props.task_title || ''
  void load()
})

watch(
  () => props.task_id,
  () => {
    name.value = props.task_title || ''
    void load()
  }
)
</script>

<template>
  <div class="ds">
    <div class="ds__bar">
      <span class="ds__title">部署站点</span>
      <span class="ds__hint">发布当前任务工作区（只读，不复制文件）</span>
      <button type="button" class="ds__btn" :disabled="loading" @click="load">刷新</button>
    </div>

    <div class="ds__form">
      <label class="ds__field">
        <span>名称</span>
        <input v-model="name" type="text" maxlength="100" placeholder="站点名称" />
      </label>
      <label class="ds__field">
        <span>入口</span>
        <input v-model="entry" type="text" maxlength="500" placeholder="index.html" />
      </label>
      <button type="button" class="ds__publish" :disabled="publishing" @click="publish">
        {{ publishing ? '发布中…' : '发布' }}
      </button>
    </div>

    <div class="ds__body">
      <p v-if="error" class="ds__error">{{ error }}</p>
      <p v-else-if="loading" class="ds__empty">加载中…</p>
      <p v-else-if="!sites.length" class="ds__empty">
        这个任务还没有发布站点。确认工作区里有 index.html 后点「发布」。
      </p>
      <ul v-else class="ds__list">
        <li v-for="site in sites" :key="site.id" class="ds__item">
          <div class="ds__meta">
            <b class="ds__name" :title="site.name">{{ site.name }}</b>
            <span class="ds__status" :data-status="site.status">{{ site.status }}</span>
            <span class="ds__time">{{ fmt_time(site.created_at) }}</span>
          </div>
          <div class="ds__url" :title="site.url">{{ site.url }}</div>
          <div class="ds__actions">
            <button type="button" class="ds__btn" @click="emit('open-site', site_absolute_url(site))">预览</button>
            <button type="button" class="ds__btn" @click="emit('external-open', site_absolute_url(site))">外部打开</button>
            <button type="button" class="ds__btn ds__btn--danger" @click="remove(site)">删除</button>
          </div>
        </li>
      </ul>
    </div>
  </div>
</template>

<style scoped>
.ds {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.ds__bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.ds__title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.ds__hint {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.ds__btn {
  flex: none;
  height: 24px;
  padding: 0 9px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: 999px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.ds__btn:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.ds__btn--danger:hover {
  color: var(--st-error, #ff5a47);
  border-color: currentColor;
}

.ds__form {
  flex: none;
  display: flex;
  align-items: flex-end;
  gap: 6px;
  padding: 8px 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.ds__field {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.ds__field input {
  height: 26px;
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 6px;
  background: var(--surface-2, #2b2b2b);
  font-family: inherit;
  font-size: 12px;
  color: var(--text, #ececec);
  outline: none;
}

.ds__field input:focus {
  border-color: var(--accent, #4f7cff);
}

.ds__publish {
  flex: none;
  height: 28px;
  padding: 0 12px;
  border: 0;
  border-radius: 6px;
  background: var(--accent, #4f7cff);
  font-family: inherit;
  font-size: 12px;
  color: #fff;
  cursor: pointer;
}

.ds__publish:disabled {
  opacity: 0.5;
  cursor: default;
}

.ds__body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 6px;
}

.ds__empty {
  margin: 0;
  padding: 20px 12px;
  font-size: 12px;
  line-height: 1.7;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}

.ds__error {
  margin: 0;
  padding: 14px 12px;
  font-size: 12px;
  color: var(--st-error, #ff5a47);
  text-align: center;
}

.ds__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.ds__item {
  padding: 8px 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 8px;
  background: var(--surface-2, #2b2b2b);
}

.ds__meta {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}

.ds__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  color: var(--text, #ececec);
}

.ds__status {
  flex: none;
  padding: 0 6px;
  border-radius: 4px;
  background: var(--st-running-tint, rgba(47, 208, 138, 0.15));
  font-size: 10px;
  line-height: 17px;
  color: var(--st-running, #2fd08a);
}

.ds__time {
  flex: none;
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.ds__url {
  margin-top: 4px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-family: var(--font-mono, Consolas, monospace);
  font-size: 10px;
  color: var(--text-3, #9b9b9b);
}

.ds__actions {
  display: flex;
  gap: 6px;
  margin-top: 6px;
}
</style>
