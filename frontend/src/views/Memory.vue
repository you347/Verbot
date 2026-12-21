<script setup lang="ts">
/**
 * 本文件用途：记忆管理（四象限：共享/私有 × 长期/短期）。
 * 依据契约：scaffold_spec.md 第 9 节 Memory + contracts/openapi/java-api.yaml 第十一节 memory
 * 形态：列表型（分段）（52 标题区 + 48 筛选条 + max 1080 内容区 + 56 分页）
 *
 * 字段现实与边界：
 *   - 共享长期 = /api/v1/memories/global（可增删改）；私有长期 = /api/v1/agents/{id}/memories（只读 + 软删）。
 *   - 共享短期（第 2 象限）= Redis Hash `session:global:{user_id}`，字段名即 entry_id，因此可读、可追加、可删单条、可清空。
 *   - 私有短期（第 3 象限）= Redis List `session:agent:{user_id}:{agent_id}:ws:*`，键含不可逆工作区摘要，
 *     **契约不给写接口、不给单条删除**，本页只做读取与清空，不自行补能力、不伪造条目。
 *   - `ttl_seconds` 沿用 Redis 语义：-2 键不存在 / -1 未设过期 / >0 剩余秒数，三者分开展示。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useAgentStore } from '@/stores/agent'
import { useMemoryStore } from '@/stores/memory'
import {
  clearAgentShortTerm,
  clearGlobalShortTerm,
  createGlobalMemory,
  createGlobalShortTerm,
  deleteAgentMemory,
  deleteGlobalMemory,
  deleteGlobalShortTerm,
  listAgentMemories,
  listAgentShortTerm,
  listGlobalShortTerm,
  semanticSearchMemories,
  updateGlobalMemory,
  type AgentPrivateMemoryItem,
  type AgentShortTermItem,
  type GlobalMemoryItem,
  type GlobalShortTermItem,
  type MemoryCategory,
  type MemorySemanticItem
} from '@/api/resource'
import { ApiError } from '@/api/request'
import { format_relative_time } from '@/utils/format'
import PageHeader from '@/components/pages/PageHeader.vue'
import FilterBar from '@/components/pages/FilterBar.vue'
import DataTable from '@/components/pages/DataTable.vue'
import HoldActionHost from '@/components/ui/HoldActionHost.vue'
import LearningInsightsPanel from '@/components/learning/LearningInsightsPanel.vue'

type Quadrant = 'shared_long' | 'private_long' | 'shared_short' | 'private_short'

const agent_store = useAgentStore()
/** R-09：共享长期记忆的 approved / pending 两份列表与审核动作统一由 store 持有 */
const memory_store = useMemoryStore()
const {
  approved: global_memories,
  pending: pending_memories,
  pending_count,
  approved_loading: loading,
  pending_loading,
  approved_error,
  pending_error,
  review_error
} = storeToRefs(memory_store)

const agent_memories = ref<AgentPrivateMemoryItem[]>([])
const agent_loading = ref(false)

/* ------------------------------ 短期两象限 ------------------------------ */
/** 共享短期条目（已按 at 倒序） */
const global_short = ref<GlobalShortTermItem[]>([])
const global_short_total = ref(0)
const global_short_ttl = ref(-2)
const global_short_loading = ref(false)
const global_short_loaded = ref(false)
const global_short_error = ref('')

/** 私有短期条目（已按 at 倒序） */
const agent_short = ref<AgentShortTermItem[]>([])
const agent_short_total = ref(0)
const agent_short_ttl = ref(-2)
const agent_short_loading = ref(false)
const agent_short_loaded = ref(false)
const agent_short_error = ref('')

/** 共享短期的追加输入（契约 1-500 字） */
const short_content = ref('')
const short_submitting = ref(false)
const SHORT_MAX = 500

/** 四象限分段（默认落在唯一可写的共享·长期） */
const quadrant = ref<Quadrant>('shared_long')

/** 私有长期记忆所属 Agent（默认选第一个，避免空白象限） */
const selected_agent_id = ref<number | null>(null)

/** 搜索关键词（跨两个长期象限过滤） */
const keyword = ref('')
/** 分类筛选（仅共享长期有意义） */
const category_filter = ref('')

/* ------------------------------ 语义检索（P3 / T38） ------------------------------ */
/** 已生效的语义查询；空串表示处于普通列表模式 */
const semantic_query = ref('')
/** 语义命中（已映射为与列表相同的行结构，复用表格与操作） */
const semantic_items = ref<(GlobalMemoryItem | AgentPrivateMemoryItem)[]>([])
const semantic_loading = ref(false)
const semantic_error = ref('')
const semantic_active = computed(() => semantic_query.value !== '')

/** 本地分页（每个象限一次取 100 条，只切真实数组，不造数据） */
const page = ref(1)
const PAGE_SIZE = 20

/** 快速添加表单（Ctrl/⌘+Enter 提交） */
const form = reactive({
  id: null as number | null,
  category: 'preference' as MemoryCategory,
  content: ''
})

/** 契约给定的记忆分类枚举 */
const CATEGORIES: { label: string; value: MemoryCategory; badge: string }[] = [
  { label: '偏好', value: 'preference', badge: 'PREF' },
  { label: '个人信息', value: 'personal_info', badge: 'INFO' },
  { label: '习惯', value: 'habit', badge: 'HABIT' },
  { label: '特殊记忆', value: 'special_memory', badge: 'SPEC' }
]

function category_badge(category: string | null | undefined): string {
  return CATEGORIES.find((c) => c.value === category)?.badge ?? 'MEM'
}

function category_label(category: string | null | undefined): string {
  return CATEGORIES.find((c) => c.value === category)?.label ?? '未分类'
}

/** LA-1 学习适应：效用分展示（缺省/未启用按冷启动 0.500，不伪造高/低分） */
function utility_text(value: number | null | undefined): string {
  const numeric = typeof value === 'number' && Number.isFinite(value) ? value : 0.5
  return numeric.toFixed(3)
}
function use_count_text(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) && value > 0
    ? String(Math.floor(value))
    : ''
}
function utility_tone(value: number | null | undefined): string {
  const numeric = typeof value === 'number' && Number.isFinite(value) ? value : 0.5
  if (numeric >= 0.55) return 'is-high'
  if (numeric <= 0.45) return 'is-low'
  return 'is-mid'
}
function confidence_label(value: string | null | undefined): string {
  if (value === 'high') return '可信高'
  if (value === 'low') return '可信低'
  return '可信中'
}

/** 当前是否落在短期象限（短期不参与关键词/分类过滤与本地分页） */
const is_short = computed(
  () => quadrant.value === 'shared_short' || quadrant.value === 'private_short'
)

const agent_options = computed(() =>
  agent_store.agents.map((agent) => ({ label: agent.name, value: agent.id }))
)

/** 关键词过滤（空关键词不过滤） */
const kw = computed(() => keyword.value.trim().toLowerCase())
function match(text: string): boolean {
  return !kw.value || text.toLowerCase().includes(kw.value)
}

const filtered_global = computed(() =>
  global_memories.value.filter(
    (m) =>
      match(m.content) &&
      (!category_filter.value || m.category === category_filter.value)
  )
)
const filtered_agent = computed(() => agent_memories.value.filter((m) => match(m.content)))

/** 当前象限的行（语义检索生效时用命中集，否则用普通列表） */
const rows = computed<(GlobalMemoryItem | AgentPrivateMemoryItem)[]>(() => {
  if (quadrant.value === 'shared_long') {
    return semantic_active.value ? semantic_items.value : filtered_global.value
  }
  if (quadrant.value === 'private_long') {
    return semantic_active.value ? semantic_items.value : filtered_agent.value
  }
  return []
})

const paged = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE
  return rows.value.slice(start, start + PAGE_SIZE)
})

const active_loading = computed(() => {
  if (quadrant.value === 'private_long') {
    return semantic_loading.value || agent_loading.value
  }
  return semantic_loading.value || loading.value
})

/** 空态文案随象限与筛选变化（仍然是 01 的 EmptyState，只是换词） */
const empty_title = computed(() => {
  if (semantic_active.value) return '没有语义命中'
  if (quadrant.value === 'shared_long') {
    return kw.value || category_filter.value ? '没有匹配的记忆' : '还没有共享记忆'
  }
  return kw.value ? '没有匹配的记忆' : '该 Agent 暂无私有记忆'
})

const empty_desc = computed(() => {
  if (semantic_active.value) return '换个更自然的说法，或点「返回列表」继续浏览'
  if (quadrant.value === 'shared_long') {
    return kw.value || category_filter.value ? '换个关键词或分类试试' : '用上方输入框记一条'
  }
  return kw.value ? '换个关键词试试' : '写入由 Python 运行时负责，前端只读与软删'
})

const selected_agent_name = computed(
  () => agent_options.value.find((a) => a.value === selected_agent_id.value)?.label ?? '未选择'
)

/** TTL 三态文案：-2 键不存在 / -1 未设过期 / >0 剩余秒数（Redis 语义，三者不能混着说） */
function ttl_text(ttl: number): string {
  if (ttl === -2) return '暂无数据（Redis 键不存在）'
  if (ttl === -1) return '未设置过期时间'
  if (ttl <= 0) return `TTL 异常（${ttl}）`
  const minutes = Math.floor(ttl / 60)
  const seconds = ttl % 60
  return minutes > 0 ? `${minutes} 分 ${seconds} 秒后过期` : `${seconds} 秒后过期`
}

const global_short_ttl_text = computed(() => ttl_text(global_short_ttl.value))
const agent_short_ttl_text = computed(() => ttl_text(agent_short_ttl.value))

/** 顶部计数：短期读服务端 total，长期读当前过滤后的行数 */
const count_text = computed(() => {
  if (quadrant.value === 'shared_short') return `${global_short_total.value} 条`
  if (quadrant.value === 'private_short') return `${agent_short_total.value} 条`
  return `${rows.value.length} 条`
})

/** 标题区计数：短期未加载过时显示 —，不把「还没请求」说成「0 条」 */
const header_desc = computed(() => {
  const short_part = (loaded: boolean, total: number): string =>
    loaded ? `${total} 条` : '—'
  return [
    `共享长期 ${global_memories.value.length} 条`,
    `待审核 ${pending_count.value} 条`,
    `私有长期 ${agent_memories.value.length} 条`,
    `共享短期 ${short_part(global_short_loaded.value, global_short_total.value)}`,
    `私有短期 ${short_part(agent_short_loaded.value, agent_short_total.value)}`
  ].join(' · ')
})

watch([keyword, category_filter], () => {
  page.value = 1
  clear_semantic()
})

/** 切到短期象限时才请求（首次进入懒加载，失败保留错误态而不是空态） */
watch(quadrant, (next) => {
  page.value = 1
  clear_semantic()
  if (next === 'shared_short') void load_global_short()
  if (next === 'private_short') void load_agent_short()
})

onMounted(async () => {
  // 首屏同时取 approved 与 pending（默认象限就是共享长期，审核区需立即可见）
  await Promise.all([agent_store.fetchAgents().catch(() => undefined), memory_store.load()])
  // 默认选第一个 Agent：私有象限不该一进来就是空的
  if (agent_options.value.length) {
    selected_agent_id.value = agent_options.value[0]?.value ?? null
    await load_agent_memories()
  }
})

/** 刷新普通共享列表（仅 approved；错误态由 store 记录，页面显式展示 + 重试） */
async function load_global_memories(): Promise<void> {
  await memory_store.load_approved()
}

/** 刷新待审核列表（审核区错误态独立于普通列表） */
async function load_pending_memories(): Promise<void> {
  await memory_store.load_pending()
}

/** 批准/拒绝（每行按钮独立 loading；成功刷新 pending + approved，失败展示可读原因） */
async function handle_review(
  item: GlobalMemoryItem,
  decision: 'approve' | 'reject'
): Promise<void> {
  if (memory_store.is_reviewing(item.id)) return
  if (decision === 'reject') {
    try {
      await ElMessageBox.confirm('拒绝后该条记忆不会出现在共享列表。确定拒绝？', '审核确认', {
        type: 'warning',
        confirmButtonText: '拒绝'
      })
    } catch {
      return
    }
  }
  const ok = await memory_store.review(item.id, decision)
  if (!ok) {
    // 失败原因已写入 review_error（审核区常驻错误条），不在这里重复弹成功
    return
  }
  ElMessage.success(
    decision === 'approve' ? '已批准，记忆已进入共享列表' : '已拒绝，记忆不会出现在共享列表'
  )
}

async function load_agent_memories(): Promise<void> {
  if (!selected_agent_id.value) {
    agent_memories.value = []
    return
  }
  agent_loading.value = true
  try {
    const result = await listAgentMemories(selected_agent_id.value, { page: 1, size: 100 })
    agent_memories.value = result.records
  } catch {
    agent_memories.value = []
  } finally {
    agent_loading.value = false
  }
}

/* ------------------------------ 短期两象限 ------------------------------ */
/** 接口错误 → 可读文案（错误要写进错误态，不能退化成空数组） */
function short_error_text(error: unknown, action: string): string {
  if (error instanceof ApiError) {
    if ((error.code === 40401 || error.code === 404) && action === '私有短期记忆') {
      return '私有短期记忆加载失败：Agent 不存在或不属于当前用户（404）。'
    }
    return `${action}加载失败（${error.code}）：${error.message || '未知原因'}`
  }
  return `${action}加载失败：${error instanceof Error ? error.message : '未知错误'}`
}

/** 按 at 倒序（服务端顺序不作为契约保证，这里显式排） */
function sort_desc<T extends { at: string }>(items: T[]): T[] {
  return [...items].sort((a, b) => String(b.at).localeCompare(String(a.at)))
}

async function load_global_short(): Promise<void> {
  global_short_loading.value = true
  global_short_error.value = ''
  try {
    const data = await listGlobalShortTerm(20)
    global_short.value = sort_desc(data?.items ?? [])
    global_short_total.value = data?.total ?? global_short.value.length
    global_short_ttl.value = data?.ttl_seconds ?? -2
    global_short_loaded.value = true
  } catch (error) {
    // 保留上一次的真实条目，同时把错误摆出来（模板里错误态优先于列表）
    global_short_error.value = short_error_text(error, '共享短期记忆')
  } finally {
    global_short_loading.value = false
  }
}

async function load_agent_short(): Promise<void> {
  if (!selected_agent_id.value) {
    agent_short.value = []
    agent_short_total.value = 0
    agent_short_ttl.value = -2
    return
  }
  agent_short_loading.value = true
  agent_short_error.value = ''
  try {
    const data = await listAgentShortTerm(selected_agent_id.value, 20)
    agent_short.value = sort_desc(data?.items ?? [])
    agent_short_total.value = data?.total ?? agent_short.value.length
    agent_short_ttl.value = data?.ttl_seconds ?? -2
    agent_short_loaded.value = true
  } catch (error) {
    agent_short_error.value = short_error_text(error, '私有短期记忆')
  } finally {
    agent_short_loading.value = false
  }
}

/** 私有象限切换 Agent：按当前象限决定重载哪一份 */
function on_agent_change(): void {
  if (quadrant.value === 'private_short') {
    void load_agent_short()
  } else {
    void load_agent_memories()
  }
}

/** 追加一条共享短期（契约 1-500 字，超限在前端先拦） */
async function handle_add_short(): Promise<void> {
  const content = short_content.value.trim()
  if (!content) {
    ElMessage.warning('请填写要追加的内容')
    return
  }
  if (content.length > SHORT_MAX) {
    ElMessage.warning(`单条最多 ${SHORT_MAX} 字`)
    return
  }
  short_submitting.value = true
  try {
    const data = await createGlobalShortTerm(content)
    short_content.value = ''
    ElMessage.success(`已追加，当前共 ${data?.total ?? 0} 条`)
    await load_global_short()
  } catch {
    // request 层已弹错误，这里不吞成成功
  } finally {
    short_submitting.value = false
  }
}

/** 删除共享短期的单条（Hash 字段名即 entry_id） */
async function handle_delete_short(entry: GlobalShortTermItem): Promise<void> {
  try {
    await ElMessageBox.confirm('确定删除该条共享短期记忆？', '删除确认', { type: 'warning' })
  } catch {
    return
  }
  try {
    const data = await deleteGlobalShortTerm(entry.entry_id)
    if (!data?.deleted) {
      ElMessage.warning('该条已不存在（可能已过期）')
    }
  } catch {
    return
  }
  await load_global_short()
}

/**
 * 清空共享短期（删整个 Redis Hash）。
 * @param confirmed 长按按钮已完成时传 true，跳过二次确认弹窗
 */
async function handle_clear_short(confirmed = false): Promise<void> {
  if (!confirmed) {
    try {
      await ElMessageBox.confirm(
        '清空共享短期记忆会删除 Redis 中的会话键，且无法恢复。确定继续？',
        '清空确认',
        { type: 'warning', confirmButtonText: '清空' }
      )
    } catch {
      return
    }
  }
  try {
    const data = await clearGlobalShortTerm()
    ElMessage.success(`已清空（删除 ${data?.deleted ?? 0} 条）`)
  } catch {
    return
  }
  await load_global_short()
}

/**
 * 清空私有短期（契约只有清空，没有单条删除）。
 * @param confirmed 长按按钮已完成时传 true，跳过二次确认弹窗
 */
async function handle_clear_agent_short(confirmed = false): Promise<void> {
  if (!selected_agent_id.value) {
    ElMessage.warning('请先选择 Agent')
    return
  }
  if (!confirmed) {
    try {
      await ElMessageBox.confirm(
        `清空「${selected_agent_name.value}」的私有短期记忆？该操作无法恢复。`,
        '清空确认',
        { type: 'warning', confirmButtonText: '清空' }
      )
    } catch {
      return
    }
  }
  try {
    const data = await clearAgentShortTerm(selected_agent_id.value)
    ElMessage.success(
      `已清空（${data?.deleted_keys ?? 0} 个键 / ${data?.deleted_items ?? 0} 条）`
    )
  } catch {
    return
  }
  await load_agent_short()
}

/* ------------------------------ 增删改 ------------------------------ */
async function handle_save_global(): Promise<void> {
  if (!form.content.trim()) {
    ElMessage.warning('请填写记忆内容')
    return
  }
  try {
    if (form.id === null) {
      await createGlobalMemory({ category: form.category, content: form.content.trim() })
      ElMessage.success('已添加')
    } else {
      await updateGlobalMemory(form.id, { content: form.content.trim() })
      ElMessage.success('已更新')
    }
    form.id = null
    form.content = ''
    await load_global_memories()
  } catch {
    // 统一错误提示
  }
}

function handle_edit_global(item: GlobalMemoryItem): void {
  form.id = item.id
  form.category = (item.category as MemoryCategory) ?? 'preference'
  form.content = item.content
}

function cancel_edit(): void {
  form.id = null
  form.content = ''
}

async function handle_delete_global(id: number): Promise<void> {
  try {
    await ElMessageBox.confirm('确定删除该条全局记忆？', '删除确认', { type: 'warning' })
  } catch {
    return
  }
  await deleteGlobalMemory(id).catch(() => undefined)
  await load_global_memories()
}

async function handle_delete_agent_memory(memory_id: number): Promise<void> {
  if (!selected_agent_id.value) return
  try {
    await ElMessageBox.confirm('确定软删除该条 Agent 私有记忆？', '删除确认', { type: 'warning' })
  } catch {
    return
  }
  await deleteAgentMemory(selected_agent_id.value, memory_id).catch(() => undefined)
  await load_agent_memories()
}

/** Ctrl/⌘ + Enter 提交（与工作台输入条同一套约定） */
function on_form_key(event: Event | KeyboardEvent): void {
  const e = event as KeyboardEvent
  // 选字期间的按键不算提交
  if (e.isComposing || e.keyCode === 229) return
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    event.preventDefault()
    void handle_save_global()
  }
}

/** Ctrl/⌘ + Enter 提交共享短期（与共享长期同一套约定） */
function on_short_key(event: Event | KeyboardEvent): void {
  const e = event as KeyboardEvent
  if (e.isComposing || e.keyCode === 229) return
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    event.preventDefault()
    void handle_add_short()
  }
}

/* ------------------------------ 语义检索 ------------------------------ */

function clear_semantic(): void {
  semantic_query.value = ''
  semantic_items.value = []
  semantic_error.value = ''
}

function semantic_error_text(error: unknown): string {
  if (error instanceof ApiError) {
    return `语义检索失败（${error.code}）：${error.message || '未知原因'}`
  }
  return `语义检索失败：${error instanceof Error ? error.message : '未知错误'}`
}

/** 把命中项映射成与列表相同的行结构，复用表格与编辑/删除操作 */
function map_semantic_item(
  item: MemorySemanticItem,
  scope: 'global' | 'agent'
): GlobalMemoryItem | AgentPrivateMemoryItem {
  if (scope === 'global') {
    return {
      id: item.id,
      category: item.category ?? '',
      content: item.content,
      source: item.source ?? 'manual',
      created_at: item.created_at
    }
  }
  return {
    id: item.id,
    agent_id: item.agent_id ?? selected_agent_id.value ?? 0,
    category: item.category,
    content: item.content,
    source: item.source,
    created_at: item.created_at
  }
}

/** 语义检索：失败只在页面内显式报错，绝不退化成关键词过滤冒充结果 */
async function run_semantic_search(): Promise<void> {
  const text = keyword.value.trim()
  if (!text || is_short.value) return
  const scope: 'global' | 'agent' = quadrant.value === 'shared_long' ? 'global' : 'agent'
  if (scope === 'agent' && !selected_agent_id.value) {
    semantic_error.value = '请先在筛选条选择 Agent，再做私有记忆语义检索。'
    return
  }

  semantic_loading.value = true
  semantic_error.value = ''
  try {
    const data = await semanticSearchMemories({
      query: text,
      scope,
      agent_id: scope === 'agent' ? selected_agent_id.value ?? undefined : undefined,
      top_k: 10
    })
    semantic_items.value = (data.items ?? []).map((item) => map_semantic_item(item, scope))
    semantic_query.value = text
    page.value = 1
  } catch (error) {
    semantic_query.value = ''
    semantic_items.value = []
    semantic_error.value = semantic_error_text(error)
  } finally {
    semantic_loading.value = false
  }
}

function reset_filters(): void {
  keyword.value = ''
  category_filter.value = ''
  page.value = 1
  clear_semantic()
}
</script>

<template>
  <div class="verbot-page lp">
    <PageHeader title="记忆" :desc="header_desc" />

    <FilterBar>
      <el-radio-group v-model="quadrant" class="lp__seg">
        <el-radio-button label="shared_long">共享 · 长期</el-radio-button>
        <el-radio-button label="private_long">私有 · 长期</el-radio-button>
        <el-radio-button label="shared_short">共享 · 短期</el-radio-button>
        <el-radio-button label="private_short">私有 · 短期</el-radio-button>
      </el-radio-group>

      <el-select
        v-if="quadrant === 'private_long' || quadrant === 'private_short'"
        v-model="selected_agent_id"
        class="lp__select"
        placeholder="选择 Agent"
        @change="on_agent_change"
      >
        <el-option
          v-for="agent in agent_options"
          :key="agent.value"
          :label="agent.label"
          :value="agent.value"
        />
      </el-select>

      <el-select
        v-if="quadrant === 'shared_long'"
        v-model="category_filter"
        class="lp__select lp__select--sm"
        placeholder="全部分类"
        clearable
      >
        <el-option v-for="c in CATEGORIES" :key="c.value" :label="c.label" :value="c.value" />
      </el-select>

      <el-input
        v-model="keyword"
        class="lp__search"
        placeholder="关键词过滤（点「语义检索」按语义召回）"
        clearable
        :disabled="is_short"
      />
      <el-button
        :disabled="is_short || !keyword.trim()"
        :loading="semantic_loading"
        @click="run_semantic_search"
      >
        语义检索
      </el-button>
      <el-button :disabled="is_short" @click="reset_filters">重置</el-button>

      <template #end>
        <span class="lp__count num">{{ count_text }}</span>
      </template>
    </FilterBar>

    <div class="lp__content">
      <!-- LA-15 学习适应指标看板（真实 metrics/trends 接口；不新增导航） -->
      <LearningInsightsPanel />

      <!-- 第 2 象限：共享短期（Redis Hash，可追加 / 删单条 / 清空） -->
      <template v-if="quadrant === 'shared_short'">
        <div class="mem__add">
          <el-input
            v-model="short_content"
            class="mem__add-input"
            type="textarea"
            :rows="2"
            :maxlength="SHORT_MAX"
            show-word-limit
            placeholder="追加一条共享短期记忆（1-500 字，会话维度，Ctrl/⌘+Enter 提交）…"
            @keydown="on_short_key"
          />
          <button
            type="button"
            class="btn btn-primary mem__add-btn"
            :disabled="short_submitting"
            @click="handle_add_short"
          >
            追加
          </button>
        </div>

        <div class="mem__hint">
          <span>
            共享短期 · <b>{{ global_short_ttl_text }}</b> · 共 {{ global_short_total }} 条
          </span>
          <HoldActionHost
            class="mem__clear"
            label="按住清空"
            holding-label="继续按住…"
            complete-label="已清空"
            :disabled="!global_short.length"
            @complete="handle_clear_short(true)"
          />
        </div>

        <div v-if="global_short_error" class="mem__error">
          <span>{{ global_short_error }}</span>
          <button type="button" class="act" @click="load_global_short">重试</button>
        </div>

        <DataTable
          v-else
          :loading="global_short_loading"
          :empty="!global_short_loading && !global_short.length"
          empty-title="还没有共享短期记忆"
          empty-desc="在上方输入框追加一条；任务收尾时 Agent 也会自动写入摘要"
        >
          <el-table :data="global_short" row-key="entry_id">
            <el-table-column label="内容" min-width="420">
              <template #default="{ row }">
                <span class="mem-text">{{ row.content }}</span>
              </template>
            </el-table-column>

            <el-table-column label="来源" width="120">
              <template #default="{ row }">
                <span class="mem-src">
                  {{
                    row.source === 'manual'
                      ? '手动追加'
                      : row.source === 'auto_summary'
                        ? '自动摘要'
                        : row.source || '—'
                  }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="时间" width="130">
              <template #default="{ row }">
                <span class="mem-time num" :title="row.at">
                  {{ format_relative_time(row.at) }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="操作" width="90" align="right">
              <template #default="{ row }">
                <div class="mem-acts">
                  <button
                    type="button"
                    class="act act--danger"
                    @click="handle_delete_short(row as GlobalShortTermItem)"
                  >
                    删除
                  </button>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </DataTable>
      </template>

      <!-- 第 3 象限：私有短期（Redis List，只读 + 清空；契约不给写接口与单条删除） -->
      <template v-else-if="quadrant === 'private_short'">
        <div class="mem__hint">
          <span>
            当前 Agent：<b>{{ selected_agent_name }}</b> · 私有短期 ·
            <b>{{ agent_short_ttl_text }}</b> · 共 {{ agent_short_total }} 条（由对话产生，本页只读与清空）
          </span>
          <HoldActionHost
            class="mem__clear"
            label="按住清空"
            holding-label="继续按住…"
            complete-label="已清空"
            :disabled="!agent_short.length || !selected_agent_id"
            @complete="handle_clear_agent_short(true)"
          />
        </div>

        <div v-if="agent_short_error" class="mem__error">
          <span>{{ agent_short_error }}</span>
          <button type="button" class="act" @click="load_agent_short">重试</button>
        </div>

        <DataTable
          v-else
          :loading="agent_short_loading"
          :empty="!agent_short_loading && !agent_short.length"
          :empty-title="selected_agent_id ? '该 Agent 暂无私有短期记忆' : '尚未选择 Agent'"
          :empty-desc="
            selected_agent_id
              ? '私有短期由对话产生，跑一次任务后再回来看'
              : '请先在筛选条选择要查看的 Agent'
          "
        >
          <el-table :data="agent_short">
            <el-table-column label="角色" width="96">
              <template #default="{ row }">
                <span class="mem-cat">
                  {{ row.role === 'user' ? 'USER' : row.role === 'assistant' ? 'AI' : 'SYS' }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="内容" min-width="380">
              <template #default="{ row }">
                <span class="mem-text">{{ row.content }}</span>
              </template>
            </el-table-column>

            <el-table-column label="工作区" width="130">
              <template #default="{ row }">
                <span
                  class="mem-src num"
                  :title="
                    row.workspace_digest
                      ? '工作区摘要（不可逆，仅作分组标识）'
                      : '无工作区摘要'
                  "
                >
                  {{ row.workspace_digest ? row.workspace_digest.slice(0, 8) : '—' }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="时间" width="130">
              <template #default="{ row }">
                <span class="mem-time num" :title="row.at">
                  {{ format_relative_time(row.at) }}
                </span>
              </template>
            </el-table-column>
          </el-table>
        </DataTable>
      </template>

      <template v-else>
        <!-- 共享长期可写；私有长期由 Python 写入，前端只读 + 软删 -->
        <div v-if="quadrant === 'shared_long'" class="mem__add">
          <el-select v-model="form.category" class="mem__add-cat" aria-label="记忆分类">
            <el-option v-for="c in CATEGORIES" :key="c.value" :label="c.label" :value="c.value" />
          </el-select>
          <el-input
            v-model="form.content"
            class="mem__add-input"
            :placeholder="
              form.id === null ? '记一条共享记忆…（Ctrl/⌘+Enter 添加）' : '修改中…'
            "
            @keydown="on_form_key"
          />
          <el-button v-if="form.id !== null" @click="cancel_edit">取消</el-button>
          <button type="button" class="btn btn-primary mem__add-btn" @click="handle_save_global">
            {{ form.id === null ? '添加' : '保存' }}
          </button>
        </div>

        <div v-else class="mem__hint">
          当前 Agent：<b>{{ selected_agent_name }}</b> · 私有记忆由 Python 运行时写入，前端只做只读与软删除
        </div>

        <!-- R-09 待审核区：AI 抽取的 pending 记忆审核后才进入下方共享列表 -->
        <section v-if="quadrant === 'shared_long'" class="mem__review" aria-label="待审核记忆">
          <div class="mem__review-head">
            <span class="mem__review-title">
              待审核
              <span class="mem__review-count num">{{ pending_count }}</span>
            </span>
            <span class="mem__review-tip">AI 抽取的记忆需人工审核后才会进入共享列表</span>
            <button
              type="button"
              class="act"
              :disabled="pending_loading"
              @click="load_pending_memories"
            >
              {{ pending_loading ? '刷新中…' : '刷新' }}
            </button>
          </div>

          <div v-if="review_error" class="mem__error">
            <span>{{ review_error }}</span>
          </div>

          <div v-if="pending_error" class="mem__error">
            <span>{{ pending_error }}</span>
            <button type="button" class="act" @click="load_pending_memories">重试</button>
          </div>

          <DataTable
            v-else
            :loading="pending_loading"
            :empty="!pending_loading && !pending_memories.length"
            empty-title="没有待审核的记忆"
            empty-desc="AI 抽取的新记忆会先到这里，批准后才进入共享列表"
          >
            <el-table :data="pending_memories" row-key="id">
              <el-table-column label="分类" width="92">
                <template #default="{ row }">
                  <span class="mem-cat" :title="category_label(row.category)">
                    {{ category_badge(row.category) }}
                  </span>
                </template>
              </el-table-column>

              <el-table-column label="内容" min-width="320">
                <template #default="{ row }">
                  <span class="mem-text">{{ row.content }}</span>
                </template>
              </el-table-column>

              <el-table-column label="来源" width="110">
                <template #default="{ row }">
                  <span class="mem-src">
                    {{ row.source === 'ai_extracted' ? 'AI 抽取' : row.source || '—' }}
                  </span>
                </template>
              </el-table-column>

              <el-table-column label="时间" width="130">
                <template #default="{ row }">
                  <span class="mem-time num" :title="row.created_at">
                    {{ format_relative_time(row.created_at) }}
                  </span>
                </template>
              </el-table-column>

              <el-table-column label="审核" width="156" align="right">
                <template #default="{ row }">
                  <div class="mem-acts">
                    <el-button
                      size="small"
                      type="primary"
                      :loading="memory_store.review_action(row.id) === 'approve'"
                      :disabled="memory_store.is_reviewing(row.id)"
                      @click="handle_review(row as GlobalMemoryItem, 'approve')"
                    >
                      批准
                    </el-button>
                    <el-button
                      size="small"
                      :loading="memory_store.review_action(row.id) === 'reject'"
                      :disabled="memory_store.is_reviewing(row.id)"
                      @click="handle_review(row as GlobalMemoryItem, 'reject')"
                    >
                      拒绝
                    </el-button>
                  </div>
                </template>
              </el-table-column>
            </el-table>
          </DataTable>
        </section>

        <div v-if="semantic_error" class="mem__error">
          <span>{{ semantic_error }}</span>
          <button type="button" class="act" @click="run_semantic_search">重试</button>
        </div>

        <div v-if="semantic_active" class="mem__hint">
          <span>
            语义检索：<b>{{ semantic_query }}</b> · {{ rows.length }} 条（按向量相关度召回，非关键词匹配）
          </span>
          <button type="button" class="act" @click="clear_semantic">返回列表</button>
        </div>

        <div v-if="quadrant === 'shared_long' && approved_error" class="mem__error">
          <span>{{ approved_error }}</span>
          <button type="button" class="act" @click="load_global_memories">重试</button>
        </div>

        <DataTable
          v-else
          :loading="active_loading"
          :empty="!active_loading && !rows.length"
          :empty-title="empty_title"
          :empty-desc="empty_desc"
        >
          <el-table :data="paged" row-key="id">
            <el-table-column label="分类" width="92">
              <template #default="{ row }">
                <span class="mem-cat" :title="category_label(row.category)">
                  {{ category_badge(row.category) }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="内容" min-width="380">
              <template #default="{ row }">
                <span class="mem-text">{{ row.content }}</span>
              </template>
            </el-table-column>

            <el-table-column label="来源" width="120">
              <template #default="{ row }">
                <span class="mem-src">
                  {{ quadrant === 'shared_long' ? row.source || '—' : selected_agent_name }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="时间" width="130">
              <template #default="{ row }">
                <span class="mem-time num" :title="row.created_at">
                  {{ format_relative_time(row.created_at) }}
                </span>
              </template>
            </el-table-column>

            <el-table-column label="效用" width="196">
              <template #default="{ row }">
                <span
                  class="mem-util"
                  :class="utility_tone(row.utility_score)"
                  :title="`效用分 ${utility_text(row.utility_score)}（0.500=中性冷启动）· 召回 ${row.use_count ?? 0} 次`"
                >
                  <b class="num">{{ utility_text(row.utility_score) }}</b>
                  <em v-if="row.verified" class="is-verified">已验证</em>
                  <em v-if="use_count_text(row.use_count)" class="is-uses">
                    召回{{ use_count_text(row.use_count) }}次
                  </em>
                  <em class="is-confidence">{{ confidence_label(row.confidence) }}</em>
                </span>
              </template>
            </el-table-column>

            <el-table-column label="操作" width="120" align="right">
              <template #default="{ row }">
                <div class="mem-acts">
                  <template v-if="quadrant === 'shared_long'">
                    <button
                      type="button"
                      class="act"
                      @click="handle_edit_global(row as GlobalMemoryItem)"
                    >
                      编辑
                    </button>
                    <button
                      type="button"
                      class="act act--danger"
                      @click="handle_delete_global(row.id as number)"
                    >
                      删除
                    </button>
                  </template>
                  <button
                    v-else
                    type="button"
                    class="act act--danger"
                    @click="handle_delete_agent_memory(row.id as number)"
                  >
                    软删除
                  </button>
                </div>
              </template>
            </el-table-column>
          </el-table>
        </DataTable>
      </template>
    </div>

    <div v-if="!is_short && rows.length > PAGE_SIZE" class="lp__pager">
      <el-pagination
        v-model:current-page="page"
        :page-size="PAGE_SIZE"
        :total="rows.length"
        layout="total, prev, pager, next"
      />
    </div>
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

/* ---------- 筛选条 ---------- */
.lp__seg :deep(.el-radio-button__inner) {
  height: 36px;
  padding: 0 12px;
  font-size: 13px;
}

.lp__select {
  width: 180px;
}

.lp__select--sm {
  width: 140px;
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

/* ---------- 快速添加条 ---------- */
.mem__add {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 16px;
}

.mem__add-cat {
  width: 120px;
  flex: none;
}

.mem__add-input {
  flex: 1;
}

.mem__add-btn {
  flex: none;
  height: 36px;
  padding: 0 16px;
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

/* LA-1 效用/验证/可信度轻量展示（不改既有列表骨架） */
.mem-util {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-2, #c3c7d1);
  white-space: nowrap;
}
.mem-util b {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-1, #e6e8ee);
}
.mem-util em {
  font-style: normal;
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 999px;
  border: 1px solid var(--line, rgba(255, 255, 255, 0.14));
  color: var(--text-3, #9aa0ae);
}
.mem-util.is-high b {
  color: var(--success, #4ec9b0);
}
.mem-util.is-low b {
  color: var(--warning, #d7a14a);
}
.mem-util em.is-verified {
  color: var(--success, #4ec9b0);
  border-color: currentColor;
}

.mem__hint {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.mem__hint b {
  font-weight: 500;
  color: var(--text, #ececec);
}

/* 短期象限的清空入口：二次确认在 handle_clear_* 里做 */
.mem__clear {
  flex: none;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.mem__clear:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

/* 短期象限的错误态：与空态分开显示，失败不伪装成「暂无数据」 */
.mem__error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid color-mix(in srgb, var(--st-error) 40%, transparent);
  border-radius: var(--radius-md, 8px);
  background: var(--st-error-tint);
  font-size: 13px;
  color: var(--text, #ececec);
}

/* ---------- 待审核区（R-09） ---------- */
.mem__review {
  margin-bottom: 20px;
  padding: 14px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-md, 8px);
  background: var(--surface-2, rgba(255, 255, 255, 0.02));
}

.mem__review-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.mem__review-title {
  flex: none;
  font-weight: 500;
  color: var(--text, #ececec);
}

.mem__review-count {
  display: inline-flex;
  align-items: center;
  height: 20px;
  margin-left: 6px;
  padding: 0 6px;
  border-radius: var(--radius-sm, 6px);
  background: var(--surface-3, #303030);
  color: var(--text, #ececec);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.mem__review-tip {
  flex: 1;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.mem__review .mem__error {
  margin-bottom: 10px;
}

/* ---------- 表格单元 ---------- */
.mem-cat {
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

.mem-text {
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
  font-size: 14px;
  line-height: 1.5;
  color: var(--text, #ececec);
  word-break: break-word;
}

.mem-src,
.mem-time {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

.mem-acts {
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

@media (prefers-reduced-motion: reduce) {
  .act {
    transition: none;
  }
}
</style>