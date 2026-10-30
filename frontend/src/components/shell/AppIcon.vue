<script setup lang="ts">
/**
 * 侧栏图标渲染器：把 icons.ts 的形状数组渲染成 SVG。
 * 统一 24×24 画布与 currentColor 描边 —— 颜色只由外层文字色决定，图标自身不携带颜色。
 */
import { computed } from 'vue'
import { icons, type IconName } from './icons'

const props = withDefaults(defineProps<{ name: IconName; size?: number; stroke?: number }>(), {
  size: 18,
  stroke: 1.7
})

const shapes = computed(() => icons[props.name])
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="stroke"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <template v-for="(s, i) in shapes" :key="i">
      <path v-if="s.t === 'path'" :d="s.d" />
      <circle
        v-else-if="s.t === 'circle'"
        :cx="s.cx"
        :cy="s.cy"
        :r="s.r"
        :fill="'solid' in s && s.solid ? 'currentColor' : 'none'"
        :stroke="'solid' in s && s.solid ? 'none' : 'currentColor'"
      />
      <rect
        v-else-if="s.t === 'rect'"
        :x="s.x"
        :y="s.y"
        :width="s.w"
        :height="s.h"
        :rx="s.rx"
      />
      <ellipse
        v-else
        :cx="s.cx"
        :cy="s.cy"
        :rx="s.rx"
        :ry="s.ry"
        :transform="'rotate' in s && s.rotate ? `rotate(${s.rotate} 12 12)` : undefined"
      />
    </template>
  </svg>
</template>