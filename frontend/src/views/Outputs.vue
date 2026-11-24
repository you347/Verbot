<script setup lang="ts">
/**
 * 本文件用途：产出管理（产出文件列表、按类型/来源筛选、预览、对比、下载、软删除）。
 * 依据契约：contracts/openapi/java-api.yaml 第九节 output
 * 形态：列表型（52 标题区 + 48 筛选条 + max 1080 内容区 + 56 分页）
 * 数据真实性：全部来自 GET /api/v1/outputs；没有关键词/排序列，就不在界面上假装有。
 */
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAgentStore } from '@/stores/agent'
import {
  deleteOutput,
  downloadOutput,
  listOutputs,
  output_run_short,
  output_step_label,
  output_tool_label,
  type OutputItem
} from '@/api/resource'
import { ApiError } from '@/api/request'
import { format_relative_time } from '@/utils/format'
import FileName from '@/components/FileName.vue'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'
import DataTable from '@/components/pages/DataTable.vue'
import OutputDiff from '@/components/OutputDiff.vue'
import OutputPreview from '@/components/OutputPreview.vue'

const router = useRouter()
const agent_store = useAgentStore()

const outputs = ref<OutputItem[]>([])
const loading = ref(false)
const pagination = reactive({ page: 1, size: 20, total: 0 })

/** 对比：当前版本（新的一侧） */
const diff_target = ref<OutputItem | null>(null)
const diff_visible = ref(false)

const preview_output = ref<OutputItem | null>(null)
const preview_visible = ref(false)

const filters = reactive({
  agent_id: null as number | null,
  file_type: ''
})

/** 契约给定的文件类型枚举（java-api.yaml outputList file_type 描述） */
const FILE_TYPES = ['pdf', 'word', 'excel', 'txt', 'md', 'csv', 'json', 'image']

const agent_options = () =>
  agent_store.agents.map((agent) => ({ label: agent.name, value: agent.id }))

onMounted(async () => {
  await Promise.all([agent_store.fetchAgents().catch(() => undefined), load_outputs()])
})

async function load_outputs(): Promise<void> {
  loading.value = true
  try {
    const result = await listOutputs({
      page: pagination.page,
      size: pagination.size,
      agent_id: filters.agent_id ?? undefined,
      file_type: filters.file_type || undefined
    })
    outputs.value = result.records
    pagination.total = result.total
  } catch {
    // 统一错误提示（request.ts 已弹出可见提示），此处保持页面可重试
  } finally {
    loading.value = false
  }
}

function reset_filters(): void {
  filters.agent_id = null
  filters.file_type = ''
  pagination.page = 1
  void load_outputs()
}

function go_dashboard(): void {
  void router.push('/dashboard')
}

/** 文件类型 → 图标位缩写（类型角标里的文字） */
const TYPE_LABELS: Record<string, string> = {
  pdf: 'PDF',
  word: 'DOC',
  excel: 'XLS',
  txt: 'TXT',
  md: 'MD',
  csv: 'CSV',
  json: 'JSON',
  image: 'IMG'
}

function type_label(file_type: string | null | undefined): string {
  if (!file_type) return 'FILE'
  return TYPE_LABELS[file_type.toLowerCase()] ?? file_type.slice(0, 4).toUpperCase()
}

/** 来源 Agent 展示名（agent_id 可能为 null：手动上传的产出无来源 Agent） */
function agent_label(agent_id: number | null | undefined): string {
  if (agent_id == null) return '—'
  return agent_store.agentNameMap[agent_id] || `#${agent_id}`
}

async function handle_delete(output_id: number): Promise<void> {
  try {
    await ElMessageBox.confirm('产出文件将被软删除（记录保留可追溯）。确定删除？', '删除确认', {
      type: 'warning'
    })
  } catch {
    return
  }
  await deleteOutput(output_id).catch(() => undefined)
  ElMessage.success('已删除')
  await load_outputs()
}

/**
 * 下载产出：
 * - 所有类型统一走 GET /outputs/{id}/download 拿原始字节流，按 `row.file_name` 落盘；
 * - 文件名不依赖响应头 Content-Disposition（跨域下浏览器不暴露该头）；
 * - 后端未合并该接口或类型无二进制内容时，如实展示可读错误，不生成 0 字节文件。
 */
async function handle_download(row: OutputItem): Promise<void> {
  try {
    const blob = await downloadOutput(row.id)
    if (!blob.size) {
      ElMessage.error('文件内容为空，已取消下载')
      return
    }
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = row.file_name
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  } catch (error) {
    const message = error instanceof ApiError ? error.message : ''
    ElMessage.error(message || '下载失败，请稍后重试')
  }
}

function open_preview(row: OutputItem): void {
  preview_output.value = row
  preview_visible.value = true
}

function close_preview(): void {
  preview_visible.value = false
  preview_output.value = null
}

function open_diff(row: OutputItem): void {
  diff_target.value = row
  diff_visible.value = true
}

function close_diff(): void {
  diff_visible.value = false
  diff_target.value = null
}

/** 只有文本类能对比（与后端 readContent 的白名单保持一致） */
const TEXT_TYPES = new Set([
  'txt', 'md', 'markdown', 'json', 'jsonl', 'csv', 'tsv', 'log',
  'py', 'js', 'ts', 'tsx', 'jsx', 'vue', 'java', 'kt', 'go', 'rs',
  'c', 'h', 'cpp', 'hpp', 'cs', 'rb', 'php', 'sh', 'ps1', 'bat',
  'sql', 'yaml', 'yml', 'toml', 'ini', 'conf', 'properties',
  'html', 'htm', 'css', 'scss', 'xml', 'svg', 'diff', 'patch'
])

function can_diff(row: OutputItem): boolean {
  return TEXT_TYPES.has((row.file_type || '').toLowerCase())
}
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader title="产出管理" :desc="`共 ${pagination.total} 个产出文件 · 支持预览、历史对比、下载与删除`" />

    <FilterBar>
      <el-select
        v-model="filters.agent_id"
        class="lp__select"
        placeholder="来源 Agent"
        clearable
        @change="pagination.page = 1; load_outputs()"
      >
        <el-option
          v-for="option in agent_options()"
          :key="option.value"
          :label="option.label"
          :value="option.value"
        />
      </el-select>
      <el-select
        v-model="filters.file_type"
        class="lp__select lp__select--sm"
        placeholder="文件类型"
        clearable
        @change="pagination.page = 1; load_outputs()"
      >
        <el-option v-for="type in FILE_TYPES" :key="type" :label="type" :value="type" />
      </el-select>
      <el-button @click="reset_filters">重置</el-button>
      <template #end>
        <span class="lp__count num">{{ pagination.total }} 项</span>
      </template>
    </FilterBar>

    <div class="lp__content">
      <DataTable
        :loading="loading"
        :empty="!loading && !outputs.length"
        empty-title="还没有产出文件"
        empty-desc="Agent 执行任务并写文件后，产出会出现在这里"
        empty-action="去工作台"
        :on-empty-action="go_dashboard"
      >
        <el-table :data="outputs" row-key="id">
          <el-table-column label="类型" width="88">
            <template #default="{ row }">
              <span class="out-type" :data-type="row.file_type">{{ type_label(row.file_type) }}</span>
            </template>
          </el-table-column>

          <el-table-column label="文件名" min-width="280">
            <template #default="{ row }">
              <div class="out-name" :title="row.file_name">
                <FileName :name="row.file_name" />
              </div>
              <div class="out-no num">№ {{ row.id }}</div>
            </template>
          </el-table-column>

          <el-table-column label="来源" width="160">
            <template #default="{ row }">
              <span class="out-dim" :title="agent_label(row.agent_id)">{{ agent_label(row.agent_id) }}</span>
            </template>
          </el-table-column>

          <el-table-column label="任务" width="110">
            <template #default="{ row }">
              <RouterLink v-if="row.task_id" class="out-link num" :to="`/tasks/${row.task_id}`">
                #{{ row.task_id }}
              </RouterLink>
              <span v-else class="out-dim">—</span>
            </template>
          </el-table-column>

          <el-table-column label="运行" width="180">
            <template #default="{ row }">
              <div v-if="row.run_id" class="out-run">
                <span class="out-dim num" :title="row.run_id">run {{ output_run_short(row.run_id) }}</span>
                <span class="out-dim num">{{ output_step_label(row.step_order) }}</span>
              </div>
              <div v-else class="out-dim">—</div>
              <div class="out-dim out-tool" :title="output_tool_label(row.source_tool)">
                {{ output_tool_label(row.source_tool) }}
              </div>
            </template>
          </el-table-column>

          <el-table-column label="时间" width="150">
            <template #default="{ row }">
              <span class="out-dim" :title="row.created_at">
                {{ format_relative_time(row.created_at) }}
              </span>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="248" align="right">
            <template #default="{ row }">
              <div class="out-acts">
                <button type="button" class="act" @click="open_preview(row as OutputItem)">预览</button>
                <button
                  v-if="can_diff(row as OutputItem)"
                  type="button"
                  class="act"
                  title="与该文件的历史版本逐行对比"
                  @click="open_diff(row as OutputItem)"
                >
                  对比
                </button>
                <button type="button" class="act" @click="handle_download(row as OutputItem)">下载</button>
                <button
                  type="button"
                  class="act act--danger"
                  @click="handle_delete(row.id as number)"
                >
                  删除
                </button>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </DataTable>
    </div>

    <div class="lp__pager">
      <el-pagination
        v-model:current-page="pagination.page"
        v-model:page-size="pagination.size"
        :total="pagination.total"
        :page-sizes="[10, 20, 50]"
        layout="total, sizes, prev, pager, next"
        @current-change="load_outputs"
        @size-change="load_outputs"
      />
    </div>

    <OutputDiff :visible="diff_visible" :target="diff_target" @close="close_diff" />
    <OutputPreview
      :visible="preview_visible"
      :output="preview_output"
      @close="close_preview"
      @download="handle_download"
    />
  </div>
</template>

<style scoped>
/* ---------- 列表型骨架：标题区/筛选条由组件负责，这里只管内容与分页 ---------- */
.lp {
  padding: 0;
  gap: 0;
}

.lp__content {
  flex: 1;
  width: 100%;
  max-width: 1080px;
  margin: 0 auto;
  padding: 24px;
  min-height: 200px;
}

.lp__pager {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  width: 100%;
  max-width: 1080px;
  min-height: 56px;
  margin: 0 auto;
  padding: 0 24px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

/* 页码按钮 32×32 / 8px 圆角（覆盖全局 26px 档） */
.lp__pager :deep(.el-pagination .el-pager li),
.lp__pager :deep(.el-pagination .btn-prev),
.lp__pager :deep(.el-pagination .btn-next) {
  min-width: 32px;
  height: 32px;
  border-radius: var(--radius-md, 8px);
}

.lp__pager :deep(.el-pagination .el-pager li.is-active) {
  background: var(--accent, #ececec);
  border-color: transparent;
  color: var(--accent-contrast, #0d0d0d);
}

/* ---------- 筛选条控件 ---------- */
.lp__select {
  width: 180px;
}

.lp__select--sm {
  width: 140px;
}

.lp__count {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

/* ---------- 类型角标 ---------- */
.out-type {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 40px;
  height: 24px;
  padding: 0 6px;
  border: 1px solid currentColor;
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-3, #9b9b9b);
}

.out-type[data-type='pdf'] {
  color: var(--st-error);
}
.out-type[data-type='word'],
.out-type[data-type='doc'],
.out-type[data-type='docx'] {
  color: var(--st-done);
}
.out-type[data-type='excel'],
.out-type[data-type='xls'],
.out-type[data-type='xlsx'],
.out-type[data-type='csv'] {
  color: var(--st-running);
}
.out-type[data-type='json'] {
  color: var(--st-waiting);
}
.out-type[data-type='image'],
.out-type[data-type='img'],
.out-type[data-type='png'],
.out-type[data-type='jpg'] {
  color: var(--accent-text, #ececec);
}
.out-type[data-type='md'],
.out-type[data-type='txt'] {
  color: var(--text-2, #b4b4b4);
}

/* ---------- 文件名 / 元信息 ---------- */
.out-name {
  min-width: 0;
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.out-no {
  margin-top: 2px;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-4, #7a7a7a);
  font-variant-numeric: tabular-nums;
}

/* ---------- 运行 lineage（D1-2：run 短码 / step / tool；旧行「—」） ---------- */
.out-run {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}

.out-tool {
  margin-top: 2px;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
}

.out-dim {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.out-link {
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  border-bottom: 1px solid transparent;
}

.out-link:hover {
  color: var(--text, #ececec);
  border-bottom-color: var(--border-strong, rgba(255, 255, 255, 0.16));
}

/* ---------- 行内操作 ---------- */
.out-acts {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 2px;
}

.act {
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid transparent;
  background: transparent;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  transition:
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    color var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease);
}

.act:hover {
  background: var(--surface-3, #303030);
  border-color: var(--border, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}

.act--danger:hover {
  background: var(--st-error-tint);
  border-color: color-mix(in srgb, var(--st-error) 40%, transparent);
  color: var(--st-error);
}

@media (prefers-reduced-motion: reduce) {
  .act {
    transition: none;
  }
}
</style>