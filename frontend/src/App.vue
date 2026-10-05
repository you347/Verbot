<script setup lang="ts">
/**
 * 本文件用途：应用根组件，仅承载路由出口。
 * 依据契约：scaffold_spec.md 第 9 节（页面清单由 router/index.ts 落地）
 * 主要责任：保持根组件纯粹，布局由 components/AppLayout.vue 承担。
 */
import { RouterView } from 'vue-router'
</script>

<template>
  <!-- 全局副作用（会话恢复、WebSocket 连接）在 main.ts 中完成 -->
  <RouterView />
</template>

<style scoped>
/* 根组件不设样式，避免与外层布局冲突 */
</style>