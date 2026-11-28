<script setup lang="ts">
/**
 * 本文件用途：自主中心（Autonomy Center，AA-11 / K-F 骨架）。
 * 依据契约：contracts/openapi/java-api.yaml（tag: autonomy，K-C 冻结）；规划 §3。
 *   页面只消费 goals/inbox/outbox/policies/overview/pause-all 用户侧接口，
 *   不展示也不依赖 claimed_by / lease_until / dedupe_key 等内部租约字段。
 * 形态：概览卡 + 分段列表（目标 / 待审核 / Outbox / 策略）。
 * 边界：概览计数优先服务端 overview，缺字段时由真实列表派生；无任何演示数据。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { storeToRefs } from 'pinia'
import { useAutonomyStore } from '@/stores/autonomy'
import type {
  AutonomyDecision,
  AutonomyGoal,
  AutonomyInboxItem,
  AutonomyLevel,
  AutonomyOutboxItem,
  AutonomyOutboxStatus,
  JsonObject
} from '@/api/autonomy'
import type { GoalAction, OutboxFilter } from '@/stores/autonomy'
import { format_datetime } from '@/utils/format'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'
import DataTable from '@/components/pages/DataTable.vue'

type Tab = 'goals' | 'inbox' | 'outbox' | 'policies'

const store = useAutonomyStore()
const {
  goals,
  goals_loading,
  goals_loaded,
  goals_error,
  creating,
  inbox,
  inbox_loading,
  inbox_loaded,
  inbox_error,
  outbox,
  outbox_loading,
  outbox_loaded,
  outbox_error,
  outbox_filter,
  policy,
  policy_loading,
  policy_loaded,
  policy_error,
  pause_all_pending,
  pause_all_error,
  active_goals,
  pending_reviews,
  pending_outbox,
  budget_json,
  dnd_json,
  autonomy_paused
} = storeToRefs(store)

const tab = ref<Tab>('goals')

const GOAL_STATUS_META: Record<
  AutonomyGoal['status'],
  { label: string; tone: string }
> = {
  active: { label: '进行中', tone: 'run' },
  paused: { label: '已暂停', tone: 'idle' },
  achieved: { label: '已达成', tone: 'ok' },
  abandoned: { label: '已放弃', tone: 'off' }
}

const CHANNEL_LABEL: Record<AutonomyOutboxItem['channel'], string> = {
  daymind: 'DayMind',
  ws: '站内 WS',
  tauri: '桌面浮窗',
  inbox: '站内收件箱'
}

const OUTBOX_STATUS_LABEL: Record<AutonomyOutboxStatus, string> = {
  pending: '待投递',
  sent: '已发送',
  failed: '失败待重试',
  dead: '死信'
}

const PRIORITY_LABEL: Record<AutonomyOutboxItem['priority'], string> = {
  high: '高',
  normal: '普通',
  low: '低'
}

const RISK_LABEL: Record<string, string> = {
  low: '低风险',
  medium: '中风险',
  high: '高风险'
}

const OUTBOX_FILTERS: { label: string; value: OutboxFilter }[] = [
  { label: '全部', value: 'all' },
  { label: '待投递', value: 'pending' },
  { label: '已发送', value: 'sent' },
  { label: '失败', value: 'failed' },
  { label: '死信', value: 'dead' }
]

const AUTONOMY_LEVELS: AutonomyLevel[] = ['L0', 'L1', 'L2', 'L3']

/** 预算 JSON 的已知键中文名；未知键保留原文（真实数据，不改写口径） */
const BUDGET_LABEL: Record<string, string> = {
  tokens: 'Token',
  token_budget: 'Token 预算',
  max_tokens: '最大 Token',
  tokens_per_day: '每日 Token',
  cost_usd: '费用上限（USD）',
  duration_seconds: '时长（秒）',
  tool_calls: '工具调用次数',
  concurrency: '并发',
  max_runs_per_hour: '每小时次数',
  max_runs_per_day: '每日次数',
  max_notifications_per_hour: '每小时通知',
  max_notifications_per_day: '每日通知'
}

const tab_count = computed(() => {
  if (tab.value === 'goals') return goals.value.length
  if (tab.value === 'inbox') return inbox.value.length
  if (tab.value === 'outbox') return outbox.value.length
  return policy.value ? 1 : 0
})

/** 概览计数：服务端字段优先；未加载前显示 —，不把「还没请求」说成 0 */
const active_text = computed(() => {
  if (typeof store.overview?.active_goals === 'number') {
    return String(store.overview.active_goals)
  }
  if (!goals_loaded.value) return '—'
  return String(active_goals.value)
})

const pending_text = computed(() => {
  if (typeof store.overview?.pending_proposals === 'number') {
    return String(store.overview.pending_proposals)
  }
  if (!inbox_loaded.value) return '—'
  return String(pending_reviews.value)
})

const pending_outbox_text = computed(() => {
  if (typeof store.overview?.pending_outbox === 'number') {
    return String(store.overview.pending_outbox)
  }
  return outbox_loaded.value ? String(pending_outbox.value) : '—'
})

const paused_text = computed(() => {
  if (autonomy_paused.value === null) {
    return policy_loaded.value || store.overview_loaded ? '未知' : '—'
  }
  return autonomy_paused.value ? '已暂停' : '运行中'
})

const paused_tone = computed(() => {
  if (autonomy_paused.value === null) return 'idle'
  return autonomy_paused.value ? 'off' : 'run'
})

const budget_items = computed(() => budget_entries(budget_json.value))

const budget_summary = computed(() => {
  const items = budget_items.value
  if (!items.length) {
    return policy_loaded.value || store.overview_loaded ? '未配置' : '—'
  }
  return items
    .slice(0, 2)
    .map((item) => `${item.label} ${item.value}`)
    .join(' · ')
})

const dnd_text = computed(() => dnd_range(dnd_json.value))

/** 弹窗表单 */
const create_open = ref(false)
const form = reactive({
  title: '',
  objective: '',
  success_criteria: '',
  priority: 50,
  autonomy_level: 'L2' as AutonomyLevel
})

onMounted(() => {
  void store.load()
})

/* ------------------------------ 展示工具 ------------------------------ */

function format_json_value(value: unknown): string {
  if (value == null) return '—'
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return String(value)
  }
  try {
    return JSON.stringify(value)
  } catch {
    return String(value)
  }
}

function budget_entries(
  value: JsonObject | null | undefined
): { label: string; value: string }[] {
  if (!value || Array.isArray(value)) return []
  return Object.entries(value)
    .slice(0, 8)
    .map(([key, raw]) => ({ label: BUDGET_LABEL[key] ?? key, value: format_json_value(raw) }))
}

/** DND 摘要：优先 start/end；enabled=false 明确标注；残缺对象原样展示 */
function dnd_range(value: JsonObject | null): string {
  if (!value) return '未配置'
  const start = typeof value.start === 'string' ? value.start : ''
  const end = typeof value.end === 'string' ? value.end : ''
  const disabled = value.enabled === false
  if (start && end) return disabled ? `${start} – ${end}（未启用）` : `${start} – ${end}`
  return disabled ? `${format_json_value(value)}（未启用）` : format_json_value(value)
}

function payload_text(item: AutonomyInboxItem, key: string): string {
  const value = item.payload_json?.[key]
  return typeof value === 'string' && value ? value : '—'
}

function risk_text(item: AutonomyInboxItem): string {
  const risk = item.payload_json?.risk
  if (typeof risk !== 'string' || !risk) return '—'
  return RISK_LABEL[risk] ?? risk
}

function goal_budget_text(goal: AutonomyGoal): string {
  const items = budget_entries(goal.budget_json)
  if (!items.length) return '—'
  return items
    .slice(0, 2)
    .map((item) => `${item.label} ${item.value}`)
    .join(' · ')
}

function goal_time_text(goal: AutonomyGoal): string {
  if (goal.next_action_at) return `下次 ${format_datetime(goal.next_action_at, '—')}`
  if (goal.expires_at) return `到期 ${format_datetime(goal.expires_at, '—')}`
  return '—'
}

function tools_text(value: unknown): string {
  if (Array.isArray(value)) return `${value.length} 个工具`
  if (value && typeof value === 'object') return `${Object.keys(value).length} 项配置`
  return '—'
}

function outbox_time_text(item: AutonomyOutboxItem): string {
  if (item.sent_at) return `已发送 ${format_datetime(item.sent_at, '—')}`
  return `创建 ${format_datetime(item.created_at, '—')}`
}

/* ------------------------------ 目标 ------------------------------ */

function open_create(): void {
  form.title = ''
  form.objective = ''
  form.success_criteria = ''
  form.priority = 50
  form.autonomy_level = 'L2'
  create_open.value = true
}

async function submit_goal(): Promise<void> {
  if (!form.title.trim()) {
    ElMessage.warning('标题不能为空')
    return
  }
  const created = await store.create_goal({
    title: form.title.trim(),
    objective: form.objective.trim() || null,
    success_criteria: form.success_criteria.trim() || null,
    priority: form.priority,
    autonomy_level: form.autonomy_level
  })
  if (!created) return
  create_open.value = false
  ElMessage.success('目标已创建')
}

async function handle_goal_action(goal: AutonomyGoal, action: GoalAction): Promise<void> {
  if (store.goal_action(goal.id)) return
  if (action === 'abandon') {
    try {
      await ElMessageBox.confirm(
        `放弃目标「${goal.title}」后将不再推进，且不可恢复。确定放弃？`,
        '放弃目标',
        { type: 'warning', confirmButtonText: '放弃', cancelButtonText: '取消' }
      )
    } catch {
      return
    }
  }
  const ok =
    action === 'pause'
      ? await store.pause_goal(goal.id)
      : action === 'resume'
        ? await store.resume_goal(goal.id)
        : await store.abandon_goal(goal.id)
  if (!ok) return
  ElMessage.success(
    action === 'pause' ? '已暂停目标' : action === 'resume' ? '已恢复目标' : '已放弃目标'
  )
}

/* ------------------------------ 提案决策 ------------------------------ */

async function handle_decide(item: AutonomyInboxItem, decision: AutonomyDecision): Promise<void> {
  if (store.decision_action(item.id)) return
  if (decision === 'reject') {
    try {
      await ElMessageBox.confirm('拒绝后该提案不会执行。确定拒绝？', '拒绝提案', {
        type: 'warning',
        confirmButtonText: '拒绝'
      })
    } catch {
      return
    }
  }
  const ok = await store.decide(item.id, decision)
  if (!ok) return
  ElMessage.success(
    decision === 'approve'
      ? '已批准提案'
      : decision === 'reject'
        ? '已拒绝提案'
        : '已稍后处理，提案回到队列后仍可决策'
  )
}

/* ------------------------------ Outbox / 策略 / 刷新 ------------------------------ */

function change_outbox_filter(value: OutboxFilter): void {
  void store.load_outbox(value)
}

async function refresh_current(): Promise<void> {
  if (tab.value === 'goals') {
    await Promise.all([store.load_goals(), store.load_overview()])
    return
  }
  if (tab.value === 'inbox') {
    await Promise.all([store.load_inbox(), store.load_overview()])
    return
  }
  if (tab.value === 'outbox') {
    await store.load_outbox(outbox_filter.value)
    return
  }
  await store.load_policy()
}

async function handle_pause_all(): Promise<void> {
  const paused = autonomy_paused.value === true
  try {
    await ElMessageBox.confirm(
      paused
        ? '恢复全部自主能力？恢复后，符合策略与预算的事件会重新进入自主处理。'
        : '暂停全部自主能力？只停止自主触发与投递，不会停止你手动创建的任务。',
      paused ? '恢复全部' : '暂停全部',
      { type: 'warning', confirmButtonText: paused ? '恢复' : '暂停' }
    )
  } catch {
    return
  }
  const ok = paused ? await store.resume_all() : await store.pause_all()
  if (!ok) return
  ElMessage.success(paused ? '已恢复全部自主能力' : '已暂停全部自主能力')
}
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader
      title="自主中心"
      :desc="`进行中 ${active_text} 个目标 · 待审核 ${pending_text} 条 · 自主状态：${paused_text}`"
    >
      <el-button
        data-kf-pause-all
        :type="autonomy_paused === true ? 'primary' : 'danger'"
        :loading="pause_all_pending"
        @click="handle_pause_all"
      >
        {{ autonomy_paused === true ? '恢复全部自主' : '暂停全部自主' }}
      </el-button>
    </PageHeader>

    <section class="at-overview" aria-label="自主概览">
      <div class="at-overview__grid">
        <article class="at-card" data-kf-overview="active">
          <span class="at-card__label">活跃目标</span>
          <strong class="at-card__value num">{{ active_text }}</strong>
          <span class="at-card__sub">active · 上限由服务端策略约束</span>
        </article>
        <article class="at-card" data-kf-overview="pending">
          <span class="at-card__label">待审核提案</span>
          <strong class="at-card__value num">{{ pending_text }}</strong>
          <span class="at-card__sub">pending proposal</span>
        </article>
        <article class="at-card" data-kf-overview="budget">
          <span class="at-card__label">预算摘要</span>
          <strong class="at-card__value at-card__value--text">{{ budget_summary }}</strong>
          <span class="at-card__sub">
            {{ budget_items.length ? `${budget_items.length} 项预算字段` : '来自用户策略 / 概览' }}
          </span>
        </article>
        <article class="at-card" data-kf-overview="paused">
          <span class="at-card__label">自主状态</span>
          <strong class="at-card__value">
            <span class="at-state" :class="`is-${paused_tone}`">
              <i class="at-state__dot" aria-hidden="true" />
              {{ paused_text }}
            </span>
          </strong>
          <span class="at-card__sub">
            {{ pause_all_pending ? '请求中…' : `待投递 Outbox ${pending_outbox_text} 条` }}
          </span>
        </article>
      </div>

      <div v-if="pause_all_error" class="at-error">
        <span>{{ pause_all_error }}</span>
        <button type="button" class="act" @click="handle_pause_all">重试</button>
      </div>

      <div v-if="store.overview_error" class="at-error at-error--soft" data-kf-overview-error>
        <span>{{ store.overview_error }}（概览计数已按真实列表回退）</span>
        <button type="button" class="act" @click="store.load_overview">重试</button>
      </div>
    </section>

    <FilterBar>
      <el-radio-group v-model="tab" class="lp__seg" data-kf-tabs>
        <el-radio-button label="goals">目标</el-radio-button>
        <el-radio-button label="inbox">待审核</el-radio-button>
        <el-radio-button label="outbox">Outbox</el-radio-button>
        <el-radio-button label="policies">策略与 DND</el-radio-button>
      </el-radio-group>

      <el-radio-group
        v-if="tab === 'outbox'"
        v-model="outbox_filter"
        class="lp__seg"
        @change="change_outbox_filter(outbox_filter as OutboxFilter)"
      >
        <el-radio-button v-for="f in OUTBOX_FILTERS" :key="f.value" :label="f.value">
          {{ f.label }}
        </el-radio-button>
      </el-radio-group>

      <template #end>
        <span class="lp__count num">{{ tab_count }} 项</span>
        <el-button @click="refresh_current">刷新</el-button>
      </template>
    </FilterBar>

    <div class="lp__content">
      <!-- 目标 -->
      <template v-if="tab === 'goals'">
        <div class="at-toolbar">
          <span class="at-toolbar__tip">
            持久目标跨 run 保留；暂停/恢复/放弃只改目标状态，不删除历史任务。
          </span>
          <button type="button" class="btn btn-primary at-toolbar__btn" data-kf-create @click="open_create">
            创建目标
          </button>
        </div>

        <div v-if="goals_error" class="at-error">
          <span>{{ goals_error }}</span>
          <button type="button" class="act" @click="store.load_goals">重试</button>
        </div>

        <DataTable
          v-else
          data-kf-goals
          :loading="goals_loading"
          :empty="!goals_loading && goals_loaded && !goals.length"
          empty-title="还没有目标"
          empty-desc="创建一个持久目标，让 Agent 在策略与预算内持续推进"
          empty-action="创建目标"
          :on-empty-action="open_create"
        >
          <el-table :data="goals" row-key="id">
            <el-table-column label="目标" min-width="300">
              <template #default="{ row }">
                <span class="at-title">{{ row.title }}</span>
                <span class="at-sub" :title="row.objective ?? ''">{{ row.objective || '—' }}</span>
              </template>
            </el-table-column>

            <el-table-column label="状态" width="100">
              <template #default="{ row }">
                <span class="at-state" :class="`is-${GOAL_STATUS_META[row.status as AutonomyGoal['status']].tone}`">
                  <i class="at-state__dot" aria-hidden="true" />
                  {{ GOAL_STATUS_META[row.status as AutonomyGoal['status']].label }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="等级" width="68">
              <template #default="{ row }">
                <span class="at-tag num">{{ row.autonomy_level }}</span>
              </template>
            </el-table-column>

            <el-table-column label="优先级" width="76" align="right">
              <template #default="{ row }">
                <span class="num">{{ row.priority }}</span>
              </template>
            </el-table-column>

            <el-table-column label="预算" width="160">
              <template #default="{ row }">
                <span class="at-sub at-sub--budget">{{ goal_budget_text(row as AutonomyGoal) }}</span>
              </template>
            </el-table-column>

            <el-table-column label="下次动作 / 到期" width="170">
              <template #default="{ row }">
                <span class="at-sub num">{{ goal_time_text(row as AutonomyGoal) }}</span>
              </template>
            </el-table-column>

            <el-table-column label="操作" width="190" align="right">
              <template #default="{ row }">
                <div class="at-acts">
                  <template v-if="row.status === 'active' || row.status === 'paused'">
                    <button
                      v-if="row.status === 'active'"
                      type="button"
                      class="act"
                      :disabled="Boolean(store.goal_action(row.id))"
                      @click="handle_goal_action(row as AutonomyGoal, 'pause')"
                    >
                      {{ store.goal_action(row.id) === 'pause' ? '暂停中…' : '暂停' }}
                    </button>
                    <button
                      v-else
                      type="button"
                      class="act"
                      :disabled="Boolean(store.goal_action(row.id))"
                      @click="handle_goal_action(row as AutonomyGoal, 'resume')"
                    >
                      {{ store.goal_action(row.id) === 'resume' ? '恢复中…' : '恢复' }}
                    </button>
                    <button
                      type="button"
                      class="act act--danger"
                      :disabled="Boolean(store.goal_action(row.id))"
                      @click="handle_goal_action(row as AutonomyGoal, 'abandon')"
                    >
                      {{ store.goal_action(row.id) === 'abandon' ? '放弃中…' : '放弃' }}
                    </button>
                  </template>
                  <span v-else class="at-sub">—</span>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </DataTable>
      </template>

      <!-- 待审核 -->
      <template v-else-if="tab === 'inbox'">
        <div class="at-toolbar">
          <span class="at-toolbar__tip">
            提案只会进入本队列，批准后才按策略执行；拒绝与稍后处理都不会执行。
          </span>
        </div>

        <div v-if="inbox_error" class="at-error">
          <span>{{ inbox_error }}</span>
          <button type="button" class="act" @click="store.load_inbox">重试</button>
        </div>

        <DataTable
          v-else
          data-kf-inbox
          :loading="inbox_loading"
          :empty="!inbox_loading && inbox_loaded && !inbox.length"
          empty-title="没有待审核的提案"
          empty-desc="自主事件触发的提案会先到这里，批准后才执行"
        >
          <el-table :data="inbox" row-key="id">
            <el-table-column label="提案" min-width="320">
              <template #default="{ row }">
                <span class="at-title">{{ payload_text(row as AutonomyInboxItem, 'summary') }}</span>
                <span class="at-sub">
                  事件 {{ row.event_type }}
                  <template v-if="row.goal_id"> · 目标 #{{ row.goal_id }}</template>
                </span>
              </template>
            </el-table-column>

            <el-table-column label="来源" width="130">
              <template #default="{ row }">
                <span class="at-sub" :title="row.source_id ?? ''">{{ row.source || '—' }}</span>
              </template>
            </el-table-column>

            <el-table-column label="风险" width="90">
              <template #default="{ row }">
                <span class="at-tag">{{ risk_text(row as AutonomyInboxItem) }}</span>
              </template>
            </el-table-column>

            <el-table-column label="状态" width="90">
              <template #default="{ row }">
                <span class="at-sub">{{ row.status }}</span>
              </template>
            </el-table-column>

            <el-table-column label="时间" width="150">
              <template #default="{ row }">
                <span class="at-sub num">{{ format_datetime(row.created_at, '—') }}</span>
              </template>
            </el-table-column>

            <el-table-column label="决策" width="230" align="right">
              <template #default="{ row }">
                <div class="at-acts">
                  <el-button
                    size="small"
                    type="primary"
                    :loading="store.decision_action(row.id) === 'approve'"
                    :disabled="Boolean(store.decision_action(row.id))"
                    @click="handle_decide(row as AutonomyInboxItem, 'approve')"
                  >
                    批准
                  </el-button>
                  <el-button
                    size="small"
                    :loading="store.decision_action(row.id) === 'reject'"
                    :disabled="Boolean(store.decision_action(row.id))"
                    @click="handle_decide(row as AutonomyInboxItem, 'reject')"
                  >
                    拒绝
                  </el-button>
                  <el-button
                    size="small"
                    :loading="store.decision_action(row.id) === 'defer'"
                    :disabled="Boolean(store.decision_action(row.id))"
                    @click="handle_decide(row as AutonomyInboxItem, 'defer')"
                  >
                    稍后
                  </el-button>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </DataTable>
      </template>

      <!-- Outbox -->
      <template v-else-if="tab === 'outbox'">
        <div class="at-toolbar">
          <span class="at-toolbar__tip">
            主动消息的投递历史；死信仅展示，不在此页重放。
          </span>
        </div>

        <div v-if="outbox_error" class="at-error">
          <span>{{ outbox_error }}</span>
          <button type="button" class="act" @click="store.load_outbox(outbox_filter)">重试</button>
        </div>

        <DataTable
          v-else
          data-kf-outbox
          :loading="outbox_loading"
          :empty="!outbox_loading && outbox_loaded && !outbox.length"
          :empty-title="
            outbox_filter === 'all' ? '还没有 Outbox 消息' : '该状态下没有 Outbox 消息'
          "
          empty-desc="自主能力触发的消息会按渠道与 DND 策略在这里留档"
        >
          <el-table :data="outbox" row-key="id">
            <el-table-column label="消息" min-width="300">
              <template #default="{ row }">
                <span class="at-title">{{ row.title }}</span>
                <span class="at-sub" :title="row.body ?? ''">{{ row.body || '—' }}</span>
              </template>
            </el-table-column>

            <el-table-column label="渠道" width="110">
              <template #default="{ row }">
                <span class="at-tag">{{ CHANNEL_LABEL[row.channel as AutonomyOutboxItem['channel']] }}</span>
              </template>
            </el-table-column>

            <el-table-column label="优先级" width="76">
              <template #default="{ row }">
                <span class="at-sub">{{ PRIORITY_LABEL[row.priority as AutonomyOutboxItem['priority']] }}</span>
              </template>
            </el-table-column>

            <el-table-column label="状态" width="110">
              <template #default="{ row }">
                <span
                  class="at-state"
                  :class="row.status === 'sent' ? 'is-ok' : row.status === 'pending' ? 'is-run' : 'is-off'"
                  :title="row.last_error ?? ''"
                >
                  <i class="at-state__dot" aria-hidden="true" />
                  {{ OUTBOX_STATUS_LABEL[row.status as AutonomyOutboxStatus] }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="时间" width="180">
              <template #default="{ row }">
                <span class="at-sub num">{{ outbox_time_text(row as AutonomyOutboxItem) }}</span>
              </template>
            </el-table-column>
          </el-table>
        </DataTable>
      </template>

      <!-- 策略与 DND -->
      <template v-else>
        <div v-if="policy_error" class="at-error">
          <span>{{ policy_error }}</span>
          <button type="button" class="act" @click="store.load_policy">重试</button>
        </div>

        <div v-else-if="policy_loading" class="at-loading" data-kf-policy-loading>策略加载中…</div>

        <div v-else-if="policy_loaded && !policy" class="at-empty" data-kf-policy-empty>
          <p class="at-empty__title">服务端未返回自主策略</p>
          <p class="at-empty__desc">未配置时由服务端默认值生效；本页只做摘要展示。</p>
        </div>

        <section v-else-if="policy" class="at-policy" data-kf-policy>
          <div class="at-policy__grid">
            <div class="at-policy__row">
              <span class="at-policy__key">自主等级</span>
              <span class="at-policy__val num">{{ policy.autonomy_level }}</span>
            </div>
            <div class="at-policy__row">
              <span class="at-policy__key">启用状态</span>
              <span class="at-policy__val">
                <span class="at-state" :class="policy.enabled ? 'is-run' : 'is-off'">
                  <i class="at-state__dot" aria-hidden="true" />
                  {{ policy.enabled ? '已启用' : '已暂停' }}
                </span>
              </span>
            </div>
            <div class="at-policy__row">
              <span class="at-policy__key">作用域</span>
              <span class="at-policy__val">{{ policy.scope_type }}</span>
            </div>
            <div class="at-policy__row">
              <span class="at-policy__key">免打扰（DND）</span>
              <span class="at-policy__val" data-kf-dnd>{{ dnd_text }}</span>
            </div>
            <div class="at-policy__row">
              <span class="at-policy__key">允许工具</span>
              <span class="at-policy__val">{{ tools_text(policy.allowed_tools_json) }}</span>
            </div>
            <div class="at-policy__row">
              <span class="at-policy__key">策略版本</span>
              <span class="at-policy__val num">
                v{{ policy.version }} · {{ format_datetime(policy.updated_at, '—') }}
              </span>
            </div>
          </div>

          <div class="at-policy__budget">
            <span class="at-policy__key">预算</span>
            <div v-if="budget_items.length" class="at-budget">
              <span v-for="item in budget_items" :key="item.label" class="at-budget__item">
                <span class="at-budget__key">{{ item.label }}</span>
                <span class="at-budget__val num">{{ item.value }}</span>
              </span>
            </div>
            <span v-else class="at-sub">未配置预算</span>
          </div>
        </section>
      </template>

      <p v-if="!policy && tab === 'policies' && store.overview_error" class="at-sub">
        提示：概览接口暂不可用，暂停状态可能显示为未知。
      </p>
    </div>

    <el-dialog v-model="create_open" title="创建持久目标" width="560px">
      <el-form label-position="top">
        <el-form-item label="标题">
          <el-input v-model="form.title" maxlength="255" placeholder="例如：每周竞品简报" />
        </el-form-item>
        <el-form-item label="目标描述">
          <el-input
            v-model="form.objective"
            type="textarea"
            :rows="3"
            placeholder="要达成什么，Agent 如何判断推进方向"
          />
        </el-form-item>
        <el-form-item label="成功标准（可验证）">
          <el-input
            v-model="form.success_criteria"
            type="textarea"
            :rows="2"
            placeholder="例如：产出 1 份 markdown，包含 3 家竞品与来源链接"
          />
        </el-form-item>
        <el-form-item label="优先级（0-100）">
          <el-input-number v-model="form.priority" :min="0" :max="100" :step="5" />
        </el-form-item>
        <el-form-item label="自主等级">
          <el-select v-model="form.autonomy_level" style="width: 160px">
            <el-option v-for="level in AUTONOMY_LEVELS" :key="level" :label="level" :value="level" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="create_open = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="submit_goal">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
/* ---------- 列表型骨架 ---------- */
.lp {
  padding: 0;
  gap: 0;
}

.lp__content {
  flex: 1;
  width: 100%;
  max-width: 1080px;
  margin: 0 auto;
  padding: 24px;
  min-height: 200px;
}

.lp__seg :deep(.el-radio-button__inner) {
  height: 36px;
  padding: 0 12px;
  font-size: 13px;
}

.lp__count {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

/* ---------- 概览卡 ---------- */
.at-overview {
  width: 100%;
  max-width: 1080px;
  margin: 0 auto;
  padding: 20px 24px 0;
}

.at-overview__grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.at-card {
  display: flex;
  flex-direction: column;
  gap: 6px;
  min-width: 0;
  padding: 14px 16px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-2, rgba(255, 255, 255, 0.02));
}

.at-card__label {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.at-card__value {
  min-width: 0;
  font-size: 24px;
  font-weight: 600;
  line-height: 1.2;
  color: var(--text, #ececec);
  font-variant-numeric: tabular-nums;
}

.at-card__value--text {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 15px;
  font-weight: 500;
}

.at-card__sub {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 12px;
  color: var(--text-4, #7a7a7a);
}

@media (max-width: 900px) {
  .at-overview__grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

/* ---------- 工具条 / 错误 / 加载 / 空态 ---------- */
.at-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.at-toolbar__tip {
  min-width: 0;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.at-toolbar__btn {
  flex: none;
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

.at-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 12px 0;
  padding: 12px 14px;
  border: 1px solid color-mix(in srgb, var(--st-error) 40%, transparent);
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint);
  font-size: 13px;
  color: var(--text, #ececec);
}

.at-error--soft {
  border-color: var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface-2, rgba(255, 255, 255, 0.02));
  color: var(--text-2, #b4b4b4);
}

.at-loading {
  padding: 32px 0;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  text-align: center;
}

.at-empty {
  padding: 48px 16px;
  text-align: center;
}

.at-empty__title {
  margin: 0 0 6px;
  font-size: 15px;
  color: var(--text, #ececec);
}

.at-empty__desc {
  margin: 0;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

/* ---------- 表格单元 ---------- */
.at-title {
  display: block;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.at-sub {
  display: block;
  margin-top: 2px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.at-sub--budget {
  margin-top: 0;
}

.at-tag {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 6px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.at-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
}

.at-state__dot {
  width: 7px;
  height: 7px;
  flex: none;
  border-radius: var(--radius-pill, 999px);
  background: var(--st-idle);
}

.at-state.is-run {
  color: var(--st-running);
}

.at-state.is-run .at-state__dot {
  background: var(--st-running);
}

.at-state.is-ok {
  color: var(--st-success, var(--st-running));
}

.at-state.is-ok .at-state__dot {
  background: var(--st-success, var(--st-running));
}

.at-state.is-off {
  color: var(--st-error);
}

.at-state.is-off .at-state__dot {
  background: var(--st-error);
}

.at-acts {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 2px;
}

.act {
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid transparent;
  background: transparent;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
  transition:
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    color var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease);
}

.act:hover:not(:disabled) {
  background: var(--surface-3, #303030);
  border-color: var(--border, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}

.act:disabled {
  cursor: not-allowed;
  opacity: 0.5;
}

.act--danger:hover:not(:disabled) {
  background: var(--st-error-tint);
  border-color: color-mix(in srgb, var(--st-error) 40%, transparent);
  color: var(--st-error);
}

/* ---------- 策略摘要 ---------- */
.at-policy {
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-2, rgba(255, 255, 255, 0.02));
}

.at-policy__grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 24px;
  padding: 8px 16px;
}

.at-policy__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 44px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.at-policy__key {
  flex: none;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.at-policy__val {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 14px;
  color: var(--text, #ececec);
}

.at-policy__budget {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  padding: 16px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.at-budget {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}

.at-budget__item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 26px;
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  background: var(--surface, transparent);
}

.at-budget__key {
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.at-budget__val {
  font-size: 13px;
  color: var(--text, #ececec);
}

@media (max-width: 768px) {
  .at-policy__grid {
    grid-template-columns: 1fr;
  }
}

@media (prefers-reduced-motion: reduce) {
  .act {
    transition: none;
  }
}
</style>