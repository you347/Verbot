<script setup lang="ts">
/**
 * 产出文件预览（右栏产出标签的内容体，替换原弹窗形态）。
 *
 * 与 OutputPreview 同一数据口径：文本 content / Office 结构化 preview /
 * 图片与 PDF 走 download blob → object URL；不消费 file_path。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  download_blob,
  download_error_message,
  getOutputContent,
  getOutputPreview,
  output_preview_kind,
  type OutputItem,
  type OutputPreviewData
} from '@/api/resource'
import BeUIFileCode from '@/components/beui/BeUIFileCode.vue'

const props = defineProps<{
  output: OutputItem
}>()

const emit = defineEmits<{
  download: [output: OutputItem]
}>()

const content = ref('')
const content_loading = ref(false)
const content_error = ref('')

const office_data = ref<OutputPreviewData | null>(null)
const office_loading = ref(false)
const office_error = ref('')
const active_sheet = ref(0)

const binary_url = ref('')
const binary_loading = ref(false)
const binary_error = ref('')
let binary_seq = 0

const office_kind = computed(() => output_preview_kind(props.output?.file_type))

/** beUI CodeBlock 只支持 6 种语法；未知扩展名收敛到 text。 */
const code_language = computed<'bash' | 'diff' | 'json' | 'text' | 'tsx' | 'typescript'>(() => {
  const name = (props.output?.file_name || '').toLowerCase()
  const ext = name.includes('.') ? name.slice(name.lastIndexOf('.') + 1) : ''
  if (ext === 'json') return 'json'
  if (ext === 'diff' || ext === 'patch') return 'diff'
  if (['sh', 'bash', 'zsh', 'ps1', 'bat', 'cmd'].includes(ext)) return 'bash'
  if (ext === 'ts') return 'typescript'
  if (['tsx', 'jsx', 'js', 'mjs', 'cjs', 'vue'].includes(ext)) return 'tsx'
  return 'text'
})

/** HTML 产出：按文件名扩展名识别，用 srcdoc 渲染（产出是单个文件，无同目录资源） */
const is_html = computed(() => {
  const name = (props.output?.file_name || '').toLowerCase()
  return name.endsWith('.html') || name.endsWith('.htm')
})

const active_sheet_data = computed(() => {
  const sheets = office_data.value?.xlsx?.sheets ?? []
  return sheets[active_sheet.value] ?? null
})

function is_text(type: string | null | undefined): boolean {
  return ['txt', 'md', 'json', 'csv', 'log'].includes((type || '').toLowerCase())
}

function is_image(type: string | null | undefined): boolean {
  const t = (type || '').toLowerCase()
  return t === 'image' || ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(t)
}

function is_pdf(type: string | null | undefined): boolean {
  return (type || '').toLowerCase() === 'pdf'
}

function heading_level(style: string | null | undefined): number {
  if (!style) return 0
  const s = style.trim().toLowerCase()
  if (s === 'title') return 1
  const match = s.match(/^(?:heading|标题)\s*([1-6])$/)
  return match ? Number(match[1]) : 0
}

function paragraph_class(style: string | null | undefined): string {
  const level = heading_level(style)
  return level ? `ofv__p ofv__h ofv__h${level}` : 'ofv__p'
}

async function load_text(): Promise<void> {
  content_loading.value = true
  content_error.value = ''
  content.value = ''
  try {
    const data = await getOutputContent(props.output.id)
    content.value = data.content
    if (data.truncated) {
      content_error.value = `文件 ${Math.round(data.size_bytes / 1024)} KB，仅显示前 512 KB`
    }
  } catch (e) {
    content_error.value = e instanceof Error && e.message ? e.message : '该文件不支持文本预览'
  } finally {
    content_loading.value = false
  }
}

async function load_office(): Promise<void> {
  office_loading.value = true
  office_error.value = ''
  office_data.value = null
  active_sheet.value = 0
  try {
    office_data.value = await getOutputPreview(props.output.id)
    active_sheet.value = 0
  } catch (e) {
    office_error.value = e instanceof Error && e.message ? e.message : '该文件无法预览'
  } finally {
    office_loading.value = false
  }
}

function release_binary(): void {
  if (binary_url.value) {
    URL.revokeObjectURL(binary_url.value)
  }
  binary_url.value = ''
}

function invalidate_binary(): void {
  binary_seq += 1
  release_binary()
}

async function load_binary(seq: number): Promise<void> {
  binary_loading.value = true
  binary_error.value = ''
  try {
    const blob = await download_blob(props.output)
    if (seq !== binary_seq) return
    binary_url.value = URL.createObjectURL(blob)
  } catch (error) {
    if (seq !== binary_seq) return
    binary_error.value = download_error_message(error)
  } finally {
    if (seq === binary_seq) binary_loading.value = false
  }
}

function on_binary_render_error(): void {
  release_binary()
  binary_error.value = '图片无法预览（文件可能损坏）'
}

async function load_html(): Promise<void> {
  content_loading.value = true
  content_error.value = ''
  content.value = ''
  try {
    // HTML 不在产出文本白名单内：走原始下载后按文本解码
    const blob = await download_blob(props.output)
    content.value = await blob.text()
  } catch (e) {
    content_error.value = download_error_message(e)
  } finally {
    content_loading.value = false
  }
}

function load(): void {
  invalidate_binary()
  binary_loading.value = false
  binary_error.value = ''
  const output = props.output
  if (!output) return
  if (is_html.value) {
    void load_html()
  } else if (is_text(output.file_type)) {
    void load_text()
  } else if (office_kind.value) {
    void load_office()
  } else if (is_image(output.file_type) || is_pdf(output.file_type)) {
    void load_binary(binary_seq)
  }
}

onMounted(load)
watch(() => props.output.id, load)
onBeforeUnmount(invalidate_binary)
</script>

<template>
  <div class="ofv">
    <div class="ofv__bar">
      <span class="ofv__name" :title="output.file_name">{{ output.file_name }}</span>
      <span class="ofv__ext">{{ output.file_type || 'file' }}</span>
      <button type="button" class="ofv__btn" @click="load">刷新</button>
      <button type="button" class="ofv__btn" @click="emit('download', output)">下载</button>
    </div>

    <div class="ofv__body">
      <!-- HTML 产出：srcdoc 直接渲染（脚本在沙箱内运行） -->
      <iframe
        v-if="is_html"
        class="ofv__frame"
        :srcdoc="content"
        sandbox="allow-scripts allow-forms allow-modals allow-popups"
        title="HTML 预览"
      />
      <!-- 文本 -->
      <div v-else-if="is_text(output.file_type)" class="ofv__text">
        <div v-if="content_loading" class="ofv__hint">加载中…</div>
        <div v-else-if="content_error && !content" class="ofv__error">{{ content_error }}</div>
        <template v-else>
          <p v-if="content_error" class="ofv__notice">{{ content_error }}</p>
          <!-- 文本产出交给 beUI CodeBlock：高亮 / 行号 / 复制内建 -->
          <BeUIFileCode
            :code="content"
            :filename="output.file_name"
            :language="code_language"
          />
        </template>
      </div>

      <!-- Office -->
      <div v-else-if="office_kind" class="ofv__office">
        <div v-if="office_loading" class="ofv__hint">加载中…</div>
        <div v-else-if="office_error" class="ofv__error">{{ office_error }}</div>
        <template v-else-if="office_data">
          <p v-if="office_data.truncated" class="ofv__notice">内容超过预览上限，已截断。</p>
          <div v-if="office_data.kind === 'docx'" class="ofv__docx">
            <p v-if="!office_data.docx?.blocks.length" class="ofv__hint">文档没有可预览的正文</p>
            <template v-for="(block, index) in office_data.docx?.blocks || []" :key="index">
              <p v-if="block.type === 'paragraph'" :class="paragraph_class(block.style)">
                {{ block.text }}
              </p>
              <div v-else class="ofv__table-wrap">
                <table class="ofv__table">
                  <tbody>
                    <tr v-for="(row, row_index) in block.rows || []" :key="row_index">
                      <td v-for="(cell, cell_index) in row" :key="cell_index">{{ cell }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </template>
          </div>
          <div v-else class="ofv__xlsx">
            <div class="ofv__tabs" role="tablist">
              <button
                v-for="(sheet, index) in office_data.xlsx?.sheets || []"
                :key="`${sheet.name}-${index}`"
                type="button"
                role="tab"
                class="ofv__tab"
                :class="{ 'is-active': index === active_sheet }"
                @click="active_sheet = index"
              >{{ sheet.name }}</button>
            </div>
            <div v-if="active_sheet_data" class="ofv__table-wrap ofv__table-wrap--grid">
              <table v-if="active_sheet_data.rows.length" class="ofv__table ofv__grid">
                <tbody>
                  <tr v-for="(row, row_index) in active_sheet_data.rows" :key="row_index">
                    <td v-for="(cell, cell_index) in row" :key="cell_index">{{ cell }}</td>
                  </tr>
                </tbody>
              </table>
              <p v-else class="ofv__hint">该工作表为空</p>
            </div>
          </div>
        </template>
      </div>

      <!-- 图片 -->
      <div v-else-if="is_image(output.file_type)" class="ofv__image">
        <div v-if="binary_loading" class="ofv__hint">加载中…</div>
        <div v-else-if="binary_error" class="ofv__error">{{ binary_error }}</div>
        <img v-else-if="binary_url" :src="binary_url" :alt="output.file_name" @error="on_binary_render_error" />
      </div>

      <!-- PDF -->
      <template v-else-if="is_pdf(output.file_type)">
        <div v-if="binary_loading" class="ofv__hint">加载中…</div>
        <div v-else-if="binary_error" class="ofv__error">{{ binary_error }}</div>
        <iframe v-else-if="binary_url" class="ofv__frame" :src="binary_url" title="PDF 预览" />
      </template>

      <div v-else class="ofv__hint">
        <p>该类型暂不支持内嵌预览。</p>
        <button type="button" class="ofv__btn" @click="emit('download', output)">下载查看</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ofv {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.ofv__bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.ofv__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.ofv__ext {
  flex: none;
  padding: 0 6px;
  border-radius: 4px;
  background: var(--surface-3, #303030);
  font-size: 10px;
  line-height: 18px;
  color: var(--text-3, #9b9b9b);
  text-transform: uppercase;
}

.ofv__btn {
  flex: none;
  height: 24px;
  padding: 0 8px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: 999px;
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}

.ofv__btn:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.ofv__body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.ofv__text {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.ofv__pre {
  flex: 1;
  min-height: 0;
  margin: 0;
  padding: 10px 12px;
  overflow: auto;
  background: var(--surface-2, #2b2b2b);
  font-family: var(--font-mono, ui-monospace, Consolas, monospace);
  font-size: 12px;
  line-height: 1.6;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  word-break: break-word;
}

.ofv__office {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.ofv__docx {
  flex: 1;
  overflow: auto;
  padding: 10px 12px;
}

.ofv__p {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  word-break: break-word;
}

.ofv__h {
  margin-top: 14px;
  font-weight: 600;
}

.ofv__h1 { font-size: 17px; }
.ofv__h2 { font-size: 15px; }
.ofv__h3, .ofv__h4, .ofv__h5, .ofv__h6 { font-size: 14px; }

.ofv__table-wrap {
  max-width: 100%;
  margin: 8px 0;
  overflow: auto;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 6px;
}

.ofv__table {
  border-collapse: collapse;
  font-size: 11px;
  color: var(--text, #ececec);
}

.ofv__table td {
  max-width: 220px;
  padding: 4px 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  vertical-align: top;
  white-space: pre-wrap;
  word-break: break-word;
}

.ofv__table-wrap--grid {
  flex: 1;
  min-height: 0;
}

.ofv__grid td {
  min-width: 68px;
  white-space: pre;
  font-family: var(--font-mono, ui-monospace, Consolas, monospace);
}

.ofv__tabs {
  flex: none;
  display: flex;
  gap: 2px;
  padding: 0 8px;
  overflow-x: auto;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.ofv__tab {
  flex: none;
  height: 28px;
  padding: 0 10px;
  border: 1px solid transparent;
  border-bottom: none;
  border-radius: 6px 6px 0 0;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}

.ofv__tab.is-active {
  border-color: var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface-2, #2b2b2b);
  color: var(--text, #ececec);
}

/* 触屏：文件操作与工作表标签补到 44px 热区 */
@media (max-width: 767px), (pointer: coarse) {
  .ofv__btn,
  .ofv__error button,
  .ofv__tab {
    height: 44px;
  }
}

.ofv__image {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  overflow: auto;
}

.ofv__image img {
  max-width: 100%;
  max-height: 100%;
  border-radius: 6px;
}

.ofv__frame {
  flex: 1;
  width: 100%;
  min-height: 0;
  border: 0;
  background: #fff;
}

.ofv__hint {
  margin: 0;
  padding: 16px 12px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}

.ofv__error {
  padding: 16px 12px;
  font-size: 12px;
  color: var(--st-error, #ff5a47);
  text-align: center;
}

.ofv__notice {
  margin: 8px 10px 0;
  padding: 6px 10px;
  border-radius: 6px;
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.14));
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
}
</style>
