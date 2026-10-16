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
import { computed, onMounted, ref, watch } from 'vue'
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
import type { Attachment } from '@/api/task'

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
const composer_agent_id = ref<number | null>(null)
const composer_workspace = ref('')
const composer_mode = ref<'plan' | 'goal'>('plan')
/** 输入条文本（可被首页建议 chips 预填） */
const composer_text = ref('')
/** 输入条附件（用户可增删；随「创建任务」提交为 attachments） */
const composer_attachments = ref<Attachment[]>([])

/** 空态建议 chips：与 P1 真实 Skill 对应，不臆造能力 */
const starter_chips = [
  '读一下工作区里的文件',
  '在工作区里搜索一份文件',
  '看一下当前的系统资源占用',
  '把结果写成一份报告',
  '搜索今天的 AI 新闻',
  '抓取某个网页的内容'
]

/* -------------------------------- 数据派生 -------------------------------- */

/** 左栏「对话」列表：真实任务列表（每个任务视为一条会话线程） */
const conversations = computed<WorkbenchConversationItem[]>(() =>
  task_store.tasks.map((t) => ({ id: t.id, title: t.title || '', status: String(t.status) }))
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
      : []
  }
})

/** 中栏会话消息：按当前任务过滤（历史来自 conversations 接口，增量来自 WS） */
const messages = computed<WorkbenchMessage[]>(() => {
  const task = task_store.current_task
  if (!task) return []
  const list: WorkbenchMessage[] = task_store.messages
    .filter((m) => m.task_id === task.id)
    .map((m) => ({
      id: m.id,
      task_id: m.task_id,
      role: m.role,
      content: m.content,
      created_at: m.created_at,
      metadata: m.metadata as WorkbenchMessageMetadata | undefined
    }))
  // 任务原始指令作为首条用户气泡（真实：TaskDetail.input_text）
  if (task.input_text) {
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

/** 输入条提交语义提示（明确告知提交方式，不臆造会话内追问接口） */
const composer_hint = computed(() => {
  if (waiting_input.value) {
    return '当前任务正在等待输入：发送将直接回复该任务（POST /api/v1/tasks/{id}/input）。'
  }
  return '会话内追问暂无对应接口：发送将以「创建任务」方式提交（执行 Agent + 命令模式 + 工作区），随后由实时事件填充会话。'
})

const composer_disabled = computed(() => !waiting_input.value && !composer_agent_id.value)
const composer_submit_label = computed(() => (waiting_input.value ? '回复' : '创建任务'))

/* --------------------------------- 生命周期 -------------------------------- */

onMounted(() => {
  void load_all()
})

/** 「+ 新建任务」：清空选择回到空态英雄区（由 ui.store 开关驱动，与侧栏解耦） */
function start_new_task(): void {
  selected_task_id.value = null
  composer_text.value = ''
  composer_attachments.value = []
}
watch(
  () => ui.new_task_open,
  (open) => {
    if (open) {
      start_new_task()
      ui.closeNewTask()
    }
  }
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
    const created = await task_store.createTask({
      agent_id: composer_agent_id.value,
      input_text: text,
      input_type: 'text',
      command_mode: composer_mode.value,
      workspace_path: composer_workspace.value,
      attachments: composer_attachments.value.length ? composer_attachments.value : null
    })
    if (composer_mode.value === 'goal') {
      await task_store.executeTask(created.task_id)
    }
    ElMessage.success(composer_mode.value === 'plan' ? '任务已创建，等待计划确认' : '任务已启动')
    await task_store.fetchTasks({ page: 1, size: 50 })
    await select_task(created.task_id)
  } catch {
    // 统一错误提示
  } finally {
    submitting.value = false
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
    />

    <div class="workbench__center-col">
      <div v-if="error_message" class="workbench__error">
        <span>加载失败：{{ error_message }}</span>
        <button class="btn btn-ghost btn-sm" @click="load_all()">重试</button>
      </div>

      <!-- 空态：Copilot 式居中英雄区（问候 + 输入卡 + 建议 chips + 极光光晕） -->
      <div v-if="!header" class="hero">
        <span class="hero__glow" aria-hidden="true" />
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

        <ul class="hero__chips">
          <li v-for="c in starter_chips" :key="c">
            <button type="button" @click="composer_text = c">{{ c }}</button>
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
          @submit="handle_submit"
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
  gap: 12px;
  margin: 10px 16px 0;
  padding: 8px 12px;
  border-radius: var(--radius-sm);
  background: var(--st-error-tint);
  color: var(--st-error);
  font-size: 12px;
}

/* ======================= 空态英雄区（Copilot 骨架 + Gemini 光晕） ======================= */
.hero {
  position: relative;
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 16px;
  padding: 24px 32px 48px;
  overflow: auto;
}
.hero__glow {
  position: absolute;
  top: 40%;
  left: 50%;
  width: 640px;
  height: 320px;
  max-width: 90vw;
  transform: translate(-50%, -50%);
  pointer-events: none;
  background: radial-gradient(
    ellipse at center,
    color-mix(in srgb, var(--accent) 26%, transparent) 0%,
    transparent 68%
  );
  filter: blur(28px);
}
.hero__title {
  position: relative;
  margin: 0;
  font-size: 26px;
  font-weight: 600;
  color: var(--text-1);
  text-align: center;
}
.hero__sub {
  position: relative;
  margin: -8px 0 6px;
  font-size: 13px;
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
  border-radius: 16px;
  box-shadow: var(--shadow-lg);
}
.hero__chips {
  position: relative;
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin: 2px 0 0;
  padding: 0;
  list-style: none;
  max-width: 720px;
}
.hero__chips button {
  padding: 7px 14px;
  border-radius: 999px;
  font-size: 12px;
  color: var(--text-2);
  background: var(--surface);
  border: 1px solid var(--border);
  transition: border-color 0.15s ease, color 0.15s ease, background 0.15s ease;
}
.hero__chips button:hover {
  color: var(--text-1);
  border-color: var(--accent);
  background: var(--accent-tint);
}
</style>