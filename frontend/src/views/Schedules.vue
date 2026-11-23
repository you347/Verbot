<script setup lang="ts">
/**
 * 本文件用途：定时任务（任务模板 + 调度规则）。
 * 依据契约：contracts/openapi/java-api.yaml（schedule 段）
 * 形态：列表型（52 标题区 + 48 筛选条 + max 1080 内容区 + 56 分页）
 *
 * 字段现实：后端只回 schedule_kind / schedule_hour / schedule_minute / schedule_weekday /
 *   interval_minutes，没有 cron 字符串。人类可读文案由本页前端拼（schedule_text），
 *   不显示原始 JSON，也不给后端加表达式字段。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import {
  createSchedule,
  deleteSchedule,
  listSchedules,
  runScheduleNow,
  updateSchedule,
  type ScheduleKind,
  type ScheduledTaskItem
} from '@/api/schedule'
import { useAgentStore } from '@/stores/agent'
import { format_datetime, format_relative_time } from '@/utils/format'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'
import DataTable from '@/components/pages/DataTable.vue'

const router = useRouter()
const agent_store = useAgentStore()

const rows = ref<ScheduledTaskItem[]>([])
const loading = ref(false)

const dialog_open = ref(false)
const editing_id = ref<number | null>(null)
const saving = ref(false)

/** 筛选 */
const state_filter = ref<'all' | 'on' | 'off'>('all')
const agent_filter = ref<number | null>(null)
const keyword = ref('')

/** 本地分页（/api/v1/schedules 返回数组，不分页；只切真实数组） */
const page = ref(1)
const PAGE_SIZE = 20

const HOURS = Array.from({ length: 24 }, (_, i) => String(i).padStart(2, '0'))
const MINUTES = ['00', '05', '10', '15', '20', '25', '30', '35', '40', '45', '50', '55']
const WEEKDAYS = [
  { label: '周一', value: 1 },
  { label: '周二', value: 2 },
  { label: '周三', value: 3 },
  { label: '周四', value: 4 },
  { label: '周五', value: 5 },
  { label: '周六', value: 6 },
  { label: '周日', value: 7 }
]

const form = reactive({
  name: '',
  agent_id: 0,
  input_text: '',
  command_mode: 'goal' as 'plan' | 'goal',
  workspace_path: '',
  token_budget: '',
  schedule_kind: 'daily' as ScheduleKind,
  hour: '09',
  minute: '00',
  weekday: 1,
  interval_minutes: 60,
  enabled: true
})

const enabled_count = computed(() => rows.value.filter((r) => r.enabled).length)

const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return rows.value.filter((row) => {
    if (state_filter.value === 'on' && !row.enabled) return false
    if (state_filter.value === 'off' && row.enabled) return false
    if (agent_filter.value != null && row.agent_id !== agent_filter.value) return false
    if (!kw) return true
    return [row.name, row.input_text, row.workspace_path].some((t) =>
      String(t ?? '').toLowerCase().includes(kw)
    )
  })
})

const paged = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE
  return filtered.value.slice(start, start + PAGE_SIZE)
})

watch([state_filter, agent_filter, keyword], () => {
  page.value = 1
})

onMounted(async () => {
  await Promise.all([agent_store.fetchAgents().catch(() => undefined), load()])
  if (!form.agent_id && agent_store.agents.length) {
    form.agent_id = agent_store.agents[0].id
  }
})

async function load(): Promise<void> {
  loading.value = true
  try {
    rows.value = await listSchedules()
  } catch {
    // request 层已弹出可见错误提示，保持页面可重试
  } finally {
    loading.value = false
  }
}

function agent_label(id: number): string {
  return agent_store.agents.find((a) => a.id === id)?.name ?? `Agent #${id}`
}

/** 调度文案只在展示层拼：后端只存原始字段，两边各拼一份迟早不一致 */
function schedule_text(row: ScheduledTaskItem): string {
  if (row.schedule_kind === 'interval') {
    return `每 ${row.interval_minutes ?? 60} 分钟`
  }
  const time = `${String(row.schedule_hour ?? 9).padStart(2, '0')}:${String(
    row.schedule_minute ?? 0
  ).padStart(2, '0')}`
  if (row.schedule_kind === 'weekly') {
    const label = WEEKDAYS.find((w) => w.value === row.schedule_weekday)?.label ?? '周一'
    return `每${label} ${time}`
  }
  return `每天 ${time}`
}

function reset_filters(): void {
  state_filter.value = 'all'
  agent_filter.value = null
  keyword.value = ''
  page.value = 1
}

function reset_form(): void {
  form.name = ''
  form.agent_id = agent_store.agents[0]?.id ?? 0
  form.input_text = ''
  form.command_mode = 'goal'
  form.workspace_path = ''
  form.token_budget = ''
  form.schedule_kind = 'daily'
  form.hour = '09'
  form.minute = '00'
  form.weekday = 1
  form.interval_minutes = 60
  form.enabled = true
}

function open_create(): void {
  editing_id.value = null
  reset_form()
  dialog_open.value = true
}

function open_edit(row: ScheduledTaskItem): void {
  editing_id.value = row.id
  form.name = row.name
  form.agent_id = row.agent_id
  form.input_text = row.input_text
  form.command_mode = row.command_mode
  form.workspace_path = row.workspace_path
  form.token_budget = row.token_budget == null ? '' : String(row.token_budget)
  form.schedule_kind = row.schedule_kind
  form.hour = String(row.schedule_hour ?? 9).padStart(2, '0')
  form.minute = String(row.schedule_minute ?? 0).padStart(2, '0')
  form.weekday = row.schedule_weekday ?? 1
  form.interval_minutes = row.interval_minutes ?? 60
  form.enabled = row.enabled
  dialog_open.value = true
}

function build_payload() {
  const budget = String(form.token_budget ?? '').trim()
  if (budget && !/^\d+$/.test(budget)) {
    throw new Error('预算只能是整数 token 数')
  }
  return {
    name: form.name.trim(),
    agent_id: form.agent_id,
    input_text: form.input_text.trim(),
    command_mode: form.command_mode,
    workspace_path: form.workspace_path.trim(),
    token_budget: budget ? Number(budget) : null,
    schedule_kind: form.schedule_kind,
    schedule_hour: form.schedule_kind === 'interval' ? null : Number(form.hour),
    schedule_minute: form.schedule_kind === 'interval' ? null : Number(form.minute),
    schedule_weekday: form.schedule_kind === 'weekly' ? form.weekday : null,
    interval_minutes: form.schedule_kind === 'interval' ? form.interval_minutes : null,
    enabled: form.enabled
  }
}

async function submit(): Promise<void> {
  if (!form.name.trim() || !form.input_text.trim() || !form.workspace_path.trim()) {
    ElMessage.warning('名称、提示词、工作区都不能为空')
    return
  }
  let payload: ReturnType<typeof build_payload>
  try {
    payload = build_payload()
  } catch (e) {
    ElMessage.warning(e instanceof Error ? e.message : '参数不合法')
    return
  }

  saving.value = true
  try {
    if (editing_id.value === null) {
      await createSchedule(payload)
      ElMessage.success('已创建，按计划自动运行')
    } else {
      const { agent_id: _ignored, ...rest } = payload
      await updateSchedule(editing_id.value, rest)
      ElMessage.success('已保存')
    }
    dialog_open.value = false
    await load()
  } catch {
    // 统一错误提示
  } finally {
    saving.value = false
  }
}

async function toggle(row: ScheduledTaskItem): Promise<void> {
  await updateSchedule(row.id, { enabled: !row.enabled }).catch(() => undefined)
  await load()
}

async function run_now(row: ScheduledTaskItem): Promise<void> {
  try {
    const updated = await runScheduleNow(row.id)
    if (updated.last_status === 'failed') {
      // 失败不吞：后端已把原因落到行上，这里同步提示（不跳任务详情）
      ElMessage.error(`派发失败：${updated.last_error ?? '未知原因'}`)
      await load()
      return
    }
    ElMessage.success('已派发一次')
    await load()
    if (updated.last_task_id) {
      void router.push(`/tasks/${updated.last_task_id}`)
    }
  } catch {
    // 统一错误提示
  }
}

async function remove(row: ScheduledTaskItem): Promise<void> {
  try {
    await ElMessageBox.confirm(`删除定时任务「${row.name}」？已生成的历史任务不受影响。`, '删除确认', {
      type: 'warning'
    })
  } catch {
    return
  }
  await deleteSchedule(row.id).catch(() => undefined)
  ElMessage.success('已删除')
  await load()
}
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader
      title="定时任务"
      :desc="`共 ${rows.length} 个 · 启用 ${enabled_count} 个 · 到点自动生成任务，执行历史与简报照常留档`"
    >
      <button type="button" class="btn btn-primary pg-btn" @click="open_create">
        新建定时任务
      </button>
    </PageHeader>

    <FilterBar>
      <el-radio-group v-model="state_filter" class="lp__seg">
        <el-radio-button label="all">全部</el-radio-button>
        <el-radio-button label="on">已启用</el-radio-button>
        <el-radio-button label="off">已暂停</el-radio-button>
      </el-radio-group>

      <el-select v-model="agent_filter" class="lp__select" placeholder="执行 Agent" clearable>
        <el-option
          v-for="agent in agent_store.agents"
          :key="agent.id"
          :label="agent.name"
          :value="agent.id"
        />
      </el-select>

      <el-input
        v-model="keyword"
        class="lp__search"
        placeholder="搜索名称 / 提示词 / 工作区"
        clearable
      />
      <el-button @click="reset_filters">重置</el-button>

      <template #end>
        <span class="lp__count num">{{ filtered.length }} 项</span>
      </template>
    </FilterBar>

    <div class="lp__content">
      <DataTable
        :loading="loading"
        :empty="!loading && !filtered.length"
        :empty-title="rows.length ? '没有匹配的定时任务' : '还没有定时任务'"
        :empty-desc="
          rows.length
            ? '换个状态、Agent 或关键词再试'
            : '把每天重复的事固化下来：例如每天早上 9 点汇总昨天的产出与未决问题'
        "
        :empty-action="rows.length ? '清除筛选' : '新建一个'"
        :on-empty-action="rows.length ? reset_filters : open_create"
      >
        <el-table :data="paged" row-key="id">
          <el-table-column label="名称" min-width="220">
            <template #default="{ row }">
              <span class="sc-name">{{ row.name }}</span>
              <span class="sc-prompt" :title="row.input_text">{{ row.input_text }}</span>
            </template>
          </el-table-column>

          <el-table-column label="执行 Agent" width="112">
            <template #default="{ row }">
              <span class="sc-agent" :title="agent_label(row.agent_id)">
                {{ agent_label(row.agent_id) }}
              </span>
            </template>
          </el-table-column>

          <el-table-column label="调度规则" width="128">
            <template #default="{ row }">
              <span class="sc-rule">{{ schedule_text(row as ScheduledTaskItem) }}</span>
            </template>
          </el-table-column>

          <el-table-column label="下次执行" width="190">
            <template #default="{ row }">
              <span class="sc-time num">{{ format_datetime(row.next_run_at, '—') }}</span>
              <!-- WB-4：最近一次派发失败在行内可见（徽标 + 错误摘要，完整原因在 title） -->
              <span
                v-if="row.last_status === 'failed'"
                class="sc-fail"
                :title="row.last_error ?? '最近一次派发失败'"
              >
                <i class="sc-fail__dot" aria-hidden="true" />
                <span class="sc-fail__label">上次失败</span>
                <span class="sc-fail__text">{{ row.last_error ?? '未知原因' }}</span>
              </span>
              <span v-else class="sc-sub num">
                {{ row.last_run_at ? `上次 ${format_relative_time(row.last_run_at)}` : '尚未运行' }}
              </span>
            </template>
          </el-table-column>

          <el-table-column label="启用态" width="92">
            <template #default="{ row }">
              <span class="sc-state" :class="{ 'is-on': row.enabled }">
                <i class="sc-state__dot" aria-hidden="true" />
                {{ row.enabled ? '已启用' : '已暂停' }}
              </span>
            </template>
          </el-table-column>

          <el-table-column label="运行次数" width="92" align="right">
            <template #default="{ row }">
              <span class="sc-count num">{{ row.run_count }}</span>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="244" align="right">
            <template #default="{ row }">
              <div class="sc-acts">
                <button type="button" class="act" @click="run_now(row as ScheduledTaskItem)">
                  立即运行
                </button>
                <button type="button" class="act" @click="open_edit(row as ScheduledTaskItem)">
                  编辑
                </button>
                <button type="button" class="act" @click="toggle(row as ScheduledTaskItem)">
                  {{ row.enabled ? '暂停' : '启用' }}
                </button>
                <button
                  type="button"
                  class="act act--danger"
                  @click="remove(row as ScheduledTaskItem)"
                >
                  删除
                </button>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </DataTable>
    </div>

    <div v-if="filtered.length > PAGE_SIZE" class="lp__pager">
      <el-pagination
        v-model:current-page="page"
        :page-size="PAGE_SIZE"
        :total="filtered.length"
        layout="total, prev, pager, next"
      />
    </div>

    <el-dialog
      v-model="dialog_open"
      :title="editing_id === null ? '新建定时任务' : '编辑定时任务'"
      width="560px"
    >
      <el-form label-position="top">
        <el-form-item label="名称">
          <el-input v-model="form.name" placeholder="例如：每日产出汇总" maxlength="100" />
        </el-form-item>

        <el-form-item label="执行 Agent">
          <el-select v-model="form.agent_id" style="width: 100%">
            <el-option
              v-for="agent in agent_store.agents"
              :key="agent.id"
              :label="agent.name"
              :value="agent.id"
            />
          </el-select>
        </el-form-item>

        <el-form-item label="提示词">
          <el-input
            v-model="form.input_text"
            type="textarea"
            :rows="3"
            placeholder="例如：汇总 demo-workspace 里昨天新增的产出，写成 summary.md"
          />
        </el-form-item>

        <el-form-item label="工作区（绝对路径）">
          <el-input v-model="form.workspace_path" placeholder="C:\Users\demo\workspace" />
        </el-form-item>

        <el-form-item label="频率">
          <div class="sc-freq">
            <el-select v-model="form.schedule_kind" style="width: 130px">
              <el-option label="每天" value="daily" />
              <el-option label="每周" value="weekly" />
              <el-option label="按间隔" value="interval" />
            </el-select>

            <el-select
              v-if="form.schedule_kind === 'weekly'"
              v-model="form.weekday"
              style="width: 100px"
            >
              <el-option v-for="w in WEEKDAYS" :key="w.value" :label="w.label" :value="w.value" />
            </el-select>

            <template v-if="form.schedule_kind !== 'interval'">
              <el-select v-model="form.hour" style="width: 86px">
                <el-option v-for="h in HOURS" :key="h" :label="h" :value="h" />
              </el-select>
              <span class="sc-freq__sep num">:</span>
              <el-select v-model="form.minute" style="width: 86px">
                <el-option v-for="m in MINUTES" :key="m" :label="m" :value="m" />
              </el-select>
            </template>

            <template v-else>
              <span class="sc-freq__sep">每</span>
              <el-input-number
                v-model="form.interval_minutes"
                :min="5"
                :step="5"
                controls-position="right"
                style="width: 120px"
              />
              <span class="sc-freq__sep">分钟</span>
            </template>
          </div>
        </el-form-item>

        <el-form-item label="单次 token 预算（留空 = 用个人中心默认值）">
          <el-input v-model="form.token_budget" placeholder="例如 50000" />
        </el-form-item>

        <el-form-item label="启用">
          <el-switch v-model="form.enabled" />
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialog_open = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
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

.lp__pager {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  width: 100%;
  max-width: 1080px;
  min-height: 56px;
  margin: 0 auto;
  padding: 0 24px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.lp__pager :deep(.el-pagination .el-pager li),
.lp__pager :deep(.el-pagination .btn-prev),
.lp__pager :deep(.el-pagination .btn-next) {
  min-width: 32px;
  height: 32px;
  border-radius: var(--radius-md, 8px);
}

.lp__pager :deep(.el-pagination .el-pager li.is-active) {
  background: var(--accent, #ececec);
  border-color: transparent;
  color: var(--accent-contrast, #0d0d0d);
}

/* ---------- 标题区主操作 / 筛选条 ---------- */
.pg-btn {
  height: 36px;
  padding: 0 14px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

.lp__seg :deep(.el-radio-button__inner) {
  height: 36px;
  padding: 0 12px;
  font-size: 13px;
}

.lp__select {
  width: 180px;
}

.lp__search {
  width: 240px;
}

.lp__count {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

/* ---------- 表格单元 ---------- */
.sc-name {
  display: block;
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.sc-prompt {
  display: block;
  margin-top: 2px;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.sc-agent {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}

.sc-rule {
  display: inline-flex;
  align-items: center;
  height: 24px;
  padding: 0 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-sm, 6px);
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
  white-space: nowrap;
}

.sc-time {
  display: block;
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}

.sc-sub {
  display: block;
  margin-top: 2px;
  font-size: 13px;
  color: var(--text-4, #7a7a7a);
}

/* WB-4：最近一次派发失败（行内徽标 + 错误摘要，单行省略） */
.sc-fail {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 2px;
  min-width: 0;
  font-size: 12px;
  color: var(--st-error);
}

.sc-fail__dot {
  flex: none;
  width: 6px;
  height: 6px;
  border-radius: var(--radius-pill, 999px);
  background: var(--st-error);
}

.sc-fail__label {
  flex: none;
  white-space: nowrap;
}

.sc-fail__text {
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  color: var(--text-3, #9b9b9b);
}

.sc-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
}

.sc-state__dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-pill, 999px);
  background: var(--st-idle);
}

.sc-state.is-on {
  color: var(--st-running);
}

.sc-state.is-on .sc-state__dot {
  background: var(--st-running);
}

.sc-count {
  font-size: 14px;
  color: var(--text, #ececec);
}

.sc-acts {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
}

.act {
  flex: none;
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid transparent;
  background: transparent;
  font-size: 13px;
  white-space: nowrap;
  color: var(--text-3, #9b9b9b);
  transition:
    background var(--dur-fast, 110ms) var(--ease-out, ease),
    color var(--dur-fast, 110ms) var(--ease-out, ease),
    border-color var(--dur-fast, 110ms) var(--ease-out, ease);
}

.act:hover {
  background: var(--surface-3, #303030);
  border-color: var(--border, rgba(255, 255, 255, 0.1));
  color: var(--text, #ececec);
}

.act--danger:hover {
  background: var(--st-error-tint);
  border-color: color-mix(in srgb, var(--st-error) 40%, transparent);
  color: var(--st-error);
}

/* ---------- 弹窗内的频率行 ---------- */
.sc-freq {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.sc-freq__sep {
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

@media (prefers-reduced-motion: reduce) {
  .act {
    transition: none;
  }
}
</style>