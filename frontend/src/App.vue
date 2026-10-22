<script setup lang="ts">
/**
 * 本文件用途：应用根组件，承载路由出口与 Element Plus 的全局语言配置。
 * 依据契约：scaffold_spec.md 第 9 节（页面清单由 router/index.ts 落地）
 * 主要责任：保持根组件纯粹，布局由 components/AppLayout.vue 承担；
 *           把 Element Plus 的内置文案统一为中文（分页的「Total / 20/page」等）。
 */
import { RouterView } from 'vue-router'
import { ElConfigProvider } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
</script>

<template>
  <!-- 全局副作用（会话恢复、WebSocket 连接）在 main.ts 中完成 -->
  <ElConfigProvider :locale="zhCn">
    <RouterView />
  </ElConfigProvider>
</template>

<style scoped>
/* 根组件不设样式，避免与外层布局冲突 */
</style>
