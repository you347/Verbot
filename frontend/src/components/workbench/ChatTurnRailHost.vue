<script setup lang="ts">
/**
 * 聊天区右侧轮次 rail 的 Vue 薄壳：只按用户消息打点，点击滚回该条。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
import type { ChatTurnItem } from '@/react/zones/ChatTurnRail'

const props = withDefaults(
  defineProps<{
    items: ChatTurnItem[]
    activeId?: number | null
  }>(),
  { activeId: null }
)
const emit = defineEmits<{ select: [message_id: number] }>()

const load_rail = () => import('@/react/zones/ChatTurnRail')

const island_props = computed(() => ({
  items: props.items,
  activeId: props.activeId,
  onSelect: (message_id: number) => emit('select', message_id)
}))
</script>

<template>
  <ReactIsland :module="load_rail" :component-props="island_props" />
</template>
