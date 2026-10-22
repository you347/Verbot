<script setup lang="ts">
/**
 * 本文件用途：记忆管理（四象限看板：共享/私有 × 长期/短期）。
 * 依据契约：scaffold_spec.md 第 9 节 Memory + contracts/openapi/java-api.yaml 第十一节 memory
 * 边界（scaffold_spec 第 1 节铁律）：Python 仅对 agent_memories / memory_vectors 有直连读写；
 *   前端对 Agent 私有记忆只做「读取 + 软删除」，新增/修改由 Python 写入。
 *
 * 布局决定（2026-10-20 第二期 E）：
 *   原来是「四张概览卡 + 单选切换 + 表格」，看不出一屏内的象限关系。
 *   改成真正的 2×2 看板：四格常驻，每格自己滚动；共享/私有 × 长期/短期 的相对位置即语义。
 *
 * 真实性约束：
 *   - 共享长期 = 全局记忆（可增删改）；私有长期 = Agent 私有记忆（只读 + 软删）；
 *   - 短期两格接口未提供，明确标注「接口未提供」，不造数据、不画假进度。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'
import { useAgentStore } from '@/stores/agent'
import {
  createGlobalMemory,
  deleteAgentMemory,
  deleteGlobalMemory,
  listAgentMemories,
  listGlobalMemories,
  updateGlobalMemory,
  type AgentPrivateMemoryItem,
  type GlobalMemoryItem,
  type MemoryCategory
} from '@/api/resource'
import { format_relative_time } from '@/utils/format'

const agent_store = useAgentStore()

const global_memories = ref<GlobalMemoryItem[]>([])
const agent_memories = ref<AgentPrivateMemoryItem[]>([])
const loading = ref(false)
const agent_loading = ref(false)

/** 私有长期记忆所属 Agent（默认选第一个，避免空白象限） */
const selected_agent_id = ref<number | null>(null)

/** 搜索关键词（跨两个长期象限过滤） */
const keyword = ref('')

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

const agent_options = computed(() =>
  agent_store.agents.map((agent) => ({ label: agent.name, value: agent.id }))
)

/** 关键词过滤（空关键词不过滤） */
const kw = computed(() => keyword.value.trim().toLowerCase())
function match(text: string): boolean {
  return !kw.value || text.toLowerCase().includes(kw.value)
}

const filtered_global = computed(() => global_memories.value.filter((m) => match(m.content)))
const filtered_agent = computed(() => agent_memories.value.filter((m) => match(m.content)))

const selected_agent_name = computed(
  () => agent_options.value.find((a) => a.value === selected_agent_id.value)?.label ?? '未选择'
)

onMounted(async () => {
  await Promise.all([agent_store.fetchAgents().catch(() => undefined), load_global_memories()])
  // 默认选第一个 Agent：私有象限不该一进来就是空的
  if (agent_options.value.length) {
    selected_agent_id.value = agent_options.value[0]?.value ?? null
    await load_agent_memories()
  }
})

async function load_global_memories(): Promise<void> {
  loading.value = true
  try {
    const result = await listGlobalMemories({ page: 1, size: 100 })
    global_memories.value = result.records
  } catch {
    // 统一错误提示（request 层已弹）
  } finally {
    loading.value = false
  }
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
function on_form_key(event: KeyboardEvent): void {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault()
    void handle_save_global()
  }
}
</script>

<template>
  <div class="verbot-page memory">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">记忆</h2>
        <p class="verbot-page__subtitle">
          共享 {{ global_memories.length }} 条 · 私有 {{ agent_memories.length }} 条 ·
          短期两格接口未提供
        </p>
      </div>
      <div class="verbot-page__actions">
        <div class="memory__search">
          <span class="memory__search-glyph mono" aria-hidden="true">⌕</span>
          <input v-model="keyword" class="memory__search-input" type="search" placeholder="过滤记忆内容…" />
        </div>
      </div>
    </div>

    <!-- 快速添加：只对共享长期可写 -->
    <div class="memory__add">
      <select v-model="form.category" class="memory__add-cat mono" aria-label="记忆分类">
        <option v-for="c in CATEGORIES" :key="c.value" :value="c.value">{{ c.badge }}</option>
      </select>
      <input
        v-model="form.content"
        class="memory__add-input"
        type="text"
        :placeholder="form.id === null ? '记一条共享记忆…（Ctrl+Enter 添加）' : '修改中…'"
        @keydown="on_form_key"
      />
      <button v-if="form.id !== null" type="button" class="memory__add-cancel" @click="cancel_edit">
        取消
      </button>
      <button type="button" class="btn btn-primary memory__add-btn" @click="handle_save_global">
        {{ form.id === null ? '添加' : '保存' }}
      </button>
    </div>

    <!-- 2×2 看板 -->
    <div class="board">
      <!-- ① 共享 · 长期 -->
      <section class="qcell">
        <header class="qcell__head">
          <div class="qcell__title">
            <span class="qcell__label">共享 · 长期</span>
            <span class="qcell__count mono">{{ filtered_global.length }}</span>
          </div>
          <span class="qcell__src mono">全局记忆 · 可增删改</span>
        </header>
        <div class="qcell__body">
          <Skeleton v-if="loading" type="table" :rows="3" />
          <EmptyState
            v-else-if="!filtered_global.length"
            :mark="kw ? '?' : '◇'"
            :title="kw ? '没有匹配的记忆' : '还没有共享记忆'"
            :desc="kw ? '换个关键词试试' : '用上方输入框记一条'"
            :size="'sm'"
          />
          <template v-else>
          <article v-for="m in filtered_global" :key="m.id" class="mcard">
            <div class="mcard__top">
              <span class="mcard__badge mono">{{ category_badge(m.category) }}</span>
              <span class="mcard__no mono">№ {{ m.id }}</span>
            </div>
            <p class="mcard__text">{{ m.content }}</p>
            <div class="mcard__foot">
              <span class="mcard__time mono">{{ format_relative_time(m.created_at) }}</span>
              <span class="mcard__acts">
                <button type="button" class="mcard__act" @click="handle_edit_global(m)">编辑</button>
                <button type="button" class="mcard__act is-danger" @click="handle_delete_global(m.id)">
                  删除
                </button>
              </span>
            </div>
          </article>
          </template>
        </div>
      </section>

      <!-- ② 私有 · 长期 -->
      <section class="qcell">
        <header class="qcell__head">
          <div class="qcell__title">
            <span class="qcell__label">私有 · 长期</span>
            <span class="qcell__count mono">{{ filtered_agent.length }}</span>
          </div>
          <select
            v-model="selected_agent_id"
            class="qcell__agent mono"
            aria-label="选择 Agent"
            @change="load_agent_memories"
          >
            <option v-if="!agent_options.length" :value="null">无 Agent</option>
            <option v-for="a in agent_options" :key="a.value" :value="a.value">{{ a.label }}</option>
          </select>
        </header>
        <div class="qcell__body">
          <Skeleton v-if="agent_loading" type="table" :rows="3" />
          <EmptyState
            v-else-if="!filtered_agent.length"
            :mark="kw ? '?' : '○'"
            :title="kw ? '没有匹配的记忆' : '该 Agent 暂无私有记忆'"
            :desc="kw ? '换个关键词试试' : '写入由 Python 运行时负责，前端只读与软删'"
            :size="'sm'"
          />
          <template v-else>
          <article v-for="m in filtered_agent" :key="m.id" class="mcard">
            <div class="mcard__top">
              <span class="mcard__badge mono">{{ category_badge(m.category) }}</span>
              <span class="mcard__no mono">{{ selected_agent_name }}</span>
            </div>
            <p class="mcard__text">{{ m.content }}</p>
            <div class="mcard__foot">
              <span class="mcard__time mono">{{ format_relative_time(m.created_at) }}</span>
              <span class="mcard__acts">
                <button
                  type="button"
                  class="mcard__act is-danger"
                  @click="handle_delete_agent_memory(m.id)"
                >
                  软删除
                </button>
              </span>
            </div>
          </article>
          </template>
        </div>
      </section>

      <!-- ③ 共享 · 短期 -->
      <section class="qcell is-missing">
        <header class="qcell__head">
          <div class="qcell__title">
            <span class="qcell__label">共享 · 短期</span>
            <span class="qcell__count mono">—</span>
          </div>
          <span class="qcell__src mono">接口未提供</span>
        </header>
        <div class="qcell__body">
          <div class="qcell__empty">
            <span class="mono">短期记忆浏览接口未在契约中提供</span>
            <span class="qcell__empty-hint">待 Python 侧接口冻结后接入，此处不造数据</span>
          </div>
        </div>
      </section>

      <!-- ④ 私有 · 短期 -->
      <section class="qcell is-missing">
        <header class="qcell__head">
          <div class="qcell__title">
            <span class="qcell__label">私有 · 短期</span>
            <span class="qcell__count mono">—</span>
          </div>
          <span class="qcell__src mono">接口未提供</span>
        </header>
        <div class="qcell__body">
          <div class="qcell__empty">
            <span class="mono">会话级短期记忆暂不可浏览</span>
            <span class="qcell__empty-hint">同上：等接口，不用假数据填充</span>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped>
/* 本页占满高度：看板自己分配四格，而不是让整页滚动 */
.verbot-page.memory {
  height: 100%;
  min-height: 0;
}

/* 过滤框 */
.memory__search {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 30px;
  padding: 0 9px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
}
.memory__search-glyph {
  font-size: 12px;
  color: var(--text-3);
}
.memory__search-input {
  width: 190px;
  border: 0;
  padding: 0;
  background: transparent;
  font-size: 12px;
  color: var(--text);
}
.memory__search-input:focus {
  box-shadow: none;
  background: transparent;
}

/* 快速添加条 */
.memory__add {
  display: flex;
  align-items: center;
  gap: 7px;
  flex: none;
}
.memory__add-cat {
  height: 30px;
  padding: 0 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  font-size: 10px;
  letter-spacing: 0.08em;
  color: var(--text-2);
}
.memory__add-input {
  flex: 1;
  height: 30px;
  font-size: var(--fs-sm);
}
.memory__add-cancel {
  height: 30px;
  padding: 0 10px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: 12px;
  color: var(--text-3);
}
.memory__add-btn {
  height: 30px;
  padding: 0 16px;
  font-size: var(--fs-sm);
}

/* 2×2 看板：四格常驻，各自滚动 */
.board {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: 1fr 1fr;
  /* 上排（长期）承载真实数据，下排（短期）只放说明 —— 按 1.55 : 1 分配，减少死白 */
  grid-template-rows: minmax(0, 1.55fr) minmax(0, 1fr);
  gap: 10px;
}

.qcell {
  display: flex;
  flex-direction: column;
  min-height: 0;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow: hidden;
}
/* 缺接口的两格：虚线 + 降透明度，明确"这里没有数据"而不是"没加载出来" */
.qcell.is-missing {
  border-style: dashed;
}
.qcell.is-missing .qcell__label {
  color: var(--text-3);
}

.qcell__head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 7px 10px;
  border-bottom: 1px solid var(--border);
  background: var(--surface-2);
}
.qcell__title {
  display: flex;
  align-items: baseline;
  gap: 7px;
  min-width: 0;
}
.qcell__label {
  font-family: var(--font-cond);
  font-size: 10px;
  font-weight: var(--fw-semibold);
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--text-2);
  white-space: nowrap;
}
.qcell__count {
  font-size: 10px;
  color: var(--accent);
}
.qcell__src {
  font-size: 9.5px;
  letter-spacing: 0.04em;
  color: var(--text-4);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.qcell__agent {
  max-width: 150px;
  height: 22px;
  padding: 0 5px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  background: var(--surface);
  font-size: 10px;
  color: var(--text-2);
}

.qcell__body {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 7px;
}

/* 记忆卡 */
.mcard {
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  padding: 8px 10px;
  background: var(--surface);
  transition:
    border-color var(--dur-mid) var(--ease-out),
    background var(--dur-mid) var(--ease-out);
}
.mcard:hover {
  border-color: var(--border-strong);
  background: var(--surface-hover);
}
.mcard__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.mcard__badge {
  padding: 0 5px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  font-size: 9px;
  letter-spacing: 0.08em;
  color: var(--text-3);
}
.mcard__no {
  font-size: 9.5px;
  color: var(--text-4);
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.mcard__text {
  margin: 6px 0 0;
  font-size: var(--fs-sm);
  line-height: 1.55;
  color: var(--text);
  word-break: break-word;
}
.mcard__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 7px;
  padding-top: 6px;
  border-top: 1px solid var(--border);
}
.mcard__time {
  font-size: 9.5px;
  letter-spacing: 0.04em;
  color: var(--text-4);
}
.mcard__acts {
  display: flex;
  align-items: center;
  gap: 3px;
  opacity: 0.45;
  transition: opacity var(--dur-mid) var(--ease-out);
}
.mcard:hover .mcard__acts {
  opacity: 1;
}
.mcard__act {
  padding: 2px 7px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm);
  font-size: 11px;
  color: var(--text-3);
  transition:
    border-color var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.mcard__act:hover {
  border-color: var(--border-strong);
  color: var(--text);
}
.mcard__act.is-danger:hover {
  border-color: var(--st-error);
  color: var(--st-error);
}

/* 格内空态 */
.qcell__empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 18px 12px;
  text-align: center;
}
.qcell__empty span:first-child {
  font-size: 11.5px;
  color: var(--text-3);
}
.qcell__empty-hint {
  font-size: 10px;
  line-height: 1.6;
  color: var(--text-4);
}

@media (max-width: 1100px) {
  .board {
    grid-template-columns: 1fr;
    grid-template-rows: none;
    grid-auto-rows: minmax(200px, auto);
  }
  .verbot-page.memory {
    height: auto;
  }
}
</style>
