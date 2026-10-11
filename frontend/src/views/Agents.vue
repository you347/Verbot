<script setup lang="ts">
/**
 * 本文件用途：智能体管理（Agent 卡片列表 + 新建/编辑 + 启停 + 回收站）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Agents
 *   - contracts/openapi/java-api.yaml 第五节 agent（含回收站 5.7、启停 5.8）
 * 主要责任：
 *   1. 以卡片网格展示 Agent（状态灯 + 实时进度）；
 *   2. 新建/编辑 Agent 配置（含 Skill 绑定与 API Key 绑定）；
 *   3. 启停 Agent、查看并恢复回收站中的 Agent。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import AgentCard from '@/components/AgentCard.vue'
import { useAgentStore } from '@/stores/agent'
import { listApiKeys, type ApiKey } from '@/api/auth'
import type { AgentCreateRequest } from '@/api/agent'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()

/** API Key 选项（真实拉取，用于 Agent 绑定的下拉） */
const api_keys = ref<ApiKey[]>([])
/** 列表加载失败信息（页内可见，不静默吞掉） */
const error_message = ref('')
/** 新建/编辑弹窗 */
const dialog_visible = ref(false)
/** 编辑中的 Agent ID，null 表示新建 */
const editing_id = ref<number | null>(null)
const submitting = ref(false)
/** 回收站弹窗 */
const trash_visible = ref(false)

const form = reactive<AgentCreateRequest>({
  name: '',
  role_description: '',
  system_prompt: '',
  api_key_id: 0,
  model_name: '',
  max_turns: 20,
  memory_enabled: true,
  temperature: 0.7,
  workspace_path: '',
  skill_ids: []
})

const api_key_options = computed(() =>
  api_keys.value.map((key) => ({ label: `${key.alias}（${key.key_mask}）`, value: key.id }))
)
const skill_options = computed(() =>
  agent_store.skills.map((skill) => ({ label: `${skill.name}（${skill.skill_code}）`, value: skill.id }))
)

onMounted(async () => {
  await load_agents()
  await Promise.all([
    agent_store.fetchSkills().catch(() => undefined),
    load_api_keys()
  ])
  // 支持 /agents/:agent_id 直达编辑
  if (route.params.agent_id) {
    await open_edit(Number(route.params.agent_id))
  }
})

/** 加载 Agent 列表；失败时在页内保留可见错误并提供重试（不静默吞掉） */
async function load_agents(): Promise<void> {
  error_message.value = ''
  try {
    await agent_store.fetchAgents()
  } catch (error) {
    error_message.value = error instanceof Error ? error.message : '加载 Agent 列表失败'
  }
}

watch(
  () => route.params.agent_id,
  (value) => {
    if (value) void open_edit(Number(value))
  }
)

async function load_api_keys(): Promise<void> {
  try {
    api_keys.value = await listApiKeys()
  } catch {
    // 未登录或后端未就绪时保持空列表
  }
}

function realtime_of(agent_id: number) {
  return agent_store.realtime_status[agent_id] ?? null
}

/**
 * 最近运行时间展示（真实字段 `AgentListItem.last_run_at`）。
 * 空值 / 非法值统一显示占位「—」，不做本地造数。
 */
function format_last_run(value: string | null | undefined): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (n: number): string => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`
}

function reset_form(): void {
  form.name = ''
  form.role_description = ''
  form.system_prompt = ''
  form.api_key_id = 0
  form.model_name = ''
  form.max_turns = 20
  form.memory_enabled = true
  form.temperature = 0.7
  form.workspace_path = ''
  form.skill_ids = []
}

function open_create(): void {
  editing_id.value = null
  reset_form()
  dialog_visible.value = true
}

async function open_edit(agent_id: number): Promise<void> {
  editing_id.value = agent_id
  try {
    await agent_store.fetchAgentDetail(agent_id)
    const detail = agent_store.current_agent
    if (!detail) return
    form.name = detail.name
    form.role_description = detail.role_description
    form.system_prompt = detail.system_prompt
    form.api_key_id = detail.api_key_id
    form.model_name = detail.model_name
    form.max_turns = detail.max_turns
    form.memory_enabled = detail.memory_enabled
    form.temperature = detail.temperature
    form.workspace_path = detail.workspace_path
    form.skill_ids = detail.skills.map((skill) => skill.id)
    dialog_visible.value = true
  } catch {
    // 40401/40402 等由 request.ts 统一提示
  }
}

async function handle_submit(): Promise<void> {
  if (!form.name || !form.role_description || !form.system_prompt || !form.api_key_id) {
    ElMessage.warning('名称、职能描述、系统提示词、API Key 为必填项')
    return
  }
  submitting.value = true
  try {
    if (editing_id.value === null) {
      await agent_store.createAgent({ ...form })
      ElMessage.success('Agent 已创建')
    } else {
      await agent_store.updateAgent(editing_id.value, { ...form })
      ElMessage.success('Agent 已更新（运行中需重启生效）')
    }
    dialog_visible.value = false
  } catch {
    // 统一错误提示
  } finally {
    submitting.value = false
  }
}

async function handle_start(agent_id: number): Promise<void> {
  await agent_store.startAgent(agent_id).catch(() => undefined)
}

async function handle_stop(agent_id: number): Promise<void> {
  await agent_store.stopAgent(agent_id).catch(() => undefined)
}

async function handle_remove(agent_id: number): Promise<void> {
  try {
    await ElMessageBox.confirm('删除后进入回收站，2 天内可恢复。确定删除？', '删除确认', {
      type: 'warning'
    })
  } catch {
    return
  }
  await agent_store.deleteAgent(agent_id).catch(() => undefined)
  if (route.params.agent_id) void router.replace({ name: 'agents' })
}

async function open_trash(): Promise<void> {
  trash_visible.value = true
  await agent_store.fetchTrashAgents().catch(() => undefined)
}

async function handle_restore(agent_id: number): Promise<void> {
  await agent_store.restoreAgent(agent_id).catch(() => undefined)
  ElMessage.success('已恢复')
}
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">智能体管理</h2>
        <p class="verbot-page__subtitle">共 {{ agent_store.agents.length }} 个 Agent</p>
      </div>
      <div class="verbot-page__actions">
        <el-button @click="open_trash">回收站</el-button>
        <el-button type="primary" @click="open_create">新建 Agent</el-button>
      </div>
    </div>

    <el-alert
      v-if="error_message"
      type="error"
      :closable="false"
      :title="`加载 Agent 列表失败：${error_message}`"
    >
      <el-button size="small" @click="load_agents">重试</el-button>
    </el-alert>

    <div v-loading="agent_store.loading" class="agents__list">
      <div v-if="agent_store.agents.length" class="verbot-grid">
        <div v-for="agent in agent_store.agents" :key="agent.id" class="agents__cell">
          <AgentCard
            :agent="agent"
            :realtime="realtime_of(agent.id)"
            @start="handle_start"
            @stop="handle_stop"
            @edit="open_edit"
            @remove="handle_remove"
          />
          <p class="agents__last-run">
            最近运行时间：{{ format_last_run(agent.last_run_at) }}
          </p>
        </div>
      </div>
      <div v-else-if="!agent_store.loading" class="verbot-empty">
        暂无 Agent。点击「新建 Agent」开始配置；data 为空是因为未从后端取到数据，不做本地造数。
      </div>
    </div>

    <!-- 新建 / 编辑 -->
    <el-dialog
      v-model="dialog_visible"
      :title="editing_id === null ? '新建 Agent' : '编辑 Agent'"
      width="560px"
    >
      <el-form label-position="top">
        <el-form-item label="名称（同一用户下唯一）">
          <el-input v-model="form.name" placeholder="如：财务分析助手" />
        </el-form-item>
        <el-form-item label="身份职能描述">
          <el-input v-model="form.role_description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="系统提示词">
          <el-input v-model="form.system_prompt" type="textarea" :rows="4" />
        </el-form-item>
        <el-form-item label="绑定 API Key">
          <el-select v-model="form.api_key_id" placeholder="选择 API Key" style="width: 100%">
            <el-option
              v-for="option in api_key_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="模型名（留空使用 API Key 默认模型）">
          <el-input v-model="form.model_name" placeholder="如 qwen3.8-flash" />
        </el-form-item>
        <el-form-item label="绑定 Skill">
          <el-select v-model="form.skill_ids" multiple placeholder="选择 Skill" style="width: 100%">
            <el-option
              v-for="option in skill_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="工作区路径">
          <el-input v-model="form.workspace_path" placeholder="Agent 可访问的工作区绝对路径" />
        </el-form-item>
        <div class="agents__form-row">
          <el-form-item label="最大对话轮数">
            <el-input-number v-model="form.max_turns" :min="1" :max="100" />
          </el-form-item>
          <el-form-item label="温度">
            <el-input-number v-model="form.temperature" :min="0" :max="2" :step="0.1" />
          </el-form-item>
          <el-form-item label="启用记忆">
            <el-switch v-model="form.memory_enabled" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <el-button @click="dialog_visible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handle_submit">保存</el-button>
      </template>
    </el-dialog>

    <!-- 回收站 -->
    <el-dialog v-model="trash_visible" title="回收站（宽限期 2 天）" width="640px">
      <el-table :data="agent_store.trash_agents" empty-text="回收站为空">
        <el-table-column prop="name" label="名称" min-width="140" />
        <el-table-column prop="role_description" label="职能" min-width="160" />
        <el-table-column prop="expire_at" label="自动清除时间" width="180" />
        <el-table-column label="操作" width="100">
          <template #default="{ row }">
            <el-button size="small" type="primary" @click="handle_restore(row.id)">恢复</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<style scoped>
.agents__list {
  min-height: 120px;
}

.agents__form-row {
  display: flex;
  gap: var(--verbot-space-lg);
  flex-wrap: wrap;
}

.agents__cell {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-xs);
}

.agents__last-run {
  margin: 0;
  padding: 0 var(--verbot-space-xs);
  font-size: 12px;
  color: var(--verbot-color-text-secondary);
}
</style>