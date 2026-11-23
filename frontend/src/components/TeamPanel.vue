<script setup lang="ts">
/**
 * 本文件用途：**团队只读面板**（WB-16 Stage C2）。
 *
 * 依据：
 *   - WB-14 确认快照 `team_plan_v1`（父任务 `work_reports(status='team_plan')`，
 *     GET /api/v1/tasks/{task_id}/team-plan 只读返回）→ 角色/依赖/预算/critical；
 *   - WB-7 AgentRun 读模型 `GET /tasks/{id}/agent-runs` → `agent_run_id` 短码 /
 *     run_state / attempt / agent_name / 摘要；
 *   - 子任务读模型（TaskDetail）→ tasks.status、tokens_used、error_message。
 *
 * 展示口径（卡 V-1/V-2/V-4）：
 *   - 成员行顺序与快照 `members[]` 一致；缺失字段显示「—」，**绝不伪造** run/状态/预算；
 *   - blocked/partial/critical 语义来自冻结口径（team_run.py 结果文本 + critical 计划字段），
 *     本组件只识别原文，不新增状态；
 *   - **只读**：无 stop/send/改派按钮、无写接口、无新 WS；不展示 raw CoT/正文；
 *     刷新由父组件既有 15s 结构轮询驱动（本组件无定时器/订阅）。
 *
 * 与旧面板的关系：父组件（MultiAgentPanel）仅在 `VITE_TEAM_ENABLED === 'true'` 且
 * 快照存在时渲染本组件；否则保留旧多 Agent 面板（404/不可用回退，不阻塞聊天）。
 */
import { computed } from 'vue'
import type { TaskDetail } from '@/api/task'
import {
  attempt_label,
  build_team_member_rows,
  describe_team_outcome,
  run_state_label,
  short_agent_run_id,
  token_pair_label,
  type AgentRunItem,
  type TeamMemberRow,
  type TeamPlanSnapshot
} from '@/api/agentRun'
import StatusDot from '@/components/StatusDot.vue'

const props = defineProps<{
  /** 父任务 ID（用于数据归属展示；成员数据均按该父任务快照） */
  parent_task_id: number
  /** 已确认的团队方案快照（team_plan_v1；来自只读 GET /team-plan） */
  snapshot: TeamPlanSnapshot
  /** 父任务组的 AgentRun 读模型（自身 + 直接子任务 runs） */
  runs: AgentRunItem[]
  /** 父任务组的子任务详情（补 used_tokens / error_message；缺失不影响展示） */
  details: TaskDetail[]
  /** 父任务状态（tasks.status；用于团队整体结果判定） */
  parent_status: string
  /** 父任务结果摘要（partial 前缀判定；只读原文） */
  parent_summary: string | null
}>()

/** 成员行（快照 + 读模型 + 子任务详情合并；纯函数在 api/agentRun.ts） */
const rows = computed<TeamMemberRow[]>(() =>
  build_team_member_rows(props.snapshot, props.runs, props.details)
)

/** 团队整体结果（critical→error / 非 critical→partial + blocked 语义） */
const outcome = computed(() =>
  describe_team_outcome(props.parent_status, props.parent_summary, rows.value)
)

/** 团队 brief（只展示确认时的目标/接口约定，不展示父对话/CoT） */
const brief = computed(() => {
  const text = props.snapshot.team_plan?.brief
  return typeof text === 'string' && text.trim() ? text.trim() : ''
})

/** 成员状态计数（按展示标签聚合） */
const counts = computed<Record<string, number>>(() => {
  const map: Record<string, number> = {}
  for (const row of rows.value) {
    map[row.outcome_label] = (map[row.outcome_label] ?? 0) + 1
  }
  return map
})

/** 依赖 key 展示（表格 slot 的 row 为宽松类型，读取前做形状守卫，不伪造） */
function depends_label(row: unknown): string {
  const deps = (row as TeamMemberRow | null)?.depends_on
  return Array.isArray(deps) && deps.length ? deps.join('、') : '—'
}
</script>

<template>
  <section
    class="team-panel"
    data-wb16-team-panel
    :data-parent-task-id="parent_task_id"
  >
    <div class="team-panel__head">
      <p v-if="brief" class="team-panel__brief" data-wb16-team-brief>{{ brief }}</p>
      <p class="team-panel__meta">
        <span class="team-panel__outcome" :class="`is-${outcome.kind}`" data-wb16-team-outcome>
          {{ outcome.label }}
        </span>
        <span
          v-if="outcome.detail"
          class="team-panel__outcome-detail"
          data-wb16-team-outcome-detail
        >{{ outcome.detail }}</span>
        <span class="team-panel__counts">
          <span v-for="(count, label) in counts" :key="label">{{ label }} × {{ count }}</span>
        </span>
      </p>
    </div>

    <el-table :data="rows" size="small" class="team-panel__table">
      <el-table-column label="成员" min-width="128">
        <template #default="{ row }">
          <span class="team-panel__role" data-wb16-team-role>{{ row.role || '—' }}</span>
          <span class="team-panel__key">({{ row.key }})</span>
          <span
            v-if="row.critical"
            class="team-panel__badge is-critical"
            data-wb16-team-critical
            title="critical 成员失败会导致团队 error"
          >critical</span>
        </template>
      </el-table-column>
      <el-table-column label="Agent" min-width="104">
        <template #default="{ row }">
          <span data-wb16-team-agent>{{ row.agent_name || '—' }}</span>
          <span v-if="row.agent_id != null" class="team-panel__key">#{{ row.agent_id }}</span>
        </template>
      </el-table-column>
      <el-table-column label="Run" min-width="132">
        <template #default="{ row }">
          <span
            class="team-panel__run-id"
            data-wb16-team-run-id
            :title="row.agent_run_id || 'AgentRun 读模型不可用或无 run'"
          >{{ short_agent_run_id(row.agent_run_id) || '—' }}</span>
          <span class="team-panel__attempt" data-wb16-team-attempt>
            {{ attempt_label(row.attempt_no) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="Run 状态" width="88">
        <template #default="{ row }">
          <span class="team-panel__run-state" data-wb16-team-run-state>
            {{ run_state_label(row.run_state) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="状态" width="118">
        <template #default="{ row }">
          <StatusDot :status="row.status" show_text />
          <span class="team-panel__outcome-text" data-wb16-team-member-outcome>
            {{ row.outcome_label }}
          </span>
          <span
            v-if="row.blocked"
            class="team-panel__badge is-blocked"
            data-wb16-team-blocked
            title="上游依赖失败，成员被阻塞（运行器冻结语义）"
          >blocked</span>
          <span
            v-else-if="row.waiting_dependency"
            class="team-panel__badge is-waiting"
            data-wb16-team-waiting
            title="依赖成员尚未完成，本成员还未被触发"
          >等待依赖</span>
        </template>
      </el-table-column>
      <el-table-column label="预算/已用" width="132">
        <template #default="{ row }">
          <span class="team-panel__budget" data-wb16-team-budget>
            {{ token_pair_label(row.budget, row.used_tokens) }}
          </span>
        </template>
      </el-table-column>
      <el-table-column label="依赖" width="104">
        <template #default="{ row }">
          <span class="team-panel__depends" data-wb16-team-depends>{{ depends_label(row) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="结果摘要" min-width="180">
        <template #default="{ row }">
          <span class="team-panel__summary" data-wb16-team-summary>{{ row.summary || '—' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="失败原因" min-width="140">
        <template #default="{ row }">
          <span class="team-panel__error" data-wb16-team-error>{{ row.failure_reason || '—' }}</span>
        </template>
      </el-table-column>
    </el-table>

    <p class="team-panel__foot">
      只读视图：成员身份/预算/依赖来自确认快照（team_plan_v1），运行态与摘要来自 AgentRun
      读模型与任务轮询；缺失显示「—」，每 15 秒随结构刷新（无新增 WebSocket）。
    </p>
  </section>
</template>

<style scoped>
.team-panel {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.team-panel__head {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
}

.team-panel__brief {
  margin: 0;
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-2);
}

.team-panel__meta {
  margin: 0;
  display: flex;
  align-items: center;
  gap: var(--sp-2);
  flex-wrap: wrap;
  font-size: var(--fs-sm);
  color: var(--text-2);
}

.team-panel__outcome {
  padding: 1px 8px;
  border-radius: var(--radius-xs);
  background: var(--surface);
  color: var(--text);
}

.team-panel__outcome.is-done {
  color: var(--st-done);
}

.team-panel__outcome.is-partial,
.team-panel__outcome.is-cancelled {
  color: var(--st-waiting, #e3a72f);
}

.team-panel__outcome.is-error {
  color: var(--st-error);
}

.team-panel__outcome-detail,
.team-panel__counts {
  color: var(--text-3);
}

.team-panel__counts {
  display: inline-flex;
  gap: var(--sp-2);
  flex-wrap: wrap;
}

.team-panel__table {
  border-radius: var(--radius-xs);
}

.team-panel__role {
  color: var(--text);
}

.team-panel__key,
.team-panel__attempt,
.team-panel__outcome-text {
  margin-left: var(--sp-1);
  font-size: var(--fs-sm);
  color: var(--text-3);
}

.team-panel__run-id {
  font-family: var(--font-mono);
  font-size: var(--fs-sm);
  color: var(--text);
}

.team-panel__run-state,
.team-panel__budget,
.team-panel__depends,
.team-panel__summary,
.team-panel__error {
  font-size: var(--fs-sm);
  color: var(--text-2);
  overflow-wrap: anywhere;
}

.team-panel__budget {
  font-variant-numeric: tabular-nums;
}

.team-panel__badge {
  display: inline-block;
  margin-left: var(--sp-1);
  padding: 0 6px;
  border-radius: var(--radius-xs);
  font-size: var(--fs-sm);
  line-height: 1.7;
}

.team-panel__badge.is-critical {
  color: var(--st-error);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.12));
}

.team-panel__badge.is-blocked {
  color: var(--st-error);
  background: var(--st-error-tint, rgba(255, 90, 71, 0.12));
}

.team-panel__badge.is-waiting {
  color: var(--st-waiting, #e3a72f);
  background: var(--st-waiting-tint, rgba(227, 167, 47, 0.12));
}

.team-panel__foot {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--text-3);
}
</style>