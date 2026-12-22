<script setup lang="ts">
/**
 * 本文件用途：Verbot 任务栏（/dashboard 与 /chat/:session_id）—— 两栏：中栏会话流 + Composer、右栏任务追踪。
 * 左侧栏由外壳（AppLayout → AppSidebar）统一提供，本页不再自渲染。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（session / task / agent / output）
 *   - contracts/ws/events.md（agent_status / task_progress / conversation_message 实时驱动）
 * P4.5 会话模型（§8.3）：
 *   - 一条会话 = 一个聊天区；侧栏一行 = 一个 Session（GET /sessions），点击进 /chat/:session_id；
 *   - 聊天消息源是 stores/session（GET /sessions/{id}/messages，跨 task 合并 + before_id 翻页），
 *     不再按 task_id 过滤 task_store.messages；任务详情/步骤/停止/重试仍走 stores/task；
 *   - 输入条的 Agent/工作区锁定会话值（创建后不可变，换 Agent = 新建会话）。
 * 数据真实性（硬约束）：
 *   1. 任务列表/详情/步骤/产出/Agent 一律走真实接口，进度只来自 task_progress WS；
 *   2. 停止是两个瞬间：点击 →「停止请求已发出」→ 独立 GET 详情确认 status=cancelled →「已安全停止」；
 *   3. budget_exceeded 直接读字段，不猜摘要；错误原因外露在会话流与输入条上方；
 *   4. 轮询只用于「拉真实状态」，不用于推进任何步骤/百分比。
 * 说明：宽屏两栏（中栏会话流 + 右栏任务追踪）。左侧栏由 AppLayout 统一提供（全路由唯一），
 * 本页不再自渲染侧栏；窄屏（<1320）右栏变抽屉，<768 左侧栏由 AppLayout 转成抽屉。
 */
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import SessionTopBar from '@/components/workbench/SessionTopBar.vue'
import ConversationPanel from '@/components/workbench/ConversationPanel.vue'
import ClarifyCard from '@/components/workbench/ClarifyCard.vue'
import QueueBar from '@/components/workbench/QueueBar.vue'
import ComposerBar from '@/components/workbench/ComposerBar.vue'
import QuickActionWheel from '@/components/workbench/QuickActionWheel.vue'
import WorkspaceZoneHost from '@/components/workbench/WorkspaceZoneHost.vue'
import InsightsZoneHost from '@/components/workbench/InsightsZoneHost.vue'
import MultiAgentPanel from '@/components/MultiAgentPanel.vue'
import { resolveWorkspace } from '@/api/workspace'
import { desktop_open_in_explorer, is_desktop } from '@/api/desktop'
import { request_plan_edit } from '@/components/workbench/planEditor'
import { run_workspace_command } from '@/react/host/workspaceController'
import { useTurnNav } from '@/composables/useTurnNav'
import { buildTurnIndex, is_superseded_status, useSessionCardsStore } from '@/stores/sessionCards'
import { useClarifyStore } from '@/stores/clarify'
import { postClarify } from '@/api/clarify'
import { compactSession } from '@/api/session'
import ClarifySheetHost from '@/components/workbench/ClarifySheetHost.vue'
import ClarifySkipConfirmHost from '@/components/workbench/ClarifySkipConfirmHost.vue'
import {
  mergeIntoComposer,
  useMessageQueueStore,
  type QueueItem,
  type QueuePayload
} from '@/stores/messageQueue'
import { steer_bridge } from '@/utils/steerBridge'
import { context_update_payload } from '@/utils/contextBudget'
import { derive_agent_avatar_state } from '@/components/effects/agentAvatarTypes'
import '@/styles/session.css'
import type {
  WorkbenchMessage,
  WorkbenchMessageMetadata,
  WorkbenchStep,
  WorkbenchTaskCard,
  WorkbenchTaskHeader
} from '@/components/workbench/types'
import { useAgentStore } from '@/stores/agent'
import { useModelStore } from '@/stores/model'
import { useTaskStore } from '@/stores/task'
import { useEventTraceStore } from '@/stores/eventTrace'
import { useSessionStore } from '@/stores/session'
import { useUiStore } from '@/stores/ui'
import { useProjectStore } from '@/stores/project'
import {
  listOutputs,
  type OutputItem
} from '@/api/resource'
import {
  stopTask as stopTask_api,
  pauseTask as pauseTask_api,
  resumeTask as resumeTask_api,
  sendSessionMessage,
  submitTaskInput,
  stageGroup,
  stageLabel,
  stagePriority,
  type Attachment,
  type PermissionMode,
  type TaskDetail,
  type TaskStage,
  type TaskStageGroup
} from '@/api/task'
import { ApiError } from '@/api/request'
import { status_meta } from '@/utils/status'
import {
  DEFAULT_NEW_TASK_PERMISSION,
  is_permission_mode,
  sanitize_queue_permission
} from '@/utils/permission'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()
const model_store = useModelStore()
const task_store = useTaskStore()
const event_trace = useEventTraceStore()
const session_store = useSessionStore()
const ui = useUiStore()
const project_store = useProjectStore()

/* --------------------------------- 页面状态 -------------------------------- */
/** 当前选中任务 ID（null = 空态） */
const selected_task_id = ref<number | null>(null)
/** 任务详情请求状态：与 header 是否为空解耦，失败时不能再伪装成“加载中” */
const task_detail_loading = ref(false)
/** 页内可见的加载失败信息（不静默吞掉） */
const error_message = ref('')
/** 提交中 */
const submitting = ref(false)

/**
 * 当前聊天区的会话标识（同一会话的多轮任务共用）。
 * P4.5 起由 stores/session 单一持有（current_session_id），本页只读：
 * - 打开会话（/chat/{session_id}、侧栏点选、提交后）→ session_store.openSession()；
 * - 新聊天区 → session_store.reset_current()，第一次提交时生成 session_id。
 */
const chat_session_id = computed(() => session_store.current_session_id)

/* ------------------------------ 输入条双向绑定 ----------------------------- */
const composer_agent_id = ref<number | null>(null)
/**
 * 输入条当前 Agent 的模型 ID（2026-12-10 多模型切换）。
 * 数据源 = Agent 详情的 model_id；切换会 PUT /agents/{id} 持久化，只影响下一轮任务。
 */
const composer_model_id = ref<number | null>(null)
/** 当前 Agent 的上下文预算（null=默认；下一轮任务生效） */
const composer_max_context = ref<number | null>(null)
/** 当前 Agent 的思考档位覆盖（null=跟随模型默认） */
const composer_thinking_level = ref<string | null>(null)
const context_saving = ref(false)
const thinking_saving = ref(false)
/** 输入条模型选项：启用模型 + 当前绑定（已停用时保留展示并标注） */
const composer_model_options = computed(() => {
  const rows = model_store.active_models.map((model) => ({
    id: model.id,
    display_name: model.display_name,
    model_name: model.model_name,
    context_window: model.context_window,
    thinking_mode: model.thinking_mode,
    thinking_levels: model.thinking_levels ?? []
  }))
  const current = composer_model_id.value
  if (current != null && !rows.some((row) => row.id === current)) {
    const bound = model_store.byId(current)
    rows.unshift({
      id: current,
      display_name: `${bound?.display_name ?? `模型 #${current}`}（已停用）`,
      model_name: bound?.model_name ?? '',
      context_window: bound?.context_window ?? 128000,
      thinking_mode: bound?.thinking_mode ?? 'none',
      thinking_levels: bound?.thinking_levels ?? []
    })
  }
  return rows
})

/** 当前模型的最大上下文窗口（会话滑杆上限；未知按 128K） */
const current_context_window = computed(
  () => model_store.byId(composer_model_id.value)?.context_window ?? 128000
)

/** 读取 Agent 详情并把其模型回填到输入条（无 model_id 即 null，不伪造绑定） */
async function sync_composer_model(agent_id: number | null): Promise<void> {
  if (agent_id == null) {
    composer_model_id.value = null
    composer_max_context.value = null
    composer_thinking_level.value = null
    return
  }
  let detail = agent_store.current_agent
  if (!detail || detail.id !== agent_id) {
    try {
      await agent_store.fetchAgentDetail(agent_id)
    } catch {
      composer_model_id.value = null
      composer_max_context.value = null
      composer_thinking_level.value = null
      return
    }
    detail = agent_store.current_agent
  }
  if (detail && detail.id === agent_id) {
    composer_model_id.value = detail.model_id ?? null
    composer_max_context.value = detail.max_context_tokens ?? null
    composer_thinking_level.value = detail.thinking_level ?? null
  } else {
    composer_model_id.value = null
    composer_max_context.value = null
    composer_thinking_level.value = null
  }
}

watch(composer_agent_id, (agent_id) => {
  void sync_composer_model(agent_id)
})

/** 输入条切换模型：持久化到当前 Agent，成功后以详情为准回写；失败回滚 */
async function handle_model_change(model_id: number | null): Promise<void> {
  const agent_id = composer_agent_id.value
  if (agent_id == null || model_id == null) return
  const previous = composer_model_id.value
  composer_model_id.value = model_id
  try {
    await agent_store.updateAgent(agent_id, { model_id })
    await sync_composer_model(agent_id)
    const label = model_store.byId(model_id)?.display_name ?? `模型 #${model_id}`
    ElMessage.success(`已切换当前智能体的模型：${label}（下一轮任务生效）`)
  } catch (error) {
    composer_model_id.value = previous
    ElMessage.error(error instanceof Error ? error.message : '切换模型失败')
  }
}

/**
 * 输入栏悬停面板切换思考强度：拖动时先更新本地值（滑杆即时跟手），
 * 350ms 防抖后写入当前 Agent（下一轮任务生效）。
 * 保存期间不锁死滑杆、也不丢弃后续档位 —— 否则拖动经过的档位会被吞掉，
 * 手感就是「拖不动」。并发用 thinking_seq 丢弃过期响应，失败回读详情回滚。
 */
let thinking_timer: ReturnType<typeof setTimeout> | null = null
let thinking_seq = 0

function handle_thinking_change(level: string | null): void {
  composer_thinking_level.value = level
  if (thinking_timer !== null) clearTimeout(thinking_timer)
  thinking_timer = setTimeout(() => {
    thinking_timer = null
    void persist_thinking(level)
  }, 350)
}

async function persist_thinking(level: string | null): Promise<void> {
  const agent_id = composer_agent_id.value
  if (agent_id == null) return
  const seq = ++thinking_seq
  thinking_saving.value = true
  try {
    await agent_store.updateAgent(agent_id, { thinking_level: level ?? '' })
    if (seq !== thinking_seq) return
    // 拖动仍在进行时以本地值为准，避免回读覆盖刚经过的档位
    if (thinking_timer === null) await sync_composer_model(agent_id)
    const label =
      level == null
        ? '跟随模型默认'
        : { off: '关', low: '低', medium: '中', high: '高', xhigh: '极高' }[level] ?? level
    ElMessage.success(`思考强度：${label}（下一轮任务生效）`)
  } catch (error) {
    if (seq !== thinking_seq) return
    if (thinking_timer === null) await sync_composer_model(agent_id).catch(() => undefined)
    ElMessage.error(error instanceof Error ? error.message : '设置思考强度失败')
  } finally {
    if (seq === thinking_seq) thinking_saving.value = false
  }
}

/**
 * 上下文预算：拖动时先更新本地值，500ms 防抖后 PUT /agents/{id}。
 * 并发用 context_seq 丢弃过期响应；失败重新拉详情回滚。
 */
let context_timer: ReturnType<typeof setTimeout> | null = null
let context_seq = 0

function handle_context_change(value: number | null): void {
  composer_max_context.value = value
  if (context_timer !== null) clearTimeout(context_timer)
  context_timer = setTimeout(() => {
    context_timer = null
    void persist_context(value)
  }, 500)
}

/**
 * 会话上下文压缩（手动）：把更早的短期记忆压成摘要并重写。
 * 任务进行中禁用——自动压缩在每轮 LLM 调用前接管，手动再压会与它抢同一份上下文。
 */
const context_compact_busy = ref(false)

async function handle_compact_context(): Promise<void> {
  const session_id = chat_session_id.value
  if (!session_id || context_compact_busy.value) return
  context_compact_busy.value = true
  try {
    const data = await compactSession(session_id)
    ElMessage.success(
      `已压缩：${data.before_tokens.toLocaleString('zh-CN')} → ${data.after_tokens.toLocaleString('zh-CN')} token（保留最近 ${data.kept_messages} 条，策略 ${data.strategy === 'llm' ? '模型摘要' : '规则摘要'}）`
    )
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '压缩上下文失败')
  } finally {
    context_compact_busy.value = false
  }
}

async function persist_context(value: number | null): Promise<void> {
  const agent_id = composer_agent_id.value
  if (agent_id == null) return
  const seq = ++context_seq
  context_saving.value = true
  try {
    await agent_store.updateAgent(agent_id, {
      max_context_tokens: context_update_payload(value, current_context_window.value)
    })
    if (seq !== context_seq) return
    await sync_composer_model(agent_id)
    ElMessage.success(
      value == null
        ? '已跟随模型最大上下文窗口'
        : `上下文已设为 ${context_update_payload(value, current_context_window.value).toLocaleString('zh-CN')} token（下一轮任务生效）`
    )
  } catch (error) {
    if (seq !== context_seq) return
    await sync_composer_model(agent_id).catch(() => undefined)
    ElMessage.error(error instanceof Error ? error.message : '保存上下文预算失败')
  } finally {
    if (seq === context_seq) context_saving.value = false
  }
}
const composer_workspace = ref('')
/** 新建任务所属项目（2026-12-11）：工作区由项目派生，未选项目不允许发送 */
const composer_project_id = ref<number | null>(null)
const composer_mode = ref<'plan' | 'goal'>('goal')
/**
 * 本次任务权限草稿（手动审批 / 自动审批 / 完全访问 / 只读）。
 * P0 权限语义：草稿只属于「下一次新建顶层任务」，默认 workspace_write；
 * 打开历史任务、刷新或完成任务都不会把旧任务权限（尤其 danger_full_access）写回草稿。
 */
const composer_permission = ref<PermissionMode>(DEFAULT_NEW_TASK_PERMISSION)

/** 每次进入新任务/新会话/选择任务时重置草稿，完全访问必须每次重新确认 */
function reset_permission_draft(): void {
  composer_permission.value = DEFAULT_NEW_TASK_PERMISSION
}
/** 输入条文本（可被空态建议胶囊预填） */
const composer_text = ref('')
/** 输入条附件（用户可增删；随「创建任务」提交为 attachments） */
const composer_attachments = ref<Attachment[]>([])

/* ------------------------------ 空态建议（真实可跑） ----------------------------- */
/**
 * 四个胶囊的提示词必须是当前系统真能执行的指令（02 任务书 §2.5）。
 * 图标色是 clone 里唯一的彩色装饰，写成页面局部变量（--pill-i1..4），不进 styles/ 令牌表。
 */
const starter_pills = [
  {
    key: 'files',
    label: '整理文件',
    prompt: '把 demo-workspace 下的 txt 文件按主题归类，并列出归类结果',
    icon: 'folder'
  },
  {
    key: 'search',
    label: '检索资料',
    prompt: '搜索最近关于本地部署的要点，整理成三条结论',
    icon: 'search'
  },
  {
    key: 'brief',
    label: '生成简报',
    prompt: '汇总今天的任务执行情况，生成一份不超过 300 字的简报',
    icon: 'doc'
  },
  {
    key: 'code',
    label: '代码检查',
    prompt: '检查 demo-workspace 下的文件里有没有明显问题，逐条列出',
    icon: 'code'
  }
] as const

/** 胶囊点击：填入输入框（不自动发送，用户仍可修改） */
function apply_pill(prompt: string): void {
  composer_text.value = prompt
}

/* --------------------------- 空态「最近的工作」 --------------------------- */
/**
 * 有历史会话的用户进入新任务空态时，优先展示真实「最近的工作」，
 * 点击直接恢复该会话；没有历史时才回退到固定快捷入口作为新用户引导。
 */
const recent_sessions = computed(() =>
  [...session_store.sessions]
    .sort((a, b) => {
      const ta = new Date(a.updated_at || a.last_message_at || 0).getTime()
      const tb = new Date(b.updated_at || b.last_message_at || 0).getTime()
      return (Number.isFinite(tb) ? tb : 0) - (Number.isFinite(ta) ? ta : 0)
    })
    .slice(0, 4)
)

/** 最近会话状态中文标签（无任务状态时不显示，避免出现「未知」） */
function recent_status_label(status: string | null): string {
  return status ? status_meta(status).label : ''
}

/** 相对时间：刚刚 / N 分钟前 / N 小时前 / N 天前 / M 月 D 日 */
function relative_time(iso: string | null | undefined): string {
  if (!iso) return ''
  const ts = new Date(iso).getTime()
  if (!Number.isFinite(ts)) return ''
  const diff = Date.now() - ts
  if (diff < 60_000) return '刚刚'
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)} 分钟前`
  if (diff < 86_400_000) return `${Math.floor(diff / 3_600_000)} 小时前`
  if (diff < 7 * 86_400_000) return `${Math.floor(diff / 86_400_000)} 天前`
  const d = new Date(ts)
  return `${d.getMonth() + 1} 月 ${d.getDate()} 日`
}

/* --------------------------- 空态快捷操作轮 --------------------------- */
/** 快捷轮的非「聚焦输入」动作 → 现有页面路由（只跳转，不改任何业务状态） */
const QUICK_ACTION_ROUTES: Record<string, string> = {
  search: '/search',
  tools: '/tools',
  agents: '/agents',
  schedules: '/schedules',
  voice: '/voice'
}

/**
 * 快捷操作轮 select：
 * - focus：只把焦点交给输入框（等 ComposerBar 渲染完再聚焦）；
 * - 其余：走既有路由（/search、/tools、/agents、/schedules、/voice）。
 * 空态不再展示整块快捷轮（只留问候 + Composer + 4 个建议胶囊），
 * 会话打开后以紧凑的「更多功能」入口恢复，动作与路由口径不变。
 */
function handle_quick_action(key: string): void {
  if (key === 'focus') {
    void nextTick(() => {
      const el = document.querySelector<HTMLTextAreaElement>('.composer__box textarea')
      el?.focus()
    })
    return
  }
  const target = QUICK_ACTION_ROUTES[key]
  if (target) void router.push(target)
}

/* -------------------------------- 数据派生 -------------------------------- */

/** 中栏会话头（真实：TaskDetail + AgentDetail；八态/预算/错误字段一并带出） */
const header = computed<WorkbenchTaskHeader | null>(() => {
  if (selected_task_id.value == null) return null
  const task = task_store.current_task
  if (!task || task.id !== selected_task_id.value) return null
  const agent = agent_store.current_agent
  const matched = agent && agent.id === task.agent_id ? agent : null
  return {
    id: task.id,
    title: task.title,
    status: String(task.status),
    command_mode: String(task.command_mode),
    workspace_path: task.workspace_path,
    agent_name: matched?.name ?? agent_store.agentNameMap[task.agent_id] ?? '',
    model_name: matched?.model_name ?? '',
    skills: matched
      ? matched.skills.map((s) => ({ id: s.id, skill_code: s.skill_code, name: s.name }))
      : [],
    started_at: task.started_at ?? null,
    completed_at: task.completed_at ?? null,
    error_message: task.error_message ?? null,
    result_summary: task.result_summary ?? null,
    retry_count: task.retry_count ?? 0,
    token_budget: task.token_budget ?? null,
    tokens_used: task.tokens_used ?? null,
    budget_exceeded: task.budget_exceeded === true,
    plan_steps: task.plan_steps ?? null
  }
})

/** 顶栏 AgentAvatar：当前输入条 Agent + 真实任务状态；无 Agent 时不显示 */
const composer_agent = computed(() => {
  const id = composer_agent_id.value
  if (id == null) return null
  const detail = agent_store.current_agent?.id === id ? agent_store.current_agent : null
  return {
    id,
    name: detail?.name ?? agent_store.agentNameMap[id] ?? `Agent #${id}`,
    avatar_type: detail?.avatar_type ?? null,
    avatar_color: detail?.avatar_color ?? null,
    state: derive_agent_avatar_state(header.value?.status)
  }
})

/**
 * 中栏会话消息：跨 task 合并（GET /sessions/{id}/messages 升序 + WS 增量 + 每轮 input_text 兜底）。
 * P4.5 起不再按 task_id 过滤 —— 一个会话包含多轮任务，消息流连续展示，
 * 轮次由 ConversationPanel 的任务卡片切分（:tasks 传会话内任务列表）。
 *
 * 数据源是 session_store.merged_messages：真实对话行 + 「取消/报错未落对话行」轮次的
 * input_text 合成 user 气泡（扇出 getTask 归并，见 stores/session）。这里再为当前任务补一条
 * 即时回显（扇出完成前 merged 尚未含本轮），guarded 去重 + 同口径 created_at，避免重复/跳位。
 */
const messages = computed<WorkbenchMessage[]>(() => {
  const list: WorkbenchMessage[] = session_store.merged_messages.map((m) => ({
    id: m.id,
    task_id: m.task_id ?? null,
    session_id: m.session_id ?? null,
    role: m.role,
    content: m.content,
    created_at: m.created_at,
    status: m.status,
    seq: m.seq,
    createdAt: Number.isNaN(Date.parse(m.created_at)) ? undefined : Date.parse(m.created_at),
    metadata: m.metadata as WorkbenchMessageMetadata | undefined
  }))
  const task = task_store.current_task
  if (task && task.input_text && !list.some((m) => m.task_id === task.id && m.role === 'user')) {
    const st = session_store.tasks.find((t) => t.id === task.id)
    const synthetic: WorkbenchMessage = {
      id: -task.id,
      task_id: task.id,
      session_id: task.session_id ?? null,
      role: 'user',
      content: task.input_text,
      created_at: task.started_at ?? st?.created_at ?? new Date().toISOString(),
      status: 'complete',
      metadata: { synthetic_instruction: true }
    }
    // 不按 createdAt 重排：插到同轮第一条消息之前，否则追加到末尾
    const first_idx = list.findIndex((m) => m.task_id === task.id)
    if (first_idx >= 0) list.splice(first_idx, 0, synthetic)
    else list.push(synthetic)
  }
  return list
})

/**
 * 中栏任务卡片（真实：GET /tasks?session_id={id}，按 created_at 升序）。
 * 状态用 tasks 列表 / 当前任务详情做一次覆盖，保证首屏之后状态点仍是实时的
 * （会话任务列表只在 openSession 时拉一次）。
 */
const session_tasks = computed<WorkbenchTaskCard[]>(() => {
  const live = new Map<number, { status: string; started_at: string | null; completed_at: string | null }>()
  for (const t of task_store.tasks) {
    live.set(t.id, { status: String(t.status), started_at: t.started_at ?? null, completed_at: t.completed_at ?? null })
  }
  const current = task_store.current_task
  if (current) {
    live.set(current.id, {
      status: String(current.status),
      started_at: current.started_at ?? null,
      completed_at: current.completed_at ?? null
    })
  }
  return session_store.tasks.map((t) => {
    const fresh = live.get(t.id)
    return {
      id: t.id,
      session_id: t.session_id ?? null,
      title: t.title || '',
      status: fresh?.status ?? String(t.status),
      command_mode: t.command_mode ? String(t.command_mode) : null,
      input_type: t.input_type ? String(t.input_type) : null,
      created_at: t.created_at,
      started_at: fresh?.started_at ?? t.started_at ?? null,
      completed_at: fresh?.completed_at ?? t.completed_at ?? null
    }
  })
})

/* ------------------------- 阶段分组（V6-W：只读后端 stage） ------------------------- */

/** 阶段分组展示项：会话内任务 + 后端派生 stage（缺失为 null，不伪造） */
interface StageBoardItem {
  id: number
  title: string
  stage: TaskStage | null
  group: TaskStageGroup
  priority: number
}

/**
 * 会话内任务的阶段：优先取任务详情（同一任务的最新派生值），
 * 其次列表接口返回的 stage，最后会话任务列表自带的 stage。
 */
const stage_items = computed<StageBoardItem[]>(() => {
  const stage_by_id = new Map<number, TaskStage | null>()
  for (const t of session_store.tasks) stage_by_id.set(t.id, t.stage ?? null)
  for (const t of task_store.tasks) {
    if (t.stage) stage_by_id.set(t.id, t.stage)
  }
  const current = task_store.current_task
  if (current?.stage) stage_by_id.set(current.id, current.stage)

  return session_tasks.value.map((t) => {
    const stage = stage_by_id.get(t.id) ?? null
    return {
      id: t.id,
      title: t.title || `任务 #${t.id}`,
      stage,
      group: stageGroup(stage),
      priority: stagePriority(stage)
    }
  })
})

/** 会话展示阶段 = 会话内任务中优先级最高的 stage（无 stage 时为 null） */
const session_stage = computed<TaskStage | null>(() => {
  let best: StageBoardItem | null = null
  for (const item of stage_items.value) {
    if (item.stage == null) continue
    if (!best || item.priority > best.priority) best = item
  }
  return best?.stage ?? null
})

/** 中栏执行步骤（真实：TaskDetail.steps，含 input_params / output_result） */
const steps = computed<WorkbenchStep[]>(() =>
  (task_store.current_task?.steps ?? []).map((s) => ({
    id: s.id,
    step_order: s.step_order,
    parent_step_id: s.parent_step_id ?? null,
    description: s.description,
    step_type: s.step_type ?? null,
    tool_used: s.tool_used,
    tags: s.tags ?? null,
    status: String(s.status),
    duration_ms: s.duration_ms,
    input_params: s.input_params ?? null,
    output_result: s.output_result ?? null,
    verification: s.verification ?? null
  }))
)

/** 实时进度（仅当 WS task_progress 对应当前任务时有效） */
const live = computed<{ order: number | null; progress: number | null; total: number | null }>(() => {
  const lp = task_store.live_progress
  const task = task_store.current_task
  if (lp && task && lp.task_id === task.id) {
    return { order: lp.step_order, progress: lp.progress, total: lp.total_steps }
  }
  return { order: null, progress: null, total: null }
})

/** 输入条可选 Agent（真实：Agent 列表） */
const agent_options = computed(() => agent_store.agents.map((a) => ({ id: a.id, name: a.name })))

/**
 * 预算叫停：只看 budget_exceeded 字段，不看 status。
 * 引擎可能把预算停止落成 waiting_input，也可能改成 error；两种都必须按预算处理。
 */
const budget_stopped = computed(() => task_store.current_task?.budget_exceeded === true)

/** 真正等用户说话：waiting_input 且不是预算叫停（plan 确认 / Agent 追问） */
const waiting_input = computed(
  () =>
    selected_task_id.value != null &&
    task_store.current_task?.status === 'waiting_input' &&
    !budget_stopped.value
)

/**
 * 输入条提交语义提示（真实）。
 * 说明「为什么是新建一轮执行」：task 是一次执行单元，没有独立 conversation 实体；
 * 同一 Agent 的对话上下文由私有短期记忆自动延续，故对用户等价于「在同一会话里继续说」。
 */
const composer_hint = computed(() => {
  if (budget_stopped.value) {
    return '预算已用尽：请在「用量与成本」调高预算，或新建任务。'
  }
  if (waiting_input.value) {
    return '任务正在等待输入：发送即回复，不新增任务。'
  }
  if (run_active.value) {
    return '运行中：发送将加入队列，可在步骤边界插话。'
  }
  const task = task_store.current_task
  if (task) {
    const name = agent_store.agentNameMap[task.agent_id] || `#${task.agent_id}`
    return `继续对话：沿用 Agent「${name}」与当前工作区。`
  }
  return ''
})

/**
 * 会话最新一轮任务：后端按它决定「续写」还是「新开」。
 * 它还在 planning/executing/retrying 时，POST /sessions/{id}/messages 会返回 40001，
 * 因此前端提前禁用发送（不是等报错再重试）。
 * P4.5：由 stores/session 的 latest_task 单一提供（会话内按 created_at 归并），
 * 旧任务（无会话聚合）回落当前任务详情。
 */
const session_latest = computed(() => session_store.latest_task ?? task_store.current_task)

/** 与后端 RUNNING_STATUSES（planning/executing/retrying）保持一致；waiting_input 允许续写 */
const SESSION_BLOCKING = ['planning', 'executing', 'retrying', 'paused']

/**
 * 与后端 RUNNING_STATUSES（planning/executing/retrying）保持一致；waiting_input 允许续写。
 * 真源 = 当前选中任务的实时状态：会话列表项（session_latest）在 WS/选中切换后可能滞后，
 * 不能作为唯一判据，否则运行中会误放开输入与队列插话。
 */
const session_run_status = computed(() =>
  String(task_store.current_task?.status ?? session_latest.value?.status ?? '')
)
const run_active = computed(() => SESSION_BLOCKING.includes(session_run_status.value))

/** 预算叫停时禁止发送（回复无处可去）；其余场景要求先选 Agent */
const composer_disabled = computed(() =>
  budget_stopped.value ? true : !waiting_input.value && !composer_agent_id.value
)

const composer_submit_label = computed(() => {
  if (waiting_input.value) return '回复'
  return task_store.current_task ? '继续对话' : '创建任务'
})

/** 非终态：可停止 */
const RUNNING_STATUSES = ['created', 'planning', 'executing', 'waiting_input', 'retrying', 'paused']
const TERMINAL_STATUSES = ['done', 'error', 'cancelled', 'failed']

/**
 * 当前未结束任务的实际权限（后端任务记录是唯一权威；旧任务未记录时为 null）。
 * 只用于输入条只读展示，绝不回写 composer_permission 草稿。
 */
const active_task_permission = computed<PermissionMode | null>(() => {
  const mode = task_store.current_task?.permission_mode
  return is_permission_mode(mode) ? mode : null
})

/** 当前任务未终结（含 waiting_input / paused）→ 权限只读展示，不允许在输入条修改 */
const permission_locked = computed(() => {
  const task = task_store.current_task
  return !!task && RUNNING_STATUSES.includes(String(task.status))
})

const can_stop = computed(() => {
  const task = task_store.current_task
  if (!task || budget_stopped.value) return false
  return RUNNING_STATUSES.includes(String(task.status))
})

/** 压缩按钮禁用原因：只有任务运行中才禁用（自动压缩接管），压缩执行中自己也禁用 */
const context_compact_hint = computed(() => {
  if (context_compact_busy.value) return '压缩中，请稍候'
  if (can_stop.value) return '任务进行中，自动压缩接管'
  return ''
})

const context_compact_disabled = computed(() => context_compact_busy.value || can_stop.value)

/** AA-18：只有真正执行中的任务可暂停；等待输入/暂停态不显示 */
const can_pause = computed(() => {
  const task = task_store.current_task
  if (!task || budget_stopped.value) return false
  return ['executing', 'retrying'].includes(String(task.status))
})

/** AA-18：暂停态可恢复 */
const can_resume = computed(() => {
  const task = task_store.current_task
  if (!task || budget_stopped.value) return false
  return String(task.status) === 'paused'
})

/** 终态：可重试（error / cancelled / done）；预算叫停不提供重试（没有改预算的接口，点了也没用） */
const can_retry = computed(() => {
  const task = task_store.current_task
  if (!task || budget_stopped.value) return false
  return ['error', 'cancelled', 'done'].includes(String(task.status))
})

/* ------------------------------ 停止：两个瞬间 ----------------------------- */

/**
 * 停止的两个瞬间（唯一真源）：
 *   idle      → 可点
 *   requested → 已发出请求（POST /tasks/{id}/stop 已受理），等独立详情确认
 *   stopped   → 独立 GET /tasks/{id} 返回 status=cancelled 后才置位
 *   failed    → 请求本身失败（错误可见）
 */
type StopPhase = 'idle' | 'requested' | 'stopped' | 'failed'
const stop_phase = ref<StopPhase>('idle')
const stop_error = ref('')

/** 停止确认轮询（真实状态确认；不推进任何进度/打勾） */
const STOP_CONFIRM_INTERVAL_MS = 900
const STOP_CONFIRM_MAX_TRIES = 20
let stop_confirm_timer: ReturnType<typeof setInterval> | null = null
let stop_confirm_tries = 0

function stop_stop_confirm(): void {
  if (stop_confirm_timer !== null) {
    clearInterval(stop_confirm_timer)
    stop_confirm_timer = null
  }
  stop_confirm_tries = 0
}

/**
 * 开始确认：每 900ms 拉一次真实详情，看到 status=cancelled 才切「已安全停止」。
 * 第一次确认刻意等到第一个周期之后 —— 让用户真实看到「停止请求已发出」这一瞬间；
 * 这不是用定时器演状态，状态仍由服务端返回决定。
 */
function start_stop_confirm(task_id: number): void {
  stop_stop_confirm()
  stop_confirm_timer = setInterval(async () => {
    stop_confirm_tries += 1
    try {
      await task_store.fetchTaskDetail(task_id)
    } catch {
      // 单次拉取失败不改变停止请求状态，下一个周期继续确认
    }
    const status = String(task_store.current_task?.status ?? '')
    if (status === 'cancelled') {
      stop_phase.value = 'stopped'
      stop_stop_confirm()
      ElMessage.success('已安全停止（服务端已确认）')
      void task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
      void load_outputs()
      return
    }
    if (TERMINAL_STATUSES.includes(status) || stop_confirm_tries >= STOP_CONFIRM_MAX_TRIES) {
      // 没等到 cancelled：保留「请求已发出」，交给主轮询继续确认（绝不伪造「已停止」）
      stop_stop_confirm()
    }
  }, STOP_CONFIRM_INTERVAL_MS)
}

/** 点击停止：POST /tasks/{id}/stop（受理即显示「请求已发出」，不直接宣告停止） */
async function handle_stop(): Promise<void> {
  const task = task_store.current_task
  if (!task || stop_phase.value === 'requested') return
  stop_phase.value = 'requested'
  stop_error.value = ''
  try {
    await stopTask_api(task.id)
    start_stop_confirm(task.id)
  } catch (error) {
    stop_phase.value = 'failed'
    stop_error.value = error instanceof Error ? error.message : '停止请求失败'
  }
}

/** AA-18：暂停运行中任务（安全边界生效；状态回执由详情/WS 同步） */
async function handle_pause(): Promise<void> {
  const task = task_store.current_task
  if (!task) return
  try {
    await pauseTask_api(task.id)
    ElMessage.success('暂停请求已发出，将在安全边界生效')
    void task_store.fetchTaskDetail(task.id)
    void task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
  } catch {
    // 统一错误提示（request.ts）
  }
}

/** AA-18：从安全边界恢复暂停任务 */
async function handle_resume(): Promise<void> {
  const task = task_store.current_task
  if (!task) return
  try {
    await resumeTask_api(task.id)
    ElMessage.success('已从安全边界恢复执行')
    start_task_poll()
    void task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
  } catch {
    // 统一错误提示（request.ts）
  }
}

/** 重试：真实 POST /tasks/{id}/retry，随后恢复轮询 */
async function handle_retry(): Promise<void> {
  const task = task_store.current_task
  if (!task) return
  stop_phase.value = 'idle'
  stop_error.value = ''
  try {
    await task_store.retryTask(task.id)
    ElMessage.success('已发起重试')
    start_task_poll()
    void task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
  } catch {
    // 统一错误提示（request.ts）
  }
}

/* --------------------------------- 产出 -------------------------------- */

/** 当前任务的产出文件（GET /outputs 按 task_id 过滤；不做假条目） */
const outputs = ref<OutputItem[]>([])
const outputs_error = ref('')

async function load_outputs(): Promise<void> {
  const task_id = task_store.current_task?.id
  outputs_error.value = ''
  if (!task_id) {
    outputs.value = []
    return
  }
  try {
    const result = await listOutputs({ page: 1, size: 100 })
    outputs.value = (result.records ?? []).filter(
      (o) => o.task_id === task_id && !o.is_deleted
    )
  } catch (error) {
    outputs.value = []
    outputs_error.value = error instanceof Error ? error.message : '产出列表加载失败'
  }
}

/** 右栏工作区（浏览器式标签）：产出/文件/网页都在这里打开，不再用弹窗 */
const right_workspace_ref = ref<{
  open_output: (output: OutputItem) => void
  open_file: (path: string, task_id?: number | null, line?: number) => void
  open_diff: (path: string, language: string, lines: import('@/react/chat/types').DiffLine[]) => void
  open_terminal_result: (payload: {
    command: string
    output: string
    exitCode?: number
  }) => void
  open_link: (url: string) => void
  open_task_tab: () => void
  open_files_tab: () => void
  open_changes_tab: () => void
  open_terminal_tab: () => void
  open_sites_tab: () => void
  open_side_chat: () => void
  open_spec: (seed?: string) => void
  open_browser: (url?: string) => void
  open_workspace: () => void
} | null>(null)

function open_preview(output: OutputItem): void {
  right_workspace_ref.value?.open_output(output)
}

/**
 * 输入条 ＋ 菜单里的区域命令：先确保右栏/抽屉可见，再下发命令。
 * 窄屏抽屉首次打开时 React 还没挂载，run_workspace_command 会排队到登记后补发。
 */
function on_composer_open_zone(
  zone: 'sidechat' | 'browser' | 'spec',
  seed?: string
): void {
  if (narrow.value) tracker_drawer.value = true
  else tracker_visible.value = true
  run_workspace_command((commands) => {
    if (zone === 'sidechat') commands.open_side_chat()
    else if (zone === 'browser') commands.open_browser()
    else commands.open_spec(seed)
  })
}

/** 规格面板「用规格创建任务」：填入输入条并聚焦，不自动发送 */
function apply_spec_to_composer(text: string): void {
  composer_text.value = text
  void nextTick(() => {
    const el = document.querySelector<HTMLTextAreaElement>('.composer__box textarea')
    el?.focus()
  })
}

/** 确保右侧面板（桌面内嵌 / 窄屏抽屉）可见 */
function ensure_workspace_visible(): void {
  if (narrow.value) tracker_drawer.value = true
  else tracker_visible.value = true
}

/** 会话消息里的链接：网页 → 浏览器标签；文件路径 → 文件标签 */
function on_message_link(url: string): void {
  ensure_workspace_visible()
  run_workspace_command((commands) => commands.open_link(url))
}

/** 正文行内文件 chip / 产物文件：在右侧文件标签打开并定位到行 */
function on_message_open_file(path: string, line?: number): void {
  ensure_workspace_visible()
  run_workspace_command((commands) => {
    if (line != null) commands.open_link(`${path}:${line}`)
    else commands.open_link(path)
  })
}

/** 正文 Diff 块：在右侧面板以 Diff 标签打开 */
function on_message_open_diff(
  path: string,
  language: string,
  lines: import('@/react/chat/types').DiffLine[]
): void {
  ensure_workspace_visible()
  run_workspace_command((commands) => commands.open_diff(path, language, lines))
}

/** 正文终端块：在右侧面板以终端标签打开 */
function on_message_open_terminal(payload: {
  command: string
  output: string
  exitCode?: number
}): void {
  ensure_workspace_visible()
  run_workspace_command((commands) => commands.open_terminal_result(payload))
}

/* ---------------- P1-A 完成摘要动作 ---------------- */

/** 查看文件：打开右侧文件标签（桌面内嵌 / 窄屏抽屉） */
function on_summary_open_files(): void {
  ensure_workspace_visible()
  run_workspace_command((commands) => commands.open_files_tab())
}

/** 查看差异：打开右侧变更标签 */
function on_summary_open_changes(): void {
  ensure_workspace_visible()
  run_workspace_command((commands) => commands.open_changes_tab())
}

/** 继续优化：把后续指令预填到输入框并聚焦，不自动发送 */
function on_summary_continue_optimize(): void {
  if (!composer_text.value.trim()) composer_text.value = '基于本次任务的结果继续优化：'
  void nextTick(() => {
    const el = document.querySelector<HTMLTextAreaElement>('.composer__box textarea')
    el?.focus()
  })
}

/** 重置会话：清空当前会话本地存储并回到空态初始界面 */
function handle_reset_session(): void {
  const sid = session_store.current_session_id
  if (sid) session_store.reset_session(sid)
  else session_store.reset_current()
  start_new_task()
  ElMessage.success('会话已重置')
}

/** 第二右栏快捷操作 → 右栏标签 */
function on_insights_open_tab(
  kind: 'task' | 'files' | 'browser' | 'sidechat' | 'changes' | 'terminal' | 'sites'
): void {
  const workspace = right_workspace_ref.value
  if (!workspace) return
  if (kind === 'task') workspace.open_task_tab()
  else if (kind === 'files') workspace.open_files_tab()
  else if (kind === 'browser') workspace.open_browser()
  else if (kind === 'sidechat') workspace.open_side_chat()
  else if (kind === 'changes') workspace.open_changes_tab()
  else if (kind === 'terminal') workspace.open_terminal_tab()
  else if (kind === 'sites') workspace.open_sites_tab()
}

/** 在系统资源管理器打开当前工作区（桌面壳）；浏览器模式复制路径 */
async function open_workspace_explorer(): Promise<void> {
  const workspace =
    task_store.current_task?.workspace_path || composer_workspace.value || ''
  if (!workspace) {
    ElMessage.info('当前任务没有工作区路径')
    return
  }
  try {
    const resolved = await resolveWorkspace(workspace)
    const host = resolved.host_path || resolved.normalized_path || workspace
    if (is_desktop()) {
      const result = await desktop_open_in_explorer(host)
      if (result.ok) {
        ElMessage.success('已在资源管理器打开工作区')
      } else {
        ElMessage.error(result.error || '打开资源管理器失败')
      }
      return
    }
    try {
      await navigator.clipboard.writeText(host)
      ElMessage.success(`浏览器模式无法打开资源管理器，路径已复制：${host}`)
    } catch {
      ElMessage.info(`工作区路径：${host}`)
    }
  } catch (e) {
    ElMessage.error(e instanceof Error ? e.message : '工作区路径解析失败')
  }
}

/* --------------------------------- 生命周期 -------------------------------- */

/**
 * 当前任务轮询：WS 只推增量（task_progress），没有终态事件，
 * 任务结束后前端会一直停在 executing。故非终态时每 4s 拉一次**当前任务详情**；
 * 进入终态即停。这是「读真实状态」，不是「推进进度」。
 */
let task_poll_timer: ReturnType<typeof setInterval> | null = null

function stop_task_poll(): void {
  if (task_poll_timer !== null) {
    clearInterval(task_poll_timer)
    task_poll_timer = null
  }
}

function start_task_poll(): void {
  stop_task_poll()
  task_poll_timer = setInterval(async () => {
    const task = task_store.current_task
    if (!task) {
      stop_task_poll()
      return
    }
    if (TERMINAL_STATUSES.includes(String(task.status))) {
      stop_task_poll()
      return
    }
    try {
      await task_store.fetchTaskDetail(task.id)
      const updated = task_store.current_task
      if (!updated) return
      // 停止请求已发出：主轮询看到 cancelled 也切到「已安全停止」
      if (String(updated.status) === 'cancelled' && stop_phase.value === 'requested') {
        stop_phase.value = 'stopped'
        stop_stop_confirm()
      }
      // 同步侧栏列表状态（避免闪烁）
      const idx = task_store.tasks.findIndex((t) => t.id === updated.id)
      if (idx !== -1) {
        task_store.tasks[idx] = {
          ...task_store.tasks[idx],
          status: updated.status,
          title: updated.title
        }
      }
      if (TERMINAL_STATUSES.includes(String(updated.status))) {
        stop_task_poll()
        void task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
        void load_outputs()
        // 终态后用持久化消息重新对账：替换 id=0 实时回显，避免回显/落库行双气泡。
        const sid = session_store.current_session_id
        if (sid) {
          void session_store.reconcileSessionMessages(sid).catch(() => undefined)
        }
      }
    } catch {
      // 忽略轮询错误
    }
  }, 4000)
}

/* --------------------------- 响应式（中栏 + 右栏） --------------------------- */
/** <1320：右栏变抽屉（1200–1319 中栏会被右栏挤窄，故提前收起） */
const narrow = ref(false)
const tracker_drawer = ref(false)
/** 窄屏右栏抽屉：dialog 语义 + 焦点圈定 + 关闭后回焦 */
const drawer_el = ref<HTMLElement | null>(null)
let drawer_return_focus: HTMLElement | null = null
let drawer_inert_target: HTMLElement | null = null

function drawer_focusables(): HTMLElement[] {
  const el = drawer_el.value
  if (!el) return []
  return Array.from(
    el.querySelectorAll<HTMLElement>(
      'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )
  )
}

function focus_drawer_first(): void {
  const first = drawer_focusables()[0]
  if (first) first.focus()
  else drawer_el.value?.focus()
}

function on_drawer_keydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    event.preventDefault()
    tracker_drawer.value = false
    return
  }
  if (event.key !== 'Tab') return
  const items = drawer_focusables()
  if (!items.length) {
    event.preventDefault()
    return
  }
  const first = items[0]
  const last = items[items.length - 1]
  const active = document.activeElement
  const inside = drawer_el.value?.contains(active) ?? false
  if (event.shiftKey && (active === first || !inside)) {
    event.preventDefault()
    last.focus()
  } else if (!event.shiftKey && (active === last || !inside)) {
    event.preventDefault()
    first.focus()
  }
}

watch([tracker_drawer, narrow], ([open, is_narrow]) => {
  const active = open && is_narrow
  if (active) {
    if (!drawer_return_focus) {
      drawer_return_focus =
        document.activeElement instanceof HTMLElement ? document.activeElement : null
    }
    const app = document.getElementById('app')
    if (app) {
      app.setAttribute('inert', '')
      drawer_inert_target = app
    }
    void nextTick(focus_drawer_first)
    return
  }
  if (drawer_inert_target) {
    drawer_inert_target.removeAttribute('inert')
    drawer_inert_target = null
  }
  if (drawer_return_focus) {
    drawer_return_focus.focus()
    drawer_return_focus = null
  }
})

onUnmounted(() => {
  if (drawer_inert_target) drawer_inert_target.removeAttribute('inert')
})

const TRACKER_KEY = 'verbot.wb.tracker.visible'
const tracker_visible = ref(true)

/* ---------------- 第二右栏（洞察）：状态持久化 ---------------- */
const INSIGHTS_KEY = 'verbot.insights.open'
const insights_open = ref(false)

function read_insights_pref(): void {
  try {
    insights_open.value = localStorage.getItem(INSIGHTS_KEY) === '1'
  } catch {
    insights_open.value = false
  }
}

function set_insights_open(value: boolean): void {
  insights_open.value = value
  try {
    localStorage.setItem(INSIGHTS_KEY, value ? '1' : '0')
  } catch {
    /* 隐私模式下只失去持久化 */
  }
}

/* ---------------- 多 Agent 并发面板（原任务中心迁移到工作台） ---------------- */
const COLLAB_KEY = 'verbot.wb.collab_open'
const collab_open = ref(false)

/**
 * 是否有真实的多 Agent 并发活动（只读既有数据，不新增请求）：
 * - 实时状态表（WS agent_status / task_progress 驱动）里 ≥2 个 Agent 正在执行；
 * - 或当前任务本身就是某个父任务拆出的子任务（parent_task_id 非空）。
 * 无活动时「多 Agent 并发状态」条不出现，避免会话页首屏叠两条空工具栏。
 */
const multi_agent_running_count = computed(
  () =>
    agent_store.realtimeList.filter((s) => s.status === 'running' && s.task_id != null).length
)
const multi_agent_active = computed(
  () => multi_agent_running_count.value >= 2 || task_store.current_task?.parent_task_id != null
)

/** 并发活动开始 → 默认展开一次；用户仍可手动收起（偏好写本地） */
watch(multi_agent_active, (active, previous) => {
  if (active && !previous) collab_open.value = true
})

function read_collab_pref(): void {
  try {
    collab_open.value = localStorage.getItem(COLLAB_KEY) === '1'
  } catch {
    collab_open.value = false
  }
}

function toggle_collab(): void {
  collab_open.value = !collab_open.value
  try {
    localStorage.setItem(COLLAB_KEY, collab_open.value ? '1' : '0')
  } catch {
    // 隐私模式下只失去持久化
  }
}

function read_tracker_pref(): void {
  try {
    tracker_visible.value = localStorage.getItem(TRACKER_KEY) !== '0'
  } catch {
    tracker_visible.value = true
  }
}

function toggle_tracker(): void {
  if (narrow.value) {
    tracker_drawer.value = !tracker_drawer.value
    return
  }
  tracker_visible.value = !tracker_visible.value
  try {
    localStorage.setItem(TRACKER_KEY, tracker_visible.value ? '1' : '0')
  } catch {
    // 隐私模式下只失去持久化
  }
}

/** 顶栏侧栏开关：窄屏开抽屉，桌面端折叠/展开左侧栏 */
function on_toggle_sidebar(): void {
  if (narrow.value) {
    ui.toggleSide()
    return
  }
  ui.toggleSideCollapsed()
}

let mq_narrow: MediaQueryList | null = null

function on_narrow_change(event: MediaQueryListEvent): void {
  narrow.value = event.matches
  if (!narrow.value) tracker_drawer.value = false
}

/** Esc 关闭本页抽屉（弹窗各自处理自己的 Esc，不抢） */
function on_global_key(event: KeyboardEvent): void {
  if (event.key !== 'Escape') return
  if (tracker_drawer.value) tracker_drawer.value = false
}

/* --------------------------------- 加载 -------------------------------- */

onMounted(() => {
  read_tracker_pref()
  read_insights_pref()
  read_collab_pref()
  sync_media()
  window.addEventListener('keydown', on_global_key)
  void load_all()
  /*
   * 预填兜底：别的页面（如技能页「用这个技能建任务」）会先写 composer_prefill 再跳过来。
   * 那一刻本组件还没挂载，下面的 watch(new_task_open) 不会触发，所以挂载时再消费一次。
   */
  if (ui.composer_prefill) {
    composer_text.value = ui.composer_prefill
    ui.composer_prefill = ''
  }
  /*
   * 会话页：/chat/:session_id（P4.5 侧栏历史唯一入口）。
   * 消息按会话拉取（跨 task 合并），任务详情只用于中栏头部/步骤。
   */
  const route_session = route.params.session_id
  if (typeof route_session === 'string' && route_session) {
    void open_session_route(route_session)
    return
  }
  // legacy /dashboard?task=123 由 query.task 的 immediate watch 统一处理（select_task + 归一 URL），
  // 这里不再重复选中，避免与 watch 双调用。
  /*
   * /tasks?new=1（侧栏「新建任务」）与 /tasks/new 都重定向到这里。
   * 消费后把查询串抹掉，避免刷新时又进入新会话态。
   */
  if (route.query.new != null) {
    start_new_task()
    void router.replace({ name: 'dashboard' })
  }
})

function sync_media(): void {
  const tracker_mq = window.matchMedia('(max-width: 1319px)')
  narrow.value = tracker_mq.matches
  mq_narrow = tracker_mq
  tracker_mq.addEventListener('change', on_narrow_change)
}

onUnmounted(() => {
  stop_task_poll()
  stop_stop_confirm()
  window.removeEventListener('keydown', on_global_key)
  mq_narrow?.removeEventListener('change', on_narrow_change)
  if (context_timer !== null) {
    clearTimeout(context_timer)
    context_timer = null
  }
  if (thinking_timer !== null) {
    clearTimeout(thinking_timer)
    thinking_timer = null
  }
})

/** 首次加载：会话列表（侧栏）+ 任务列表 + Agent 列表 + 实时状态 并行拉取 */
async function load_all(): Promise<void> {
  error_message.value = ''
  const results = await Promise.allSettled([
    session_store.fetchSessions(),
    task_store.fetchTasks({ page: 1, size: 50 }),
    agent_store.fetchAgents({ page: 1, size: 50 }),
    agent_store.fetchRealtimeStatus(),
    model_store.fetchModels()
  ])
  const failed = results.find((r) => r.status === 'rejected')
  if (failed && failed.status === 'rejected') {
    const reason: unknown = failed.reason
    error_message.value = reason instanceof Error ? reason.message : '加载工作台数据失败'
  }
  // 不自动选中历史任务：首屏停留空态，由用户点选对话 / 新建任务进入会话态
  if (composer_agent_id.value == null && agent_store.agents.length === 1) {
    composer_agent_id.value = agent_store.agents[0].id
  }
}

/** 选择任务：拉详情 + 打开其所属会话（会话消息 + 会话内任务）+ Agent 详情 + 产出 */
async function select_task(task_id: number): Promise<void> {
  stop_stop_confirm()
  reset_permission_draft()
  selected_task_id.value = task_id
  error_message.value = ''
  stop_phase.value = 'idle'
  stop_error.value = ''
  tracker_drawer.value = false
  task_detail_loading.value = true
  try {
    await task_store.fetchTaskDetail(task_id)
  } catch (error) {
    error_message.value = error instanceof Error ? error.message : '加载任务详情失败'
    return
  } finally {
    task_detail_loading.value = false
  }
  const task = task_store.current_task
  if (!task) return

  /*
   * 采用该任务所属的会话：后续在同一聊天区提交时原样带回，侧栏才归并得出轮次。
   * P4.5：聊天源改为 stores/session，这里显式 openSession(session_id)；
   * 旧任务（session_id 为空）按迁移口径 legacy-<task_id> 兜底。
   */
  composer_workspace.value = task.workspace_path || ''
  composer_agent_id.value = task.agent_id
  composer_attachments.value = task.attachments ?? []

  await Promise.allSettled([
    session_store.openSession(task.session_id ?? `legacy-${task.id}`),
    agent_store.fetchAgentDetail(task.agent_id),
    load_outputs()
  ])

  if (TERMINAL_STATUSES.includes(String(task.status))) {
    stop_task_poll()
  } else {
    start_task_poll()
  }

  /*
   * 归一 URL：legacy /tasks/:id 重定向落到裸 /dashboard?task=，选中后把地址栏改成会话级
   * /chat/:session_id?task=（刷新即可恢复整段会话）。只在真实 session_id 存在且当前停在
   * 裸 dashboard 时 replace；旧任务（无会话聚合）保持 /dashboard?task=，不伪造会话路由。
   * replace 后 params watch 因 sid===current_session_id 而跳过重开（见下方守卫）。
   */
  const real_sid = task.session_id
  if (real_sid && route.name === 'dashboard') {
    void router.replace({
      name: 'chat_session',
      params: { session_id: real_sid },
      query: { ...route.query }
    })
  }
}

/**
 * 打开会话路由（/chat/:session_id）：恢复该会话的消息流与会话内任务列表，
 * 并选中会话最新一轮任务驱动中栏头部 / 步骤 / 停止与重试。
 */
async function open_session_route(session_id: string): Promise<void> {
  if (!session_id) return
  reset_permission_draft()
  stop_stop_confirm()
  stop_task_poll()
  error_message.value = ''
  stop_phase.value = 'idle'
  stop_error.value = ''
  tracker_drawer.value = false
  // 窄屏点选会话后收起左侧栏抽屉（桌面端侧栏常驻，closeSide 无视觉副作用）
  ui.closeSide()
  // 先用侧栏已知的最近任务占位，避免 openSession 期间闪回空态
  selected_task_id.value =
    session_store.sessions.find((s) => s.session_id === session_id)?.last_task_id ?? null
  await session_store.openSession(session_id)
  const latest = session_store.latest_task
  if (!latest) {
    selected_task_id.value = null
    task_store.current_task = null
    outputs.value = []
    return
  }
  selected_task_id.value = latest.id
  // Agent/工作区以会话锁定值为准（会话创建后不可变），列表项不含 workspace_path
  const sess = session_store.sessions.find((s) => s.session_id === session_id)
  composer_agent_id.value = sess?.agent_id ?? latest.agent_id
  composer_project_id.value = sess?.project_id ?? null
  composer_workspace.value = sess?.workspace_path || ''
  await Promise.allSettled([
    task_store.fetchTaskDetail(latest.id),
    agent_store.fetchAgentDetail(latest.agent_id),
    load_outputs()
  ])
  // P0：历史/旧会话的权限只作为该任务的事实展示，不写入下一次新任务的权限草稿
  if (TERMINAL_STATUSES.includes(String(latest.status))) {
    stop_task_poll()
  } else {
    start_task_poll()
  }
}

/** 「新建任务」：清空选择回到空态（由 ui.store 开关驱动，与侧栏解耦） */
function start_new_task(): void {
  stop_stop_confirm()
  stop_task_poll()
  selected_task_id.value = null
  task_store.current_task = null
  // 新任务默认直接执行（goal），不再进入计划确认；权限草稿每次回到手动审批
  composer_mode.value = 'goal'
  reset_permission_draft()
  // 新聊天区 = 新会话：清空 stores/session 的当前会话与消息/任务，第一次提交时生成 session_id
  session_store.reset_current()
  composer_text.value = ui.composer_prefill || ''
  ui.composer_prefill = ''
  composer_attachments.value = []
  // 新任务的工作区来自项目（侧栏已保证选中/创建）；未选中时保持空，发送前拦截。
  const project = project_store.selected_project
  composer_project_id.value = project?.id ?? null
  composer_workspace.value = project?.workspace_path || ''
  stop_phase.value = 'idle'
  stop_error.value = ''
  outputs.value = []
  // 从会话页点「新建」时回到 /dashboard，避免地址栏与聊天区不一致
  if (route.name === 'chat_session') void router.replace({ name: 'dashboard' })
}

watch(
  () => ui.new_task_open,
  (open) => {
    if (open) {
      start_new_task()
      ui.closeNewTask()
    }
  },
  { immediate: true }
)

/*
 * 会话路由切换：/chat/A → /chat/B（侧栏点选）时组件被复用，
 * 必须监听路由参数重新打开会话；退回 /dashboard（如侧栏删除了当前会话）时清空当前会话态，
 * 避免残留已删除会话的消息与任务。
 */
watch(
  () => route.params.session_id,
  (sid, prev) => {
    if (typeof sid === 'string' && sid) {
      // select_task 归一 URL 后 sid 已等于当前会话：跳过重开，避免双拉与抽屉/选中态被重置
      if (sid !== session_store.current_session_id) void open_session_route(sid)
      return
    }
    // 带 ?task= 退回裸 dashboard 是 legacy 归一前的中间态，不清空会话（watch 会接手 select_task）
    if (route.query.task != null) return
    if (typeof prev === 'string' && prev) start_new_task()
  }
)

/* --------------------------------- 提交动作 -------------------------------- */

/** 新会话标识：后端允许客户端先建会话（未使用的 session_id 直接可用） */
function new_session_id(): string {
  const c = globalThis.crypto
  if (c && typeof c.randomUUID === 'function') return c.randomUUID()
  return `sess-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
}

/**
 * 输入条提交：统一走会话消息接口。
 *
 * - 同一聊天区再发一条 → POST /sessions/{session_id}/messages；
 *   服务端按会话最新一条任务决定续写（action=input）或新开（action=created），
 *   前端不再自己判断 waiting_input / done 等状态机。
 * - 新聊天区 → 生成 session_id 后同样走该接口（服务端建任务并立即执行）。
 * - 40001（最新一条还在执行）只提示等待，不重试；正常情况下发送键已被 send_blocked 禁用。
 */
/** 发送失败时恢复草稿；只在输入框当前为空时恢复，避免覆盖用户新输入 */
function restore_composer_draft(text: string): void {
  if (!composer_text.value.trim()) composer_text.value = text
}

/**
 * 是否为「会话最新任务仍在运行」导致的 40001。
 *
 * <p>40001 是通用参数/状态错误码（如工作区路径非法），只有明确携带
 * 任务进行中语义时才应入队兜底，否则会把真实报错吞进消息队列。</p>
 */
function is_session_task_busy_error(error: unknown): boolean {
  return (
    error instanceof ApiError &&
    error.code === 40001 &&
    /最新任务仍在进行中|等待结束或先停止/.test(error.message || '')
  )
}

async function handle_submit(text: string): Promise<void> {
  // 有挂起的提问时，直接发送 = 跳过提问：先确认（可勾选不再提醒），
  // 再让 Agent 按默认假设续跑，消息进入队列等本轮结束。
  if (composer_clarify.value) {
    if (clarify_skip_quiet.value) {
      await skip_clarify_and_queue(text)
      return
    }
    pending_skip_text = text
    clarify_confirm_open.value = true
    return
  }
  if (budget_stopped.value) {
    restore_composer_draft(text)
    return
  }
  if (run_active.value) {
    // SE-7F：运行中不再拦截输入，改为入队（run 结束按序 flush；可 ∧ 提升为步骤边界插话）
    enqueue_outbox(text)
    return
  }

  /*
   * 真正等用户说话（plan 确认 / Agent 追问）→ POST /tasks/{id}/input。
   * 400/404 说明挂起的运行上下文已不在：提示「已无法续写」并刷新详情，不重试。
   */
  if (waiting_input.value && task_store.current_task) {
    const task = task_store.current_task
    submitting.value = true
    try {
      // 等待输入续写 = 原任务继续执行，不新建任务、不改变原任务权限（后端会忽略任何 permission_mode）
      await submitTaskInput(task.id, { content: text, input_type: 'text' }, { silent: true })
      ElMessage.success('已回复，等待 Agent 继续执行')
      await task_store.fetchTaskDetail(task.id).catch(() => undefined)
      await task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
      await load_outputs()
    } catch (error) {
      const code = error instanceof ApiError ? error.code : -1
      if (code === 40001 || code === 40401 || code === 400 || code === 404) {
        ElMessage.warning('该任务已无法续写')
        await task_store.fetchTaskDetail(task.id).catch(() => undefined)
      } else {
        ElMessage.error(error instanceof Error ? error.message : '回复失败')
        restore_composer_draft(text)
      }
    } finally {
      submitting.value = false
    }
    return
  }

  if (!composer_agent_id.value) {
    ElMessage.warning('请选择执行 Agent')
    restore_composer_draft(text)
    return
  }
  if (!chat_session_id.value && composer_project_id.value == null) {
    ElMessage.warning('请先在左侧选择或创建项目')
    restore_composer_draft(text)
    return
  }

  const sid = chat_session_id.value ?? new_session_id()
  // 乐观插入：用户消息立即上屏到数组末尾，不等接口返回
  if (sid !== session_store.current_session_id) session_store.begin_session(sid)
  const optimistic = session_store.append_local_message(sid, 'user', text, null, {
    optimistic: true
  })
  submitting.value = true
  let accepted = false
  try {
    const data = await sendSessionMessage(sid, {
      content: text,
      input_type: 'text',
      // 新开任务时必填；续写时服务端忽略
      agent_id: composer_agent_id.value,
      command_mode: composer_mode.value,
      project_id: composer_project_id.value,
      workspace_path: composer_workspace.value,
      permission_mode: composer_permission.value,
      attachments: composer_attachments.value.length ? composer_attachments.value : null
    })
    accepted = true
    if (data.action === 'created') {
      // 新任务已受理：权限草稿立刻回到默认，下一次新任务不会沿用本次完全访问
      reset_permission_draft()
    }
    if (optimistic) {
      const key = optimistic.client_id ?? optimistic.id
      // 服务端确认只做 task_id / id 映射，不重建数组、不重排
      session_store.bind_local_message_task(sid, key, data.task_id)
      const server_user_message_id = (data as { user_message_id?: number }).user_message_id
      if (typeof server_user_message_id === 'number' && server_user_message_id > 0) {
        session_store.map_local_message_id(sid, key, server_user_message_id, data.task_id)
      }
    }
    /*
     * 会话标识由 stores/session 单一持有：这里只刷新侧栏（新会话立刻出现一行），
     * 真正的 openSession 交给 select_task —— 以任务详情里的 session_id 为准。
     */
    await session_store.fetchSessions().catch(() => undefined)
    await task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
    if (data.action === 'created') {
      ElMessage.success(
        composer_mode.value === 'plan'
          ? '已开启只读计划任务（不写文件，会向你确认细节）'
          : '已开启新一轮执行'
      )
      // Plan 只作用于本轮任务；新任务默认回到直接执行
      composer_mode.value = 'goal'
    } else {
      ElMessage.success('已发送到当前任务')
    }
    // created=新任务；input=被续写的任务。两种都把聊天区切到响应里的 task_id
    await select_task(data.task_id)
  } catch (error) {
    if (is_session_task_busy_error(error)) {
      // 竞态兜底：状态尚未刷新到运行中 → 入队，等本次 run 结束再发（不重试风暴）
      ElMessage.warning(error instanceof Error ? error.message : '会话里最新一条任务还在执行，已加入队列')
      if (optimistic) session_store.remove_local_message(sid, optimistic.client_id ?? optimistic.id)
      enqueue_outbox(text)
    } else {
      ElMessage.error(error instanceof Error ? error.message : '发送失败')
      // 请求未被后端受理时才恢复草稿；已创建任务后 select_task 失败不恢复，避免重复提交
      if (!accepted) {
        if (optimistic) session_store.remove_local_message(sid, optimistic.client_id ?? optimistic.id)
        restore_composer_draft(text)
      }
    }
  } finally {
    submitting.value = false
  }
}

/**
 * 改计划：把全局计划确认弹窗切到编辑态。
 * 若当前没有送达的 plan_review，明确告知，而不是弹一个空编辑器。
 */
function handle_edit_plan(): void {
  if (task_store.plan_review) {
    request_plan_edit()
    return
  }
  ElMessage.info('计划尚未送达：请等待计划审核事件，或稍后刷新任务详情')
}

/** 预算叫停后去调预算 */
function go_usage(): void {
  void router.push('/usage')
}

/* ---------------- SE-5 基座：双仓 + 轮次导航 + 任务抽屉（最小接线） ---------------- */

useSessionCardsStore()

/** 顶栏标题 = 会话名（所有对话集中在一个会话页）；无会话名时由 SessionTopBar 退回任务标题 */
const session_title = computed(() => session_store.current_session?.title ?? null)
/** 本会话轮次数 = 会话内任务卡数（与流中 [data-se-task-card] 数一致） */
const round_count = computed(() => session_tasks.value.length)

/**
 * 「本会话任务」大纲：默认收起；展开后是**轮次顺序的扁平列表**（不按阶段重排，
 * 保证「第 N 轮」与流中任务卡一一对应）。点击只滚动锚点 + 闪光，不切视图/不改路由/不重渲。
 */
const outline_open = ref(false)
const outline_items = computed(() => {
  const stage_by_id = new Map(stage_items.value.map((s) => [s.id, s]))
  return session_tasks.value.map((t, index) => {
    const s = stage_by_id.get(t.id)
    return {
      id: t.id,
      round: index + 1,
      title: t.title || `任务 #${t.id}`,
      stage: s?.stage ?? null,
      group: s?.group ?? 'unknown'
    }
  })
})

/** 大纲点击：滚动到该轮任务卡并闪光 1.2s（jump_to_task 只加减高亮 class，不增删 DOM 子节点） */
function outline_jump(item: { id: number; round: number }): void {
  jump_to_task(item.id, item.round)
}

/** ConversationPanel 暴露的滚动容器（.stream）；nav 不在消息组件内另建一套 */
const panel_ref = ref<{ scroll_el?: () => HTMLElement | null } | null>(null)

const user_messages = computed(() => messages.value.filter((m) => m.role === 'user'))

/** 轮次锚点：口径与 buildTurnIndex 一致；id<=0 的临时消息只做 round 兜底锚点 */
const nav_turns = computed(() =>
  buildTurnIndex(user_messages.value).map((turn, index) => ({
    round: turn.round,
    message_id: (user_messages.value[index]?.id ?? 0) > 0 ? user_messages.value[index].id : null,
    title: turn.title
  }))
)

const { new_count, at_bottom, jump_to_bottom, jump_to_task, bind: bind_turn_nav } = useTurnNav({
  get_scroll_el: () => panel_ref.value?.scroll_el?.() ?? null,
  turns: () => nav_turns.value,
  message_count: () => messages.value.length,
  tail_key: () => {
    const m = messages.value.at(-1)
    return m ? `${m.id}:${m.created_at}:${m.content.length}` : null
  },
  context_key: () => chat_session_id.value
})

onMounted(() => {
  void nextTick(() => bind_turn_nav())
})
watch(
  () => [chat_session_id.value, messages.value.length] as const,
  () => {
    void nextTick(() => bind_turn_nav())
  }
)

/* ---------------- G3 Wave3 接线：clarify 卡 / outbox 队列 / steer 插话 ---------------- */

const clarify_store = useClarifyStore()
const queue_store = useMessageQueueStore()
const queue_bar_ref = ref<{
  handle_keydown?: (event: KeyboardEvent, composer_empty: boolean) => boolean
} | null>(null)

const queue_task_id = computed(() => task_store.current_task?.id ?? session_latest.value?.id ?? null)
const queue_run_active = computed(() => run_active.value)
const queue_run_status = computed(() => session_run_status.value || null)

/**
 * 当前等待用户回复的澄清卡 → 渲染到输入框上方（参考图：问题 + 编号选项 + 其他 + 跳过/提交）。
 * 时间线里只保留「正在向用户提问」状态条，交互统一收到这里。
 */
const composer_clarify = computed(() => {
  // 空态/新任务不弹他人会话的挂起问题：必须有选中任务，且取该任务自己的卡
  const task_id = selected_task_id.value
  if (task_id == null) return null
  const entry = clarify_store.active_clarify_for(task_id)
  if (!entry) return null
  return {
    cardId: entry.cardId,
    round: entry.round,
    slots: entry.slots,
    questions: entry.questions,
    resumeToken: entry.resumeToken,
    allowOther: true,
    defaultIfSkipped: entry.defaultIfSkipped,
    status: entry.status,
    assumptionNote: entry.assumptionNote
  }
})

/* ---------------- 提问板：Bottom Sheet + 「发送即跳过」 ---------------- */

const CLARIFY_SKIP_PREF = 'verbot.clarify.skip_notice'

function read_skip_pref(): boolean {
  try {
    return localStorage.getItem(CLARIFY_SKIP_PREF) === '1'
  } catch {
    return false
  }
}

/** 提问抽屉是否展开（收起只作用于当前这张卡，不取消提问） */
const clarify_sheet_open = ref(false)
/** true = 已勾选「下次不再提醒」：直接跳过，不再弹确认 */
const clarify_skip_quiet = ref(read_skip_pref())
const clarify_confirm_open = ref(false)
/** 等待确认是否跳过提问的那条输入 */
let pending_skip_text = ''

watch(
  () => composer_clarify.value?.cardId ?? '',
  (card_id) => {
    if (!card_id) {
      clarify_sheet_open.value = false
      return
    }
    // 新提问到达：默认展开抽屉
    clarify_sheet_open.value = true
  }
)

function remember_skip_pref(value: boolean): void {
  clarify_skip_quiet.value = value
  try {
    localStorage.setItem(CLARIFY_SKIP_PREF, value ? '1' : '0')
  } catch {
    // 隐私模式 / 禁用存储：只在本次会话内记住
  }
}

function cancel_skip_confirm(): void {
  clarify_confirm_open.value = false
  if (pending_skip_text) restore_composer_draft(pending_skip_text)
  pending_skip_text = ''
}

/**
 * 跳过当前提问并按默认假设续跑，随后把这条消息放进队列。
 * 队列在本轮 run 结束后由 flush_outbox 统一发送（SE-7F 已有能力）。
 */
async function skip_clarify_and_queue(text: string): Promise<void> {
  const current = composer_clarify.value
  if (!current) {
    enqueue_outbox(text)
    return
  }
  const task_id = clarify_store.entry(current.cardId)?.taskId ?? selected_task_id.value
  if (task_id == null) {
    ElMessage.warning('缺少任务标识，暂时无法跳过提问')
    restore_composer_draft(text)
    return
  }
  try {
    await postClarify(
      task_id,
      {
        resumeToken: String(current.resumeToken ?? ''),
        slotPatch: {},
        otherText: '',
        skip: true
      },
      { silent: true }
    )
    clarify_store.resolveClarify(current.cardId, { skipped: true })
  } catch (error) {
    // 409：卡已失效/作废——仍把消息入队，用户的话不能丢
    if (error instanceof ApiError && error.code === 40901) {
      clarify_store.supersedeClarify(current.cardId)
    }
  }
  clarify_sheet_open.value = false
  enqueue_outbox(text)
}

function confirm_skip_and_queue(remember: boolean): void {
  if (remember) remember_skip_pref(true)
  const text = pending_skip_text
  pending_skip_text = ''
  clarify_confirm_open.value = false
  if (text) void skip_clarify_and_queue(text)
}

/** 历史/实时消息里出现 metadata.clarify → 入 clarify slice（同 (task,resumeToken) 只 apply 一次） */const seen_clarify = new Set<string>()
watch(
  () => messages.value,
  (list) => {
    for (const m of list) {
      const clarify = (m.metadata as Record<string, unknown> | undefined)?.clarify
      if (m.task_id == null || clarify == null || typeof clarify !== 'object') continue
      const token = String((clarify as Record<string, unknown>).resumeToken ?? '')
      const key = `${m.task_id}:${token}`
      if (token && seen_clarify.has(key)) continue
      if (token) seen_clarify.add(key)
      clarify_store.applyClarify(clarify, m.task_id)
    }
    // 答案消息（clarify_resume） → 把对应卡落定为已确认：刷新后不再弹提问板。
    for (const m of list) {
      const resume = (m.metadata as Record<string, unknown> | undefined)?.clarify_resume
      if (resume == null || typeof resume !== 'object') continue
      const raw = resume as Record<string, unknown>
      const card_id = String(raw.card_id ?? raw.cardId ?? '')
      if (!card_id) continue
      clarify_store.resolveClarify(card_id)
    }
  },
  { immediate: true }
)

/** 任务进入终态 → 挂起中的澄清卡落定：done/error/failed 视为已确认；作废终态灰禁保留 */
watch(
  () => session_store.tasks.map((t) => `${t.id}:${t.status}`).join('|'),
  () => {
    for (const t of session_store.tasks) {
      const entries = clarify_store
        .snapshot()
        .filter((entry) => entry.taskId === t.id && entry.status === 'awaiting_input')
      if (!entries.length) continue
      if (['done', 'error', 'failed'].includes(String(t.status))) {
        for (const entry of entries) clarify_store.resolveClarify(entry.cardId)
      } else if (is_superseded_status(t.status)) {
        for (const entry of entries) clarify_store.supersedeClarify(entry.cardId)
      }
    }
  },
  { immediate: true }
)

function build_outbox_payload(text: string): QueuePayload {
  return {
    text,
    attachments: composer_attachments.value.map((a) => ({ ...a })),
    // 现状 ComposerBar 把 @ 产出/技能并入 attachments（SE-2 §7.1）；mentions 保持空数组
    mentions: [],
    workspace: composer_workspace.value,
    model: composer_agent_id.value != null ? `agent:${composer_agent_id.value}` : '',
    mode: composer_mode.value,
    permission: 'default',
    // P0：入队即固化非危险权限快照；danger_full_access 永不进入队列（降级为手动审批）
    permission_mode: sanitize_queue_permission(composer_permission.value)
  }
}

function enqueue_outbox(text: string): void {
  // 完全访问不随队列自动继承：即使草稿/当前任务是完全访问，排队项也只按手动审批执行
  const danger_downgraded =
    composer_permission.value === 'danger_full_access' ||
    (permission_locked.value && active_task_permission.value === 'danger_full_access')
  const result = queue_store.enqueue(build_outbox_payload(text))
  if (!result.ok) {
    ElMessage.warning(result.reason || '入队失败')
    return
  }
  // 发送被接受后清内容；偏好（agent/工作区/模式）保留
  composer_text.value = ''
  composer_attachments.value = []
  if (danger_downgraded) {
    ElMessage.warning(
      result.duplicate
        ? '该消息已在队列中；完全访问不随队列继承，本条将按「手动审批」创建新任务'
        : `已加入队列（第 ${result.item?.seq ?? 1} 条）；完全访问不随队列继承，本条将按「手动审批」创建新任务`
    )
    return
  }
  ElMessage.success(
    result.duplicate
      ? '该消息已在队列中'
      : `已加入队列（第 ${result.item?.seq ?? 1} 条），运行中可用 ∧ 提升为插话`
  )
}

function merge_mentions_into_attachments(p: QueuePayload): Attachment[] {
  const merged: Attachment[] = [
    ...p.attachments,
    ...p.mentions.map((m) => ({ type: m.type, id: m.id, path: m.path ?? null, name: m.name ?? null }))
  ]
  const seen = new Set<string>()
  return merged.filter((a) => {
    const key = `${a.type}:${a.id ?? a.path}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}

function decode_agent_id(model: string): number | null {
  const m = /^agent:(\d+)$/.exec(model)
  return m ? Number(m[1]) : null
}

/** 撤回：队列项全元数据合并回 composer（空=填充，非空=append 不覆盖） */
function on_queue_restore(item: QueueItem): void {
  const current = {
    text: composer_text.value,
    cursor: { start: composer_text.value.length, end: composer_text.value.length },
    attachments: composer_attachments.value.map((a) => ({ ...a })),
    mentions: [],
    workspace: composer_workspace.value,
    model: composer_agent_id.value != null ? `agent:${composer_agent_id.value}` : '',
    mode: composer_mode.value,
    permission: 'default' as const,
    permission_mode: sanitize_queue_permission(composer_permission.value)
  }
  const merged = mergeIntoComposer(current, [item])
  composer_text.value = merged.text
  composer_attachments.value = merged.meta.attachments
  // 撤回恢复只恢复非危险权限（danger 已由 sanitize 清洗，永远不会回到草稿）
  composer_permission.value = sanitize_queue_permission(merged.meta.permission_mode)
  // 会话已锁定 Agent/工作区：以会话值为准（SE-2 §7.1）
  if (chat_session_id.value == null) {
    composer_workspace.value = merged.meta.workspace
    composer_mode.value = merged.meta.mode
    const m = /^agent:(\d+)$/.exec(merged.meta.model)
    if (m) composer_agent_id.value = Number(m[1])
  }
  void nextTick(() => {
    const el = document.querySelector<HTMLTextAreaElement>('.wb__composer textarea')
    el?.focus()
    el?.setSelectionRange(merged.meta.cursor.start, merged.meta.cursor.end)
  })
}

/** run 结束/手动继续：一次只发一条，被受理后新 run 启动，其余保持 queued */
async function flush_outbox(): Promise<void> {
  if (!queue_store.can_flush) return
  const item = queue_store.flush_plan()[0]
  if (!item) return
  const payload = item.payload
  const attachments = merge_mentions_into_attachments(payload)
  submitting.value = true
  try {
    const sid = chat_session_id.value ?? new_session_id()
    const data = await sendSessionMessage(sid, {
      content: payload.text,
      input_type: 'text',
      agent_id: decode_agent_id(payload.model) ?? composer_agent_id.value,
      command_mode: payload.mode,
      workspace_path: payload.workspace || composer_workspace.value,
      // P0：flush 只认入队时固化的非危险权限快照，绝不读取 flush 时的输入框草稿
      permission_mode: sanitize_queue_permission(payload.permission_mode),
      attachments: attachments.length ? attachments : null
    })
    // CAS 用发送前 version：期间被 recall/drop 则失败，但不回滚已发送事实
    queue_store.mark_sent(item.queueId, item.version)
    await select_task(data.task_id)
  } catch (error) {
    if (is_session_task_busy_error(error)) {
      // run 仍活跃：保持 queued，等下一次 done 再 flush（不重试风暴）
    } else {
      ElMessage.error(error instanceof Error ? error.message : '队列发送失败')
    }
  } finally {
    submitting.value = false
  }
}

/** composer 键盘：空 ↑ 撤回最后一条 / Esc 取消最新 steering / Ctrl+↑↓ 移动选中项 */
function on_composer_keydown(event: KeyboardEvent): void {
  if (event.isComposing) return
  const target = event.target as HTMLElement | null
  if (!(target instanceof HTMLTextAreaElement)) return
  queue_bar_ref.value?.handle_keydown?.(event, composer_text.value.trim().length === 0)
}

/** run 由运行态转终态：steering 一律降级 queued；正常 done 才自动续发下一条 */
watch(
  () => [
    task_store.current_task?.id ?? session_latest.value?.id ?? null,
    session_run_status.value
  ] as const,
  ([id, status], prev) => {
    if (!prev) return
    const [prev_id, prev_status] = prev
    if (prev_id !== id) {
      // 选中的运行任务被切走：先把旧 run 的插话降级（不自动重发）
      if (SESSION_BLOCKING.includes(prev_status)) steer_bridge.on_run_end(prev_id)
      return
    }
    if (status === prev_status) return
    const was_running = SESSION_BLOCKING.includes(prev_status)
    const now_running = SESSION_BLOCKING.includes(status)
    if (!was_running || now_running) return
    steer_bridge.on_run_end(id)
    if (status === 'done' && queue_store.queued_count > 0) void flush_outbox()
  }
)

/** 后端在步骤边界注入后 append 的 steered user 消息 → 队列项转 injected（全量扫描 + 去重） */
const seen_steered = new Set<string>()
watch(
  () => messages.value,
  (list) => {
    for (const m of list) {
      const meta = m.metadata as Record<string, unknown> | undefined
      if (m.role !== 'user' || meta?.steered !== true) continue
      const key = `${m.id}:${String(meta.queueId ?? meta.queue_id ?? '')}`
      if (seen_steered.has(key)) continue
      seen_steered.add(key)
      steer_bridge.on_conversation_message(meta)
    }
  },
  { immediate: true }
)

/**
 * query ?task= 仅作为任务定位参数（通知/简报/旧链接深链）：
 * 停在裸 /dashboard 且带 task 时，选中该任务并由 select_task 归一到 /chat/:sid。
 * 页面不再有任务详情抽屉，?task= 不控制任何浮层。
 */
function sync_task_from_query(): void {
  const raw = route.query.task
  const id = typeof raw === 'string' && /^\d+$/.test(raw) ? Number(raw) : null
  if (id != null && route.name === 'dashboard' && route.params.session_id == null) {
    void select_task(id)
  }
}

watch(() => route.query.task, sync_task_from_query, { immediate: true })

/* ---------------- WB-5 事件 Trace 接线（只读事件 API；失败降级不影响聊天） ---------------- */

/** 当前任务的事件流降级状态（追踪面板隐藏时也在中栏给出明确提示） */
const active_trace_state = computed(() => event_trace.state_of(selected_task_id.value))
const event_trace_degraded = computed(
  () => selected_task_id.value != null && active_trace_state.value.degraded
)
const event_trace_error = computed(() => active_trace_state.value.error)

/** 手动重试事件接口（忽略降级冷却；失败仍保持聊天与 WS/TaskStep 展示） */
function retry_event_trace(): void {
  if (selected_task_id.value != null) {
    void event_trace.load(selected_task_id.value, { force: true })
  }
}

/**
 * 任务切换：重置旧任务的 EventTrace，并按 cursor 加载新任务。
 * 事件只是时间线的证据源；任务详情/WS 仍是运行态与步骤真源。
 */
watch(
  selected_task_id,
  (id) => {
    if (id == null) {
      event_trace.deactivate()
      return
    }
    event_trace.activate(id)
  },
  { immediate: true }
)

/**
 * 运行中续拉：task_progress / 任务状态只作为「触发刷新」的提示，不与其字段混用造事件。
 * store 内部：cursor 续拉 + event_id 去重 + 失败冷却；终态时 force 拉一次收尾事件。
 */
watch(
  () => [
    task_store.live_progress?.task_id ?? null,
    task_store.live_progress?.step_order ?? null,
    String(task_store.current_task?.status ?? '')
  ] as const,
  ([progress_task_id, , run_status]) => {
    const active = selected_task_id.value
    if (active == null) return
    if (progress_task_id != null && progress_task_id !== active) return
    const terminal = TERMINAL_STATUSES.includes(run_status)
    void event_trace.load(active, { force: terminal })
  }
)

/** WS 重连成功：忽略降级冷却按 cursor 续拉一次，事件接口恢复后自动补页 */
watch(
  () => agent_store.realtime_connected,
  (connected, previous) => {
    if (!connected || previous === connected) return
    if (selected_task_id.value != null) {
      void event_trace.load(selected_task_id.value, { force: true })
    }
  }
)
</script>

<template>
  <div class="workbench">
    <!-- 左侧栏由 AppLayout 统一渲染（全路由唯一），本页只占中栏 + 右栏 -->
    <div class="wb__center">
      <SessionTopBar
        :header="header"
        :agent="composer_agent"
        :session_title="session_title"
        :round_count="round_count"
        :live_step_order="live.order"
        :total_steps="live.total ?? steps.length"
        :tracker_visible="narrow ? tracker_drawer : tracker_visible"
        @toggle_tracker="toggle_tracker"
        @toggle_sidebar="on_toggle_sidebar"
        @reset_session="handle_reset_session"
      />

      <div v-if="error_message" class="wb__error">
        <span>加载失败：{{ error_message }}</span>
        <button type="button" class="wb__error-act" @click="load_all()">重试</button>
      </div>

      <!-- WB-5：事件 Trace 降级提示（追踪面板隐藏/窄屏抽屉关闭时也能看到；不阻塞聊天） -->
      <div v-if="event_trace_degraded" class="wb__error wb__trace-degraded" data-wb5-degraded-global>
        <span>
          事件 Trace 已降级：{{ event_trace_error || '事件接口不可用' }}。已回退到 WebSocket /
          任务步骤展示，聊天与执行不受影响。
        </span>
        <button type="button" class="wb__error-act" @click="retry_event_trace">重试</button>
      </div>

      <!-- 空态：标题 + 居中 Composer（max 820）+ 最近的工作 / 新用户快捷入口 -->
      <div v-if="selected_task_id == null" class="empty">
        <div class="empty__hero">
          <h1 class="empty__title">有什么交给我？</h1>
          <p class="empty__sub">描述目标，Agent 会拆解步骤、调用工具，并把结果交付给你。</p>
        </div>

        <div class="empty__composer">
          <ComposerBar
            v-model:agent_id="composer_agent_id"
            v-model:workspace_path="composer_workspace"
            v-model:mode="composer_mode"
            v-model:permission_mode="composer_permission"
            :current_permission_mode="active_task_permission"
            :permission_locked="permission_locked"
            v-model:text="composer_text"
            :agents="agent_options"
            :task_id="selected_task_id"
            v-model:attachments="composer_attachments"
            :disabled="composer_disabled"
            :submitting="submitting"
            :hint="composer_hint"
            :locked_agent="chat_session_id != null"
            :locked_workspace="chat_session_id != null"
            v-model:model_id="composer_model_id"
            :models="composer_model_options"
            v-model:max_context_tokens="composer_max_context"
            :context_saving="context_saving"
            :context_window="current_context_window"
            :thinking_level="composer_thinking_level"
            :thinking_busy="thinking_saving"
            submit_label="创建任务"
            @model-change="handle_model_change"
            @context-change="handle_context_change"
            @thinking-change="handle_thinking_change"
            @open-zone="on_composer_open_zone"
            @submit="handle_submit"
          />
        </div>

        <!-- 有历史会话：展示真实「最近的工作」，替代固定建议胶囊 -->
        <div v-if="recent_sessions.length" class="recent">
          <div class="recent__head">
            <span class="recent__title">最近的工作</span>
          </div>
          <ul class="recent__list">
            <li v-for="s in recent_sessions" :key="s.session_id">
              <button
                type="button"
                class="recent__item"
                :title="s.title || '未命名会话'"
                @click="open_session_route(s.session_id)"
              >
                <i
                  class="recent__dot"
                  :style="{ background: status_meta(s.last_task_status).color }"
                  aria-hidden="true"
                />
                <span class="recent__name">{{ s.title || '未命名会话' }}</span>
                <span class="recent__meta">
                  {{ recent_status_label(s.last_task_status) }}
                  <template v-if="recent_status_label(s.last_task_status) && (s.updated_at || s.last_message_at)">·</template>
                  {{ relative_time(s.updated_at || s.last_message_at) }}
                </span>
              </button>
            </li>
          </ul>
        </div>

        <!-- 新用户：保留轻量快捷入口作为引导 -->
        <div v-else class="empty__pills">
          <span class="empty__pills-label">或者从这些开始</span>
          <button
            v-for="p in starter_pills"
            :key="p.key"
            type="button"
            class="pill"
            @click="apply_pill(p.prompt)"
          >
            <svg
              class="pill__icon"
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.7"
              stroke-linecap="round"
              stroke-linejoin="round"
              aria-hidden="true"
            >
              <template v-if="p.icon === 'folder'">
                <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
              </template>
              <template v-else-if="p.icon === 'search'">
                <circle cx="11" cy="11" r="6.5" />
                <path d="m16 16 5 5" />
              </template>
              <template v-else-if="p.icon === 'doc'">
                <path d="M7 3h7l4 4v14H7z" />
                <path d="M14 3v4h4M10 12h5M10 16h5" />
              </template>
              <template v-else>
                <path d="m8 8-4 4 4 4M16 8l4 4-4 4M13 5l-2 14" />
              </template>
            </svg>
            {{ p.label }}
          </button>
        </div>
      </div>

      <!-- 会话态 -->
      <template v-else>
        <!--
          会话工具条：单行折叠入口，两条状态栏只在有真实内容时出现（避免空工具栏堆叠）。
          - 多 Agent 并发：仅有真实并发活动时出现（活动开始自动展开，仍可手动收起）；
          - 本会话任务：轮次总数已在顶栏展示，这里只保留折叠入口，不重复统计；
          - 空态的快捷操作轮收进「更多功能」，会话/任务打开后在此恢复（同一套动作与路由）。
        -->
        <div v-if="multi_agent_active || outline_items.length || chat_session_id != null" class="wb-tools">
          <div class="wb-tools__row">
            <section v-if="multi_agent_active" class="collab">
              <button
                type="button"
                class="collab__head"
                :aria-expanded="collab_open"
                aria-controls="wb-collab"
                @click="toggle_collab"
              >
                <span class="collab__title">多 Agent 并发</span>
                <span v-if="multi_agent_running_count > 0" class="collab__hint">
                  {{ multi_agent_running_count }} 个执行中
                </span>
                <span v-else class="collab__hint">子任务</span>
                <svg class="collab__chev" :class="{ 'is-closed': !collab_open }" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                  <path d="m6 9 6 6 6-6" />
                </svg>
              </button>
            </section>

            <!--
              本会话任务大纲（替代旧「按阶段」整页切换器）：默认收起；展开是**轮次顺序扁平列表**。
              点击只滚动到对应任务卡 + 闪光 1.2s（jump_to_task），不切视图/不改路由/不重渲/不增删流中 DOM。
              大纲按钮不带 data-round / data-se-task-card，避免污染流中轮次/卡片计数。
            -->
            <section v-if="outline_items.length" class="outline" data-se-outline>
              <button
                type="button"
                class="outline__toggle"
                :aria-expanded="outline_open"
                @click="outline_open = !outline_open"
              >
                <span class="outline__caret" :class="{ 'is-open': outline_open }" aria-hidden="true">▸</span>
                <span class="outline__title">本会话任务</span>
                <span
                  v-if="session_stage"
                  class="stage-badge"
                  :class="`stage-badge--${stageGroup(session_stage)}`"
                  title="取会话内任务中优先级最高的阶段"
                >{{ stageLabel(session_stage) }}</span>
              </button>
            </section>

            <!-- 空态收起的快捷操作：会话/任务打开后以「更多功能」入口恢复（同一套 select/路由） -->
            <QuickActionWheel
              compact
              class="wb-tools__more"
              @select="handle_quick_action"
            />
          </div>

          <div v-if="multi_agent_active && collab_open" id="wb-collab" class="collab__body">
            <MultiAgentPanel :refresh_ms="0" />
          </div>

          <ol v-if="outline_items.length" v-show="outline_open" class="outline__list">
            <li v-for="item in outline_items" :key="item.id">
              <button
                type="button"
                class="outline__item"
                :class="{ 'is-current': item.id === selected_task_id }"
                :title="`滚动到第 ${item.round} 轮`"
                @click="outline_jump(item)"
              >
                <span class="outline__round">{{ item.round }}</span>
                <span class="outline__item-title">{{ item.title }}</span>
                <span v-if="item.stage" class="stage-badge" :class="`stage-badge--${item.group}`">
                  {{ stageLabel(item.stage) }}
                </span>
              </button>
            </li>
          </ol>
        </div>

        <ConversationPanel
          ref="panel_ref"
          :header="header"
          :session_id="chat_session_id"
          :messages="messages"
          :tasks="session_tasks"
          :steps="steps"
          :outputs="outputs"
          :outputs_error="outputs_error"
          :live_step_order="live.order"
          :live_progress="live.progress"
          :loading="task_detail_loading"
          :error="error_message"
          :can_stop="can_stop"
          :can_retry="can_retry"
          :can_pause="can_pause"
          :can_resume="can_resume"
          :stop_phase="stop_phase"
          :stop_error="stop_error"
          @open-link="on_message_link"
          @open-file="on_message_open_file"
          @open-diff="on_message_open_diff"
          @open-terminal="on_message_open_terminal"
          @open-output="open_preview"
          @open-files="on_summary_open_files"
          @open-changes="on_summary_open_changes"
          @continue-optimize="on_summary_continue_optimize"
          @stop="handle_stop"
          @retry="handle_retry"
          @pause="handle_pause"
          @resume="handle_resume"
        >
          <!-- SE-6F：时间线只保留「正在向用户提问」状态条，交互在输入框上方 -->
          <template #task-clarify="{ clarify, card, task }">
            <ClarifyCard :clarify="clarify" :card="card" :task="task" variant="status" />
          </template>
        </ConversationPanel>

        <div class="wb__notices">
          <!-- 执行失败：错误根因外露（不藏在流里） -->
          <div
            v-if="!budget_stopped && task_store.current_task?.status === 'error' && task_store.current_task?.error_message"
            class="notice notice--error"
          >
            <span>执行失败：{{ task_store.current_task.error_message }}</span>
            <button v-if="can_retry" type="button" class="notice__act" @click="handle_retry">重试</button>
          </div>
        </div>

        <!--
          预算叫停：不渲染回复输入框（这里没有任何"还能说话"的暗示），
          只显示「预算已用尽」+ 任务结果摘要 + 去调预算；不提供重试（没有改 token_budget 的接口）。
          判断只看 budget_exceeded，引擎把它落成 waiting_input 还是 error 都一样。
        -->
        <div v-if="budget_stopped" class="wb__composer">
          <section class="budget-panel">
            <div class="budget-panel__head">
              <span class="budget-panel__title">预算已用尽</span>
              <button type="button" class="notice__act" @click="go_usage">去调预算</button>
            </div>
            <p v-if="task_store.current_task?.result_summary" class="budget-panel__summary">
              {{ task_store.current_task.result_summary }}
            </p>
            <p v-else class="budget-panel__summary budget-panel__summary--muted">
              本次执行已停止，任务结果以上方会话记录为准。
            </p>
          </section>
        </div>

        <div v-else class="wb__composer" @keydown.capture="on_composer_keydown">
          <!-- SE-5：±80px 吸底之外的新消息计数（点击回底）；既有 ConversationPanel「跳至最新」保持不变 -->
          <button
            v-if="new_count > 0 && !at_bottom"
            type="button"
            class="se-new-badge"
            data-se-new-badge
            @click="jump_to_bottom"
          >↓ {{ new_count }} 条新消息</button>
          <!-- SE-7F queue-bar：运行中消息排队；空队列高度 0，不位移 composer/chat -->
          <div class="se-queue-slot" data-se-slot="queue-bar">
            <QueueBar
              ref="queue_bar_ref"
              :task_id="queue_task_id"
              :run_active="queue_run_active"
              :run_id="queue_task_id"
              :run_status="queue_run_status"
              @restore-draft="on_queue_restore"
              @resume-flush="flush_outbox"
            />
          </div>
          <!-- 提问抽屉：可拖拽/收起；收起后聊天照常，直接发送即跳过提问 -->
          <div v-if="composer_clarify && !clarify_sheet_open" class="wb__clarify">
            <button
              type="button"
              class="wb__clarify-chip"
              data-wb-clarify-reopen
              @click="clarify_sheet_open = true"
            >
              <span class="wb__clarify-chip-dot" aria-hidden="true" />
              Agent 正在等你确认细节 · 打开提问板
            </button>
          </div>
          <ClarifySheetHost v-model:open="clarify_sheet_open" :clarify="composer_clarify" />
          <ClarifySkipConfirmHost
            :open="clarify_confirm_open"
            @cancel="cancel_skip_confirm"
            @confirm="confirm_skip_and_queue"
          />
          <ComposerBar
            v-model:agent_id="composer_agent_id"
            v-model:workspace_path="composer_workspace"
            v-model:mode="composer_mode"
            v-model:permission_mode="composer_permission"
            :current_permission_mode="active_task_permission"
            :permission_locked="permission_locked"
            v-model:text="composer_text"
            :agents="agent_options"
            :task_id="selected_task_id"
            v-model:attachments="composer_attachments"
            :disabled="composer_disabled"
            :submitting="submitting"
            :hint="composer_hint"
            :locked_agent="chat_session_id != null"
            :locked_workspace="chat_session_id != null"
            v-model:model_id="composer_model_id"
            :models="composer_model_options"
            v-model:max_context_tokens="composer_max_context"
            :context_saving="context_saving"
            :context_window="current_context_window"
            :thinking_level="composer_thinking_level"
            :thinking_busy="thinking_saving"
            :submit_label="composer_submit_label"
            :session_id="chat_session_id"
            :compact_busy="context_compact_busy"
            :compact_disabled="context_compact_disabled"
            :compact_hint="context_compact_hint"
            @compact-context="handle_compact_context"
            @model-change="handle_model_change"
            @context-change="handle_context_change"
            @thinking-change="handle_thinking_change"
            :can_stop="can_stop"
            :stop_phase="stop_phase === 'idle' || stop_phase === 'requested' ? stop_phase : 'idle'"
            @open-zone="on_composer_open_zone"
            @submit="handle_submit"
            @stop="handle_stop"
          />
        </div>
      </template>
    </div>

    <!-- 右栏：≥1320 浏览器式标签工作区 + 第二右栏（洞察） -->
    <WorkspaceZoneHost
      v-if="!narrow"
      ref="right_workspace_ref"
      class="wb__tracker"
      :visible="tracker_visible"
      :task="header"
      :steps="steps"
      :outputs="outputs"
      :outputs_error="outputs_error"
      :stop_phase="stop_phase"
      :can_stop="can_stop"
      :can_retry="can_retry"
      :loading="task_detail_loading"
      :messages="messages"
      :agent_id="composer_agent_id"
      :workspace_path="composer_workspace"
      @stop="handle_stop"
      @retry="handle_retry"
      @edit_plan="handle_edit_plan"
      @preview="open_preview"
      @open-insights="set_insights_open(true)"
      @use_spec="apply_spec_to_composer"
      @close="toggle_tracker"
    />

    <InsightsZoneHost
      v-if="!narrow"
      :enabled="tracker_visible"
      :visible="insights_open"
      :task="header"
      :session_tasks="session_tasks"
      :steps="steps"
      :workspace_path="composer_workspace"
      :agent_id="composer_agent_id"
      :outputs_count="outputs.length"
      :round_count="round_count"
      @open="set_insights_open(true)"
      @close="set_insights_open(false)"
      @new-task="start_new_task"
      @select-task="select_task"
      @open-tab="on_insights_open_tab"
      @open-workspace="open_workspace_explorer"
    />

    <!-- <1320：右栏抽屉（与桌面同一套标签工作区，宽度收成 92vw） -->
    <Teleport to="body">
      <Transition name="wb-drawer">
        <div v-if="narrow && tracker_drawer" class="wb-drawer-root">
          <div class="wb-drawer-mask" aria-hidden="true" @click="tracker_drawer = false" />
          <aside
            ref="drawer_el"
            class="wb-drawer"
            role="dialog"
            aria-modal="true"
            aria-label="任务追踪"
            tabindex="-1"
            @keydown="on_drawer_keydown"
          >
            <!-- 窄屏：任务详情直接铺满抽屉（轮次导航已收进聊天区右侧 rail） -->
            <div class="wb-drawer__workspace">
              <WorkspaceZoneHost
                overlay
                :task="header"
                :steps="steps"
                :outputs="outputs"
                :outputs_error="outputs_error"
                :stop_phase="stop_phase"
                :can_stop="can_stop"
                :can_retry="can_retry"
                :loading="task_detail_loading"
                :messages="messages"
                :agent_id="composer_agent_id"
                :workspace_path="composer_workspace"
                @stop="handle_stop"
                @retry="handle_retry"
                @edit_plan="handle_edit_plan"
                @preview="open_preview"
                @use_spec="apply_spec_to_composer"
                @close="tracker_drawer = false"
              />
            </div>
          </aside>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
/* ======================= 两栏骨架（侧栏在 AppLayout） ======================= */
.workbench {
  height: 100%;
  display: flex;
  overflow: hidden;
  background: var(--bg, #212121);
}

.wb__center {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  position: relative;
}

.wb__tracker {
  flex: none;
}

.wb__error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 0 16px;
  padding: 8px 12px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  font-size: 12px;
  color: var(--st-error, #ff5a47);
}
.wb__error-act {
  flex: none;
  height: 26px;
  padding: 0 10px;
  border: 1px solid currentColor;
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font: inherit;
  font-size: 12px;
  color: inherit;
  cursor: pointer;
}

/* WB-5：事件 Trace 降级是“提示”不是“错误”，用等待色，避免与加载失败混淆 */
.wb__trace-degraded {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.14));
  color: var(--st-waiting, #e3a72f);
}

/* ======================= 空态（v3 产品级收敛） ======================= */
.empty {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  overflow-y: auto;
  padding: clamp(32px, 6vh, 72px) 16px 48px;
}

.empty__hero {
  width: 100%;
  max-width: var(--content-w, 800px);
  display: flex;
  flex-direction: column;
  align-items: center;
  margin: 0 0 24px;
  animation: emptyRise 200ms var(--ease-out) both;
}

.empty__title {
  margin: 0;
  text-align: center;
  font-size: 28px;
  font-weight: 550;
  letter-spacing: -0.015em;
  line-height: 38px;
  text-wrap: balance;
  color: var(--text);
}

.empty__sub {
  margin: 8px 0 0;
  text-align: center;
  font-size: 14px;
  line-height: 22px;
  color: var(--text-2);
  text-wrap: balance;
}

.empty__composer {
  width: 100%;
  max-width: var(--content-w, 800px);
  animation: emptyRise 200ms var(--ease-out) 60ms both;
}

/* 新用户快捷入口：去胶囊化，改为轻量双列网格按钮 */
.empty__pills {
  width: 100%;
  max-width: var(--content-w, 800px);
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  margin-top: 20px;
  animation: emptyRise 200ms var(--ease-out) 110ms both;
}

.empty__pills-label {
  grid-column: 1 / -1;
  padding: 0 2px 2px;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
}

/* 空态分级入场：只动 transform / opacity，减弱动效走全局回退 */
@keyframes emptyRise {
  from {
    opacity: 0;
    transform: translateY(6px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

/* 单个快捷入口：中性色、小圆角、默认无背景 */
.pill {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 10px;
  height: 40px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-2);
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    border-color 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.pill:hover {
  background: var(--surface-hover);
  border-color: var(--border-strong);
  color: var(--text);
}
.pill__icon {
  flex: none;
  color: var(--text-3);
}
.pill:hover .pill__icon {
  color: var(--text-2);
}

/* ======================= 空态「最近的工作」 ======================= */
.recent {
  width: 100%;
  max-width: var(--content-w, 800px);
  margin-top: 28px;
  animation: emptyRise 200ms var(--ease-out) 110ms both;
}

.recent__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  padding: 0 2px 8px;
}

.recent__title {
  font-size: 12px;
  font-weight: var(--fw-medium);
  line-height: 18px;
  color: var(--text-3);
}

.recent__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.recent__item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  height: 40px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text);
  text-align: left;
  cursor: pointer;
  transition: background 120ms var(--ease-out);
}

.recent__item:hover {
  background: var(--surface-hover);
}

.recent__dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
}

.recent__name {
  flex: 1;
  min-width: 0;
  font-size: 14px;
  line-height: 20px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.recent__meta {
  flex: none;
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
}

/* ======================= 会话态顶部工具条（单行折叠入口） ======================= */
/* 外层负责列宽与留白：max-width 多留 32px 抵消左右 16px 内边距，
   使工具条与消息正文（.stream__inner）严格同宽。 */
.wb-tools {
  position: relative;
  /* 高于会话流，保证「更多功能」下拉不被消息层盖住 */
  z-index: 2;
  flex: none;
  width: 100%;
  max-width: calc(var(--content-w, 768px) + 32px);
  margin: 0 auto;
  padding: 8px 16px 2px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
/* 一行放折叠入口：有真实内容才渲染，标题让位给会话流 */
.wb-tools__row {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
}
.wb-tools__more {
  flex: none;
  margin-left: auto;
}
.collab,
.outline {
  flex: none;
  box-sizing: border-box;
  max-width: 100%;
  min-width: 0;
  margin: 0;
  padding: 0;
}

/* 折叠入口共用一套形体：内容自适应宽度 / 同圆角 / 同底色 / 同内距 */
.collab__head,
.outline__toggle {
  display: flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  min-height: 28px;
  margin: 0;
  padding: 0 10px;
  border: 1px solid transparent;
  border-radius: var(--radius-md, 8px);
  background: color-mix(in srgb, var(--surface-2, #2b2b2b) 62%, transparent);
  color: var(--text-3, #9b9b9b);
  font-family: inherit;
  font-size: 12px;
  font-weight: 500;
  line-height: 1.4;
  text-align: left;
  cursor: pointer;
  transition: background 140ms ease, border-color 140ms ease, color 140ms ease;
}
.collab__head:hover,
.outline__toggle:hover {
  background: color-mix(in srgb, var(--surface-3, #303030) 72%, transparent);
  border-color: var(--border, rgba(255, 255, 255, 0.1));
  color: var(--text-2, #b4b4b4);
}
.collab__title {
  flex: none;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-2, #b4b4b4);
}
.collab__hint {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  opacity: 0.85;
  font-variant-numeric: tabular-nums;
}
.collab__chev {
  margin-left: auto;
  flex: none;
  transition: transform 180ms ease;
}
.collab__chev.is-closed {
  transform: rotate(-90deg);
}
.collab__body {
  margin: 8px 0 2px;
}
@media (prefers-reduced-motion: reduce) {
  .collab__chev {
    transition: none;
  }
}

/* ======================= 本会话任务大纲（轮次导航，默认收起） ======================= */
.outline__caret {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  transition: transform 160ms ease;
}
.outline__caret.is-open {
  transform: rotate(90deg);
}
.outline__title {
  flex: none;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-2, #b4b4b4);
}
.outline__list {
  list-style: none;
  margin: 6px 0 2px;
  padding: 4px;
  max-height: 240px;
  overflow-y: auto;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
  /* 滚动条走会话页自己的视觉语言（暗/亮跟随），不用浏览器默认 */
  scrollbar-width: thin;
  scrollbar-color: var(--border-strong, rgba(255, 255, 255, 0.18)) transparent;
}
.outline__list::-webkit-scrollbar {
  width: 8px;
}
.outline__list::-webkit-scrollbar-track {
  background: transparent;
}
.outline__list::-webkit-scrollbar-thumb {
  border-radius: 999px;
  background: var(--border-strong, rgba(255, 255, 255, 0.18));
}
.outline__list::-webkit-scrollbar-thumb:hover {
  background: var(--text-3, #9b9b9b);
}
.outline__item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  padding: 5px 8px;
  border: 0;
  border-radius: var(--radius-sm, 6px);
  background: transparent;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 120ms ease;
}
.outline__item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.outline__item.is-current {
  background: var(--vb-cyan-tint);
}
.outline__round {
  flex: none;
  min-width: 20px;
  height: 20px;
  padding: 0 5px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  font-size: 11px;
  line-height: 20px;
  text-align: center;
  color: var(--text-2, #b4b4b4);
  font-variant-numeric: tabular-nums;
}
.outline__item.is-current .outline__round {
  background: var(--vb-cyan);
  color: var(--vb-cyan-contrast);
}
.outline__item-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.outline__item:hover .outline__item-title,
.outline__item.is-current .outline__item-title {
  color: var(--text, #ececec);
}
@media (prefers-reduced-motion: reduce) {
  .outline__caret {
    transition: none;
  }
}
.stage-badge {
  flex: none;
  padding: 1px 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2, #2b2b2b);
  font-size: 11px;
  font-weight: 600;
  color: var(--text-3, #9b9b9b);
}
.stage-badge--person {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}
.stage-badge--working {
  background: var(--st-running-tint, rgba(47, 208, 138, 0.15));
  color: var(--st-running, #2fd08a);
}
.stage-badge--ended {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}
.stage-badge--idle {
  background: var(--st-idle-tint, rgba(102, 124, 141, 0.16));
  color: var(--st-idle, #667c8d);
}

/* ======================= 会话态：提示条 + Composer ======================= */
.wb__notices {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 0 16px;
}
.notice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  max-width: var(--content-w, 768px);
  width: 100%;
  margin: 0 auto;
  padding: 8px 12px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
  line-height: 1.5;
}
.notice--error {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  color: var(--st-error, #ff5a47);
}
.notice__act {
  flex: none;
  height: 26px;
  padding: 0 10px;
  border: 1px solid currentColor;
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font: inherit;
  font-size: 12px;
  color: inherit;
  cursor: pointer;
}

.wb__composer {
  position: relative;
  isolation: isolate;
  flex: none;
  width: 100%;
  /* 多留 32px 抵消左右 padding：Composer 主体与消息正文同宽 */
  max-width: calc(var(--content-w, 768px) + 32px);
  margin: 0 auto;
  padding: 6px 16px 10px;
}

/* 提问面板收起后的唤回条：贴在输入框上方，宽度与输入条一致 */
.wb__clarify {
  width: 100%;
  margin-bottom: 8px;
}
.wb__clarify-chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 34px;
  padding: 0 14px;
  border: 1px solid color-mix(in srgb, var(--st-waiting, #e5b566) 38%, transparent);
  border-radius: var(--radius-pill, 999px);
  background: color-mix(in srgb, var(--st-waiting, #e5b566) 10%, var(--surface, #262626));
  color: var(--text-2, #b4b4b4);
  font-size: 12px;
  cursor: pointer;
  transition: background 140ms ease, color 140ms ease, border-color 140ms ease;
}
.wb__clarify-chip:hover {
  color: var(--text, #ececec);
  border-color: var(--st-waiting, #e5b566);
}
.wb__clarify-chip-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-waiting, #e5b566);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--st-waiting, #e5b566) 22%, transparent);
}

/* 输入区上沿的轻微渐变遮罩：让滚动中的消息在 Composer 前自然淡出，
   只是一层背景（pointer-events: none），不遮挡内容、不改变点击区域。 */
.wb__composer::before {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  top: -16px;
  height: 16px;
  pointer-events: none;
  background: linear-gradient(to top, var(--bg, #212121) 25%, transparent);
}

/* 预算叫停面板：替代输入框，只给结论与下一步 */
.budget-panel {
  padding: 14px 16px;
  border: 1px solid color-mix(in srgb, var(--st-error, #ff5a47) 38%, transparent);
  border-radius: var(--radius-lg, 12px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
}
.budget-panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.budget-panel__title {
  font-size: 14px;
  font-weight: 600;
  color: var(--st-error, #ff5a47);
}
.budget-panel__summary {
  margin: 8px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  max-height: 120px;
  overflow-y: auto;
}
.budget-panel__summary--muted {
  color: var(--text-3, #9b9b9b);
}

/* ======================= 右栏抽屉（<1200） ======================= */
.wb-drawer-root {
  position: fixed;
  inset: 0;
  z-index: 900;
  display: flex;
  justify-content: flex-end;
}
.wb-drawer-mask {
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, 0.42);
}
.wb-drawer {
  position: relative;
  width: min(420px, 92vw);
  height: 100%;
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--bg, #212121);
}
.wb-drawer__workspace {
  flex: 1;
  min-height: 0;
  display: flex;
}
.wb-drawer-enter-active,
.wb-drawer-leave-active {
  transition: opacity 180ms ease;
}
.wb-drawer-enter-active .wb-drawer,
.wb-drawer-leave-active .wb-drawer {
  transition: transform 320ms cubic-bezier(0.22, 1.45, 0.36, 1);
}
.wb-drawer-enter-from,
.wb-drawer-leave-to {
  opacity: 0;
}
.wb-drawer-enter-from .wb-drawer,
.wb-drawer-leave-to .wb-drawer {
  transform: translateX(48px) scale(0.97);
}

/* ======================= 窄屏（<768） ======================= */
@media (max-width: 767px) {
  .empty__title {
    font-size: 26px;
    line-height: 34px;
  }
  .empty__pills {
    grid-template-columns: minmax(0, 1fr);
  }
  .recent__meta {
    max-width: 45%;
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
  }
}

@media (prefers-reduced-motion: reduce) {
  .wb-drawer-enter-active,
  .wb-drawer-leave-active,
  .wb-drawer-enter-active .wb-drawer,
  .wb-drawer-leave-active .wb-drawer {
    transition: none;
  }
}
</style>
