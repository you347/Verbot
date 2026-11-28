/**
 * 本文件用途：Autonomy Center 状态（K-F / AA-11）。
 * 依据：contracts/openapi/java-api.yaml（tag: autonomy）；K-F 卡；R-Batch4 规划 §2/§3。
 * 责任：
 *   1. goals/inbox/outbox/policy/overview 各自独立 loading/error/loaded，失败不伪装成空列表；
 *   2. 提案决策乐观移出待审核队列，服务端确认后以真实列表回填，失败恢复并给出可读原因；
 *   3. 目标 pause/resume/abandon 按 id 隔离 busy，统一走 PATCH status；
 *   4. pause-all/resume-all 成功后刷新 overview/policy/goals（契约会批量改目标状态），暂停状态只信服务端。
 * 边界：不持有 claimed_by / lease_until / dedupe_key 等内部字段，不本地造任何目标/提案/消息。
 * 分页：列表首次取 limit=100（契约上限）；next_cursor 暂未接翻页，由 K-G 按真实数据量决定。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import {
  autonomy_error_text,
  createGoal,
  decideInbox,
  getOverview,
  getPolicy,
  listGoals,
  listInbox,
  listOutbox,
  pauseAll,
  resumeAll,
  updateGoal,
  type AutonomyDecision,
  type AutonomyGoal,
  type AutonomyGoalCreateRequest,
  type AutonomyGoalStatus,
  type AutonomyInboxItem,
  type AutonomyOutboxItem,
  type AutonomyOutboxStatus,
  type AutonomyOverview,
  type AutonomyPolicy,
  type JsonObject
} from '@/api/autonomy'

/** 目标操作（PATCH status 的三种用户动作） */
export type GoalAction = 'pause' | 'resume' | 'abandon'

/** Outbox 状态筛选（all = 不带 status 参数） */
export type OutboxFilter = AutonomyOutboxStatus | 'all'

/** 契约 limit 上限（1-100）；K-F 骨架首屏一次取满，暂不做游标翻页 */
const LIST_LIMIT = 100

/** 目标操作 → PATCH status */
const GOAL_ACTION_STATUS: Record<GoalAction, AutonomyGoalStatus> = {
  pause: 'paused',
  resume: 'active',
  abandon: 'abandoned'
}

const GOAL_ACTION_LABEL: Record<GoalAction, string> = {
  pause: '暂停',
  resume: '恢复',
  abandon: '放弃'
}

/** 待审核列表口径：pending 的提案事件（提案使用 event_type=proposal） */
const PENDING_PROPOSAL_QUERY = {
  status: 'pending',
  event_type: 'proposal',
  limit: LIST_LIMIT
} as const

export const useAutonomyStore = defineStore('autonomy', () => {
  /* ------------------------------ Goals ------------------------------ */
  const goals = ref<AutonomyGoal[]>([])
  const goals_loading = ref(false)
  const goals_loaded = ref(false)
  const goals_error = ref('')
  const creating = ref(false)
  const goal_busy = ref<Record<number, GoalAction>>({})

  /* ------------------------------ Inbox ------------------------------ */
  const inbox = ref<AutonomyInboxItem[]>([])
  const inbox_loading = ref(false)
  const inbox_loaded = ref(false)
  const inbox_error = ref('')
  const deciding = ref<Record<number, AutonomyDecision>>({})

  /* ------------------------------ Outbox ----------------------------- */
  const outbox = ref<AutonomyOutboxItem[]>([])
  const outbox_loading = ref(false)
  const outbox_loaded = ref(false)
  const outbox_error = ref('')
  const outbox_filter = ref<OutboxFilter>('all')

  /* --------------------------- Policy / 概览 -------------------------- */
  const policy = ref<AutonomyPolicy | null>(null)
  const policy_loading = ref(false)
  const policy_loaded = ref(false)
  const policy_error = ref('')
  const overview = ref<AutonomyOverview | null>(null)
  const overview_loading = ref(false)
  const overview_loaded = ref(false)
  const overview_error = ref('')

  /* ---------------------------- 暂停全部 ----------------------------- */
  const pause_all_pending = ref(false)
  const pause_all_error = ref('')

  /** 概览计数：优先服务端 overview，缺字段时由真实列表派生 */
  const active_goals = computed<number>(() => {
    if (typeof overview.value?.active_goals === 'number') {
      return overview.value.active_goals
    }
    return goals.value.filter((goal) => goal.status === 'active').length
  })

  /** 待审核提案数：契约 overview 的 pending_proposals */
  const pending_reviews = computed<number>(() => {
    if (typeof overview.value?.pending_proposals === 'number') {
      return overview.value.pending_proposals
    }
    return inbox.value.length
  })

  const pending_outbox = computed<number>(() => {
    if (typeof overview.value?.pending_outbox === 'number') {
      return overview.value.pending_outbox
    }
    return outbox.value.filter((item) => item.status === 'pending').length
  })

  const budget_json = computed<JsonObject | null>(() => {
    return overview.value?.budget_json ?? policy.value?.budget_json ?? null
  })

  const dnd_json = computed<JsonObject | null>(() => {
    return overview.value?.dnd_json ?? policy.value?.dnd_json ?? null
  })

  /** 暂停状态：overview.autonomy_paused 优先，其次策略 enabled；都没有则为 null（未知） */
  const autonomy_paused = computed<boolean | null>(() => {
    if (typeof overview.value?.autonomy_paused === 'boolean') {
      return overview.value.autonomy_paused
    }
    if (policy.value) return policy.value.enabled === false
    return null
  })

  const autonomy_level = computed(() => {
    return overview.value?.autonomy_level ?? policy.value?.autonomy_level ?? null
  })

  const goal_action = (id: number): GoalAction | null => goal_busy.value[id] ?? null
  const decision_action = (id: number): AutonomyDecision | null =>
    deciding.value[id] ?? null

  /* ------------------------------ 加载 ------------------------------- */

  /** goals 列表：失败保留上一次真实数据并记录错误 */
  async function load_goals(): Promise<void> {
    goals_loading.value = true
    goals_error.value = ''
    try {
      const data = await listGoals({ limit: LIST_LIMIT })
      goals.value = data.items
      goals_loaded.value = true
    } catch (error) {
      goals_error.value = autonomy_error_text(error, '目标加载')
    } finally {
      goals_loading.value = false
    }
  }

  /** 待审核提案（pending + event_type=proposal） */
  async function load_inbox(): Promise<void> {
    inbox_loading.value = true
    inbox_error.value = ''
    try {
      const data = await listInbox({ ...PENDING_PROPOSAL_QUERY })
      inbox.value = data.items
      inbox_loaded.value = true
    } catch (error) {
      inbox_error.value = autonomy_error_text(error, '待审核加载')
    } finally {
      inbox_loading.value = false
    }
  }

  /** Outbox 历史；filter='all' 时不带 status 参数 */
  async function load_outbox(filter: OutboxFilter = outbox_filter.value): Promise<void> {
    outbox_filter.value = filter
    outbox_loading.value = true
    outbox_error.value = ''
    try {
      const data = await listOutbox(
        filter === 'all' ? { limit: LIST_LIMIT } : { status: filter, limit: LIST_LIMIT }
      )
      outbox.value = data.items
      outbox_loaded.value = true
    } catch (error) {
      outbox_error.value = autonomy_error_text(error, 'Outbox 加载')
    } finally {
      outbox_loading.value = false
    }
  }

  /** user 作用域策略（未配置时服务端返回默认策略 id=null/version=0） */
  async function load_policy(): Promise<void> {
    policy_loading.value = true
    policy_error.value = ''
    try {
      policy.value = await getPolicy()
      policy_loaded.value = true
    } catch (error) {
      policy_error.value = autonomy_error_text(error, '策略加载')
    } finally {
      policy_loading.value = false
    }
  }

  /** 概览失败不致命：计数会退回真实列表派生，但错误仍保留可见 */
  async function load_overview(): Promise<void> {
    overview_loading.value = true
    overview_error.value = ''
    try {
      const data = await getOverview()
      overview.value = data ?? null
      overview_loaded.value = true
    } catch (error) {
      overview_error.value = autonomy_error_text(error, '概览加载')
    } finally {
      overview_loading.value = false
    }
  }

  /** 首屏/全量刷新：五个数据源并行，互不拖垮 */
  async function load(): Promise<void> {
    await Promise.all([
      load_goals(),
      load_inbox(),
      load_outbox(outbox_filter.value),
      load_policy(),
      load_overview()
    ])
  }

  /* ---------------------------- 目标操作 ----------------------------- */

  /** 创建目标：成功后刷新 goals/overview；失败原因写入 goals_error */
  async function create_goal(payload: AutonomyGoalCreateRequest): Promise<AutonomyGoal | null> {
    if (creating.value) return null
    creating.value = true
    goals_error.value = ''
    try {
      const created = await createGoal(payload)
      await Promise.all([load_goals(), load_overview()])
      return created
    } catch (error) {
      goals_error.value = autonomy_error_text(error, '创建目标')
      return null
    } finally {
      creating.value = false
    }
  }

  /** 暂停/恢复/放弃：同一目标同时只允许一个动作，成功后以服务端列表为准 */
  async function change_goal_status(id: number, action: GoalAction): Promise<boolean> {
    if (goal_busy.value[id]) return false
    goal_busy.value[id] = action
    goals_error.value = ''
    try {
      await updateGoal(id, { status: GOAL_ACTION_STATUS[action] })
      await Promise.all([load_goals(), load_overview()])
      return true
    } catch (error) {
      const message = autonomy_error_text(error, `${GOAL_ACTION_LABEL[action]}目标`)
      await load_goals()
      goals_error.value = message
      return false
    } finally {
      delete goal_busy.value[id]
    }
  }

  const pause_goal = (id: number): Promise<boolean> => change_goal_status(id, 'pause')
  const resume_goal = (id: number): Promise<boolean> => change_goal_status(id, 'resume')
  const abandon_goal = (id: number): Promise<boolean> => change_goal_status(id, 'abandon')

  /* ---------------------------- 提案决策 ----------------------------- */

  /**
   * approve/reject/defer：先乐观移出待审核队列（同 id 不重复提交），
   * 服务端确认后重新拉取 inbox/overview；失败恢复原队列并保留可读原因。
   * defer 会保持 pending 并推迟 available_at，刷新后按服务端真值回填。
   */
  async function decide(id: number, decision: AutonomyDecision): Promise<boolean> {
    if (deciding.value[id]) return false
    const previous = inbox.value
    deciding.value[id] = decision
    inbox_error.value = ''
    inbox.value = inbox.value.filter((item) => item.id !== id)
    try {
      await decideInbox(id, decision)
      await Promise.all([load_inbox(), load_overview()])
      return true
    } catch (error) {
      const message = autonomy_error_text(
        error,
        decision === 'approve' ? '批准提案' : decision === 'reject' ? '拒绝提案' : '稍后处理提案'
      )
      inbox.value = previous
      // 并发/状态已变：回到服务端真值，避免本地残留旧行；刷新后再落错误，防止被清空
      await load_inbox()
      inbox_error.value = message
      return false
    } finally {
      delete deciding.value[id]
    }
  }

  /* ---------------------------- 暂停全部 ----------------------------- */

  /** 暂停全部自主能力；契约会把 active 目标批量置 paused，因此同时刷新 goals */
  async function pause_all(): Promise<boolean> {
    if (pause_all_pending.value) return false
    pause_all_pending.value = true
    pause_all_error.value = ''
    try {
      await pauseAll()
      await Promise.all([load_overview(), load_policy(), load_goals()])
      return true
    } catch (error) {
      pause_all_error.value = autonomy_error_text(error, '暂停全部')
      return false
    } finally {
      pause_all_pending.value = false
    }
  }

  async function resume_all(): Promise<boolean> {
    if (pause_all_pending.value) return false
    pause_all_pending.value = true
    pause_all_error.value = ''
    try {
      await resumeAll()
      await Promise.all([load_overview(), load_policy(), load_goals()])
      return true
    } catch (error) {
      pause_all_error.value = autonomy_error_text(error, '恢复全部')
      return false
    } finally {
      pause_all_pending.value = false
    }
  }

  return {
    // state
    goals,
    goals_loading,
    goals_loaded,
    goals_error,
    creating,
    goal_busy,
    inbox,
    inbox_loading,
    inbox_loaded,
    inbox_error,
    deciding,
    outbox,
    outbox_loading,
    outbox_loaded,
    outbox_error,
    outbox_filter,
    policy,
    policy_loading,
    policy_loaded,
    policy_error,
    overview,
    overview_loading,
    overview_loaded,
    overview_error,
    pause_all_pending,
    pause_all_error,
    // computed
    active_goals,
    pending_reviews,
    pending_outbox,
    budget_json,
    dnd_json,
    autonomy_paused,
    autonomy_level,
    // methods
    goal_action,
    decision_action,
    load,
    load_goals,
    load_inbox,
    load_outbox,
    load_policy,
    load_overview,
    create_goal,
    pause_goal,
    resume_goal,
    abandon_goal,
    decide,
    pause_all,
    resume_all
  }
})