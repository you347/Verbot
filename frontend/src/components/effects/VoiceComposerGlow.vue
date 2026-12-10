<script setup lang="ts">
/**
 * VoiceComposer · 声波输入框（voice-glow 1:1）
 *
 * 覆盖在 .composer__box 内的纯视觉层；level 是 useDictation 暴露的稳定 getter，
 * VoiceBeam 每帧采样，不触发 Vue/React 重渲染。
 */
import { computed, ref } from 'vue'

import ReactIsland from '@/components/react/ReactIsland.vue'
import { useEffectTheme } from '@/composables/useEffectTheme'

const props = withDefaults(
  defineProps<{
    active?: boolean
    /** 0–1 的实时麦克风电平 getter（必须稳定引用） */
    level: () => number
    borderRadius?: number
  }>(),
  {
    active: true,
    borderRadius: 27
  }
)

const emit = defineEmits<{ error: [unknown] }>()
const theme = useEffectTheme()
const failed = ref(false)

const load_voice = () => import('@/react/effects/VoiceComposerIsland')

const island_props = computed(() => ({
  active: props.active,
  level: props.level,
  theme: theme.value,
  borderRadius: props.borderRadius
}))

function on_error(error: unknown): void {
  failed.value = true
  emit('error', error)
}
</script>

<template>
  <ReactIsland
    v-if="!failed"
    :module="load_voice"
    :component-props="island_props"
    class="voice-glow-host"
    @error="on_error"
  />
</template>

<style scoped>
.voice-glow-host {
  position: absolute;
  inset: -1px;
  z-index: -1;
  border-radius: calc(var(--radius-composer, 26px) + 1px);
  overflow: hidden;
  pointer-events: none;
}
</style>
