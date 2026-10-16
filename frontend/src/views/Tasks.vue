<script setup lang="ts">
/**
 * 本文件用途：任务中心（任务列表 + 新建任务 + 执行步骤时间线 + 计划确认弹窗）。
 * 依据契约：
 *   - scaffold_spec.md 第 9 节 Tasks
 *   - contracts/openapi/java-api.yaml 第七节 task（创建/执行/确认/停止/重试/输入回复/详情）
 *   - contracts/ws/events.md 5.2 / 5.3 / 5.5（进度、实时消息、计划审核）
 * 主要责任：
 *   1. 展示任务列表与当前任务详情；
 *   2. 新建 plan/goal 任务并启动；
 *   3. 消费 plan_review 事件弹出计划确认界面，确认后经 HTTP 回执；
 *   4. Agent 等待输入时提交用户回复。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ProgressBar from '@/components/ProgressBar.vue'
import StatusDot from '@/components/StatusDot.vue'
import MultiAgentPanel from '@/components/MultiAgentPanel.vue'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import type { CommandMode, InputType } from '@/api/task'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()
const task_store = useTaskStore()

/** 新建任务弹窗 */
const create_visible = ref(false)
const submitting = ref(false)
/** 用户对等待输入任务的回复内容 */
const reply_text = ref('')
/** 列表加载失败信息（页内可见，不静默吞掉） */
const error_message = ref('')

const create_form = reactive({
  agent_id: null as number | null,
  title: '',
  input_text: '',
  input_type: 'text' as InputType,
  command_mode: 'plan' as CommandMode,
  workspace_path: ''
})

const agent_options = computed(() =>
  agent_store.agents.map((agent) => ({ label: agent.name, value: agent.id }))
)

/** 当前任务 */
const current_task = computed(() => task_store.current_task)
/** 待确认计划（plan_review 事件） */
const plan_review = computed(() => task_store.plan_review)
const plan_visible = computed({
  get: () => plan_review.value !== null,
  set: (value: boolean) => {
    if (!value) task_store.clearPlanReview()
  }
})

onMounted(async () => {
  await load_tasks()
  await agent_store.fetchAgents().catch(() => undefined)
  if (route.params.task_id) {
    await task_store.fetchTaskDetail(Number(route.params.task_id)).catch(() => undefined)
  }
})

/** 加载任务列表；失败时页内保留可见错误并提供重试（不静默吞掉） */
async function load_tasks(): Promise<void> {
  error_message.value = ''
  try {
    await task_store.fetchTasks()
  } catch (error) {
    error_message.value = error instanceof Error ? error.message : '加载任务列表失败'
  }
}

watch(
  () => route.params.task_id,
  (value) => {
    if (value) void task_store.fetchTaskDetail(Number(value)).catch(() => undefined)
  }
)

function open_row(task_id: number): void {
  void router.push({ name: 'task_detail', params: { task_id } })
}

/** 表格行点击：跳转任务详情 */
function handle_row_click(row: { id: number }): void {
  open_row(row.id)
}

function open_create(): void {
  create_visible.value = true
}

async function handle_create(): Promise<void> {
  if (!create_form.agent_id || !create_form.input_text.trim()) {
    ElMessage.warning('请选择 Agent 并填写任务指令')
    return
  }
  submitting.value = true
  try {
    const created = await task_store.createTask({
      agent_id: create_form.agent_id,
      input_text: create_form.input_text.trim(),
      input_type: create_form.input_type,
      command_mode: create_form.command_mode,
      workspace_path: create_form.workspace_path
    })
    create_visible.value = false
    ElMessage.success('任务已创建')
    await task_store.fetchTaskDetail(created.task_id)
    void router.push({ name: 'task_detail', params: { task_id: created.task_id } })
  } catch {
    // 409（Agent 任务数达上限）等由 request.ts 提示
  } finally {
    submitting.value = false
  }
}

async function handle_execute(task_id: number): Promise<void> {
  await task_store.executeTask(task_id).catch(() => undefined)
  ElMessage.success('已下发执行指令')
}

async function handle_stop(task_id: number): Promise<void> {
  await task_store.stopTask(task_id).catch(() => undefined)
}

async function handle_retry(task_id: number): Promise<void> {
  await task_store.retryTask(task_id).catch(() => undefined)
}

/** 计划确认 / 取消（plan 模式，HTTP 回执） */
async function handle_plan_confirm(confirmed: boolean): Promise<void> {
  // 先取出待确认计划：confirmPlan 会清空 plan_review，避免后续读取到 null
  const pending = plan_review.value
  if (!pending) return
  try {
    await task_store.confirmPlan(pending.task_id, { confirmed })
    ElMessage.success(confirmed ? '计划已确认，开始执行' : '计划已取消')
    await task_store.fetchTaskDetail(pending.task_id)
  } catch {
    // 统一错误提示
  }
}

/** 提交等待输入回复 */
async function handle_reply(): Promise<void> {
  if (!current_task.value || !reply_text.value.trim()) return
  await task_store
    .submitInput(current_task.value.id, { content: reply_text.value.trim(), input_type: 'text' })
    .catch(() => undefined)
  reply_text.value = ''
}
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">任务中心</h2>
        <p class="verbot-page__subtitle">
          plan 模式先生成计划待确认；goal 模式直接执行。进行中 {{ task_store.runningTasks.length }} 条
        </p>
      </div>
      <div class="verbot-page__actions">
        <el-button type="primary" @click="open_create">新建任务</el-button>
      </div>
    </div>

    <el-alert
      v-if="error_message"
      type="error"
      :closable="false"
      :title="`加载任务列表失败：${error_message}`"
    >
      <el-button size="small" @click="load_tasks">重试</el-button>
    </el-alert>

    <!-- P2/T27：多 Agent 并发状态（按 parent_task_id 分组，每 worker 一行） -->
    <MultiAgentPanel />

    <!-- 任务列表 -->
    <el-table
      v-loading="task_store.loading"
      :data="task_store.tasks"
      style="width: 100%"
      empty-text="暂无任务"
      @row-click="handle_row_click"
    >
      <el-table-column label="任务" min-width="220">
        <template #default="{ row }">
          <span class="tasks__link">{{ row.title || `任务 #${row.id}` }}</span>
        </template>
      </el-table-column>
      <el-table-column label="Agent" width="140">
        <template #default="{ row }">
          {{ agent_store.agentNameMap[row.agent_id] || `#${row.agent_id}` }}
        </template>
      </el-table-column>
      <el-table-column label="模式" width="90">
        <template #default="{ row }">
          <el-tag size="small" effect="plain">{{ row.command_mode }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="140">
        <template #default="{ row }">
          <StatusDot :status="row.status" show_text />
        </template>
      </el-table-column>
      <el-table-column prop="created_at" label="创建时间" width="180" />
      <el-table-column label="操作" width="200">
        <template #default="{ row }">
          <el-button size="small" @click.stop="handle_execute(row.id)">执行</el-button>
          <el-button size="small" @click.stop="handle_stop(row.id)">停止</el-button>
          <el-button size="small" @click.stop="handle_retry(row.id)">重试</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 任务详情：执行步骤时间线 -->
    <section v-if="current_task" class="verbot-card">
      <div class="tasks__detail-head">
        <h3 class="tasks__section-title">
          {{ current_task.title || `任务 #${current_task.id}` }}
        </h3>
        <div class="tasks__detail-meta">
          <StatusDot :status="current_task.status" show_text />
          <span class="tasks__meta-text">工作区：{{ current_task.workspace_path || '未设置' }}</span>
        </div>
      </div>

      <ProgressBar
        v-if="task_store.live_progress && task_store.live_progress.task_id === current_task.id"
        :progress="task_store.live_progress.progress"
      />

      <el-timeline class="tasks__timeline">
        <el-timeline-item
          v-for="step in current_task.steps"
          :key="step.id"
          :timestamp="`步骤 ${step.step_order}/${current_task.steps.length}`"
          :type="step.status === 'done' ? 'success' : step.status === 'failed' ? 'danger' : 'primary'"
        >
          <div class="tasks__step">
            <span class="tasks__step-desc">{{ step.description }}</span>
            <el-tag v-if="step.tool_used" size="small" effect="plain">{{ step.tool_used }}</el-tag>
            <span class="tasks__step-status">{{ step.status }}</span>
          </div>
        </el-timeline-item>
        <el-timeline-item v-if="!current_task.steps.length" timestamp="待生成">
          计划尚未生成。plan 模式下将推送计划审核事件，请留意确认弹窗。
        </el-timeline-item>
      </el-timeline>

      <p v-if="current_task.result_summary" class="tasks__result">
        结果摘要：{{ current_task.result_summary }}
      </p>
      <el-alert
        v-if="current_task.error_message"
        type="error"
        :closable="false"
        :title="`错误信息：${current_task.error_message}`"
      />

      <!-- Agent 等待输入时提交回复 -->
      <div v-if="current_task.status === 'waiting_input'" class="tasks__reply">
        <el-input v-model="reply_text" placeholder="Agent 正在等待你的输入…" @keyup.enter="handle_reply" />
        <el-button type="primary" @click="handle_reply">回复</el-button>
      </div>
    </section>

    <!-- 新建任务 -->
    <el-dialog v-model="create_visible" title="新建任务" width="560px">
      <el-form label-position="top">
        <el-form-item label="执行 Agent">
          <el-select v-model="create_form.agent_id" placeholder="选择 Agent" style="width: 100%">
            <el-option
              v-for="option in agent_options"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="任务指令">
          <el-input v-model="create_form.input_text" type="textarea" :rows="4" />
        </el-form-item>
        <el-form-item label="命令模式">
          <el-radio-group v-model="create_form.command_mode">
            <el-radio-button value="plan">plan（先出计划）</el-radio-button>
            <el-radio-button value="goal">goal（目标直达）</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="输入方式">
          <el-radio-group v-model="create_form.input_type">
            <el-radio-button value="text">文本</el-radio-button>
            <el-radio-button value="voice">语音</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="工作区路径">
          <el-input v-model="create_form.workspace_path" placeholder="任务工作区绝对路径" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="create_visible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handle_create">创建</el-button>
      </template>
    </el-dialog>

    <!-- 计划确认弹窗（plan_review 事件驱动） -->
    <el-dialog v-model="plan_visible" title="计划确认" width="600px">
      <p class="tasks__plan-hint">
        任务 #{{ plan_review?.task_id }} 已生成执行计划，请确认或取消。
      </p>
      <el-table :data="plan_review?.steps ?? []" empty-text="无步骤">
        <el-table-column prop="order" label="序号" width="80" />
        <el-table-column prop="description" label="步骤描述" min-width="240" />
        <el-table-column prop="tool" label="工具" width="140" />
      </el-table>
      <!-- TODO(P1)：支持用户修改步骤后回传 modified_steps -->
      <template #footer>
        <el-button @click="handle_plan_confirm(false)">取消计划</el-button>
        <el-button type="primary" @click="handle_plan_confirm(true)">确认执行</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.tasks__link {
  color: var(--verbot-color-primary);
  cursor: pointer;
}

.tasks__section-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.tasks__detail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--verbot-space-md);
  flex-wrap: wrap;
  margin-bottom: var(--verbot-space-md);
}

.tasks__detail-meta {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-md);
}

.tasks__meta-text {
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
}

.tasks__timeline {
  margin-top: var(--verbot-space-md);
  padding-left: var(--verbot-space-xs);
}

.tasks__step {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
}

.tasks__step-desc {
  flex: 1;
}

.tasks__step-status {
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
}

.tasks__result {
  margin: var(--verbot-space-md) 0 0;
}

.tasks__reply {
  display: flex;
  gap: var(--verbot-space-sm);
  margin-top: var(--verbot-space-md);
}

.tasks__plan-hint {
  margin: 0 0 var(--verbot-space-md);
  color: var(--verbot-color-text-secondary);
}
</style>