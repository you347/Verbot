<script setup lang="ts">
/**
 * 项目树顶部搜索的 Vue 薄壳：分组选项由父级算好，选中值回传。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
import type { ProjectSearchGroup } from '@/react/beui-host/adapters/ProjectSearch'

const props = defineProps<{ groups: ProjectSearchGroup[] }>()
const emit = defineEmits<{ select: [value: string] }>()

const load_search = () => import('@/react/beui-host/adapters/ProjectSearch')

const island_props = computed(() => ({
  groups: props.groups,
  on_select: (value: string) => emit('select', value)
}))
</script>

<template>
  <ReactIsland :module="load_search" :component-props="island_props" />
</template>
