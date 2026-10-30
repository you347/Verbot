<script setup lang="ts">
/**
 * 产出预览弹窗：根据文件类型决定展示方式。
 * 当前后端未提供文件内容接口，因此：
 *   - 文本类（txt/md/json）尝试通过 file_path fetch（开发环境可能直接可访问）
 *   - 图片类用 img 标签
 *   - PDF 用 <iframe>
 *   - 其他提示下载
 */
import { ref, watch } from 'vue'
import { getOutputContent, type OutputItem } from '@/api/resource'

interface Props {
  visible: boolean
  output: OutputItem | null
}

const props = defineProps<Props>()
const emit = defineEmits<{ close: []; download: [OutputItem] }>()

const content = ref('')
const content_loading = ref(false)
const content_error = ref('')

function is_text(type: string | null | undefined): boolean {
  const t = (type || '').toLowerCase()
  return ['txt', 'md', 'json', 'csv', 'log'].includes(t)
}

function is_image(type: string | null | undefined): boolean {
  const t = (type || '').toLowerCase()
  return ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(t)
}

function is_pdf(type: string | null | undefined): boolean {
  return (type || '').toLowerCase() === 'pdf'
}

async function load_text(output_id: number): Promise<void> {
  content_loading.value = true
  content_error.value = ''
  content.value = ''
  try {
    const data = await getOutputContent(output_id)
    content.value = data.content
    if (data.truncated) {
      content_error.value = `文件 ${Math.round(data.size_bytes / 1024)} KB，仅显示前 512 KB`
    }
  } catch (e) {
    // 二进制类型后端会拒（40001），此时引导用户下载
    content_error.value = e instanceof Error && e.message ? e.message : '该文件不支持文本预览'
  } finally {
    content_loading.value = false
  }
}

watch(
  () => props.visible,
  (v) => {
    if (v && props.output && is_text(props.output.file_type)) {
      void load_text(props.output.id)
    }
  }
)

function on_close(): void {
  emit('close')
}
</script>

<template>
  <el-dialog
    :model-value="visible"
    :title="output?.file_name || '预览'"
    width="720px"
    :close-on-click-modal="true"
    @update:model-value="(v: boolean) => { if (!v) on_close() }"
  >
    <div class="preview">
      <!-- 文本预览 -->
      <div v-if="output && is_text(output.file_type)" class="preview__text">
        <Skeleton v-if="content_loading" type="table" :rows="6" />
        <EmptyState
          v-else-if="content_error"
          mark="▤"
          :title="content_error"
          :size="'sm'"
        />
        <pre v-else class="preview__pre mono">{{ content }}</pre>
      </div>

      <!-- 图片预览 -->
      <div v-else-if="output && is_image(output.file_type)" class="preview__img">
        <img
          :src="output.file_path"
          :alt="output.file_name"
          @error="content_error = '图片无法通过本地路径加载（浏览器安全限制），请使用下载'"
        />
        <EmptyState
          v-if="content_error"
          mark="▤"
          :title="content_error"
          :size="'sm'"
        />
      </div>

      <!-- PDF 预览 -->
      <div v-else-if="output && is_pdf(output.file_type)" class="preview__pdf">
        <iframe :src="output.file_path" width="100%" height="420" />
      </div>

      <!-- 其他类型 -->
      <EmptyState
        v-else-if="output"
        mark="▤"
        title="暂不支持预览该类型"
        :desc="`类型：${output.file_type || '未知'} — 请使用下载按钮获取文件`"
        :size="'sm'"
      />
    </div>

    <template #footer>
      <el-button @click="on_close">关闭</el-button>
      <el-button v-if="output" type="primary" @click="$emit('download', output)">
        下载
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.preview {
  min-height: 120px;
}
.preview__pre {
  max-height: 420px;
  overflow: auto;
  scrollbar-gutter: stable;
  padding: var(--sp-2) var(--sp-3);
  /* 色阶下沉一档即为"井"，不再描边 */
  background: var(--surface-2);
  border-radius: var(--radius-md);
  font-size: var(--fs-xs);
  line-height: var(--lh-base);
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}
.preview__img {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 120px;
}
.preview__img img {
  max-width: 100%;
  max-height: 420px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
}
.preview__pdf iframe {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
}

/* 弹窗操作区：与页面按钮同档 36px / --radius-md */
:deep(.el-dialog__footer .el-button) {
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}
</style>