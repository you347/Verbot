<script setup lang="ts">
/**
 * 列表型 / 设置型页共用的标题区（52px）。
 * 纯展示：不 import 任何 api，只接收标题、说明与右侧操作插槽。
 * 规格来源：doc/前端重构/01-基座与外壳-任务书.md §2.3
 */
withDefaults(
  defineProps<{
    /** 页面标题（20px / 600） */
    title: string
    /** 标题下一行说明（13px / --text-3） */
    desc?: string
    /** 紧凑档：卡片墙等标题区可降为 44px */
    dense?: boolean
  }>(),
  { desc: '', dense: false }
)
</script>

<template>
  <header class="pg-head" :class="{ 'pg-head--dense': dense }">
    <div class="pg-head__text">
      <h1 class="pg-head__title">{{ title }}</h1>
      <p v-if="desc" class="pg-head__desc">{{ desc }}</p>
    </div>
    <div v-if="$slots.default" class="pg-head__actions">
      <slot />
    </div>
  </header>
</template>

<style scoped>
.pg-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-4, 16px);
  min-height: 52px;
  padding: 10px var(--sp-6, 24px);
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.pg-head--dense {
  min-height: 44px;
  padding-top: 4px;
  padding-bottom: 4px;
}

.pg-head__text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.pg-head__title {
  margin: 0;
  font-size: 20px;
  font-weight: 600;
  line-height: 1.25;
  letter-spacing: -0.01em;
  color: var(--text, #ececec);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pg-head__desc {
  margin: 0;
  font-size: 13px;
  line-height: 1.35;
  color: var(--text-3, #9b9b9b);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pg-head__actions {
  display: flex;
  flex: none;
  align-items: center;
  gap: var(--sp-2, 8px);
}

/* 右侧主操作统一 36px 高、8px 圆角（圆角按 01 的 --radius-md） */
.pg-head__actions :deep(.btn),
.pg-head__actions :deep(.el-button) {
  height: 36px;
  padding: 0 var(--sp-4, 16px);
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
  font-weight: 500;
}
</style>