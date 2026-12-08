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
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { format_time_hm } from '@/utils/format'
import { useStreamFollow } from '@/composables/useStreamFollow'
import TaskCard from './TaskCard.vue'
import { buildTurnIndex } from '@/stores/sessionCards'
import { steered_badge_text } from '@/stores/messageQueue'
import { useTaskStore, type ToolPermissionRequest } from '@/stores/task'
import { useEventTraceStore } from '@/stores/eventTrace'
import type { TaskStepVerification } from '@/api/task'
import ToolCallCard from './ToolCallCard.vue'
import InlineToolApproval from './InlineToolApproval.vue'
import InlinePlanCard from './InlinePlanCard.vue'
import ThinkingChain from './ThinkingChain.vue'
import { buildThinkingChain } from './thinkingChainMapper'
import { verification_index_from_events } from './verification'
import type { ThinkingStep } from './thinkingChain.types'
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
    stop_error: ''
  }
)

/** SE-5：任务卡「查看详情」→ 父级打开抽屉（query ?task=）；停止/重试转发给父级（真实回执在父级） */
const emit = defineEmits<{
  'open-task': [task_id: number]
  stop: []
  retry: []
  pause: []
  resume: []
}>()

/**
 * R-11：写后校验证据（只读既有 canonical verification_result 事件，不新增 WS/契约）。
 * Dashboard（WB-5）已按当前任务加载事件；这里只按 step_order 关联到工具卡，
 * 事件未加载/接口降级时 map 为空 → 工具卡整块不渲染（不影响既有时间线）。
 */
const event_trace = useEventTraceStore()
const verification_by_step = computed(() =>
  verification_index_from_events(event_trace.state_of(props.header?.id ?? null).events)
)
function tool_verification(step: WorkbenchStep): TaskStepVerification | null {
  return verification_by_step.value.get(step.step_order) ?? null
}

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

/** 展示用步骤：思考已结束时，把数据仍标为 active 的步骤按「已完成」渲染 */
const display_steps = computed(() => {
  if (is_thinking.value) return thinking.value.steps
  const finish = (step: ThinkingStep): ThinkingStep => {
    const children = step.children?.map(finish)
    if (step.status !== 'active') {
      return children ? { ...step, children } : step
    }
    return {
      ...step,
      status: 'completed',
      icon: 'check-circle',
      ...(children ? { children } : {})
    }
  }
  return thinking.value.steps.map(finish)
})

/** 有思考步骤可展示 */
const has_thinking = computed(() => thinking.value.steps.length > 0)

/** 工具卡整组折叠（默认展开；每张卡自身仍可折叠） */
const tools_open = ref(true)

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

/** 审批徽标文案（与 ToolPermissionDialog 同口径，只读） */
function approval_label(status: string): string {
  switch (status) {
    case 'submitting':
      return '审批提交中'
    case 'failed':
      return '审批提交失败'
    case 'approved':
      return '审批已允许'
    case 'denied':
      return '审批已拒绝'
    case 'expired':
      return '审批已过期'
    default:
      return '待审批'
  }
}

/** 阶段标签（真实任务状态驱动，不编造） */
const phase_label = computed(() => {
  const status = String(props.header?.status ?? '')
  if (status === 'planning') return '正在规划'
  if (status === 'retrying') return '正在重试'
  return ''
})

/** 有失败步骤：失败必须在会话流里露出来（不折进思考链） */
const failed_step = computed(() =>
  props.steps.find((s) => ['error', 'failed'].includes(String(s.status))) ?? null
)

/** 任务级错误：错误根因外露（硬禁止第 3 条） */
const task_error = computed(() => {
  if (!props.header) return ''
  if (!['error', 'failed'].includes(String(props.header.status))) return ''
  return props.header.error_message || ''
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

/* ------------------------------ 富文本（仅 **加粗**） ------------------------------ */

interface RichSeg {
  text: string
  bold: boolean
}

/** 把消息按空行分段；段内把 **xx** 解析为加粗（不引入 Markdown 渲染器，也不 v-html） */
function rich_blocks(content: string): RichSeg[][] {
  return String(content ?? '')
    .split(/\n{2,}/)
    .map((block) =>
      block
        .split(/(\*\*[^*]+\*\*)/g)
        .filter((part) => part.length > 0)
        .map((part) =>
          part.startsWith('**') && part.endsWith('**')
            ? { text: part.slice(2, -2), bold: true }
            : { text: part, bold: false }
        )
    )
}

/** 复制消息（真实剪贴板；失败可见提示） */
async function copy_message(content: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(content)
    ElMessage.success('已复制')
  } catch {
    ElMessage.error('复制失败，请手动选择文本')
  }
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

/** SE-5：把滚动容器暴露给 Dashboard 的 useTurnNav（不在本组件内另建导航实现） */
defineExpose({ scroll_el: () => stream_ref.value })
</script>

<template>
  <section class="conv">
    <!-- 加载 / 失败 可见状态 -->
    <div v-if="loading" class="conv__state">加载任务详情中…</div>
    <div v-else-if="error" class="conv__state is-error">加载失败：{{ error }}</div>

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
            @open-drawer="emit('open-task', $event)"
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
            <ThinkingChain
              v-if="has_thinking"
              :steps="display_steps"
              :is_thinking="is_thinking"
              :duration="thinking.duration"
              :phase_label="phase_label"
            />
            <div v-if="tool_cards.length" class="process__tools" :class="{ 'is-collapsed': !tools_open }">
              <button type="button" class="process__tools-head" :aria-expanded="tools_open" @click="tools_open = !tools_open">
                <svg class="process__tools-chevron" :class="{ 'is-open': tools_open }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m9 6 6 6-6 6" /></svg>
                执行工具 {{ tool_cards.length }} 次
              </button>
              <div v-show="tools_open" class="process__tools-body">
              <div v-for="card in tool_cards" :key="card.step.id" class="process__tool">
                <span
                  v-if="card.approval"
                  class="conv__approval"
                  :class="`is-${card.approval.status}`"
                  data-v2a1-approval-badge
                >
                  {{ approval_label(card.approval.status) }}
                </span>
                <ToolCallCard
                  :tool="card.step.tool_used"
                  :description="card.step.description"
                  :status="card.step.status"
                  :duration_ms="card.step.duration_ms"
                  :progress="live_step_order === card.step.step_order ? live_progress : null"
                  :step_order="card.step.step_order"
                  :total_steps="steps.length"
                  :tags="card.step.tags"
                  :input_params="card.step.input_params"
                  :output_result="card.step.output_result"
                  :verification="tool_verification(card.step)"
                />
              </div>
              </div>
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
            <div class="acts">
              <span class="acts__time">{{ format_time_hm(m.created_at) }}</span>
              <button type="button" class="act" aria-label="复制这条消息" title="复制" @click="copy_message(m.content)">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="9" y="9" width="11" height="11" rx="2" />
                  <path d="M5 15V5a2 2 0 0 1 2-2h10" />
                </svg>
              </button>
            </div>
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
              <p v-for="(block, bi) in rich_blocks(m.content)" :key="bi" class="rich__block">
                <span
                  v-for="(seg, si) in block"
                  :key="si"
                  :class="{ 'rich__bold': seg.bold }"
                >{{ seg.text }}</span>
              </p>
            </div>
            <div class="acts acts--left">
              <button type="button" class="act" aria-label="复制这条回复" title="复制" @click="copy_message(m.content)">
                <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">
                  <rect x="9" y="9" width="11" height="11" rx="2" />
                  <path d="M5 15V5a2 2 0 0 1 2-2h10" />
                </svg>
              </button>
            </div>
          </div>
        </template>

        <!-- 任务进行中（尚无助手消息）时，过程与工具卡落在流末尾 -->
        <div v-if="header && first_assistant_index === -1" class="process">
          <ThinkingChain
            v-if="has_thinking"
            :steps="display_steps"
            :is_thinking="is_thinking"
            :duration="thinking.duration"
            :phase_label="phase_label"
          />
          <div v-if="tool_cards.length" class="process__tools" :class="{ 'is-collapsed': !tools_open }">
            <button type="button" class="process__tools-head" :aria-expanded="tools_open" @click="tools_open = !tools_open">
              <svg class="process__tools-chevron" :class="{ 'is-open': tools_open }" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="m9 6 6 6-6 6" /></svg>
              执行工具 {{ tool_cards.length }} 次
            </button>
            <div v-show="tools_open" class="process__tools-body">
            <div v-for="card in tool_cards" :key="card.step.id" class="process__tool">
              <span
                v-if="card.approval"
                class="conv__approval"
                :class="`is-${card.approval.status}`"
                data-v2a1-approval-badge
              >
                {{ approval_label(card.approval.status) }}
              </span>
              <ToolCallCard
                :tool="card.step.tool_used"
                :description="card.step.description"
                :status="card.step.status"
                :duration_ms="card.step.duration_ms"
                :progress="live_step_order === card.step.step_order ? live_progress : null"
                :step_order="card.step.step_order"
                :total_steps="steps.length"
                :tags="card.step.tags"
                :input_params="card.step.input_params"
                :output_result="card.step.output_result"
                :verification="tool_verification(card.step)"
              />
            </div>
            </div>
          </div>

          <!-- 思考中：三个 6px 圆点（clone 形体） -->
          <div v-if="is_thinking" class="thinking" aria-label="Agent 正在思考">
            <span class="thinking__dot" />
            <span class="thinking__dot" />
            <span class="thinking__dot" />
          </div>

          <p v-if="!has_thinking && !tool_steps.length" class="conv__hint">
            {{ header.status === 'created' ? '任务已创建，等待开始执行。' : '尚无执行步骤。plan 模式下将推送计划审核事件，确认后在此展示。' }}
          </p>
        </div>

        <!-- L1 结论（TaskDetail.result_summary；没有 assistant 消息时作为 Agent 结论） -->
        <div v-if="conclusion_visible" class="conclusion">
          <div class="conclusion__label">结论</div>
          <div class="rich">
            <p v-for="(block, bi) in rich_blocks(String(header?.result_summary))" :key="bi" class="rich__block">
              <span
                v-for="(seg, si) in block"
                :key="si"
                :class="{ 'rich__bold': seg.bold }"
              >{{ seg.text }}</span>
            </p>
          </div>
        </div>

        <!-- 失败原因：不折叠、不外藏 -->
        <div v-if="task_error" class="failure">
          <div class="failure__label">失败原因</div>
          <p class="failure__text">{{ task_error }}</p>
        </div>
        <div v-else-if="failed_step" class="failure">
          <div class="failure__label">失败步骤</div>
          <p class="failure__text">
            步骤 {{ failed_step.step_order }} · {{ failed_step.tool_used || '工具' }}：
            {{ failed_step.output_result || failed_step.description }}
          </p>
        </div>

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
  padding: 16px 20px;
  font-size: 14px;
  color: var(--text-3, #9b9b9b);
}
.conv__state.is-error {
  color: var(--st-error, #ff5a47);
}
.conv__empty {
  padding: 40px 16px;
  text-align: center;
  font-size: 14px;
  color: var(--text-3, #9b9b9b);
}

/* 滚动壳只管滚，内容层负责排布 —— 智能跟随盯的是内容层的高度 */
.stream {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-gutter: stable;
  padding: 24px 20px 12px;
}

.stream__inner {
  display: flex;
  flex-direction: column;
  gap: 24px;
  max-width: var(--content-w, 768px);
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

/* 用户：右对齐 + 24px 圆角气泡（留白略收，气泡贴住操作行） */
.msg--user {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
}
.bubble {
  max-width: min(80%, 640px);
  padding: 10px 16px;
  border: 1px solid color-mix(in srgb, var(--text) 6%, transparent);
  border-radius: 24px;
  background: var(--surface-3, #303030);
  font-size: 16px;
  line-height: 24px;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* Agent：无气泡，16 / 28，行长收在 44em 内，段落间距 16 */
.msg--agent {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
}
.rich {
  width: 100%;
  font-size: 16px;
  line-height: 28px;
  color: var(--text, #ececec);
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
  margin-top: 16px;
}
.rich__bold {
  font-weight: 600;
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
  border-radius: 6px;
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
   与正文同一行长（44em），工具卡不会比回答更宽 */
.process {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-width: 44em;
  margin-block: -2px;
}
.process__tools {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.process__tools-head {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  align-self: flex-start;
  padding: 3px 8px;
  margin-left: -2px;
  border: none;
  border-radius: 7px;
  background: transparent;
  color: var(--text-3, #9b9b9b);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.process__tools-head:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.08));
  color: var(--text-2, #b4b4b4);
}
.process__tools-head:focus-visible {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}
.process__tools-chevron {
  transition: transform 160ms ease;
}
.process__tools-chevron.is-open {
  transform: rotate(90deg);
}
.process__tools-body {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

/* V2-A1：工具卡审批徽标（只读展示，映射不到不渲染） */
.process__tool {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.conv__approval {
  align-self: flex-start;
  padding: 1px 8px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--st-waiting, #e3a72f) 42%, transparent);
  color: var(--st-waiting, #e3a72f);
  font-size: 11px;
  line-height: 1.6;
}
.conv__approval.is-failed,
.conv__approval.is-expired {
  color: var(--st-error, #ff5a47);
  border-color: color-mix(in srgb, var(--st-error, #ff5a47) 42%, transparent);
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
  padding: 14px 16px;
  border-radius: var(--radius-lg, 12px);
  background: var(--surface, #262626);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.conclusion__label {
  margin-bottom: 6px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}

.failure {
  padding: 12px 14px;
  border-radius: var(--radius-lg, 12px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  border: 1px solid color-mix(in srgb, var(--st-error, #ff5a47) 38%, transparent);
}
.failure__label {
  font-size: 12px;
  font-weight: 600;
  color: var(--st-error, #ff5a47);
}
.failure__text {
  margin: 4px 0 0;
  font-size: 14px;
  line-height: 1.6;
  color: var(--text, #ececec);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

/* 任务边界卡片（P4.5）：一行说清「第几轮 · 任务标题 · 状态 · 开始时间」 */
.task-card {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  padding: 8px 12px;
  border-radius: var(--radius-lg, 12px);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface-2, rgba(255, 255, 255, 0.04));
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
/* 当前轮：描边提亮，明确「正在聊的是这一轮」 */
.task-card.is-current {
  border-color: color-mix(in srgb, var(--accent, #4f7cff) 42%, transparent);
  background: var(--accent-tint, rgba(79, 124, 255, 0.1));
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
  color: var(--accent, #4f7cff);
  text-decoration: none;
}
.task-card__link:hover {
  text-decoration: underline;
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
  padding: 0 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-elevated, #303030);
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

@media (prefers-reduced-motion: reduce) {
  .is-new,
  .thinking__dot {
    animation: none;
  }
  .process__tools-head,
  .process__tools-chevron,
  .jump-latest {
    transition: none;
  }
}
</style>
