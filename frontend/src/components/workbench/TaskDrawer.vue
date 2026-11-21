<script setup lang="ts">
/**
 * 本文件用途：SE-5 右侧非模态任务详情抽屉（query `?task=` 驱动，刷新可恢复）。
 * 依据：SE-5 卡动作 3 —— 可 pin、Esc 关闭、overlay 不挤主布局宽度、
 *       steps/logs 懒加载（打开才拉，summary 态不预取）。
 * 边界：不改主容器 width / 不设全屏遮罩；z-index 低于既有 scrim(79) 与 PET 浮窗；
 *       数据只走既有 GET /tasks/{id}，不新增 IPC/依赖。
 * 能力保全（任务详情整页下线后）：原 /tasks/:id 页独有的「拆解执行 / 重新执行(person/recovery) /
 *       重试 / 等待输入回复 / token 预算」迁到本抽屉，按抽屉自己的 detail 操作，不与中栏当前任务抢状态。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  getTask,
  retryTask,
  submitTaskInput,
  superviseTask,
  stageGroup,
  stageLabel,
  type SubtaskSpec,
  type TaskDetail,
  type TaskStep
} from '@/api/task'
import { ApiError } from '@/api/request'
import { useAgentStore } from '@/stores/agent'
import { useImeEnter } from '@/composables/useImeEnter'
import { status_meta } from '@/utils/status'

const props = defineProps<{ task_id: number | null }>()
const emit = defineEmits<{ close: [] }>()

const router = useRouter()
const agent_store = useAgentStore()
const ime = useImeEnter()

const detail = ref<TaskDetail | null>(null)
const loading = ref(false)
const error = ref('')
const pinned = ref(false)
const cache = new Map<number, TaskDetail>()

const meta = computed(() => status_meta(detail.value?.status ?? ''))

const steps = computed<TaskStep[]>(() =>
  [...(detail.value?.steps ?? [])].sort((a, b) => a.step_order - b.step_order)
)

function fmt_time(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return '—'
  return d.toLocaleString('zh-CN', { hour12: false })
}

function fmt_duration(ms: number | null | undefined): string {
  const n = Number(ms ?? 0)
  if (!Number.isFinite(n) || n <= 0) return ''
  return n >= 1000 ? `${(n / 1000).toFixed(1)}s` : `${Math.round(n)}ms`
}

function error_text(err: unknown): string {
  return err instanceof Error ? err.message : String(err)
}

watch(
  () => props.task_id,
  async (id) => {
    if (id == null) {
      detail.value = null
      error.value = ''
      loading.value = false
      return
    }
    const cached = cache.get(id)
    if (cached) {
      detail.value = cached
      error.value = ''
      return
    }
    loading.value = true
    error.value = ''
    try {
      const data = await getTask(id)
      cache.set(id, data)
      if (props.task_id === id) detail.value = data
    } catch (err: unknown) {
      if (props.task_id === id) {
        detail.value = null
        error.value = error_text(err)
      }
    } finally {
      if (props.task_id === id) loading.value = false
    }
  },
  { immediate: true }
)

/* ------------- 能力保全：按抽屉自己的 detail 操作（不与中栏当前任务抢状态） ------------- */

const agent_options = computed(() =>
  agent_store.agents.map((a) => ({ label: a.name, value: a.id }))
)

const RUNNING_STATUSES = ['created', 'planning', 'executing', 'waiting_input', 'retrying']
const budget_stopped = computed(() => detail.value?.budget_exceeded === true)
const task_stage = computed(() => detail.value?.stage ?? null)
/** 终态可重试；预算叫停不提供重试（没有改预算的接口，点了也没用） */
const can_retry = computed(
  () =>
    !!detail.value &&
    !budget_stopped.value &&
    ['error', 'cancelled', 'done'].includes(String(detail.value.status))
)
/** person/recovery：执行进程失联，提供「重新执行」（复用 retry 接口） */
const needs_recovery = computed(
  () => task_stage.value === 'person/recovery' && !budget_stopped.value
)
/** person/answer：与等待输入同源，复用回复框 */
const person_answer = computed(
  () => task_stage.value === 'person/answer' && !budget_stopped.value
)
const waiting_input = computed(
  () => detail.value?.status === 'waiting_input' && !budget_stopped.value
)
/** 只有顶层任务可拆解（子任务不再二次拆分） */
const can_supervise = computed(() => !!detail.value && detail.value.parent_task_id == null)
/** 是否仍在执行（决定重试/拆解之外要不要提示「执行中」） */
const is_running = computed(
  () => !!detail.value && RUNNING_STATUSES.includes(String(detail.value.status))
)

const budget_pct = computed(() => {
  const limit = detail.value?.token_budget ?? 0
  if (!limit || limit <= 0) return 0
  const used = detail.value?.tokens_used ?? 0
  return Math.min(100, Math.round((used / limit) * 100))
})
const budget_tone = computed(() => {
  if (budget_pct.value >= 100) return 'is-over'
  if (budget_pct.value >= 80) return 'is-warn'
  return ''
})

function fmt_tokens(value: number | null | undefined): string {
  const n = Number(value ?? 0)
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`
  if (n >= 10_000) return `${(n / 1000).toFixed(1)}k`
  return n.toLocaleString('zh-CN')
}

/** 动作后刷新抽屉自己的详情（同步 cache，避免下次打开读到旧态） */
async function refresh_detail(): Promise<void> {
  const id = props.task_id
  if (id == null) return
  try {
    const data = await getTask(id)
    cache.set(id, data)
    if (props.task_id === id) detail.value = data
  } catch {
    // 刷新失败保留旧详情，不吞掉已成功的动作提示
  }
}

/* 重试 / 重新执行（person/recovery 复用 retry 接口） */
const rerun_submitting = ref(false)
const rerun_error = ref('')
async function handle_rerun(): Promise<void> {
  const task = detail.value
  if (!task || rerun_submitting.value) return
  rerun_submitting.value = true
  rerun_error.value = ''
  try {
    await retryTask(task.id)
    ElMessage.success(needs_recovery.value ? '已发起重新执行' : '已发起重试')
    await refresh_detail()
  } catch (err) {
    rerun_error.value = error_text(err)
    ElMessage.error(rerun_error.value)
  } finally {
    rerun_submitting.value = false
  }
}

/* 等待输入 / person/answer 回复 */
const reply_text = ref('')
const reply_submitting = ref(false)
async function handle_reply(): Promise<void> {
  const task = detail.value
  const content = reply_text.value.trim()
  if (!task || !content || reply_submitting.value) return
  reply_submitting.value = true
  try {
    await submitTaskInput(task.id, { content, input_type: 'text' }, { silent: true })
    reply_text.value = ''
    ElMessage.success('已回复，等待 Agent 继续执行')
    await refresh_detail()
  } catch (err) {
    const code = err instanceof ApiError ? err.code : -1
    if (code === 40001 || code === 40401 || code === 400 || code === 404) {
      // 挂起的运行上下文已不在：提示「已无法续写」并刷新详情，不重试
      ElMessage.warning('该任务已无法续写')
      await refresh_detail()
    } else {
      ElMessage.error(error_text(err))
    }
  } finally {
    reply_submitting.value = false
  }
}
/** 中文选字安全：回复框 Enter 只在真正想提交时才算提交 */
function on_reply_keydown(event: Event | KeyboardEvent): void {
  if (!(event instanceof KeyboardEvent)) return
  if (event.key !== 'Enter' || ime.is_ime_busy(event)) return
  void handle_reply()
}

/* 拆解执行 · 多 Agent 并行（原任务详情整页独有能力，迁到抽屉） */
const supervise_visible = ref(false)
const supervise_submitting = ref(false)
const supervise_rows = ref<{ agent_id: number | null; description: string }[]>([])
function open_supervise(): void {
  if (!detail.value) return
  if (agent_store.agents.length === 0) {
    void agent_store.fetchAgents({ page: 1, size: 100 }).catch(() => undefined)
  }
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
async function handle_supervise(): Promise<void> {
  const parent = detail.value
  if (!parent) return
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
    const result = await superviseTask(parent.id, { subtasks })
    supervise_visible.value = false
    ElMessage.success(
      `已拆解为 ${result.subtasks.length} 个子任务，并行执行中（进度见工作台「多 Agent 并发状态」）`
    )
    await refresh_detail()
  } catch {
    // 失败由 request.ts 统一提示
  } finally {
    supervise_submitting.value = false
  }
}

function go_usage(): void {
  void router.push('/usage')
}

function on_keydown(event: KeyboardEvent): void {
  if (event.key !== 'Escape' || props.task_id == null) return
  if (event.defaultPrevented) return
  emit('close')
}

onMounted(() => window.addEventListener('keydown', on_keydown))
onBeforeUnmount(() => window.removeEventListener('keydown', on_keydown))
</script>

<template>
  <Teleport to="body">
    <aside
      v-if="task_id != null"
      class="se-drawer"
      :class="{ 'is-pinned': pinned }"
      data-se-drawer
      role="dialog"
      aria-modal="false"
      aria-label="任务详情抽屉"
    >
      <header class="se-drawer__head">
        <div class="se-drawer__title">
          任务详情
          <span class="se-drawer__id">#{{ task_id }}</span>
        </div>
        <div class="se-drawer__acts">
          <button
            type="button"
            class="se-drawer__icon"
            :aria-pressed="pinned"
            :title="pinned ? '取消固定' : '固定抽屉'"
            @click="pinned = !pinned"
          >{{ pinned ? '📌' : '📍' }}</button>
          <button type="button" class="se-drawer__icon" aria-label="关闭任务详情" @click="emit('close')">✕</button>
        </div>
      </header>

      <div class="se-drawer__body">
        <div v-if="loading" class="se-drawer__state">加载任务详情中…</div>
        <div v-else-if="error" class="se-drawer__state is-error">加载失败：{{ error }}</div>
        <template v-else-if="detail">
          <div class="se-drawer__summary">
            <div class="se-drawer__line se-drawer__line--title">{{ detail.title }}</div>
            <div class="se-drawer__meta">
              <span
                class="se-drawer__status"
                :style="{ color: meta.color, background: meta.tint }"
              >{{ meta.label }}</span>
              <span
                v-if="task_stage"
                class="se-drawer__stage"
                :class="`se-drawer__stage--${stageGroup(task_stage)}`"
              >{{ stageLabel(task_stage) }}</span>
              <span v-if="is_running" class="se-drawer__running">执行中</span>
              <span v-if="detail.started_at">开始 {{ fmt_time(detail.started_at) }}</span>
              <span v-if="detail.completed_at">结束 {{ fmt_time(detail.completed_at) }}</span>
            </div>
            <p v-if="detail.result_summary" class="se-drawer__result">{{ detail.result_summary }}</p>
            <p v-if="detail.error_message" class="se-drawer__error">{{ detail.error_message }}</p>
          </div>

          <!-- 能力保全：原 /tasks/:id 整页独有动作迁到抽屉，按抽屉自己的 detail 操作 -->
          <div
            v-if="can_supervise || can_retry || needs_recovery"
            class="se-drawer__actions"
            data-se-drawer-actions
          >
            <button
              v-if="can_supervise"
              type="button"
              class="se-drawer__act"
              title="把该任务拆成多个子任务并行执行"
              @click="open_supervise"
            >拆解执行</button>
            <button
              v-if="can_retry || needs_recovery"
              type="button"
              class="se-drawer__act se-drawer__act--primary"
              :disabled="rerun_submitting"
              @click="handle_rerun"
            >{{ rerun_submitting ? '提交中…' : (needs_recovery ? '重新执行' : '重试') }}</button>
          </div>

          <!-- person/recovery：执行进程失联说明（动作按钮在上方动作条） -->
          <div v-if="needs_recovery" class="se-drawer__recovery">
            <p class="se-drawer__recovery-text">
              执行进程已中断（stage=person/recovery），可重新执行本轮任务。
            </p>
            <p v-if="rerun_error" class="se-drawer__error">{{ rerun_error }}</p>
          </div>

          <!-- token 预算：设了才显示；budget_exceeded 直接读字段 -->
          <div v-if="detail.token_budget" class="se-drawer__budget">
            <div class="se-drawer__budget-head">
              <span>token 预算</span>
              <b>
                {{ fmt_tokens(detail.tokens_used) }} / {{ fmt_tokens(detail.token_budget) }}
                <span class="se-drawer__budget-pct">{{ budget_pct }}%</span>
              </b>
            </div>
            <div class="se-drawer__budget-bar">
              <i :class="budget_tone" :style="{ width: `${budget_pct}%` }" />
            </div>
            <p v-if="budget_stopped" class="se-drawer__budget-over">预算已用尽，无法在此续跑</p>
            <p v-else-if="budget_pct >= 80 && budget_pct < 100" class="se-drawer__budget-warn">
              已用超过 80%，接近上限。
            </p>
          </div>

          <!-- 预算叫停：没有挂起的图，回复无处可去，给明确的下一步 -->
          <div v-if="budget_stopped" class="se-drawer__budget-stop">
            <p>预算已用尽，本次执行已停止，结果以上方记录为准。</p>
            <button type="button" class="se-drawer__act" @click="go_usage">去调预算</button>
          </div>

          <!-- 等待输入 / person/answer（且非预算叫停）：复用回复框，中文选字安全 -->
          <div
            v-else-if="waiting_input || person_answer"
            class="se-drawer__reply"
            @compositionend="ime.on_composition_end"
          >
            <el-input
              v-model="reply_text"
              placeholder="Agent 正在等待你的输入…"
              @keydown="on_reply_keydown"
            />
            <el-button type="primary" :loading="reply_submitting" @click="handle_reply">回复</el-button>
          </div>

          <section class="se-drawer__section">
            <h3 class="se-drawer__section-title">执行步骤（{{ steps.length }}）</h3>
            <p v-if="!steps.length" class="se-drawer__state">暂无步骤记录。</p>
            <ol v-else class="se-drawer__steps">
              <li v-for="step in steps" :key="step.id" class="se-drawer__step">
                <details>
                  <summary class="se-drawer__step-sum">
                    <span class="se-drawer__step-order">{{ step.step_order }}</span>
                    <span class="se-drawer__step-desc">{{ step.description }}</span>
                    <span v-if="step.tool_used" class="se-drawer__step-tool">{{ step.tool_used }}</span>
                    <span class="se-drawer__step-status" :class="`is-${step.status}`">{{ step.status }}</span>
                    <span v-if="step.duration_ms" class="se-drawer__step-time">{{ fmt_duration(step.duration_ms) }}</span>
                  </summary>
                  <div class="se-drawer__step-extra">
                    <p v-if="step.input_params" class="se-drawer__kv">
                      <span>参数</span>
                      <code>{{ JSON.stringify(step.input_params) }}</code>
                    </p>
                    <p v-if="step.output_result" class="se-drawer__kv">
                      <span>结果</span>
                      <code>{{ step.output_result }}</code>
                    </p>
                  </div>
                </details>
              </li>
            </ol>
          </section>
        </template>
      </div>
    </aside>

    <!-- 多 Agent 拆解弹窗（原任务详情整页独有入口，迁到抽屉；模态表单，非抽屉本体遮罩） -->
    <el-dialog v-model="supervise_visible" title="拆解执行 · 多 Agent 并行" width="700px">
      <p class="supervise__hint">
        父任务 #{{ detail?.id }} 将拆为多个子任务，由不同 Agent
        <b>并行执行</b>，完成后由管理者汇总。进度见工作台「多 Agent 并发状态」。
      </p>
      <div v-for="(row, index) in supervise_rows" :key="index" class="supervise__row">
        <span class="supervise__index">{{ index + 1 }}</span>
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
      <el-button text type="primary" @click="add_supervise_row">＋ 添加子任务</el-button>
      <template #footer>
        <el-button @click="supervise_visible = false">取消</el-button>
        <el-button type="primary" :loading="supervise_submitting" @click="handle_supervise">
          开始并行执行
        </el-button>
      </template>
    </el-dialog>
  </Teleport>
</template>

<style scoped>
.se-drawer {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  width: min(420px, 92vw);
  display: flex;
  flex-direction: column;
  background: var(--surface-1, #1e1f22);
  color: var(--text-1, #e6e6e6);
  border-left: 1px solid var(--border-1, rgba(127, 127, 127, 0.25));
  box-shadow: -12px 0 32px rgba(0, 0, 0, 0.28);
  /* overlay：不参与主布局宽度计算（与主容器 width 解耦），层级低于 scrim(79) */
  z-index: 40;
}

.se-drawer.is-pinned {
  border-left-color: var(--accent, #4c9aff);
}

.se-drawer__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-1, rgba(127, 127, 127, 0.2));
}

.se-drawer__title {
  font-size: 14px;
  font-weight: 600;
}

.se-drawer__id {
  margin-left: 6px;
  color: var(--text-3, #9b9b9b);
  font-weight: 400;
}

.se-drawer__acts {
  display: flex;
  gap: 4px;
}

.se-drawer__icon {
  border: 0;
  background: transparent;
  color: inherit;
  font-size: 14px;
  padding: 4px 6px;
  border-radius: 6px;
  cursor: pointer;
}

.se-drawer__icon:hover {
  background: var(--surface-3, rgba(127, 127, 127, 0.16));
}

.se-drawer__body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 12px 14px 24px;
}

.se-drawer__state {
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.se-drawer__state.is-error,
.se-drawer__error {
  color: var(--st-error, #ff5a47);
}

.se-drawer__line--title {
  font-size: 14px;
  font-weight: 600;
}

.se-drawer__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.se-drawer__status {
  padding: 1px 6px;
  border-radius: 999px;
  font-size: 11px;
}

.se-drawer__result,
.se-drawer__error {
  margin: 8px 0 0;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
}

.se-drawer__section {
  margin-top: 16px;
}

.se-drawer__section-title {
  margin: 0 0 8px;
  font-size: 13px;
  color: var(--text-2, inherit);
}

.se-drawer__steps {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.se-drawer__step {
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.18));
  border-radius: 8px;
  padding: 6px 8px;
  font-size: 12px;
}

.se-drawer__step-sum {
  display: flex;
  gap: 8px;
  align-items: baseline;
  cursor: pointer;
  list-style: none;
}

.se-drawer__step-sum::-webkit-details-marker {
  display: none;
}

.se-drawer__step-order {
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.se-drawer__step-desc {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.se-drawer__step-tool,
.se-drawer__step-time {
  color: var(--text-3, #9b9b9b);
}

.se-drawer__step-status.is-error,
.se-drawer__step-status.is-failed {
  color: var(--st-error, #ff5a47);
}

.se-drawer__step-status.is-running {
  color: var(--st-running, #4c9aff);
}

.se-drawer__step-extra {
  margin-top: 6px;
  border-top: 1px dashed var(--border-1, rgba(127, 127, 127, 0.18));
  padding-top: 6px;
}

.se-drawer__kv {
  margin: 4px 0;
  display: flex;
  gap: 8px;
  align-items: flex-start;
}

.se-drawer__kv span {
  flex: none;
  color: var(--text-3, #9b9b9b);
}

.se-drawer__kv code {
  flex: 1;
  min-width: 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-size: 11px;
}

/* ---- 能力保全：stage / 执行中 / 动作条 / 恢复 / 预算 / 回复 ---- */
.se-drawer__stage {
  padding: 1px 7px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
}
.se-drawer__stage--person {
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.16));
  color: var(--st-waiting, #e3a72f);
}
.se-drawer__stage--working {
  background: var(--st-running-tint, rgba(47, 208, 138, 0.15));
  color: var(--st-running, #2fd08a);
}
.se-drawer__stage--ended {
  background: var(--st-done-tint, rgba(91, 155, 255, 0.16));
  color: var(--st-done, #5b9bff);
}
.se-drawer__stage--idle {
  background: var(--st-idle-tint, rgba(102, 124, 141, 0.16));
  color: var(--st-idle, #667c8d);
}

.se-drawer__running {
  color: var(--st-running, #2fd08a);
}

.se-drawer__actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 12px;
}

.se-drawer__act {
  border: 1px solid var(--border-1, rgba(127, 127, 127, 0.3));
  background: transparent;
  color: var(--text-1, #e6e6e6);
  font-size: 12px;
  padding: 5px 12px;
  border-radius: 999px;
  cursor: pointer;
  transition: background 0.15s ease, border-color 0.15s ease;
}
.se-drawer__act:hover:not(:disabled) {
  background: var(--surface-3, rgba(127, 127, 127, 0.16));
}
.se-drawer__act:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
.se-drawer__act--primary {
  border-color: var(--accent, #4c9aff);
  color: var(--accent, #4c9aff);
}

.se-drawer__recovery {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.12));
}
.se-drawer__recovery-text {
  margin: 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}

.se-drawer__budget {
  margin-top: 12px;
}
.se-drawer__budget-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.se-drawer__budget-head b {
  color: var(--text-1, #e6e6e6);
  font-variant-numeric: tabular-nums;
}
.se-drawer__budget-pct {
  margin-left: 6px;
  color: var(--text-3, #9b9b9b);
}
.se-drawer__budget-bar {
  margin-top: 6px;
  height: 6px;
  border-radius: 999px;
  background: var(--surface-3, rgba(127, 127, 127, 0.2));
  overflow: hidden;
}
.se-drawer__budget-bar i {
  display: block;
  height: 100%;
  border-radius: 999px;
  background: var(--accent, #4c9aff);
  transition: width 0.3s ease;
}
.se-drawer__budget-bar i.is-warn {
  background: var(--st-waiting, #e3a72f);
}
.se-drawer__budget-bar i.is-over {
  background: var(--st-error, #ff5a47);
}
.se-drawer__budget-over {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--st-error, #ff5a47);
}
.se-drawer__budget-warn {
  margin: 6px 0 0;
  font-size: 12px;
  color: var(--st-waiting, #e3a72f);
}

.se-drawer__budget-stop {
  margin-top: 12px;
  padding: 10px;
  border-radius: 8px;
  border: 1px solid var(--st-error, #ff5a47);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.se-drawer__budget-stop p {
  margin: 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-2, #b4b4b4);
}

.se-drawer__reply {
  margin-top: 12px;
  display: flex;
  gap: 8px;
  align-items: center;
}
.se-drawer__reply .el-input {
  flex: 1;
  min-width: 0;
}

/* ---- 拆解弹窗（slot 内容随 scope id teleport，scoped 仍生效） ---- */
.supervise__hint {
  margin: 0 0 12px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}
.supervise__row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.supervise__index {
  width: 20px;
  flex: none;
  text-align: center;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.supervise__row .el-input {
  flex: 1;
  min-width: 0;
}

@media (prefers-reduced-motion: reduce) {
  .se-drawer {
    box-shadow: none;
  }
  .se-drawer__act,
  .se-drawer__budget-bar i {
    transition: none;
  }
}
</style>