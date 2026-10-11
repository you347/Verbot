<script setup lang="ts">
/**
 * 本文件用途：工作台（WebSocket 实时状态面板 + 快捷语音输入 + 进行中任务概览）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Dashboard
 *   - contracts/ws/events.md 5.1 / 5.2（实时状态与进度由此页面呈现）
 *   - contracts/openapi/java-api.yaml（POST /api/v1/tasks 创建、/{task_id}/execute 启动）
 * 主要责任：
 *   1. 展示所有 Agent 的实时状态卡片（数据源 stores/agent 的 realtime_status）；
 *   2. 提供快捷指令输入（text/voice + plan/goal）并创建、启动任务；
 *   3. 展示进行中任务概览。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import AgentCard from '@/components/AgentCard.vue'
import ProgressBar from '@/components/ProgressBar.vue'
import StatusDot from '@/components/StatusDot.vue'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import type { CommandMode, InputType } from '@/api/task'

const router = useRouter()
const agent_store = useAgentStore()
const task_store = useTaskStore()

/** 工作台数据加载失败信息（页内可见，不静默吞掉） */
const error_message = ref('')
/** 工作台数据加载态（Agent 列表 + 任务列表并行拉取） */
const loading = ref(false)

/** 快捷指令输入 */
const quick_input = reactive({
  agent_id: null as number | null,
  input_text: '',
  input_type: 'text' as InputType,
  command_mode: 'plan' as CommandMode,
  workspace_path: ''
})

const submitting = ref(false)
/** 录音状态（真实录音依赖浏览器 MediaRecorder，见 Voice 页 TODO） */
const recording = ref(false)

/** Agent 选项 */
const agent_options = computed(() =>
  agent_store.agents.map((agent) => ({ label: agent.name, value: agent.id }))
)

/** 进行中任务概览（精确：由 store.fetchRunningTasks 按状态过滤拉取） */
const running_tasks = computed(() => task_store.running_tasks)

/**
 * 汇总指标（全部取自真实接口数据，不做本地造数）：
 *   - Agent 总数：GET /api/v1/agents 的 total；
 *   - 运行中 Agent：Agent 列表 status 为 running/waiting_input 的条数；
 *   - 任务总数：GET /api/v1/tasks 的 total；
 *   - 进行中任务：对非终态状态各发一次 status 过滤查询并累加 total（精确，不依赖 size=50 窗口）。
 */
const metrics = computed(() => ({
  agent_total: agent_store.pagination.total,
  agent_active: agent_store.agents.filter(
    (agent) => agent.status === 'running' || agent.status === 'waiting_input'
  ).length,
  task_total: task_store.pagination.total,
  task_running: task_store.running_total
}))

onMounted(async () => {
  await load_dashboard()
})

/** 加载工作台真实数据：Agent 列表 + 任务总数 + 进行中任务精确计数并行拉取，任一失败在页内可见并支持重试 */
async function load_dashboard(): Promise<void> {
  error_message.value = ''
  loading.value = true
  const results = await Promise.allSettled([
    agent_store.fetchAgents(),
    // 取「任务总数」：size=1 即可拿到 total，避免拉回大列表。
    task_store.fetchTasks({ page: 1, size: 1 }),
    // 取「进行中任务」精确计数与概览：对非终态状态各发一次 status 过滤查询并累加 total。
    task_store.fetchRunningTasks()
  ])
  const failed = results.find((result) => result.status === 'rejected')
  if (failed && failed.status === 'rejected') {
    const reason: unknown = failed.reason
    error_message.value = reason instanceof Error ? reason.message : '加载工作台数据失败'
  }
  loading.value = false
}

/* 实时状态与任务进度由 WebSocket 增量补齐/全量恢复，见 ws/client.ts 与 stores/agent.ts */

/** 实时状态快照 */
function realtime_of(agent_id: number) {
  return agent_store.realtime_status[agent_id] ?? null
}

/** 任务实时进度：仅当实时事件对应当前行时返回，否则为 0 */
function task_progress_of(task_id: number): number {
  const live = task_store.live_progress
  return live && live.task_id === task_id ? live.progress : 0
}

/** 创建并启动任务（快捷语音/文本输入） */
async function handle_quick_submit(): Promise<void> {
  if (!quick_input.agent_id) {
    ElMessage.warning('请先选择执行任务的 Agent')
    return
  }
  if (!quick_input.input_text.trim()) {
    ElMessage.warning('请输入指令内容')
    return
  }
  submitting.value = true
  try {
    const created = await task_store.createTask({
      agent_id: quick_input.agent_id,
      input_text: quick_input.input_text.trim(),
      input_type: quick_input.input_type,
      command_mode: quick_input.command_mode,
      workspace_path: quick_input.workspace_path
    })
    // plan 模式等待用户在任务中心确认；goal 模式直接启动执行
    if (quick_input.command_mode === 'goal') {
      await task_store.executeTask(created.task_id)
    }
    ElMessage.success(
      quick_input.command_mode === 'plan' ? '任务已创建，等待计划确认' : '任务已启动'
    )
    quick_input.input_text = ''
    // 刷新任务总数与进行中任务精确计数（新建/启动后立即反映）
    await Promise.all([
      task_store.fetchTasks({ page: 1, size: 1 }),
      task_store.fetchRunningTasks()
    ])
  } catch {
    // 统一错误提示（409 任务数达上限等）
  } finally {
    submitting.value = false
  }
}

/** TODO(P1)：接入 MediaRecorder 采集音频 -> 走 ASR 流式识别（DashScope WebSocket）；当前仅切换 UI 状态 */
function toggle_recording(): void {
  recording.value = !recording.value
}

async function handle_start_agent(agent_id: number): Promise<void> {
  await agent_store.startAgent(agent_id).catch(() => undefined)
}

async function handle_stop_agent(agent_id: number): Promise<void> {
  await agent_store.stopAgent(agent_id).catch(() => undefined)
}

async function handle_remove_agent(agent_id: number): Promise<void> {
  try {
    await ElMessageBox.confirm('删除后 Agent 进入回收站，2 天后自动清除。确定删除？', '删除确认', {
      type: 'warning'
    })
  } catch {
    return
  }
  await agent_store.deleteAgent(agent_id).catch(() => undefined)
}
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">工作台</h2>
        <p class="verbot-page__subtitle">
          实时状态由 Python 直推 WebSocket（{{
            agent_store.realtime_connected ? '在线' : '离线'
          }}），断线重连后自动全量恢复
        </p>
      </div>
      <div class="verbot-page__actions">
        <el-button @click="router.push({ name: 'tasks' })">任务中心</el-button>
        <el-button type="primary" @click="router.push({ name: 'voice' })">语音助手</el-button>
      </div>
    </div>

    <el-alert
      v-if="error_message"
      type="error"
      :closable="false"
      :title="`加载工作台数据失败：${error_message}`"
    >
      <el-button size="small" @click="load_dashboard">重试</el-button>
    </el-alert>

    <!-- 汇总指标（真实数据：Agent 列表 total / 任务列表 total / 实时状态） -->
    <section class="dashboard__metrics" v-loading="loading">
      <div class="verbot-card dashboard__stat">
        <span class="dashboard__stat-value">{{ metrics.agent_total }}</span>
        <span class="dashboard__stat-label">Agent 总数</span>
      </div>
      <div class="verbot-card dashboard__stat">
        <span class="dashboard__stat-value">{{ metrics.agent_active }}</span>
        <span class="dashboard__stat-label">运行中 Agent</span>
      </div>
      <div class="verbot-card dashboard__stat">
        <span class="dashboard__stat-value">{{ metrics.task_total }}</span>
        <span class="dashboard__stat-label">任务总数</span>
      </div>
      <div class="verbot-card dashboard__stat">
        <span class="dashboard__stat-value">{{ metrics.task_running }}</span>
        <span class="dashboard__stat-label">进行中任务</span>
      </div>
    </section>

    <!-- 快捷指令输入 -->
    <section class="verbot-card">
      <h3 class="dashboard__section-title">快捷指令</h3>
      <el-form class="dashboard__quick" label-position="top">
        <el-form-item label="执行 Agent">
          <el-select v-model="quick_input.agent_id" placeholder="选择 Agent" style="width: 200px">
            <el-option
              v-for="option in agent_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="命令模式">
          <el-radio-group v-model="quick_input.command_mode">
            <el-radio-button value="plan">先出计划(plan)</el-radio-button>
            <el-radio-button value="goal">目标直达(goal)</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="工作区路径">
          <el-input v-model="quick_input.workspace_path" placeholder="任务工作区绝对路径" />
        </el-form-item>
      </el-form>

      <div class="dashboard__input-row">
        <el-input
          v-model="quick_input.input_text"
          type="textarea"
          :rows="2"
          placeholder="输入或语音说出你的指令，例如：整理桌面上所有 PDF 并生成汇总报告"
        />
        <div class="dashboard__input-actions">
          <el-button
            :type="recording ? 'danger' : 'default'"
            @click="toggle_recording"
          >
            {{ recording ? '停止录音' : '按住说话' }}
          </el-button>
          <el-button type="primary" :loading="submitting" @click="handle_quick_submit">
            下达指令
          </el-button>
        </div>
      </div>
      <el-alert
        class="dashboard__note"
        type="info"
        :closable="false"
        title="语音输入链路（ASR 流式识别）在 P1 接入，当前为文本输入；此处不使用模拟数据。"
      />
    </section>

    <!-- 实时状态面板 -->
    <section>
      <h3 class="dashboard__section-title">智能体实时状态</h3>
      <div v-loading="loading" class="dashboard__panel">
        <div v-if="agent_store.agents.length" class="verbot-grid">
          <AgentCard
            v-for="agent in agent_store.agents"
            :key="agent.id"
            :agent="agent"
            :realtime="realtime_of(agent.id)"
            @start="handle_start_agent"
            @stop="handle_stop_agent"
            @edit="router.push({ name: 'agent_detail', params: { agent_id: agent.id } })"
            @remove="handle_remove_agent"
          />
        </div>
        <div v-else-if="!loading" class="verbot-empty">
          暂无 Agent 数据。请先到「智能体」页创建，或检查后端 :8080 与登录状态。
          <div class="dashboard__empty-action">
            <el-button type="primary" @click="router.push({ name: 'agents' })">去创建 Agent</el-button>
          </div>
        </div>
      </div>
    </section>

    <!-- 进行中任务概览 -->
    <section>
      <h3 class="dashboard__section-title">进行中任务</h3>
      <el-table
        v-loading="loading"
        :data="running_tasks"
        style="width: 100%"
        empty-text="暂无进行中任务"
      >
        <el-table-column prop="title" label="任务" min-width="200">
          <template #default="{ row }">
            <span>{{ row.title || `任务 #${row.id}` }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="140">
          <template #default="{ row }">
            <StatusDot :status="row.status" show_text />
          </template>
        </el-table-column>
        <el-table-column label="进度" width="220">
          <template #default="{ row }">
            <ProgressBar :progress="task_progress_of(row.id)" />
          </template>
        </el-table-column>
        <el-table-column label="操作" width="120">
          <template #default="{ row }">
            <el-button size="small" @click="router.push({ name: 'task_detail', params: { task_id: row.id } })">
              查看
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.dashboard__metrics {
  display: grid;
  gap: var(--verbot-space-md);
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
}

.dashboard__stat {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-xs);
}

.dashboard__stat-value {
  font-size: 26px;
  font-weight: 600;
  color: var(--verbot-color-primary);
  line-height: 1.2;
}

.dashboard__stat-label {
  font-size: 13px;
  color: var(--verbot-color-text-secondary);
}

.dashboard__panel {
  min-height: 120px;
}

.dashboard__section-title {
  margin: 0 0 var(--verbot-space-sm);
  font-size: 15px;
  font-weight: 600;
}

.dashboard__quick {
  display: flex;
  flex-wrap: wrap;
  gap: var(--verbot-space-md);
}

.dashboard__input-row {
  display: flex;
  gap: var(--verbot-space-md);
  align-items: flex-start;
}

.dashboard__input-actions {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-sm);
}

.dashboard__note {
  margin-top: var(--verbot-space-md);
}

.dashboard__empty-action {
  margin-top: var(--verbot-space-md);
}
</style>