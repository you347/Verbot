<script setup lang="ts">
/**
 * 本文件用途：安全区上报的挂载壳（纯副作用组件）。
 * 依据契约：doc/电子规划/p4/cards/PET-3-SAFEZONE.md 动作 9。
 * 说明：
 *   - 不渲染任何可见节点、不占布局（.szr 为 display:none），只负责启停 composable；
 *   - 全部触发与几何逻辑在 useSafeZoneReporter / useSafeZone，本文件不写算法。
 */
import { useSafeZoneReporter } from '@/composables/useSafeZoneReporter'

useSafeZoneReporter()
</script>

<template>
  <span class="szr" aria-hidden="true" />
</template>

<style scoped>
.szr {
  display: none;
}
</style>