<script setup lang="ts">
/**
 * 产出预览弹窗：根据文件类型决定展示方式。
 *   - 文本类（txt/md/json）走 GET /outputs/{id}/content
 *   - 图片/PDF（V2-B3）走 GET /outputs/{id}/download 取 blob → object URL，不消费 file_path
 *   - Word/Excel（D1-3）走 GET /outputs/{id}/preview（结构化 docx/xlsx，快照优先）
 *   - 其他提示下载
 */
import { computed, onUnmounted, ref, watch } from 'vue'
import {
  download_blob,
  download_error_message,
  getOutputContent,
  getOutputPreview,
  output_preview_kind,
  output_run_short,
  output_source_label,
  output_step_label,
  output_tool_label,
  type OutputItem,
  type OutputPreviewData
} from '@/api/resource'
import GeneratedImageFx from '@/components/effects/GeneratedImageFx.vue'

interface Props {
  visible: boolean
  output: OutputItem | null
}

const props = defineProps<Props>()
const emit = defineEmits<{ close: []; download: [OutputItem] }>()

const content = ref('')
const content_loading = ref(false)
const content_error = ref('')

/** Office（docx/xlsx）预览状态（D1-3，additive；不影响 text/image/pdf） */
const office_data = ref<OutputPreviewData | null>(null)
const office_loading = ref(false)
const office_error = ref('')
const active_sheet = ref(0)

/**
 * 图片/PDF 二进制预览状态（V2-B3）：
 * blob 通过既有 downloadOutput 取得，`binary_url` 是受控 object URL（仅模板使用，不来自 file_path）。
 */
const binary_url = ref('')
const binary_loading = ref(false)
const binary_error = ref('')
/** 加载序号：关闭/切换/卸载后迟到的响应直接丢弃，避免给已关闭的弹窗创建 URL */
let binary_seq = 0

const office_kind = computed(() => output_preview_kind(props.output?.file_type))

const active_sheet_data = computed(() => {
  const sheets = office_data.value?.xlsx?.sheets ?? []
  return sheets[active_sheet.value] ?? null
})

/** 来源（D1-2 lineage）：task/agent/run 短码/step/tool；旧行显示「—」 */
const lineage_items = computed(() => {
  const o = props.output
  if (!o) return []
  return [
    o.agent_id != null ? `Agent #${o.agent_id}` : 'Agent —',
    o.task_id != null ? `任务 #${o.task_id}` : '任务 —',
    `run ${output_run_short(o.run_id)}`,
    output_step_label(o.step_order),
    output_tool_label(o.source_tool)
  ]
})

function is_text(type: string | null | undefined): boolean {
  const t = (type || '').toLowerCase()
  return ['txt', 'md', 'json', 'csv', 'log'].includes(t)
}

function is_image(type: string | null | undefined): boolean {
  const t = (type || '').toLowerCase()
  // 后端回调的通用图片类型是 image；扩展名类型（png/jpg…）继续兼容。
  return t === 'image' || ['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(t)
}

function is_pdf(type: string | null | undefined): boolean {
  return (type || '').toLowerCase() === 'pdf'
}

/** 标题样式级别（Heading1/标题 1/Title）；0 表示普通段落 */
function heading_level(style: string | null | undefined): number {
  if (!style) return 0
  const s = style.trim().toLowerCase()
  if (s === 'title') return 1
  const match = s.match(/^(?:heading|标题)\s*([1-6])$/)
  return match ? Number(match[1]) : 0
}

function paragraph_class(style: string | null | undefined): string {
  const level = heading_level(style)
  return level ? `preview__p preview__h preview__h${level}` : 'preview__p'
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

async function load_office(output_id: number): Promise<void> {
  office_loading.value = true
  office_error.value = ''
  office_data.value = null
  active_sheet.value = 0
  try {
    office_data.value = await getOutputPreview(output_id)
    active_sheet.value = 0
  } catch (e) {
    // 损坏/超限/旧版 doc/xls 后端给可读原因；不伪造内容
    office_error.value =
      e instanceof Error && e.message ? e.message : '该文件无法预览，请下载后查看'
  } finally {
    office_loading.value = false
  }
}

/** 释放当前 object URL 并置空（revoke 后必须清空，避免重复 revoke / 泄漏） */
function release_binary(): void {
  if (binary_url.value) {
    URL.revokeObjectURL(binary_url.value)
  }
  binary_url.value = ''
}

/** 作废在途加载并释放旧 URL（打开/切换/关闭/卸载共用） */
function invalidate_binary(): void {
  binary_seq += 1
  release_binary()
}

/**
 * 图片/PDF：通过既有下载接口取 blob → object URL。
 * 失败保留可读原因（不回显绝对路径），由模板给出下载回退。
 */
async function load_binary(output: OutputItem, seq: number): Promise<void> {
  binary_loading.value = true
  binary_error.value = ''
  try {
    const blob = await download_blob(output)
    if (seq !== binary_seq) return
    binary_url.value = URL.createObjectURL(blob)
  } catch (error) {
    if (seq !== binary_seq) return
    binary_error.value = download_error_message(error)
  } finally {
    if (seq === binary_seq) binary_loading.value = false
  }
}

/** 图片解码失败：释放坏 URL，保留可回退提示（下载按钮在 footer / 空态操作） */
function on_binary_render_error(): void {
  release_binary()
  binary_error.value = '图片无法预览（文件可能损坏），请下载后查看'
}

/** 预览失败时的回退下载（与 footer 下载按钮同一 emit） */
function on_download(): void {
  if (props.output) emit('download', props.output)
}

/*
 * 图片/PDF 的 blob 生命周期（V2-B3）：visible / output.id 变化时先作废旧加载并 revoke，
 * 再按当前类型加载；关闭与卸载路径同样 revoke 并置空。文本/Office 仍走下方原有 visible watch。
 */
watch(
  () => [props.visible, props.output?.id] as const,
  () => {
    invalidate_binary()
    binary_loading.value = false
    binary_error.value = ''
    const output = props.output
    if (!props.visible || !output) return
    if (is_image(output.file_type) || is_pdf(output.file_type)) {
      void load_binary(output, binary_seq)
    }
  }
)

watch(
  () => props.visible,
  (v) => {
    if (!v || !props.output) return
    if (is_text(props.output.file_type)) {
      void load_text(props.output.id)
    } else if (output_preview_kind(props.output.file_type)) {
      void load_office(props.output.id)
    }
  }
)

/** 组件卸载：作废在途加载并 revoke 当前 object URL（不能只 revoke 不置空） */
onUnmounted(() => {
  invalidate_binary()
})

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

      <!-- Office（docx/xlsx）预览：结构化内容 + 来源/快照/截断提示（D1-3） -->
      <div v-else-if="output && office_kind" class="preview__office" :data-kind="office_kind">
        <Skeleton v-if="office_loading" type="table" :rows="6" />
        <EmptyState
          v-else-if="office_error"
          mark="▤"
          :title="office_error"
          :desc="'可下载后查看完整文件'"
          :size="'sm'"
        />
        <template v-else-if="office_data">
          <div class="preview__meta">
            <span class="preview__badge" :data-source="office_data.source">
              {{ output_source_label(office_data.source) }}
            </span>
            <span class="preview__dim">{{ office_data.file_name }}</span>
            <span class="preview__dim num">
              {{ Math.max(1, Math.round(office_data.size_bytes / 1024)) }} KB
            </span>
          </div>
          <div class="preview__lineage">
            <span v-for="item in lineage_items" :key="item" class="preview__dim num">{{ item }}</span>
          </div>
          <div v-if="office_data.truncated" class="preview__notice">
            内容超过预览上限，已截断（仅显示部分段落 / 表格 / 行列）。
          </div>
          <div v-if="office_data.xlsx?.truncated" class="preview__notice">
            sheet 数超过上限，仅显示前 {{ office_data.limits.max_sheets }} 个。
          </div>

          <!-- docx：段落/标题 + 表格 -->
          <div v-if="office_data.kind === 'docx'" class="preview__docx">
            <EmptyState
              v-if="!office_data.docx?.blocks.length"
              mark="▤"
              title="文档没有可预览的正文"
              :size="'sm'"
            />
            <template v-for="(block, index) in office_data.docx?.blocks || []" :key="index">
              <p v-if="block.type === 'paragraph'" :class="paragraph_class(block.style)">
                {{ block.text }}
              </p>
              <div v-else class="preview__table-wrap">
                <table class="preview__table">
                  <tbody>
                    <tr v-for="(row, row_index) in block.rows || []" :key="row_index">
                      <td v-for="(cell, cell_index) in row" :key="cell_index">{{ cell }}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </template>
          </div>

          <!-- xlsx：sheet 标签 + 单元格矩阵（横向滚动，限行） -->
          <div v-else class="preview__xlsx">
            <div class="preview__tabs" role="tablist">
              <button
                v-for="(sheet, index) in office_data.xlsx?.sheets || []"
                :key="`${sheet.name}-${index}`"
                type="button"
                role="tab"
                class="preview__tab"
                :class="{ 'is-active': index === active_sheet }"
                :aria-selected="index === active_sheet"
                @click="active_sheet = index"
              >
                {{ sheet.name }}
              </button>
            </div>
            <div v-if="active_sheet_data" class="preview__table-wrap preview__table-wrap--grid">
              <table v-if="active_sheet_data.rows.length" class="preview__table preview__grid">
                <tbody>
                  <tr v-for="(row, row_index) in active_sheet_data.rows" :key="row_index">
                    <td v-for="(cell, cell_index) in row" :key="cell_index">{{ cell }}</td>
                  </tr>
                </tbody>
              </table>
              <EmptyState v-else mark="▤" title="该工作表为空" :size="'sm'" />
            </div>
            <EmptyState
              v-if="!office_data.xlsx?.sheets.length"
              mark="▤"
              title="工作簿没有可预览的 sheet"
              :size="'sm'"
            />
            <div v-if="active_sheet_data?.truncated" class="preview__notice">
              该工作表超过上限，仅显示前 {{ office_data.limits.max_sheet_rows }} 行 ×
              {{ office_data.limits.max_sheet_cols }} 列。
            </div>
          </div>
        </template>
      </div>

      <!-- 图片预览（V2-B3：blob object URL，不消费 file_path） -->
      <div v-else-if="output && is_image(output.file_type)" class="preview__img">
        <Skeleton v-if="binary_loading" type="table" :rows="4" />
        <EmptyState
          v-else-if="binary_error"
          mark="▤"
          :title="binary_error"
          :desc="'可下载后查看原文件'"
          action-label="下载原文件"
          :on-action="on_download"
          :size="'sm'"
        />
        <GeneratedImageFx
          v-else-if="binary_url"
          :src="binary_url"
          :alt="output.file_name"
          @error="on_binary_render_error"
        />
      </div>

      <!-- PDF 预览（V2-B3：blob object URL，不消费 file_path） -->
      <div v-else-if="output && is_pdf(output.file_type)" class="preview__pdf">
        <Skeleton v-if="binary_loading" type="table" :rows="6" />
        <EmptyState
          v-else-if="binary_error"
          mark="▤"
          :title="binary_error"
          :desc="'可下载后查看原文件'"
          action-label="下载原文件"
          :on-action="on_download"
          :size="'sm'"
        />
        <iframe v-else-if="binary_url" :src="binary_url" width="100%" height="420" />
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

/* ---------- Office 预览（D1-3） ---------- */
.preview__office {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.preview__meta,
.preview__lineage {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.preview__badge {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 8px;
  border: 1px solid currentColor;
  border-radius: var(--radius-sm, 6px);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
}

.preview__badge[data-source='snapshot'] {
  color: var(--st-done);
}

.preview__badge[data-source='live'] {
  color: var(--st-running);
}

.preview__dim {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
}

.preview__notice {
  padding: 6px 10px;
  border-radius: var(--radius-sm, 6px);
  background: var(--st-waiting-tint, var(--surface-3));
  font-size: var(--fs-xs);
  color: var(--text-2, #b4b4b4);
}

.preview__docx {
  max-height: 440px;
  overflow: auto;
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface-2);
  border-radius: var(--radius-md);
}

.preview__p {
  margin: 0 0 8px;
  font-size: 14px;
  line-height: 1.65;
  color: var(--text);
  white-space: pre-wrap;
  word-break: break-word;
}

.preview__p:last-child {
  margin-bottom: 0;
}

.preview__h {
  font-weight: 600;
  margin-top: 14px;
}

.preview__h1 {
  font-size: 18px;
}

.preview__h2 {
  font-size: 16px;
}

.preview__h3,
.preview__h4,
.preview__h5,
.preview__h6 {
  font-size: 15px;
}

.preview__table-wrap {
  max-width: 100%;
  margin: 8px 0;
  overflow: auto;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm, 6px);
}

.preview__table {
  border-collapse: collapse;
  font-size: var(--fs-xs);
  color: var(--text);
}

.preview__table td {
  max-width: 240px;
  padding: 4px 8px;
  border: 1px solid var(--border);
  vertical-align: top;
  white-space: pre-wrap;
  word-break: break-word;
}

.preview__table-wrap--grid {
  max-height: 400px;
}

.preview__grid td {
  min-width: 72px;
  white-space: pre;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.preview__tabs {
  display: flex;
  gap: 2px;
  overflow-x: auto;
  border-bottom: 1px solid var(--border);
  scrollbar-gutter: stable;
}

.preview__tab {
  flex: none;
  height: 30px;
  padding: 0 12px;
  border: 1px solid transparent;
  border-bottom: none;
  border-radius: var(--radius-sm, 6px) var(--radius-sm, 6px) 0 0;
  background: transparent;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.preview__tab:hover {
  color: var(--text, #ececec);
}

.preview__tab.is-active {
  border-color: var(--border);
  background: var(--surface-2);
  color: var(--text, #ececec);
}

/* 弹窗操作区：与页面按钮同档 36px / --radius-md */
:deep(.el-dialog__footer .el-button) {
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}
</style>