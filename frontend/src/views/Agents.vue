<script setup lang="ts">
/**
 * 本文件用途：智能体管理（卡片墙 + 统计行 + 内置 Skill + 新建/详情弹窗）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Agents
 *   - contracts/openapi/java-api.yaml 第五节 agent / 第六节 skill（只读）
 * 形态：列表型（52 标题区 + 48 筛选条 + max 1080 内容区 + 56 分页）
 *
 * 字段现实（2026-10-28）：
 *   AgentListItem 只有 id / name / role_description / status / last_run_at / is_deleted /
 *   memory_enabled / created_at —— **没有「技能数」**。因此本页不再为了技能数逐条调详情接口，
 *   卡片只展示列表项真实字段 + WebSocket 实时快照。
 * 数据真实性铁律：能取到的用真实值，无后端来源的指标显示「—」并给出解释，绝不本地造数。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AgentCard from '@/components/AgentCard.vue'
import AgentAvatar from '@/components/effects/AgentAvatar.vue'
import {
  AGENT_AVATAR_TYPES,
  is_agent_avatar_type,
  type AgentAvatarType
} from '@/components/effects/agentAvatarTypes'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import MultiAgentPanel from '@/components/MultiAgentPanel.vue'
import WorkspacePicker from '@/components/WorkspacePicker.vue'
import { is_desktop } from '@/api/desktop'
import { pick_directory_native } from '@/api/folderPicker'
import { resolveWorkspace } from '@/api/workspace'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'
import SwitchHost from '@/components/ui/SwitchHost.vue'
import { useAgentStore } from '@/stores/agent'
import { useModelStore } from '@/stores/model'
import { listApiKeys, type ApiKey } from '@/api/auth'
import {
  draftAgent,
  type AgentCreateRequest,
  type AgentDraftData,
  type AgentDraftDefinition,
  type AgentRealtimeStatus
} from '@/api/agent'
import { listTasks } from '@/api/task'
import { listOutputs } from '@/api/resource'
import { listMcpServers, type McpServerItem } from '@/api/mcp'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()
const model_store = useModelStore()

/** API Key 列表（真实拉取，供创建表单下拉） */
const api_keys = ref<ApiKey[]>([])
/** 列表加载失败信息（页内可见，不静默吞掉） */
const agents_error = ref('')
/** 内置 Skill 加载态与失败信息（页内可见） */
const skills_loading = ref(false)
const skills_error = ref('')
/** MCP 服务器目录（编辑弹窗勾选；全局管理在 设置 → MCP 与集成） */
const mcp_servers = ref<McpServerItem[]>([])

/** 筛选 / 排序（全部基于真实字段，不引入不存在的度量） */
const keyword = ref('')
const memory_filter = ref<'all' | 'on' | 'off'>('all')
const sort_by = ref<'recent' | 'name'>('recent')

/** 本地分页（Agent 列表接口不分页；只切真实数组，不造数据） */
const page = ref(1)
const PAGE_SIZE = 20

/**
 * 统计指标（仅保留有真实后端来源的项，其余为 null → 展示「—」）：
 *   - tasks：GET /api/v1/tasks 的 total（累计执行任务）；
 *   - outputs：GET /api/v1/outputs 的 total（产出文件）。
 */
const stats = reactive<{ tasks: number | null; outputs: number | null }>({
  tasks: null,
  outputs: null
})

/** 新建/编辑弹窗 */
const dialog_visible = ref(false)
/** 编辑中的 Agent ID，null 表示新建 */
const editing_id = ref<number | null>(null)
const submitting = ref(false)

/* --- 自然语言生成草稿（M1-B，仅新建时使用） --- */
const draft_description = ref('')
const drafting = ref(false)
const draft_result = ref<AgentDraftData | null>(null)
const draft_error = ref('')
const capability_contract_text = ref('')
const comm_permissions_text = ref('')

/** 工作区目录树选择器显隐 */
const ws_picker_open = ref(false)

/** 桌面端打开系统文件夹选择器；浏览器端回退目录树 */
async function pick_agent_workspace(): Promise<void> {
  if (is_desktop()) {
    const native = await pick_directory_native('选择工作文件夹')
    if (!native.ok) {
      ElMessage.error('系统文件夹选择器不可用，请重启桌面端后重试')
      return
    }
    if (!native.path) return
    try {
      const resolved = await resolveWorkspace(native.path)
      form.workspace_path = resolved?.normalized_path || native.path
    } catch (error) {
      ElMessage.error(error instanceof Error ? error.message : '文件夹路径校验失败')
    }
    return
  }
  ws_picker_open.value = true
}

const form = reactive<AgentCreateRequest>({
  name: '',
  role_description: '',
  system_prompt: '',
  api_key_id: 0,
  model_id: null,
  model_name: '',
  max_turns: 20,
  avatar_type: null,
  avatar_color: null,
  memory_enabled: true,
  temperature: 0.7,
  workspace_path: '',
  tool_ids: [],
  skill_ids: [],
  mcp_server_ids: [],
  capability_tags: []
})

/** 表单头像体型（非法存量值回退稳定派生） */
const form_avatar_type = computed<AgentAvatarType | null>(() =>
  is_agent_avatar_type(form.avatar_type) ? form.avatar_type : null
)

/* -------------------------------------------------------------------------- */
/* 派生展示                                                                   */
/* -------------------------------------------------------------------------- */

/** 运行中数量（真实：列表 status 为 running / waiting_input 的条数） */
const running_count = computed(
  () =>
    agent_store.agents.filter(
      (agent) => agent.status === 'running' || agent.status === 'waiting_input'
    ).length
)

/** 统计卡定义：有真实来源给真实值，无来源显「—」并解释 */
interface StatItem {
  label: string
  value: string
  note: string
}
const stat_items = computed<StatItem[]>(() => [
  {
    label: '累计执行任务',
    value: stats.tasks === null ? '—' : String(stats.tasks),
    note: stats.tasks === null ? '后端未返回任务总数' : '来源 /api/v1/tasks 的 total'
  },
  {
    label: '任务成功率',
    value: '—',
    note: '后端暂无成功率统计来源，不编造'
  },
  {
    label: '平均任务耗时',
    value: '—',
    note: '后端暂无耗时统计来源，不编造'
  },
  {
    label: '产出文件',
    value: stats.outputs === null ? '—' : String(stats.outputs),
    note: stats.outputs === null ? '后端未返回产出总数' : '来源 /api/v1/outputs 的 total'
  }
])

/** 过滤 + 排序（只用列表项真实字段） */
const filtered_agents = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  const rows = agent_store.agents.filter((agent) => {
    if (memory_filter.value === 'on' && !agent.memory_enabled) return false
    if (memory_filter.value === 'off' && agent.memory_enabled) return false
    if (!kw) return true
    return [agent.name, agent.role_description].some((t) =>
      String(t ?? '').toLowerCase().includes(kw)
    )
  })
  return [...rows].sort((a, b) => {
    if (sort_by.value === 'name') return a.name.localeCompare(b.name, 'zh-Hans-CN')
    const at = a.last_run_at ? Date.parse(a.last_run_at) : 0
    const bt = b.last_run_at ? Date.parse(b.last_run_at) : 0
    return bt - at
  })
})

const paged_agents = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE
  return filtered_agents.value.slice(start, start + PAGE_SIZE)
})

watch([keyword, memory_filter, sort_by], () => {
  page.value = 1
})

/** 创建表单：API Key 下拉选项 */
const api_key_options = computed(() =>
  api_keys.value.map((key) => ({ label: `${key.alias}（${key.key_mask}）`, value: key.id }))
)
/** 创建表单：工具下拉选项（全部启用工具） */
const tool_options = computed(() =>
  agent_store.tools.map((tool) => ({
    label: `${tool.name}（${tool.tool_code}）· ${tool.risk_level || 'medium'}`,
    value: tool.id
  }))
)

/**
 * 创建/编辑表单：模型下拉（已添加模型）。
 * 停用模型不可选；若当前 Agent 绑定的模型已停用，保留一行只读展示，提示重新选择。
 */
const model_options = computed(() => {
  const rows = model_store.models.map((model) => ({
    value: model.id,
    label: `${model.display_name}（${model.model_name}）${model.is_active ? '' : ' · 已停用'}`,
    disabled: !model.is_active
  }))
  if (form.model_id != null && !rows.some((row) => row.value === form.model_id)) {
    rows.unshift({
      value: form.model_id,
      label: `模型 #${form.model_id}（不可用，请重新选择）`,
      disabled: true
    })
  }
  return rows
})

/** 旧 Agent 没有 model_id：如实提示需重新选择，不伪造已绑定 */
const legacy_model_hint = computed(() => form.model_id == null && !!form.model_name)

/** 选模型时同步归属 Key（后端仍会以模型归属为准，这里只保持表单一致） */
watch(
  () => form.model_id,
  (model_id) => {
    if (model_id == null) return
    const model = model_store.models.find((item) => item.id === model_id)
    if (model) form.api_key_id = model.api_key_id
  }
)

/** 创建表单：工作流技能下拉选项 */
const skill_options = computed(() =>
  agent_store.skills.map((skill) => ({ label: `${skill.name}（${skill.skill_code}）`, value: skill.id }))
)

/** 编辑表单：MCP 服务器多选（仅启用项可选；已绑定但停用的仍回显） */
const mcp_options = computed(() =>
  mcp_servers.value.map((server) => ({
    label: `${server.name}${server.enabled ? '' : ' · 已停用'}`,
    value: server.id,
    disabled: !server.enabled
  }))
)

/* -------------------------------------------------------------------------- */
/* 数据加载                                                                   */
/* -------------------------------------------------------------------------- */

onMounted(async () => {
  await load_agents()
  load_tools()
  load_skills()
  load_api_keys()
  load_models()
  load_mcp_servers()
  load_stats()
  // 支持 /agents/:agent_id 直达详情（复用既有 agent_detail 路由）
  if (route.params.agent_id) {
    await open_detail(Number(route.params.agent_id))
  }
})

/** 加载 Agent 列表；失败时页内可见并支持重试 */
async function load_agents(): Promise<void> {
  agents_error.value = ''
  try {
    await agent_store.fetchAgents()
  } catch (error) {
    agents_error.value = error instanceof Error ? error.message : '加载 Agent 列表失败'
  }
}

/** 加载原子工具目录（真实接口） */
async function load_tools(): Promise<void> {
  try {
    await agent_store.fetchTools()
    // 新建表单默认绑定全部启用工具
    if (editing_id.value === null) {
      form.tool_ids = agent_store.tools.filter((tool) => tool.is_active).map((tool) => tool.id)
    }
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '加载工具目录失败')
  }
}

/** 加载工作流技能目录（真实接口） */
async function load_skills(): Promise<void> {
  skills_error.value = ''
  skills_loading.value = true
  try {
    await agent_store.fetchSkills()
  } catch (error) {
    skills_error.value = error instanceof Error ? error.message : '加载内置 Skill 失败'
  } finally {
    skills_loading.value = false
  }
}

/** 加载 API Key 列表（供创建表单） */
async function load_api_keys(): Promise<void> {
  try {
    api_keys.value = await listApiKeys()
  } catch {
    // 保持空列表，下拉为空
  }
}

/** 加载模型列表（含停用项：编辑旧 Agent 时需回显当前绑定，停用项在选项中禁选） */
async function load_models(): Promise<void> {
  try {
    await model_store.fetchModels(true)
  } catch {
    // 保持空列表；保存时后端仍会校验模型归属
  }
}

/** 加载 MCP 服务器目录（供编辑弹窗勾选；失败不阻塞页面） */
async function load_mcp_servers(): Promise<void> {
  try {
    mcp_servers.value = await listMcpServers(true)
  } catch {
    mcp_servers.value = []
  }
}

/** 加载统计：仅累计任务数与产出数为真实值，失败置 null（展示「—」） */
async function load_stats(): Promise<void> {
  const [tasks_result, outputs_result] = await Promise.allSettled([
    listTasks({ page: 1, size: 1 }),
    listOutputs({ page: 1, size: 1 })
  ])
  stats.tasks = tasks_result.status === 'fulfilled' ? tasks_result.value.total : null
  stats.outputs = outputs_result.status === 'fulfilled' ? outputs_result.value.total : null
}

/* -------------------------------------------------------------------------- */
/* 交互                                                                       */
/* -------------------------------------------------------------------------- */

/** 实时状态快照 */
function realtime_of(agent_id: number): AgentRealtimeStatus | null {
  return agent_store.realtime_status[agent_id] ?? null
}

/** 点击卡片：跳既有 agent_detail 路由（本页不新建抽屉） */
function handle_open_card(agent_id: number): void {
  void router.push({ name: 'agent_detail', params: { agent_id } })
}

watch(
  () => route.params.agent_id,
  (value) => {
    if (value) void open_detail(Number(value))
  }
)

function reset_filters(): void {
  keyword.value = ''
  memory_filter.value = 'all'
  sort_by.value = 'recent'
  page.value = 1
}

function reset_form(): void {
  form.name = ''
  form.role_description = ''
  form.system_prompt = ''
  form.api_key_id = 0
  form.model_id = null
  form.model_name = ''
  form.max_turns = 20
  form.avatar_type = null
  form.avatar_color = null
  form.memory_enabled = true
  form.temperature = 0.7
  form.workspace_path = ''
  form.tool_ids = agent_store.tools.filter((tool) => tool.is_active).map((tool) => tool.id)
  form.skill_ids = []
  form.mcp_server_ids = []
  form.capability_tags = []
}

/** 重置「自然语言生成草稿」相关状态 */
function reset_draft_state(): void {
  draft_description.value = ''
  drafting.value = false
  draft_result.value = null
  draft_error.value = ''
  capability_contract_text.value = ''
  comm_permissions_text.value = ''
}

/** 打开「创建 Agent」弹窗（从自然语言草稿开始） */
function open_create(): void {
  editing_id.value = null
  reset_form()
  reset_draft_state()
  dialog_visible.value = true
}

/** 「从模板创建」：无后端模板接口来源，如实说明，不编造模板数据 */
function handle_template(): void {
  ElMessage.info('模板创建需后端模板接口，当前版本未提供；请使用「+ 创建 Agent」。')
}

/** 打开详情 / 编辑（复用既有详情路由约定；深链 /agents/:id 也走这里） */
async function open_detail(agent_id: number): Promise<void> {
  editing_id.value = agent_id
  try {
    await agent_store.fetchAgentDetail(agent_id)
    const detail = agent_store.current_agent
    if (!detail) return
    form.name = detail.name
    form.role_description = detail.role_description
    form.system_prompt = detail.system_prompt
    form.api_key_id = detail.api_key_id
    form.model_id = detail.model_id ?? null
    form.model_name = detail.model_name
    form.max_turns = detail.max_turns
    form.avatar_type = is_agent_avatar_type(detail.avatar_type) ? detail.avatar_type : null
    form.avatar_color = detail.avatar_color ?? null
    form.memory_enabled = detail.memory_enabled
    form.temperature = detail.temperature
    form.workspace_path = detail.workspace_path
    form.tool_ids = detail.tools.map((tool) => tool.id)
    form.skill_ids = detail.skills.map((skill) => skill.id)
    form.mcp_server_ids = detail.mcp_server_ids ?? []
    form.capability_tags = detail.capability_tags ?? []
    capability_contract_text.value = detail.capability_contract
      ? JSON.stringify(detail.capability_contract, null, 2)
      : ''
    comm_permissions_text.value = detail.comm_permissions
      ? JSON.stringify(detail.comm_permissions, null, 2)
      : ''
    draft_result.value = null
    dialog_visible.value = true
  } catch {
    // 40401/40402 等由 request.ts 统一提示
  }
}

/* -------------------------------------------------------------------------- */
/* 自然语言草稿（M1-B：预览 → 编辑 → 保存，不强制接受 LLM 结果）             */
/* -------------------------------------------------------------------------- */

/** 调用草稿接口；成功后把结构化定义回填表单，用户可自由编辑或忽略 */
async function handle_generate_draft(): Promise<void> {
  const description = draft_description.value.trim()
  if (!description) {
    ElMessage.warning('请先输入对 Agent 的自然语言描述')
    return
  }
  drafting.value = true
  draft_error.value = ''
  try {
    const data = await draftAgent({ description })
    draft_result.value = data
    apply_draft(data.draft)
    if (data.fallback) {
      ElMessage.warning('LLM 未返回稳定结果，已生成兜底草稿，请核对并编辑后再保存')
    } else {
      ElMessage.success('已生成结构化定义草稿，请预览并编辑后保存')
    }
  } catch (error) {
    draft_error.value = error instanceof Error ? error.message : '生成草稿失败'
  } finally {
    drafting.value = false
  }
}

/** 「跳过」：不使用草稿，直接手动填写（不强制接受 LLM 结果） */
function handle_skip_draft(): void {
  reset_draft_state()
}

/** 把草稿结构化定义回填到可编辑表单（持久化字段 + 能力契约/通信权限 JSON） */
function apply_draft(draft: AgentDraftDefinition): void {
  if (draft.name) form.name = draft.name
  if (draft.duty) form.role_description = draft.duty
  form.capability_tags = Array.isArray(draft.capabilities) ? [...draft.capabilities] : []
  if (draft.memory_scope) form.memory_enabled = draft.memory_scope !== 'none'
  capability_contract_text.value = draft.io_schema
    ? JSON.stringify(draft.io_schema, null, 2)
    : ''
  comm_permissions_text.value =
    draft.comm_permissions && Object.keys(draft.comm_permissions).length
      ? JSON.stringify(draft.comm_permissions, null, 2)
      : ''
}

/** 解析可选的 JSON 对象文本；空文本视为「不设置」，非法则提示并返回 ok=false */
function parse_json_object(
  text: string,
  label: string
): { ok: boolean; value?: Record<string, unknown> } {
  const trimmed = text.trim()
  if (!trimmed) {
    return { ok: true }
  }
  try {
    const value = JSON.parse(trimmed)
    if (value && typeof value === 'object' && !Array.isArray(value)) {
      return { ok: true, value: value as Record<string, unknown> }
    }
    ElMessage.warning(`${label}需为 JSON 对象`)
    return { ok: false }
  } catch {
    ElMessage.warning(`${label}不是合法 JSON`)
    return { ok: false }
  }
}

async function handle_submit(): Promise<void> {
  if (!form.name || !form.role_description || !form.system_prompt || !form.api_key_id) {
    ElMessage.warning('名称、职能描述、系统提示词、API Key 为必填项')
    return
  }
  const contract = parse_json_object(capability_contract_text.value, '能力契约')
  if (!contract.ok) return
  const permissions = parse_json_object(comm_permissions_text.value, '通信权限')
  if (!permissions.ok) return

  const payload: AgentCreateRequest = { ...form }
  // 模型以 model_id 为准；model_name 仅用于旧数据回显，不再随表单提交
  // （避免旧值超过 50 字或覆盖后端由 model_id 同步出的真实模型名）
  delete payload.model_name
  if (contract.value) {
    payload.capability_contract = contract.value
  } else {
    delete payload.capability_contract
  }
  if (permissions.value) {
    payload.comm_permissions = permissions.value
  } else {
    delete payload.comm_permissions
  }
  if (!payload.capability_tags || payload.capability_tags.length === 0) {
    delete payload.capability_tags
  }
  // 工具目录尚未加载时不要显式提交空数组（后端会把缺省视为“全部启用工具”）。
  if (editing_id.value === null && (form.tool_ids?.length ?? 0) === 0 && agent_store.tools.length === 0) {
    delete payload.tool_ids
  }
  // MCP 绑定只支持更新（创建后到编辑弹窗勾选），创建请求不带该字段。
  if (editing_id.value === null) {
    delete payload.mcp_server_ids
  }

  submitting.value = true
  try {
    if (editing_id.value === null) {
      await agent_store.createAgent(payload)
      ElMessage.success('Agent 已创建')
    } else {
      await agent_store.updateAgent(editing_id.value, payload)
      ElMessage.success('Agent 已更新（运行中需重启生效）')
    }
    dialog_visible.value = false
  } catch {
    // 统一错误提示
  } finally {
    submitting.value = false
  }
}

async function handle_remove(): Promise<void> {
  if (editing_id.value === null) return
  const agent_id = editing_id.value
  try {
    await ElMessageBox.confirm('删除后进入回收站，2 天内可恢复。确定删除？', '删除确认', {
      type: 'warning'
    })
  } catch {
    return
  }
  await agent_store.deleteAgent(agent_id).catch(() => undefined)
  dialog_visible.value = false
  if (route.params.agent_id) void router.replace({ name: 'agents' })
}
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader
      title="我的智能体"
      :desc="`${agent_store.agents.length} 个 Agent · ${running_count} 运行中 · 点击卡片进入详情与配置`"
    >
      <button class="btn btn-primary pg-btn" type="button" @click="open_create">
        + 创建 Agent
      </button>
      <button class="btn btn-ghost pg-btn" type="button" @click="handle_template">
        从模板创建
      </button>
    </PageHeader>

    <FilterBar>
      <el-radio-group v-model="memory_filter" class="lp__seg">
        <el-radio-button label="all">全部</el-radio-button>
        <el-radio-button label="on">记忆开启</el-radio-button>
        <el-radio-button label="off">记忆关闭</el-radio-button>
      </el-radio-group>

      <el-input
        v-model="keyword"
        class="lp__search"
        placeholder="搜索名称 / 职能描述"
        clearable
      />

      <el-select v-model="sort_by" class="lp__select lp__select--sm">
        <el-option label="最近运行优先" value="recent" />
        <el-option label="按名称排序" value="name" />
      </el-select>

      <el-button @click="reset_filters">重置</el-button>

      <template #end>
        <span class="lp__count num">{{ filtered_agents.length }} 个</span>
      </template>
    </FilterBar>

    <div class="lp__content">
      <el-alert
        v-if="agents_error"
        type="error"
        :closable="false"
        :title="`加载智能体失败：${agents_error}`"
        class="ag__alert"
      >
        <button class="btn btn-ghost btn-sm" type="button" @click="load_agents">重试</button>
      </el-alert>

      <!-- 智能体卡片墙 -->
      <Skeleton v-if="agent_store.loading" type="cards" :rows="4" />
      <EmptyState
        v-else-if="!agent_store.agents.length && !agents_error"
        mark="○"
        title="暂无 Agent"
        desc="点击右上角「+ 创建 Agent」开始配置"
        action-label="创建 Agent"
        :on-action="() => open_create()"
      />
      <EmptyState
        v-else-if="agent_store.agents.length && !filtered_agents.length"
        mark="?"
        title="没有匹配的 Agent"
        desc="换个关键词或记忆状态再试"
        action-label="清除筛选"
        :on-action="reset_filters"
      />
      <div v-else class="ag-grid">
        <AgentCard
          v-for="agent in paged_agents"
          :key="agent.id"
          :agent="agent"
          :realtime="realtime_of(agent.id)"
          @open="handle_open_card"
        />
      </div>

      <!-- 统计行（无后端来源的指标显示「—」） -->
      <section class="ag-stats">
        <div v-for="item in stat_items" :key="item.label" class="ag-stat">
          <span class="ag-stat__value num">{{ item.value }}</span>
          <span class="ag-stat__label">{{ item.label }}</span>
          <span class="ag-stat__note">{{ item.note }}</span>
        </div>
      </section>

      <!-- P2/T27：多 Agent 并发状态（按 parent_task_id 分组，每 worker 一行） -->
      <MultiAgentPanel />

      <!-- 原子工具目录 -->
      <section class="ag-section">
        <h3 class="ag-section__title">原子工具 · 新 Agent 默认全部绑定</h3>
        <div class="ag-skills">
          <div v-for="tool in agent_store.tools" :key="tool.id" class="ag-skill">
            <div class="ag-skill__code">{{ tool.tool_code }}</div>
            <div class="ag-skill__name">{{ tool.name }}</div>
            <div class="ag-skill__desc">{{ tool.description || '—' }}</div>
            <div class="ag-skill__meta">
              <span class="ag-skill__phase">{{ tool.phase }}</span>
              <span class="ag-skill__phase">{{ tool.risk_level || 'medium' }}</span>
              <span class="ag-skill__state" :class="{ 'is-on': tool.is_active }">
                {{ tool.is_active ? '启用' : '未启用' }}
              </span>
            </div>
          </div>
        </div>
      </section>

      <!-- 工作流技能目录 -->
      <section class="ag-section">
        <h3 class="ag-section__title">工作流技能 · 方法论/编排</h3>
        <Skeleton v-if="skills_loading" type="cards" :rows="3" />
        <EmptyState
          v-else-if="!agent_store.skills.length"
          mark="▤"
          :title="skills_error ? '加载失败' : '暂无工作流技能'"
          :desc="skills_error ? skills_error : '工作流技能是可选的编排知识'"
          :size="'sm'"
        />
        <div v-else class="ag-skills">
          <div v-for="skill in agent_store.skills" :key="skill.id" class="ag-skill">
            <div class="ag-skill__code">{{ skill.skill_code }}</div>
            <div class="ag-skill__name">{{ skill.name }}</div>
            <div class="ag-skill__desc">{{ skill.description || '—' }}</div>
            <div class="ag-skill__meta">
              <span class="ag-skill__phase">{{ skill.phase }}</span>
              <span class="ag-skill__state" :class="{ 'is-on': skill.is_active }">
                {{ skill.is_active ? '启用' : '未启用' }}
              </span>
            </div>
          </div>
        </div>
      </section>
    </div>

    <div v-if="filtered_agents.length > PAGE_SIZE" class="lp__pager">
      <el-pagination
        v-model:current-page="page"
        :page-size="PAGE_SIZE"
        :total="filtered_agents.length"
        layout="total, prev, pager, next"
      />
    </div>

    <!-- 创建 / 详情（编辑）弹窗 -->
    <el-dialog
      v-model="dialog_visible"
      :title="editing_id === null ? '创建 Agent' : 'Agent 详情 / 配置'"
      width="560px"
    >
      <div v-if="editing_id === null" class="ag-draft">
        <el-form-item label="自然语言描述（一句话说明你想要的 Agent）">
          <el-input
            v-model="draft_description"
            type="textarea"
            :rows="3"
            placeholder="例如：帮我做一个财务分析助手，读取财报并输出关键指标与结论"
          />
        </el-form-item>
        <div class="ag-draft__actions">
          <button
            class="btn btn-primary btn-sm"
            type="button"
            :disabled="drafting"
            @click="handle_generate_draft"
          >
            {{ drafting ? '生成中…' : '生成草稿' }}
          </button>
          <button class="btn btn-ghost btn-sm" type="button" @click="handle_skip_draft">
            跳过，手动填写
          </button>
          <span class="ag-draft__hint">草稿仅作建议，可自由编辑或忽略（不强制接受 LLM 结果）</span>
        </div>
        <el-alert
          v-if="draft_error"
          type="error"
          :closable="false"
          :title="`生成草稿失败：${draft_error}`"
        />
        <div v-if="draft_result" class="ag-draft__preview">
          <div class="ag-draft__preview-head">
            <span>结构化定义草稿</span>
            <span class="ag-draft__flag">{{ draft_result.fallback ? '兜底草稿' : 'LLM 生成' }}</span>
          </div>
          <ul class="ag-draft__list">
            <li><b>职责边界：</b>{{ draft_result.draft.boundaries.join('；') || '—' }}</li>
            <li><b>建议工具/Skill：</b>{{ draft_result.draft.tools.join('、') || '—' }}</li>
            <li><b>记忆范围：</b>{{ draft_result.draft.memory_scope || '—' }}</li>
            <li><b>完成条件：</b>{{ draft_result.draft.done_conditions.join('；') || '—' }}</li>
            <li><b>错误策略：</b>{{ draft_result.draft.error_policy || '—' }}</li>
          </ul>
          <p class="ag-draft__hint">
            输入/输出 Schema 已填入下方「能力契约」，能力标签已填入「能力标签」，均可编辑或清空。
          </p>
        </div>
      </div>

      <el-form label-position="top">
        <el-form-item label="名称（同一用户下唯一）">
          <el-input v-model="form.name" placeholder="如：财务分析助手" />
        </el-form-item>
        <el-form-item label="Agent 头像（体型 / 颜色）">
          <div class="ag-avatar-field">
            <AgentAvatar
              :agent-id="editing_id"
              :name="form.name"
              :type="form_avatar_type"
              :color="form.avatar_color || null"
              state="default"
              :size="56"
              :interactive="true"
            />
            <div class="ag-avatar-field__controls">
              <el-select
                v-model="form.avatar_type"
                clearable
                placeholder="按名称稳定派生"
                style="width: 180px"
              >
                <el-option
                  v-for="avatar_type in AGENT_AVATAR_TYPES"
                  :key="avatar_type"
                  :label="avatar_type"
                  :value="avatar_type"
                />
              </el-select>
              <el-color-picker v-model="form.avatar_color" />
              <span class="ag-avatar-field__hint">留空则按 Agent 名称稳定派生</span>
            </div>
          </div>
        </el-form-item>
        <el-form-item label="身份职能描述">
          <el-input v-model="form.role_description" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label="系统提示词">
          <el-input v-model="form.system_prompt" type="textarea" :rows="4" />
        </el-form-item>
        <el-form-item label="绑定 API Key（选择模型后自动同步归属 Key）">
          <el-select v-model="form.api_key_id" placeholder="选择 API Key" style="width: 100%">
            <el-option
              v-for="option in api_key_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="模型（从已添加模型中选择）">
          <el-select
            v-model="form.model_id"
            placeholder="选择模型"
            clearable
            filterable
            style="width: 100%"
            :disabled="!model_options.length"
          >
            <el-option
              v-for="option in model_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
              :disabled="option.disabled"
            />
          </el-select>
          <p v-if="!model_options.length" class="ag-model-hint">
            还没有可选模型：先到「模型管理」添加模型。
          </p>
          <p v-else-if="legacy_model_hint" class="ag-model-hint">
            该 Agent 使用旧口径模型「{{ form.model_name }}」，请重新选择模型以便聊天输入条可切换。
          </p>
        </el-form-item>
        <el-form-item label="可用工具（默认全部启用）">
          <el-select v-model="form.tool_ids" multiple filterable placeholder="选择工具" style="width: 100%">
            <el-option
              v-for="option in tool_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="绑定工作流技能">
          <el-select v-model="form.skill_ids" multiple placeholder="选择工作流技能" style="width: 100%">
            <el-option
              v-for="option in skill_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-if="editing_id !== null" label="MCP 服务器（设置 → MCP 与集成）">
          <el-select
            v-model="form.mcp_server_ids"
            multiple
            filterable
            placeholder="选择该 Agent 可用的 MCP 服务器"
            style="width: 100%"
          >
            <el-option
              v-for="option in mcp_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
              :disabled="option.disabled"
            />
          </el-select>
          <p v-if="!mcp_servers.length" class="ag-model-hint">
            还没有 MCP 服务器：先到「设置 → MCP 与集成」添加（内置 Gitee / QQ 邮箱）。
          </p>
        </el-form-item>
        <el-form-item label="能力标签（capability_tags）">
          <el-select
            v-model="form.capability_tags"
            multiple
            filterable
            allow-create
            default-first-option
            placeholder="来自草稿或手动输入"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="能力契约 · 输入/输出 JSON Schema（capability_contract）">
          <el-input
            v-model="capability_contract_text"
            type="textarea"
            :rows="4"
            placeholder='如 {"input":{...},"output":{...}}；留空则不设置'
          />
        </el-form-item>
        <el-form-item label="通信权限（comm_permissions）">
          <el-input
            v-model="comm_permissions_text"
            type="textarea"
            :rows="2"
            placeholder='如 {"can_request":[],"can_be_requested_by":[]}；留空则不设置'
          />
        </el-form-item>
        <el-form-item label="工作区路径">
          <div class="ws-field">
            <el-input v-model="form.workspace_path" placeholder="Agent 可访问的工作区绝对路径" />
            <el-button @click="pick_agent_workspace">浏览…</el-button>
          </div>
        </el-form-item>
        <div class="ag-form-row">
          <el-form-item label="最大对话轮数">
            <el-input-number v-model="form.max_turns" :min="1" :max="100" />
          </el-form-item>
          <el-form-item label="温度">
            <el-input-number v-model="form.temperature" :min="0" :max="2" :step="0.1" />
          </el-form-item>
          <el-form-item label="启用记忆">
            <SwitchHost v-model="form.memory_enabled" />
          </el-form-item>
        </div>
      </el-form>
      <template #footer>
        <div class="ag-dialog-foot">
          <div>
            <button
              v-if="editing_id !== null"
              class="btn btn-ghost ag-danger"
              type="button"
              @click="handle_remove"
            >
              删除
            </button>
          </div>
          <div class="ag-dialog-foot__right">
            <button class="btn btn-ghost" type="button" @click="dialog_visible = false">
              取消
            </button>
            <button
              class="btn btn-primary"
              type="button"
              :disabled="submitting"
              @click="handle_submit"
            >
              {{ submitting ? '保存中…' : '保存' }}
            </button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 工作区目录树选择器（数据源 GET /api/v1/files/browse） -->
    <WorkspacePicker
      v-model="ws_picker_open"
      :initial-path="form.workspace_path"
      @select="(p: string) => (form.workspace_path = p)"
    />
  </div>
</template>

<style scoped>
/* ---------- 列表型骨架 ---------- */
.lp {
  padding: 0;
  gap: 0;
}

/* 模型选择提示（旧口径 / 未添加模型）：12px，页内可见 */
.ag-model-hint {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3);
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

/* ---------- 标题区主操作 / 筛选条 ---------- */
.pg-btn {
  height: 36px;
  padding: 0 14px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

.lp__seg :deep(.el-radio-button__inner) {
  height: 36px;
  padding: 0 12px;
  font-size: 13px;
}

.lp__search {
  width: 240px;
}

.lp__select--sm {
  width: 160px;
}

.lp__count {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.ag__alert {
  margin-bottom: 16px;
}

/* ---------- 卡片墙 ---------- */
.ag-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 16px;
  min-height: 120px;
}

/* ---------- 统计行 ---------- */
.ag-stats {
  display: grid;
  gap: 16px;
  grid-template-columns: repeat(4, 1fr);
  margin-top: 24px;
}

.ag-stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 16px;
  background: var(--surface, #262626);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
}

.ag-stat__value {
  font-size: 24px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}

.ag-stat__label {
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}

.ag-stat__note {
  font-size: 13px;
  color: var(--text-4, #7a7a7a);
}

/* ---------- 内置 Skill ---------- */
.ag-section {
  margin-top: 24px;
}

.ag-section__title {
  margin: 0 0 12px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-3, #9b9b9b);
}

.ag-skills {
  display: grid;
  gap: 16px;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
}

.ag-skill {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 16px;
  background: var(--surface, #262626);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
}

.ag-skill__code {
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.ag-skill__name {
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.ag-skill__desc {
  min-height: 34px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.ag-skill__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}

.ag-skill__phase {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 6px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.ag-skill__state {
  font-size: 13px;
  color: var(--text-4, #7a7a7a);
}

.ag-skill__state.is-on {
  color: var(--st-running);
}

/* ---------- 弹窗 ---------- */
.ag-form-row {
  display: flex;
  gap: 24px;
  flex-wrap: wrap;
}

.ag-avatar-field {
  display: flex;
  align-items: center;
  gap: 14px;
}

.ag-avatar-field__controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.ag-avatar-field__hint {
  font-size: 12px;
  color: var(--text-3);
}

.ag-dialog-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.ag-dialog-foot__right {
  display: flex;
  gap: 8px;
}

.ag-danger {
  color: var(--st-error);
  border-color: var(--st-error);
}

.ag-draft {
  margin-bottom: 16px;
  padding: 16px;
  border: 1px dashed var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-2, #2b2b2b);
}

.ag-draft__actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}

.ag-draft__hint {
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.ag-draft__preview {
  margin-top: 8px;
  padding: 8px 16px;
  border-radius: var(--radius-md, 8px);
  background: var(--surface-3, #303030);
}

.ag-draft__preview-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.ag-draft__flag {
  padding: 0 6px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-sm, 6px);
  font-size: 13px;
  font-weight: 400;
  color: var(--text-3, #9b9b9b);
}

.ag-draft__list {
  margin: 0;
  padding-left: 20px;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-3, #9b9b9b);
}

.ws-field {
  display: flex;
  gap: 8px;
  width: 100%;
}

@media (max-width: 720px) {
  .ag-stats {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>