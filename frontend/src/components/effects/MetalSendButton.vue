<script setup lang="ts">
/**
 * MetalButton · 金属发送键（metal-fx 1:1）
 *
 * 只在 ComposerBar 主键使用；点击回调仍走 Vue 的 primary_action。
 * WebGL2 不可用时 MetalFx 自动降级为普通按钮；加载失败时退回纯按钮。
 */
import { computed, ref } from 'vue'

import ReactIsland from '@/components/react/ReactIsland.vue'
import { useEffectTheme } from '@/composables/useEffectTheme'

export type SendMode = 'send' | 'stop' | 'voice' | 'pending' | 'blocked'

const props = withDefaults(
  defineProps<{
    mode?: SendMode
    disabled?: boolean
    label?: string
  }>(),
  {
    mode: 'send',
    disabled: false,
    label: '发送'
  }
)

const emit = defineEmits<{ activate: []; error: [unknown] }>()
const theme = useEffectTheme()
const failed = ref(false)

const load_send = () => import('@/react/effects/MetalSendButtonIsland')

const island_props = computed(() => ({
  theme: theme.value,
  mode: props.mode,
  disabled: props.disabled,
  label: props.label,
  onActivate: () => emit('activate')
}))

function on_error(error: unknown): void {
  failed.value = true
  emit('error', error)
}
</script>

<template>
  <ReactIsland
    v-if="!failed"
    :module="load_send"
    :component-props="island_props"
    class="metal-send-host"
    @error="on_error"
  />
  <button
    v-else
    type="button"
    class="metal-send-fallback"
    :disabled="disabled"
    :aria-label="label"
    :title="label"
    @mousedown.prevent
    @click="emit('activate')"
  >
    {{ mode === 'stop' ? '■' : mode === 'voice' ? '◉' : mode === 'pending' ? '…' : '↑' }}
  </button>
</template>

<style scoped>
.metal-send-host {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
}

.metal-send-fallback {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  padding: 0;
  border: none;
  border-radius: 999px;
  background: var(--accent, #ececec);
  color: var(--accent-contrast, #0d0d0d);
  font-size: 14px;
  cursor: pointer;
}

.metal-send-fallback:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}
</style>
