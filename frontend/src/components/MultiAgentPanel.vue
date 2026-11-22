<script setup lang="ts">
/**
 * 本文件用途：**多 Agent 并发状态面板**（P2/T27 动作①②③）。
 *
 * 依据契约（**只读消费，不改任何 WS 事件字段**）：
 *   - contracts/ws/events.md 5.1 `agent_status`（agent_id/agent_name/status/task_id/message）
 *   - contracts/ws/events.md 5.2 `task_progress`（task_id/agent_id/progress/step_description）
 *   - contracts/openapi/java-api.yaml `GET /api/v1/agents/status`（Java 直连 Redis 的全量快照）
 *   - contracts/openapi/java-api.yaml 第七节 task（`GET /api/v1/tasks`、`GET /api/v1/tasks/{id}`）
 *
 * 主要责任（对应 T27【动作】）：
 *   ① 按 `parent_task_id` 分组展示子任务并发进度；
 *   ② 每个 worker 一行状态（idle/running/waiting_input/error/done）；
 *   ③ 父任务显示汇总进度。
 *
 * 数据来源与刷新策略
 * ------------------
 * - **实时状态**（状态 / 进度 / 当前步骤）来自 `useAgentStore().realtime_status`：
 *   该表由既有链路填充（WS `agent_status` / `task_progress` 增量 + 重连后 `agents/status` 全量恢复），
 *   故本组件**不需要**自己订阅 WebSocket —— 只把它作为 computed 依赖，即可随事件**自动重渲染**。
 * - **父子结构**（`parent_task_id`）只能从任务详情取得（列表项不含该字段），
 *   故结构按 `refresh_ms` 周期刷新，并支持手动刷新。
 * - **数据窗口**：优先取「运行中」任务；再补取最近任务，使**刚结束**的多 Agent 任务
 *   仍能在面板停留（否则子任务秒级完成时，面板会瞬间回到空态，用户看不到结果）。
 *   最终只展示最近 {@link MAX_GROUPS} 组父任务，避免历史堆积。
 *
 * 边界
 * ----
 * - 不新增后端接口（T27 约束）：仅使用已冻结的 `GET /api/v1/tasks` 与 `GET /api/v1/tasks/{id}`。
 * - 不修改 `ws/client.ts` / `api/request.ts` / `stores/**`。
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import * as taskApi from '@/api/task'
import type { TaskDetail } from '@/api/task'
import { useAgentStore } from '@/stores/agent'
import {
  filter_events_by_agent,
  project_trace,
  trace_attention_count,
  useEventTraceStore,
  type TraceItem
} from '@/stores/eventTrace'
import { RUNNING_TASK_STATUSES } from '@/stores/task'
import { TASK_STATUS_TO_AGENT } from '@/utils/status'
import ProgressBar from '@/components/ProgressBar.vue'
import StatusDot from '@/components/StatusDot.vue'
import ToolCallCard from '@/components/workbench/ToolCallCard.vue'

const props = withDefaults(
  defineProps<{
    /** 面板标题 */
    title?: string
    /** 父子结构自动刷新间隔（毫秒）；0 表示不自动刷新 */
    refresh_ms?: number
    /** 单次最多拉取多少个任务详情（防止并发请求过多） */
    max_details?: number
  }>(),
  {
    title: '多 Agent 并发状态',
    refresh_ms: 15000,
    max_details: 24
  }
)

const agent_store = useAgentStore()

/** 面板最多展示的父任务组数（只保留最近的几组，避免历史堆积） */
const MAX_GROUPS = 3

/** 一个 worker 的展示行 */
interface WorkerRow {
  task_id: number
  agent_id: number
  agent_name: string
  /** Agent 五态：idle/running/waiting_input/error/done */
  status: string
  /** 任务态（executing 等），用于展示与排错 */
  task_status: string
  progress: number
  /** 当前步骤描述（来自 task_progress.message） */
  step_text: string
  steps_done: number
  steps_total: number
}

/** 一个父任务分组 */
interface ParentGroup {
  parent_task_id: number
  parent_title: string
  parent_status: string
  workers: WorkerRow[]
  /** 汇总进度 = 各 worker 进度均值 */
  progress: number
  /** 各状态 worker 计数 */
  status_counts: Record<string, number>
}

/* ---------------------------------- state --------------------------------- */
/** 运行中任务详情（父子结构的**原始**来源；展示层由 computed 派生以保证响应式） */
const running_details = ref<TaskDetail[]>([])
const loading = ref(false)
const error_message = ref('')
const last_refresh_at = ref<Date | null>(null)
let timer: ReturnType<typeof setInterval> | null = null

/* --------------------------------- helpers -------------------------------- */

/** 取某 worker 的实时快照（要求 task_id 对得上，避免 Agent 换了任务后串台） */
function realtime_of(task: TaskDetail) {
  const rt = agent_store.realtime_status[task.agent_id]
  if (!rt) return null
  if (rt.task_id !== null && rt.task_id !== task.id) return null
  return rt
}

/** 步骤完成数（steps 里状态为 done 的数量） */
function steps_progress(task: TaskDetail): { done: number; total: number } {
  const steps = task.steps ?? []
  const done = steps.filter((s) => s.status === 'done').length
  return { done, total: steps.length }
}

/** 构造一个 worker 行（实时表优先，缺失时按任务态与步骤降级） */
function to_worker(task: TaskDetail): WorkerRow {
  const rt = realtime_of(task)
  const { done, total } = steps_progress(task)

  const fallback_status = TASK_STATUS_TO_AGENT[String(task.status)] ?? 'idle'
  const status = rt?.status ?? fallback_status

  // 进度：优先实时表；否则按步骤完成比例；再否则按任务态粗估
  let progress = rt?.progress ?? 0
  if (!rt) {
    if (total > 0) progress = Math.round((done / total) * 100)
    else if (task.status === 'done') progress = 100
  }

  return {
    task_id: task.id,
    agent_id: task.agent_id,
    agent_name: rt?.name || agent_store.agentNameMap[task.agent_id] || `Agent #${task.agent_id}`,
    status: String(status),
    task_status: String(task.status),
    progress,
    step_text: rt?.message || (total > 0 ? `步骤 ${done}/${total}` : ''),
    steps_done: done,
    steps_total: total
  }
}

/* -------------------------------- computed -------------------------------- */

/**
 * 按 `parent_task_id` 分组。
 *
 * 只展示**真正的多 Agent 任务**（父任务下有 ≥1 个子任务），避免与任务列表重复；
 * 子任务用 `parent_task_id` 归组，父任务详情缺失（如已结束）时降级为 `父任务 #id`。
 */
/**
 * 解析任务的父任务 ID。
 * 仅当 parent_task_id 为有限数字时视为「子任务归属」；null / undefined / 非法值（NaN）
 * 一律视为顶层任务，避免产生 NaN 分组键（Vue 会告警 "VNode created with invalid key"）。
 */
function parent_id_of(task: TaskDetail): number | null {
  const raw = task.parent_task_id
  if (raw === null || raw === undefined) return null
  const pid = Number(raw)
  return Number.isFinite(pid) ? pid : null
}

const groups = computed<ParentGroup[]>(() => {
  const children = running_details.value
    .map((task) => ({ task, pid: parent_id_of(task) }))
    .filter((item): item is { task: TaskDetail; pid: number } => item.pid !== null)
  const parents = new Map(
    running_details.value.filter((d) => parent_id_of(d) === null).map((d) => [d.id, d])
  )

  const bucket = new Map<number, ParentGroup>()
  for (const { task: child, pid } of children) {
    let group = bucket.get(pid)
    if (!group) {
      const parent = parents.get(pid)
      group = {
        parent_task_id: pid,
        parent_title: parent?.title || `父任务 #${pid}`,
        parent_status: String(parent?.status ?? 'executing'),
        workers: [],
        progress: 0,
        status_counts: {}
      }
      bucket.set(pid, group)
    }
    group.workers.push(to_worker(child))
  }

  const list = [...bucket.values()]
  for (const group of list) {
    const total = group.workers.reduce((sum, w) => sum + w.progress, 0)
    group.progress = group.workers.length ? Math.round(total / group.workers.length) : 0
    for (const w of group.workers) {
      group.status_counts[w.status] = (group.status_counts[w.status] ?? 0) + 1
    }
    group.workers.sort((a, b) => a.task_id - b.task_id)
  }
  // 最近的父任务排在前面，只保留 MAX_GROUPS 组
  return list.sort((a, b) => b.parent_task_id - a.parent_task_id).slice(0, MAX_GROUPS)
})

/** 全部 worker 数（用于副标题） */
const worker_total = computed(() => groups.value.reduce((sum, g) => sum + g.workers.length, 0))
/** 正在执行的 worker 数 */
const running_workers = computed(
  () => groups.value.flatMap((g) => g.workers).filter((w) => w.status === 'running').length
)

/* --------------------- Worker 事件 Trace 下钻（WB-5 v1） --------------------- */
/**
 * 选中 worker 后按 task_id 读取其 canonical 事件（同一 eventTrace store，互不覆盖主任务），
 * 下钻展示该子任务的工具 trace。父分组/状态仍由上面的 groups 决定，不改选中/控制语义；
 * 本版不提供发消息/停止/Worktree（W-D9 / WB-6 后另卡）。
 */
const event_trace = useEventTraceStore()
const selected_worker_id = ref<number | null>(null)

const selected_detail = computed<TaskDetail | null>(
  () => running_details.value.find((task) => task.id === selected_worker_id.value) ?? null
)
const selected_worker = computed<WorkerRow | null>(() => {
  if (selected_worker_id.value == null) return null
  for (const group of groups.value) {
    const row = group.workers.find((worker) => worker.task_id === selected_worker_id.value)
    if (row) return row
  }
  return null
})
const selected_state = computed(() => event_trace.state_of(selected_worker_id.value))
const selected_trace = computed<TraceItem[]>(() => {
  if (selected_worker_id.value == null) return []
  // 事件带 agent_id 时按 worker 的 agent 过滤（无归属的事件保留，不丢证据）
  const events = filter_events_by_agent(
    selected_state.value.events,
    selected_worker.value?.agent_id ?? null
  )
  return project_trace(events, selected_detail.value?.steps ?? [])
})
const selected_attention = computed(() => trace_attention_count(selected_trace.value))

function toggle_worker_trace(row: unknown): void {
  const task_id = Number((row as { task_id?: unknown } | null)?.task_id)
  if (!Number.isFinite(task_id) || task_id <= 0) return
  if (selected_worker_id.value === task_id) {
    selected_worker_id.value = null
    return
  }
  selected_worker_id.value = task_id
  void event_trace.load(task_id)
}

function close_worker_trace(): void {
  selected_worker_id.value = null
}

function refresh_worker_trace(): void {
  if (selected_worker_id.value != null) void event_trace.refresh(selected_worker_id.value)
}

function load_more_worker_trace(): void {
  if (selected_worker_id.value != null) void event_trace.load_more(selected_worker_id.value)
}

/** 工具卡 UI 状态（沿用 ToolCallCard 口径；失败/拦截外露不折叠） */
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

function fmt_trace_duration(ms: number | null): string {
  if (ms == null || !Number.isFinite(ms)) return ''
  if (ms < 1000) return `${Math.round(ms)} ms`
  return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`
}

/** 结构刷新后 worker 消失（任务被清理/换页）→ 自动收起其 trace，避免悬挂面板 */
watch(groups, (list) => {
  if (selected_worker_id.value == null) return
  const exists = list.some((group) =>
    group.workers.some((worker) => worker.task_id === selected_worker_id.value)
  )
  if (!exists) selected_worker_id.value = null
})

/** WS 重连成功：已展开的 worker trace 按 cursor 续拉一次（事件接口恢复后自动补页） */
watch(
  () => agent_store.realtime_connected,
  (connected, previous) => {
    if (!connected || previous === connected) return
    if (selected_worker_id.value != null) {
      void event_trace.load(selected_worker_id.value, { force: true })
    }
  }
)

/* --------------------------------- actions -------------------------------- */

/** 拉取运行中任务详情，重建父子结构 */
async function load_structure(): Promise<void> {
  loading.value = true
  error_message.value = ''
  try {
    // ① 运行中任务优先：保证正在跑的多 Agent 任务永远可见
    const running_pages = await Promise.all(
      RUNNING_TASK_STATUSES.map((status) =>
        taskApi.listTasks({ page: 1, size: 50, status }).catch(() => null)
      )
    )
    const running_ids = running_pages
      .filter((p): p is NonNullable<typeof p> => p !== null)
      .flatMap((p) => p.records.map((t) => t.id))

    // ② 补最近任务：子任务可能在数秒内完成，若只查「运行中」，
    //    面板会在用户刚点完拆解后立刻回到空态，看不到任何结果。
    const recent_page = await taskApi.listTasks({ page: 1, size: 50 }).catch(() => null)
    const recent_ids = recent_page?.records.map((t) => t.id) ?? []

    const ids = [...new Set([...running_ids, ...recent_ids])].slice(0, props.max_details)

    if (ids.length === 0) {
      running_details.value = []
      return
    }

    const details = await Promise.all(ids.map((id) => taskApi.getTask(id).catch(() => null)))
    running_details.value = details.filter((d): d is TaskDetail => d !== null)
    last_refresh_at.value = new Date()
  } catch (error) {
    error_message.value = error instanceof Error ? error.message : '加载多 Agent 状态失败'
  } finally {
    loading.value = false
  }
}

/** 手动刷新 */
async function handle_refresh(): Promise<void> {
  await load_structure()
}

/* ------------------------------- lifecycle -------------------------------- */

onMounted(async () => {
  // 实时状态表由既有链路填充；此处补一次全量快照，保证首次进入页面就有数据
  if (agent_store.realtimeList.length === 0) {
    await agent_store.fetchRealtimeStatus().catch(() => undefined)
  }
  if (agent_store.agents.length === 0) {
    await agent_store.fetchAgents({ page: 1, size: 100 }).catch(() => undefined)
  }
  await load_structure()
  if (props.refresh_ms > 0) {
    timer = setInterval(() => void load_structure(), props.refresh_ms)
  }
})

onUnmounted(() => {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
})

/** 供父组件在「刚发起拆解」后立即刷新，无需等下一个 refresh_ms 周期 */
defineExpose({ refresh: load_structure })
</script>

<template>
  <section class="verbot-card multi-agent">
    <div class="multi-agent__head">
      <div>
        <h3 class="multi-agent__title">{{ title }}</h3>
        <p class="multi-agent__subtitle">
          <template v-if="worker_total > 0">
            {{ groups.length }} 个父任务 · {{ worker_total }} 个 worker（执行中 {{ running_workers }}）
          </template>
          <template v-else>暂无并发子任务</template>
          <span
            class="multi-agent__channel"
            :class="agent_store.realtime_connected ? 'is-online' : 'is-offline'"
          >
            {{ agent_store.realtime_connected ? '实时通道在线' : '实时通道离线' }}
          </span>
        </p>
      </div>
      <el-button size="small" :loading="loading" @click="handle_refresh">刷新</el-button>
    </div>

    <el-alert
      v-if="error_message"
      type="error"
      :closable="false"
      :title="`加载失败：${error_message}`"
    />

    <!-- 空态：紧凑一行（原来 el-empty 占 ~300px，浪费大量纵向空间） -->
    <EmptyState
      v-else-if="groups.length === 0 && !loading"
      size="sm"
      mark="⌘"
      title="暂无并发子任务"
      desc="打开任务详情抽屉点「拆解执行」即可让多个 Agent 并行"
    />

    <!-- 分组：一个父任务一块，块内每个 worker 一行 -->
    <div v-else class="multi-agent__groups">
      <div v-for="group in groups" :key="group.parent_task_id" class="multi-agent__group">
        <!-- ③ 父任务汇总进度 -->
        <div class="multi-agent__parent">
          <div class="multi-agent__parent-line">
            <span class="multi-agent__parent-title">{{ group.parent_title }}</span>
            <StatusDot :status="group.parent_status" show_text />
            <span class="multi-agent__counts">
              <span v-for="(count, st) in group.status_counts" :key="st" class="multi-agent__count">
                {{ st }} × {{ count }}
              </span>
            </span>
          </div>
          <ProgressBar :progress="group.progress" :status="group.parent_status" />
        </div>

        <!-- ② 每个 worker 一行 -->
        <el-table :data="group.workers" size="small" class="multi-agent__workers">
          <el-table-column label="Worker" min-width="150">
            <template #default="{ row }">
              <span class="multi-agent__worker-name">{{ row.agent_name }}</span>
              <span class="multi-agent__worker-id">#{{ row.task_id }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="120">
            <template #default="{ row }">
              <StatusDot :status="row.status" show_text />
            </template>
          </el-table-column>
          <el-table-column label="进度" width="200">
            <template #default="{ row }">
              <ProgressBar :progress="row.progress" :status="row.status" />
            </template>
          </el-table-column>
          <el-table-column label="当前步骤" min-width="200">
            <template #default="{ row }">
              <span class="multi-agent__step">{{ row.step_text || '—' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="Trace" width="112">
            <template #default="{ row }">
              <el-button
                size="small"
                text
                type="primary"
                data-wb5-worker-trace-toggle
                @click="toggle_worker_trace(row)"
              >{{ selected_worker_id === row.task_id ? '收起' : '查看 Trace' }}</el-button>
            </template>
          </el-table-column>
        </el-table>

        <!-- 选中 worker：按 task_id 下钻其事件/工具 trace（事件 API 不可用时显示降级，不影响父面板） -->
        <div
          v-if="selected_worker_id != null && group.workers.some((w) => w.task_id === selected_worker_id)"
          class="worker-trace"
          data-wb5-worker-trace
        >
          <header class="worker-trace__head">
            <span class="worker-trace__title">Worker #{{ selected_worker_id }} · 事件 Trace</span>
            <span v-if="selected_worker" class="worker-trace__agent">{{ selected_worker.agent_name }}</span>
            <span v-if="selected_state.loaded_once" class="worker-trace__count">
              {{ selected_trace.length }} 条
              <template v-if="selected_attention > 0"> · {{ selected_attention }} 需注意</template>
            </span>
            <button
              type="button"
              class="worker-trace__btn"
              :disabled="selected_state.loading"
              @click="refresh_worker_trace"
            >{{ selected_state.loading ? '加载中…' : '刷新' }}</button>
            <button type="button" class="worker-trace__btn" @click="close_worker_trace">收起</button>
          </header>

          <div v-if="selected_state.degraded" class="worker-trace__degraded" data-wb5-worker-degraded>
            事件接口不可用，已降级：{{ selected_state.error || '无法读取 canonical 事件' }}。
            该 worker 的工具 trace 暂以任务步骤 / 实时状态为准，聊天与执行不受影响。
          </div>
          <p
            v-if="!selected_state.degraded && !selected_state.loaded_once && selected_state.loading"
            class="worker-trace__empty"
          >正在加载 worker 事件…</p>
          <p
            v-if="!selected_state.degraded && selected_state.loaded_once && !selected_trace.length"
            class="worker-trace__empty"
          >该 worker 暂无 canonical 事件（不生成占位事件）。</p>

          <template v-if="selected_trace.length">
            <div class="worker-trace__list">
              <template v-for="item in selected_trace" :key="item.key">
                <ToolCallCard
                  v-if="item.kind === 'tool'"
                  :tool="item.tool || '工具'"
                  :description="item.subtitle"
                  :status="tool_ui_status(item)"
                  :duration_ms="item.duration_ms"
                  :step_order="item.step_order"
                  :input_params="item.step?.input_params ?? null"
                  :output_result="item.step?.output_result ?? null"
                />
                <div
                  v-else
                  class="worker-trace__line"
                  :class="`is-${item.status}`"
                  :data-event-type="item.event_type"
                >
                  <span class="worker-trace__label">{{ item.title }}</span>
                  <span class="worker-trace__status">{{ item.status_label }}</span>
                  <span v-if="item.duration_ms != null" class="worker-trace__dur">
                    {{ fmt_trace_duration(item.duration_ms) }}
                  </span>
                  <span v-if="item.subtitle" class="worker-trace__sub">{{ item.subtitle }}</span>
                </div>
              </template>
            </div>
            <button
              v-if="selected_state.has_more"
              type="button"
              class="worker-trace__more"
              :disabled="selected_state.loading"
              @click="load_more_worker_trace"
            >{{ selected_state.loading ? '加载中…' : '加载更多（按游标续拉）' }}</button>
          </template>
        </div>
      </div>
    </div>

    <p v-if="last_refresh_at" class="multi-agent__foot">
      结构刷新于 {{ last_refresh_at.toLocaleTimeString() }}；状态与进度由 WebSocket 实时更新
    </p>
  </section>
</template>

<style scoped>
.multi-agent {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.multi-agent__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--sp-2);
}

.multi-agent__title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text);
}

.multi-agent__subtitle {
  margin: var(--sp-1) 0 0;
  font-size: var(--fs-sm);
  color: var(--text-2);
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-wrap: wrap;
}

.multi-agent__channel.is-online {
  color: var(--st-done);
}

.multi-agent__channel.is-offline {
  color: var(--st-error);
}

.multi-agent__groups {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
}

/* 面板本体已是 --surface 卡片，组内格只沿色阶走一档做嵌套分层。
   不叠阴影：阴影表示"浮起"，内嵌格是"嵌在面板里"。外圆角 ≥ 内圆角。 */
.multi-agent__group {
  padding: var(--sp-3);
  background: var(--surface-2);
  border-radius: var(--radius-md);
}

/* 组内表格走全局 .verbot-page .el-table 的 radius-lg(12)，大于组外壳 md(8)——内外反转。
   组 padding 12 下公式允许的内圆角 ≤ 0，取 xs(4) 保住「外 > 内」的层级。 */
.multi-agent__workers {
  border-radius: var(--radius-xs);
}

.multi-agent__parent {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  margin-bottom: var(--sp-1);
}

.multi-agent__parent-line {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-wrap: wrap;
}

.multi-agent__parent-title {
  font-weight: var(--fw-semibold);
  font-size: var(--fs-base);
  color: var(--text);
}

.multi-agent__counts {
  display: inline-flex;
  gap: var(--sp-2);
  font-size: var(--fs-sm);
  color: var(--text-2);
}

.multi-agent__worker-name {
  font-size: var(--fs-base);
  color: var(--text);
}

.multi-agent__worker-id {
  margin-left: var(--sp-1);
  font-size: var(--fs-sm);
  color: var(--text-3);
}

.multi-agent__step {
  font-size: var(--fs-sm);
  color: var(--text-2);
}

/* ---- Worker 事件 Trace（WB-5）：内嵌在父分组下，不改父结构 ---- */
.worker-trace {
  margin-top: var(--sp-2);
  padding: var(--sp-2);
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  background: var(--surface, #262626);
}

.worker-trace__head {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-wrap: wrap;
  margin-bottom: var(--sp-2);
}

.worker-trace__title {
  font-size: var(--fs-sm);
  font-weight: var(--fw-semibold);
  color: var(--text);
}

.worker-trace__agent,
.worker-trace__count {
  font-size: var(--fs-sm);
  color: var(--text-2);
}

.worker-trace__btn {
  margin-left: auto;
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  font-size: var(--fs-sm);
  color: var(--accent, #4c9aff);
  cursor: pointer;
}
.worker-trace__btn + .worker-trace__btn {
  margin-left: 0;
}
.worker-trace__btn:disabled {
  color: var(--text-3);
  cursor: default;
}

.worker-trace__degraded {
  padding: 8px 10px;
  border-radius: var(--radius-sm, 6px);
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.12));
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-2);
}

.worker-trace__empty {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--text-3);
}

.worker-trace__list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.worker-trace__line {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
  padding: 5px 8px;
  border-radius: var(--radius-xs, 4px);
  background: var(--surface-2);
  font-size: var(--fs-sm);
}
.worker-trace__line.is-failed,
.worker-trace__line.is-denied {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.12));
}
.worker-trace__line.is-warning {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.12));
}

.worker-trace__label {
  color: var(--text);
}
.worker-trace__status {
  color: var(--text-3);
}
.worker-trace__dur {
  color: var(--text-3);
  font-variant-numeric: tabular-nums;
}
.worker-trace__sub {
  flex-basis: 100%;
  min-width: 0;
  color: var(--text-3);
  overflow-wrap: anywhere;
}

.worker-trace__more {
  align-self: flex-start;
  margin-top: 6px;
  padding: 0;
  border: 0;
  background: transparent;
  font-family: inherit;
  font-size: var(--fs-sm);
  color: var(--accent, #4c9aff);
  cursor: pointer;
}
.worker-trace__more:disabled {
  color: var(--text-3);
  cursor: default;
}

.multi-agent__foot {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--text-3);
}

/* 静态容器：抵消全局 .verbot-card 的投影与 hover 抬升 */
.multi-agent {
  box-shadow: none;
}
.multi-agent:hover {
  box-shadow: none;
  transform: none;
}
</style>
