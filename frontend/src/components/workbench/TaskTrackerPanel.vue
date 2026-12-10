<script setup lang="ts">
/**
 * 本文件用途：右侧任务追踪面板（420px）—— L4 产物层六段证据面：
 *   概览（任务信息 / 步骤统计 / 预算 / 成本）、运行（事件 Trace）、变更（变更证据：snapshot / steps / none）、
 *   验证（写后校验）、产物（产出文件）、上下文（Agent / 模型 / 技能 / 工作区 / 模式 / 时间），操作区常驻底部。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml#TaskDetail（steps / token_budget / tokens_used / budget_exceeded /
 *     result_summary / error_message / plan_steps）
 *   - contracts/openapi/java-api.yaml#OutputItem（产出文件：file_name / file_type / file_size）
 * 真实性约束：
 *   - 所有计数、进度、预算均来自真实 TaskDetail / steps / outputs，不用定时器推进；
 *   - `budget_exceeded=true` 直接读字段（不猜 work_report 摘要），红条 + 固定文案；
 *   - 产出列表来自 `GET /api/v1/outputs` 按 task_id 过滤，空就是空（不造条目）；
 *   - 改计划入口只在 planning 态可用；接口未就绪时由弹窗提示「该功能尚未开放」，不伪造成功。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { format_datetime, format_time_hm } from '@/utils/format'
import { status_meta } from '@/utils/status'
import type { OutputItem } from '@/api/resource'
import type { TaskStepVerification } from '@/api/task'
import {
  event_key,
  project_trace,
  trace_attention_count,
  useEventTraceStore,
  type TraceItem
} from '@/stores/eventTrace'
import ToolCallCard from './ToolCallCard.vue'
import ChangeEvidencePanel from './ChangeEvidencePanel.vue'
import TaskUsageSection from './TaskUsageSection.vue'
import ContextPie, { type ContextSlice } from './ContextPie.vue'
import {
  verification_from_event,
  verification_index_from_events,
  verification_view,
  type VerificationRef
} from './verification'
import type { WorkbenchMessage, WorkbenchStep, WorkbenchTaskHeader } from './types'

const props = withDefaults(
  defineProps<{
    /** 当前任务（null = 空态） */
    task?: WorkbenchTaskHeader | null
    /** 当前任务执行步骤（真实 TaskDetail.steps） */
    steps?: WorkbenchStep[]
    /** 当前任务的产出文件（真实 GET /outputs 按 task_id 过滤） */
    outputs?: OutputItem[]
    /** 产出列表加载失败信息（可见，不静默） */
    outputs_error?: string
    /** 停止的两个瞬间 */
    stop_phase?: 'idle' | 'requested' | 'stopped' | 'failed'
    /** 是否可停止 / 可重试 */
    can_stop?: boolean
    can_retry?: boolean
    /** 是否嵌入右栏标签页（隐藏自带标题栏与固定宽度） */
    overlay?: boolean
    embedded?: boolean
    loading?: boolean
    /** 会话消息（上下文构成饼图只统计可见文本字符数） */
    messages?: WorkbenchMessage[]
  }>(),
  {
    task: null,
    steps: () => [],
    outputs: () => [],
    outputs_error: '',
    stop_phase: 'idle',
    can_stop: false,
    can_retry: false,
    overlay: false,
    embedded: false,
    loading: false,
    messages: () => []
  }
)

const emit = defineEmits<{
  stop: []
  retry: []
  edit_plan: []
  preview: [output: OutputItem]
  close: []
  open_workspace: []
}>()

/* ------------------------------ 事件 Trace（WB-5） ------------------------------ */
/**
 * 事件时间线：canonical 事件（GET /tasks/{id}/events）为证据源，投影为步骤/工具/权限/
 * 校验/checkpoint/完成判定/错误/通用卡。
 * - 工具参数/结果/耗时只关联已有 TaskStep（按 step_order），缺失只渲染骨架；
 * - 事件接口不可用时 degraded=true：本面板显示降级条，中栏思考链与 WS 进度照旧（不阻塞聊天）；
 * - 完成后自动折叠（失败/拒绝/未验证则保持展开），用户手动点过后不再自动切换。
 */
const event_trace = useEventTraceStore()
const trace_task_id = computed<number | null>(() => props.task?.id ?? null)
const trace_state = computed(() => event_trace.state_of(trace_task_id.value))
const trace_items = computed<TraceItem[]>(() =>
  trace_task_id.value == null
    ? []
    : project_trace(trace_state.value.events, props.steps)
)
const trace_attention = computed(() => trace_attention_count(trace_items.value))

/**
 * R-11：写后校验证据（既有 canonical 事件，不新增契约）。
 * - 按 step_order 索引：工具卡在 TaskStep 之外补一条「校验 · 状态 + 短证据」；
 * - 按事件 key 索引：独立的 verification 卡补 reason/证据 refs（无证据不渲染）。
 */
const verification_by_step = computed(() =>
  verification_index_from_events(trace_state.value.events)
)
const verification_by_event = computed(() => {
  const map = new Map<string, TaskStepVerification>()
  for (const event of trace_state.value.events) {
    const raw = verification_from_event(event)
    if (raw) map.set(event_key(event), raw)
  }
  return map
})

function tool_verification(item: TraceItem): TaskStepVerification | null {
  if (item.step_order == null) return null
  return verification_by_step.value.get(item.step_order) ?? null
}

function verification_refs_for(key: string): VerificationRef[] {
  const raw = verification_by_event.value.get(key)
  return raw ? (verification_view(raw)?.refs ?? []) : []
}

function verification_reason_for(key: string): string {
  const raw = verification_by_event.value.get(key)
  return raw ? (verification_view(raw)?.reason ?? '') : ''
}

/** 技术证据默认折叠：只有出现需关注项时才自动展开（用户手动切换后不再自动改） */
const trace_open = ref(false)
const trace_user_toggled = ref(false)
const last_trace_task_id = ref<number | null>(null)

watch(
  () => [trace_task_id.value, trace_attention.value] as const,
  ([id, attention]) => {
    if (id !== last_trace_task_id.value) {
      last_trace_task_id.value = id
      trace_user_toggled.value = false
    }
    if (trace_user_toggled.value) return
    trace_open.value = attention > 0
  },
  { immediate: true }
)

/** 首次/切换任务时确保已发起加载（store 内部有 loading/冷却守卫，重复调用无副作用） */
watch(
  trace_task_id,
  (id) => {
    if (id != null) void event_trace.load(id)
  },
  { immediate: true }
)

function toggle_trace(): void {
  trace_user_toggled.value = true
  trace_open.value = !trace_open.value
}

function refresh_trace(): void {
  if (trace_task_id.value != null) void event_trace.refresh(trace_task_id.value)
}

function load_more_trace(): void {
  if (trace_task_id.value != null) void event_trace.load_more(trace_task_id.value)
}

/** 工具卡的 UI 状态（沿用 ToolCallCard 的既有状态口径；失败/拦截不折叠） */
function tool_ui_status(item: TraceItem): string {
  switch (item.status) {
    case 'done':
      return 'done'
    case 'failed':
      return 'error'
    case 'denied':
      return 'rejected'
    case 'running':
      return 'running'
    default:
      return 'executing'
  }
}

/** 真实耗时读数（只来自 TaskStep 或事件 payload.duration_ms；没有就不显示） */
function fmt_trace_duration(ms: number | null): string {
  if (ms == null || !Number.isFinite(ms)) return ''
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`
}

function trace_time(item: TraceItem): string {
  return format_time_hm(item.occurred_at)
}

/* ------------------------------ 步骤统计 ------------------------------ */

const total = computed(() => props.steps.length)
const done_count = computed(() => props.steps.filter((s) => String(s.status) === 'done').length)
const skipped_count = computed(
  () => props.steps.filter((s) => String(s.status) === 'skipped').length
)
const failed_count = computed(
  () => props.steps.filter((s) => ['error', 'failed'].includes(String(s.status))).length
)
const active_count = computed(
  () =>
    props.steps.filter((s) => ['executing', 'running', 'pending'].includes(String(s.status)))
      .length
)

/** 已收口步数（完成 + 跳过）；宽度由真实计数得出，不是计时器动画 */
const settled = computed(() => done_count.value + skipped_count.value)
const settled_pct = computed(() =>
  total.value > 0 ? Math.round((settled.value / total.value) * 100) : 0
)

/* ------------------------------ 预算 ------------------------------ */

const budget_limit = computed(() => Number(props.task?.token_budget ?? 0))
const tokens_used = computed(() => Number(props.task?.tokens_used ?? 0))
const budget_pct = computed(() => {
  if (!budget_limit.value || budget_limit.value <= 0) return 0
  return Math.min(100, Math.round((tokens_used.value / budget_limit.value) * 100))
})
const budget_over = computed(
  () => props.task?.budget_exceeded === true || (budget_limit.value > 0 && budget_pct.value >= 100)
)

/** token 读数：过万折成 k */
function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

/* ------------------------------ 六段证据面（Wave 1 Lane B + Wave 2 变更） ------------------------------ */

/**
 * 右栏从单列滚动升级为六段证据面：概览 / 运行 / 变更 / 验证 / 产物 / 上下文。
 * - 切段用 v-show，各段 DOM 常驻（既有 data-wb5-trace / data-r11-* 选择器不受影响）；
 * - 数量徽标只取真实计数：运行=trace_items、验证=verification 卡、产物=outputs（0 也显示）；
 * - 操作区固定在 tab 之外的底部，切 tab 不丢操作；
 * - 验证段只显示 canonical verification_result 证据，没有就明确空态，不伪造测试结果。
 */
type TabKey = 'overview' | 'run' | 'changes' | 'verify' | 'outputs' | 'context'

const TRACKER_TABS: { key: TabKey; label: string; badge: boolean }[] = [
  { key: 'overview', label: '概览', badge: false },
  { key: 'run', label: '运行', badge: true },
  // Wave 2：变更证据紧邻运行（同样是「这轮到底发生了什么」的证据面）
  { key: 'changes', label: '变更', badge: true },
  { key: 'verify', label: '验证', badge: true },
  { key: 'outputs', label: '产物', badge: true },
  { key: 'context', label: '上下文', badge: false }
]

const TAB_KEYS: TabKey[] = TRACKER_TABS.map((tab) => tab.key)

/**
 * P0-A：默认「三层」导航（概览 / 过程 / 证据），经典六标签作为兼容开关保留。
 * - 开关持久化到 localStorage（读写都用 try/catch，失败静默回退默认三层）；
 * - 切模式回到安全默认「概览」，避免停留在隐藏层。
 */
const CLASSIC_MODE_STORAGE_KEY = 'verbot.tracker.classic_mode'

function tracker_storage(): Storage | null {
  try {
    return typeof window !== 'undefined' ? window.localStorage : null
  } catch {
    return null
  }
}

function read_classic_mode(): boolean {
  try {
    return tracker_storage()?.getItem(CLASSIC_MODE_STORAGE_KEY) === '1'
  } catch {
    return false
  }
}

function persist_classic_mode(value: boolean): void {
  try {
    tracker_storage()?.setItem(CLASSIC_MODE_STORAGE_KEY, value ? '1' : '0')
  } catch {
    /* 隐私模式/禁用存储：只影响下次启动的偏好，不阻塞切换 */
  }
}

const classic_mode = ref(read_classic_mode())

type LayerKey = 'overview' | 'process' | 'evidence'

const TRACKER_LAYERS: { key: LayerKey; label: string }[] = [
  { key: 'overview', label: '概览' },
  { key: 'process', label: '过程' },
  { key: 'evidence', label: '证据' }
]

const LAYER_KEYS: LayerKey[] = TRACKER_LAYERS.map((layer) => layer.key)

/** 三层模式的激活层（默认概览） */
const active_layer = ref<LayerKey>('overview')
/** 六标签模式的激活段（兼容旧行为；默认概览） */
const active_tab = ref<TabKey>('overview')

/** 面板可见性：同一份 DOM，三层模式下多个 panel 可同时展示（证据层三块并列） */
const show_overview = computed(() =>
  classic_mode.value ? active_tab.value === 'overview' : active_layer.value === 'overview'
)
const show_run = computed(() =>
  classic_mode.value ? active_tab.value === 'run' : active_layer.value === 'process'
)
const show_context = computed(() =>
  classic_mode.value ? active_tab.value === 'context' : active_layer.value === 'process'
)
const show_changes = computed(() =>
  classic_mode.value ? active_tab.value === 'changes' : active_layer.value === 'evidence'
)
const show_verify = computed(() =>
  classic_mode.value ? active_tab.value === 'verify' : active_layer.value === 'evidence'
)
const show_outputs = computed(() =>
  classic_mode.value ? active_tab.value === 'outputs' : active_layer.value === 'evidence'
)

/** 三层 tab 的 aria-controls：一个层可能对应多个既有 panel */
function layer_controls(key: LayerKey): string {
  if (key === 'overview') return 'tracker-panel-overview'
  if (key === 'process') return 'tracker-panel-run tracker-panel-context'
  return 'tracker-panel-changes tracker-panel-verify tracker-panel-outputs'
}

/** panel 的 aria-labelledby：三层模式下归到所属层 tab */
function panel_label(key: TabKey): string {
  if (classic_mode.value) return `tracker-tab-${key}`
  if (key === 'overview') return 'tracker-tab-overview'
  if (key === 'run' || key === 'context') return 'tracker-tab-process'
  return 'tracker-tab-evidence'
}

/** 任务头右侧的小按钮：文案指向「下一个模式」，aria-pressed 表示经典六标签是否开启 */
const mode_toggle_text = computed(() => (classic_mode.value ? '三层' : '六标签'))

function toggle_mode(): void {
  classic_mode.value = !classic_mode.value
  active_layer.value = 'overview'
  active_tab.value = 'overview'
  persist_classic_mode(classic_mode.value)
}

function select_layer(key: LayerKey): void {
  active_layer.value = key
}

/** 三层 tab 键盘：左右/上下循环、Home/End 首尾；焦点跟随选中项 */
function handle_layer_keydown(event: KeyboardEvent, key: LayerKey): void {
  const index = LAYER_KEYS.indexOf(key)
  let next = -1
  if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
    next = (index + 1) % LAYER_KEYS.length
  } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
    next = (index - 1 + LAYER_KEYS.length) % LAYER_KEYS.length
  } else if (event.key === 'Home') {
    next = 0
  } else if (event.key === 'End') {
    next = LAYER_KEYS.length - 1
  } else {
    return
  }
  event.preventDefault()
  const target = LAYER_KEYS[next] as LayerKey
  select_layer(target)
  const list = (event.currentTarget as HTMLElement | null)?.parentElement
  list?.querySelector<HTMLButtonElement>(`[data-wb-layer="${target}"]`)?.focus()
}

/** 验证段：只挑 canonical verification 卡（无证据不造卡） */
const verification_items = computed(() =>
  trace_items.value.filter((item) => item.kind === 'verification')
)

/** 验证段：按 step_order 的校验汇总（无校验证据的步骤不出现） */
const verification_steps = computed(() =>
  props.steps
    .filter((step) => verification_by_step.value.has(step.step_order))
    .slice()
    .sort((a, b) => a.step_order - b.step_order)
    .map((step) => {
      const view = verification_view(verification_by_step.value.get(step.step_order))
      return {
        step_order: step.step_order,
        description: step.description,
        label: view?.label ?? '—',
        tone: view?.tone ?? 'neutral',
        reason: view?.reason ?? '',
        refs: view?.refs ?? []
      }
    })
)

/** 上下文段：技能名（真实 task.skills；缺失交给模板显示 —） */
const skill_names = computed(() =>
  (props.task?.skills ?? [])
    .map((skill) => skill.name || skill.skill_code)
    .filter((name) => Boolean(name))
)

/* ---------------------------- 上下文构成（字符数近似） ---------------------------- */

/**
 * 后端没有上下文 token 分段埋点（契约明确不返回上下文构成），这里只统计前端
 * 真实可见的字符数：对话消息 / 工具结果 / 工具参数 / 技能名。
 * 饼图明确标注「近似」，不伪造 token 比例。
 */
const context_slices = computed<ContextSlice[]>(() => {
  const conversation = props.messages.reduce(
    (sum, message) => sum + String(message.content ?? '').length,
    0
  )
  const tool_result = props.steps.reduce(
    (sum, step) => sum + String(step.output_result ?? '').length,
    0
  )
  const tool_params = props.steps.reduce((sum, step) => {
    if (!step.input_params) return sum
    try {
      return sum + JSON.stringify(step.input_params).length
    } catch {
      return sum
    }
  }, 0)
  const skills = skill_names.value.reduce((sum, name) => sum + name.length, 0)
  return [
    { key: 'conversation', label: '对话消息', chars: conversation, color: '#4f7cff' },
    { key: 'tool_result', label: '工具结果', chars: tool_result, color: '#2fd08a' },
    { key: 'tool_params', label: '工具参数', chars: tool_params, color: '#e3a72f' },
    { key: 'skills', label: '技能名称', chars: skills, color: '#a78bfa' }
  ]
})

/** 校验汇总：只统计有校验证据的步骤（tone 口径来自 verification.ts） */
const verify_passed_count = computed(
  () => verification_steps.value.filter((row) => row.tone === 'verified').length
)
const verify_failed_count = computed(
  () => verification_steps.value.filter((row) => row.tone === 'failed').length
)
const verify_other_count = computed(
  () =>
    verification_steps.value.length - verify_passed_count.value - verify_failed_count.value
)

/** 技术细节折叠：证据明细 / 用量 / 上下文详情默认收起（用户可展开） */
const verify_detail_open = ref(false)
const usage_open = ref(false)
const context_detail_open = ref(false)

/* ---------------------------- 关注聚合（P0-A） ---------------------------- */

/**
 * 只聚合真实问题，四类都用现有数据源：
 * 1. 失败步骤：沿用上方 failed_count 口径（steps.status ∈ error/failed）；
 * 2. 验证未通过：verification_by_step 的最新状态 tone=failed，加上无 step_order 的失败事件；
 * 3. 预算：直接读 task.budget_exceeded === true；
 * 4. 等待确认：真实 task.status ∈ planning/waiting_input。
 * 四类都为空时整块不渲染（不显示占位）。
 */
const verification_failed_count = computed(() => {
  let count = 0
  for (const raw of verification_by_step.value.values()) {
    if (verification_view(raw)?.tone === 'failed') count += 1
  }
  for (const item of verification_items.value) {
    if (item.status !== 'failed') continue
    // 带 step_order 的失败已由「每步最新校验」计入，避免同一事件重复计数
    const has_step = item.refs.some((ref) => ref.label === 'step_order')
    if (!has_step) count += 1
  }
  return count
})

const budget_attention = computed(() => props.task?.budget_exceeded === true)
const waiting_attention = computed(() =>
  ['planning', 'waiting_input'].includes(String(props.task?.status ?? ''))
)
const has_attention = computed(
  () => failed_count.value > 0 || verification_failed_count.value > 0 || budget_attention.value || waiting_attention.value
)

/** 失败步骤跳转目标：按 step_order 升序的第一条失败步骤 */
const first_failed_order = computed<number | null>(() => {
  const failed = props.steps
    .filter((step) => ['error', 'failed'].includes(String(step.status)))
    .slice()
    .sort((a, b) => a.step_order - b.step_order)
  return failed.length ? failed[0].step_order : null
})

/* ------------------------ 关注卡点击：切层 + 滚动 + 高亮 ------------------------ */

const aside_ref = ref<HTMLElement | null>(null)
const flash_order = ref<number | null>(null)
let flash_timer: ReturnType<typeof setTimeout> | null = null

function highlight_order(order: number | null): void {
  if (flash_timer) {
    clearTimeout(flash_timer)
    flash_timer = null
  }
  flash_order.value = order
  if (order == null) return
  // 1.2s 高亮；只做视觉提示，不改变任何数据
  flash_timer = setTimeout(() => {
    flash_order.value = null
    flash_timer = null
  }, 1200)
}

/** 滚动目标可能不存在（事件未加载/步骤无工具卡）→ 静默不跳 */
function scroll_to(selector: string): void {
  const el = aside_ref.value?.querySelector<HTMLElement>(selector)
  if (!el || typeof el.scrollIntoView !== 'function') return
  el.scrollIntoView({ block: 'center', behavior: 'smooth' })
}

/** 失败步骤：切到过程层，滚到对应 data-wb-step-order 并高亮 */
async function focus_failed_steps(): Promise<void> {
  const order = first_failed_order.value
  if (order == null) return
  if (classic_mode.value) active_tab.value = 'run'
  else active_layer.value = 'process'
  await nextTick()
  highlight_order(order)
  scroll_to(`[data-wb-step-order="${order}"]`)
}

/** 验证未通过：切到证据层，滚到验证区 */
async function focus_verification(): Promise<void> {
  if (classic_mode.value) active_tab.value = 'verify'
  else active_layer.value = 'evidence'
  await nextTick()
  scroll_to('[data-wb-verify-section]')
}

onBeforeUnmount(() => {
  if (flash_timer) {
    clearTimeout(flash_timer)
    flash_timer = null
  }
})

/** 变更段徽标：由 ChangeEvidencePanel 回报真实计数（checkpoint 数或触碰文件数） */
const change_evidence_count = ref(0)

/** tab 徽标计数（0 也显示，不隐藏） */
function tab_count(key: TabKey): number {
  if (key === 'run') return trace_items.value.length
  if (key === 'changes') return change_evidence_count.value
  if (key === 'verify') return verification_items.value.length
  if (key === 'outputs') return props.outputs.length
  return 0
}

function select_tab(key: TabKey): void {
  active_tab.value = key
}

/** 键盘：左右/上下循环、Home/End 首尾；焦点跟随选中的 tab */
function handle_tab_keydown(event: KeyboardEvent, key: TabKey): void {
  const index = TAB_KEYS.indexOf(key)
  let next = -1
  if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
    next = (index + 1) % TAB_KEYS.length
  } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
    next = (index - 1 + TAB_KEYS.length) % TAB_KEYS.length
  } else if (event.key === 'Home') {
    next = 0
  } else if (event.key === 'End') {
    next = TAB_KEYS.length - 1
  } else {
    return
  }
  event.preventDefault()
  const target = TAB_KEYS[next] as TabKey
  select_tab(target)
  const list = (event.currentTarget as HTMLElement | null)?.parentElement
  list?.querySelector<HTMLButtonElement>(`[data-wb-tab="${target}"]`)?.focus()
}

/* ------------------------------ 产出 ------------------------------ */

/** 文件大小读数（真实 file_size；null 不显示） */
function fmt_size(bytes: number | null | undefined): string {
  if (bytes == null || !Number.isFinite(bytes)) return ''
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`
  return `${bytes} B`
}

/* ------------------------------ 操作 ------------------------------ */

const status = computed(() => String(props.task?.status ?? ''))

/** 任务头状态徽标：复用 utils/status 的唯一状态色/文案；预算叫停优先（与顶栏同口径） */
const header_status = computed(() => {
  if (props.task?.budget_exceeded === true) {
    return { color: 'var(--st-error, #ff5a47)', tint: 'var(--st-error-tint, rgba(255, 90, 71, 0.14))', label: '预算已用尽' }
  }
  return status_meta(status.value)
})

/** 命令模式文案（TaskDetail.command_mode） */
const mode_label = computed(() => (props.task?.command_mode === 'plan' ? '计划优先' : '自主完成'))

/** 改计划只在 planning 态可用（契约硬约束：仅 planning 可改） */
const plan_editable = computed(() => status.value === 'planning')

const stop_text = computed(() => {
  if (props.stop_phase === 'requested') return '停止请求已发出…'
  if (props.stop_phase === 'failed') return '停止失败，可重试'
  return '停止任务'
})
</script>

<template>
  <aside ref="aside_ref" class="tracker" :class="{ 'is-overlay': overlay, 'is-embedded': embedded }">
    <header v-if="!embedded" class="tracker__head">
      <span class="tracker__title">任务追踪</span>
      <div class="tracker__head-actions">
        <button
          type="button"
          class="tracker__close"
          title="在资源管理器打开工作区"
          aria-label="在资源管理器打开工作区"
          @click="emit('open_workspace')"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
          </svg>
        </button>
        <button
          v-if="overlay"
          type="button"
          class="tracker__close"
          aria-label="关闭任务追踪"
          @click="emit('close')"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
            <path d="m6 6 12 12M18 6 6 18" />
          </svg>
        </button>
      </div>
    </header>

    <!-- 常驻任务头（不可折叠）：标题 / 状态 / 模式 / 工作区 / 一行进度 -->
    <section v-if="task && !loading" class="task-head" data-wb-task-header aria-label="当前任务">
      <div class="task-head__row">
        <span class="task-head__title" :title="task.title || '未命名任务'" data-wb-task-title>
          {{ task.title || '未命名任务' }}
        </span>
        <span
          class="task-head__badge"
          :style="{ color: header_status.color, background: header_status.tint }"
          data-wb-task-status
        >{{ header_status.label }}</span>
        <button
          type="button"
          class="task-head__mode-toggle"
          :aria-pressed="classic_mode"
          :aria-label="classic_mode ? '切换为三层模式' : '切换为经典六标签模式'"
          :title="classic_mode ? '切换为三层模式' : '切换为经典六标签模式'"
          data-wb-mode-toggle
          @click="toggle_mode"
        >{{ mode_toggle_text }}</button>
      </div>
      <div class="task-head__meta">
        <span class="task-head__mode" data-wb-task-mode>{{ mode_label }}</span>
        <span
          class="task-head__workspace mono"
          :title="task.workspace_path || '未设置'"
          data-wb-task-workspace
        >{{ task.workspace_path || '未设置' }}</span>
      </div>
      <div class="task-head__progress-line">
        <div
          class="progress task-head__progress"
          role="progressbar"
          :aria-valuenow="settled_pct"
          aria-valuemin="0"
          aria-valuemax="100"
          :aria-label="`已收口 ${settled_pct}%`"
          data-wb-task-progress
        >
          <i :style="{ width: `${settled_pct}%` }" />
        </div>
        <span class="task-head__pct">{{ settled_pct }}%</span>
      </div>
    </section>

    <!-- 导航：默认三层（概览 / 过程 / 证据）；经典六标签作为兼容开关（计数只在六标签模式显示） -->
    <div v-if="task && !loading" class="tabs" role="tablist" aria-label="任务追踪分区">
      <template v-if="!classic_mode">
        <button
          v-for="layer in TRACKER_LAYERS"
          :id="`tracker-tab-${layer.key}`"
          :key="layer.key"
          type="button"
          role="tab"
          class="tab"
          :data-wb-layer="layer.key"
          :aria-controls="layer_controls(layer.key)"
          :aria-selected="active_layer === layer.key"
          :tabindex="active_layer === layer.key ? 0 : -1"
          @click="select_layer(layer.key)"
          @keydown="handle_layer_keydown($event, layer.key)"
        >
          <span class="tab__label">{{ layer.label }}</span>
        </button>
      </template>
      <template v-else>
        <button
          v-for="tab in TRACKER_TABS"
          :id="`tracker-tab-${tab.key}`"
          :key="tab.key"
          type="button"
          role="tab"
          class="tab"
          :data-wb-tab="tab.key"
          :aria-controls="`tracker-panel-${tab.key}`"
          :aria-selected="active_tab === tab.key"
          :tabindex="active_tab === tab.key ? 0 : -1"
          @click="select_tab(tab.key)"
          @keydown="handle_tab_keydown($event, tab.key)"
        >
          <span class="tab__label">{{ tab.label }}</span>
          <span v-if="tab.badge" class="tab__count">{{ tab_count(tab.key) }}</span>
        </button>
      </template>
    </div>

    <div class="tracker__scroll">
      <div v-if="loading" class="tracker__hint">加载中…</div>

      <!-- 无任务：明确的空态 -->
      <div v-else-if="!task" class="tracker__empty">
        <p>尚未选择任务。</p>
        <p class="tracker__empty-sub">选择或创建一个任务后，这里显示步骤、产出与预算。</p>
      </div>

      <template v-else>
        <!-- 概览：步骤统计 / 预算 / 关注聚合（任务头之外，不重复任务信息） -->
        <div
          v-show="show_overview"
          id="tracker-panel-overview"
          class="panel"
          role="tabpanel"
          :aria-labelledby="panel_label('overview')"
          data-wb-panel="overview"
        >
        <!-- 关注聚合：只在有真实问题时出现；无问题整块隐藏（不显示占位） -->
        <section v-if="has_attention" class="sect" data-wb-attention>
          <h3 class="sect__title">需要关注</h3>
          <div class="attention">
            <button
              v-if="failed_count > 0"
              type="button"
              class="attention__item is-error"
              data-wb-attention-failed
              @click="focus_failed_steps"
            >
              <span class="attention__dot" aria-hidden="true" />
              <span class="attention__label">失败步骤</span>
              <span class="attention__count">{{ failed_count }}</span>
              <span class="attention__go">查看</span>
            </button>
            <button
              v-if="verification_failed_count > 0"
              type="button"
              class="attention__item is-error"
              data-wb-attention-verify
              @click="focus_verification"
            >
              <span class="attention__dot" aria-hidden="true" />
              <span class="attention__label">验证未通过</span>
              <span class="attention__count">{{ verification_failed_count }}</span>
              <span class="attention__go">查看</span>
            </button>
            <div v-if="budget_attention" class="attention__item is-error" data-wb-attention-budget>
              <span class="attention__dot" aria-hidden="true" />
              <span class="attention__label">预算已用尽</span>
            </div>
            <div v-if="waiting_attention" class="attention__item is-waiting" data-wb-attention-waiting>
              <span class="attention__dot" aria-hidden="true" />
              <span class="attention__label">等待你的确认</span>
            </div>
          </div>
        </section>

        <!-- 步骤统计：成功 / 跳过 / 失败（真实计数） -->
        <section class="sect">
          <h3 class="sect__title">
            步骤统计
            <span class="sect__hint">{{ total }} 步</span>
          </h3>
          <div class="stats">
            <div class="stat">
              <b>{{ done_count }}</b>
              <span>成功</span>
            </div>
            <div class="stat">
              <b>{{ skipped_count }}</b>
              <span>跳过</span>
            </div>
            <div class="stat" :class="{ 'is-error': failed_count > 0 }">
              <b>{{ failed_count }}</b>
              <span>失败</span>
            </div>
            <div class="stat">
              <b>{{ active_count }}</b>
              <span>进行中</span>
            </div>
          </div>
          <p class="sect__note">已收口 {{ settled }} / {{ total }} 步 · {{ settled_pct }}%</p>
        </section>

        <!-- 预算：budget_exceeded 直接读字段，红条 + 明确文案 -->
        <section class="sect" data-wb-budget>
          <h3 class="sect__title">
            预算
            <span class="sect__hint">{{ budget_limit > 0 ? `${budget_pct}%` : '未设置' }}</span>
          </h3>
          <template v-if="budget_limit > 0">
            <div class="budget" :class="{ 'is-over': budget_over }">
              <i :style="{ width: `${budget_pct}%` }" />
            </div>
            <p class="sect__note">
              {{ fmt_tokens(tokens_used) }} / {{ fmt_tokens(budget_limit) }} tokens
            </p>
            <p v-if="budget_over" class="alert">
              {{ task.budget_exceeded === true ? '预算已用尽，无法在此续跑' : '已触及预算上限（100%）' }}
            </p>
            <p v-else-if="budget_pct >= 80" class="warn">已用超过 80%，接近上限。</p>
          </template>
          <p v-else class="sect__note">该任务未设置 token 预算（null = 不限制）。</p>
        </section>

        <!-- 成本：默认收起，避免第一屏堆技术细节 -->
        <section class="sect" data-wb-cost>
          <button
            type="button"
            class="trace-fold"
            :aria-expanded="usage_open"
            @click="usage_open = !usage_open"
          >
            <span class="trace-fold__arrow" :class="{ 'is-open': usage_open }" aria-hidden="true">▸</span>
            <span>{{ usage_open ? '收起用量与成本' : '展开用量与成本' }}</span>
            <span class="trace-fold__meta">Token / 调用统计</span>
          </button>
          <TaskUsageSection v-show="usage_open" :task_id="task.id" :task_status="task.status" />
        </section>
        </div>

        <!-- 运行：事件 Trace（WB-5）—— canonical 事件为证据源；上下文接在 Trace 下方 -->
        <div
          v-show="show_run"
          id="tracker-panel-run"
          class="panel"
          role="tabpanel"
          :aria-labelledby="panel_label('run')"
          data-wb-panel="run"
        >
        <section class="sect" data-wb5-trace>
          <h3 class="sect__title">
            事件 Trace
            <span class="sect__hint">
              <template v-if="trace_state.loaded_once">{{ trace_items.length }} 条</template>
              <template v-else-if="trace_state.loading">加载中…</template>
              <template v-else>待加载</template>
            </span>
          </h3>

          <div class="trace-bar">
            <span class="trace-bar__src">任务事件流（只读）</span>
            <button
              type="button"
              class="trace-bar__btn"
              :disabled="trace_state.loading"
              @click="refresh_trace"
            >
              {{ trace_state.loading ? '加载中…' : '刷新' }}
            </button>
          </div>

          <div v-if="trace_state.degraded" class="trace-degraded" data-wb5-degraded>
            <b>事件接口不可用，已降级</b>
            <span>
              {{ trace_state.error || '无法读取 canonical 事件' }}。已回退到 WebSocket / 任务步骤
              时间线（下方统计与中栏思考链不受影响，聊天不阻塞）。
            </span>
          </div>

          <p
            v-if="!trace_state.loaded_once && !trace_state.loading && !trace_state.degraded"
            class="sect__note"
          >
            尚未加载事件。
          </p>
          <p
            v-if="trace_state.loaded_once && !trace_items.length && !trace_state.degraded"
            class="sect__note"
          >
            该任务暂无 canonical 事件（只展示后端已落库的事件，不生成占位事件）。
          </p>

          <template v-if="trace_items.length">
            <button
              type="button"
              class="trace-fold"
              :aria-expanded="trace_open"
              @click="toggle_trace"
            >
              <span class="trace-fold__arrow" :class="{ 'is-open': trace_open }" aria-hidden="true">▸</span>
              <span>{{ trace_open ? '收起事件时间线' : '展开事件时间线' }}</span>
              <span class="trace-fold__meta">
                {{ trace_items.length }} 条
                <template v-if="trace_attention > 0"> · {{ trace_attention }} 条需注意</template>
              </span>
            </button>

            <div v-show="trace_open" class="trace-list">
              <template v-for="item in trace_items" :key="item.key">
                <!-- 工具卡：参数/结果/耗时来自关联 TaskStep；缺失只渲染骨架 -->
                <div
                  v-if="item.kind === 'tool'"
                  class="trace-item"
                  :class="{ 'is-flash': flash_order != null && flash_order === item.step_order }"
                  :data-wb-step-order="item.step_order ?? undefined"
                >
                  <ToolCallCard
                    :tool="item.tool || '工具'"
                    :description="item.subtitle"
                    :status="tool_ui_status(item)"
                    :duration_ms="item.duration_ms"
                    :step_order="item.step_order"
                    :input_params="item.step?.input_params ?? null"
                    :output_result="item.step?.output_result ?? null"
                    :verification="tool_verification(item)"
                  />
                </div>
                <!-- 步骤 / 权限 / 校验 / checkpoint / 完成判定 / 错误 / 通用卡 -->
                <article
                  v-else
                  class="trace-card"
                  :class="[
                    `trace-card--${item.kind}`,
                    `is-${item.status}`,
                    { 'is-flash': flash_order != null && flash_order === item.step_order }
                  ]"
                  :data-event-type="item.event_type"
                  :data-wb-step-order="item.step_order ?? undefined"
                >
                  <header class="trace-card__head">
                    <span class="trace-card__dot" aria-hidden="true" />
                    <span class="trace-card__title">{{ item.title }}</span>
                    <span class="trace-card__badge">{{ item.status_label }}</span>
                    <span v-if="item.duration_ms != null" class="trace-card__dur">
                      {{ fmt_trace_duration(item.duration_ms) }}
                    </span>
                    <span v-if="trace_time(item)" class="trace-card__time">{{ trace_time(item) }}</span>
                  </header>
                  <p v-if="item.subtitle" class="trace-card__sub">{{ item.subtitle }}</p>
                  <!-- R-11：verification 卡补原因 + 短证据（无证据不渲染，不造明细） -->
                  <p
                    v-if="item.kind === 'verification' && verification_reason_for(item.key)"
                    class="trace-card__sub trace-card__verify-reason"
                    data-r11-trace-reason
                  >{{ verification_reason_for(item.key) }}</p>
                  <dl v-if="item.refs.length" class="trace-card__refs">
                    <div v-for="ref in item.refs" :key="`${item.key}-${ref.label}`">
                      <dt>{{ ref.label }}</dt>
                      <dd><code>{{ ref.value }}</code></dd>
                    </div>
                  </dl>
                  <dl
                    v-if="item.kind === 'verification' && verification_refs_for(item.key).length"
                    class="trace-card__refs trace-card__verify-refs"
                    data-r11-trace-evidence
                  >
                    <div
                      v-for="ref in verification_refs_for(item.key)"
                      :key="`${item.key}-evidence-${ref.label}`"
                    >
                      <dt>{{ ref.label }}</dt>
                      <dd><code>{{ ref.value }}</code></dd>
                    </div>
                  </dl>
                </article>
              </template>

              <button
                v-if="trace_state.has_more"
                type="button"
                class="trace-more"
                :disabled="trace_state.loading"
                @click="load_more_trace"
              >
                {{ trace_state.loading ? '加载中…' : '加载更多（按游标续拉）' }}
              </button>
            </div>
          </template>
        </section>
        </div>

        <!-- 变更：任务变更证据（Wave 2；snapshot / steps / none，只读，不把 outputs 当变更） -->
        <div
          v-show="show_changes"
          id="tracker-panel-changes"
          class="panel"
          role="tabpanel"
          :aria-labelledby="panel_label('changes')"
          data-wb-panel="changes"
        >
          <ChangeEvidencePanel
            :task_id="task.id"
            data-wb-changes-panel
            @count="change_evidence_count = $event"
          />
        </div>

        <!-- 验证：写后校验证据（canonical verification_result）；无证据给明确空态 -->
        <div
          v-show="show_verify"
          id="tracker-panel-verify"
          class="panel"
          role="tabpanel"
          :aria-labelledby="panel_label('verify')"
          data-wb-panel="verify"
        >
        <section class="sect" data-wb-verify-section>
          <h3 class="sect__title">
            校验结果
            <span class="sect__hint">{{ verification_steps.length }} 步</span>
          </h3>

          <p
            v-if="!verification_items.length && !verification_steps.length"
            class="sect__note"
            data-wb-verify-empty
          >
            本次任务暂无校验证据
          </p>

          <template v-else>
            <p class="sect__note">
              通过 {{ verify_passed_count }} · 未通过 {{ verify_failed_count }}
              <template v-if="verify_other_count > 0"> · 其它 {{ verify_other_count }}</template>
            </p>
            <button
              type="button"
              class="trace-fold"
              :aria-expanded="verify_detail_open"
              @click="verify_detail_open = !verify_detail_open"
            >
              <span class="trace-fold__arrow" :class="{ 'is-open': verify_detail_open }" aria-hidden="true">▸</span>
              <span>{{ verify_detail_open ? '收起校验明细' : '展开校验明细' }}</span>
              <span class="trace-fold__meta">{{ verification_items.length }} 条事件</span>
            </button>
          </template>

          <div v-show="verify_detail_open">
          <!-- 按步骤的校验汇总：只列有校验证据的步骤 -->
          <div v-if="verification_steps.length" class="verify-steps" data-wb-verify-steps>
            <div
              v-for="row in verification_steps"
              :key="`verify-step-${row.step_order}`"
              class="verify-step"
              :class="`is-${row.tone}`"
            >
              <div class="verify-step__head">
                <span class="verify-step__order">#{{ row.step_order }}</span>
                <span class="verify-step__desc">{{ row.description || '（未命名步骤）' }}</span>
                <span class="verify-step__badge">{{ row.label }}</span>
              </div>
              <p v-if="row.reason" class="verify-step__reason">{{ row.reason }}</p>
              <dl v-if="row.refs.length" class="trace-card__refs">
                <div v-for="ref in row.refs" :key="`verify-step-${row.step_order}-${ref.label}`">
                  <dt>{{ ref.label }}</dt>
                  <dd><code>{{ ref.value }}</code></dd>
                </div>
              </dl>
            </div>
          </div>

          <!-- 校验事件卡：直接从 trace_items 筛 kind==='verification'，不造测试结果 -->
          <div v-if="verification_items.length" class="trace-list" data-wb-verify-cards>
            <article
              v-for="item in verification_items"
              :key="`verify-card-${item.key}`"
              class="trace-card"
              :class="[`trace-card--${item.kind}`, `is-${item.status}`]"
              :data-event-type="item.event_type"
            >
              <header class="trace-card__head">
                <span class="trace-card__dot" aria-hidden="true" />
                <span class="trace-card__title">{{ item.title }}</span>
                <span class="trace-card__badge">{{ item.status_label }}</span>
                <span v-if="item.duration_ms != null" class="trace-card__dur">
                  {{ fmt_trace_duration(item.duration_ms) }}
                </span>
                <span v-if="trace_time(item)" class="trace-card__time">{{ trace_time(item) }}</span>
              </header>
              <p v-if="item.subtitle" class="trace-card__sub">{{ item.subtitle }}</p>
              <p
                v-if="verification_reason_for(item.key)"
                class="trace-card__sub trace-card__verify-reason"
              >{{ verification_reason_for(item.key) }}</p>
              <dl v-if="item.refs.length" class="trace-card__refs">
                <div v-for="ref in item.refs" :key="`verify-${item.key}-${ref.label}`">
                  <dt>{{ ref.label }}</dt>
                  <dd><code>{{ ref.value }}</code></dd>
                </div>
              </dl>
              <dl
                v-if="verification_refs_for(item.key).length"
                class="trace-card__refs trace-card__verify-refs"
              >
                <div
                  v-for="ref in verification_refs_for(item.key)"
                  :key="`verify-${item.key}-evidence-${ref.label}`"
                >
                  <dt>{{ ref.label }}</dt>
                  <dd><code>{{ ref.value }}</code></dd>
                </div>
              </dl>
            </article>
          </div>
          </div>
        </section>
        </div>

        <!-- 产物：产出文件（GET /outputs 按 task_id 过滤；点开在右栏标签中预览） -->
        <div
          v-show="show_outputs"
          id="tracker-panel-outputs"
          class="panel"
          role="tabpanel"
          :aria-labelledby="panel_label('outputs')"
          data-wb-panel="outputs"
        >
        <section class="sect">
          <h3 class="sect__title">
            产出文件
            <span class="sect__hint">{{ outputs.length }} 个</span>
          </h3>
          <div v-if="outputs_error" class="alert">{{ outputs_error }}</div>
          <div v-else-if="!outputs.length" class="sect__note">本次任务尚未产生文件。</div>
          <ul v-else class="files">
            <li v-for="o in outputs" :key="o.id">
              <button type="button" class="file" :title="o.file_name" @click="emit('preview', o)">
                <span class="file__type">{{ o.file_type || 'file' }}</span>
                <span class="file__name">{{ o.file_name }}</span>
                <span v-if="o.file_size" class="file__size">{{ fmt_size(o.file_size) }}</span>
              </button>
            </li>
          </ul>
        </section>
        </div>

        <!-- 上下文：过程层 Trace 下方的小节（Agent / 模型 / 技能 / 工作区 / 模式 / 时间；缺失 —） -->
        <div
          v-show="show_context"
          id="tracker-panel-context"
          class="panel"
          role="tabpanel"
          :aria-labelledby="panel_label('context')"
          data-wb-panel="context"
        >
        <section class="sect">
          <h3 class="sect__title">上下文构成</h3>
          <ContextPie :slices="context_slices" />
          <button
            type="button"
            class="trace-fold"
            :aria-expanded="context_detail_open"
            @click="context_detail_open = !context_detail_open"
          >
            <span class="trace-fold__arrow" :class="{ 'is-open': context_detail_open }" aria-hidden="true">▸</span>
            <span>{{ context_detail_open ? '收起上下文详情' : '展开上下文详情' }}</span>
          </button>
          <dl v-show="context_detail_open" class="kv">
            <div>
              <dt>Agent</dt>
              <dd>{{ task.agent_name || '—' }}</dd>
            </div>
            <div>
              <dt>模型</dt>
              <dd class="mono" :title="task.model_name || '未设置'">{{ task.model_name || '—' }}</dd>
            </div>
            <div class="kv__wide">
              <dt>技能</dt>
              <dd class="skills">
                <template v-if="skill_names.length">
                  <span v-for="name in skill_names" :key="name" class="chip">{{ name }}</span>
                </template>
                <template v-else>—</template>
              </dd>
            </div>
            <div class="kv__wide">
              <dt>工作区</dt>
              <dd class="mono" :title="task.workspace_path || '未设置'">{{ task.workspace_path || '—' }}</dd>
            </div>
            <div>
              <dt>命令模式</dt>
              <dd>{{ task.command_mode === 'plan' ? '计划优先' : '自主完成' }}</dd>
            </div>
            <div>
              <dt>开始</dt>
              <dd>{{ format_datetime(task.started_at, '—') }}</dd>
            </div>
            <div>
              <dt>完成</dt>
              <dd>{{ format_datetime(task.completed_at, '—') }}</dd>
            </div>
          </dl>
        </section>
        </div>
      </template>
    </div>

    <!-- 操作区：常驻 tab 之外的底部，切 tab 不丢停止/重试/改计划 -->
    <section v-if="task && !loading" class="sect sect--acts tracker__acts">
      <h3 class="sect__title">操作</h3>
      <div class="acts">
        <button
          v-if="can_stop"
          type="button"
          class="act act--danger"
          :disabled="stop_phase === 'requested'"
          @click="emit('stop')"
        >
          {{ stop_text }}
        </button>
        <button v-if="can_retry" type="button" class="act" @click="emit('retry')">重试任务</button>
        <button
          type="button"
          class="act"
          :disabled="!plan_editable"
          :title="plan_editable ? '修改计划步骤' : '仅 planning 状态可改计划'"
          @click="emit('edit_plan')"
        >
          改计划
        </button>
      </div>
      <p class="sect__note">
        {{ plan_editable ? '计划尚未开始执行，可修改后再确认。' : '计划一旦开始执行即锁定。' }}
      </p>
    </section>
  </aside>
</template>

<style scoped>
/* 420px 的 L4 面板：六段 tab + 常驻操作区，滚动只在内容区（不堆卡片） */
.tracker {
  width: 420px;
  flex: none;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg, #212121);
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 13px;
  line-height: 20px;
}
.tracker.is-overlay {
  width: 100%;
  height: 100%;
  box-shadow: var(--shadow-lg, 0 12px 32px rgba(0, 0, 0, 0.4));
}
/* 嵌入右栏标签页：宽度交给外层，去掉重复的分隔线与标题栏 */
.tracker.is-embedded {
  width: 100%;
  height: 100%;
  border-left: none;
}
.tracker__head-actions {
  display: flex;
  align-items: center;
  gap: 2px;
}

.tracker__head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: var(--topbar-h, 52px);
  padding: 0 16px;
}
.tracker__title {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-2, #b4b4b4);
}
.tracker__close {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  padding: 0;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text-3, #9b9b9b);
  cursor: pointer;
}
.tracker__close:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}

/* 常驻任务头：标题 / 状态 / 模式 / 工作区 / 一行进度（不可折叠） */
.task-head {
  flex: none;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 8px 14px 10px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.task-head__row {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.task-head__title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 14px;
  font-weight: 600;
  line-height: 20px;
  color: var(--text, #ececec);
}
.task-head__badge {
  flex: none;
  padding: 1px 8px;
  border-radius: var(--radius-pill, 999px);
  font-size: 11px;
  font-weight: 600;
  line-height: 18px;
  white-space: nowrap;
}
.task-head__mode-toggle {
  flex: none;
  height: 22px;
  padding: 0 8px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-family: inherit;
  font-size: 11px;
  line-height: 20px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.task-head__mode-toggle:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.task-head__meta {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  font-size: 12px;
  line-height: 18px;
}
.task-head__mode {
  flex: none;
  color: var(--text-2, #b4b4b4);
}
.task-head__workspace {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  text-align: right;
  color: var(--text-3, #9b9b9b);
}
.task-head__progress-line {
  display: flex;
  align-items: center;
  gap: 8px;
}
.task-head__progress {
  flex: 1;
  margin-top: 0;
}
.task-head__pct {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.tracker__scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 4px 14px 20px;
  scrollbar-gutter: stable;
}

.tracker__hint {
  padding: 8px 0;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
.tracker__empty {
  padding: 24px 0;
  text-align: center;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}
.tracker__empty-sub {
  margin-top: 6px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  line-height: 1.6;
}

/* 导航：三层（概览/过程/证据）或经典六标签 */
.tabs {
  flex: none;
  display: flex;
  gap: 2px;
  padding: 0 10px;
  overflow-x: auto;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  scrollbar-width: none;
}
.tabs::-webkit-scrollbar {
  display: none;
}
.tab {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  flex: none;
  padding: 8px 8px 7px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
  cursor: pointer;
  transition: color 120ms ease, border-color 120ms ease;
}
.tab:hover {
  color: var(--text-2, #b4b4b4);
}
.tab[aria-selected='true'] {
  color: var(--text, #ececec);
  border-bottom-color: var(--accent, #ececec);
}
.tab:focus-visible {
  outline: 2px solid var(--st-done, #5b9bff);
  outline-offset: -2px;
  border-radius: var(--radius-sm, 6px);
}
.tab__count {
  padding: 0 5px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  font-size: 11px;
  line-height: 15px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.tab[aria-selected='true'] .tab__count {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}

/* 面板：首段不重复画顶部发丝线（tab 已有下边线） */
.panel {
  font-size: 13px;
  line-height: 20px;
}
.panel > .sect:first-child {
  border-top: 0;
  padding-top: 10px;
}

/* 操作区常驻面板底部（不随 tab 切换消失） */
.tracker__acts {
  flex: none;
  padding: 10px 14px 14px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: var(--bg, #212121);
}

/* 分区：标题 12px/600 + 顶部发丝线；内边距收紧 */
.sect {
  padding: 12px 0;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.sect__title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  margin: 0 0 8px;
  font-size: 12px;
  font-weight: 600;
  line-height: 18px;
  color: var(--text-3, #9b9b9b);
}
.sect__hint {
  font-size: 12px;
  font-weight: 400;
  color: var(--text-3, #9b9b9b);
}
.sect__note {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}

/* 键值表：单行栅格（16px 图标位 + 标签 + 值右对齐），长路径省略 */
.kv {
  display: flex;
  flex-direction: column;
  margin: 0;
}
.kv > div {
  display: grid;
  grid-template-columns: 16px minmax(52px, auto) minmax(0, 1fr);
  align-items: center;
  gap: 8px;
  min-width: 0;
  padding: 4px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.08));
}
.kv > div::before {
  content: '';
  display: block;
  width: 16px;
  height: 16px;
}
.kv > div:last-child {
  border-bottom: 0;
}
.kv__wide {
  grid-column: 1 / -1;
}
.kv dt {
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
}
.kv dd {
  margin: 0;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  text-align: right;
  font-size: 13px;
  line-height: 20px;
  color: var(--text, #ececec);
}
.mono {
  font-family: var(--font-mono);
  font-size: 12px;
}

/* 步骤统计：4 格数字 */
.stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 6px;
}
.stat {
  padding: 8px;
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
  text-align: center;
}
.stat b {
  display: block;
  font-size: 16px;
  font-weight: 600;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}
.stat span {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.stat.is-error b {
  color: var(--st-error, #ff5a47);
}

/* 关注聚合：只用真实问题；颜色 + 文案双通道，不只靠颜色 */
.attention {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.attention__item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 6px 9px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
  font-family: inherit;
  font-size: 13px;
  line-height: 20px;
  color: var(--text, #ececec);
  text-align: left;
  cursor: pointer;
}
.attention__item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
div.attention__item {
  cursor: default;
}
div.attention__item:hover {
  background: var(--surface, #262626);
}
.attention__item.is-error {
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 36%, transparent);
}
.attention__item.is-waiting {
  border-color: color-mix(in srgb, var(--st-waiting, #e3a72f) 36%, transparent);
}
.attention__dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-3, #9b9b9b);
}
.attention__item.is-error .attention__dot {
  background: var(--st-error, #ff5a47);
}
.attention__item.is-waiting .attention__dot {
  background: var(--st-waiting, #e3a72f);
}
.attention__label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.attention__count {
  flex: none;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--st-error, #ff5a47);
}
.attention__go {
  flex: none;
  font-size: 11px;
  color: var(--st-done, #5b9bff);
}

/* 进度：宽度由真实「已收口步数 / 总步数」得出 */
.progress {
  height: 4px;
  margin-top: 10px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.progress i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--accent, #ececec);
}

/* 预算：超限红条 */
.budget {
  height: 6px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-3, #303030);
  overflow: hidden;
}
.budget i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--accent, #ececec);
}
.budget.is-over i {
  background: var(--st-error, #ff5a47);
}
.alert {
  margin: 8px 0 0;
  padding: 8px 10px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  font-size: 12px;
  line-height: 1.5;
  color: var(--st-error, #ff5a47);
}
.warn {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--st-waiting, #e3a72f);
}

/* 产出文件列表 */
.files {
  margin: 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.file {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 8px;
  border: none;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  text-align: left;
  font-family: inherit;
  cursor: pointer;
}
.file:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.file__type {
  flex: none;
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 16px;
  color: var(--text-3, #9b9b9b);
  text-transform: lowercase;
}
.file__name {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text, #ececec);
}
.file__size {
  flex: none;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 上下文：技能 chip（真实 task.skills；空则 —）；值区右对齐但允许换行 */
.skills {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 4px;
  overflow: visible;
  white-space: normal;
}
.chip {
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  font-size: 12px;
  line-height: 18px;
  color: var(--text-2, #b4b4b4);
}

/* 验证段：按步骤的校验汇总（状态沿用既有状态色） */
.verify-steps {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.verify-step {
  padding: 7px 9px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
}
.verify-step.is-failed {
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 36%, transparent);
}
.verify-step.is-unverified {
  border-color: color-mix(in srgb, var(--st-waiting, #e3a72f) 36%, transparent);
}
.verify-step__head {
  display: flex;
  align-items: center;
  gap: 6px;
}
.verify-step__order {
  flex: none;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}
.verify-step__desc {
  min-width: 0;
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  color: var(--text, #ececec);
}
.verify-step__badge {
  flex: none;
  padding: 1px 6px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2, #2b2b2b);
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
}
.verify-step.is-verified .verify-step__badge {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}
.verify-step.is-failed .verify-step__badge {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.16));
  color: var(--st-error, #ff5a47);
}
.verify-step.is-unverified .verify-step__badge {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}
.verify-step__reason {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}
.verify-step.is-failed .verify-step__reason {
  color: var(--st-error, #ff5a47);
}
.verify-step.is-unverified .verify-step__reason {
  color: var(--st-waiting, #e3a72f);
}

/* 操作区 */
.acts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.act {
  height: 32px;
  padding: 0 12px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.act:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}
.act:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.act--danger {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
}
.act--danger:hover:not(:disabled) {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
}

/* ---- 事件 Trace（WB-5）：紧凑卡片，与右栏发丝线分区一致 ---- */
.trace-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.trace-bar__src {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
}
.trace-bar__btn {
  flex: none;
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--accent-text, var(--st-done, #5b9bff));
  cursor: pointer;
}
.trace-bar__btn:disabled {
  color: var(--text-3, #9b9b9b);
  cursor: default;
}

.trace-degraded {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 8px 10px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.14));
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-2, #b4b4b4);
}
.trace-degraded b {
  color: var(--st-waiting, #e3a72f);
  font-weight: 600;
}

.trace-fold {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  padding: 4px 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
  text-align: left;
  cursor: pointer;
}
.trace-fold__arrow {
  flex: none;
  color: var(--text-3, #9b9b9b);
  transition: transform 160ms ease;
}
.trace-fold__arrow.is-open {
  transform: rotate(90deg);
}
.trace-fold__meta {
  margin-left: auto;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.trace-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin-top: 6px;
}

.trace-item {
  border-radius: var(--radius-md, 8px);
}

/* 关注卡点击后的 1.2s 高亮（只做视觉提示，不改变数据） */
.trace-item.is-flash,
.trace-card.is-flash {
  animation: tracker-flash 1.2s ease;
}
@keyframes tracker-flash {
  0%,
  100% {
    box-shadow: 0 0 0 0 transparent;
  }
  12%,
  58% {
    box-shadow:
      0 0 0 2px var(--st-waiting, #e3a72f),
      0 0 0 4px var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  }
}

.trace-card {
  padding: 8px 10px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface, #262626);
}
.trace-card.is-failed,
.trace-card.is-denied {
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 36%, transparent);
}
.trace-card.is-warning {
  border-color: color-mix(in srgb, var(--st-waiting, #e3a72f) 36%, transparent);
}

.trace-card__head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.trace-card__dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: var(--text-3, #9b9b9b);
}
.trace-card.is-done .trace-card__dot {
  background: var(--st-done, #5b9bff);
}
.trace-card.is-running .trace-card__dot {
  background: var(--st-running, #2fd08a);
}
.trace-card.is-failed .trace-card__dot,
.trace-card.is-denied .trace-card__dot {
  background: var(--st-error, #ff5a47);
}
.trace-card.is-warning .trace-card__dot {
  background: var(--st-waiting, #e3a72f);
}
.trace-card.is-pending .trace-card__dot {
  background: var(--st-idle, #667c8d);
}

.trace-card__title {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  font-weight: 500;
  color: var(--text, #ececec);
}
.trace-card__badge {
  flex: none;
  margin-left: auto;
  padding: 1px 6px;
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2, #2b2b2b);
  font-size: 11px;
  color: var(--text-2, #b4b4b4);
}
.trace-card.is-done .trace-card__badge {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}
.trace-card.is-failed .trace-card__badge,
.trace-card.is-denied .trace-card__badge {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.16));
  color: var(--st-error, #ff5a47);
}
.trace-card.is-warning .trace-card__badge {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}
.trace-card__dur,
.trace-card__time {
  flex: none;
  font-size: 11px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.trace-card__sub {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}
/* R-11：校验原因沿用既有状态色（失败红 / 未验证黄），不新增色值 */
.trace-card.is-failed .trace-card__verify-reason {
  color: var(--st-error, #ff5a47);
}
.trace-card.is-warning .trace-card__verify-reason {
  color: var(--st-waiting, #e3a72f);
}
.trace-card__verify-refs dt {
  min-width: 52px;
}
.trace-card__refs {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin: 6px 0 0;
}
.trace-card__refs > div {
  display: flex;
  gap: 6px;
  min-width: 0;
  font-size: 11px;
}
.trace-card__refs dt {
  flex: none;
  color: var(--text-3, #9b9b9b);
}
.trace-card__refs dd {
  min-width: 0;
  margin: 0;
}
.trace-card__refs code {
  font-family: var(--font-mono);
  color: var(--text-2, #b4b4b4);
  overflow-wrap: anywhere;
}

.trace-more {
  align-self: flex-start;
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  font-size: 12px;
  color: var(--accent-text, var(--st-done, #5b9bff));
  cursor: pointer;
}
.trace-more:disabled {
  color: var(--text-3, #9b9b9b);
  cursor: default;
}

@media (max-width: 1319px) {
  .tracker {
    width: min(420px, 92vw);
  }
}

@media (prefers-reduced-motion: reduce) {
  .act,
  .progress i,
  .budget i,
  .file,
  .trace-item.is-flash,
  .trace-card.is-flash {
    transition: none;
    animation: none;
  }
}
</style>
