<script setup lang="ts">
/**
 * 本文件用途：工作台内联工具审批卡（Wave 1 Lane C）。
 * 依据：`contracts/ws/events.md` 5.10 tool_permission_request 与既有 ToolPermissionDialog 的按钮语义。
 * 主要责任：
 *   1. 在会话流末尾就地展示**当前任务**的待审批请求，不再用全屏模态遮罩打断阅读；
 *   2. 提供唯一的审批状态机：倒计时、排序、本地过期降级、回执、失败重试。
 *
 * 渲染已迁移到 React 适配器（`react/beui-host/adapters/InlineToolApprovalCards.tsx`，
 * 内部使用 beUI ToolApproval）；本组件只把请求整形为行并转发回调，不再写卡片 DOM，
 * 避免出现第二套状态源。
 *
 * 接线方式（重要，测试据此写）：
 * - 数据由父级（ConversationPanel）按 task_id 过滤后经 `requests` prop 传入，本组件不取数；
 * - 动作直接调用 task store（respondToolPermission / retryToolPermission），
 *   因此父级 ConversationPanel 保持只读（不写审批状态、不回执）；
 * - 倒计时到点只在本地把卡片降级为「已过期」只读（不写 store）；
 *   真正的过期收口仍由 store 的 expireToolPermission / 补拉负责。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
import {
  useTaskStore,
  type ToolPermissionDecision,
  type ToolPermissionRequest,
  type ToolPermissionStatus
} from '@/stores/task'
import type { InlineApprovalRow } from '@/react/beui-host/adapters/InlineToolApprovalCards'

const props = withDefaults(
  defineProps<{
    /** 当前任务的审批请求（父级按 task_id 过滤；可含 failed / expired） */
    requests?: ToolPermissionRequest[]
    /** 归属任务（回执时带上，避免不同任务的同名 request_id 串台） */
    task_id?: number | null
    /** 其他任务的待审批条数（只用于底部提示，不在此处操作） */
    other_tasks_count?: number
  }>(),
  {
    requests: () => [],
    task_id: null,
    other_tasks_count: 0
  }
)

const task_store = useTaskStore()

/** 每秒刷新一次：只驱动剩余秒数与本地过期降级，不轮询接口 */
const now = ref(Date.now())
let timer: number | null = null

const ACTIVE_STATUSES: ToolPermissionStatus[] = ['requested', 'submitting', 'failed']

/** 按过期时间升序（同一时刻按到达顺序），与服务端队列口径一致 */
const ordered = computed(() =>
  [...props.requests].sort(
    (a, b) => a.expires_at_ms - b.expires_at_ms || a.received_at - b.received_at
  )
)

/** 每条请求各自的剩余秒数（按服务端 expires_at 折算） */
function remaining(request: ToolPermissionRequest): number {
  const left = Math.ceil((request.expires_at_ms - now.value) / 1000)
  return Math.max(0, left)
}

/** 倒计时归零后本地降级为过期（只读，不改 store） */
function locally_expired(request: ToolPermissionRequest): boolean {
  if (request.status !== 'requested' && request.status !== 'failed') return false
  return remaining(request) <= 0
}

function display_status(request: ToolPermissionRequest): ToolPermissionStatus {
  return locally_expired(request) ? 'expired' : request.status
}

/** 命令优先；没有 command/code 时回退到参数 JSON 原文 */
function args_text(request: ToolPermissionRequest): string {
  const args = (request.args ?? {}) as Record<string, unknown>
  const raw = args.command ?? args.code
  if (typeof raw === 'string' && raw.trim()) return raw
  try {
    return JSON.stringify(args, null, 2)
  } catch {
    return String(args)
  }
}

function risk_label(raw_risk: unknown): string {
  const raw = String(raw_risk ?? '').trim()
  if (!raw) return '未标注'
  const map: Record<string, string> = {
    low: '低',
    medium: '中',
    high: '高',
    critical: '极高',
    dangerous: '危险'
  }
  return map[raw.toLowerCase()] ? `${map[raw.toLowerCase()]}（${raw}）` : raw
}

/** 活动（可操作或提交中）请求条数；本地已过期的计入过期数 */
const queue_count = computed(
  () =>
    ordered.value.filter(
      (item) => ACTIVE_STATUSES.includes(item.status) && !locally_expired(item)
    ).length
)
const expired_count = computed(() => ordered.value.length - queue_count.value)

/** 回执用 task_id：优先 props（父级即当前任务），回退请求自带 */
function task_id_of(request: ToolPermissionRequest): number {
  return props.task_id ?? request.task_id
}

async function decide(
  request: ToolPermissionRequest,
  decision: ToolPermissionDecision
): Promise<void> {
  // 只有 requested / failed 可提交；submitting 与终态、本地过期一律忽略（与全局弹窗一致）。
  if (request.status !== 'requested' && request.status !== 'failed') return
  if (locally_expired(request)) return
  // 不吞错：失败原因由 store 写回对应请求，卡片内展示并可重试。
  await task_store.respondToolPermission(request.request_id, decision, task_id_of(request))
}

async function retry(request: ToolPermissionRequest): Promise<void> {
  if (request.status !== 'failed') return
  await task_store.retryToolPermission(request.request_id, task_id_of(request))
}

/** 请求 → 适配器行：状态、剩余秒数、命令原文、风险文案都在 Vue 侧算好 */
const island_rows = computed<InlineApprovalRow[]>(() =>
  ordered.value.map((item) => ({
    request_id: item.request_id,
    tool: item.tool || 'tool',
    status: display_status(item),
    args_text: args_text(item),
    workspace: item.workspace_path || '',
    risk: risk_label(item.risk),
    remaining_seconds: remaining(item),
    reason: item.reason || '',
    error: item.error || ''
  }))
)

function on_decide(request_id: string, decision: ToolPermissionDecision): void {
  const request = props.requests.find((item) => item.request_id === request_id)
  if (request) void decide(request, decision)
}

function on_retry(request_id: string): void {
  const request = props.requests.find((item) => item.request_id === request_id)
  if (request) void retry(request)
}

/** 稳定 loader：ReactIsland 只在挂载时 import 一次，切任务不重复加载 */
const load_inline_approvals = () =>
  import('@/react/beui-host/adapters/InlineToolApprovalCards')

const island_props = computed(() => ({
  rows: island_rows.value,
  queue_count: queue_count.value,
  expired_count: expired_count.value,
  other_tasks_count: props.other_tasks_count,
  on_decide,
  on_retry
}))

function tick(): void {
  now.value = Date.now()
}

onMounted(() => {
  timer = window.setInterval(tick, 1000)
})

onBeforeUnmount(() => {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
})
</script>

<template>
  <ReactIsland
    v-if="island_rows.length"
    :module="load_inline_approvals"
    :component-props="island_props"
  />
</template>
