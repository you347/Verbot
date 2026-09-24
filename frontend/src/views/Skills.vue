<script setup lang="ts">
/**
 * 本文件用途：技能/插件中心（内置 Skill 列表与参数说明，只读）。
 * 依据契约：scaffold_spec.md 第 9 节 Skills + contracts/openapi/java-api.yaml 第六节 skill（只读）
 * 主要责任：展示 Skill 目录、开放阶段与参数定义；不提供任何写操作。
 */
import { computed, onMounted, ref } from 'vue'
import { getSkill, type SkillDetail } from '@/api/agent'
import { useAgentStore } from '@/stores/agent'

const agent_store = useAgentStore()

const selected = ref<SkillDetail | null>(null)
const detail_loading = ref(false)

/** 列表数据来自 store（store.fetchSkills 调用 GET /api/v1/skills） */
const skills = computed(() => agent_store.skills)

onMounted(async () => {
  await agent_store.fetchSkills().catch(() => undefined)
  if (skills.value.length) await open_detail(skills.value[0].id)
})

async function open_detail(skill_id: number): Promise<void> {
  detail_loading.value = true
  try {
    selected.value = await getSkill(skill_id)
  } catch {
    // 统一错误提示
  } finally {
    detail_loading.value = false
  }
}

/** 参数定义渲染为「参数名 : 类型」列表 */
function parameter_entries(detail: SkillDetail): [string, string][] {
  return Object.entries(detail.parameters ?? {})
}
</script>

<template>
  <div class="verbot-page">
    <div class="verbot-page__header">
      <div>
        <h2 class="verbot-page__title">技能中心</h2>
        <p class="verbot-page__subtitle">
          内置 Skill 为只读目录；P0/P1 阶段禁用 shell_exec / code_exec（调用返回「P2 阶段开放」）
        </p>
      </div>
    </div>

    <div class="skills__body">
      <section class="verbot-card skills__list">
        <h3 class="skills__section-title">Skill 列表</h3>
        <div v-if="skills.length" class="skills__items">
          <button
            v-for="skill in skills"
            :key="skill.id"
            class="skills__item"
            :class="{ 'skills__item--active': selected?.id === skill.id }"
            type="button"
            @click="open_detail(skill.id)"
          >
            <span class="skills__item-name">{{ skill.name }}</span>
            <span class="skills__item-code">{{ skill.skill_code }}</span>
            <el-tag size="small" effect="plain">{{ skill.phase }}</el-tag>
            <el-tag size="small" :type="skill.is_active ? 'success' : 'info'" effect="plain">
              {{ skill.is_active ? '启用' : '未启用' }}
            </el-tag>
          </button>
        </div>
        <div v-else class="verbot-empty">暂无 Skill 数据（请确认后端 :8080 与登录状态）</div>
      </section>

      <section class="verbot-card skills__detail" v-loading="detail_loading">
        <h3 class="skills__section-title">参数说明</h3>
        <template v-if="selected">
          <p class="skills__detail-desc">{{ selected.description }}</p>
          <el-descriptions :column="1" border>
            <el-descriptions-item label="Skill 编码">{{ selected.skill_code }}</el-descriptions-item>
            <el-descriptions-item label="开放阶段">{{ selected.phase }}</el-descriptions-item>
            <el-descriptions-item label="状态">
              {{ selected.is_active ? '启用' : '未启用' }}
            </el-descriptions-item>
          </el-descriptions>
          <el-table :data="parameter_entries(selected)" style="margin-top: 16px" empty-text="无参数">
            <el-table-column label="参数名" width="200">
              <template #default="{ row }">{{ row[0] }}</template>
            </el-table-column>
            <el-table-column label="类型">
              <template #default="{ row }">{{ row[1] }}</template>
            </el-table-column>
          </el-table>
        </template>
        <div v-else class="verbot-empty">选择左侧 Skill 查看详细参数</div>
      </section>
    </div>
  </div>
</template>

<style scoped>
.skills__body {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--verbot-space-lg);
  align-items: start;
}

.skills__section-title {
  margin: 0 0 var(--verbot-space-md);
  font-size: 15px;
  font-weight: 600;
}

.skills__items {
  display: flex;
  flex-direction: column;
  gap: var(--verbot-space-sm);
  max-height: 62vh;
  overflow-y: auto;
}

.skills__item {
  display: flex;
  align-items: center;
  gap: var(--verbot-space-sm);
  padding: var(--verbot-space-sm) var(--verbot-space-md);
  border: 1px solid var(--verbot-color-border);
  border-radius: var(--verbot-radius-sm);
  background: var(--verbot-color-surface);
  cursor: pointer;
  text-align: left;
}

.skills__item--active {
  border-color: var(--verbot-color-primary);
  background: var(--verbot-color-primary-soft);
}

.skills__item-name {
  font-weight: 600;
  font-size: 13px;
}

.skills__item-code {
  flex: 1;
  color: var(--verbot-color-text-secondary);
  font-size: 12px;
}

.skills__detail-desc {
  margin: 0 0 var(--verbot-space-md);
  color: var(--verbot-color-text-secondary);
  font-size: 13px;
}

@media (max-width: 1080px) {
  .skills__body {
    grid-template-columns: 1fr;
  }
}
</style>