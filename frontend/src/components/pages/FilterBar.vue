<script setup lang="ts">
/**
 * 列表型页共用的筛选条（48px）。
 * 纯展示：不 import 任何 api；控件一律 36px 高、8px 圆角。
 * 规格来源：doc/前端重构/01-基座与外壳-任务书.md §2.3
 */
withDefaults(defineProps<{ dense?: boolean }>(), { dense: false })
</script>

<template>
  <div class="pg-filter" :class="{ 'pg-filter--dense': dense }">
    <div class="pg-filter__main">
      <slot />
    </div>
    <div v-if="$slots.end" class="pg-filter__end">
      <slot name="end" />
    </div>
  </div>
</template>

<style scoped>
.pg-filter {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3, 12px);
  min-height: 48px;
  padding: 6px var(--sp-6, 24px);
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
}

.pg-filter--dense {
  min-height: 44px;
}

.pg-filter__main {
  display: flex;
  flex: 1;
  align-items: center;
  gap: var(--sp-2, 8px);
  min-width: 0;
  flex-wrap: wrap;
}

.pg-filter__end {
  display: flex;
  flex: none;
  align-items: center;
  gap: var(--sp-2, 8px);
}

/* 控件统一 36px：下拉 / 输入 / 分段 / 按钮 */
.pg-filter :deep(.el-select__wrapper),
.pg-filter :deep(.el-input__wrapper) {
  min-height: 36px;
  border-radius: var(--radius-md, 8px);
}

.pg-filter :deep(.el-input__inner) {
  font-size: 14px;
}

.pg-filter :deep(.el-button) {
  height: 36px;
  padding: 0 var(--sp-3, 12px);
  border-radius: var(--radius-md, 8px);
  font-size: 13px;
}

.pg-filter :deep(.el-radio-group) {
  height: 36px;
}

.pg-filter :deep(.el-radio-button__inner) {
  height: 36px;
  display: inline-flex;
  align-items: center;
  font-size: 13px;
  border-radius: var(--radius-md, 8px);
}

.pg-filter :deep(.el-radio-button:first-child .el-radio-button__inner) {
  border-top-left-radius: var(--radius-md, 8px);
  border-bottom-left-radius: var(--radius-md, 8px);
}

.pg-filter :deep(.el-radio-button:last-child .el-radio-button__inner) {
  border-top-right-radius: var(--radius-md, 8px);
  border-bottom-right-radius: var(--radius-md, 8px);
}

/* 搜索框：240×36（列表型筛选条的固定起手宽） */
.pg-filter :deep(.pg-filter__search) {
  width: 240px;
}

.pg-filter :deep(.pg-filter__search .el-input__wrapper) {
  height: 36px;
}
</style>