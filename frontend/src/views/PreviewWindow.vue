<script setup lang="ts">
/**
 * 独立预览页（浏览器 window.open / Tauri 独立窗口共用）。
 *
 * 查询参数：
 *   - type=file&task_id=&path=            工作区文件（HTML 自动渲染）
 *   - type=output&output_id=&file_name=&file_type=  产出文件
 *   - url=<http(s)://...>                 网页
 */
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import WorkspaceFileView from '@/components/workbench/WorkspaceFileView.vue'
import OutputFileView from '@/components/workbench/OutputFileView.vue'
import {
  downloadWorkspaceFile,
  file_basename
} from '@/api/workspaceFile'
import {
  download_blob,
  download_error_message,
  save_blob,
  type OutputItem
} from '@/api/resource'
import { ElMessage } from '@/ui/message'
import { sanitize_preview_url } from '@/utils/previewUrl'

const route = useRoute()

const type = computed(() => String(route.query.type ?? ''))
const task_id = computed(() => {
  const raw = Number(route.query.task_id)
  return Number.isFinite(raw) && raw > 0 ? raw : null
})
const path = computed(() => String(route.query.path ?? ''))
// 安全加固 12.3：仅允许 http/https；非法/危险协议返回空串（不渲染 iframe）
const url = computed(() => sanitize_preview_url(route.query.url))

const output = computed<OutputItem | null>(() => {
  if (type.value !== 'output') return null
  const id = Number(route.query.output_id)
  if (!Number.isFinite(id) || id <= 0) return null
  return {
    id,
    agent_id: null,
    task_id: null,
    file_name: String(route.query.file_name ?? `产出 #${id}`),
    file_type: String(route.query.file_type ?? ''),
    file_path: '',
    is_deleted: false,
    created_at: ''
  }
})

const title = computed(() => {
  if (type.value === 'file') return file_basename(path.value) || '文件预览'
  if (type.value === 'output') return output.value?.file_name || '产出预览'
  return url.value || '预览'
})

const fullscreen = ref(false)

function toggle_fullscreen(): void {
  const doc = document.documentElement
  if (!document.fullscreenElement) {
    void doc.requestFullscreen?.().then(() => {
      fullscreen.value = true
    }).catch(() => {
      fullscreen.value = false
    })
  } else {
    void document.exitFullscreen?.().then(() => {
      fullscreen.value = false
    })
  }
}

function close_window(): void {
  window.close()
}

async function on_download_file(target_path: string): Promise<void> {
  if (task_id.value == null) return
  try {
    const blob = await downloadWorkspaceFile(task_id.value, target_path, true)
    save_blob(blob, file_basename(target_path))
  } catch (e) {
    ElMessage.error(download_error_message(e))
  }
}

async function on_download_output(item: OutputItem): Promise<void> {
  try {
    const blob = await download_blob(item)
    save_blob(blob, item.file_name)
  } catch (e) {
    ElMessage.error(download_error_message(e))
  }
}
</script>

<template>
  <div class="pv">
    <header class="pv__head">
      <span class="pv__title" :title="title">{{ title }}</span>
      <button type="button" class="pv__btn" @click="toggle_fullscreen">
        {{ fullscreen ? '退出全屏' : '全屏' }}
      </button>
      <button type="button" class="pv__btn" @click="close_window">关闭窗口</button>
    </header>

    <div class="pv__body">
      <WorkspaceFileView
        v-if="type === 'file' && task_id != null && path"
        :task_id="task_id"
        :path="path"
        @download="on_download_file"
      />
      <OutputFileView
        v-else-if="type === 'output' && output"
        :output="output"
        @download="on_download_output"
      />
      <iframe
        v-else-if="url"
        class="pv__frame"
        :src="url"
        title="网页预览"
        sandbox="allow-scripts allow-forms allow-popups"
        referrerpolicy="no-referrer"
      />
      <div v-else class="pv__empty">预览参数缺失或不受支持。</div>
    </div>
  </div>
</template>

<style scoped>
.pv {
  position: fixed;
  inset: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg, #212121);
}

.pv__head {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  height: 44px;
  padding: 0 12px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.pv__title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.pv__btn {
  flex: none;
  height: 26px;
  padding: 0 10px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: 999px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.pv__btn:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.pv__body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.pv__frame {
  flex: 1;
  width: 100%;
  min-height: 0;
  border: 0;
  background: #fff;
}

.pv__empty {
  margin: auto;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
</style>
