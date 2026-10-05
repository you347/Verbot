<script setup lang="ts">
/**
 * 本文件用途：产出管理（产出文件列表、按类型/来源分类、下载、软删除）。
 * 依据契约：scaffold_spec.md 第 9 节 Outputs + contracts/openapi/java-api.yaml 第九节 output
 * 主要责任：分页展示产出记录、按 Agent 与文件类型过滤、软删除文件记录。
 */
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useAgentStore } from '@/stores/agent'
import { deleteOutput, listOutputs, type OutputItem } from '@/api/resource'

const agent_store = useAgentStore()

const outputs = ref<OutputItem[]>([])
const loading = ref(false)
const pagination = reactive({ page: 1, size: 20, total: 0 })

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

    <el-table :data="outputs" v-loading="loading" style="width: 100%" empty-text="暂无产出文件">
      <el-table-column prop="file_name" label="文件名" min-width="220" />
      <el-table-column prop="file_type" label="类型" width="100">
        <template #default="{ row }">
          <el-tag size="small" effect="plain">{{ row.file_type }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="来源 Agent" width="160">
        <template #default="{ row }">
          {{ agent_store.agentNameMap[row.agent_id] || (row.agent_id ? `#${row.agent_id}` : '—') }}
        </template>
      </el-table-column>
      <el-table-column prop="created_at" label="生成时间" width="180" />
      <el-table-column label="操作" width="180">
        <template #default="{ row }">
          <el-button size="small" @click="handle_download(row as OutputItem)">下载</el-button>
          <el-button size="small" type="danger" plain @click="handle_delete(row.id)">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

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
</template>

<style scoped></style>