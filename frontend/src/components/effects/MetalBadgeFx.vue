<script setup lang="ts">
/**
 * MetalBadgeFx · 金属徽标（metal-fx 1:1）
 *
 * 用于项目树「当前项目」、设置页版本/状态徽标。WebGL2 不可用或加载失败时
 * 退回普通 pill，文字与语义不变。
 */
import { computed, ref } from 'vue'

import ReactIsland from '@/components/react/ReactIsland.vue'

const props = defineProps<{
  text: string
}>()

const failed = ref(false)
const load_badge = () => import('@/react/effects/MetalBadgeIsland')

const island_props = computed(() => ({
  text: props.text,
  /** WebGL2/渲染失败：退回普通 pill */
  onError: () => {
    failed.value = true
  }
}))
</script>

<template>
  <span class="metal-badge-fx">
    <ReactIsland
      v-if="!failed"
      :module="load_badge"
      :component-props="island_props"
      @error="failed = true"
    />
    <span v-else class="metal-badge-fx__fallback">{{ text }}</span>
  </span>
</template>

<style scoped>
.metal-badge-fx {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  line-height: 0;
}

.metal-badge-fx__fallback {
  display: inline-flex;
  align-items: center;
  padding: 1px 8px;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  font-size: var(--fs-micro, 11px);
  line-height: 1.6;
  color: var(--text-2, #b4b4b4);
  white-space: nowrap;
}
</style>