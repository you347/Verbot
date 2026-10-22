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
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ProgressBar from '@/components/ProgressBar.vue'
import StatusDot from '@/components/StatusDot.vue'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import { bar_width, format_datetime, format_relative_time } from '@/utils/format'
import MultiAgentPanel from '@/components/MultiAgentPanel.vue'
import WorkspacePicker from '@/components/WorkspacePicker.vue'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import type { CommandMode, InputType, SubtaskSpec } from '@/api/task'
import { superviseTask } from '@/api/task'

const route = useRoute()
const router = useRouter()
const agent_store = useAgentStore()
const task_store = useTaskStore()

/** 新建任务弹窗 */
const create_visible = ref(false)
/** 工作区目录树选择器显隐 */
const ws_picker_open = ref(false)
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
/*
 * 计划确认已抽成全局组件 `PlanReviewDialog`（挂在 AppLayout）——
 * plan_review 是 WS 事件，可能在工作台、产出页等任何位置到达，
 * 只写在任务页会导致别处新建的 plan 任务"没人确认"。
 */

onMounted(async () => {
  await load_tasks()
  await agent_store.fetchAgents().catch(() => undefined)
  if (route.params.task_id) {
    drawer_open.value = true
    await task_store.fetchTaskDetail(Number(route.params.task_id)).catch(() => undefined)
  }
  window.addEventListener('keydown', on_drawer_key)
})

onUnmounted(() => {
  window.removeEventListener('keydown', on_drawer_key)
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
    if (value) {
      drawer_open.value = true
      void task_store.fetchTaskDetail(Number(value)).catch(() => undefined)
    } else {
      drawer_open.value = false
    }
  }
)

/** 抽屉开关与宽度（宽度持久化，下次打开还是上次的宽度） */
const DRAWER_WIDTH_KEY = 'verbot.task.drawer.width'
const drawer_open = ref(false)

/** 计划区是否展开（默认展开：计划是"过程可见"的一半，藏起来就白做了） */
const plan_open = ref(true)
const drawer_width = ref(Number(localStorage.getItem(DRAWER_WIDTH_KEY)) || 440)

function open_row(task_id: number): void {
  drawer_open.value = true
  void router.push({ name: 'task_detail', params: { task_id } })
}

/** 关闭抽屉：把路由退回列表，URL 与界面保持一致 */
function close_drawer(): void {
  drawer_open.value = false
  if (route.params.task_id) void router.push({ name: 'tasks' })
}

/** 上一条 / 下一条：在当前列表里移动，不回到顶部 */
function step_task(delta: number): void {
  const list = task_store.tasks
  if (!list.length) return
  const current_id = current_task.value?.id
  const index = list.findIndex((t) => t.id === current_id)
  const next = list[(index + delta + list.length) % list.length]
  if (next) open_row(next.id)
}

/* 拖拽改宽：360–720px */
let resizing = false

function start_resize(event: PointerEvent): void {
  resizing = true
  event.preventDefault()
  window.addEventListener('pointermove', on_resize_move)
  window.addEventListener('pointerup', stop_resize, { once: true })
}

function on_resize_move(event: PointerEvent): void {
  if (!resizing) return
  const next = window.innerWidth - event.clientX
  drawer_width.value = Math.min(720, Math.max(360, Math.round(next)))
}

function stop_resize(): void {
  if (!resizing) return
  resizing = false
  window.removeEventListener('pointermove', on_resize_move)
  localStorage.setItem(DRAWER_WIDTH_KEY, String(drawer_width.value))
}

/** Esc 关闭、←→ 切换（只在抽屉打开时生效，且不干扰输入框） */
function on_drawer_key(event: KeyboardEvent): void {
  if (!drawer_open.value) return
  const el = event.target as HTMLElement | null
  if (el && (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable)) return
  if (event.key === 'Escape') {
    event.preventDefault()
    close_drawer()
  } else if (event.key === 'ArrowLeft') {
    event.preventDefault()
    step_task(-1)
  } else if (event.key === 'ArrowRight') {
    event.preventDefault()
    step_task(1)
  }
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

/* -------------------------------------------------------------------------- */
/* 多 Agent 拆解（P2-A8 的用户入口）                                          */
/* -------------------------------------------------------------------------- */

/** 拆解弹窗可见性 */
const supervise_visible = ref(false)
/** 多 Agent 面板（拆解成功后立即刷新，不等 15s 周期） */
const multi_agent_panel = ref<InstanceType<typeof MultiAgentPanel> | null>(null)
/** 被拆解的父任务 ID */
const supervise_parent_id = ref<number | null>(null)
/** 提交中 */
const supervise_submitting = ref(false)
/** 子任务行：每行对应一个 worker（描述 + 执行 Agent） */
const supervise_rows = ref<{ agent_id: number | null; description: string }[]>([])

/** 打开拆解弹窗：默认预填 2 行，降低上手成本 */
function open_supervise(task_id: number): void {
  supervise_parent_id.value = task_id
  supervise_rows.value = [
    { agent_id: null, description: '' },
    { agent_id: null, description: '' }
  ]
  supervise_visible.value = true
}

function add_supervise_row(): void {
  supervise_rows.value.push({ agent_id: null, description: '' })
}

function remove_supervise_row(index: number): void {
  if (supervise_rows.value.length <= 2) {
    ElMessage.warning('至少保留 2 个子任务')
    return
  }
  supervise_rows.value.splice(index, 1)
}

/** 提交拆解：调 `POST /tasks/{id}/supervise`，由后端建子任务行并下发 Python 并行执行 */
async function handle_supervise(): Promise<void> {
  const parent_id = supervise_parent_id.value
  if (!parent_id) return
  const rows = supervise_rows.value.filter(
    (row) => row.agent_id !== null && row.description.trim().length > 0
  )
  if (rows.length < 2) {
    ElMessage.warning('至少填写 2 个完整的子任务（执行 Agent + 描述）')
    return
  }
  supervise_submitting.value = true
  try {
    const subtasks: SubtaskSpec[] = rows.map((row) => ({
      agent_id: row.agent_id as number,
      description: row.description.trim()
    }))
    const result = await superviseTask(parent_id, { subtasks })
    supervise_visible.value = false
    ElMessage.success(`已拆解为 ${result.subtasks.length} 个子任务，并行执行中`)
    await task_store.fetchTasks()
    await task_store.fetchTaskDetail(parent_id)
    // 面板立即刷新，避免用户看不到刚创建的子任务
    await multi_agent_panel.value?.refresh()
  } catch {
    // 失败由 request.ts 统一提示（如子任务为空、Agent 不属于当前用户）
  } finally {
    supervise_submitting.value = false
  }
}

async function handle_stop(task_id: number): Promise<void> {
  await task_store.stopTask(task_id).catch(() => undefined)
}

async function handle_retry(task_id: number): Promise<void> {
  await task_store.retryTask(task_id).catch(() => undefined)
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
    <MultiAgentPanel ref="multi_agent_panel" />

    <!-- 任务清单：图纸式记录（编号圆 + 引线 + 状态章），既不是表格也不是卡片堆 -->
    <div v-loading="task_store.loading" class="ledger">
      <div v-if="!task_store.loading && !task_store.tasks.length" class="ledger__empty">
        <span class="ledger__empty-mark" aria-hidden="true">◇</span>
        <p class="ledger__empty-title">还没有记录</p>
        <p class="ledger__empty-desc">点右上角「新建任务」，用一句话描述你想让 Agent 做什么</p>
      </div>

      <article
        v-for="(row, idx) in task_store.tasks"
        :key="row.id"
        class="rec-row anim-fade-only"
        :class="{ 'is-active': current_task?.id === row.id }"
        :style="{ animationDelay: `${Math.min(idx, 8) * 24}ms` }"
        @click="handle_row_click(row)"
      >
        <div class="rec-row__mark" aria-hidden="true">
          <span class="callout">{{ String(idx + 1).padStart(2, '0') }}</span>
          <span class="leader" />
        </div>

        <div class="rec-row__body">
          <div class="rec-row__title">{{ row.title || `任务 #${row.id}` }}</div>
          <div class="rec-row__meta">
            <span>{{ agent_store.agentNameMap[row.agent_id] || `#${row.agent_id}` }}</span>
            <span class="rec-row__sep">·</span>
            <span class="rec-row__mode" :data-mode="row.command_mode">
              {{ row.command_mode === 'plan' ? 'PLAN' : 'GOAL' }}
            </span>
            <span class="rec-row__sep">·</span>
            <span :title="row.created_at">{{ format_relative_time(row.created_at) }}</span>
            <span class="rec-row__sep">·</span>
            <span class="rec-row__id">№ {{ row.id }}</span>
          </div>
        </div>

        <div class="rec-row__right">
          <StatusDot :status="row.status" show_text />
          <div class="rec-row__acts">
            <button v-ripple type="button" class="rec-row__act" @click.stop="handle_execute(row.id)">执行</button>
            <button
              v-ripple
              type="button"
              class="rec-row__act rec-row__act--primary"
              @click.stop="open_supervise(row.id)"
            >
              拆解
            </button>
            <button v-ripple type="button" class="rec-row__act" @click.stop="handle_stop(row.id)">停止</button>
            <button v-ripple type="button" class="rec-row__act" @click.stop="handle_retry(row.id)">重试</button>
          </div>
        </div>
      </article>

      <div v-if="task_store.tasks.length" class="ledger__foot">
        <span>共 {{ task_store.tasks.length }} 条记录</span>
        <span>最新记录 {{ task_store.tasks[0]?.created_at ? format_relative_time(task_store.tasks[0].created_at) : '—' }}</span>
      </div>
    </div>

    <!-- 任务详情：右侧抽屉（执行剖面）。不遮列表，换一条不用滚回去 -->
    <Teleport to="body">
      <Transition name="drawer">
        <aside v-if="drawer_open && current_task" class="drawer" :style="{ width: `${drawer_width}px` }">
          <div class="drawer__grip" role="separator" aria-label="拖动调整宽度" @pointerdown="start_resize" />
          <header class="drawer__bar">
            <span class="drawer__label mono">任务详情</span>
            <div class="drawer__tools">
              <button type="button" class="drawer__btn" title="上一条（←）" @click="step_task(-1)">↑</button>
              <button type="button" class="drawer__btn" title="下一条（→）" @click="step_task(1)">↓</button>
              <button type="button" class="drawer__btn" title="关闭（Esc）" @click="close_drawer">×</button>
            </div>
          </header>
          <div class="drawer__scroll">
            <section class="detail">
      <div class="detail__head">
        <h3 class="detail__title">{{ current_task.title || `任务 #${current_task.id}` }}</h3>
        <StatusDot :status="current_task.status" show_text />
      </div>

      <!-- 字段栏：像图纸的标题栏，一格一项 -->
      <div class="detail__fields">
        <div class="detail__field detail__field--wide">
          <span>工作区</span>
          <b class="mono" :title="current_task.workspace_path || '未设置'">
            {{ current_task.workspace_path || '未设置' }}
          </b>
        </div>
        <div class="detail__field">
          <span>模式</span>
          <b class="mono">{{ current_task.command_mode === 'plan' ? 'PLAN' : 'GOAL' }}</b>
        </div>
        <div class="detail__field">
          <span>步骤</span>
          <b class="mono">{{ current_task.steps.length }}</b>
        </div>
        <div class="detail__field">
          <span>重试</span>
          <b class="mono">{{ current_task.retry_count }}</b>
        </div>
        <div class="detail__field">
          <span>开始</span>
          <b class="mono">{{ format_datetime(current_task.started_at, '—') }}</b>
        </div>
      </div>

      <!-- 进度：剖面线填充的横条 -->
      <div
        v-if="task_store.live_progress && task_store.live_progress.task_id === current_task.id"
        class="detail__progress"
      >
        <div class="detail__progress-head">
          <span>执行进度</span>
          <b class="mono">{{ task_store.live_progress.progress }}%</b>
        </div>
        <div class="detail__bar">
          <i :style="{ width: bar_width(task_store.live_progress.progress) }" />
        </div>
      </div>

      <!--
        计划（已确认）：Agent 打算怎么做。
        与下面的「执行步骤」分开呈现，不硬凑成一一对应 ——
        编排器是 ReAct 循环，实际步数可能与计划不同，假装对齐就是造假。
      -->
      <div v-if="current_task.plan_steps?.length" class="plan-block">
        <button type="button" class="detail__steps-head plan-block__head" @click="plan_open = !plan_open">
          <span>计划（已确认）</span>
          <span class="plan-block__right">
            <span class="mono">{{ current_task.plan_steps.length }} 步</span>
            <span class="plan-block__caret mono" :class="{ on: plan_open }">{{ plan_open ? '−' : '+' }}</span>
          </span>
        </button>

        <div v-show="plan_open" class="plan-block__body">
          <div
            v-for="(p, i) in current_task.plan_steps"
            :key="`plan-${p.order}-${i}`"
            class="plan-step"
          >
            <span class="callout" aria-hidden="true">{{ String(i + 1).padStart(2, '0') }}</span>
            <div class="plan-step__body">
              <div class="plan-step__desc">{{ p.description }}</div>
              <div class="plan-step__meta">
                <span v-if="p.tool && p.tool !== 'none'" class="step__tool mono">{{ p.tool }}</span>
                <span class="step__no mono">计划 {{ p.order }} / {{ current_task.plan_steps.length }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 步骤链：编号圆 + 说明 + 工具 + 状态章 -->
      <div class="detail__steps">
        <div class="detail__steps-head">
          <span>{{ current_task.plan_steps?.length ? '实际执行' : '执行步骤' }}</span>
          <span class="mono">{{ current_task.steps.length }} 步</span>
        </div>

        <div
          v-for="(step, i) in current_task.steps"
          :key="step.id"
          class="step"
          :data-status="step.status"
        >
          <span class="callout" aria-hidden="true">{{ String(i + 1).padStart(2, '0') }}</span>
          <div class="step__body">
            <div class="step__desc">{{ step.description }}</div>
            <div class="step__meta">
              <span v-if="step.tool_used" class="step__tool mono">{{ step.tool_used }}</span>
              <span class="step__no mono">步骤 {{ step.step_order }} / {{ current_task.steps.length }}</span>
            </div>
          </div>
          <StatusDot :status="step.status" show_text />
        </div>

        <div v-if="!current_task.steps.length" class="detail__empty">
          {{
            current_task.plan_steps?.length
              ? '计划已确认，等待执行。'
              : '计划尚未生成。plan 模式下将推送计划审核事件，请留意确认弹窗。'
          }}
        </div>
      </div>

      <div v-if="current_task.result_summary" class="detail__result">
        <span class="detail__result-label">结果摘要</span>
        <p>{{ current_task.result_summary }}</p>
      </div>

      <el-alert
        v-if="current_task.error_message"
        type="error"
        :closable="false"
        :title="`错误信息：${current_task.error_message}`"
      />

      <!-- Agent 等待输入时提交回复 -->
      <div v-if="current_task.status === 'waiting_input'" class="detail__reply">
        <el-input v-model="reply_text" placeholder="Agent 正在等待你的输入…" @keyup.enter="handle_reply" />
        <el-button type="primary" @click="handle_reply">回复</el-button>
      </div>
            </section>
          </div>
        </aside>
      </Transition>
    </Teleport>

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
          <div class="ws-field">
            <el-input v-model="create_form.workspace_path" placeholder="任务工作区绝对路径" />
            <el-button @click="ws_picker_open = true">浏览…</el-button>
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="create_visible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handle_create">创建</el-button>
      </template>
    </el-dialog>

    <!-- 工作区目录树选择器 -->
    <WorkspacePicker
      v-model="ws_picker_open"
      :initial-path="create_form.workspace_path"
      @select="(p: string) => (create_form.workspace_path = p)"
    />

    <!-- 多 Agent 拆解弹窗（P2-A8 的用户入口：调 POST /tasks/{id}/supervise） -->
    <el-dialog v-model="supervise_visible" title="拆解执行 · 多 Agent 并行" width="700px">
      <p class="tasks__plan-hint">
        父任务 #{{ supervise_parent_id }} 将拆为多个子任务，由不同 Agent
        <b>并行执行</b>，完成后由管理者汇总。执行进度见页面顶部「多 Agent 并发状态」。
      </p>
      <div
        v-for="(row, index) in supervise_rows"
        :key="index"
        class="tasks__subtask-row"
      >
        <span class="tasks__subtask-index">{{ index + 1 }}</span>
        <el-select v-model="row.agent_id" placeholder="执行 Agent" style="width: 170px">
          <el-option
            v-for="option in agent_options"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
        <el-input v-model="row.description" placeholder="子任务描述，如：统计工作区文件数量" />
        <el-button text type="danger" @click="remove_supervise_row(index)">删除</el-button>
      </div>
      <el-button text type="primary" @click="add_supervise_row">+ 添加子任务</el-button>
      <template #footer>
        <el-button @click="supervise_visible = false">取消</el-button>
        <el-button type="primary" :loading="supervise_submitting" @click="handle_supervise">
          开始并行执行
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* ============ 任务详情（执行剖面） ============ */
/*
 * 详情不是"弹窗里的时间线"，而是一张展开的剖面图：
 * 顶部标题 + 状态章，下面是一格一项的字段栏（像图纸标题栏），
 * 再往下是步骤链 —— 编号圆 + 说明 + 工具 + 状态章。
 *
 * 它只渲染在右侧抽屉里，外框/圆角/底色由抽屉给，这里不再画第二层框。
 */
.detail {
  background: transparent;
}

.detail__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-4) var(--sp-3);
  border-bottom: 1px solid var(--border-strong);
}
.detail__title {
  margin: 0;
  font-family: var(--font-latin);
  font-size: var(--fs-lg);
  font-weight: var(--fw-semibold);
  letter-spacing: -0.005em;
  color: var(--text);
  line-height: 1.3;
}

/* 字段栏：1px 网格，像标题栏 */
.detail__fields {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 1px;
  background: var(--border);
  border-bottom: 1px solid var(--border);
}
.detail__field {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  background: var(--surface);
  min-width: 0;
}
.detail__field--wide {
  grid-column: 1 / -1;
}
.detail__field span {
  flex: none;
  font-family: var(--font-cond);
  font-size: var(--fs-nano);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--text-3);
}
.detail__field b {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: var(--fs-xs);
  font-weight: var(--fw-medium);
  color: var(--text);
}

/* 进度条：剖面线填充 */
.detail__progress {
  padding: var(--sp-2) var(--sp-4) var(--sp-3);
  border-bottom: 1px solid var(--border);
}
.detail__progress-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--sp-1);
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.detail__progress-head b {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0;
  color: var(--accent-text);
}
.detail__bar {
  height: 6px;
  border-radius: var(--radius-xs);
  background: var(--surface-3);
  overflow: hidden;
}
.detail__bar i {
  display: block;
  height: 100%;
  border-radius: var(--radius-xs);
  background: var(--accent);
  /* 剖面线：叠在饱和主色上的白色细线，双主题都成立（--hatch 是淡蓝，铺在蓝底上会看不见） */
  background-image: repeating-linear-gradient(
    45deg,
    rgba(255, 255, 255, 0.3) 0 1px,
    transparent 1px 4px
  );
  transition: width var(--dur-slow) var(--ease-out);
}

/* 计划区：与执行步骤同一套编号语言，但整体更淡（它是"打算"，不是"事实"） */
.plan-block {
  border-bottom: 1px solid var(--border);
}
.plan-block__head {
  width: 100%;
  padding: var(--sp-2) var(--sp-4) var(--sp-2);
  text-align: left;
  transition: color var(--dur-fast) var(--ease-out);
}
.plan-block__head:hover {
  color: var(--accent);
}
.plan-block__right {
  display: inline-flex;
  align-items: center;
  gap: var(--sp-2);
}
.plan-block__caret {
  width: 14px;
  text-align: center;
  font-size: var(--fs-xs);
  color: var(--text-4);
}
.plan-block__caret.on {
  color: var(--accent);
}
.plan-block__body {
  padding: 0 var(--sp-4) var(--sp-1);
}
.plan-step {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr);
  align-items: flex-start;
  gap: var(--sp-2);
  padding: var(--sp-1) 0;
  border-top: 1px solid var(--border);
}
.plan-step:first-child {
  border-top: none;
}
.plan-step .callout {
  opacity: 0.7;
}
.plan-step__body {
  min-width: 0;
}
.plan-step__desc {
  font-size: var(--fs-sm);
  line-height: 1.45;
  color: var(--text-2);
}
.plan-step__meta {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  margin-top: var(--sp-1);
}

/* 步骤链 */
.detail__steps {
  padding: var(--sp-2) var(--sp-4) var(--sp-1);
}
.detail__steps-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: var(--sp-2);
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.detail__steps-head span:last-child {
  font-family: var(--font-mono);
  font-size: var(--fs-micro);
  letter-spacing: 0;
  color: var(--text-4);
}

.step {
  display: grid;
  grid-template-columns: 22px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) 0;
  border-top: 1px solid var(--border);
}
/* 失败步骤：编号圆转红 */
.step[data-status='failed'] .callout {
  border-color: var(--st-error);
  color: var(--st-error);
}
.step__body {
  min-width: 0;
}
.step__desc {
  font-size: var(--fs-sm);
  color: var(--text);
  line-height: 1.45;
}
.step__meta {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  margin-top: var(--sp-1);
}
.step__tool {
  padding: 0 var(--sp-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  letter-spacing: 0.04em;
  color: var(--accent-text);
}
.step__no {
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
}

.detail__empty {
  padding: var(--sp-3) 0 var(--sp-3);
  border-top: 1px solid var(--border);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  line-height: 1.6;
  color: var(--text-3);
}

/* 结果摘要 */
.detail__result {
  margin: 0 var(--sp-4) var(--sp-3);
  padding: var(--sp-2) var(--sp-3);
  border-left: 2px solid var(--accent);
  border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
  background: var(--accent-tint);
}
.detail__result-label {
  display: block;
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--accent-text);
}
.detail__result p {
  margin: var(--sp-1) 0 0;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text);
}

/* 等待输入时回复 */
.detail__reply {
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-4) var(--sp-3);
  border-top: 1px solid var(--border);
}
.detail__reply :deep(.el-input) {
  flex: 1;
}

/* 详情内的错误提示留出边距 */
.detail :deep(.el-alert) {
  margin: 0 var(--sp-4) var(--sp-3);
}

/* ============ 任务清单（图纸式记录） ============ */
/*
 * 这一页刻意不用表格也不用卡片：每条记录左侧是一枚编号圆 + 引线（图纸标注），
 * 右侧是一枚状态章。行与行之间只有一条发丝线，没有外框 —— 像一页清单。
 */
.ledger {
  border-top: 1px solid var(--border-strong);
  min-height: 120px;
}

.rec-row {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) auto;
  align-items: center;
  gap: var(--sp-3);
  padding: var(--sp-3) var(--sp-2) var(--sp-3) 0;
  border-bottom: 1px solid var(--border);
  cursor: pointer;
  transition: background var(--dur-fast) var(--ease-out);
}
.rec-row:hover {
  background: var(--surface-2);
}
.rec-row.is-active {
  background: var(--accent-tint);
}

/* 编号 + 引线 */
.rec-row__mark {
  display: flex;
  align-items: center;
  align-self: center;
}
.rec-row__mark .leader {
  flex: 1;
  height: 1px;
  background: var(--border-strong);
}
.rec-row.is-active .callout {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--surface);
}

.rec-row__body {
  min-width: 0;
}
.rec-row__title {
  font-size: var(--fs-md);
  font-weight: var(--fw-medium);
  color: var(--text);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.rec-row.is-active .rec-row__title {
  font-weight: var(--fw-semibold);
}
.rec-row__meta {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
  margin-top: var(--sp-1);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-3);
  white-space: nowrap;
  overflow: hidden;
}
.rec-row__sep {
  color: var(--text-4);
}
.rec-row__mode {
  padding: 0 var(--sp-1);
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: var(--fs-nano);
  letter-spacing: 0.1em;
  color: var(--text-3);
}
.rec-row__mode[data-mode='goal'] {
  border-color: var(--border-accent);
  color: var(--accent-text);
}
.rec-row__id {
  color: var(--text-4);
}

.rec-row__right {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  flex: none;
}

/* 操作区：默认半透明，悬停或键盘落入整行时完全显现（降低噪音） */
.rec-row__acts {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
  opacity: 0.6;
  transition: opacity var(--dur-mid) var(--ease-out);
}
.rec-row:hover .rec-row__acts,
.rec-row.is-active .rec-row__acts,
.rec-row:focus-within .rec-row__acts {
  opacity: 1;
}
.rec-row__act {
  padding: var(--sp-1) var(--sp-2);
  border-radius: var(--radius-sm);
  border: 1px solid var(--border);
  font-size: var(--fs-xs);
  color: var(--text-3);
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out),
    border-color var(--dur-fast) var(--ease-out);
}
.rec-row__act:hover {
  background: var(--surface-3);
  color: var(--text);
  border-color: var(--border-strong);
}
.rec-row__act--primary {
  color: var(--accent-text);
  background: var(--accent-tint);
  border-color: var(--border-accent);
}
.rec-row__act--primary:hover {
  background: var(--accent);
  color: var(--accent-contrast);
  border-color: transparent;
}

/* 页脚：清单合计 */
.ledger__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: var(--sp-2) 0 0;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.04em;
  color: var(--text-4);
}

/* 空态 */
.ledger__empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-1);
  padding: var(--sp-10) var(--sp-4);
}
.ledger__empty-mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
}
.ledger__empty-title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text-2);
}
.ledger__empty-desc {
  margin: 0;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3);
}
/* ============ 详情抽屉 ============ */
/* 不遮列表：抽屉贴在右侧，换一条任务不需要滚回顶部 */
.drawer {
  position: fixed;
  top: 54px;
  right: 0;
  bottom: 26px;
  z-index: 700;
  display: flex;
  flex-direction: column;
  background: var(--surface-elevated);
  border-left: 1px solid var(--border);
  border-top-left-radius: var(--radius-xl);
  border-bottom-left-radius: var(--radius-xl);
  box-shadow: var(--shadow-lg);
}

/* 左边缘拖拽条 */
.drawer__grip {
  position: absolute;
  left: -3px;
  top: 0;
  bottom: 0;
  width: 7px;
  z-index: 2;
  cursor: col-resize;
}
.drawer__grip:hover {
  background: var(--accent-tint);
}

.drawer__bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  padding: var(--sp-2) var(--sp-3);
  border-bottom: 1px solid var(--border-strong);
}
.drawer__label {
  font-family: var(--font-cond);
  font-size: var(--fs-xs);
  font-weight: var(--fw-semibold);
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--text-3);
}
.drawer__tools {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
}
.drawer__btn {
  width: 24px;
  height: 22px;
  display: grid;
  place-items: center;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  color: var(--text-3);
  font-size: var(--fs-xs);
  line-height: 1;
  transition:
    border-color var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.drawer__btn:hover {
  border-color: var(--accent);
  color: var(--accent);
}

.drawer__scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--sp-3);
}

/* 抽屉窄，字段栏从 4 列改 2 列，否则「开始」这种长值会被截断 */
.drawer .detail__fields {
  grid-template-columns: repeat(2, minmax(0, 1fr));
}
.drawer .detail__field--wide {
  grid-column: 1 / -1;
}

/* 抽屉滑入 */
/* 抽屉是"被推到位"的，不是弹出来的：过阻尼、零回弹，退出比进入快 */
.drawer-enter-active {
  transition:
    transform 280ms var(--ease-over),
    opacity 200ms var(--ease-over);
}
.drawer-leave-active {
  transition:
    transform 200ms var(--ease-over),
    opacity 160ms var(--ease-over);
}
.drawer-enter-from,
.drawer-leave-to {
  transform: translateX(26px);
  opacity: 0;
}
</style>