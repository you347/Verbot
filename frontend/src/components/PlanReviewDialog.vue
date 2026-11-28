<script setup lang="ts">
/**
 * 计划确认（plan 模式的会签）—— 可编辑 + 保存 + 确认。
 *
 * <p>为什么做成全局组件：plan_review 是 WebSocket 事件，用户可能在任何页面。
 * 之前这个弹窗只写在任务页里，于是在工作台新建 plan 任务后，计划到了却没人看见 ——
 * 任务卡在"等待输入"，用户以为系统坏了。</p>
 *
 * <p>接口边界（2026-10-30 收口）：`PUT /api/v1/tasks/{task_id}/plan-steps` 与
 * `POST /tasks/{id}/confirm` 的 `modified_steps` 共用同一套校验与状态约束（仅 `planning` 可改）。
 * 若该入口不可用（404），把「任务不存在或计划入口不可用」如实显示在弹窗里 —— 不伪造成功、不假装保存。</p>
 *
 * <p>状态约束：仅 `planning` 可改计划；服务端 403/409 时把可读原因显示在弹窗内。</p>
 */
import { computed, reactive, ref, watch } from 'vue'
import { useTaskStore } from '@/stores/task'
import { http, ApiError } from '@/api/request'
import type { TaskPlanStep, TaskPlanStepsData } from '@/api/task'
import { plan_edit_tick } from '@/components/workbench/planEditor'

const task_store = useTaskStore()

const plan = computed(() => task_store.plan_review)

/** R-02：计划在挂起期间被 plan_updated 刷新 → 提示重新确认 */
const plan_was_updated = computed(() => task_store.plan_updated)

/** 计划版本 / hash 摘要（旧事件无 hash 时不显示，不伪造） */
const plan_version = computed<number | null>(() => {
  const value = plan.value?.plan_version
  return typeof value === 'number' ? value : null
})
const plan_hash = computed(() => (plan.value?.plan_hash ? String(plan.value.plan_hash) : ''))
const plan_hash_short = computed(() => (plan_hash.value ? plan_hash.value.slice(0, 12) : ''))

const visible = computed({
  get: () => plan.value !== null,
  set: (v: boolean) => {
    if (!v) task_store.clearPlanReview()
  }
})

const submitting = ref(false)

/** 编辑态 */
const editing = ref(false)
/** 编辑草稿（真实计划步骤的副本；不在前端编造步骤） */
const draft = reactive<TaskPlanStep[]>([])
/** 弹窗内的可读错误（接口未开放 / 403 / 409 …） */
const inline_error = ref('')
/** R-02：可选意见（拒绝原因 / 修改说明），随决策透传 */
const instruction = ref('')

/** 步骤总数（用于编号 N/M） */
const total = computed(() => (editing.value ? draft.length : plan.value?.steps.length ?? 0))

/** 至少保留一步（服务端也要求非空） */
const can_remove = computed(() => draft.length > 1)

/**
 * 是否提前提示「可能已锁定」。
 *
 * 注意：不能用 `current_task.status` 去**禁用**按钮。plan_review 事件到达时，
 * Java 侧的 task.status 可能还没从 executing 翻到 waiting_input（实测存在这个竞态），
 * 用陈旧状态拦下确认只会让用户永远确认不了计划。状态约束以服务端 403/409 为最终裁决。
 */
const task_status = computed(() => {
  const p = plan.value
  const t = task_store.current_task
  if (!p || !t || t.id !== p.task_id) return ''
  return String(t.status)
})

/** 仅用于提示文案；不阻断操作 */
const lock_hint = computed(() => {
  if (!task_status.value) return ''
  if (task_status.value === 'planning' || task_status.value === 'waiting_input') return ''
  return `客户端缓存的任务状态为 ${task_status.value}，可能与计划事件不同步；以服务端返回为准。`
})

/** 把待确认计划复制成草稿 */
function reset_draft(): void {
  draft.splice(0, draft.length)
  for (const step of plan.value?.steps ?? []) {
    draft.push({ order: step.order, description: step.description, tool: step.tool })
  }
}

watch(
  // task_id + plan_hash：同一任务被 plan_updated 刷新（hash 变化）时也要重置草稿/编辑态
  () => [plan.value?.task_id, plan.value?.plan_hash],
  () => {
    editing.value = false
    inline_error.value = ''
    instruction.value = ''
    reset_draft()
  },
  { immediate: true }
)

// 追踪面板「改计划」→ 进入编辑态（信号来自 workbench/planEditor.ts）
watch(plan_edit_tick, () => {
  if (!plan.value) return
  if (!editing.value) {
    reset_draft()
    editing.value = true
  }
})

function start_edit(): void {
  reset_draft()
  inline_error.value = ''
  editing.value = true
}

function cancel_edit(): void {
  reset_draft()
  inline_error.value = ''
  editing.value = false
}

function add_step(): void {
  draft.push({ order: draft.length + 1, description: '', tool: 'none' })
}

function remove_step(index: number): void {
  if (!can_remove.value) return
  draft.splice(index, 1)
}

/** 草稿 → 提交体（去首尾空白，order 按数组顺序重排 1..N，空描述直接拦下） */
function build_steps(): TaskPlanStep[] | null {
  const steps = draft.map((s, i) => ({
    order: i + 1,
    description: String(s.description ?? '').trim(),
    tool: String(s.tool ?? 'none').trim() || 'none'
  }))
  if (!steps.length) {
    inline_error.value = '计划至少需要一步。'
    return null
  }
  if (steps.some((s) => !s.description)) {
    inline_error.value = '每一步都要填写描述（服务端会以 400 拒绝空描述）。'
    return null
  }
  return steps
}

/** 接口错误 → 可读文案（404 = 任务/入口不可用；403/409 = 权限/状态） */
function readable_error(error: unknown, action: string): string {
  if (error instanceof ApiError) {
    if (error.code === 40401 || error.code === 404) {
      return `任务不存在或计划入口不可用：${error.message || 'PUT /api/v1/tasks/{task_id}/plan-steps 返回 404'}`
    }
    if (error.code === 40301 || error.code === 403) {
      return `无权修改该任务：${error.message}`
    }
    if (error.code === 409 || error.code === 40901 || error.code === 40902 || error.code === 40903) {
      return `任务不在 planning 状态，计划已锁定：${error.message}`
    }
    return `${action}失败：${error.message}`
  }
  return `${action}失败：${error instanceof Error ? error.message : '未知错误'}`
}

/** 保存计划（只保存、不触发执行；契约 PUT /tasks/{id}/plan-steps） */
async function save_plan(): Promise<boolean> {
  const pending = plan.value
  if (!pending || submitting.value) return false
  const steps = build_steps()
  if (!steps) return false
  inline_error.value = ''
  submitting.value = true
  try {
    // R-02：保存只改计划；响应带 plan_hash/plan_version，必须回填到待确认计划，
    // 否则随后的确认会因 hash 已变化而被服务端判为 plan_stale。
    const data = await http.put<TaskPlanStepsData>(
      `/api/v1/tasks/${pending.task_id}/plan-steps`,
      { steps },
      { silent: true }
    )
    // 用服务端返回的计划（order 已重排）回填草稿与待确认计划
    if (data?.plan_steps?.length) {
      task_store.plan_review = {
        ...pending,
        steps: data.plan_steps.map((s, i) => ({
          order: s.order ?? i + 1,
          description: String(s.description ?? ''),
          tool: String(s.tool ?? 'none').trim() || 'none'
        })),
        plan_hash: data.plan_hash ?? pending.plan_hash ?? null,
        plan_version: data.plan_version ?? pending.plan_version ?? null
      }
      reset_draft()
    }
    ElMessage.success('计划已保存（尚未执行）')
    editing.value = false
    return true
  } catch (error) {
    inline_error.value = readable_error(error, '保存计划')
    return false
  } finally {
    submitting.value = false
  }
}

/**
 * 提交计划决策（R-02）：
 * - approve：确认执行；
 * - edit：修改后确认（必须带 modified_steps，由服务端先落库再续跑）；
 * - reject：拒绝计划（任务 cancelled，Java 不调用 stop）。
 *
 * `expected_plan_hash` 原样回传弹窗里看到的计划 hash；服务端发现计划已更新时返回
 * 409 plan_stale，弹窗提示「计划已更新，请重新确认」而不是假装成功。
 */
async function submit_decision(decision: 'approve' | 'edit' | 'reject'): Promise<void> {
  const pending = plan.value
  if (!pending || submitting.value) return

  let modified: TaskPlanStep[] | null = null
  if (decision === 'edit') {
    modified = build_steps()
    if (!modified) return
  }

  inline_error.value = ''
  submitting.value = true
  try {
    await task_store.confirmPlan(pending.task_id, {
      confirmed: decision !== 'reject',
      decision,
      expected_plan_hash: pending.plan_hash ?? null,
      instruction: instruction.value.trim() || null,
      // 契约 TaskConfirmRequest.modified_steps 即 TaskPlanStep[]，直接传编辑后的真实步骤
      modified_steps: modified
    })
    ElMessage.success(
      decision === 'approve'
        ? '计划已确认，开始执行'
        : decision === 'edit'
          ? '修改已保存，开始执行'
          : '计划已拒绝'
    )
    // 拉一次详情：状态章要立刻从「等待输入」变成「执行中」或「已取消」
    await task_store.fetchTaskDetail(pending.task_id).catch(() => undefined)
    await task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
  } catch (error) {
    inline_error.value = readable_error(
      error,
      decision === 'approve' ? '确认计划' : decision === 'edit' ? '保存并确认' : '拒绝计划'
    )
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <el-dialog v-model="visible" width="640px" :close-on-click-modal="false">
    <template #header>
      <div class="ph">
        <span class="ph__title">计划确认</span>
        <span v-if="plan" class="ph__no">任务 № {{ plan.task_id }}</span>
        <span v-if="plan_version !== null" class="ph__tag" data-r02-plan-version>v{{ plan_version }}</span>
        <span v-if="plan_hash_short" class="ph__hash" :title="plan_hash">#{{ plan_hash_short }}</span>
        <span v-if="editing" class="ph__tag">编辑中</span>
      </div>
    </template>

    <p class="intro">
      Agent 已生成执行计划。<b>确认</b>后开始逐步执行，<b>拒绝</b>则终止本次任务。
      <template v-if="!editing">如需调整，可先<b>修改计划</b>。</template>
    </p>

    <!-- R-02：计划在挂起期间被 edit/revise 更新 -->
    <p v-if="plan_was_updated" class="inline-note inline-note--updated" data-r02-plan-updated>
      计划已更新，请重新确认（旧计划不能直接执行）。
    </p>

    <p v-if="lock_hint" class="inline-note">{{ lock_hint }}</p>

    <div class="plan">
      <div class="plan__head">
        <span>执行步骤</span>
        <span>{{ total }} 步</span>
      </div>

      <!-- 只读态 -->
      <template v-if="!editing">
        <div
          v-for="(step, i) in plan?.steps ?? []"
          :key="`${step.order}-${i}`"
          class="step"
        >
          <span class="step__no">{{ String(i + 1).padStart(2, '0') }}</span>
          <div class="step__body">
            <div class="step__desc">{{ step.description }}</div>
            <div class="step__meta">
              <span v-if="step.tool" class="step__tool">{{ step.tool }}</span>
              <span class="step__seq">步骤 {{ step.order }} / {{ total }}</span>
            </div>
          </div>
        </div>
      </template>

      <!-- 编辑态：改描述、改工具、增删步骤（PUT 未上线时会明确提示） -->
      <template v-else>
        <div v-for="(step, i) in draft" :key="`draft-${i}`" class="edit-row">
          <span class="step__no">{{ String(i + 1).padStart(2, '0') }}</span>
          <div class="edit-row__fields">
            <textarea
              v-model="step.description"
              class="edit-input edit-input--desc"
              rows="2"
              placeholder="这一步要做什么（必填）"
            />
            <input
              v-model="step.tool"
              class="edit-input edit-input--tool"
              placeholder="预期工具（不需要工具时填 none）"
            />
          </div>
          <button
            type="button"
            class="edit-remove"
            :disabled="!can_remove"
            :title="can_remove ? '删除这一步' : '至少保留一步'"
            aria-label="删除这一步"
            @click="remove_step(i)"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
              <path d="M4 7h16M9 7V5h6v2M6 7l1 13h10l1-13" />
            </svg>
          </button>
        </div>
        <button type="button" class="edit-add" @click="add_step">＋ 添加一步</button>
      </template>

      <div v-if="!total" class="plan__empty">计划为空（运行时未返回步骤）</div>
    </div>

    <!-- R-02：可选意见（拒绝原因 / 修改说明），随决策透传 Java → Python -->
    <div class="opinion">
      <label class="opinion__label" for="r02-plan-instruction">意见（可选）</label>
      <input
        id="r02-plan-instruction"
        v-model="instruction"
        class="edit-input"
        maxlength="500"
        placeholder="拒绝原因 / 修改说明，例如：改成只读，不要写盘"
        data-r02-plan-instruction
      />
    </div>

    <!-- 接口错误：直接显示在这里（404 → 功能未开放；403/409 → 可读原因） -->
    <p v-if="inline_error" class="inline-error">{{ inline_error }}</p>

    <p class="note">
      确认即开始执行；执行中仍可随时停止。
      <template v-if="editing">编辑后的计划只有点「保存并确认」才会随确认提交；单独「保存」不触发执行。</template>
    </p>

    <template #footer>
      <template v-if="!editing">
        <el-button :disabled="submitting" @click="submit_decision('reject')">拒绝计划</el-button>
        <el-button :disabled="submitting" @click="start_edit">修改计划</el-button>
        <el-button type="primary" :loading="submitting" @click="submit_decision('approve')">
          确认执行
        </el-button>
      </template>
      <template v-else>
        <el-button :disabled="submitting" @click="cancel_edit">放弃修改</el-button>
        <el-button :loading="submitting" @click="save_plan">保存计划</el-button>
        <el-button type="primary" :loading="submitting" @click="submit_decision('edit')">
          保存并确认
        </el-button>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
/* ---------- 标题 ---------- */
.ph {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.ph__title {
  font-size: 16px;
  font-weight: 600;
  color: var(--text, #ececec);
}
.ph__no {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.ph__tag {
  padding: 1px 8px;
  border-radius: var(--radius-pill, 999px);
  background: var(--accent-tint, rgba(255, 255, 255, 0.1));
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.ph__hash {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.intro {
  margin: 0 0 8px;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}
.intro b {
  font-weight: 600;
  color: var(--text, #ececec);
}

.inline-note {
  margin: 0 0 8px;
  padding: 6px 10px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.14));
  font-size: 12px;
  color: var(--st-waiting, #e3a72f);
}
.inline-note--updated {
  background: var(--accent-tint, rgba(90, 160, 255, 0.16));
  color: var(--accent, #5aa0ff);
}

.inline-error {
  margin: 8px 0 0;
  padding: 8px 10px;
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  font-size: 12px;
  line-height: 1.5;
  color: var(--st-error, #ff5a47);
}

/* ---------- 计划表 ---------- */
.plan {
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  background: var(--surface, #262626);
  overflow: hidden;
}
.plan__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 12px;
  background: var(--surface-2, #2b2b2b);
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 12px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}

.step {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr);
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.step:first-of-type {
  border-top: none;
}
.step__no {
  padding-top: 1px;
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}
.step__body {
  min-width: 0;
}
.step__desc {
  font-size: 14px;
  line-height: 1.5;
  color: var(--text, #ececec);
}
.step__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-top: 4px;
}
.step__tool {
  padding: 0 6px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.step__seq {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 编辑行 */
.edit-row {
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) 28px;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}
.edit-row:first-of-type {
  border-top: none;
}
.edit-row__fields {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
}
.edit-input {
  width: 100%;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-3, #303030);
  font-family: inherit;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text, #ececec);
  padding: 6px 8px;
  resize: vertical;
}
.edit-input::placeholder {
  color: var(--text-3, #9b9b9b);
}
.edit-input:focus {
  outline: 2px solid var(--ring, rgba(255, 255, 255, 0.3));
  outline-offset: 1px;
}
.edit-input--tool {
  max-width: 260px;
  resize: none;
}
.edit-remove {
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
.edit-remove:hover:not(:disabled) {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.14));
  color: var(--st-error, #ff5a47);
}
.edit-remove:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}
.edit-add {
  display: block;
  width: calc(100% - 24px);
  margin: 4px 12px 12px;
  padding: 6px 0;
  border: 1px dashed var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-md, 8px);
  background: transparent;
  font-family: inherit;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
}
.edit-add:hover {
  border-color: var(--accent);
  color: var(--text, #ececec);
}

.plan__empty {
  padding: 12px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 可选意见 */
.opinion {
  margin-top: 8px;
}
.opinion__label {
  display: block;
  margin-bottom: 4px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.note {
  margin: 8px 0 0;
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-3, #9b9b9b);
}
</style>
