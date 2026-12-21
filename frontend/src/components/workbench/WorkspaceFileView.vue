<script setup lang="ts">
/**
 * 工作区文件预览（右栏文件标签的内容体）。
 *
 * 渲染策略：
 *   - HTML → 预览票据 iframe（相对 css/js/图片按同目录解析，自动渲染）；
 *   - 图片/PDF → 预览票据 URL（授权由 HMAC 票据承担）；
 *   - docx/xlsx → 后端结构化预览（复用产出解析器，只读）；
 *   - 文本/代码 → GET /files/workspace/content（512KB 上限）；
 *   - 其它二进制 → 明确提示不可预览，可下载。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  file_basename,
  file_extension,
  getWorkspaceFileContent,
  getWorkspaceFilePreview,
  getWorkspaceFileTicket,
  is_html_file,
  is_image_file,
  is_pdf_file,
  office_kind_of,
  workspace_preview_url,
  type WorkspaceFileContentData,
  type WorkspaceFilePreviewData,
  type WorkspaceFileTicketData
} from '@/api/workspaceFile'
import BeUIFileCode from '@/components/beui/BeUIFileCode.vue'

const props = defineProps<{
  task_id: number
  path: string
  /** 定位行（1-based），来自正文文件 chip 或 Diff 跳转 */
  line?: number
}>()

const emit = defineEmits<{
  download: [path: string]
}>()

const loading = ref(false)
const error = ref('')
const text = ref<WorkspaceFileContentData | null>(null)
const office = ref<WorkspaceFilePreviewData | null>(null)
const ticket = ref<WorkspaceFileTicketData | null>(null)
const active_sheet = ref(0)
let load_seq = 0

const kind = computed(() => {
  if (is_html_file(props.path)) return 'html'
  if (is_image_file(props.path)) return 'image'
  if (is_pdf_file(props.path)) return 'pdf'
  if (office_kind_of(props.path)) return 'office'
  if (is_text_path(props.path)) return 'text'
  return 'binary'
})

const ext = computed(() => file_extension(props.path))
const name = computed(() => file_basename(props.path))

/**
 * 代码高亮语言：beUI 只内置 bash/diff/json/text/tsx/typescript 六种语法，
 * 其余扩展名一律收敛到 text —— 传未知语言会让 shiki 抛错。
 */
const code_language = computed<
  'bash' | 'diff' | 'json' | 'text' | 'tsx' | 'typescript'
>(() => {
  const e = ext.value
  if (e === 'json') return 'json'
  if (e === 'diff' || e === 'patch') return 'diff'
  if (['sh', 'bash', 'zsh', 'ps1', 'bat', 'cmd'].includes(e)) return 'bash'
  if (e === 'ts') return 'typescript'
  if (['tsx', 'jsx', 'js', 'mjs', 'cjs', 'vue'].includes(e)) return 'tsx'
  return 'text'
})

const active_sheet_data = computed(() => {
  const sheets = office.value?.xlsx?.sheets ?? []
  return sheets[active_sheet.value] ?? null
})

/** 票据缓存（同一任务复用；expires_at 前 60 秒重新签发） */
const ticket_cache = new Map<number, { data: WorkspaceFileTicketData; expires: number }>()
/** 预览票据到期前自动换票（默认 TTL 30 分钟；HTML/图片/PDF 子资源依赖有效票据） */
const TICKET_RENEW_LEAD_MS = 60_000
let ticket_timer: ReturnType<typeof setTimeout> | null = null

function clear_ticket_timer(): void {
  if (ticket_timer !== null) {
    clearTimeout(ticket_timer)
    ticket_timer = null
  }
}

/** 计算票据过期时间；expires_at 缺失/非法时按 25 分钟保守兜底（不再假设 6~12 小时） */
function ticket_expires_at(data: WorkspaceFileTicketData): number {
  const parsed = Date.parse(data.expires_at)
  return Number.isFinite(parsed) ? parsed : Date.now() + 25 * 60_000
}

/** 预约到期前换票；换票成功后更新 ticket 以刷新 iframe/img src */
function schedule_ticket_renew(task_id: number, expires: number): void {
  clear_ticket_timer()
  const delay = Math.max(1000, expires - Date.now() - TICKET_RENEW_LEAD_MS)
  ticket_timer = setTimeout(() => {
    void renew_ticket(task_id)
  }, delay)
}

async function renew_ticket(task_id: number): Promise<void> {
  if (task_id !== props.task_id) return
  try {
    const data = await getWorkspaceFileTicket(task_id)
    if (task_id !== props.task_id) return
    const expires = ticket_expires_at(data)
    ticket_cache.set(task_id, { data, expires })
    if (kind.value === 'html' || kind.value === 'image' || kind.value === 'pdf') {
      ticket.value = data
    }
    schedule_ticket_renew(task_id, expires)
  } catch {
    // 换票失败不打断当前预览；下次打开/刷新会重新申请，过期后由用户重试
  }
}

async function ensure_ticket(): Promise<WorkspaceFileTicketData> {
  const cached = ticket_cache.get(props.task_id)
  if (cached && cached.expires > Date.now() + TICKET_RENEW_LEAD_MS) {
    schedule_ticket_renew(props.task_id, cached.expires)
    return cached.data
  }
  const data = await getWorkspaceFileTicket(props.task_id)
  const expires = ticket_expires_at(data)
  ticket_cache.set(props.task_id, { data, expires })
  schedule_ticket_renew(props.task_id, expires)
  return data
}

const preview_src = computed(() => {
  if (!ticket.value) return ''
  return workspace_preview_url(ticket.value, props.path)
})

function is_text_path(path: string): boolean {  const ext = file_extension(path)
  if (
    [
      'txt', 'md', 'markdown', 'json', 'csv', 'log', 'yaml', 'yml', 'toml', 'ini',
      'conf', 'cfg', 'properties', 'css', 'js', 'mjs', 'cjs', 'ts', 'tsx', 'jsx',
      'vue', 'py', 'java', 'kt', 'rs', 'go', 'c', 'h', 'cpp', 'hpp', 'cc', 'cs',
      'php', 'rb', 'sh', 'bash', 'zsh', 'ps1', 'bat', 'cmd', 'sql', 'xml', 'env',
      'lock'
    ].includes(ext)
  ) {
    return true
  }
  return ['dockerfile', 'makefile', 'readme', 'license'].includes(
    name.value.toLowerCase()
  )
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
  return level ? `wfv__p wfv__h wfv__h${level}` : 'wfv__p'
}

async function load(): Promise<void> {
  const seq = ++load_seq
  loading.value = true
  error.value = ''
  text.value = null
  office.value = null
  ticket.value = null
  active_sheet.value = 0
  try {
    if (kind.value === 'html' || kind.value === 'image' || kind.value === 'pdf') {
      const data = await ensure_ticket()
      if (seq !== load_seq) return
      ticket.value = data
    } else if (kind.value === 'office') {
      const data = await getWorkspaceFilePreview(props.task_id, props.path)
      if (seq !== load_seq) return
      office.value = data
    } else if (kind.value === 'text') {
      const data = await getWorkspaceFileContent(props.task_id, props.path)
      if (seq !== load_seq) return
      if (data.binary) {
        error.value = '该文件不是可识别的文本编码，无法文本预览'
      } else {
        text.value = data
      }
    }
  } catch (e) {
    if (seq !== load_seq) return
    error.value = e instanceof Error ? e.message : '预览失败'
  } finally {
    if (seq === load_seq) loading.value = false
  }
}

onMounted(load)
watch(() => [props.task_id, props.path], load)
onBeforeUnmount(() => {
  load_seq += 1
  clear_ticket_timer()
})
</script>

<template>
  <div class="wfv">
    <div class="wfv__bar">
      <span class="wfv__name" :title="path">{{ name }}</span>
      <span class="wfv__ext">{{ ext || 'file' }}</span>
      <span v-if="text" class="wfv__dim">{{ Math.max(1, Math.round(text.size_bytes / 1024)) }} KB</span>
      <button type="button" class="wfv__btn" :disabled="loading" @click="load">刷新</button>
      <button type="button" class="wfv__btn" @click="emit('download', path)">下载</button>
    </div>

    <div class="wfv__body">
      <div v-if="loading" class="wfv__hint">加载中…</div>
      <div v-else-if="error" class="wfv__error">
        <span>{{ error }}</span>
        <button type="button" @click="load">重试</button>
        <button type="button" @click="emit('download', path)">下载原文件</button>
      </div>

      <!-- HTML：iframe 渲染（相对资源可用） -->
      <iframe
        v-else-if="kind === 'html' && preview_src"
        class="wfv__frame"
        :src="preview_src"
        sandbox="allow-scripts allow-forms allow-modals allow-popups"
        title="HTML 预览"
      />

      <!-- 图片 -->
      <div v-else-if="kind === 'image' && preview_src" class="wfv__image">
        <img :src="preview_src" :alt="name" />
      </div>

      <!-- PDF -->
      <iframe
        v-else-if="kind === 'pdf' && preview_src"
        class="wfv__frame"
        :src="preview_src"
        title="PDF 预览"
      />

      <!-- Office（docx/xlsx） -->
      <div v-else-if="kind === 'office' && office" class="wfv__office">
        <div v-if="office.truncated" class="wfv__notice">内容超过预览上限，已截断。</div>
        <div v-if="office.kind === 'docx'" class="wfv__docx">
          <p v-if="!office.docx?.blocks.length" class="wfv__hint">文档没有可预览的正文</p>
          <template v-for="(block, index) in office.docx?.blocks || []" :key="index">
            <p v-if="block.type === 'paragraph'" :class="paragraph_class(block.style)">
              {{ block.text }}
            </p>
            <div v-else class="wfv__table-wrap">
              <table class="wfv__table">
                <tbody>
                  <tr v-for="(row, row_index) in block.rows || []" :key="row_index">
                    <td v-for="(cell, cell_index) in row" :key="cell_index">{{ cell }}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </div>
        <div v-else class="wfv__xlsx">
          <div class="wfv__tabs" role="tablist">
            <button
              v-for="(sheet, index) in office.xlsx?.sheets || []"
              :key="`${sheet.name}-${index}`"
              type="button"
              role="tab"
              class="wfv__tab"
              :class="{ 'is-active': index === active_sheet }"
              @click="active_sheet = index"
            >{{ sheet.name }}</button>
          </div>
          <div v-if="active_sheet_data" class="wfv__table-wrap wfv__table-wrap--grid">
            <table v-if="active_sheet_data.rows.length" class="wfv__table wfv__grid">
              <tbody>
                <tr v-for="(row, row_index) in active_sheet_data.rows" :key="row_index">
                  <td v-for="(cell, cell_index) in row" :key="cell_index">{{ cell }}</td>
                </tr>
              </tbody>
            </table>
            <p v-else class="wfv__hint">该工作表为空</p>
          </div>
        </div>
      </div>

      <!-- 文本 / 代码 -->
      <template v-else-if="kind === 'text' && text">
        <p v-if="text.truncated" class="wfv__notice">文件较大，仅显示前 512KB。</p>
        <!-- 代码预览交给 beUI CodeBlock：语法高亮 / 行号 / 复制 / 折行内建 -->
        <BeUIFileCode
          :code="text.content"
          :filename="name"
          :language="code_language"
          :truncated="text.truncated"
          :highlight-line="line"
        />
      </template>

      <!-- 其他二进制 -->
      <div v-else class="wfv__hint">
        <p>该类型暂不支持内嵌预览。</p>
        <button type="button" class="wfv__btn wfv__btn--cta" @click="emit('download', path)">
          下载查看
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.wfv {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.wfv__bar {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.wfv__name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.wfv__ext {
  flex: none;
  padding: 0 6px;
  border-radius: 4px;
  background: var(--surface-3, #303030);
  font-size: 10px;
  line-height: 18px;
  color: var(--text-3, #9b9b9b);
  text-transform: uppercase;
}

.wfv__dim {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}

.wfv__btn {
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

.wfv__btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text, #ececec);
}

.wfv__btn--cta {
  margin-top: 8px;
  height: 28px;
  padding: 0 12px;
}

.wfv__body {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.wfv__frame {
  flex: 1;
  width: 100%;
  min-height: 0;
  border: 0;
  background: #fff;
}

.wfv__image {
  flex: 1;
  min-height: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 12px;
  overflow: auto;
}

.wfv__image img {
  max-width: 100%;
  max-height: 100%;
  border-radius: 6px;
}

.wfv__hint {
  margin: 0;
  padding: 16px 12px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}

.wfv__error {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 20px 12px;
  font-size: 12px;
  color: var(--st-error, #ff5a47);
  text-align: center;
}

.wfv__error button {
  height: 26px;
  padding: 0 10px;
  border: 1px solid currentColor;
  border-radius: 999px;
  background: transparent;
  font: inherit;
  color: inherit;
  cursor: pointer;
}

.wfv__pre {
  flex: 1;
  min-height: 0;
  margin: 0;
  padding: 10px 12px;
  overflow: auto;
  background: var(--surface-2, #2b2b2b);
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Consolas, monospace);
  font-size: 12px;
  line-height: 1.6;
  color: var(--text, #ececec);
  white-space: pre;
  tab-size: 2;
}

.wfv__notice {
  margin: 8px 10px 0;
  padding: 6px 10px;
  border-radius: 6px;
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.14));
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
}

.wfv__office {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.wfv__docx {
  flex: 1;
  overflow: auto;
  padding: 10px 12px;
}

.wfv__p {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  word-break: break-word;
}

.wfv__p:last-child {
  margin-bottom: 0;
}

.wfv__h {
  margin-top: 14px;
  font-weight: 600;
}

.wfv__h1 { font-size: 17px; }
.wfv__h2 { font-size: 15px; }
.wfv__h3, .wfv__h4, .wfv__h5, .wfv__h6 { font-size: 14px; }

.wfv__table-wrap {
  max-width: 100%;
  margin: 8px 0;
  overflow: auto;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 6px;
}

.wfv__table {
  border-collapse: collapse;
  font-size: 11px;
  color: var(--text, #ececec);
}

.wfv__table td {
  max-width: 220px;
  padding: 4px 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  vertical-align: top;
  white-space: pre-wrap;
  word-break: break-word;
}

.wfv__table-wrap--grid {
  flex: 1;
  min-height: 0;
}

.wfv__grid td {
  min-width: 68px;
  white-space: pre;
  font-family: var(--font-mono, ui-monospace, Consolas, monospace);
  font-variant-numeric: tabular-nums;
}

.wfv__tabs {
  flex: none;
  display: flex;
  gap: 2px;
  padding: 0 8px;
  overflow-x: auto;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.wfv__tab {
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

.wfv__tab.is-active {
  border-color: var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface-2, #2b2b2b);
  color: var(--text, #ececec);
}

/* 触屏：文件操作与工作表标签补到 44px 热区 */
@media (max-width: 767px), (pointer: coarse) {
  .wfv__btn,
  .wfv__btn--cta,
  .wfv__error button,
  .wfv__tab {
    height: 44px;
  }
}
</style>
