<script setup lang="ts">
/** 工具中心：原子可执行能力目录（只读）。工具决定 Agent「能做什么」。 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { getTool, type ToolDetail, type ToolListItem } from '@/api/agent'
import { useAgentStore } from '@/stores/agent'
import { useUiStore } from '@/stores/ui'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'
import DataTable from '@/components/pages/DataTable.vue'

const router = useRouter()
const store = useAgentStore()
const ui = useUiStore()

const loading = ref(false)
const keyword = ref('')
const phase_filter = ref('')
const risk_filter = ref('')
const page = ref(1)
const PAGE_SIZE = 20
const drawer_open = ref(false)
const detail_loading = ref(false)
const selected = ref<ToolDetail | null>(null)

const tools = computed(() => store.tools)
const phases = computed(() => [...new Set(tools.value.map((t) => t.phase).filter(Boolean))].sort())
const risks = computed(() => [...new Set(tools.value.map((t) => t.risk_level).filter(Boolean))].sort())
const filtered = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  return tools.value.filter((t) => {
    if (phase_filter.value && t.phase !== phase_filter.value) return false
    if (risk_filter.value && t.risk_level !== risk_filter.value) return false
    if (!kw) return true
    return [t.tool_code, t.name, t.description].some((v) => String(v ?? '').toLowerCase().includes(kw))
  })
})
const paged = computed(() => filtered.value.slice((page.value - 1) * PAGE_SIZE, page.value * PAGE_SIZE))
const active_count = computed(() => tools.value.filter((t) => t.is_active).length)
const parameter_entries = computed(() => Object.entries(selected.value?.parameters ?? {}))

watch([phase_filter, risk_filter, keyword], () => { page.value = 1 })

onMounted(async () => {
  loading.value = true
  try { await store.fetchTools() } finally { loading.value = false }
})

function reset_filters(): void {
  phase_filter.value = ''
  risk_filter.value = ''
  keyword.value = ''
  page.value = 1
}

async function open_detail(tool: ToolListItem): Promise<void> {
  drawer_open.value = true
  detail_loading.value = true
  try {
    selected.value = await getTool(tool.id)
  } catch {
    selected.value = { ...tool, parameters: {} }
  } finally {
    detail_loading.value = false
  }
}

function risk_tone(risk: string): string {
  if (risk === 'high') return 'is-high'
  if (risk === 'low') return 'is-low'
  return 'is-medium'
}

function use_in_task(): void {
  if (!selected.value) return
  ui.composer_prefill = `请使用工具「${selected.value.tool_code}」完成任务：`
  ui.openNewTask()
  drawer_open.value = false
  void router.push('/dashboard')
}
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader
      title="工具"
      :desc="`共 ${tools.length} 个 · 启用 ${active_count} 个 · 原子能力，所有新 Agent 默认绑定全部启用工具`"
    />

    <FilterBar>
      <el-radio-group v-model="phase_filter" class="lp__seg">
        <el-radio-button label="">全部 {{ tools.length }}</el-radio-button>
        <el-radio-button v-for="p in phases" :key="p" :label="p">{{ p }}</el-radio-button>
      </el-radio-group>
      <el-select v-model="risk_filter" placeholder="风险" clearable style="width: 120px">
        <el-option v-for="r in risks" :key="r" :label="r" :value="r" />
      </el-select>
      <el-input v-model="keyword" placeholder="搜索工具代码 / 名称 / 说明" clearable style="width: 260px" />
      <el-button @click="reset_filters">重置</el-button>
      <template #end><span class="lp__count num">{{ filtered.length }} 项</span></template>
    </FilterBar>

    <div class="lp__content">
      <DataTable
        :loading="loading"
        :empty="!loading && !filtered.length"
        empty-title="没有匹配的工具"
        empty-desc="换个阶段、风险或关键词再试"
        empty-action="清除筛选"
        :on-empty-action="reset_filters"
      >
        <el-table :data="paged" row-key="id">
          <el-table-column label="工具代码" width="180">
            <template #default="{ row }"><span class="mono">{{ row.tool_code }}</span></template>
          </el-table-column>
          <el-table-column label="名称" width="160" prop="name" />
          <el-table-column label="说明" min-width="320">
            <template #default="{ row }"><span :title="row.description">{{ row.description || '—' }}</span></template>
          </el-table-column>
          <el-table-column label="风险" width="96">
            <template #default="{ row }">
              <span class="risk" :class="risk_tone(row.risk_level)">{{ row.risk_level || 'medium' }}</span>
            </template>
          </el-table-column>
          <el-table-column label="阶段" width="86" prop="phase" />
          <el-table-column label="启用态" width="100">
            <template #default="{ row }">{{ row.is_active ? '已启用' : '未启用' }}</template>
          </el-table-column>
          <el-table-column label="操作" width="88" align="right">
            <template #default="{ row }">
              <button type="button" class="act" @click="open_detail(row as ToolListItem)">看参数</button>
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

    <el-drawer v-model="drawer_open" title="工具详情" size="420px">
      <div v-loading="detail_loading" class="tool-detail">
        <template v-if="selected">
          <div class="tool-detail__code mono">{{ selected.tool_code }}</div>
          <h3>{{ selected.name }}</h3>
          <p class="tool-detail__desc">{{ selected.description || '—' }}</p>
          <div class="tool-detail__meta">
            <span class="risk" :class="risk_tone(selected.risk_level)">{{ selected.risk_level }}</span>
            <span>{{ selected.phase }}</span>
            <span>{{ selected.is_active ? '已启用' : '未启用' }}</span>
          </div>
          <h4>参数</h4>
          <div v-if="parameter_entries.length" class="tool-detail__params">
            <div v-for="[name, type] in parameter_entries" :key="name">
              <code>{{ name }}</code><span>{{ type }}</span>
            </div>
          </div>
          <p v-else class="tool-detail__empty">该工具无参数</p>
          <p class="tool-detail__note">工具只负责执行；是否允许执行仍由权限模式、审批与沙箱门禁决定。</p>
          <el-button type="primary" @click="use_in_task">用这个工具建任务</el-button>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.lp { padding: 0; gap: 0; }
.lp__content { flex: 1; width: 100%; max-width: 1080px; margin: 0 auto; padding: 24px; min-height: 200px; }
.lp__pager { display: flex; justify-content: flex-end; max-width: 1080px; margin: 0 auto; padding: 12px 24px; border-top: 1px solid var(--border); }
.mono { font-family: var(--font-mono); font-size: 13px; }
.risk { padding: 1px 8px; border-radius: 999px; font-size: 12px; }
.risk.is-low { color: var(--st-done); background: color-mix(in srgb, var(--st-done) 14%, transparent); }
.risk.is-medium { color: var(--st-waiting); background: color-mix(in srgb, var(--st-waiting) 14%, transparent); }
.risk.is-high { color: var(--st-error); background: color-mix(in srgb, var(--st-error) 14%, transparent); }
.tool-detail__code { font-size: 12px; color: var(--text-3); }
.tool-detail h3 { margin: 6px 0 8px; }
.tool-detail__desc { color: var(--text-2); line-height: 1.6; }
.tool-detail__meta { display: flex; gap: 10px; align-items: center; margin: 12px 0 18px; color: var(--text-3); font-size: 13px; }
.tool-detail__params { display: flex; flex-direction: column; gap: 6px; margin-bottom: 16px; }
.tool-detail__params > div { display: flex; justify-content: space-between; padding: 6px 10px; background: var(--surface-2); border-radius: 6px; }
.tool-detail__empty { color: var(--text-3); }
.tool-detail__note { margin: 18px 0; padding: 8px 10px; border-left: 2px solid var(--st-waiting); color: var(--text-2); font-size: 12px; line-height: 1.6; }
</style>