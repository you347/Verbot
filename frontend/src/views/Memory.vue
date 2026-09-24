<script setup lang="ts">
/**
 * 本文件用途：记忆管理（四象限：共享/私有 × 长期/短期 的浏览与增删）。
 * 依据契约：scaffold_spec.md 第 9 节 Memory + contracts/openapi/java-api.yaml 第十一节 memory
 * 边界（scaffold_spec 第 1 节铁律）：Python 仅对 agent_memories / memory_vectors 有直连读写；
 *   前端对 Agent 私有记忆只做「读取 + 软删除」，新增/修改由 Python 写入。
 * 说明：共享长期记忆 = 全局记忆（用户可增删改）；私有长期记忆 = Agent 私有记忆（只读 + 软删）；
 *   短期记忆接口在当前契约中未提供（标 TODO(P2)），此处不造数据。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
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

const agent_store = useAgentStore()

/** 当前象限：global=共享长期 / agent=私有长期 */
const quadrant = ref<'global' | 'agent'>('global')

const global_memories = ref<GlobalMemoryItem[]>([])
const agent_memories = ref<AgentPrivateMemoryItem[]>([])
const loading = ref(false)

/** 全局记忆新增/编辑表单 */
const form = reactive({
  id: null as number | null,
  category: 'preference' as MemoryCategory,
  content: ''
})

/** 私有记忆所属 Agent */
const selected_agent_id = ref<number | null>(null)

/** 契约给定的记忆分类枚举 */
const CATEGORIES: { label: string; value: MemoryCategory }[] = [
  { label: '偏好 preference', value: 'preference' },
  { label: '个人信息 personal_info', value: 'personal_info' },
  { label: '习惯 habit', value: 'habit' },
  { label: '特殊记忆 special_memory', value: 'special_memory' }
]

const agent_options = computed(() =>
  agent_store.agents.map((agent) => ({ label: agent.name, value: agent.id }))
)
/** 四象限说明（短期记忆暂无接口，明确标注） */
const quadrants = computed(() => [
  { key: 'shared-long', label: '共享 · 长期', source: '全局记忆（用户可增删改）', count: global_memories.value.length },
  { key: 'private-long', label: '私有 · 长期', source: 'Agent 私有记忆（只读 + 软删）', count: agent_memories.value.length },
  { key: 'shared-short', label: '共享 · 短期', source: 'TODO(P2)：接口未提供', count: null },
  { key: 'private-short', label: '私有 · 短期', source: 'TODO(P2)：接口未提供', count: null }
])

onMounted(async () => {
  await Promise.all([
    agent_store.fetchAgents().catch(() => undefined),
    load_global_memories()
  ])
})

async function load_global_memories(): Promise<void> {
  loading.value = true
  try {
    const result = await listGlobalMemories({ page: 1, size: 50 })
    global_memories.value = result.records
  } catch {
    // 统一错误提示
  } finally {
    loading.value = false
  }
}

async function load_agent_memories(): Promise<void> {
  if (!selected_agent_id.value) return
  loading.value = true
  try {
    const result = await listAgentMemories(selected_agent_id.value, { page: 1, size: 50 })
    agent_memories.value = result.records
  } catch {
    // 统一错误提示
  } finally {
    loading.value = false
  }
}

/** 全局记忆：新增或更新 */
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
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">记忆管理</h2>
        <p class="verbot-page__subtitle">
          四象限视图：共享/私有 × 长期/短期。私有记忆写入归 Python，前端只读与软删。
        </p>
      </div>
    </div>

    <!-- 四象限概览 -->
    <div class="verbot-grid memory__quadrants">
      <div v-for="item in quadrants" :key="item.key" class="verbot-card memory__quadrant">
        <div class="memory__quadrant-head">
          <span class="memory__quadrant-label">{{ item.label }}</span>
          <el-tag v-if="item.count !== null" size="small" effect="plain">{{ item.count }} 条</el-tag>
          <el-tag v-else size="small" type="info" effect="plain">未实现</el-tag>
        </div>
        <p class="memory__quadrant-source">{{ item.source }}</p>
      </div>
    </div>

    <el-radio-group v-model="quadrant">
      <el-radio-button value="global">共享 · 长期（全局记忆）</el-radio-button>
      <el-radio-button value="agent">私有 · 长期（Agent 记忆）</el-radio-button>
    </el-radio-group>

    <!-- 共享长期记忆 -->
    <section v-if="quadrant === 'global'" class="verbot-card" v-loading="loading">
      <h3 class="memory__section-title">全局记忆</h3>
      <el-form class="memory__form" label-position="top">
        <el-form-item label="分类">
          <el-select v-model="form.category" style="width: 220px">
            <el-option
              v-for="option in CATEGORIES"
              :key="option.value"
              :label="option.label"
              :value="option.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="内容" class="memory__form-content">
          <el-input v-model="form.content" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item label=" ">
          <el-button type="primary" @click="handle_save_global">
            {{ form.id === null ? '添加' : '保存修改' }}
          </el-button>
          <el-button v-if="form.id !== null" @click="form.id = null">取消编辑</el-button>
        </el-form-item>
      </el-form>

      <el-table :data="global_memories" empty-text="暂无全局记忆">
        <el-table-column prop="category" label="分类" width="160" />
        <el-table-column prop="content" label="内容" min-width="240" />
        <el-table-column prop="source" label="来源" width="120" />
        <el-table-column prop="created_at" label="创建时间" width="180" />
        <el-table-column label="操作" width="160">
          <template #default="{ row }">
            <el-button size="small" @click="handle_edit_global(row as GlobalMemoryItem)">编辑</el-button>
            <el-button size="small" type="danger" plain @click="handle_delete_global(row.id)">
              删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <!-- 私有长期记忆 -->
    <section v-else class="verbot-card" v-loading="loading">
      <div class="memory__agent-head">
        <h3 class="memory__section-title">Agent 私有记忆</h3>
        <el-select
          v-model="selected_agent_id"
          placeholder="选择 Agent"
          style="width: 220px"
          @change="load_agent_memories"
        >
          <el-option
            v-for="option in agent_options"
            :key="option.value"
            :label="option.label"
            :value="option.value"
          />
        </el-select>
      </div>
      <p class="memory__hint">
        TODO(P2)：私有短期记忆与记忆向量的可视化浏览接口未在契约中提供，待 Python 侧接口冻结后接入。
      </p>
      <el-table :data="agent_memories" empty-text="请选择 Agent 或暂无私有记忆">
        <el-table-column prop="content" label="内容" min-width="240" />
        <el-table-column prop="category" label="分类" width="160" />
        <el-table-column prop="created_at" label="创建时间" width="180" />
        <el-table-column label="操作" width="120">
          <template #default="{ row }">
            <el-button size="small" type="danger" plain @click="handle_delete_agent_memory(row.id)">
              软删除
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.memory__quadrants {
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
}

.memory__quadrant-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.memory__quadrant-label {
  font-weight: 600;
  font-size: 13px;
}

.memory__quadrant-source {
  margin: var(--verbot-space-xs) 0 0;
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
}

.memory__section-title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.memory__form {
  display: flex;
  gap: var(--verbot-space-md);
  align-items: flex-end;
  flex-wrap: wrap;
  margin-bottom: var(--verbot-space-md);
}

.memory__form-content {
  flex: 1;
  min-width: 240px;
}

.memory__agent-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--verbot-space-md);
  margin-bottom: var(--verbot-space-md);
}

.memory__hint {
  margin: 0 0 var(--verbot-space-md);
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
}
</style>