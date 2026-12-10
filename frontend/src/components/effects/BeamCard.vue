<script setup lang="ts">
/**
 * BeamCard · 流光卡片（border-beam 1:1）
 *
 * 只用于 Help 页宣传卡；运行中任务卡继续用原生 BorderBeam.vue。
 */
import { computed, ref } from 'vue'

import ReactIsland from '@/components/react/ReactIsland.vue'
import { useEffectTheme } from '@/composables/useEffectTheme'

type BeamSize = 'md' | 'sm' | 'line' | 'pulse-outside' | 'pulse-inner'
type BeamColor = 'colorful' | 'mono' | 'ocean' | 'sunset' | 'forest' | 'candy' | 'ice' | 'gold'

const props = withDefaults(
  defineProps<{
    title: string
    description: string
    actionLabel?: string
    size?: BeamSize
    colorVariant?: BeamColor
    active?: boolean
  }>(),
  {
    actionLabel: '',
    size: 'line',
    colorVariant: 'colorful',
    active: true
  }
)

const emit = defineEmits<{ action: []; error: [unknown] }>()
const theme = useEffectTheme()
const failed = ref(false)

const load_beam = () => import('@/react/effects/BeamCardIsland')

const island_props = computed(() => ({
  theme: theme.value,
  active: props.active,
  size: props.size,
  colorVariant: props.colorVariant,
  title: props.title,
  description: props.description,
  actionLabel: props.actionLabel || undefined,
  onAction: () => emit('action')
}))

function on_error(error: unknown): void {
  failed.value = true
  emit('error', error)
}
</script>

<template>
  <ReactIsland
    v-if="!failed"
    :module="load_beam"
    :component-props="island_props"
    class="beam-card-host"
    @error="on_error"
  />
  <div v-else class="beam-card-fallback">
    <p class="beam-card-fallback__title">{{ title }}</p>
    <p class="beam-card-fallback__desc">{{ description }}</p>
    <button v-if="actionLabel" type="button" class="beam-card-fallback__btn" @click="emit('action')">
      {{ actionLabel }}
    </button>
  </div>
</template>

<style scoped>
.beam-card-host {
  display: block;
  width: 100%;
}

.beam-card-fallback {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 20px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 16px;
  background: var(--surface-2, #262626);
}

.beam-card-fallback__title {
  margin: 0;
  font-size: 15px;
  font-weight: 600;
}

.beam-card-fallback__desc {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

.beam-card-fallback__btn {
  flex: none;
  height: 32px;
  padding: 0 14px;
  border: none;
  border-radius: 999px;
  background: var(--accent, #ececec);
  color: var(--accent-contrast, #0d0d0d);
  font-size: 12px;
  cursor: pointer;
}
</style>
