<script setup lang="ts">
/**
 * 本文件用途：技能中心（工作流技能：触发条件/步骤/约束 + 「用这个技能建任务」）。
 * 依据契约：scaffold_spec.md 第 9 节 Skills + contracts/openapi/java-api.yaml 第六节 skill（只读）
 * 形态：列表型（52 标题区 + 48 筛选条 + max 1080 内容区 + 56 分页）
 *
 * 字段现实：SkillListItem 只有 id / skill_code / name / description / phase / is_active。
 *   契约里没有「风险等级」，所以
 *   唯一可见的安全信号就是 is_active（是否已启用、能被任务调用），本页把它做成表格里的显式列。
 *
 * 真实性约束：Skill 目录只读，不提供任何写操作；阶段禁用如实标注。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { getSkill, type SkillDetail, type SkillListItem } from '@/api/agent'
import {
  approveSkillDraft,
  listSkillDrafts,
  rejectSkillDraft,
  type SkillDraftItem
} from '@/api/skillDrafts'
import { useAgentStore } from '@/stores/agent'
import { useUiStore } from '@/stores/ui'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'
import DataTable from '@/components/pages/DataTable.vue'

const router = useRouter()
const agent_store = useAgentStore()
const ui = useUiStore()

const loading = ref(false)
const selected = ref<SkillDetail | null>(null)
const detail_loading = ref(false)
const drawer_open = ref(false)

/** 阶段筛选（'' = 全部） */
const phase_filter = ref('')
/** 本地关键词（技能代码 / 名称 / 说明） */
const keyword = ref('')
/** 本地分页（/api/v1/skills 返回数组，不分页；这里只切真实数组，不造数据） */
const page = ref(1)
const PAGE_SIZE = 20

const skills = computed(() => agent_store.skills)

/** 阶段集合（从真实数据派生，不写死 P0/P1） */
const phases = computed(() => {
  const set = new Set(skills.value.map((s) => s.phase).filter(Boolean))
  return [...set].sort()
})

const phase_counts = computed<Record<string, number>>(() => {
  const map: Record<string, number> = {}
  for (const s of skills.value) map[s.phase] = (map[s.phase] ?? 0) + 1
  return map
})

const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return skills.value.filter((s) => {
    if (phase_filter.value && s.phase !== phase_filter.value) return false
    if (!kw) return true
    return [s.skill_code, s.name, s.description].some((t) =>
      String(t ?? '').toLowerCase().includes(kw)
    )
  })
})

const paged = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE
  return filtered.value.slice(start, start + PAGE_SIZE)
})

const active_count = computed(() => skills.value.filter((s) => s.is_active).length)

/* ----------------------- LA-3 / LA-12：待审核技能草案 ----------------------- */
const drafts = ref<SkillDraftItem[]>([])
const drafts_loading = ref(false)
const drafts_error = ref('')
const draft_action_id = ref<number | null>(null)

async function load_drafts(): Promise<void> {
  drafts_loading.value = true
  drafts_error.value = ''
  try {
    drafts.value = await listSkillDrafts('pending')
  } catch (error) {
    drafts_error.value = error instanceof Error ? error.message : '读取待审核技能草案失败'
    drafts.value = []
  } finally {
    drafts_loading.value = false
  }
}

async function handle_draft(draft: SkillDraftItem, decision: 'approve' | 'reject'): Promise<void> {
  if (draft_action_id.value != null) return
  if (decision === 'reject') {
    try {
      await ElMessageBox.confirm(`拒绝草案「${draft.name}」？不会生成新技能。`, '审核确认', {
        type: 'warning',
        confirmButtonText: '拒绝',
        cancelButtonText: '取消'
      })
    } catch {
      return
    }
  }
  draft_action_id.value = draft.id
  try {
    if (decision === 'approve') {
      await approveSkillDraft(draft.id)
      ElMessage.success(`已采纳「${draft.name}」，技能已启用并绑定到该 Agent`)
      await agent_store.fetchSkills()
    } else {
      await rejectSkillDraft(draft.id)
      ElMessage.success(`已拒绝「${draft.name}」，未生成技能`)
    }
    await load_drafts()
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '审核操作失败')
  } finally {
    draft_action_id.value = null
  }
}

watch([phase_filter, keyword], () => {
  page.value = 1
})

onMounted(async () => {
  loading.value = true
  void load_drafts()
  try {
    await agent_store.fetchSkills()
  } catch {
    // request 层已弹出可见错误提示，此处保持页面可重试
  } finally {
    loading.value = false
  }
})

function reset_filters(): void {
  phase_filter.value = ''
  keyword.value = ''
  page.value = 1
}

async function open_detail(skill: SkillListItem): Promise<void> {
  drawer_open.value = true
  detail_loading.value = true
  try {
    selected.value = await getSkill(skill.id)
  } catch {
    // 详情失败时仍展示列表项信息，不把抽屉关掉
    selected.value = { ...skill, workflow: null, constraints: null, required_tools: [] }
  } finally {
    detail_loading.value = false
  }
}

function close_drawer(): void {
  drawer_open.value = false
  selected.value = null
}

const required_tools = computed(() => selected.value?.required_tools ?? [])

/** 用这个技能建任务：把技能写进输入条预填，再跳到工作台 */
function use_in_task(): void {
  const skill = selected.value
  if (!skill) return
  ui.composer_prefill = `请使用「${skill.name}」工作流技能：`
  ui.openNewTask()
  drawer_open.value = false
  void router.push('/dashboard')
}

/** 阶段语义：P0/P1 已开放，其余标注未开放（不改后端，只做展示提示） */
function phase_tone(phase: string): string {
  return phase === 'P0' || phase === 'P1' ? 'is-open' : 'is-later'
}

function phase_hint(phase: string): string {
  return phase_tone(phase) === 'is-open' ? '当前阶段已开放' : '当前阶段未开放，调用会被拒绝'
}
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader
      title="技能"
      :desc="`共 ${skills.length} 个 · 启用 ${active_count} 个 · 内置目录只读，调用阶段受 phase 限制`"
    />

    <FilterBar>
      <el-radio-group v-model="phase_filter" class="lp__seg">
        <el-radio-button label="">全部 {{ skills.length }}</el-radio-button>
        <el-radio-button v-for="p in phases" :key="p" :label="p">
          {{ p }} {{ phase_counts[p] ?? 0 }}
        </el-radio-button>
      </el-radio-group>

      <el-input
        v-model="keyword"
        class="lp__search"
        placeholder="搜索技能代码 / 名称 / 说明"
        clearable
      />
      <el-button @click="reset_filters">重置</el-button>

      <template #end>
        <span class="lp__count num">{{ filtered.length }} 项</span>
      </template>
    </FilterBar>

    <!-- LA-3 / LA-12：待审核技能草案区（仅人工批准后才生成 skills + agent_skills） -->
    <section class="sd" aria-label="待审核技能草案">
      <header class="sd__head">
        <div>
          <h3 class="sd__title">待审核技能草案</h3>
          <p class="sd__sub">
            任务复盘沉淀的程序性经验，人工审核通过后才会启用；拒绝不会影响已有技能。
          </p>
        </div>
        <span class="sd__count num">{{ drafts.length }} 项待审</span>
      </header>

      <div v-if="drafts_loading" class="sd__state">正在读取待审核草案…</div>
      <div v-else-if="drafts_error" class="sd__state sd__state--error">
        <span>{{ drafts_error }}</span>
        <button type="button" class="act" @click="load_drafts">重试</button>
      </div>
      <div v-else-if="!drafts.length" class="sd__state">暂无待审核技能草案</div>
      <ul v-else class="sd__list">
        <li v-for="draft in drafts" :key="draft.id" class="sd__item">
          <div class="sd__item-head">
            <b class="sd__name">{{ draft.name }}</b>
            <span class="sd__agent num">Agent #{{ draft.agent_id }}</span>
          </div>
          <p class="sd__desc">{{ draft.description }}</p>
          <div class="sd__meta">
            <span>触发：{{ draft.trigger_text || '—' }}</span>
            <span>
              依赖工具：{{
                draft.required_tools?.length ? draft.required_tools.join('、') : '无'
              }}
            </span>
            <span>来源任务：{{ draft.evidence_task_ids?.join('、') || '—' }}</span>
          </div>
          <details class="sd__details">
            <summary>查看执行步骤与硬约束</summary>
            <pre class="sd__pre">{{ draft.workflow }}</pre>
            <pre v-if="draft.constraints" class="sd__pre">{{ draft.constraints }}</pre>
          </details>
          <div class="sd__acts">
            <el-button
              size="small"
              type="primary"
              :loading="draft_action_id === draft.id"
              :disabled="draft_action_id != null && draft_action_id !== draft.id"
              @click="handle_draft(draft, 'approve')"
            >
              批准并启用
            </el-button>
            <el-button
              size="small"
              :loading="draft_action_id === draft.id"
              :disabled="draft_action_id != null && draft_action_id !== draft.id"
              @click="handle_draft(draft, 'reject')"
            >
              拒绝
            </el-button>
          </div>
        </li>
      </ul>
    </section>

    <div class="lp__content">
      <DataTable
        :loading="loading"
        :empty="!loading && !filtered.length"
        :empty-title="skills.length ? '没有匹配的技能' : '没有读到 Skill 目录'"
        :empty-desc="
          skills.length ? '换个阶段或关键词再试' : '请确认后端 :8082 已启动且已登录'
        "
        empty-action="清除筛选"
        :on-empty-action="reset_filters"
      >
        <el-table :data="paged" row-key="id">
          <el-table-column label="技能代码" width="180">
            <template #default="{ row }">
              <span class="sk-code">{{ row.skill_code }}</span>
            </template>
          </el-table-column>

          <el-table-column label="名称" width="180">
            <template #default="{ row }">
              <span class="sk-name">{{ row.name }}</span>
            </template>
          </el-table-column>

          <el-table-column label="说明" min-width="320">
            <template #default="{ row }">
              <span class="sk-desc" :title="row.description">{{ row.description || '—' }}</span>
            </template>
          </el-table-column>

          <el-table-column label="阶段" width="92">
            <template #default="{ row }">
              <span class="sk-phase" :class="phase_tone(row.phase)" :title="phase_hint(row.phase)">
                {{ row.phase }}
              </span>
            </template>
          </el-table-column>

          <el-table-column label="启用态" width="110">
            <template #default="{ row }">
              <span
                class="sk-state"
                :class="{ 'is-on': row.is_active }"
                :title="row.is_active ? '已启用，可被任务调用' : '未启用，任务无法调用'"
              >
                <i class="sk-state__dot" aria-hidden="true" />
                {{ row.is_active ? '已启用' : '未启用' }}
              </span>
            </template>
          </el-table-column>

          <el-table-column label="操作" width="92" align="right">
            <template #default="{ row }">
              <button type="button" class="act" @click="open_detail(row as SkillListItem)">
                看说明
              </button>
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

    <!-- 详情抽屉：只读 + 一键带进任务 -->
    <Teleport to="body">
      <Transition name="drawer">
        <aside v-if="drawer_open && selected" class="sdrawer">
          <header class="sdrawer__bar">
            <span class="sdrawer__label">技能详情</span>
            <button type="button" class="sdrawer__close" aria-label="关闭" @click="close_drawer">
              ×
            </button>
          </header>

          <div v-loading="detail_loading" class="sdrawer__scroll">
            <div class="sdrawer__head">
              <span class="sdrawer__code">{{ selected.skill_code }}</span>
              <h3 class="sdrawer__name">{{ selected.name }}</h3>
              <p class="sdrawer__desc">{{ selected.description || '—' }}</p>
            </div>

            <div class="sdrawer__fields">
              <div>
                <span>阶段</span><b class="num">{{ selected.phase }}</b>
              </div>
              <div>
                <span>启用态</span>
                <b class="num">{{ selected.is_active ? '已启用' : '未启用' }}</b>
              </div>
              <div>
                <span>依赖工具</span><b class="num">{{ required_tools.length }}</b>
              </div>
            </div>

            <div class="sdrawer__section">
              <div class="sdrawer__section-head">
                <span>触发条件</span>
              </div>
              <p class="sdrawer__desc">{{ selected.trigger_text || '—' }}</p>
            </div>
            <div class="sdrawer__section">
              <div class="sdrawer__section-head">
                <span>执行步骤</span>
              </div>
              <pre class="sdrawer__wf">{{ selected.workflow || '—' }}</pre>
            </div>
            <div class="sdrawer__section">
              <div class="sdrawer__section-head">
                <span>硬约束</span>
              </div>
              <pre class="sdrawer__wf">{{ selected.constraints || '—' }}</pre>
            </div>
            <div class="sdrawer__section">
              <div class="sdrawer__section-head">
                <span>依赖工具</span>
                <span class="num">{{ required_tools.length }} 项</span>
              </div>
              <div v-if="required_tools.length" class="params__row">
                <span class="params__name">{{ required_tools.join('、') }}</span>
              </div>
              <div v-else class="params__empty">无必需工具</div>
            </div>

            <p class="sdrawer__note">
              工作流技能只提供方法论，不直接执行；实际动作仍由原子工具完成，并受权限模式与工具门禁约束。
            </p>
          </div>

          <footer class="sdrawer__foot">
            <button type="button" class="btn btn-primary sdrawer__use" @click="use_in_task">
              用这个技能建任务
            </button>
          </footer>
        </aside>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
/* ---------- LA-3 待审核技能草案区 ---------- */
.sd {
  width: 100%;
  max-width: 1080px;
  margin: 0 auto;
  padding: 0 24px 20px;
}
.sd__head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.sd__title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--text, #ececec);
}
.sd__sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.sd__count {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
  white-space: nowrap;
}
.sd__state {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 14px 16px;
  border: 1px dashed var(--border, rgba(255, 255, 255, 0.14));
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}
.sd__state--error {
  color: var(--danger, #e06c75);
  border-color: currentColor;
}
.sd__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.sd__item {
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  border-radius: var(--radius-md, 10px);
  padding: 14px 16px;
  background: var(--bg-2, rgba(255, 255, 255, 0.02));
}
.sd__item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.sd__name {
  font-size: 14px;
  color: var(--text, #ececec);
}
.sd__agent {
  font-family: var(--font-mono);
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.sd__desc {
  margin: 6px 0;
  font-size: 13px;
  line-height: 1.55;
  color: var(--text-2, #b4b4b4);
}
.sd__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 16px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}
.sd__details {
  margin-top: 8px;
  font-size: 12px;
  color: var(--text-2, #b4b4b4);
}
.sd__details summary {
  cursor: pointer;
  color: var(--text-2, #b4b4b4);
}
.sd__pre {
  margin: 6px 0 0;
  padding: 8px 10px;
  border-radius: var(--radius-sm, 6px);
  background: var(--bg-1, rgba(0, 0, 0, 0.2));
  white-space: pre-wrap;
  word-break: break-word;
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.5;
}
.sd__acts {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 10px;
}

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

/* ---------- 筛选条 ---------- */
.lp__seg :deep(.el-radio-button__inner) {
  height: 36px;
  padding: 0 12px;
  font-size: 13px;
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
.sk-code {
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--text-2, #b4b4b4);
}

.sk-name {
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.sk-desc {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: 13px;
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
}

.sk-phase {
  display: inline-flex;
  align-items: center;
  height: 22px;
  padding: 0 6px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-sm, 6px);
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.sk-phase.is-open {
  border-color: color-mix(in srgb, var(--st-done) 44%, transparent);
  color: var(--st-done);
}

.sk-phase.is-later {
  border-style: dashed;
  color: var(--text-4, #7a7a7a);
}

/* is_active：契约里唯一的安全信号，做成表格里显式可见的一列 */
.sk-state {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.sk-state__dot {
  width: 7px;
  height: 7px;
  border-radius: var(--radius-pill, 999px);
  background: var(--text-4, #7a7a7a);
}

.sk-state.is-on {
  color: var(--st-running);
}

.sk-state.is-on .sk-state__dot {
  background: var(--st-running);
}

.act {
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm, 6px);
  border: 1px solid transparent;
  background: transparent;
  font-size: 13px;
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

/* ---------- 详情抽屉 ---------- */
.sdrawer {
  position: fixed;
  top: var(--topbar-h, 52px);
  right: 0;
  bottom: 0;
  z-index: 700;
  width: 400px;
  display: flex;
  flex-direction: column;
  background: var(--surface, #262626);
  border-left: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.sdrawer__bar {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 16px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.sdrawer__label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-3, #9b9b9b);
}

.sdrawer__close {
  width: 28px;
  height: 28px;
  display: grid;
  place-items: center;
  border-radius: var(--radius-md, 8px);
  font-size: 16px;
  line-height: 1;
  color: var(--text-3, #9b9b9b);
}

.sdrawer__close:hover {
  background: var(--surface-hover, #2f2f2f);
  color: var(--text, #ececec);
}

.sdrawer__scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px;
}

.sdrawer__head {
  padding-bottom: 12px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.sdrawer__code {
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.sdrawer__name {
  margin: 6px 0 0;
  font-size: 20px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.sdrawer__desc {
  margin: 8px 0 0;
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}

.sdrawer__fields {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 1px;
  margin: 12px 0;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  overflow: hidden;
  background: var(--border, rgba(255, 255, 255, 0.1));
}

.sdrawer__fields div {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  background: var(--surface, #262626);
}

.sdrawer__fields span {
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.sdrawer__fields b {
  font-size: 14px;
  font-weight: 500;
  color: var(--text, #ececec);
}

.sdrawer__section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-3, #9b9b9b);
}

.sdrawer__section-head span:last-child {
  font-family: var(--font-mono);
  color: var(--text-4, #7a7a7a);
}

.params__row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.params__name {
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--text, #ececec);
}

.params__type {
  font-family: var(--font-mono);
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.params__empty {
  padding: 12px 0;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 13px;
  color: var(--text-4, #7a7a7a);
}

.sdrawer__wf {
  margin: 0;
  padding: 10px 12px;
  max-height: 240px;
  overflow: auto;
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-2, #2b2b2b);
  font-family: var(--font-ui);
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  color: var(--text-2, #b4b4b4);
}

.sdrawer__note {
  margin: 16px 0 0;
  padding: 8px 12px;
  border-left: 2px solid var(--st-waiting);
  border-radius: 0 var(--radius-sm, 6px) var(--radius-sm, 6px) 0;
  background: var(--st-waiting-tint);
  font-size: 13px;
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
}

.sdrawer__foot {
  flex: none;
  padding: 12px 16px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.sdrawer__use {
  width: 100%;
  height: 36px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

.drawer-enter-active,
.drawer-leave-active {
  transition:
    transform 200ms var(--ease-out, ease),
    opacity 200ms var(--ease-out, ease);
}

.drawer-enter-from,
.drawer-leave-to {
  transform: translateX(24px);
  opacity: 0;
}

@media (prefers-reduced-motion: reduce) {
  .act,
  .drawer-enter-active,
  .drawer-leave-active {
    transition: none;
  }
}
</style>