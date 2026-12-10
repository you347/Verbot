<script setup lang="ts">
/**
 * OrbThinking · 思考球（thinking-orbs）
 *
 * 真实状态驱动的 AI 活动指示器；React 岛 1:1 复用 thinking-orbs。
 * state 由调用方按 task.status / 当前工具映射，不在本组件里猜。
 */
import { computed } from 'vue'

import ReactIsland from '@/components/react/ReactIsland.vue'
import { useEffectTheme } from '@/composables/useEffectTheme'

type OrbState =
  | 'working'
  | 'searching'
  | 'solving'
  | 'listening'
  | 'connecting'
  | 'weaving'
  | 'composing'
  | 'breathing'
  | 'shaping'

const props = withDefaults(
  defineProps<{
    state?: OrbState
    size?: 64 | 32 | 20
    speed?: number
    paused?: boolean
    label?: string
  }>(),
  {
    state: 'working',
    size: 20,
    speed: 1,
    paused: false,
    label: ''
  }
)

const emit = defineEmits<{ error: [unknown] }>()
const theme = useEffectTheme()

/** module loader 必须是稳定函数，避免 ReactIsland 重复 import */
const load_orb = () => import('@/react/effects/OrbThinkingIsland')

const island_props = computed(() => ({
  state: props.state,
  size: props.size,
  speed: props.speed,
  paused: props.paused,
  theme: theme.value,
  label: props.label || undefined
}))
</script>

<template>
  <ReactIsland
    :module="load_orb"
    :component-props="island_props"
    class="orb-thinking-host"
    @error="emit('error', $event)"
  />
</template>

<style scoped>
.orb-thinking-host {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  line-height: 0;
}
</style>
