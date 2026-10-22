<script setup lang="ts">
/**
 * 本文件用途：智能体管理（设计稿第 2 页）：Agent 卡片网格 + 统计行 + 内置 Skill。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Agents
 *   - contracts/openapi/java-api.yaml 第五节 agent / 第六节 skill（只读）
 * 主要责任：
 *   1. 「我的智能体」页头（数量 + 运行中数量）与创建入口；
 *   2. 以卡片网格展示 Agent（状态徽章 / 当前任务 / API 掩码 / Skill 数 / 记忆）；
 *   3. 统计行与内置 Skill 目录（数据一律取自真实接口）。
 * 数据真实性铁律：能取到的用真实值，无后端来源的指标显示「—」并给出解释，绝不本地造数。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AgentCard from '@/components/AgentCard.vue'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import MultiAgentPanel from '@/components/MultiAgentPanel.vue'
import WorkspacePicker from '@/components/WorkspacePicker.vue'
import { useAgentStore } from '@/stores/agent'
import { listApiKeys, type ApiKey } from '@/api/auth'
import {
  draftAgent,
  getAgent,
  type AgentCreateRequest,
  type AgentDetail,
  type AgentDraftData,
  type AgentDraftDefinition,
  type AgentRealtimeStatus
} from '@/api/agent'
import { listTasks } from '@/api/task'
import { listOutputs } from '@/api/resource'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()

/** API Key 列表（真实拉取，用于把详情 api_key_id 映射为真实掩码，并供创建表单下拉） */
const api_keys = ref<ApiKey[]>([])
/** Agent 详情缓存：agent_id -> 详情（用于 Skill 数量与 api_key_id） */
const details = ref<Record<number, AgentDetail | undefined>>({})
/** 列表加载失败信息（页内可见，不静默吞掉） */
const agents_error = ref('')
/** 内置 Skill 加载态与失败信息（页内可见） */
const skills_loading = ref(false)
const skills_error = ref('')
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
/** 自然语言描述输入 */
const draft_description = ref('')
/** 草稿生成中 */
const drafting = ref(false)
/** 草稿结果（含 fallback 标记） */
const draft_result = ref<AgentDraftData | null>(null)
/** 草稿生成失败信息（页内可见，不静默） */
const draft_error = ref('')
/** 能力契约 JSON 文本（来自草稿 io_schema，可编辑/清空） */
const capability_contract_text = ref('')
/** 通信权限 JSON 文本（来自草稿 comm_permissions，可编辑/清空） */
const comm_permissions_text = ref('')

/** 工作区目录树选择器显隐 */
const ws_picker_open = ref(false)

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
  skill_ids: [],
  capability_tags: []
})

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

/** API Key 掩码映射：agent_id -> key_mask（由详情 api_key_id 关联真实 Key 列表） */
const mask_map = computed<Record<number, string>>(() => {
  const key_mask_by_id: Record<number, string> = {}
  for (const key of api_keys.value) {
    key_mask_by_id[key.id] = key.key_mask
  }
  const map: Record<number, string> = {}
  for (const detail of Object.values(details.value)) {
    if (!detail) continue
    const mask = key_mask_by_id[detail.api_key_id]
    if (mask) map[detail.id] = mask
  }
  return map
})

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

/** 创建表单：API Key 下拉选项 */
const api_key_options = computed(() =>
  api_keys.value.map((key) => ({ label: `${key.alias}（${key.key_mask}）`, value: key.id }))
)
/** 创建表单：Skill 下拉选项（真实内置 Skill 目录） */
const skill_options = computed(() =>
  agent_store.skills.map((skill) => ({ label: `${skill.name}（${skill.skill_code}）`, value: skill.id }))
)

/* -------------------------------------------------------------------------- */
/* 数据加载                                                                   */
/* -------------------------------------------------------------------------- */

onMounted(async () => {
  await load_agents()
  load_skills()
  load_api_keys()
  load_stats()
  // 支持 /agents/:agent_id 直达详情（复用既有 agent_detail 路由）
  if (route.params.agent_id) {
    await open_detail(Number(route.params.agent_id))
  }
})

/** 加载 Agent 列表；成功后补齐各 Agent 详情；失败时页内可见并支持重试 */
async function load_agents(): Promise<void> {
  agents_error.value = ''
  try {
    await agent_store.fetchAgents()
    await load_details()
  } catch (error) {
    agents_error.value = error instanceof Error ? error.message : '加载 Agent 列表失败'
  }
}

/** 并行补齐尚未缓存的 Agent 详情（用于 Skill 数量与 api_key_id → 掩码映射） */
async function load_details(): Promise<void> {
  const pending = agent_store.agents.filter((agent) => !details.value[agent.id])
  await Promise.allSettled(
    pending.map(async (agent) => {
      const detail = await getAgent(agent.id)
      details.value = { ...details.value, [agent.id]: detail }
    })
  )
}

/** 加载内置 Skill 目录（真实接口） */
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

/** 加载 API Key 列表（用于掩码映射；未登录或后端未就绪时保持空） */
async function load_api_keys(): Promise<void> {
  try {
    api_keys.value = await listApiKeys()
  } catch {
    // 保持空列表，掩码相关展示回退为「—」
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

/** 打开详情 / 编辑（复用既有详情路由约定） */
async function open_detail(agent_id: number): Promise<void> {
  editing_id.value = agent_id
  try {
    await agent_store.fetchAgentDetail(agent_id)
    const detail = agent_store.current_agent
    if (!detail) return
    details.value = { ...details.value, [agent_id]: detail }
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
    await load_details()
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
  <div class="verbot-page agents-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">我的智能体</h2>
        <p class="verbot-page__subtitle">
          {{ agent_store.agents.length }} 个 Agent · {{ running_count }} 运行中
        </p>
      </div>
      <div class="verbot-page__actions">
        <button class="btn btn-primary" type="button" @click="open_create">+ 创建 Agent</button>
        <button class="btn btn-ghost" type="button" @click="handle_template">从模板创建</button>
      </div>
    </div>

    <el-alert
      v-if="agents_error"
      type="error"
      :closable="false"
      :title="`加载智能体失败：${agents_error}`"
    >
      <button class="btn btn-ghost btn-sm" type="button" @click="load_agents">重试</button>
    </el-alert>

    <!-- 智能体卡片网格 -->
    <div class="agents-page__grid-wrap">
      <Skeleton v-if="agent_store.loading" type="cards" :rows="4" />
      <EmptyState
        v-else-if="!agent_store.agents.length && !agents_error"
        mark="○"
        title="暂无 Agent"
        desc="点击上方「+ 创建 Agent」开始配置"
        action-label="创建 Agent"
        :on-action="() => open_create()"
      />
      <div v-else-if="agent_store.agents.length" class="agents-page__grid">
        <AgentCard
          v-for="agent in agent_store.agents"
          :key="agent.id"
          :agent="agent"
          :realtime="realtime_of(agent.id)"
          :detail="details[agent.id] ?? null"
          :api_key_mask="mask_map[agent.id] ?? null"
          @open="handle_open_card"
        />
      </div>
    </div>

    <!-- 统计行（无后端来源的指标显示「—」） -->
    <section class="agents-page__stats">
      <div v-for="item in stat_items" :key="item.label" class="card agents-page__stat">
        <span class="agents-page__stat-value">{{ item.value }}</span>
        <span class="agents-page__stat-label">{{ item.label }}</span>
        <span class="agents-page__stat-note">{{ item.note }}</span>
      </div>
    </section>

    <!-- P2/T27：多 Agent 并发状态（按 parent_task_id 分组，每 worker 一行） -->
    <MultiAgentPanel />

    <!-- 内置 Skill -->
    <section class="agents-page__section">
      <h3 class="agents-page__section-title">内置 Skill · 创建 Agent 时可绑定</h3>
      <div class="agents-page__skills-wrap">
        <Skeleton v-if="skills_loading" type="cards" :rows="3" />
        <EmptyState
          v-else-if="!agent_store.skills.length"
          mark="▤"
          :title="skills_error ? '加载失败' : '暂无内置 Skill'"
          :desc="skills_error ? skills_error : '创建 Agent 时可绑定 Skill'"
          :size="'sm'"
        />
        <div v-else class="agents-page__skills">
          <div v-for="skill in agent_store.skills" :key="skill.id" class="card agents-page__skill">
            <div class="agents-page__skill-code mono">{{ skill.skill_code }}</div>
            <div class="agents-page__skill-name">{{ skill.name }}</div>
            <div class="agents-page__skill-desc">{{ skill.description || '—' }}</div>
            <div class="agents-page__skill-meta">
              <span class="chip">{{ skill.phase }}</span>
              <span class="agents-page__skill-state">
                {{ skill.is_active ? '启用' : '未启用' }}
              </span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- 创建 / 详情（编辑）弹窗 -->
    <el-dialog
      v-model="dialog_visible"
      :title="editing_id === null ? '创建 Agent' : 'Agent 详情 / 配置'"
      width="560px"
    >
      <div v-if="editing_id === null" class="agents-page__draft">
        <el-form-item label="自然语言描述（一句话说明你想要的 Agent）">
          <el-input
            v-model="draft_description"
            type="textarea"
            :rows="3"
            placeholder="例如：帮我做一个财务分析助手，读取财报并输出关键指标与结论"
          />
        </el-form-item>
        <div class="agents-page__draft-actions">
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
          <span class="agents-page__draft-hint">
            草稿仅作建议，可自由编辑或忽略（不强制接受 LLM 结果）
          </span>
        </div>
        <el-alert
          v-if="draft_error"
          type="error"
          :closable="false"
          :title="`生成草稿失败：${draft_error}`"
        />
        <div v-if="draft_result" class="agents-page__draft-preview">
          <div class="agents-page__draft-preview-head">
            <span>结构化定义草稿</span>
            <span class="chip">{{ draft_result.fallback ? '兜底草稿' : 'LLM 生成' }}</span>
          </div>
          <ul class="agents-page__draft-list">
            <li><b>职责边界：</b>{{ draft_result.draft.boundaries.join('；') || '—' }}</li>
            <li><b>建议工具/Skill：</b>{{ draft_result.draft.tools.join('、') || '—' }}</li>
            <li><b>记忆范围：</b>{{ draft_result.draft.memory_scope || '—' }}</li>
            <li><b>完成条件：</b>{{ draft_result.draft.done_conditions.join('；') || '—' }}</li>
            <li><b>错误策略：</b>{{ draft_result.draft.error_policy || '—' }}</li>
          </ul>
          <p class="agents-page__draft-hint">
            输入/输出 Schema 已填入下方「能力契约」，能力标签已填入「能力标签」，均可编辑或清空。
          </p>
        </div>
      </div>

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
            <el-button @click="ws_picker_open = true">浏览…</el-button>
          </div>
        </el-form-item>
        <div class="agents-page__form-row">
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
        <div class="agents-page__dialog-foot">
          <div>
            <button
              v-if="editing_id !== null"
              class="btn btn-ghost agents-page__danger"
              type="button"
              @click="handle_remove"
            >
              删除
            </button>
          </div>
          <div class="agents-page__dialog-foot-right">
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
.agents-page {
  width: 100%;
  max-width: 1120px;
  margin: 0 auto;
}

.agents-page__grid-wrap {
  min-height: 120px;
}

.agents-page__grid {
  display: grid;
  gap: var(--verbot-space-md);
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
}

.agents-page__stats {
  display: grid;
  gap: var(--verbot-space-md);
  grid-template-columns: repeat(4, 1fr);
}

.agents-page__stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--verbot-space-md);
}

.agents-page__stat-value {
  font-size: 26px;
  font-weight: var(--fw-semibold);
  font-family: var(--font-latin);
  color: var(--accent-text);
  line-height: 1.2;
}

.agents-page__stat-label {
  font-size: var(--fs-sm);
  color: var(--text-3);
}

.agents-page__stat-note {
  font-size: var(--fs-xs);
  color: var(--text-4);
}

.agents-page__section-title {
  margin: 0 0 var(--verbot-space-md);
  font-size: 15px;
  font-weight: var(--fw-semibold);
}

.agents-page__skills-wrap {
  min-height: 80px;
}

.agents-page__skills {
  display: grid;
  gap: var(--verbot-space-md);
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
}

.agents-page__skill {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: var(--verbot-space-md);
}

.agents-page__skill-code {
  font-size: var(--fs-base);
  font-weight: var(--fw-semibold);
  color: var(--accent-text);
}

.agents-page__skill-name {
  font-size: var(--fs-base);
}

.agents-page__skill-desc {
  min-height: 32px;
  font-size: var(--fs-sm);
  color: var(--text-3);
}

.agents-page__skill-meta {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
}

.agents-page__skill-state {
  font-size: var(--fs-xs);
  color: var(--text-3);
}

.agents-page__form-row {
  display: flex;
  gap: var(--verbot-space-lg);
  flex-wrap: wrap;
}

.agents-page__dialog-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--verbot-space-sm);
}

.agents-page__dialog-foot-right {
  display: flex;
  gap: var(--verbot-space-sm);
}

.agents-page__danger {
  color: var(--st-error);
  border-color: var(--st-error);
}

.agents-page__draft {
  margin-bottom: var(--verbot-space-md);
  padding: var(--verbot-space-md);
  border: 1px dashed var(--border-strong);
  border-radius: var(--verbot-radius-md, 8px);
  background: var(--surface-2);
}

.agents-page__draft-actions {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
  flex-wrap: wrap;
  margin-bottom: var(--verbot-space-sm);
}

.agents-page__draft-hint {
  font-size: var(--fs-xs);
  color: var(--text-4);
}

.agents-page__draft-preview {
  margin-top: var(--verbot-space-sm);
  padding: var(--verbot-space-sm) var(--verbot-space-md);
  border-radius: var(--verbot-radius-md, 8px);
  background: var(--bg-3, transparent);
}

.agents-page__draft-preview-head {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
  margin-bottom: 6px;
  font-weight: var(--fw-semibold);
  font-size: var(--fs-base);
}

.agents-page__draft-list {
  margin: 0;
  padding-left: 18px;
  font-size: var(--fs-sm);
  color: var(--text-3);
}

.agents-page__draft-list li {
  line-height: 1.7;
}

@media (max-width: 720px) {
  .agents-page__stats {
    grid-template-columns: repeat(2, 1fr);
  }
}

/* 工作区路径：输入框 + 浏览按钮 */
.ws-field {
  display: flex;
  gap: 8px;
  width: 100%;
}
</style>