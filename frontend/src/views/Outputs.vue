<script setup lang="ts">
/**
 * 本文件用途：产出管理（产出文件列表、按类型/来源分类、下载、软删除）。
 * 依据契约：scaffold_spec.md 第 9 节 Outputs + contracts/openapi/java-api.yaml 第九节 output
 * 主要责任：分页展示产出记录、按 Agent 与文件类型过滤、软删除文件记录。
 */
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useAgentStore } from '@/stores/agent'
import { deleteOutput, listOutputs, type OutputItem } from '@/api/resource'
import { format_relative_time } from '@/utils/format'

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
  await Promise.all([
    agent_store.fetchAgents().catch(() => undefined),
    load_outputs()
  ])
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
    // 统一错误提示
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

/** 文件类型 → 图标位缩写（卡片左侧色块里的文字） */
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

/** TODO(P1)：下载动作需与后端确认产出文件的静态资源路径（契约未提供下载接口），当前不拼假 URL。 */
function handle_download(row: OutputItem): void {
  ElMessage.info(`下载通道待后端确认：${row.file_path}`)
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
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">产出管理</h2>
        <p class="verbot-page__subtitle">共 {{ pagination.total }} 个产出文件</p>
      </div>
      <div class="verbot-page__actions">
        <el-select
          v-model="filters.agent_id"
          placeholder="来源 Agent"
          clearable
          style="width: 180px"
          @change="load_outputs"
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
          placeholder="文件类型"
          clearable
          style="width: 150px"
          @change="load_outputs"
        >
          <el-option v-for="type in FILE_TYPES" :key="type" :label="type" :value="type" />
        </el-select>
        <el-button @click="reset_filters">重置</el-button>
      </div>
    </div>

    <!-- 产出清单：图纸式记录（类型角标 + 引线 + 字段 + 操作） -->
    <div class="out-ledger">
      <Skeleton v-if="loading" type="list" :rows="4" />
      <EmptyState
        v-else-if="!outputs.length"
        mark="▤"
        title="还没有产出文件"
        desc="Agent 执行任务并写文件后，产出会出现在这里"
        action-label="去工作台"
        :on-action="() => router.push('/dashboard')"
      />
      <template v-else>

      <article
        v-for="(row, idx) in outputs"
        :key="row.id"
        class="out-row anim-fade-only"
        :style="{ animationDelay: `${Math.min(idx, 10) * 24}ms` }"
      >
        <div class="out-row__mark" aria-hidden="true">
          <span class="out-row__type" :data-type="row.file_type">{{ type_label(row.file_type) }}</span>
          <span class="leader" />
        </div>

        <div class="out-row__body">
          <div class="out-row__name" :title="row.file_name">{{ row.file_name }}</div>
          <div class="out-row__meta">
            <span>{{ agent_label(row.agent_id) }}</span>
            <span class="out-row__sep">·</span>
            <span :title="row.created_at">{{ format_relative_time(row.created_at) }}</span>
            <span class="out-row__sep">·</span>
            <span class="out-row__no">№ {{ row.id }}</span>
          </div>
        </div>

        <div class="out-row__acts">
          <button v-ripple type="button" class="out-row__act" @click="open_preview(row as OutputItem)">
            预览
          </button>
          <button
            v-if="can_diff(row as OutputItem)"
            v-ripple
            type="button"
            class="out-row__act"
            title="与该文件的历史版本逐行对比"
            @click="open_diff(row as OutputItem)"
          >
            对比
          </button>
          <button v-ripple type="button" class="out-row__act" @click="handle_download(row as OutputItem)">
            下载
          </button>
          <button
            v-ripple
            type="button"
            class="out-row__act out-row__act--danger"
            @click="handle_delete(row.id)"
          >
            删除
          </button>
        </div>
      </article>
      </template>
    </div>

    <el-pagination
      v-model:current-page="pagination.page"
      v-model:page-size="pagination.size"
      :total="pagination.total"
      :page-sizes="[10, 20, 50]"
      layout="total, sizes, prev, pager, next"
      @current-change="load_outputs"
      @size-change="load_outputs"
    />
    <OutputDiff
      :visible="diff_visible"
      :target="diff_target"
      @close="close_diff"
    />

    <OutputPreview
      :visible="preview_visible"
      :output="preview_output"
      @close="close_preview"
      @download="handle_download"
    />
  </div>
</template>

<style scoped>
/* ============ 产出清单（图纸式记录） ============ */
/*
 * 与任务页同一套结构：左侧是类型角标（代替编号圆，因为文件的身份就是类型），
 * 一条发丝引线连到文件名，右侧是操作。行间只有一条发丝线，没有外框。
 */
.out-ledger {
  border-top: 1px solid var(--border-strong);
  min-height: 120px;
}

.out-row {
  display: grid;
  grid-template-columns: 60px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--sp-4);
  padding: var(--sp-3) var(--sp-2) var(--sp-3) 0;
  border-bottom: 1px solid var(--border);
  transition: background var(--dur-fast) var(--ease-out);
}
.out-row:hover {
  background: var(--surface-2);
}

/* 类型角标 + 引线 */
.out-row__mark {
  display: flex;
  align-items: center;
}
.out-row__type {
  flex: none;
  width: 40px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-sm);
  border: 1px solid color-mix(in srgb, currentColor 34%, transparent);
  font-family: var(--font-cond);
  font-size: var(--fs-micro);
  font-weight: var(--fw-bold);
  letter-spacing: 0.1em;
  color: var(--text-3);
}
.out-row__mark .leader {
  flex: 1;
  height: 1px;
  background: var(--border-strong);
}
.out-row:hover .leader {
  animation: leader-draw 300ms var(--ease-out) both;
  background: var(--accent);
}

/* 类型色：只用文字与描边，双主题都成立 */
.out-row__type[data-type='pdf'] {
  color: var(--st-error);
}
.out-row__type[data-type='word'],
.out-row__type[data-type='doc'],
.out-row__type[data-type='docx'] {
  color: var(--st-done);
}
.out-row__type[data-type='excel'],
.out-row__type[data-type='xls'],
.out-row__type[data-type='xlsx'],
.out-row__type[data-type='csv'] {
  color: var(--st-running);
}
.out-row__type[data-type='json'] {
  color: var(--st-waiting);
}
.out-row__type[data-type='image'],
.out-row__type[data-type='img'],
.out-row__type[data-type='png'],
.out-row__type[data-type='jpg'] {
  color: var(--accent);
}
.out-row__type[data-type='md'],
.out-row__type[data-type='txt'] {
  color: var(--text-2);
}

.out-row__body {
  min-width: 0;
}
.out-row__name {
  font-size: var(--fs-md);
  font-weight: var(--fw-medium);
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.out-row__meta {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  margin-top: var(--sp-1);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-3);
  white-space: nowrap;
  overflow: hidden;
}
.out-row__sep,
.out-row__no {
  color: var(--text-4);
}

/* 操作：默认收着，悬停整行显现。0.6 是下限 —— 再低白底上就读不出了 */
.out-row__acts {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
  flex: none;
  opacity: 0.6;
  transition: opacity var(--dur-mid) var(--ease-out);
}
.out-row:hover .out-row__acts,
.out-row:focus-within .out-row__acts {
  opacity: 1;
}
.out-row__act {
  padding: var(--sp-1) var(--sp-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  font-size: var(--fs-xs);
  color: var(--text-3);
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.out-row__act:hover {
  background: var(--surface-3);
  color: var(--text);
  border-color: var(--border-strong);
}
.out-row__act--danger:hover {
  background: var(--st-error-tint);
  color: var(--st-error);
  border-color: color-mix(in srgb, var(--st-error) 40%, transparent);
}

/* 空态 */
.out-ledger__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-10) var(--sp-4);
}
.out-ledger__empty-mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.out-ledger__empty-title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text-2);
}
.out-ledger__empty-desc {
  margin: 0;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3);
}
</style>