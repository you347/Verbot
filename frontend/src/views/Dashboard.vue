<script setup lang="ts">
/**
 * 本文件用途：Verbot「任务工作台」—— 桌面三栏（左：导航/对话/后台任务；中：任务头+会话流+输入条；右：追踪/技能/记忆/终端）。
 * 依据契约：
 *   - 本地Agent系统前端页面.pdf 第 1 页（深色三栏工作台）
 *   - contracts/openapi/java-api.yaml（task / agent / skill / output / memory）
 *   - contracts/ws/events.md（agent_status / task_progress / conversation_message 实时驱动）
 * 数据真实性（硬约束）：
 *   1. 任务列表/详情/步骤、Agent、Skill、记忆一律走真实接口；
 *   2. 会话与进度由既有 WebSocket 事件（stores 消费）实时更新；
 *   3. 无后端来源的内容显示空态/占位并说明（如四象限短期记忆、桌面终端），加载中/失败可见；
 *   4. 底部输入条：等待输入任务直接回复（POST /tasks/{id}/input）；否则以「创建任务」方式提交
 *      （会话内追问暂无对应接口，绝不臆造）。
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import WorkbenchSidebar from '@/components/workbench/WorkbenchSidebar.vue'
import ConversationPanel from '@/components/workbench/ConversationPanel.vue'
import ComposerBar from '@/components/workbench/ComposerBar.vue'
import TaskTrackerPanel from '@/components/workbench/TaskTrackerPanel.vue'
import type {
  WorkbenchBackgroundTask,
  WorkbenchConversationItem,
  WorkbenchMemoryQuadrant,
  WorkbenchMessage,
  WorkbenchMessageMetadata,
  WorkbenchStep,
  WorkbenchTaskHeader,
  WorkbenchTrackerRow
} from '@/components/workbench/types'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import { useAuthStore } from '@/stores/auth'
import { useUiStore } from '@/stores/ui'
import { listAgentMemories, listGlobalMemories } from '@/api/resource'
import { deleteTask, updateTask, updateTaskTitle, toggleTaskPin, type Attachment } from '@/api/task'
import { clean_title } from '@/utils/format'

const agent_store = useAgentStore()
const task_store = useTaskStore()
const auth = useAuthStore()
const ui = useUiStore()

/* --------------------------------- 页面状态 -------------------------------- */
/** 当前选中任务 ID */
const selected_task_id = ref<number | null>(null)
/** 页内可见的加载失败信息（不静默吞掉） */
const error_message = ref('')
/** 提交中 */
const submitting = ref(false)
/** 记忆计数（真实：仅长期记忆有接口，短期为 null 占位） */
const memory = ref<{ global_long: number | null; private_long: number | null }>({
  global_long: null,
  private_long: null
})

/* ------------------------------ 输入条双向绑定 ----------------------------- */
/** 图纸标题栏里的日期（静态字符串，避免定时器） */
const today = new Date().toLocaleDateString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit' }).replace(/\//g, '-')

const composer_agent_id = ref<number | null>(null)
const composer_workspace = ref('')
const composer_mode = ref<'plan' | 'goal'>('plan')
/** 输入条文本（可被首页建议 chips 预填） */
const composer_text = ref('')
/** 输入条附件（用户可增删；随「创建任务」提交为 attachments） */
const composer_attachments = ref<Attachment[]>([])

/** 空态建议 chips：与 P1 真实 Skill 对应，不臆造能力 */
/**
 * 首屏建议（图标 + 文案）。
 * 图标用轻量字形而非 emoji，避免在不同系统上渲染差异过大。
 */
const starter_chips = [
  { icon: '▤', text: '读一下工作区里的文件' },
  { icon: '⌕', text: '在工作区里搜索一份文件' },
  { icon: '◈', text: '看一下当前的系统资源占用' },
  { icon: '✎', text: '把结果写成一份报告' },
  { icon: '◎', text: '搜索今天的 AI 新闻' },
  { icon: '⤓', text: '抓取某个网页的内容' }
]

/* -------------------------------- 数据派生 -------------------------------- */

/** 左栏「对话」列表：真实任务列表（每个任务视为一条会话线程） */
const conversations = computed<WorkbenchConversationItem[]>(() =>
  task_store.tasks.map((t) => ({
    id: t.id,
    title: t.title || '',
    status: String(t.status),
    // 最近活动时间：完成 > 开始 > 创建（列表项无 updated_at）
    updated_at: t.completed_at ?? t.started_at ?? t.created_at,
    pinned: t.pinned === true
  }))
)

/** 任务 ID -> 标题 映射（供后台任务/追踪反查展示） */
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

/** 中栏任务头（真实：TaskDetail + AgentDetail） */
const header = computed<WorkbenchTaskHeader | null>(() => {
  // 未选中任务 → 空态英雄区（不展示会话头）
  if (selected_task_id.value == null) return null
  const task = task_store.current_task
  if (!task) return null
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
    completed_at: task.completed_at ?? null
  }
})

/**
 * 中栏会话消息。
 *
 * 会话连续性：task 是「一次执行单元」，但用户感知的是「同一会话」。
 * 故这里**不按单个 task 硬切**，而是保留「当前任务 + 上一个任务」的对话，
 * 让上文在切换轮次后仍然可见（更早的任务不再拉入，避免无限堆积）。
 */
const messages = computed<WorkbenchMessage[]>(() => {
  const task = task_store.current_task
  if (!task) return []

  // 只显示当前任务的对话（避免串台）
  const list: WorkbenchMessage[] = task_store.messages
    .filter((m) => m.task_id === null || m.task_id === task.id)
    .map((m) => ({
      id: m.id,
      task_id: m.task_id,
      role: m.role,
      content: m.content,
      created_at: m.created_at,
      metadata: m.metadata as WorkbenchMessageMetadata | undefined
    }))
  // 任务原始指令作为首条用户气泡（真实：TaskDetail.input_text）；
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

/** 中栏执行步骤（真实：TaskDetail.steps） */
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
    duration_ms: s.duration_ms
  }))
)

/** 实时进度（仅当 WS task_progress 对应当前任务时有效） */
const live = computed<{ order: number | null; progress: number | null }>(() => {
  const lp = task_store.live_progress
  const task = task_store.current_task
  if (lp && task && lp.task_id === task.id) {
    return { order: lp.step_order, progress: lp.progress }
  }
  return { order: null, progress: null }
})

/** 右栏任务追踪：每个 Agent 一行（真实：Agent 列表 + 实时状态） */
const trackers = computed<WorkbenchTrackerRow[]>(() =>
  agent_store.agents.map((a) => {
    const rt = agent_store.realtime_status[a.id]
    const task_id = rt?.task_id ?? null
    return {
      agent_id: a.id,
      name: a.name,
      status: String(rt?.status ?? a.status),
      task_id,
      task_title: task_id != null ? task_title_map.value[task_id] ?? '' : '',
      progress: rt?.progress ?? 0
    }
  })
)

/** 右栏已绑定 Skill（真实：当前任务 Agent 的 AgentDetail.skills） */
const bound_skills = computed(() => header.value?.skills ?? [])

/** 右栏四象限记忆（2×2）；短期记忆当前契约未提供接口 → 占位 null */
const memory_quadrants = computed<WorkbenchMemoryQuadrant[]>(() => [
  {
    key: 'shared-long',
    name: '共享长期',
    desc: '全局记忆 · 用户可维护',
    count: memory.value.global_long
  },
  {
    key: 'private-long',
    name: '私有长期',
    desc: 'Agent 私有记忆 · 只读',
    count: memory.value.private_long
  },
  {
    key: 'shared-short',
    name: '共享短期',
    desc: '接口未提供 · P2 规划',
    count: null
  },
  {
    key: 'private-short',
    name: '私有短期',
    desc: '接口未提供 · P2 规划',
    count: null
  }
])

/** 输入条可选 Agent（真实：Agent 列表） */
const agent_options = computed(() => agent_store.agents.map((a) => ({ id: a.id, name: a.name })))

/** 当前任务是否等待用户输入（决定输入条提交语义） */
const waiting_input = computed(
  () => selected_task_id.value != null && task_store.current_task?.status === 'waiting_input'
)

/**
 * 输入条提交语义提示。
 *
 * 说明「为什么是新建一轮执行」：task 是**一次执行单元**，没有独立的 conversation 实体；
 * 但同一 Agent 的对话上下文由**私有短期记忆**（D43，Redis `session:agent:{uid}:{aid}`）
 * 自动延续 —— 故对用户而言等价于「在同一会话里继续说」。
 */
const composer_hint = computed(() => {
  if (waiting_input.value) {
    return '当前任务正在等待输入：发送将直接回复该任务（POST /api/v1/tasks/{id}/input）。'
  }
  const task = task_store.current_task
  if (task) {
    const name = agent_store.agentNameMap[task.agent_id] || `#${task.agent_id}`
    return `继续对话：沿用 Agent「${name}」与当前工作区，上文由短期记忆自动带入（同一 Agent 内有效）。`
  }
  return '描述任务后发送：将创建任务并执行（执行 Agent + 命令模式 + 工作区），随后由实时事件填充会话。'
})

const composer_disabled = computed(() => !waiting_input.value && !composer_agent_id.value)

/** 当前任务是否处于"可停止"的非终态 */
const TASK_TERMINAL = ['done', 'error', 'cancelled', 'completed', 'failed']
const can_stop = computed(() => {
  const task = task_store.current_task
  if (!task) return false
  return !TASK_TERMINAL.includes(String(task.status))
})

const stopping = ref(false)

/** 停止当前任务：调用真实接口后拉一次详情，让状态章跟着变 */
async function handle_stop(): Promise<void> {
  const task = task_store.current_task
  if (!task || stopping.value) return
  stopping.value = true
  try {
    await task_store.stopTask(task.id)
    await task_store.fetchTaskDetail(task.id).catch(() => undefined)
    ElMessage.success('已发送停止指令')
  } catch {
    // 统一错误提示
  } finally {
    stopping.value = false
  }
}
const composer_submit_label = computed(() => {
  if (waiting_input.value) return '回复'
  return task_store.current_task ? '继续对话' : '创建任务'
})

/* --------------------------------- 生命周期 -------------------------------- */

/**
 * 当前任务轮询：WS 只推增量（task_progress），**没有终态事件**，
 * 任务结束后前端会一直停在 executing、思考链也一直转。
 * 故非终态时每 4s 拉一次**当前任务详情**；进入终态即停。
 * 注意：不轮询 fetchTasks（任务列表），避免侧边栏每 4s 闪一次。
 */
const TERMINAL_STATUSES = ['done', 'error', 'cancelled', 'failed']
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
      // 同步更新侧边栏列表中对应项的状态（避免闪烁）
      const updated = task_store.current_task
      if (updated) {
        const idx = task_store.tasks.findIndex((t) => t.id === updated.id)
        if (idx !== -1) {
          task_store.tasks[idx] = { ...task_store.tasks[idx], status: updated.status, title: updated.title }
        }
        // 终态时刷新一次列表（进行中分组需要更新）
        if (TERMINAL_STATUSES.includes(String(updated.status))) {
          stop_task_poll()
          void task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
        }
      }
    } catch {
      // 忽略轮询错误
    }
  }, 4000)
}

onMounted(() => {
  void load_all()
  /*
   * 预填兜底：别的页面（如技能页「用这个技能建任务」）会先写 composer_prefill 再跳过来。
   * 那一刻本组件还没挂载，下面的 watch(new_task_open) 不会触发，所以挂载时再消费一次。
   */
  if (ui.composer_prefill) {
    composer_text.value = ui.composer_prefill
    ui.composer_prefill = ''
  }
})

onUnmounted(stop_task_poll)

/** 「+ 新建任务」：清空选择回到空态英雄区（由 ui.store 开关驱动，与侧栏解耦） */
/* ------------------------------ 图纸准星 ------------------------------ */
/**
 * 只在"空白方格"上显示准星：指针进入输入卡、建议 chips、标题时关掉。
 * 有内容的地方它是噪音；空白的测量表面上，它才是这个世界该有的光标。
 */
const xhair_on = ref(false)
const xhair_x = ref(0)
const xhair_y = ref(0)

function on_hero_move(event: PointerEvent): void {
  const host = event.currentTarget as HTMLElement | null
  if (!host) return
  const target = event.target as HTMLElement | null
  // 落在实体内容上就不画准星
  if (
    target?.closest(
      '.hero__composer, .hero__chips, .hero__title, .hero__sub, button, a, input, textarea'
    )
  ) {
    xhair_on.value = false
    return
  }
  const rect = host.getBoundingClientRect()
  const x = Math.round(event.clientX - rect.left)
  const y = Math.round(event.clientY - rect.top)
  xhair_x.value = x
  xhair_y.value = y
  host.style.setProperty('--xh-x', String(x))
  host.style.setProperty('--xh-y', String(y))
  xhair_on.value = true
}

function start_new_task(): void {
  selected_task_id.value = null
  // 预填优先：从技能页「用这个技能建任务」跳过来时带上提示
  composer_text.value = ui.composer_prefill || ''
  ui.composer_prefill = ''
  composer_attachments.value = []
}
watch(
  () => ui.new_task_open,
  (open) => {
    if (open) {
      start_new_task()
      ui.closeNewTask()
    }
  },
  // immediate：从别的页面带着 new_task_open=true 跳进来时，也能立刻消费
  { immediate: true }
)

/** 首次加载：任务列表 + Agent 列表 + 实时状态 + 全局记忆计数 并行拉取 */
async function load_all(): Promise<void> {
  error_message.value = ''
  const results = await Promise.allSettled([
    task_store.fetchTasks({ page: 1, size: 50 }),
    agent_store.fetchAgents({ page: 1, size: 50 }),
    agent_store.fetchRealtimeStatus(),
    load_global_memory()
  ])
  const failed = results.find((r) => r.status === 'rejected')
  if (failed && failed.status === 'rejected') {
    const reason: unknown = failed.reason
    error_message.value = reason instanceof Error ? reason.message : '加载工作台数据失败'
  }
  // 不自动选中历史任务：首屏停留「空态英雄区」，由用户点选对话 / 新建任务进入会话态
  if (composer_agent_id.value == null && agent_store.agents.length === 1) {
    composer_agent_id.value = agent_store.agents[0].id
  }
}

/** 选择任务：拉详情 + 该 Agent 的历史对话 + Agent 详情（模型/Skill）+ 私有记忆计数 */
async function select_task(task_id: number): Promise<void> {
  selected_task_id.value = task_id
  error_message.value = ''
  try {
    await task_store.fetchTaskDetail(task_id)
  } catch (error) {
    error_message.value = error instanceof Error ? error.message : '加载任务详情失败'
    return
  }
  const task = task_store.current_task
  if (!task) return

  composer_workspace.value = task.workspace_path || ''
  composer_agent_id.value = task.agent_id
  composer_attachments.value = task.attachments ?? []
  if (task.command_mode === 'plan' || task.command_mode === 'goal') {
    composer_mode.value = task.command_mode
  }

  await Promise.allSettled([
    agent_store.fetchAgentDetail(task.agent_id),
    task_store.fetchConversations(task.agent_id, 1, 50),
    load_private_memory(task.agent_id)
  ])

  // 非终态才轮询（终态无需再刷）
  if (TERMINAL_STATUSES.includes(String(task.status))) {
    stop_task_poll()
  } else {
    start_task_poll()
  }
}

/** 全局长期记忆计数（真实：GET /api/v1/memories/global） */
async function load_global_memory(): Promise<void> {
  const result = await listGlobalMemories({ page: 1, size: 1 })
  memory.value.global_long = result.total
}

/** 指定 Agent 私有长期记忆计数（真实：GET /api/v1/agents/{id}/memories） */
async function load_private_memory(agent_id: number): Promise<void> {
  const result = await listAgentMemories(agent_id, { page: 1, size: 1 })
  memory.value.private_long = result.total
}

/* --------------------------------- 提交动作 -------------------------------- */

/** 输入条提交：等待输入 → 回复任务；否则 → 真实创建任务（plan/goal） */
async function handle_submit(text: string): Promise<void> {
  const task = task_store.current_task

  if (waiting_input.value && task) {
    submitting.value = true
    try {
      await task_store.submitInput(task.id, { content: text, input_type: 'text' })
      ElMessage.success('已回复，等待 Agent 继续执行')
    } catch {
      // 统一错误提示（request.ts）
    } finally {
      submitting.value = false
    }
    return
  }

  if (!composer_agent_id.value) {
    ElMessage.warning('请选择执行 Agent')
    return
  }

  submitting.value = true
  try {
    const inheriting = task_store.current_task !== null
    const created = await task_store.createTask({
      agent_id: composer_agent_id.value,
      input_text: text,
      input_type: 'text',
      command_mode: composer_mode.value,
      workspace_path: composer_workspace.value,
      attachments: composer_attachments.value.length ? composer_attachments.value : null
    })
    /*
     * 两种模式都必须下发执行。
     * plan 与 goal 的差别在运行时的编排策略（plan 会先产出计划再推 plan_review 事件），
     * 不在"发不发"这一步 —— 不下发，任务就永远停在 created，
     * 默认模式点「创建任务」会毫无反应。
     */
    await task_store.executeTask(created.task_id)
    ElMessage.success(
      inheriting
        ? '已延续上下文，继续执行'
        : composer_mode.value === 'plan'
          ? '任务已创建，等待计划确认'
          : '任务已启动'
    )
    await task_store.fetchTasks({ page: 1, size: 50 })
    await select_task(created.task_id)
  } catch {
    // 统一错误提示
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
      selected_task_id.value = null
      task_store.current_task = null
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
</script>

<template>
  <div class="workbench">
    <WorkbenchSidebar
      :conversations="conversations"
      :background_tasks="background_tasks"
      :active_task_id="selected_task_id"
      :username="auth.profile?.username ?? ''"
      :realtime_connected="agent_store.realtime_connected"
      :loading="task_store.loading"
      @select="select_task"
      @rename="handle_rename"
      @remove="handle_delete"
      @pin="handle_pin"
    />

    <div class="workbench__center-col">
      <div v-if="error_message" class="workbench__error">
        <span>加载失败：{{ error_message }}</span>
        <button class="btn btn-ghost btn-sm" @click="load_all()">重试</button>
      </div>

      <!-- 空态：Copilot 式居中英雄区（问候 + 输入卡 + 建议 chips + 极光光晕） -->
      <div
        v-if="!header"
        class="hero"
        @pointermove="on_hero_move"
        @pointerleave="xhair_on = false"
      >
        <span class="hero__glow" aria-hidden="true" />
        <!-- 图纸准星：指针在空白方格上移动时给出坐标读数（见 styles/motion.css） -->
        <div class="xhair" :class="{ 'is-on': xhair_on }" aria-hidden="true">
          <span class="xhair__v" />
          <span class="xhair__h" />
          <span class="xhair__readout">X {{ xhair_x }} · Y {{ xhair_y }}</span>
        </div>
        <h2 class="hero__title">嗨，{{ auth.profile?.username ?? '朋友' }}，今天要做点什么？</h2>
        <p class="hero__sub">用自然语言描述任务，或从下面选一个开始。</p>

        <div class="hero__composer">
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
            :submit_label="'创建任务'"
            @submit="handle_submit"
          />
        </div>

        <div class="titleblock" aria-hidden="true">
          <div><span>记录</span><b class="mono">{{ conversations.length }}</b></div>
          <div><span>视图</span><b class="mono">工作台</b></div>
          <div><span>通道</span><b class="mono" :class="{ on: agent_store.realtime_connected }">{{ agent_store.realtime_connected ? '在线' : '离线' }}</b></div>
          <div><span>日期</span><b class="mono">{{ today }}</b></div>
        </div>

        <ul class="hero__chips">
          <li v-for="c in starter_chips" :key="c.text">
            <button type="button" @click="composer_text = c.text">
              <span class="hero__chip-icon" aria-hidden="true">{{ c.icon }}</span>
              <span>{{ c.text }}</span>
            </button>
          </li>
        </ul>
      </div>

      <template v-else>
        <ConversationPanel
          :header="header"
          :messages="messages"
          :steps="steps"
          :live_step_order="live.order"
          :live_progress="live.progress"
        />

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
          :stopping="stopping"
          @submit="handle_submit"
          @stop="handle_stop"
        />
      </template>
    </div>

    <TaskTrackerPanel
      :trackers="trackers"
      :agent_name="header?.agent_name ?? ''"
      :skills="bound_skills"
      :memory="memory_quadrants"
      :loading="agent_store.loading"
    />
  </div>
</template>

<style scoped>
.workbench {
  height: 100%;
  display: flex;
  overflow: hidden;
  background: var(--bg);
}

.workbench__center-col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.workbench__error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  margin: var(--sp-2) var(--sp-4) 0;
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-sm);
  background: var(--st-error-tint);
  color: var(--st-error);
  font-size: var(--fs-xs);
}

/* ======================= 空态英雄区（图纸上的空白页） ======================= */
.hero {
  position: relative;
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--sp-3);
  padding: var(--sp-6) var(--sp-8) var(--sp-12);
  overflow: auto;
  /* 中间区铺图纸方格，与页面骨架同一语言（疏密配方在 theme.css） */
  background-image: var(--grid-bg);
  background-size: var(--grid-size);
}

/* 原来的弥散光晕换成一条中心定位十字：制图里定位靠十字，不靠光 */
.hero__glow {
  position: absolute;
  top: 34%;
  left: 50%;
  width: 1px;
  height: 40px;
  transform: translate(-50%, -50%);
  pointer-events: none;
  background: var(--ink-line);
  opacity: 0.5;
}
.hero__glow::before {
  content: '';
  position: absolute;
  top: 19px;
  left: -10px;
  width: 21px;
  height: 1px;
  background: var(--ink-line);
}

.hero__title {
  position: relative;
  margin: 0;
  font-family: var(--font-latin);
  font-size: var(--fs-2xl);
  font-weight: var(--fw-semibold);
  letter-spacing: -0.015em;
  line-height: 1.25;
  text-align: center;
  color: var(--text);
}

.hero__sub {
  position: relative;
  margin: calc(var(--sp-1) * -1) 0 var(--sp-2);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  color: var(--text-3);
}

.hero__composer {
  position: relative;
  width: min(720px, 100%);
}
.hero__composer :deep(.composer) {
  border-top: none;
  padding: 0;
}
.hero__composer :deep(.composer__box) {
  border-radius: var(--radius-md);
  box-shadow: var(--shadow-sm);
}

/* 建议 chip：方形细线，带序号 */
.hero__chips {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: var(--sp-1);
  margin: var(--sp-1) 0 0;
  padding: 0;
  list-style: none;
  max-width: 780px;
  counter-reset: chip;
}
.hero__chips li {
  counter-increment: chip;
}
.hero__chips button {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-1) var(--sp-3);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text-2);
  background: var(--surface);
  border: 1px solid var(--border);
  transition:
    border-color var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out),
    transform 160ms var(--ease-spring);
}
.hero__chips button::before {
  content: counter(chip, decimal-leading-zero);
  font-family: var(--font-mono);
  font-size: var(--fs-nano);
  color: var(--text-4);
  transition: color var(--dur-mid) var(--ease-out);
}
.hero__chip-icon {
  font-size: var(--fs-xs);
  line-height: 1;
  color: var(--text-3);
  transition: color var(--dur-mid) var(--ease-out);
}
.hero__chips button:hover {
  color: var(--text);
  border-color: var(--accent);
  background: var(--accent-tint);
}
.hero__chips button:hover::before,
.hero__chips button:hover .hero__chip-icon {
  color: var(--accent);
}
.hero__chips button:active {
  transform: translateY(1px) scale(0.99);
}

/* 标题栏：图纸右下角的信息块 */
.titleblock {
  position: absolute;
  right: var(--sp-5);
  /* 图框本来就是贴着右下角长的：让到 8px，既贴角又给 chips 留出 4px 净空 */
  bottom: var(--sp-2);
  display: grid;
  grid-template-columns: 1fr 1fr;
  border: 1px solid var(--ink-line);
  background: var(--surface);
  font-size: var(--fs-xs);
}
.titleblock div {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-2);
  padding: var(--sp-1) var(--sp-2);
  border-right: 1px solid var(--border);
  border-bottom: 1px solid var(--border);
}
.titleblock div:nth-child(2n) {
  border-right: 0;
}
.titleblock div:nth-child(n + 3) {
  border-bottom: 0;
}
.titleblock span {
  font-family: var(--font-cond);
  /* 图框的字也是给人读的中文，不再是 9px 的图纸密写 */
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.titleblock b {
  font-weight: var(--fw-medium);
  font-size: var(--fs-xs);
  color: var(--text);
  letter-spacing: 0.02em;
}
.titleblock b.on {
  color: var(--st-running);
}
</style>
