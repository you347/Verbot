<script setup lang="ts">
/**
 * 内嵌浏览器标签的 Vue 薄壳：挂载 React 区域，转发「外部打开」事件。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = defineProps<{ initial_url?: string }>()
const emit = defineEmits<{ 'external-open': [url: string] }>()

/** module loader 必须是稳定函数，避免 ReactIsland 重复 import */
const load_zone = () => import('@/react/zones/BrowserZone')

const island_props = computed(() => ({
  initial_url: props.initial_url ?? '',
  onExternalOpen: (url: string) => emit('external-open', url)
}))
</script>

<template>
  <ReactIsland :module="load_zone" :component-props="island_props" class="zone-fill" />
</template>

<style scoped>
/* 让 React 渲染的根节点直接撑满右栏标签容器 */
.zone-fill {
  display: contents;
}

.zone-fill :deep(.vb-island) {
  display: contents;
}
</style>
