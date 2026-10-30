<script setup lang="ts">
/**
 * 列表型页共用的表格外壳：统一 el-table 外观 + 骨架 + 空态。
 * 纯展示：不 import 任何 api；el-table 仍由调用页写在默认插槽里（不换自研表格）。
 * 规格来源：doc/前端重构/01-基座与外壳-任务书.md §2.3（行高 48 / 表头 13px --text-3 / 无竖线 / 仅 1px 行分隔）
 */
import EmptyState from '@/components/EmptyState.vue'
import Skeleton from '@/components/Skeleton.vue'

withDefaults(
  defineProps<{
    /** 加载中：用 01 的 Skeleton（表格形态） */
    loading?: boolean
    /** 空数据：用 01 的 EmptyState */
    empty?: boolean
    empty_title?: string
    empty_desc?: string
    empty_action?: string
    on_empty_action?: () => void
    /** 骨架行数 */
    skeleton_rows?: number
  }>(),
  {
    loading: false,
    empty: false,
    empty_title: '暂无数据',
    empty_desc: '',
    empty_action: '',
    on_empty_action: undefined,
    skeleton_rows: 6
  }
)
</script>

<template>
  <div class="pg-table">
    <Skeleton v-if="loading" type="table" :rows="skeleton_rows" />
    <EmptyState
      v-else-if="empty"
      mark="◇"
      :title="empty_title"
      :desc="empty_desc"
      :action-label="empty_action"
      :on-action="on_empty_action"
    />
    <slot v-else />
  </div>
</template>

<style scoped>
.pg-table {
  width: 100%;
}

/* 表格：去斑马纹 / 去外框 / 去竖线，表头 13px --text-3，行高 48 */
.pg-table :deep(.el-table) {
  --el-table-border-color: transparent;
  --el-table-border: none;
  --el-table-bg-color: transparent;
  --el-table-tr-bg-color: transparent;
  --el-table-header-bg-color: transparent;
  --el-table-row-hover-bg-color: var(--surface-hover, #2f2f2f);
  --el-table-text-color: var(--text, #ececec);
  --el-table-header-text-color: var(--text-3, #9b9b9b);
  background: transparent;
  font-size: 14px;
  color: var(--text, #ececec);
}

.pg-table :deep(.el-table::before),
.pg-table :deep(.el-table__inner-wrapper::before) {
  display: none;
}

.pg-table :deep(.el-table th.el-table__cell) {
  height: 40px;
  padding: 0 var(--sp-3, 12px);
  background: transparent;
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-family: inherit;
  font-size: 13px;
  font-weight: 500;
  letter-spacing: 0;
  text-transform: none;
  color: var(--text-3, #9b9b9b);
}

.pg-table :deep(.el-table td.el-table__cell) {
  height: 48px;
  padding: 0 var(--sp-3, 12px);
  border-bottom: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  font-size: 14px;
}

.pg-table :deep(.el-table tr:last-child td.el-table__cell) {
  border-bottom: none;
}

.pg-table :deep(.el-table .cell) {
  line-height: 1.4;
}

.pg-table :deep(.el-table__empty-block) {
  min-height: 120px;
  background: transparent;
}

.pg-table :deep(.el-table__empty-text) {
  font-size: 13px;
  color: var(--text-3, #9b9b9b);
}

/* 数字列：等宽数字，翻页时不跳动 */
.pg-table :deep(.num),
.pg-table :deep(.is-num) {
  font-variant-numeric: tabular-nums;
}
</style>