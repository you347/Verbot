<script setup lang="ts">
/**
 * 本文件用途：全局搜索（产出 / 进行中任务 / 历史对话 / Skill 四类聚合）。
 * 依据契约：scaffold_spec.md 第 9 节 Search + contracts/openapi/java-api.yaml 第十四节 search
 * 主要责任：按关键词与范围调用聚合搜索接口，并分四类展示结果。
 * 说明：契约标注四类结果项字段「结构待确认」，故此处以通用对象渲染，待契约补齐后细化列。
 */
import { computed, ref } from 'vue'
import { searchGlobal, type SearchData, type SearchItem, type SearchScope } from '@/api/resource'

const keyword = ref('')
const scope = ref<SearchScope>('all')
const loading = ref(false)
const result = ref<SearchData | null>(null)
/** 是否已执行过至少一次搜索（区分空态与未搜索态） */
const searched = ref(false)

const scope_options: { label: string; value: SearchScope }[] = [
  { label: '全部', value: 'all' },
  { label: '产出', value: 'outputs' },
  { label: '进行中任务', value: 'tasks' },
  { label: '历史对话', value: 'conversations' },
  { label: 'Skill', value: 'skills' }
]

/** 各类结果计数 */
const counts = computed(() => ({
  outputs: result.value?.outputs?.length ?? 0,
  tasks: result.value?.tasks?.length ?? 0,
  conversations: result.value?.conversations?.length ?? 0,
  skills: result.value?.skills?.length ?? 0
}))

const total_count = computed(
  () => counts.value.outputs + counts.value.tasks + counts.value.conversations + counts.value.skills
)

async function handle_search(): Promise<void> {
  if (!keyword.value.trim()) return
  loading.value = true
  searched.value = true
  try {
    result.value = await searchGlobal({ q: keyword.value.trim(), type: scope.value })
  } catch {
    result.value = null
  } finally {
    loading.value = false
  }
}

/** 结果项摘要展示：四类结果项字段已知（见 api/resource.ts），按类取主字段，取不到则回退 JSON 片段 */
function summarize(item: SearchItem): string {
  const rec = item as unknown as Record<string, unknown>
  const candidate =
    rec.file_name ?? rec.title ?? rec.content ?? rec.name ?? rec.description ?? ''
  if (candidate) return String(candidate)
  return JSON.stringify(item)
}
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">全局搜索</h2>
        <p class="verbot-page__subtitle">聚合产出 / 进行中任务 / 历史对话 / Skill</p>
      </div>
    </div>

    <div class="verbot-card search__bar">
      <el-input
        v-model="keyword"
        placeholder="输入关键词后回车搜索"
        clearable
        @keyup.enter="handle_search"
      />
      <el-select v-model="scope" style="width: 160px">
        <el-option
          v-for="option in scope_options"
          :key="option.value"
          :label="option.label"
          :value="option.value"
        />
      </el-select>
      <el-button type="primary" :loading="loading" @click="handle_search">搜索</el-button>
    </div>

    <el-alert
      v-if="searched && !loading"
      type="info"
      :closable="false"
      :title="`命中 ${total_count} 条：产出 ${counts.outputs} · 任务 ${counts.tasks} · 对话 ${counts.conversations} · Skill ${counts.skills}`"
    />

    <div v-if="result" class="search__results">
      <section v-if="result.outputs.length" class="verbot-card">
        <h3 class="search__section-title">产出</h3>
        <ul class="search__list">
          <li v-for="(item, index) in result.outputs" :key="`output-${index}`">
            {{ summarize(item) }}
          </li>
        </ul>
      </section>

      <section v-if="result.tasks.length" class="verbot-card">
        <h3 class="search__section-title">进行中任务</h3>
        <ul class="search__list">
          <li v-for="(item, index) in result.tasks" :key="`task-${index}`">{{ summarize(item) }}</li>
        </ul>
      </section>

      <section v-if="result.conversations.length" class="verbot-card">
        <h3 class="search__section-title">历史对话</h3>
        <ul class="search__list">
          <li v-for="(item, index) in result.conversations" :key="`conv-${index}`">
            {{ summarize(item) }}
          </li>
        </ul>
      </section>

      <section v-if="result.skills.length" class="verbot-card">
        <h3 class="search__section-title">Skill</h3>
        <ul class="search__list">
          <li v-for="(item, index) in result.skills" :key="`skill-${index}`">{{ summarize(item) }}</li>
        </ul>
      </section>

      <div v-if="total_count === 0" class="verbot-empty">未命中任何结果</div>
    </div>

    <div v-else-if="!searched" class="verbot-empty">输入关键词开始搜索</div>
  </div>
</template>

<style scoped>
.search__bar {
  display: flex;
  gap: var(--verbot-space-md);
  align-items: center;
}

.search__results {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-md);
}

.search__section-title {
  margin: 0 0 var(--verbot-space-sm);
  font-size: 14px;
  font-weight: 600;
}

.search__list {
  margin: 0;
  padding-left: var(--verbot-space-md);
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-xs);
  font-size: 13px;
}
</style>