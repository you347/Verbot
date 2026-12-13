<script setup lang="ts">
/**
 * 执行计划 → beUI TodoList（React 岛）。
 *
 * 状态收敛在 Vue 侧（step.status → 四态），React 侧只负责画。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

type TodoStatus = 'pending' | 'in-progress' | 'completed' | 'cancelled'

export interface TodoRow {
  id: string
  title: string
  status: TodoStatus
  detail?: string
}

const props = withDefaults(
  defineProps<{
    items: TodoRow[]
    title?: string
    maxHeight?: number
  }>(),
  { title: '执行计划', maxHeight: 260 }
)

const emit = defineEmits<{ error: [unknown] }>()

const load_todos = () => import('@/react/beui-host/adapters/StepTodoList')

const island_props = computed(() => ({
  items: props.items,
  title: props.title,
  maxHeight: props.maxHeight
}))
</script>

<template>
  <ReactIsland
    v-if="items.length"
    :module="load_todos"
    :component-props="island_props"
    class="beui-todos"
    @error="emit('error', $event)"
  />
</template>

<style scoped>
.beui-todos {
  display: block;
  width: 100%;
}
</style>
