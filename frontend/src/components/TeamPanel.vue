<script setup lang="ts">
/**
 * 本文件用途：**团队面板**（WB-16 只读展示 + WB-17 成员 stop/send/显式改派）。
 *
 * 依据：
 *   - WB-14 确认快照 `team_plan_v1`（父任务 `work_reports(status='team_plan')`，
 *     GET /api/v1/tasks/{task_id}/team-plan 只读返回）→ 角色/依赖/预算/critical；
 *   - WB-7 AgentRun 读模型 `GET /tasks/{id}/agent-runs` → `agent_run_id` 短码 /
 *     run_state / attempt / agent_name / 摘要；
 *   - 子任务读模型（TaskDetail）→ tasks.status、tokens_used、error_message。
 *
 * 展示口径（WB-16 V-1/V-2/V-4，WB-17 V-4）：
 *   - 成员行顺序与快照 `members[]` 一致；缺失字段显示「—」，**绝不伪造** run/状态/预算；
 *   - blocked/partial/critical 语义来自冻结口径（team_run.py 结果文本 + critical 计划字段），
 *     本组件只识别原文，不新增状态；
 *   - 控制（WB-17）：成员 stop 复用既有 `POST /agent-runs/{run_id}/stop`；send 复用既有
 *     `POST /tasks/{task_id}/input`（只定位成员 task_id，不广播）；改派仅在用户显式弹窗
 *     确认后调用 `POST /tasks/{parent}/team-reassign`。**无新 WS/新消息协议**；操作成功后
 *     向父组件 emit `refresh`，由既有 15s 结构轮询/手动刷新同源刷新。
 *   - 显隐：stop/send 仅 active 成员（created/planning/executing/waiting_input/retrying 或
 *     run_state pending/running）；改派仅 run 已结束且非 done 的成员（运行中请先显式停止）。
 *
 * 与旧面板的关系：父组件（MultiAgentPanel）仅在 `VITE_TEAM_ENABLED === 'true'` 且
 * 快照存在时渲染本组件；否则保留旧多 Agent 面板（404/不可用回退，不阻塞聊天）。
 */
import { computed, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { ElMessage } from '@/ui/message'
import type { AgentListItem } from '@/api/agent'
import { submitTaskInput, type TaskDetail } from '@/api/task'
import { postSteer } from '@/api/steer'
import {
  attempt_label,
  build_team_member_rows,
  can_reassign_member,
  describe_team_control_error,
  describe_team_outcome,
  is_team_member_active,
  run_state_label,
  short_agent_run_id,
  stopAgentRun,
  teamReassign,
  token_pair_label,
  type AgentRunItem,
  type TeamMemberRow,
  type TeamPlanSnapshot
} from '@/api/agentRun'
import StatusDot from '@/components/StatusDot.vue'
import AgentAvatar from '@/components/effects/AgentAvatar.vue'
import {
  derive_agent_avatar_state,
  is_agent_avatar_type,
  type AgentAvatarType
} from '@/components/effects/agentAvatarTypes'
import { useAgentStore } from '@/stores/agent'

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
  /** 当前用户的 Agent 列表（改派时可选择新 Agent；缺失时只沿用原 Agent） */
  agents?: AgentListItem[]
}>()

/** 操作成功后通知父组件按既有通道刷新（不新增 WS/定时器）。 */
const emit = defineEmits<{ (e: 'refresh'): void }>()

const agent_store = useAgentStore()

/** Agent 头像配置（agent_id → 体型/颜色）；缺省由 AgentAvatar 稳定派生 */
const agent_avatar_map = computed<Record<number, { type: AgentAvatarType | null; color: string | null }>>(() => {
  const map: Record<number, { type: AgentAvatarType | null; color: string | null }> = {}
  for (const agent of agent_store.agents) {
    map[agent.id] = {
      type: is_agent_avatar_type(agent.avatar_type) ? agent.avatar_type : null,
      color: agent.avatar_color ?? null
    }
  }
  return map
})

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

/** 表格 slot 的 row 为宽松类型；显隐判定交给 api/agentRun.ts 的纯函数（不伪造状态）。 */
function row_active(row: unknown): boolean {
  return is_team_member_active(row as TeamMemberRow)
}

function row_reassignable(row: unknown): boolean {
  return can_reassign_member(row as TeamMemberRow)
}

/* --------------------------- 成员 stop（复用既有端点） --------------------------- */

/** 正在停止的 run ID（按钮 loading；避免重复点击） */
const stopping_run_id = ref<string | null>(null)

async function stop_member(row: unknown): Promise<void> {
  const member = row as TeamMemberRow
  if (!member?.agent_run_id) {
    ElMessage.warning('该成员缺少 run 标识，无法停止')
    return
  }
  try {
    await ElMessageBox.confirm(
      `停止成员「${member.role || member.key}」（run ${short_agent_run_id(member.agent_run_id)}）？`
        + '只停止该成员，不影响兄弟成员与父任务。',
      '停止成员',
      { type: 'warning', confirmButtonText: '停止', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  stopping_run_id.value = member.agent_run_id
  try {
    const result = await stopAgentRun(member.agent_run_id)
    ElMessage.success(`已停止成员 ${member.key}（任务 #${result.task_id} → ${result.status}）`)
    emit('refresh')
  } catch (error) {
    ElMessage.error(describe_team_control_error(error))
  } finally {
    stopping_run_id.value = null
  }
}

/* ------------------- 成员 send（复用既有 task input，不广播） ------------------- */

const send_target = ref<TeamMemberRow | null>(null)
const send_text = ref('')
const send_error = ref('')
const send_submitting = ref(false)
const send_open = computed({
  get: () => send_target.value !== null,
  set: (value: boolean) => {
    if (!value) close_send()
  }
})

function open_send(row: unknown): void {
  const member = row as TeamMemberRow
  send_target.value = member
  send_text.value = ''
  send_error.value = ''
}

function close_send(): void {
  if (send_submitting.value) return
  send_target.value = null
  send_text.value = ''
  send_error.value = ''
}

async function submit_send(): Promise<void> {
  const member = send_target.value
  if (!member) return
  const text = send_text.value.trim()
  if (!text) {
    send_error.value = '请输入要发送给该成员的内容'
    return
  }
  send_submitting.value = true
  send_error.value = ''
  try {
    // 复用既有 input/steer 通道：waiting_input 走 input；运行中走 steer（不广播、不新增协议）
    if (member.status === 'waiting_input') {
      await submitTaskInput(member.task_id, { content: text, input_type: 'text' }, { silent: true })
    } else {
      const message_id = crypto.randomUUID()
      const result = await postSteer(member.task_id, {
        clientMessageId: message_id,
        queueId: message_id,
        version: 1,
        payload: {
          text,
          attachments: [],
          mentions: [],
          workspace: '',
          model: 'chat',
          mode: 'goal',
          permission: 'default'
        }
      })
      if (!result.accepted) {
        throw new Error(result.reason || '插话未被成员受理')
      }
    }
    ElMessage.success(`已发送到成员「${member.role || member.key}」（任务 #${member.task_id}）`)
    send_target.value = null
    send_text.value = ''
    emit('refresh')
  } catch (error) {
    send_error.value = describe_team_control_error(error)
  } finally {
    send_submitting.value = false
  }
}

/* ------------------- 显式改派（新端点；显式弹窗确认，不自动） ------------------- */

const reassign_target = ref<TeamMemberRow | null>(null)
const reassign_agent_id = ref<number | null>(null)
const reassign_description = ref('')
const reassign_budget = ref<number | null>(null)
const reassign_critical = ref(false)
const reassign_reason = ref('')
const reassign_confirmed = ref(false)
const reassign_error = ref('')
const reassign_submitting = ref(false)
const reassign_open = computed({
  get: () => reassign_target.value !== null,
  set: (value: boolean) => {
    if (!value) close_reassign()
  }
})

/** 可选的 Agent（当前成员 Agent 不在列表时补一个禁用占位，不伪造名称）。 */
const agent_options = computed(() => {
  const list = (props.agents ?? []).map((agent) => ({ id: agent.id, name: agent.name }))
  const current = reassign_target.value?.agent_id
  if (current != null && !list.some((agent) => agent.id === current)) {
    list.unshift({ id: current, name: `当前 Agent #${current}` })
  }
  return list
})

function open_reassign(row: unknown): void {
  const member = row as TeamMemberRow
  reassign_target.value = member
  reassign_agent_id.value = member.agent_id
  reassign_description.value = ''
  reassign_budget.value = member.budget
  reassign_critical.value = member.critical === true
  reassign_reason.value = ''
  reassign_confirmed.value = false
  reassign_error.value = ''
}

function close_reassign(): void {
  if (reassign_submitting.value) return
  reassign_target.value = null
  reassign_error.value = ''
}

async function submit_reassign(): Promise<void> {
  const member = reassign_target.value
  if (!member) return
  if (!reassign_confirmed.value) {
    reassign_error.value = '请先勾选确认：这是显式改派，旧 run 会保留'
    return
  }
  reassign_submitting.value = true
  reassign_error.value = ''
  try {
    const result = await teamReassign(props.parent_task_id, {
      replaced_task_id: member.task_id,
      replaced_run_id: member.agent_run_id,
      agent_id: reassign_agent_id.value,
      description: reassign_description.value.trim() || null,
      budget: reassign_budget.value,
      critical: reassign_critical.value,
      reason: reassign_reason.value.trim() || null
    })
    ElMessage.success(
      `已改派成员 ${member.key}：新任务 #${result.new_task_id}，新 run `
        + `${short_agent_run_id(result.new_agent_run_id)}`
        + (result.replayed ? '（幂等重放，未重复创建）' : '；旧 run 保留，未自动启动')
    )
    reassign_target.value = null
    emit('refresh')
  } catch (error) {
    reassign_error.value = describe_team_control_error(error)
  } finally {
    reassign_submitting.value = false
  }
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
          <span class="team-panel__agent">
            <AgentAvatar
              v-if="row.agent_id != null"
              :agent-id="row.agent_id"
              :name="row.agent_name || `Agent #${row.agent_id}`"
              :type="agent_avatar_map[row.agent_id]?.type ?? null"
              :color="agent_avatar_map[row.agent_id]?.color ?? null"
              :state="derive_agent_avatar_state(row.status || row.run_state)"
              :size="22"
            />
            <span data-wb16-team-agent>{{ row.agent_name || '—' }}</span>
          </span>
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
      <el-table-column label="操作" width="152" fixed="right">
        <template #default="{ row }">
          <!-- WB-17：stop/send 仅 active 成员；改派仅 run 已结束且非 done 的成员 -->
          <div class="team-panel__actions" data-wb17-team-actions>
            <el-button
              v-if="row_active(row)"
              size="small"
              :loading="stopping_run_id === row.agent_run_id"
              data-wb17-team-stop
              @click="stop_member(row)"
            >停止</el-button>
            <el-button
              v-if="row_active(row)"
              size="small"
              data-wb17-team-send
              @click="open_send(row)"
            >发送</el-button>
            <el-button
              v-if="row_reassignable(row)"
              size="small"
              type="warning"
              plain
              data-wb17-team-reassign
              @click="open_reassign(row)"
            >改派</el-button>
            <span
              v-if="!row_active(row) && !row_reassignable(row)"
              class="team-panel__key"
            >—</span>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <p class="team-panel__foot">
      只读视图：成员身份/预算/依赖来自确认快照（team_plan_v1），运行态与摘要来自 AgentRun
      读模型与任务轮询；缺失显示「—」，每 15 秒随结构刷新（无新增 WebSocket）。
      控制为 owner-only：停止复用既有 agent-run stop（只停该成员）；发送复用既有 task
      input（waiting_input）或 steer（运行中），只到该成员，不广播；改派需显式确认（旧 run 保留、不自动启动）。
    </p>

    <!-- WB-17：成员 send（复用既有 POST /tasks/{task_id}/input，不新增协议） -->
    <el-dialog
      v-model="send_open"
      :title="send_target ? `发送给成员：${send_target.role || send_target.key}` : '发送给成员'"
      width="480px"
      data-wb17-send-dialog
    >
      <p class="team-panel__dialog-hint">
        目标成员任务 #{{ send_target?.task_id }}（只发送到该成员，不广播）。复用既有
        task input/steer 通道：waiting_input 走 input，运行中走 steer；其它状态由后端按既有语义拒绝。
      </p>
      <el-input
        v-model="send_text"
        type="textarea"
        :rows="4"
        maxlength="2000"
        show-word-limit
        placeholder="输入要发送给该成员的内容"
        data-wb17-send-text
      />
      <p v-if="send_error" class="team-panel__dialog-error" data-wb17-send-error>
        {{ send_error }}
      </p>
      <template #footer>
        <el-button :disabled="send_submitting" @click="close_send">取消</el-button>
        <el-button
          type="primary"
          :loading="send_submitting"
          data-wb17-send-submit
          @click="submit_send"
        >发送</el-button>
      </template>
    </el-dialog>

    <!-- WB-17：显式改派（弹窗 + 确认勾选；不自动、不静默替换） -->
    <el-dialog
      v-model="reassign_open"
      :title="reassign_target ? `显式改派成员：${reassign_target.role || reassign_target.key}` : '显式改派成员'"
      width="560px"
      data-wb17-reassign-dialog
    >
      <p class="team-panel__dialog-hint">
        同一父任务下新建子任务 + run + 授权；被替换成员任务 #{{ reassign_target?.task_id }}
        （run {{ short_agent_run_id(reassign_target?.agent_run_id || '') }}）的旧 run 保留，
        <b>不会自动停止/删除/重试</b>。新 run 只创建为 pending，不自动启动执行。
      </p>
      <el-form label-width="92px" size="small">
        <el-form-item label="新 Agent">
          <el-select
            v-model="reassign_agent_id"
            filterable
            placeholder="沿用原 Agent"
            data-wb17-reassign-agent
          >
            <el-option
              v-for="agent in agent_options"
              :key="agent.id"
              :label="`${agent.name} #${agent.id}`"
              :value="agent.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="任务描述">
          <el-input
            v-model="reassign_description"
            type="textarea"
            :rows="2"
            maxlength="500"
            show-word-limit
            placeholder="留空沿用原成员描述/输入"
            data-wb17-reassign-description
          />
        </el-form-item>
        <el-form-item label="预算">
          <el-input-number
            v-model="reassign_budget"
            :min="1"
            :step="1000"
            controls-position="right"
            data-wb17-reassign-budget
          />
          <span class="team-panel__dialog-hint">≤ 父任务剩余；旧成员预算不回收</span>
        </el-form-item>
        <el-form-item label="critical">
          <el-checkbox v-model="reassign_critical" data-wb17-reassign-critical>
            critical 成员失败 → 团队 error
          </el-checkbox>
        </el-form-item>
        <el-form-item label="改派原因">
          <el-input
            v-model="reassign_reason"
            maxlength="200"
            show-word-limit
            placeholder="可选（仅审计输入）"
            data-wb17-reassign-reason
          />
        </el-form-item>
      </el-form>
      <el-checkbox v-model="reassign_confirmed" data-wb17-reassign-confirm>
        我确认：这是显式改派，将新建子任务/run，旧 run 保留且不会自动启动新 run
      </el-checkbox>
      <p v-if="reassign_error" class="team-panel__dialog-error" data-wb17-reassign-error>
        {{ reassign_error }}
      </p>
      <template #footer>
        <el-button :disabled="reassign_submitting" @click="close_reassign">取消</el-button>
        <el-button
          type="warning"
          :loading="reassign_submitting"
          :disabled="!reassign_confirmed"
          data-wb17-reassign-submit
          @click="submit_reassign"
        >确认改派</el-button>
      </template>
    </el-dialog>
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

.team-panel__agent {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  vertical-align: middle;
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

.team-panel__actions {
  display: flex;
  align-items: center;
  gap: var(--sp-1);
  flex-wrap: wrap;
}

.team-panel__dialog-hint {
  margin: 0 0 var(--sp-2);
  font-size: var(--fs-sm);
  line-height: 1.6;
  color: var(--text-2);
}

.team-panel__dialog-error {
  margin: var(--sp-2) 0 0;
  font-size: var(--fs-sm);
  color: var(--st-error);
  overflow-wrap: anywhere;
}

.team-panel__foot {
  margin: 0;
  font-size: var(--fs-sm);
  color: var(--text-3);
}
</style>