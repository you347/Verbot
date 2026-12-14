<script setup lang="ts">
/**
 * 侧边对话标签的 Vue 薄壳：挂载 React 区域（beUI Message + PromptInput）。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    agent_id?: number | null
    workspace_path?: string
  }>(),
  { agent_id: null, workspace_path: '' }
)

/** module loader 必须是稳定函数，避免 ReactIsland 重复 import */
const load_zone = () => import('@/react/zones/SideChatZone')

const island_props = computed(() => ({
  agent_id: props.agent_id,
  workspace_path: props.workspace_path
}))
</script>

<template>
  <ReactIsland :module="load_zone" :component-props="island_props" class="zone-fill" />
</template>

<style scoped>
.zone-fill {
  display: contents;
}

.zone-fill :deep(.vb-island) {
  display: contents;
}
</style>
