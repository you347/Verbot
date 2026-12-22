<script setup lang="ts">
/**
 * 本文件用途：工作台/任务详情的中栏会话流 —— L1 对话 + L2 过程 + L3 工具卡。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（TaskDetail：status/steps/result_summary/error_message）
 *   - contracts/ws/events.md 5.3（conversation_message）/ 5.2（task_progress）
 * 参考实现：chatgpt_ui/src/components/Message.jsx（消息形体权威）
 *   - 用户消息：右对齐 24px 圆角气泡（--surface-3），16/24，padding 10 16，宽 ≤80%；
 *   - Agent 消息：左对齐 **无气泡**，16/28，段落间距 16，行内 **xx** 加粗；
 *   - 消息操作行：28×28 / 圆角 6 / 只有「复制」（不做没有后端的点赞）；
 *   - 思考中：三个 6px 圆点，延迟 0 / 0.12 / 0.24s。
 * 数据来源：全部由父级传入（真实接口 + WS 增量），本组件不取数、不造数。
 * P4.5 变更：消息流按**会话**合并（跨 task），每个 task 边界渲染任务卡片；
 *            思考链/工具卡只属于当前任务（header），历史轮次只保留消息本体。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { format_time_hm } from '@/utils/format'
import { useStreamFollow } from '@/composables/useStreamFollow'
import TaskCard from './TaskCard.vue'
import { buildTurnIndex } from '@/stores/sessionCards'
import { steered_badge_text } from '@/stores/messageQueue'
import { useTaskStore, type ToolPermissionRequest } from '@/stores/task'
import { useEventTraceStore } from '@/stores/eventTrace'
import ToolCallCard from './ToolCallCard.vue'
import InlineToolApproval from './InlineToolApproval.vue'
import InlinePlanCard from './InlinePlanCard.vue'
import TaskFailureNoticeHost from './TaskFailureNoticeHost.vue'
import MessageMetaHost from './MessageMetaHost.vue'
import MessageContentHost from './MessageContentHost.vue'
import type { ArtifactFile, DiffLine } from '@/react/chat/types'
import type { TerminalOpenPayload } from '@/react/chat/MessageContent'
import {
  invalidate_task_change_overview,
  load_task_change_artifacts,
  load_task_change_overview,
  type TaskChangeOverview
} from '@/react/chat/changeMapping'
import ChatTurnRailHost from './ChatTurnRailHost.vue'
import type { ChatTurnItem } from '@/react/zones/ChatTurnRail'
import ExecutionTree from './ExecutionTree.vue'
import { buildThinkingChain } from './thinkingChainMapper'
import { verification_index_from_events } from './verification'
import { build_task_presentation } from './taskPresentation'
import TaskCompletionSummary from './TaskCompletionSummary.vue'
import type { OutputItem } from '@/api/resource'
import type {
  WorkbenchMessage,
  WorkbenchMessageMetadata,
  WorkbenchStep,
  WorkbenchTaskCard,
  WorkbenchTaskHeader
} from './types'

const props = withDefaults(
  defineProps<{
    /** 任务头（null 表示当前无选中任务） */
    header?: WorkbenchTaskHeader | null
    /** 当前会话标识（P4.5；用于跨 task 消息流的「新到」基准重置） */
    session_id?: string | null
    /** 会话内消息（跨 task，升序；来自 GET /sessions/{id}/messages + WS 增量） */
    messages?: WorkbenchMessage[]
    /** 会话内任务卡片（升序；在每个 task 边界渲染，标出轮次） */
    tasks?: WorkbenchTaskCard[]
    /** 当前任务执行步骤（TaskDetail.steps，含 input_params / output_result） */
    steps?: WorkbenchStep[]
    /** 实时进度所在步骤序号（WS task_progress.step_order） */
    live_step_order?: number | null
    /** 实时进度 0-100 */
    live_progress?: number | null
    loading?: boolean
    error?: string
    /** 停止/重试下沉到当前轮任务卡（页头不再持有）；仅 is_current 卡渲染 */
    can_stop?: boolean
    can_retry?: boolean
    can_pause?: boolean
    can_resume?: boolean
    stop_phase?: 'idle' | 'requested' | 'stopped' | 'failed'
    stop_error?: string
    /** 当前任务的产出（GET /outputs 按 task_id 过滤；真实记录） */
    outputs?: OutputItem[]
    /** 产出列表加载失败原因（不把失败伪装成无产出） */
    outputs_error?: string
  }>(),
  {
    header: null,
    session_id: null,
    messages: () => [],
    tasks: () => [],
    steps: () => [],
    live_step_order: null,
    live_progress: null,
    loading: false,
    error: '',
    can_stop: false,
    can_retry: false,
    can_pause: false,
    can_resume: false,
    stop_phase: 'idle',
    stop_error: '',
    outputs: () => [],
    outputs_error: ''
  }
)

/** SE-5：停止/重试转发给父级（真实回执在父级） */
const emit = defineEmits<{
  stop: []
  retry: []
  pause: []
  resume: []
  /** 文本中的链接：网页/文件路径，由父级决定在右栏打开 */
  'open-link': [href: string]
  /** 正文行内文件 chip / 产物条目 → 右侧面板定位打开 */
  'open-file': [path: string, line?: number]
  /** Diff 块 → 右侧面板 Diff 标签 */
  'open-diff': [path: string, language: string, lines: DiffLine[]]
  /** 终端块 → 右侧面板终端标签 */
  'open-terminal': [payload: TerminalOpenPayload]
  /** P1-A/P1-B：打开产出 / 文件 / 变更 / 目录 / 继续优化 */
  'open-output': [output: OutputItem]
  'open-files': []
  'open-changes': []
  'open-directory': [path: string]
  'continue-optimize': []
}>()

function on_open_file(path: string, line?: number): void {
  emit('open-file', path, line)
}

function on_open_diff(path: string, language: string, lines: DiffLine[]): void {
  emit('open-diff', path, language, lines)
}

function on_open_directory(path: string): void {
  emit('open-directory', path)
}

function on_open_terminal(payload: TerminalOpenPayload): void {
  emit('open-terminal', payload)
}

function message_metadata(m: WorkbenchMessage): Record<string, unknown> | undefined {
  return m.metadata as unknown as Record<string, unknown> | undefined
}

/**
 * 助手消息的产物汇总：后端 `metadata` 不携带文件变更字段，
 * 这里对已完成的助手消息按 task_id 调 GET /tasks/{id}/changes（+ 最新 checkpoint 详情）
 * 映射出 files[] → ArtifactFile[]，传给 MessageContentHost 渲染折叠栏。
 */
const task_artifacts = ref<Record<number, ArtifactFile[]>>({})
const loaded_change_tasks = new Set<number>()
const loading_change_tasks = new Set<number>()

function sync_task_artifacts(): void {
  for (const m of props.messages) {
    if (m.role !== 'assistant' || m.status === 'streaming') continue
    const task_id = m.task_id
    if (task_id == null || task_id <= 0) continue
    if (loaded_change_tasks.has(task_id) || loading_change_tasks.has(task_id)) continue
    loading_change_tasks.add(task_id)
    void load_task_change_artifacts(task_id)
      .then((files) => {
        task_artifacts.value = { ...task_artifacts.value, [task_id]: files }
        loaded_change_tasks.add(task_id)
      })
      .catch(() => {
        /* 变更证据不可用时不阻塞正文；下次消息更新可重试 */
      })
      .finally(() => {
        loading_change_tasks.delete(task_id)
      })
  }
}

watch(() => props.messages, sync_task_artifacts, { immediate: true })

function message_changes(m: WorkbenchMessage): ArtifactFile[] | undefined {
  const task_id = m.task_id
  if (task_id == null || task_id <= 0) return undefined
  return task_artifacts.value[task_id]
}

function header_changes(): ArtifactFile[] | undefined {
  const task_id = props.header?.id
  if (task_id == null || task_id <= 0) return undefined
  return task_artifacts.value[task_id]
}

/**
 * R-11：写后校验证据（只读既有 canonical verification_result 事件，不新增 WS/契约）。
 * Dashboard（WB-5）已按当前任务加载事件；这里只按 step_order 关联到工具卡，
 * 事件未加载/接口降级时 map 为空 → 工具卡整块不渲染（不影响既有时间线）。
 */
const event_trace = useEventTraceStore()
const verification_by_step = computed(() => {
  const index = verification_index_from_events(
    event_trace.state_of(props.header?.id ?? null).events
  )
  // 事件未加载/降级时，用 TaskStep.verification（additive 详情字段）兜底；事件优先
  for (const step of props.steps) {
    if (!index.has(step.step_order) && step.verification) {
      index.set(step.step_order, step.verification)
    }
  }
  return index
})

/**
 * 落笔只给"真正新到的那一条"。
 * 打开一个历史任务时整屏消息是同时挂载的 —— 那时全部播放会变成噪音；
 * 而 WS 增量到达时，只有最后一条是"刚画上去的"。
 */
const mounted_last_id = ref<number | string | null>(null)

/** 会话流智能跟随（40px 阈值：贴底才跟，上滑冻结，回底恢复） */
const stream_ref = ref<HTMLElement | null>(null)
const { show_jump, jump_to_latest } = useStreamFollow(stream_ref)

onMounted(() => {
  mounted_last_id.value = props.messages.at(-1)?.id ?? null
})

// 切换会话/任务时重置基准，否则历史消息会被误判为"新到"
watch(
  () => [props.session_id, props.header?.id],
  () => {
    mounted_last_id.value = props.messages.at(-1)?.id ?? null
  }
)

// 首屏历史是整屏挂载的：加载结束后重设基准，避免最后一条播放落笔动画
watch(
  () => props.loading,
  (loading) => {
    if (!loading) mounted_last_id.value = props.messages.at(-1)?.id ?? null
  }
)

/** 最后一条是否为新到（决定是否播放落笔） */
const last_is_new = computed(() => {
  const last = props.messages.at(-1)
  return !!last && last.id !== mounted_last_id.value
})

/**
 * 执行步骤 → 思考链视图（真实 TaskDetail.steps，含分层/类型/标签；P2.7）。
 * 任务还在跑且步骤未带 duration_ms 时，用任务起止时间兜底（这是真实经过的时间）；
 * 但任务已暂停/结束（waiting_input/error/cancelled/done）时不再兜底 ——
 * 否则一条 20:45 停下、21:18 才打开的任务会显示「用时 1867s」，那不是执行时间。
 */
const RUNNING_FOR_ELAPSED = ['created', 'planning', 'executing', 'retrying']
/** 思考链只展示无工具的执行步骤（模型意图/思考文本）；工具步骤走独立可折叠卡。 */
const reasoning_steps = computed(() =>
  props.steps.filter((s) => !s.tool_used && String(s.step_type ?? '') === 'subaction')
)
const thinking = computed(() => {
  const view = buildThinkingChain(reasoning_steps.value)
  if (view.duration > 0) return view
  const status = String(props.header?.status ?? '')
  if (!RUNNING_FOR_ELAPSED.includes(status)) return view
  const started = props.header?.started_at
  if (!started) return view
  const start_ms = new Date(started).getTime()
  const end_ms = props.header?.completed_at
    ? new Date(props.header.completed_at).getTime()
    : Date.now()
  const seconds = Math.max(0, Math.round((end_ms - start_ms) / 1000))
  return seconds > 0 ? { ...view, duration: seconds } : view
})

/** 终态任务：思考过程一定已结束（兜底，避免后端漏更新某步状态导致 spinner 一直转） */
const TERMINAL_STATUSES = ['done', 'error', 'cancelled', 'failed']

/**
 * 本轮（当前任务）第一条 assistant 消息的下标。
 * 消息流是**跨 task 合并**的，必须限定 `task_id === header.id`：
 * 否则思考链会错插到上一轮的回答上方（上一轮的步骤已不在本次 steps 里）。
 */
const first_assistant_index = computed(() =>
  props.messages.findIndex(
    (m) => m.role === 'assistant' && m.task_id === props.header?.id
  )
)

/**
 * 是否仍在思考。
 * 三个信号按可靠性排序：本轮已有助手回复 → 必然结束；任务终态 → 必然结束；否则看步骤。
 */
const is_thinking = computed(() => {
  if (first_assistant_index.value >= 0) return false
  if (TERMINAL_STATUSES.includes(String(props.header?.status ?? ''))) return false
  return thinking.value.is_thinking
})

/**
 * 是否有可展示的执行树：有真实步骤即有一棵（每个步骤必落进某个 L2 组，不丢步）。
 * 过程与工具卡统一由 ExecutionTree 渲染（L1 总览 → L2 阶段组 → L3/L4）。
 */
const has_tree = computed(() => props.steps.length > 0)

/** L3 工具卡：每次带工具名的真实步骤一张卡 */
const tool_steps = computed(() =>
  props.steps.filter((s) => !!s.tool_used && s.tool_used !== 'none')
)

/**
 * V2-A1：审批请求 → 工具卡徽标（只读接线，不驱动弹窗）。
 *
 * 匹配优先级：`tool_call_id`（步骤若带出该字段）> `step_order`。
 * 映射不到任何步骤时返回 null —— 徽标缺省，不影响 ToolPermissionDialog 的队列/回执。
 */
const task_store = useTaskStore()

const approval_by_step_id = computed(() => {
  const result = new Map<number, ToolPermissionRequest>()
  const task_id = props.header?.id
  if (task_id == null) return result
  const requests = [...task_store.pendingPermissions, ...task_store.expiredPermissions].filter(
    (item) => item.task_id === task_id
  )
  if (!requests.length) return result
  for (const step of props.steps) {
    // TaskStep 契约暂未带 tool_call_id；后端/后续步骤带出时优先按它精确匹配。
    const call_id = (step as WorkbenchStep & { tool_call_id?: string | null }).tool_call_id
    const hit = requests.find((request) => {
      if (request.tool_call_id && call_id && request.tool_call_id === call_id) return true
      return request.step_order != null && request.step_order === step.step_order
    })
    if (hit) result.set(step.id, hit)
  }
  return result
})

/** 工具卡渲染项：步骤 + 对应审批（可能为 null） */
const tool_cards = computed(() =>
  tool_steps.value.map((step) => ({
    step,
    approval: approval_by_step_id.value.get(step.id) ?? null
  }))
)

/**
 * Wave 1 Lane C：中栏内联审批卡。
 *
 * 只挑「当前任务」的活动审批（task_id === header.id）交给 InlineToolApproval 就地渲染；
 * 组件内部直接回执 store，本组件保持只读（不写审批状态、不影响全局弹窗队列）。
 * 其他任务的待审批只计数，用于卡片底部「见『需要我』」提示。
 */
const inline_approvals = computed<ToolPermissionRequest[]>(() => {
  const task_id = props.header?.id
  if (task_id == null) return []
  return task_store.pendingPermissions.filter((item) => item.task_id === task_id)
})

/** 其他任务仍在等待的审批条数（不在中栏操作，仅提示去处） */
const other_task_approvals = computed(() => {
  const task_id = props.header?.id
  return task_store.pendingPermissions.filter((item) => item.task_id !== task_id).length
})

/**
 * L1 收尾结论：任务完成且没有 assistant 消息时，用 result_summary 作为 Agent 结论。
 * 有 assistant 消息则以消息为准，不重复展示。
 */
const conclusion_visible = computed(() => {
  const h = props.header
  if (!h) return false
  if (!h.result_summary) return false
  if (!['done', 'completed'].includes(String(h.status))) return false
  return first_assistant_index.value < 0
})

/* ------------------------------ P1-A 完成摘要 ------------------------------ */

/** 当前任务终态才展示摘要；进行中 / waiting_input 不展示 */
const COMPLETION_TERMINAL = new Set(['done', 'completed', 'error', 'failed', 'cancelled', 'canceled'])
const completion_task_id = computed<number | null>(() => {
  const h = props.header
  if (!h) return null
  return COMPLETION_TERMINAL.has(String(h.status ?? '').toLowerCase()) ? h.id : null
})

const change_overview = ref<TaskChangeOverview | null>(null)
const change_overview_loading = ref(false)
const change_overview_error = ref('')
let change_overview_seq = 0

/** 会写文件的工具（与 executionTree / fileChangeReview 同口径）：存在写步骤才需要等待变更快照落库 */
const WRITE_TOOL_NAMES = new Set(['file_write', 'file_edit', 'apply_patch', 'office_docx_write', 'office_xlsx_write'])
const has_write_steps = computed(() =>
  (props.steps ?? []).some(
    (s) => WRITE_TOOL_NAMES.has(String(s.tool_used ?? '')) && !['error', 'failed', 'cancelled'].includes(String(s.status ?? ''))
  )
)

const delay = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))

async function load_completion_changes(task_id: number, expect_changes = false): Promise<void> {
  const seq = ++change_overview_seq
  change_overview.value = null
  change_overview_error.value = ''
  change_overview_loading.value = true
  try {
    let data: TaskChangeOverview | null = null
    // 终态瞬间（刚 done）后端步骤/快照可能尚未完成落库，首次会读到 no_write_steps；
    // 只要本任务已有写工具步骤，短暂重试并失效缓存，避免把「暂无证据」当成「无变更」。
    const max_attempts = expect_changes ? 4 : 1
    for (let attempt = 0; attempt < max_attempts; attempt += 1) {
      if (seq !== change_overview_seq) return
      if (attempt > 0) {
        invalidate_task_change_overview(task_id)
        await delay(600 * attempt)
        if (seq !== change_overview_seq) return
      }
      data = await load_task_change_overview(task_id)
      if (seq !== change_overview_seq) return
      const no_evidence = data.files_evidence === 'none' && data.total === 0
      if (!no_evidence || !expect_changes) break
    }
    if (seq !== change_overview_seq) return
    change_overview.value = data
  } catch (error) {
    if (seq !== change_overview_seq) return
    change_overview_error.value = error instanceof Error ? error.message : '变更证据读取失败'
  } finally {
    if (seq === change_overview_seq) change_overview_loading.value = false
  }
}

watch(
  [completion_task_id, has_write_steps],
  ([task_id, has_write]) => {
    if (task_id == null) {
      change_overview_seq += 1
      change_overview.value = null
      change_overview_error.value = ''
      change_overview_loading.value = false
      return
    }
    // 已有快照证据时不重复拉取；仅首次 / 写步骤刚补齐且仍无证据时重新读取
    if (change_overview.value && change_overview.value.files_evidence !== 'none') return
    void load_completion_changes(task_id, Boolean(has_write))
  },
  { immediate: true }
)

const current_task_card = computed(
  () => props.tasks.find((t) => t.id === props.header?.id) ?? null
)

/**
 * P3 任务展示模型：统一收拢状态/活动/步骤/产出/变更/验证/完成摘要投影。
 * 纯派生，不改写后端状态（presentation.status 永远是 TaskDetail 原值）。
 */
const presentation = computed(() =>
  build_task_presentation({
    task: props.header,
    task_card: current_task_card.value,
    steps: props.steps,
    verification_by_step: verification_by_step.value,
    outputs: props.outputs,
    outputs_error: props.outputs_error,
    changes: change_overview.value,
    changes_loading: change_overview_loading.value,
    changes_error: change_overview_error.value,
    live_step_order: props.live_step_order,
    live_progress: props.live_progress
  })
)

/** 阶段标签（真实任务状态驱动，不编造） */
const phase_label = computed(() => presentation.value?.activity.phase_label ?? '')

/** 有失败步骤：失败必须在会话流里露出来（不折进思考链） */
const failed_step = computed(() => presentation.value?.activity.failed_step ?? null)

/** 任务级错误：错误根因外露（硬禁止第 3 条） */
const task_error = computed(() => presentation.value?.activity.error_text ?? '')

const completion_summary = computed(() => presentation.value?.completion ?? null)

/** 「查看执行过程」：滚回本任务执行树并短暂高亮（不造流程、不改数据） */
function scroll_to_process(): void {
  const root = stream_ref.value
  if (!root) return
  const target = root.querySelector<HTMLElement>('.process')
  if (!target) return
  target.scrollIntoView({ behavior: 'smooth', block: 'start' })
  target.classList.add('se-anchor-flash')
  window.setTimeout(() => target.classList.remove('se-anchor-flash'), 1300)
}

/**
 * 复制消息（真实剪贴板）。
 * 成功不再弹 toast —— 按钮自己在「复制 ↔ 已复制」之间换图标和文案。
 */
const copied_key = ref('')
let copied_timer: ReturnType<typeof setTimeout> | null = null

function message_key(m: WorkbenchMessage, idx: number): string {
  return `${m.id}-${idx}`
}

/**
 * 写剪贴板：优先 async Clipboard API；在无权限 / 非安全上下文（内嵌窗口、
 * 浏览器策略收紧）时退回 execCommand，避免「点了没反应」。
 */
async function write_clipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    // 继续尝试旧接口
  }
  try {
    const area = document.createElement('textarea')
    area.value = text
    area.setAttribute('readonly', '')
    area.style.position = 'fixed'
    area.style.top = '-1000px'
    area.style.opacity = '0'
    document.body.appendChild(area)
    area.select()
    const ok = document.execCommand('copy')
    area.remove()
    return ok
  } catch {
    return false
  }
}

async function copy_message(content: string, key: string): Promise<void> {
  const ok = await write_clipboard(content)
  if (!ok) {
    ElMessage.error('复制失败，请手动选择文本')
    return
  }
  copied_key.value = key
  if (copied_timer) clearTimeout(copied_timer)
  copied_timer = setTimeout(() => {
    copied_key.value = ''
    copied_timer = null
  }, 1600)
}

/** 右侧轮次 rail：只按用户消息打点（第 N 轮），用于回看与跳转 */
const user_turns = computed<ChatTurnItem[]>(() => {
  const out: ChatTurnItem[] = []
  let index = 0
  for (const m of props.messages) {
    if (m.role !== 'user' || m.id <= 0) continue
    index += 1
    out.push({
      id: m.id,
      index,
      excerpt: m.content.replace(/\s+/g, ' ').trim().slice(0, 120) || '（空消息）',
      time: format_time_hm(m.created_at)
    })
  }
  return out
})
const active_turn_id = computed(() => user_turns.value.at(-1)?.id ?? null)

/** 点击 rail 刻度：把对应 user 消息滚到视口顶部 */
function jump_to_message(message_id: number): void {
  const target = stream_ref.value?.querySelector<HTMLElement>(
    `[data-message-id="${message_id}"]`
  )
  target?.scrollIntoView({ block: 'start', behavior: 'smooth' })
}

/** task_id → 任务卡片（真实 TaskListItem；不在本次拉取范围内时缺失） */
const task_map = computed(() => {
  const map = new Map<number, WorkbenchTaskCard>()
  for (const t of props.tasks) map.set(t.id, t)
  return map
})

/**
 * 是否某一轮任务的起点（跨 task 合并后，每个 task 边界都插一张任务卡片）。
 * 第一条消息也视为起点 —— 会话首轮同样需要卡片说明它是哪一轮。
 */
function is_round_start(index: number): boolean {
  const cur = props.messages[index]
  if (!cur || cur.task_id == null) return false
  if (index === 0) return true
  return props.messages[index - 1]?.task_id !== cur.task_id
}

/** 边界卡片：任务真实字段（缺失时降级为 #id，不造标题） */
function round_card(task_id: number | null): WorkbenchTaskCard | null {
  if (task_id == null) return null
  return task_map.value.get(task_id) ?? null
}

/** 是否当前轮（当前任务的最新一次执行） */
function is_current_round(task_id: number | null): boolean {
  return task_id != null && task_id === props.header?.id
}

/** D58 buildTurnIndex：轮次标题唯一口径（TaskCard 禁展示用户原始首句） */
const turn_index = computed(() => buildTurnIndex(props.messages))

/** task → 轮号（按会话任务升序；未知任务返回 undefined）——Map 预计算，避免每条消息 findIndex */
const task_round_map = computed(() => {
  const map = new Map<number, number>()
  props.tasks.forEach((t, index) => map.set(t.id, index + 1))
  return map
})

function round_of(task_id: number | null): number | undefined {
  return task_id != null ? task_round_map.value.get(task_id) : undefined
}

/** 轮次标题：按「消息流里第几条 user 消息」对齐 buildTurnIndex 的下标 */
function turn_title_at(idx: number): string {
  let round = 0
  for (let i = 0; i <= idx; i++) {
    if (props.messages[i]?.role === 'user') round++
  }
  return round > 0 ? (turn_index.value[round - 1]?.title ?? '') : ''
}

/** SE-6F 扩展点触发条件：该轮消息带 metadata.clarify 时把 clarify 传给 TaskCard 插槽（取最新一条） */
const clarify_by_task = computed(() => {
  const map = new Map<number, Record<string, unknown>>()
  for (const m of props.messages) {
    const meta = m.metadata as Record<string, unknown> | undefined
    if (m.task_id != null && meta?.clarify != null) {
      map.set(m.task_id, meta.clarify as Record<string, unknown>)
    }
  }
  return map
})

function clarify_of(task_id: number | null): Record<string, unknown> | null {
  return task_id != null ? (clarify_by_task.value.get(task_id) ?? null) : null
}

/** SE-7B：插话步骤徽标文案（模板不做 TS 断言，收敛到这里；兼容 snake_case 历史回放） */
function steered_text(meta: WorkbenchMessageMetadata | undefined): string {
  return steered_badge_text(
    meta as { atStep?: number | null; at_step?: number | null } | undefined
  )
}

/** 消息角色 → 展示形态（system 弱化，tool 走工具卡） */
function role_kind(role: string): 'user' | 'agent' | 'system' | 'tool' {
  if (role === 'user') return 'user'
  if (role === 'system') return 'system'
  if (role === 'tool') return 'tool'
  return 'agent'
}

/** 内容到达后保持贴底（由 useStreamFollow 的 ResizeObserver 负责，此处只做首帧对齐） */
function scroll_to_bottom_initial(): void {
  void nextTick(() => jump_to_latest())
}
onMounted(scroll_to_bottom_initial)

onBeforeUnmount(() => {
  if (copied_timer) clearTimeout(copied_timer)
})

/** SE-5：把滚动容器暴露给 Dashboard 的 useTurnNav（不在本组件内另建导航实现） */
defineExpose({ scroll_el: () => stream_ref.value })
</script>

<template>
  <section class="conv">
    <!-- 加载 / 失败 可见状态 -->
    <!-- 错误优先：请求已失败时不能再显示“加载中”，否则两个状态互相矛盾 -->
    <div v-if="error" class="conv__state is-error">加载失败：{{ error }}</div>
    <div v-else-if="loading" class="conv__state">加载任务详情中…</div>

    <div ref="stream_ref" class="stream">
      <div class="stream__inner">
        <div v-if="!header && !loading" class="conv__empty">暂无选中会话。可在左栏选择，或点击「新建会话」。</div>

        <template v-for="(m, idx) in messages" :key="`${m.id}-${idx}`">
          <!-- SE-5 任务边界卡：折叠单行 / 展开步骤 / superseded 灰显保留（TaskCard 只读自己的 card） -->
          <TaskCard
            v-if="is_round_start(idx)"
            :task="round_card(m.task_id)"
            :task_id="m.task_id ?? -1"
            :round="round_of(m.task_id) ?? 0"
            :turn_title="turn_title_at(idx)"
            :clarify="clarify_of(m.task_id)"
            :is_current="is_current_round(m.task_id)"
            :can_stop="can_stop"
            :can_retry="can_retry"
            :can_pause="can_pause"
            :can_resume="can_resume"
            :stop_phase="stop_phase"
            :stop_error="stop_error"
            @stop="emit('stop')"
            @retry="emit('retry')"
            @pause="emit('pause')"
            @resume="emit('resume')"
          >
            <template v-if="$slots['task-clarify']" #clarify="slot">
              <slot name="task-clarify" v-bind="slot" />
            </template>
          </TaskCard>

          <!-- 过程 + 工具卡：插在**第一条助手消息上方**（先过程、后回答） -->
          <div v-if="idx === first_assistant_index" class="process">
            <ExecutionTree
              v-if="has_tree"
              :steps="steps"
              :cards="tool_cards"
              :verifications="verification_by_step"
              :is_thinking="is_thinking"
              :phase_label="phase_label"
              :duration="thinking.duration"
              :live_step_order="live_step_order"
              :live_progress="live_progress"
              :total_steps="steps.length"
            />
            <!-- 尚无任何步骤时的进行中指示（有树后由 L1/L2 呼吸点承担） -->
            <div v-if="is_thinking && !has_tree" class="thinking" aria-label="Agent 正在思考">
              <span class="thinking__dot" />
              <span class="thinking__dot" />
              <span class="thinking__dot" />
              <span class="thinking__label">正在思考</span>
            </div>
          </div>

          <!-- 用户消息：右对齐 24px 圆角气泡 -->
          <div
            v-if="role_kind(m.role) === 'user'"
            class="msg msg--user se-anchor"
            :class="{ 'is-new': last_is_new && idx === messages.length - 1 }"
            :data-message-id="m.id > 0 ? String(m.id) : undefined"
            :data-round="round_of(m.task_id)"
          >
            <div class="bubble">{{ m.content }}</div>
            <!-- SE-7B/7F：插话在步骤边界生效后由后端 metadata 驱动（前端只渲染） -->
            <span
              v-if="m.metadata?.steered"
              class="se-steered-badge"
              data-se-steered-badge
            >{{ steered_text(m.metadata) }}</span>
            <MessageMetaHost
              role="user"
              align="right"
              :time="format_time_hm(m.created_at)"
              :copied="copied_key === message_key(m, idx)"
              @copy="copy_message(m.content, message_key(m, idx))"
            />
          </div>

          <!-- 系统提示：弱化（13px + 次级色），不当正文 -->
          <div
            v-else-if="role_kind(m.role) === 'system'"
            class="msg msg--system se-anchor"
            :data-message-id="m.id > 0 ? String(m.id) : undefined"
            :data-round="round_of(m.task_id)"
          >{{ m.content }}</div>

          <!-- 工具消息：一张真实工具卡 -->
          <div
            v-else-if="role_kind(m.role) === 'tool'"
            class="msg msg--tool se-anchor"
            :data-message-id="m.id > 0 ? String(m.id) : undefined"
            :data-round="round_of(m.task_id)"
          >
            <ToolCallCard
              :tool="String(m.metadata?.tool_name || 'tool')"
              :description="m.content"
              status="done"
              :duration_ms="m.metadata?.latency_ms ?? null"
            />
          </div>

          <!-- Agent 消息：无气泡，16/28，段落间距 16 -->
          <div
            v-else
            class="msg msg--agent se-anchor"
            :class="{ 'is-new': last_is_new && idx === messages.length - 1 }"
            :data-message-id="m.id > 0 ? String(m.id) : undefined"
            :data-round="round_of(m.task_id)"
          >
            <div class="rich">
              <MessageContentHost
                :content="m.content"
                :metadata="message_metadata(m)"
                :streaming="m.status === 'streaming'"
                :changes-artifacts="message_changes(m)"
                @open-link="emit('open-link', $event)"
                @open-file="on_open_file"
                @open-diff="on_open_diff"
                @open-terminal="on_open_terminal"
              />
            </div>
            <MessageMetaHost
              role="agent"
              align="left"
              :copied="copied_key === message_key(m, idx)"
              @copy="copy_message(m.content, message_key(m, idx))"
            />
          </div>
        </template>

        <!-- 任务进行中（尚无助手消息）时，过程与工具卡落在流末尾 -->
        <div v-if="header && first_assistant_index === -1" class="process">
          <ExecutionTree
            v-if="has_tree"
            :steps="steps"
            :cards="tool_cards"
            :verifications="verification_by_step"
            :is_thinking="is_thinking"
            :phase_label="phase_label"
            :duration="thinking.duration"
            :live_step_order="live_step_order"
            :live_progress="live_progress"
            :total_steps="steps.length"
          />

          <!-- 思考中：尚无步骤时的三个 6px 圆点（有树后由 L1/L2 呼吸点承担） -->
          <div v-if="is_thinking && !has_tree" class="thinking" aria-label="Agent 正在思考">
            <span class="thinking__dot" />
            <span class="thinking__dot" />
            <span class="thinking__dot" />
          </div>

          <p v-if="!has_tree" class="conv__hint">
            {{ header.status === 'created' ? '任务已创建，等待开始执行。' : '尚无执行步骤。plan 模式下将推送计划审核事件，确认后在此展示。' }}
          </p>
        </div>

        <!-- L1 结论（TaskDetail.result_summary；没有 assistant 消息时作为 Agent 结论；终态摘要接替展示） -->
        <div v-if="conclusion_visible && !completion_summary" class="conclusion">
          <div class="conclusion__label">结论</div>
          <div class="rich">
            <MessageContentHost
              :content="String(header?.result_summary ?? '')"
              :changes-artifacts="header_changes()"
              @open-link="emit('open-link', $event)"
              @open-file="on_open_file"
              @open-diff="on_open_diff"
              @open-terminal="on_open_terminal"
            />
          </div>
        </div>

        <!-- 失败提示：友好摘要 + 折叠原始详情（beUI Alert + Collapsible） -->
        <TaskFailureNoticeHost
          v-if="task_error || failed_step"
          :error="task_error"
          :failed_step="failed_step"
          :result_summary="header?.result_summary"
        />

        <!-- P1-A 任务完成摘要：当前会话最后一个任务区域的终态结果卡（成功/失败/取消） -->
        <TaskCompletionSummary
          v-if="completion_summary"
          :summary="completion_summary"
          @open-output="emit('open-output', $event)"
          @open-files="emit('open-files')"
          @open-changes="emit('open-changes')"
          @open-diff="on_open_diff"
          @open-file="on_open_file"
          @open-directory="on_open_directory"
          @view-source="scroll_to_process"
          @continue-optimize="emit('continue-optimize')"
          @view-process="scroll_to_process"
        />

        <!-- Wave 2：当前任务的待确认计划（就地确认；无计划时整块不渲染，与内联审批相邻）
             计划是执行的前置门禁，因此排在工具审批之前 -->
        <InlinePlanCard v-if="header" :task_id="header.id" />

        <!-- Wave 1 Lane C：本任务待审批就地操作（非模态；无请求时整块不渲染） -->
        <InlineToolApproval
          v-if="header"
          :requests="inline_approvals"
          :task_id="header.id"
          :other_tasks_count="other_task_approvals"
        />
      </div>
    </div>

    <!-- 右侧竖向轮次 rail：按用户消息打点，悬停预览、点击回跳（宽屏才显示） -->
    <div v-if="user_turns.length > 1" class="conv__rail">
      <ChatTurnRailHost :items="user_turns" :active-id="active_turn_id" @select="jump_to_message" />
    </div>

    <!-- 离底超过 120px 才出现：新消息不再抢视线，但留一个回去的出口 -->
    <button
      v-if="show_jump"
      type="button"
      class="jump-latest"
      @click="jump_to_latest"
    >
      <span aria-hidden="true">↓</span>
      跳至最新
    </button>
  </section>
</template>

<style scoped>
/*
 * 会话区（clone 形体）：
 *   - 正文列 max 768 居中，消息间距 28；
 *   - 用户 = 右侧 24px 圆角气泡；Agent = 无气泡正文；system = 弱化小字。
 */
.conv {
  position: relative;
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.conv__state {
  padding: var(--sp-4) var(--sp-5);
  font-size: var(--fs-base);
  color: var(--text-3);
}
.conv__state.is-error {
  color: var(--st-error, #ff5a47);
}
.conv__empty {
  padding: var(--sp-10) var(--sp-4);
  text-align: center;
  font-size: var(--fs-base);
  color: var(--text-3);
}

/* 滚动壳只管滚，内容层负责排布 —— 智能跟随盯的是内容层的高度 */
.stream {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-gutter: stable;
  padding: var(--sp-6) var(--sp-5) var(--sp-3);
}

.stream__inner {
  display: flex;
  flex-direction: column;
  gap: 28px;
  max-width: var(--content-w, 820px);
  margin: 0 auto;
  width: 100%;
}

/* 轮次卡是「分隔物」：卡与其后的第一条消息更近，靠上留白更大 —— 轮次节奏一眼可读 */
.stream__inner > .se-task-card + * {
  margin-top: -6px;
}

/* ------------------------------ 消息 ------------------------------ */
.msg {
  min-width: 0;
}

/* 用户：右对齐，轻微色差 + 小圆角（不再使用夸张的大气泡） */
.msg--user {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
}
.bubble {
  max-width: min(80%, 640px);
  padding: 8px 14px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xl);
  /* 右下角收一档圆角做「气泡尾」：外层大圆角、贴近发送侧的小圆角 */
  border-bottom-right-radius: var(--radius-sm);
  background: var(--surface-2);
  font-size: 15px;
  line-height: 24px;
  color: var(--text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* Agent：无气泡，15 / 26（v3 对话正文），行长收在 44em 内 */
.msg--agent {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
}
.rich {
  width: 100%;
  font-size: 15px;
  line-height: 26px;
  color: var(--text);
  text-wrap: pretty;
}
/* 回答正文限制行长（≈44 个汉字），结论卡仍占满卡片 */
.msg--agent .rich {
  max-width: 44em;
}
.rich__block {
  margin: 0;
  white-space: pre-line;
  overflow-wrap: anywhere;
}
.rich__block + .rich__block {
  margin-top: var(--sp-4);
}
/* P4 字体设置：对话正文与代码块各自可调（v3 默认 15px） */
.bubble,
.rich {
  font-family: var(--vb-font-chat-family, var(--font-ui));
  font-size: var(--vb-font-chat-size, 15px);
}
.bubble code,
.rich code,
.msg pre {
  font-family: var(--vb-font-code-family, var(--font-mono));
  font-size: var(--vb-font-code-size, 13px);
}
.rich__bold {
  font-weight: 600;
}

/* 行内链接：与正文同字号，下划线提示可点；点击交给父级在右栏打开 */
.rich__link {
  color: var(--vb-cyan);
  text-decoration: underline;
  text-underline-offset: 2px;
  cursor: pointer;
  word-break: break-all;
}

.rich__link:hover {
  color: var(--vb-cyan-strong);
}

/* 系统提示：弱化 */
.msg--system {
  font-size: 13px;
  line-height: 20px;
  color: var(--text-3, #9b9b9b);
  text-align: center;
  white-space: pre-wrap;
}

.msg--tool {
  width: 100%;
}

/* 消息操作行：28×28 / 圆角 6 */
.acts {
  display: flex;
  align-items: center;
  gap: 2px;
  margin-top: -2px;
  padding-right: 4px;
}
.acts--left {
  margin-top: 2px;
  padding-right: 0;
  margin-left: -6px;
}
.acts__time {
  margin-right: 4px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.act {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.act:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.act:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}

/* ------------------------------ 过程 / 工具 ------------------------------ */
/* 过程块属于「上一条用户消息的延续」：与消息之间收紧 2px，但内部不挤；
   与正文同一行长（44em），执行树不会比回答更宽 */
.process {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
  max-width: 44em;
  margin-block: -2px;
}

/* 思考中：三个 6px 圆点 */
.thinking {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 2px 0;
}
.thinking__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-3, #9b9b9b);
  animation: thinking-bounce 1.2s ease-in-out infinite;
}
.thinking__dot:nth-child(2) {
  animation-delay: 0.12s;
}
.thinking__dot:nth-child(3) {
  animation-delay: 0.24s;
}
.thinking__label {
  color: var(--text-3, #9b9b9b);
  font-size: 12px;
  line-height: 18px;
}
@keyframes thinking-bounce {
  0%,
  80%,
  100% {
    transform: translateY(0);
    opacity: 0.45;
  }
  40% {
    transform: translateY(-4px);
    opacity: 1;
  }
}

.conv__hint {
  margin: 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}

/* ------------------------------ 结论 / 失败 ------------------------------ */
.conclusion {
  padding: var(--sp-3) var(--sp-4);
  border-radius: var(--radius-lg);
  background: var(--surface);
  border: 1px solid var(--border);
}
.conclusion__label {
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}

/* 任务边界卡片（P4.5）：一行说清「第几轮 · 任务标题 · 状态 · 开始时间」 */
.task-card {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  min-width: 0;
  padding: var(--sp-2) var(--sp-3);
  border-radius: var(--radius-lg);
  border: 1px solid var(--border);
  background: var(--surface-2);
  font-size: 12px;
  color: var(--text-3);
}
/* 当前轮：描边提亮，明确「正在聊的是这一轮」 */
.task-card.is-current {
  border-color: color-mix(in srgb, var(--vb-cyan) 42%, transparent);
  background: var(--vb-cyan-tint);
}
.task-card.is-unknown {
  border-style: dashed;
}
.task-card__round {
  flex: none;
  font-weight: 600;
  color: var(--text-2, #b4b4b4);
}
.task-card__title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 13px;
  color: var(--text, #ececec);
}
.task-card__status {
  flex: none;
  padding: 1px 8px;
  border-radius: var(--radius-pill, 999px);
  font-size: 11px;
  font-weight: 600;
}
.task-card__time {
  flex: none;
  font-variant-numeric: tabular-nums;
  color: var(--text-3, #9b9b9b);
}
.task-card__link {
  flex: none;
  white-space: nowrap;
  color: var(--vb-cyan);
  text-decoration: none;
}
.task-card__link:hover {
  text-decoration: underline;
}

/* 右侧竖向轮次 rail：只做导航，不参与滚动内容布局 */
.conv__rail {
  position: absolute;
  top: 20px;
  right: 2px;
  bottom: 64px;
  z-index: 6;
  width: 60px;
  pointer-events: none;
}
.conv__rail > * {
  height: 100%;
  pointer-events: auto;
}
/* 窄屏让位给正文：轮次导航收起（仍可用「跳至最新」） */
@media (max-width: 1180px) {
  .conv__rail {
    display: none;
  }
}

/* 跳至最新 */
.jump-latest {
  position: absolute;
  left: 50%;
  bottom: 12px;
  transform: translateX(-50%);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 var(--sp-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-pill);
  background: var(--surface-elevated);
  box-shadow: var(--shadow-md, 0 4px 12px rgba(0, 0, 0, 0.3));
  font-family: inherit;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: color 120ms ease, border-color 120ms ease, background 120ms ease;
}
.jump-latest:hover {
  color: var(--text, #ececec);
  border-color: var(--border-strong, rgba(255, 255, 255, 0.16));
  background: var(--surface-2, #2b2b2b);
}
.jump-latest:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 2px;
}

/* 新消息落笔：轻微上移 */
.is-new {
  animation: msg-in 200ms ease both;
}
@keyframes msg-in {
  from {
    opacity: 0;
    transform: translateY(4px);
  }
  to {
    opacity: 1;
    transform: none;
  }
}

/* 触屏：消息操作与「跳至最新」补到 44px 热区 */
@media (max-width: 767px), (pointer: coarse) {
  .acts {
    gap: 4px;
  }
  .act {
    width: 44px;
    height: 44px;
  }
  .jump-latest {
    height: 44px;
  }
}

@media (prefers-reduced-motion: reduce) {
  .is-new,
  .thinking__dot {
    animation: none;
  }
  .jump-latest {
    transition: none;
  }
}
</style>
