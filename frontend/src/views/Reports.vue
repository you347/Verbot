<script setup lang="ts">
/**
 * 本文件用途：工作简报（结构化工作报告）列表与详情。
 * 依据契约：contracts/openapi/java-api.yaml（report 段）
 * 形态：列表型（卡片墙）—— 日期 + 摘要首行 + 任务编号 + 交付/证据计数
 * 数据真实性：报告由 Python 在任务终态时按真实工具轨迹生成，前端只读，不做推断。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { listReports, type WorkReportItem } from '@/api/report'
import { useAgentStore } from '@/stores/agent'
import { format_datetime } from '@/utils/format'
import FileName from '@/components/FileName.vue'
import StatusBadge from '@/components/StatusBadge.vue'
import Skeleton from '@/components/Skeleton.vue'
import EmptyState from '@/components/EmptyState.vue'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'

const router = useRouter()
const agent_store = useAgentStore()

const reports = ref<WorkReportItem[]>([])
const loading = ref(false)
const pagination = reactive({ page: 1, size: 20, total: 0 })
const filters = reactive({
  agent_id: null as number | null,
  status: ''
})

const drawer_open = ref(false)
const current = ref<WorkReportItem | null>(null)

const STATUS_OPTIONS = [
  { label: '完成', value: 'done' },
  { label: '部分完成', value: 'partial' },
  { label: '失败', value: 'failed' }
]

onMounted(async () => {
  window.addEventListener('keydown', on_keydown)
  await Promise.all([agent_store.fetchAgents().catch(() => undefined), load_reports()])
})

onBeforeUnmount(() => window.removeEventListener('keydown', on_keydown))

async function load_reports(): Promise<void> {
  loading.value = true
  try {
    const result = await listReports({
      page: pagination.page,
      size: pagination.size,
      agent_id: filters.agent_id ?? undefined,
      status: filters.status || undefined
    })
    reports.value = result.records
    pagination.total = result.total
  } catch {
    // 统一错误提示（request.ts 已弹出可见提示）
  } finally {
    loading.value = false
  }
}

function reset_filters(): void {
  filters.agent_id = null
  filters.status = ''
  pagination.page = 1
  void load_reports()
}

function go_dashboard(): void {
  void router.push('/dashboard')
}

function agent_label(agent_id: number | null): string {
  if (agent_id === null) return '—'
  return agent_store.agents.find((a) => a.id === agent_id)?.name ?? `Agent #${agent_id}`
}

function deliverable_count(row: WorkReportItem): number {
  return row.deliverables?.length ?? 0
}

function evidence_count(row: WorkReportItem): number {
  return row.evidence?.length ?? 0
}

function open_detail(row: WorkReportItem): void {
  current.value = row
  drawer_open.value = true
}

function close_detail(): void {
  drawer_open.value = false
  current.value = null
}

function on_keydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && drawer_open.value) {
    close_detail()
  }
}

function go_task(task_id: number | null): void {
  if (task_id === null) return
  close_detail()
  void router.push(`/tasks/${task_id}`)
}

/** 字节数 → 可读大小（与产出页同一口径） */
function size_label(bytes: number | null | undefined): string {
  if (!bytes || bytes < 0) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}

const has_reports = computed(() => reports.value.length > 0)
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader
      title="工作简报"
      :desc="`共 ${pagination.total} 份 · 由任务终态时的真实工具轨迹生成`"
    />

    <FilterBar>
      <el-select
        v-model="filters.agent_id"
        class="lp__select"
        placeholder="来源 Agent"
        clearable
        @change="pagination.page = 1; load_reports()"
      >
        <el-option
          v-for="agent in agent_store.agents"
          :key="agent.id"
          :label="agent.name"
          :value="agent.id"
        />
      </el-select>
      <el-select
        v-model="filters.status"
        class="lp__select lp__select--sm"
        placeholder="状态"
        clearable
        @change="pagination.page = 1; load_reports()"
      >
        <el-option v-for="s in STATUS_OPTIONS" :key="s.value" :label="s.label" :value="s.value" />
      </el-select>
      <el-button @click="reset_filters">重置</el-button>
      <template #end>
        <span class="lp__count num">{{ pagination.total }} 份</span>
      </template>
    </FilterBar>

    <div class="lp__content">
      <Skeleton v-if="loading" type="cards" :rows="6" />

      <EmptyState
        v-else-if="!has_reports"
        mark="▤"
        title="还没有工作简报"
        desc="简报在任务完成时自动生成。跑一个任务，这里会出现它的摘要、交付物与证据链。"
        action-label="去工作台"
        :on-action="go_dashboard"
      />

      <div v-else class="rp-grid">
        <article
          v-for="row in reports"
          :key="row.id"
          class="rp-card"
          tabindex="0"
          @click="open_detail(row)"
          @keydown.enter="open_detail(row)"
        >
          <header class="rp-card__head">
            <span class="rp-card__date num">{{ format_datetime(row.created_at) }}</span>
            <StatusBadge :status="row.status" />
          </header>

          <p class="rp-card__summary">{{ row.summary }}</p>

          <footer class="rp-card__foot">
            <span class="rp-card__agent" :title="agent_label(row.agent_id)">
              {{ agent_label(row.agent_id) }}
            </span>
            <span class="rp-card__sep">·</span>
            <span class="rp-card__task num">
              {{ row.task_id !== null ? `任务 #${row.task_id}` : '无关联任务' }}
            </span>
            <span class="rp-card__counts num">
              交付 {{ deliverable_count(row) }} · 证据 {{ evidence_count(row) }}
            </span>
          </footer>
        </article>
      </div>
    </div>

    <div v-if="pagination.total > pagination.size" class="lp__pager">
      <el-pagination
        v-model:current-page="pagination.page"
        v-model:page-size="pagination.size"
        :total="pagination.total"
        :page-sizes="[10, 20, 50]"
        layout="total, sizes, prev, pager, next"
        @current-change="load_reports"
        @size-change="load_reports"
      />
    </div>

    <Teleport to="body">
      <Transition name="rp-fade">
        <div v-if="drawer_open && current" class="rp-mask" @click.self="close_detail">
          <aside class="rp" role="dialog" aria-modal="true" aria-label="工作简报详情">
            <header class="rp__head">
              <div>
                <p class="rp__eyebrow mono">工作简报 · № {{ current.id }}</p>
                <h3 class="rp__title">任务 {{ current.task_id ?? '—' }}</h3>
              </div>
              <div class="rp__head-right">
                <StatusBadge :status="current.status" />
                <button type="button" class="rp__close" aria-label="关闭" @click="close_detail">
                  ×
                </button>
              </div>
            </header>

            <div class="rp__scroll">
              <section class="rp__sec">
                <h4 class="rp__sec-title">摘要</h4>
                <p class="rp__summary">{{ current.summary }}</p>
              </section>

              <section class="rp__sec">
                <h4 class="rp__sec-title">
                  交付物 <span class="rp__count num">{{ deliverable_count(current) }}</span>
                </h4>
                <div v-if="!deliverable_count(current)" class="rp__none">本次没有落盘文件</div>
                <ul v-else class="rp__list">
                  <li v-for="(d, i) in current.deliverables" :key="`d-${i}`" class="rp__item">
                    <FileName :name="d.name || d.path || '未命名文件'" />
                    <span class="rp__item-meta num">{{ size_label(d.size_bytes) }}</span>
                  </li>
                </ul>
              </section>

              <section class="rp__sec">
                <h4 class="rp__sec-title">
                  证据链 <span class="rp__count num">{{ evidence_count(current) }}</span>
                </h4>
                <p class="rp__hint">
                  每一条都是真实执行过的工具调用，可据此回到任务详情逐步核对。
                </p>
                <div v-if="!evidence_count(current)" class="rp__none">没有工具调用记录</div>
                <ol v-else class="rp__ev">
                  <li v-for="(e, i) in current.evidence" :key="`e-${i}`" class="rp__ev-item">
                    <div class="rp__ev-head">
                      <span class="rp__ev-no num">{{ String(i + 1).padStart(2, '0') }}</span>
                      <span class="rp__ev-tool mono">{{ e.tool || '—' }}</span>
                      <span class="rp__ev-flag" :class="e.ok ? 'is-ok' : 'is-fail'">
                        {{ e.ok ? '成功' : '失败' }}
                      </span>
                      <span class="rp__ev-dur num">{{ e.elapsed_ms ?? '—' }} ms</span>
                    </div>
                    <p v-if="e.result" class="rp__ev-result">{{ e.result }}</p>
                  </li>
                </ol>
              </section>

              <section
                v-if="current.open_issues?.length || current.follow_ups || current.blockers"
                class="rp__sec"
              >
                <h4 class="rp__sec-title">未决与后续</h4>
                <p v-if="current.blockers" class="rp__summary">阻塞：{{ current.blockers }}</p>
                <p v-if="current.follow_ups" class="rp__summary">后续：{{ current.follow_ups }}</p>
              </section>
            </div>

            <footer class="rp__foot">
              <span class="rp__time num">{{ format_datetime(current.created_at) }}</span>
              <button
                v-if="current.task_id !== null"
                type="button"
                class="rp__cta"
                @click="go_task(current.task_id)"
              >
                查看任务详情
              </button>
            </footer>
          </aside>
        </div>
      </Transition>
    </Teleport>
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

.lp__select {
  width: 180px;
}

.lp__select--sm {
  width: 130px;
}

.lp__count {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

/* ---------- 简报卡片 ---------- */
.rp-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: 16px;
}

.rp-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 16px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-lg, 12px);
  background: var(--surface, #262626);
  cursor: pointer;
  transition: background var(--dur-fast, 110ms) var(--ease-out, ease);
}

.rp-card:hover,
.rp-card:focus-visible {
  background: var(--surface-hover, #2f2f2f);
  outline: none;
}

.rp-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.rp-card__date {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  letter-spacing: 0.02em;
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.rp-card__summary {
  margin: 0;
  min-height: 40px;
  font-size: 14px;
  line-height: 1.5;
  color: var(--text, #ececec);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.rp-card__foot {
  display: flex;
  align-items: center;
  gap: 6px;
  padding-top: 10px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  min-width: 0;
}

.rp-card__agent {
  max-width: 42%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.rp-card__sep {
  color: var(--text-4, #7a7a7a);
}

.rp-card__task {
  font-family: var(--font-mono);
  color: var(--text-2, #b4b4b4);
  font-variant-numeric: tabular-nums;
}

.rp-card__counts {
  margin-left: auto;
  flex: none;
  font-family: var(--font-mono);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

/* ---------------- 详情面板 ---------------- */
.rp-mask {
  position: fixed;
  inset: 0;
  z-index: 60;
  display: flex;
  justify-content: flex-end;
  background: color-mix(in srgb, #000 34%, transparent);
  backdrop-filter: blur(2px);
}

.rp {
  width: min(560px, 92vw);
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--surface, #262626);
  border-left: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  box-shadow: var(--shadow-lg);
}

.rp__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 20px 12px;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.rp__eyebrow {
  margin: 0 0 2px;
  font-size: var(--fs-xs);
  letter-spacing: 0.06em;
  color: var(--text-3, #9b9b9b);
}

.rp__title {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  color: var(--text, #ececec);
}

.rp__head-right {
  display: flex;
  align-items: center;
  gap: 8px;
}

.rp__close {
  width: 32px;
  height: 32px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-md, 8px);
  font-size: 18px;
  line-height: 1;
  color: var(--text-3, #9b9b9b);
  background: transparent;
}

.rp__close:hover {
  color: var(--text, #ececec);
  background: var(--surface-2, #2b2b2b);
}

.rp__scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 16px 20px 24px;
}

.rp__sec + .rp__sec {
  margin-top: 20px;
  padding-top: 16px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.rp__sec-title {
  margin: 0 0 8px;
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 500;
  color: var(--text-3, #9b9b9b);
}

.rp__count {
  padding: 0 5px;
  border-radius: var(--radius-xs, 4px);
  background: var(--surface-3, #303030);
  color: var(--text-2, #b4b4b4);
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  font-variant-numeric: tabular-nums;
}

.rp__summary {
  margin: 0;
  font-size: 14px;
  line-height: 1.65;
  color: var(--text-2, #b4b4b4);
  white-space: pre-wrap;
}

.rp__hint {
  margin: 0 0 8px;
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
}

.rp__none {
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.rp__list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.rp__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 14px;
  color: var(--text, #ececec);
}

.rp__item:last-child {
  border-bottom: none;
}

.rp__item-meta {
  flex: none;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.rp__ev {
  margin: 0;
  padding: 0;
  list-style: none;
}

.rp__ev-item {
  padding: 8px 0;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.rp__ev-item:last-child {
  border-bottom: none;
}

.rp__ev-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.rp__ev-no {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-4, #7a7a7a);
  font-variant-numeric: tabular-nums;
}

.rp__ev-tool {
  font-size: var(--fs-xs);
  font-weight: 600;
  color: var(--text-2, #b4b4b4);
}

.rp__ev-flag {
  font-size: var(--fs-xs);
  padding: 0 5px;
  border-radius: var(--radius-xs, 4px);
  border: 1px solid currentColor;
}

.rp__ev-flag.is-ok {
  color: var(--st-running);
}

.rp__ev-flag.is-fail {
  color: var(--st-error);
}

.rp__ev-dur {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.rp__ev-result {
  margin: 4px 0 0 26px;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  line-height: 1.5;
  color: var(--text-3, #9b9b9b);
  overflow-wrap: anywhere;
}

.rp__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 20px;
  border-top: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  background: var(--surface-2, #2b2b2b);
}

.rp__time {
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  color: var(--text-3, #9b9b9b);
  font-variant-numeric: tabular-nums;
}

.rp__cta {
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
  font-weight: 500;
  color: var(--accent-contrast, #0d0d0d);
  background: var(--accent, #ececec);
}

.rp__cta:hover {
  background: var(--accent-hover, var(--accent, #ffffff));
}

.rp-fade-enter-active,
.rp-fade-leave-active {
  transition: opacity var(--dur-fast, 110ms) var(--ease-out, ease);
}

.rp-fade-enter-from,
.rp-fade-leave-to {
  opacity: 0;
}

@media (prefers-reduced-motion: reduce) {
  .rp-fade-enter-active,
  .rp-fade-leave-active,
  .rp-card {
    transition: none;
  }
}
</style>