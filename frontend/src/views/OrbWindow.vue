<script setup lang="ts">
/**
 * 本文件用途：Tauri 桌面浮窗专用入口（P4 / B 卡）。
 *
 * 依据：
 *   - doc/电子规划/p4/P4落地设计.md §2.3（/orb 路由供浮窗加载）
 *   - ADR D41（Tauri 壳只做壳；UI 仍来自 frontend，不复制组件）
 *
 * 边界：只渲染既有 VoiceOrb.vue，不修改其本体；透明背景由本页兜底覆盖
 * 全局主题的 body 背景，使 Tauri 透明窗口真正透出桌面。
 */
import VoiceOrb from '@/components/VoiceOrb.vue'
</script>

<template>
  <div class="orb-window" data-tauri-drag-region>
    <VoiceOrb />
  </div>
</template>

<style scoped>
/* Tauri 透明窗口：全局主题的 body/#app 背景必须置空，否则会显示一块不透明底色 */
:global(html),
:global(body),
:global(#app) {
  background: transparent !important;
}

.orb-window {
  position: fixed;
  inset: 0;
  overflow: hidden;
  background: transparent;
}
</style>
