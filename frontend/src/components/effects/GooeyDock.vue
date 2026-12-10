<script setup lang="ts">
/**
 * GooeyDock · 液态快捷坞（liquid-gooey 1:1）
 *
 * 右下角、状态栏上方；三个真实动作由父级接管。
 * 窄屏（<768px）隐藏，避免和聊天输入区抢空间。
 */
import { computed, ref } from 'vue'

import ReactIsland from '@/components/react/ReactIsland.vue'
import { useEffectTheme } from '@/composables/useEffectTheme'

const emit = defineEmits<{
  'new-task': []
  voice: []
  help: []
  error: [unknown]
}>()

const theme = useEffectTheme()
const failed = ref(false)

const load_dock = () => import('@/react/effects/GooeyDockIsland')

const island_props = computed(() => ({
  theme: theme.value,
  onNewTask: () => emit('new-task'),
  onVoice: () => emit('voice'),
  onHelp: () => emit('help')
}))

function on_error(error: unknown): void {
  failed.value = true
  emit('error', error)
}
</script>

<template>
  <ReactIsland
    v-if="!failed"
    :module="load_dock"
    :component-props="island_props"
    class="gooey-dock"
    :mount-delay="600"
    @error="on_error"
  />
</template>

<style scoped>
.gooey-dock {
  position: fixed;
  right: 20px;
  /* 26px 状态栏 + 16px 间距 */
  bottom: 42px;
  z-index: 20;
  display: none;
}

@media (min-width: 768px) {
  .gooey-dock {
    display: block;
  }
}
</style>
