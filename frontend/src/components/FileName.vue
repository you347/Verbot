<script setup lang="ts">
/**
 * 本文件用途：文件名展示单元 —— 宽度受限时省略主体，后缀（.pdf / .png）永不丢。
 * 主要责任：用 grid 把「可收缩的主体」和「按实际宽度占位的后缀」分开，
 *   替代整行 text-overflow: ellipsis（那样长名会把后缀一起吃掉，用户认不出格式）。
 * 注意事项：父级若是 flex，需要给它 min-width: 0，否则 grid 拿不到可收缩的宽度。
 */
import { computed } from 'vue'
import { split_filename } from '@/utils/filename'

const props = defineProps<{ name: string }>()

const parts = computed(() => split_filename(props.name))
</script>

<template>
  <span class="fname" :title="name">
    <span class="fname__base">{{ parts.base }}</span>
    <span v-if="parts.ext" class="fname__ext">{{ parts.ext }}</span>
  </span>
</template>

<style scoped>
.fname {
  display: grid;
  /* 核心：后缀那一列按内容实际宽度占位，剩余全给可省略的主体 */
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: baseline;
  min-width: 0;
}

.fname__base {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fname__ext {
  white-space: nowrap;
  opacity: 0.6;
}
</style>
