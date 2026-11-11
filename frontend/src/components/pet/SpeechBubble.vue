<script setup lang="ts">
/**
 * 本文件用途：浮窗字幕气泡。自身是命中区（pointer-events: auto），文字可选中。
 * 无障碍：用 aria-live="polite" 播报新字幕，不用 role="alert"（不是告警，别抢焦点）。
 * 布局：最大宽 320，内容超过 max-height 160 时内部滚动。
 */
import { ref } from 'vue'
import type { Rect } from '@/components/pet/types'

const props = withDefaults(defineProps<{ text?: string; tone?: 'normal' | 'warn' }>(), {
  text: '',
  tone: 'normal'
})

const root = ref<HTMLDivElement | null>(null)

function rect(): Rect | null {
  if (!props.text) return null
  const el = root.value
  if (!el) return null
  const r = el.getBoundingClientRect()
  if (!r.width || !r.height) return null
  return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) }
}

defineExpose({ rect })
</script>

<template>
  <div
    ref="root"
    class="pet-bubble"
    :class="{ 'is-empty': !text }"
    :data-tone="tone"
    aria-live="polite"
  >
    {{ text }}
  </div>
</template>

<style scoped>
.pet-bubble {
  box-sizing: border-box;
  max-width: 320px;
  max-height: 160px;
  overflow-y: auto;
  overscroll-behavior: contain;
  padding: var(--sp-2) var(--sp-3);
  border: 0.5px solid color-mix(in srgb, var(--border) 90%, transparent);
  border-radius: var(--radius-lg);
  background: color-mix(in srgb, var(--surface) 88%, transparent);
  backdrop-filter: blur(12px);
  color: var(--text);
  font-size: var(--fs-sm);
  line-height: 1.5;
  overflow-wrap: anywhere;
  pointer-events: auto;
  user-select: text;
  transition: opacity 200ms var(--ease-out);
}

.pet-bubble[data-tone='warn'] {
  border-color: color-mix(in srgb, var(--st-error) 45%, transparent);
  background: color-mix(in srgb, var(--st-error) 12%, color-mix(in srgb, var(--surface) 88%, transparent));
}

.pet-bubble.is-empty {
  opacity: 0;
  visibility: hidden;
  pointer-events: none;
}

@media (prefers-reduced-motion: reduce) {
  .pet-bubble {
    transition: opacity 200ms linear;
  }
}
</style>