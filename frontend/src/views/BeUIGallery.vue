<script setup lang="ts">
/**
 * beUI 组件廊页面。
 *
 * 只做一层壳：把 React 画廊挂进 Vue 路由，不翻译任何组件。
 * 未来 React 重构时，这个页面可以直接变成 React 路由。
 */
import ReactIsland from '@/components/react/ReactIsland.vue'

/** module loader 必须是稳定函数，避免 ReactIsland 重复 import */
const load_gallery = () => import('@/react/beui-host/Gallery')
</script>

<template>
  <div class="beui-page">
    <ReactIsland :module="load_gallery" class="beui-island" />
  </div>
</template>

<style scoped>
.beui-page {
  position: fixed;
  inset: 0;
  overflow: hidden;
}

.beui-island {
  height: 100%;
}

/* ReactIsland 在宿主内再包一层 .vb-island，需要一起撑满 */
.beui-island :deep(.vb-island) {
  height: 100%;
}
</style>
