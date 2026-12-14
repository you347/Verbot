/**
 * 本文件用途：计划审核（plan 模式会签）的可复用状态与动作 —— 全局弹窗（PlanReviewDialog）
 * 与工作台内联计划卡（InlinePlanCard）共用同一套实现。
 *
 * 依据契约：
 *   - contracts/ws/events.md 5.5 plan_review / 5.11 plan_updated
 *   - contracts/openapi/java-api.yaml#taskUpdatePlanSteps（PUT /tasks/{task_id}/plan-steps，只保存不执行）
 *   - contracts/openapi/java-api.yaml#taskConfirmPlan（POST /tasks/{id}/confirm；陈旧 hash → 409 + plan_stale）
 *
 * 主要责任：
 *   1. 待确认计划 → 草稿（编辑 / 增删步骤）→ 保存（仅改计划）或三决策（approve / edit / reject）；
 *   2. 保存后用服务端返回的 plan_hash / plan_version 回填，否则随后的确认必被判 plan_stale；
 *   3. plan_updated 与 409 plan_stale 都提示「计划已更新，请重新确认」，旧计划不得直接执行。
 *
 * 说明：
 *   - 本文件不取数：计划来源由调用方给（默认 store.plan_review；内联卡另有 TaskDetail 恢复路径），
 *     写回走 `apply`，不直接改 stores/**；
 *   - 不新增后端读接口：409 后只用既有 GET /tasks/{id} 刷新最新计划。
 */
import { computed, reactive, ref, watch, type Ref } from 'vue'
import { ElMessage } from '@/ui/message'
import { useTaskStore } from '@/stores/task'
import { http, ApiError } from '@/api/request'
import type {
  TaskConfirmRequest,
  TaskDetail,
  TaskPlanDecision,
  TaskPlanStep,
  TaskPlanStepsData
} from '@/api/task'
import type { PlanReviewEventData } from '@/ws/client'
import { plan_edit_tick } from './planEditor'

/** 内联卡 / 弹窗共用的计划来源与写回钩子（都有缺省实现，调用方按需覆盖） */
export interface PlanReviewOptions {
  /** 待确认计划来源（只读）；缺省 store.plan_review */
  plan?: Readonly<Ref<PlanReviewEventData | null>>
  /** 「计划已更新」提示信号；缺省 store.plan_updated */
  updated?: Readonly<Ref<boolean>>
  /** 保存 / 刷新后的计划写回来源；缺省写 store.plan_review */
  apply?: (next: PlanReviewEventData) => void
  /** 决策成功后清空来源；缺省不动（store.confirmPlan 已清 plan_review） */
  clear?: (task_id: number) => void
  /** 决策成功后刷新任务（详情 + 列表）；缺省 task_store.fetchTaskDetail + fetchTasks */
  refresh?: (task_id: number) => Promise<void>
}

/**
 * TaskDetail → 待确认计划的恢复形态。
 *
 * 只要 status 可确认且 plan_steps 非空就返回；hash/version 缺失（旧任务）时保持 null，
 * 前端不显示 hash/version、确认时不带 expected_plan_hash —— 服务端会跳过 hash 校验，
 * 不能用“缺 hash 就整卡消失”把旧任务锁死。
 */
export function plan_from_detail(detail: TaskDetail | null | undefined): PlanReviewEventData | null {
  if (!detail) return null
  const steps = detail.plan_steps ?? []
  if (!steps.length) return null
  return {
    task_id: detail.id,
    agent_id: detail.agent_id,
    steps: steps.map((step, i) => ({
      order: step.order ?? i + 1,
      description: String(step.description ?? ''),
      tool: String(step.tool ?? 'none').trim() || 'none'
    })),
    plan_hash: detail.plan_hash ?? null,
    plan_version: typeof detail.plan_version === 'number' ? detail.plan_version : null
  }
}

/**
 * 是否 409 plan_stale（计划已在服务端被换掉）。
 *
 * 后端返回 HTTP 409 + 业务码 40001 + data.reason_code=plan_stale；`ApiError` 只保留 code/message，
 * 因此以 message 里的 `plan_stale` / 固定文案为准，`code === 409`（未包统一响应体时）也算。
 */
export function is_plan_stale(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false
  const message = String(error.message ?? '')
  if (/plan_stale/i.test(message)) return true
  if (/计划已(更新|被并发修改)/.test(message)) return true
  return error.code === 409
}

export function usePlanReview(options: PlanReviewOptions = {}) {
  const task_store = useTaskStore()

  /** 待确认计划（默认来自 plan_review / plan_updated 事件） */
  const plan = computed<PlanReviewEventData | null>(() =>
    options.plan ? options.plan.value : task_store.plan_review
  )

  /** R-02：计划在挂起期间被 plan_updated 刷新 → 提示重新确认 */
  const plan_was_updated = computed<boolean>(() =>
    options.updated ? options.updated.value : task_store.plan_updated
  )

  /** 计划版本 / hash 摘要（旧事件无 hash 时不显示，不伪造） */
  const plan_version = computed<number | null>(() => {
    const value = plan.value?.plan_version
    return typeof value === 'number' ? value : null
  })
  const plan_hash = computed(() => (plan.value?.plan_hash ? String(plan.value.plan_hash) : ''))
  const plan_hash_short = computed(() => (plan_hash.value ? plan_hash.value.slice(0, 12) : ''))

  /** 提交中（保存 / 确认 / 拒绝共用，防重复点击） */
  const submitting = ref(false)

  /** 编辑态 */
  const editing = ref(false)
  /** 编辑草稿（真实计划步骤的副本；不在前端编造步骤） */
  const draft = reactive<TaskPlanStep[]>([])
  /** 卡片 / 弹窗内的可读错误（接口未开放 / 403 / 409 …） */
  const inline_error = ref('')
  /** R-02：可选意见（拒绝原因 / 修改说明），随决策透传 */
  const instruction = ref('')

  /** 409 plan_stale：本地已确认服务端换了计划（提示要一直留到下一次决策） */
  const plan_stale = ref(false)
  /** 409 后是否已成功取到最新计划（取到后允许用新 hash 再确认） */
  const stale_refreshed = ref(false)
  /** 旧计划被服务端判陈旧且尚未取到新计划 → 禁止直接执行 */
  const plan_blocked = computed(() => plan_stale.value && !stale_refreshed.value)
  /** 「计划已更新，请重新确认」提示（plan_updated 事件 或 409 plan_stale 任一成立） */
  const needs_reconfirm = computed(() => plan_was_updated.value || plan_stale.value)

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

  /** 计划身份（task_id + plan_hash）：同一任务被 plan_updated 刷新时也要重置草稿/编辑态 */
  function plan_identity(): [number | undefined, string | null | undefined] {
    return [plan.value?.task_id, plan.value?.plan_hash]
  }

  watch(
    plan_identity,
    () => {
      editing.value = false
      // 409 之后计划被整体替换：提示要留到下一次决策（用户还没重新确认），不能顺手清掉
      if (!plan_stale.value) inline_error.value = ''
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

  /** 计划写回来源：默认写 store.plan_review（内联卡会改为写自己的恢复缓存） */
  function apply_plan(next: PlanReviewEventData): void {
    if (options.apply) {
      options.apply(next)
      return
    }
    task_store.plan_review = next
  }

  /** 决策成功后的刷新：状态章要立刻从「等待输入」变成「执行中」或「已取消」 */
  async function refresh_after_settle(task_id: number): Promise<void> {
    if (options.refresh) {
      await options.refresh(task_id).catch(() => undefined)
      return
    }
    await task_store.fetchTaskDetail(task_id).catch(() => undefined)
    await task_store.fetchTasks({ page: 1, size: 50 }).catch(() => undefined)
  }

  /**
   * 409 plan_stale 的收口：提示重新确认，并用既有 GET /tasks/{id} 取最新计划整体替换。
   *
   * 取不到最新计划时保持 `plan_blocked=true`（禁止用旧 hash 直接执行），
   * 等 plan_updated 事件或下一次详情刷新再解锁。
   */
  async function recover_from_stale(task_id: number): Promise<void> {
    plan_stale.value = true
    stale_refreshed.value = false
    if (options.refresh) {
      await options.refresh(task_id).catch(() => undefined)
    } else {
      await task_store.fetchTaskDetail(task_id).catch(() => undefined)
    }
    const latest = plan_from_detail(
      task_store.current_task?.id === task_id ? task_store.current_task : null
    )
    if (latest) {
      apply_plan(latest)
      // 409 后 fail-closed：只有拿到“新 hash”才算刷新完成；旧任务/详情无 hash 时保持禁用，
      // 用户可先「修改计划」保存一次拿到服务端新 hash 再确认。
      stale_refreshed.value = Boolean(latest.plan_hash)
    }
    // 放在刷新之后：计划身份变化会重置 inline_error，提示必须最后写才不会被打断
    inline_error.value = '计划已更新，请重新确认（旧计划不能直接执行）。'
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
        apply_plan({
          ...pending,
          steps: data.plan_steps.map((s, i) => ({
            order: s.order ?? i + 1,
            description: String(s.description ?? ''),
            tool: String(s.tool ?? 'none').trim() || 'none'
          })),
          plan_hash: data.plan_hash ?? pending.plan_hash ?? null,
          plan_version: data.plan_version ?? pending.plan_version ?? null
        })
        plan_stale.value = false
        stale_refreshed.value = false
        reset_draft()
      }
      ElMessage.success('计划已保存（尚未执行）')
      editing.value = false
      return true
    } catch (error) {
      if (is_plan_stale(error)) {
        await recover_from_stale(pending.task_id)
        return false
      }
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
   * `expected_plan_hash` 原样回传卡片/弹窗里看到的计划 hash；服务端发现计划已更新时返回
   * 409 plan_stale，提示「计划已更新，请重新确认」而不是假装成功。
   */
  async function submit_decision(decision: TaskPlanDecision): Promise<void> {
    const pending = plan.value
    if (!pending || submitting.value) return
    // 旧计划已被判陈旧且还没取到新计划：不允许直接执行
    if (decision !== 'reject' && plan_blocked.value) {
      inline_error.value = '计划已更新，请重新确认（旧计划不能直接执行）。'
      return
    }

    let modified: TaskPlanStep[] | null = null
    if (decision === 'edit') {
      modified = build_steps()
      if (!modified) return
    }

    inline_error.value = ''
    plan_stale.value = false
    stale_refreshed.value = false
    submitting.value = true
    try {
      const payload: TaskConfirmRequest = {
        confirmed: decision !== 'reject',
        decision,
        expected_plan_hash: pending.plan_hash ?? null,
        instruction: instruction.value.trim() || null,
        // 契约 TaskConfirmRequest.modified_steps 即 TaskPlanStep[]，直接传编辑后的真实步骤
        modified_steps: modified
      }
      await task_store.confirmPlan(pending.task_id, payload)
      options.clear?.(pending.task_id)
      ElMessage.success(
        decision === 'approve'
          ? '计划已确认，开始执行'
          : decision === 'edit'
            ? '修改已保存，开始执行'
            : '计划已拒绝'
      )
      await refresh_after_settle(pending.task_id)
    } catch (error) {
      if (is_plan_stale(error)) {
        await recover_from_stale(pending.task_id)
        return
      }
      inline_error.value = readable_error(
        error,
        decision === 'approve' ? '确认计划' : decision === 'edit' ? '保存并确认' : '拒绝计划'
      )
    } finally {
      submitting.value = false
    }
  }

  return {
    // state
    plan,
    plan_was_updated,
    needs_reconfirm,
    plan_version,
    plan_hash,
    plan_hash_short,
    submitting,
    editing,
    draft,
    inline_error,
    instruction,
    plan_stale,
    plan_blocked,
    // getters
    total,
    can_remove,
    lock_hint,
    // actions
    start_edit,
    cancel_edit,
    add_step,
    remove_step,
    build_steps,
    save_plan,
    submit_decision,
    readable_error,
    reset_draft,
    apply_plan
  }
}