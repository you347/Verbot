<script setup lang="ts">
/**
 * 本文件用途：Verbot 工作台（/dashboard）—— 三栏：左栏导航/会话、中栏会话流 + Composer、右栏任务追踪。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（task / agent / output）
 *   - contracts/ws/events.md（agent_status / task_progress / conversation_message 实时驱动）
 * 数据真实性（硬约束）：
 *   1. 任务列表/详情/步骤/产出/Agent 一律走真实接口，进度只来自 task_progress WS；
 *   2. 停止是两个瞬间：点击 →「停止请求已发出」→ 独立 GET 详情确认 status=cancelled →「已安全停止」；
 *   3. budget_exceeded 直接读字段，不猜摘要；错误原因外露在会话流与输入条上方；
 *   4. 轮询只用于「拉真实状态」，不用于推进任何步骤/百分比。
 * 说明：窄屏（<1080）右栏变抽屉；<768 左栏变抽屉（01 的侧栏只服务非 dashboard 路由，本页保留自有的 WorkbenchSidebar）。
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import WorkbenchSidebar from '@/components/workbench/WorkbenchSidebar.vue'
import SessionTopBar from '@/components/workbench/SessionTopBar.vue'
import ConversationPanel from '@/components/workbench/ConversationPanel.vue'
import ComposerBar from '@/components/workbench/ComposerBar.vue'
import TaskTrackerPanel from '@/components/workbench/TaskTrackerPanel.vue'
import MultiAgentPanel from '@/components/MultiAgentPanel.vue'
import OutputPreview from '@/components/OutputPreview.vue'
import { request_plan_edit } from '@/components/workbench/planEditor'
import type {
  WorkbenchBackgroundTask,
  WorkbenchConversationItem,
  WorkbenchMessage,
  WorkbenchMessageMetadata,
  WorkbenchStep,
  WorkbenchTaskHeader
} from '@/components/workbench/types'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { listOutputs, type OutputItem } from '@/api/resource'
import {
  deleteTask,
  updateTaskTitle,
  toggleTaskPin,
  stopTask as stopTask_api,
  sendSessionMessage,
  submitTaskInput,
  type Attachment
} from '@/api/task'
import { ApiError } from '@/api/request'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()
const task_store = useTaskStore()
const auth = useAuthStore()
const ui = useUiStore()

/* --------------------------------- 页面状态 -------------------------------- */
/** 当前选中任务 ID（null = 空态） */
const selected_task_id = ref<number | null>(null)
/** 页内可见的加载失败信息（不静默吞掉） */
const error_message = ref('')
/** 提交中 */
const submitting = ref(false)

/**
 * 当前聊天区的会话标识（同一会话的多轮任务共用）。
 * - 新会话：null → 第一次 POST /tasks 不带 session_id，由服务端生成 UUID，响应里取回；
 * - 之后的每一轮：原样带回这个 session_id，侧栏按 session 聚合并显示轮次；
 * - 选中历史任务：采用该任务的 session_id（legacy-<id> 也照用，继续聊就并入那一行）。
 */
const chat_session_id = ref<string | null>(null)

/* ------------------------------ 输入条双向绑定 ----------------------------- */
const composer_agent_id = ref<number | null>(null)
const composer_workspace = ref('')
const composer_mode = ref<'plan' | 'goal'>('plan')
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

/* -------------------------------- 数据派生 -------------------------------- */

/** 左栏「对话」列表：真实任务列表（同一 session 的多轮由侧栏归并成一行） */
const conversations = computed<WorkbenchConversationItem[]>(() =>
  task_store.tasks.map((t) => ({
    id: t.id,
    session_id: t.session_id ?? null,
    title: t.title || '',
    status: String(t.status),
    // 最近活动时间：完成 > 开始 > 创建（列表项无 updated_at）
    updated_at: t.completed_at ?? t.started_at ?? t.created_at,
    pinned: t.pinned === true
  }))
)

/** 任务 ID -> 标题 映射（供后台任务反查展示） */
const task_title_map = computed<Record<number, string>>(() => {
  const map: Record<number, string> = {}
  for (const t of task_store.tasks) {
    map[t.id] = t.title || ''
  }
  return map
})

/** 左栏「后台任务」：Agent 实时状态中正在执行的任务（GET /agents/status + WS） */
const background_tasks = computed<WorkbenchBackgroundTask[]>(() =>
  agent_store.realtimeList
    .filter((rt) => rt.task_id != null)
    .map((rt) => ({
      agent_id: rt.agent_id,
      agent_name: rt.name || agent_store.agentNameMap[rt.agent_id] || '',
      task_id: rt.task_id as number,
      task_title: task_title_map.value[rt.task_id as number] ?? '',
      status: String(rt.status),
      progress: rt.progress
    }))
)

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

/** 中栏会话消息（只显示当前任务的对话，避免串台） */
const messages = computed<WorkbenchMessage[]>(() => {
  const task = task_store.current_task
  if (!task) return []

  // 只显示当前任务的对话（task_id 为 null 的历史消息不属于任何任务，不能串进来）
  const list: WorkbenchMessage[] = task_store.messages
    .filter((m) => m.task_id === task.id)
    .map((m) => ({
      id: m.id,
      task_id: m.task_id,
      role: m.role,
      content: m.content,
      created_at: m.created_at,
      metadata: m.metadata as WorkbenchMessageMetadata | undefined
    }))
  // 任务原始指令作为首条用户消息（真实：TaskDetail.input_text）
  // 若该指令已出现在历史消息里（同一 task_id 的 user 消息），则不重复插入。
  if (task.input_text && !list.some((m) => m.task_id === task.id && m.role === 'user')) {
    list.unshift({
      id: -1,
      task_id: task.id,
      role: 'user',
      content: task.input_text,
      created_at: task.started_at ?? new Date().toISOString(),
      metadata: undefined
    })
  }
  return list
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
    output_result: s.output_result ?? null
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
    return '预算已用尽，无法在此续跑：请在「用量与成本」调高预算后重试，或新建任务。'
  }
  if (waiting_input.value) {
    return '当前任务正在等待输入：发送将直接回复它（同一个 session，不新增任务）。'
  }
  if (composer_send_blocked.value) {
    return '当前会话最新一轮仍在执行：发送暂不可用，请等待完成或先停止。'
  }
  const task = task_store.current_task
  if (task) {
    const name = agent_store.agentNameMap[task.agent_id] || `#${task.agent_id}`
    return `继续对话：沿用 Agent「${name}」与当前工作区；再发一条会归并到侧栏同一会话行。`
  }
  return '描述任务后发送：将创建任务并执行（执行 Agent + 命令模式 + 工作区），随后由实时事件填充会话。'
})

/**
 * 会话最新一轮任务：后端按它决定「续写」还是「新开」。
 * 它还在 planning/executing/retrying 时，POST /sessions/{id}/messages 会返回 40001，
 * 因此前端提前禁用发送（不是等报错再重试）。
 */
const session_latest = computed(() => {
  const sid = chat_session_id.value
  if (!sid) return null
  const list = task_store.tasks.filter((t) => t.session_id === sid)
  if (!list.length) return task_store.current_task
  return list.reduce((a, b) => {
    const ta = Date.parse(a.created_at) || a.id
    const tb = Date.parse(b.created_at) || b.id
    return tb > ta ? b : a
  })
})

/** 与后端 RUNNING_STATUSES（planning/executing/retrying）保持一致；waiting_input 允许续写 */
const SESSION_BLOCKING = ['planning', 'executing', 'retrying']
const composer_send_blocked = computed(() => {
  const latest = session_latest.value
  if (!latest) return false
  return SESSION_BLOCKING.includes(String(latest.status))
})

/** 预算叫停时禁止发送（回复无处可去）；其余场景要求先选 Agent */
const composer_disabled = computed(() =>
  budget_stopped.value ? true : !waiting_input.value && !composer_agent_id.value
)

const composer_submit_label = computed(() => {
  if (waiting_input.value) return '回复'
  return task_store.current_task ? '继续对话' : '创建任务'
})

/** 非终态：可停止 */
const RUNNING_STATUSES = ['created', 'planning', 'executing', 'waiting_input', 'retrying']
const TERMINAL_STATUSES = ['done', 'error', 'cancelled', 'failed']

const can_stop = computed(() => {
  const task = task_store.current_task
  if (!task || budget_stopped.value) return false
  return RUNNING_STATUSES.includes(String(task.status))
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

/** 产出预览（只读引用 OutputPreview，不改那个组件） */
const preview_output = ref<OutputItem | null>(null)
const preview_visible = ref(false)

function open_preview(output: OutputItem): void {
  preview_output.value = output
  preview_visible.value = true
}
function close_preview(): void {
  preview_visible.value = false
}
/** 下载通道与产出页保持一致：契约未提供下载接口，不拼假 URL */
function handle_download(output: OutputItem): void {
  ElMessage.info(`下载通道待后端确认：${output.file_path}`)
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
      }
    } catch {
      // 忽略轮询错误
    }
  }, 4000)
}

/* ------------------------------ 响应式（三栏） ------------------------------ */
/** <1080：右栏变抽屉 */
const narrow = ref(false)
/** <768：左栏变抽屉 */
const narrow_sidebar = ref(false)
const tracker_drawer = ref(false)
const sidebar_drawer = ref(false)

const TRACKER_KEY = 'verbot.wb.tracker.visible'
const tracker_visible = ref(true)

/* ---------------- 多 Agent 并发面板（原任务中心迁移到工作台） ---------------- */
const COLLAB_KEY = 'verbot.wb.collab_open'
const collab_open = ref(false)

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

let mq_narrow: MediaQueryList | null = null
let mq_sidebar: MediaQueryList | null = null

function on_narrow_change(event: MediaQueryListEvent): void {
  narrow.value = event.matches
  if (!narrow.value) tracker_drawer.value = false
}
function on_sidebar_change(event: MediaQueryListEvent): void {
  narrow_sidebar.value = event.matches
  if (!narrow_sidebar.value) sidebar_drawer.value = false
}

/** Esc 关闭本页抽屉（弹窗各自处理自己的 Esc，不抢） */
function on_global_key(event: KeyboardEvent): void {
  if (event.key !== 'Escape') return
  if (tracker_drawer.value) {
    tracker_drawer.value = false
    return
  }
  if (sidebar_drawer.value) {
    sidebar_drawer.value = false
  }
}

/* --------------------------------- 加载 -------------------------------- */

onMounted(() => {
  read_tracker_pref()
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
  // 独立窗口打开：/dashboard?task=123
  const query_task = Number(route.query.task)
  if (Number.isFinite(query_task) && query_task > 0) {
    void select_task(query_task)
    return
  }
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
  const tracker_mq = window.matchMedia('(max-width: 1079px)')
  const sidebar_mq = window.matchMedia('(max-width: 767px)')
  narrow.value = tracker_mq.matches
  narrow_sidebar.value = sidebar_mq.matches
  mq_narrow = tracker_mq
  mq_sidebar = sidebar_mq
  tracker_mq.addEventListener('change', on_narrow_change)
  sidebar_mq.addEventListener('change', on_sidebar_change)
}

onUnmounted(() => {
  stop_task_poll()
  stop_stop_confirm()
  window.removeEventListener('keydown', on_global_key)
  mq_narrow?.removeEventListener('change', on_narrow_change)
  mq_sidebar?.removeEventListener('change', on_sidebar_change)
})

/** 首次加载：任务列表 + Agent 列表 + 实时状态 并行拉取 */
async function load_all(): Promise<void> {
  error_message.value = ''
  const results = await Promise.allSettled([
    task_store.fetchTasks({ page: 1, size: 50 }),
    agent_store.fetchAgents({ page: 1, size: 50 }),
    agent_store.fetchRealtimeStatus()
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

/** 选择任务：拉详情 + 该 Agent 的历史对话 + Agent 详情 + 产出 */
async function select_task(task_id: number): Promise<void> {
  stop_stop_confirm()
  selected_task_id.value = task_id
  error_message.value = ''
  stop_phase.value = 'idle'
  stop_error.value = ''
  tracker_drawer.value = false
  sidebar_drawer.value = false
  try {
    await task_store.fetchTaskDetail(task_id)
  } catch (error) {
    error_message.value = error instanceof Error ? error.message : '加载任务详情失败'
    return
  }
  const task = task_store.current_task
  if (!task) return

  // 采用该任务所属的会话：后续在同一聊天区提交时原样带回，侧栏才归并得出轮次
  chat_session_id.value = task.session_id ?? null
  composer_workspace.value = task.workspace_path || ''
  composer_agent_id.value = task.agent_id
  composer_attachments.value = task.attachments ?? []
  if (task.command_mode === 'plan' || task.command_mode === 'goal') {
    composer_mode.value = task.command_mode
  }

  await Promise.allSettled([
    agent_store.fetchAgentDetail(task.agent_id),
    task_store.fetchConversations(task.agent_id, 1, 50),
    load_outputs()
  ])

  if (TERMINAL_STATUSES.includes(String(task.status))) {
    stop_task_poll()
  } else {
    start_task_poll()
  }
}

/**
 * 侧栏选择：进入任务详情路由（/tasks/:task_id）。
 * 新的信息架构里「一条会话 = 详情页」，刷新后仍停在该任务；工作台只负责新建会话与本次创建后的即时会话。
 */
function handle_select(task_id: number): void {
  sidebar_drawer.value = false
  void router.push({ name: 'task_detail', params: { task_id } })
}

/** 「新建任务」：清空选择回到空态（由 ui.store 开关驱动，与侧栏解耦） */
function start_new_task(): void {
  stop_stop_confirm()
  stop_task_poll()
  selected_task_id.value = null
  task_store.current_task = null
  // 新聊天区 = 新会话：第一次提交不带 session_id，由服务端生成，响应里再取回
  chat_session_id.value = null
  composer_text.value = ui.composer_prefill || ''
  ui.composer_prefill = ''
  composer_attachments.value = []
  stop_phase.value = 'idle'
  stop_error.value = ''
  outputs.value = []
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
async function handle_submit(text: string): Promise<void> {
  if (composer_send_blocked.value || budget_stopped.value) return

  /*
   * 真正等用户说话（plan 确认 / Agent 追问）→ POST /tasks/{id}/input。
   * 400/404 说明挂起的运行上下文已不在：提示「已无法续写」并刷新详情，不重试。
   */
  if (waiting_input.value && task_store.current_task) {
    const task = task_store.current_task
    submitting.value = true
    try {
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
      }
    } finally {
      submitting.value = false
    }
    return
  }

  if (!composer_agent_id.value) {
    ElMessage.warning('请选择执行 Agent')
    return
  }

  const sid = chat_session_id.value ?? new_session_id()
  submitting.value = true
  try {
    const data = await sendSessionMessage(sid, {
      content: text,
      input_type: 'text',
      // 新开任务时必填；续写时服务端忽略
      agent_id: composer_agent_id.value,
      command_mode: composer_mode.value,
      workspace_path: composer_workspace.value,
      attachments: composer_attachments.value.length ? composer_attachments.value : null
    })
    chat_session_id.value = data.session_id || sid

    await task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
    if (data.action === 'created') {
      ElMessage.success(
        composer_mode.value === 'plan'
          ? '已开启新一轮执行（计划待确认）'
          : '已开启新一轮执行'
      )
    } else {
      ElMessage.success('已发送到当前任务')
    }
    // created=新任务；input=被续写的任务。两种都把聊天区切到响应里的 task_id
    await select_task(data.task_id)
  } catch (error) {
    if (error instanceof ApiError && error.code === 40001) {
      // 后端唯一会出现的「等待」分支；不重试
      ElMessage.warning(error.message || '会话里最新一条任务还在执行，请等待完成或先停止')
    } else {
      ElMessage.error(error instanceof Error ? error.message : '发送失败')
    }
  } finally {
    submitting.value = false
  }
}

/** 侧栏重命名 */
async function handle_rename(task_id: number, title: string): Promise<void> {
  try {
    await updateTaskTitle(task_id, title)
    const t = task_store.tasks.find((x) => x.id === task_id)
    if (t) t.title = title
    if (task_store.current_task?.id === task_id) {
      task_store.current_task.title = title
    }
    ElMessage.success('已重命名')
  } catch {
    ElMessage.error('重命名失败')
  }
}

/** 侧栏删除（软删除） */
async function handle_delete(task_id: number): Promise<void> {
  try {
    await deleteTask(task_id)
    task_store.tasks = task_store.tasks.filter((x) => x.id !== task_id)
    if (selected_task_id.value === task_id) {
      start_new_task()
    }
    ElMessage.success('已删除')
  } catch {
    ElMessage.error('删除失败')
  }
}

/** 侧栏置顶切换 */
async function handle_pin(task_id: number): Promise<void> {
  try {
    const t = task_store.tasks.find((x) => x.id === task_id)
    const next = !(t?.pinned)
    const data = await toggleTaskPin(task_id, next)
    if (t) t.pinned = data.pinned ?? next
    ElMessage.success(next ? '已置顶' : '已取消置顶')
  } catch {
    ElMessage.error('操作失败')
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
</script>

<template>
  <div class="workbench">
    <!-- 左栏：本页自有（01 的侧栏只服务非 dashboard 路由） -->
    <div class="wb__side" :class="{ 'is-drawer-open': sidebar_drawer }">
      <WorkbenchSidebar
        :conversations="conversations"
        :background_tasks="background_tasks"
        :active_task_id="selected_task_id"
        :username="auth.profile?.username ?? ''"
        :realtime_connected="agent_store.realtime_connected"
        :loading="task_store.loading"
        @select="handle_select"
        @rename="handle_rename"
        @remove="handle_delete"
        @pin="handle_pin"
      />
    </div>

    <div class="wb__center">
      <SessionTopBar
        :header="header"
        :stop_phase="stop_phase"
        :stop_error="stop_error"
        :can_stop="can_stop"
        :can_retry="can_retry"
        :live_step_order="live.order"
        :total_steps="live.total ?? steps.length"
        :tracker_visible="narrow ? tracker_drawer : tracker_visible"
        @stop="handle_stop"
        @retry="handle_retry"
        @toggle_tracker="toggle_tracker"
        @toggle_sidebar="sidebar_drawer = !sidebar_drawer"
      />

      <div v-if="error_message" class="wb__error">
        <span>加载失败：{{ error_message }}</span>
        <button type="button" class="wb__error-act" @click="load_all()">重试</button>
      </div>

      <!-- 空态：居中标题 + 居中 Composer（max 720）+ 一行 36px 胶囊 -->
      <div v-if="selected_task_id == null" class="empty">
        <h1 class="empty__title">嗨，{{ auth.profile?.username ?? '朋友' }}，今天要做点什么？</h1>

        <div class="empty__composer">
          <ComposerBar
            v-model:agent_id="composer_agent_id"
            v-model:workspace_path="composer_workspace"
            v-model:mode="composer_mode"
            v-model:text="composer_text"
            :agents="agent_options"
            v-model:attachments="composer_attachments"
            :disabled="composer_disabled"
            :submitting="submitting"
            :hint="composer_hint"
            submit_label="创建任务"
            @submit="handle_submit"
          />
        </div>

        <div class="empty__pills">
          <button
            v-for="(p, i) in starter_pills"
            :key="p.key"
            type="button"
            class="pill"
            @click="apply_pill(p.prompt)"
          >
            <svg
              class="pill__icon"
              :class="`pill__icon--${i + 1}`"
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
        <!-- 多 Agent 并发状态（原任务中心的面板迁移到工作台，默认收起，选择记在本地） -->
        <section class="collab">
          <button
            type="button"
            class="collab__head"
            :aria-expanded="collab_open"
            aria-controls="wb-collab"
            @click="toggle_collab"
          >
            <span class="collab__title">多 Agent 并发状态</span>
            <span class="collab__hint">子任务拆解与并发进度 · 实时通道驱动</span>
            <svg class="collab__chev" :class="{ 'is-closed': !collab_open }" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="m6 9 6 6 6-6" />
            </svg>
          </button>
          <div v-if="collab_open" id="wb-collab" class="collab__body">
            <MultiAgentPanel :refresh_ms="0" />
          </div>
        </section>

        <ConversationPanel
          :header="header"
          :messages="messages"
          :steps="steps"
          :live_step_order="live.order"
          :live_progress="live.progress"
          :loading="!header"
          :error="error_message"
        />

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

        <div v-else class="wb__composer">
          <ComposerBar
            v-model:agent_id="composer_agent_id"
            v-model:workspace_path="composer_workspace"
            v-model:mode="composer_mode"
            v-model:text="composer_text"
            :agents="agent_options"
            v-model:attachments="composer_attachments"
            :disabled="composer_disabled"
            :submitting="submitting"
            :hint="composer_hint"
            :submit_label="composer_submit_label"
            :can_stop="can_stop"
            :stop_phase="stop_phase === 'idle' || stop_phase === 'requested' ? stop_phase : 'idle'"
            :send_blocked="composer_send_blocked"
            @submit="handle_submit"
            @stop="handle_stop"
          />
        </div>
      </template>
    </div>

    <!-- 右栏：≥1080 内嵌 360px -->
    <TaskTrackerPanel
      v-if="!narrow && tracker_visible"
      class="wb__tracker"
      :task="header"
      :steps="steps"
      :outputs="outputs"
      :outputs_error="outputs_error"
      :stop_phase="stop_phase"
      :can_stop="can_stop"
      :can_retry="can_retry"
      :loading="selected_task_id != null && !header"
      @stop="handle_stop"
      @retry="handle_retry"
      @edit_plan="handle_edit_plan"
      @preview="open_preview"
    />

    <!-- <1080：右栏抽屉 -->
    <Teleport to="body">
      <Transition name="wb-drawer">
        <div v-if="narrow && tracker_drawer" class="wb-drawer-root">
          <div class="wb-drawer-mask" @click="tracker_drawer = false" />
          <aside class="wb-drawer">
            <TaskTrackerPanel
              overlay
              :task="header"
              :steps="steps"
              :outputs="outputs"
              :outputs_error="outputs_error"
              :stop_phase="stop_phase"
              :can_stop="can_stop"
              :can_retry="can_retry"
              :loading="selected_task_id != null && !header"
              @stop="handle_stop"
              @retry="handle_retry"
              @edit_plan="handle_edit_plan"
              @preview="open_preview"
              @close="tracker_drawer = false"
            />
          </aside>
        </div>
      </Transition>
    </Teleport>

    <!-- <768：左栏抽屉遮罩 -->
    <div
      v-if="narrow_sidebar && sidebar_drawer"
      class="wb__scrim"
      aria-hidden="true"
      @click="sidebar_drawer = false"
    />

    <!-- 产出预览（只读引用 OutputPreview） -->
    <OutputPreview
      :visible="preview_visible"
      :output="preview_output"
      @close="close_preview"
      @download="handle_download"
    />
  </div>
</template>

<style scoped>
/* ======================= 三栏骨架 ======================= */
.workbench {
  height: 100%;
  display: flex;
  overflow: hidden;
  background: var(--bg, #212121);
}

.wb__side {
  flex: none;
  display: flex;
  min-height: 0;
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

/* ======================= 空态（clone 形体） ======================= */
.empty {
  /* 四个胶囊图标色：clone 里唯一的彩色装饰，只在本页局部生效 */
  --pill-i1: #e0a300;
  --pill-i2: #7a5af8;
  --pill-i3: #3b82f6;
  --pill-i4: #22b8a6;

  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  overflow-y: auto;
  padding: 24px 16px 56px;
}

.empty__title {
  margin: 0 0 32px;
  text-align: center;
  font-size: 26px;
  font-weight: 400;
  letter-spacing: -0.01em;
  line-height: 1.25;
  color: var(--text, #ececec);
}
@media (min-width: 640px) {
  .empty__title {
    font-size: 30px;
  }
}

.empty__composer {
  width: 100%;
  max-width: 720px;
}

.empty__pills {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 20px;
  max-width: 720px;
}

/* 单个胶囊：36px / 全圆角 / 13px */
.pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  padding: 0 14px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.03);
  font-family: inherit;
  font-size: 13px;
  color: var(--text, #ececec);
  cursor: pointer;
  transition: background 120ms ease, border-color 120ms ease;
}
.pill:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.pill__icon {
  flex: none;
}
.pill__icon--1 {
  color: var(--pill-i1);
}
.pill__icon--2 {
  color: var(--pill-i2);
}
.pill__icon--3 {
  color: var(--pill-i3);
}
.pill__icon--4 {
  color: var(--pill-i4);
}

/* ======================= 多 Agent 并发面板（可折叠） ======================= */
.collab {
  flex: none;
  padding: 0 16px;
}
.collab__head {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  max-width: var(--content-w, 768px);
  margin: 0 auto;
  padding: 6px 4px;
  border: none;
  background: transparent;
  font-family: inherit;
  text-align: left;
  cursor: pointer;
  color: var(--text-3, #9b9b9b);
}
.collab__head:hover {
  color: var(--text-2, #b4b4b4);
}
.collab__title {
  font-size: 12px;
  font-weight: 500;
}
.collab__hint {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  opacity: 0.85;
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
  max-width: var(--content-w, 768px);
  margin: 0 auto 8px;
}
@media (prefers-reduced-motion: reduce) {
  .collab__chev {
    transition: none;
  }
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
  flex: none;
  width: 100%;
  max-width: var(--content-w, 768px);
  margin: 0 auto;
  padding: 8px 16px 16px;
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

/* ======================= 右栏抽屉（<1080） ======================= */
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
  width: min(380px, 92vw);
  height: 100%;
  display: flex;
  min-height: 0;
  background: var(--bg, #212121);
}
.wb-drawer-enter-active,
.wb-drawer-leave-active {
  transition: opacity 180ms ease;
}
.wb-drawer-enter-active .wb-drawer,
.wb-drawer-leave-active .wb-drawer {
  transition: transform 220ms cubic-bezier(0.1, 0.9, 0.2, 1);
}
.wb-drawer-enter-from,
.wb-drawer-leave-to {
  opacity: 0;
}
.wb-drawer-enter-from .wb-drawer,
.wb-drawer-leave-to .wb-drawer {
  transform: translateX(24px);
}

/* ======================= 左栏抽屉（<768） ======================= */
.wb__scrim {
  position: fixed;
  inset: 0;
  z-index: 940;
  background: rgba(0, 0, 0, 0.42);
}

@media (max-width: 767px) {
  .wb__side {
    position: fixed;
    top: 0;
    bottom: 0;
    left: 0;
    z-index: 950;
    transform: translateX(-100%);
    transition: transform 220ms cubic-bezier(0.1, 0.9, 0.2, 1);
  }
  .wb__side.is-drawer-open {
    transform: none;
    box-shadow: var(--shadow-lg, 0 8px 24px rgba(0, 0, 0, 0.4));
  }
  .empty__title {
    font-size: 26px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .wb-drawer-enter-active,
  .wb-drawer-leave-active,
  .wb-drawer-enter-active .wb-drawer,
  .wb-drawer-leave-active .wb-drawer,
  .wb__side {
    transition: none;
  }
}
</style>
