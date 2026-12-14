<script setup lang="ts">
/**
 * 上下文用量 → beUI ContextMeter（React 岛）。
 *
 * 必须有真实 limit 才渲染；无预算时由父级决定展示什么，本组件返回空。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    used: number
    limit: number
  }>(),
  { used: 0, limit: 0 }
)

const emit = defineEmits<{ error: [unknown] }>()

const load_meter = () => import('@/react/beui-host/adapters/ContextMeterCard')

const island_props = computed(() => ({ used: props.used, limit: props.limit }))
</script>

<template>
  <ReactIsland
    v-if="limit > 0"
    :module="load_meter"
    :component-props="island_props"
    class="beui-ctx-meter"
    @error="emit('error', $event)"
  />
</template>

<style scoped>
.beui-ctx-meter {
  display: block;
  width: 100%;
}
</style>
