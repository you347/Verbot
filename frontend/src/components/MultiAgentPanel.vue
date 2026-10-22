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
import { computed, onMounted, onUnmounted, ref } from 'vue'
import * as taskApi from '@/api/task'
import type { TaskDetail } from '@/api/task'
import { useAgentStore } from '@/stores/agent'
import { RUNNING_TASK_STATUSES } from '@/stores/task'
import { TASK_STATUS_TO_AGENT } from '@/utils/status'
import ProgressBar from '@/components/ProgressBar.vue'
import StatusDot from '@/components/StatusDot.vue'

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
    <div v-else-if="groups.length === 0 && !loading" class="multi-agent__empty">
      <span class="multi-agent__empty-icon" aria-hidden="true">⌘</span>
      <span class="multi-agent__empty-text">
        暂无并发子任务 · 在「任务」列表点<b>拆解</b>即可让多个 Agent 并行
      </span>
    </div>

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
        </el-table>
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
  gap: var(--verbot-space-sm);
}

.multi-agent__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--verbot-space-sm);
}

.multi-agent__title {
  margin: 0;
  font-size: 15px;
  font-weight: var(--fw-semibold);
  color: var(--verbot-color-text);
}

.multi-agent__subtitle {
  margin: var(--verbot-space-xs) 0 0;
  font-size: var(--fs-sm);
  color: var(--verbot-color-text-secondary);
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
  flex-wrap: wrap;
}

.multi-agent__channel.is-online {
  color: var(--verbot-status-done);
}

.multi-agent__channel.is-offline {
  color: var(--verbot-status-error);
}

.multi-agent__groups {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-md);
}

.multi-agent__group {
  border: 1px solid var(--verbot-color-border);
  border-radius: var(--verbot-radius-md);
  padding: var(--verbot-space-sm);
}

.multi-agent__parent {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-xs);
  margin-bottom: var(--verbot-space-xs);
}

.multi-agent__parent-line {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
  flex-wrap: wrap;
}

.multi-agent__parent-title {
  font-weight: var(--fw-semibold);
  font-size: var(--fs-base);
  color: var(--verbot-color-text);
}

.multi-agent__counts {
  display: inline-flex;
  gap: var(--verbot-space-sm);
  font-size: var(--fs-sm);
  color: var(--verbot-color-text-secondary);
}

.multi-agent__worker-name {
  font-size: var(--fs-base);
  color: var(--verbot-color-text);
}

.multi-agent__worker-id {
  margin-left: var(--verbot-space-xs);
  font-size: var(--fs-sm);
  color: var(--verbot-color-text-secondary);
}

.multi-agent__step {
  font-size: var(--fs-sm);
  color: var(--verbot-color-text-secondary);
}

.multi-agent__foot {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--verbot-color-text-secondary);
}

/* 紧凑空态：一行高度，把纵向空间还给任务列表 */
.multi-agent__empty {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 14px 16px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-md);
  background: var(--surface);
  color: var(--text-3);
  font-size: var(--fs-sm);
  line-height: 1.5;
}
.multi-agent__empty-icon {
  flex: 0 0 auto;
  font-size: 15px;
  color: var(--text-4);
}
.multi-agent__empty-text b {
  color: var(--accent-text);
  font-weight: var(--fw-semibold);
}
</style>
