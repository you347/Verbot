<script setup lang="ts">
/**
 * 登录页标题（纯 Vue）：模式切换时做一次 CSS 淡入/落位过渡，替代原 TextCascade 逐字动画。
 * 读屏由外层 h1 的 aria-label 兜底，视觉文字标 aria-hidden，动画纯装饰。
 */
const props = defineProps<{ text: string }>()
</script>

<template>
  <span class="auth-title" aria-hidden="true">
    <Transition name="auth-title" mode="out-in">
      <span :key="props.text" class="auth-title__line">{{ props.text }}</span>
    </Transition>
  </span>
</template>

<style scoped>
.auth-title {
  display: inline-block;
}

.auth-title__line {
  display: inline-block;
}

.auth-title-enter-active,
.auth-title-leave-active {
  transition:
    opacity 220ms var(--ease-out),
    transform 220ms var(--ease-out),
    filter 220ms var(--ease-out);
}

.auth-title-enter-from {
  opacity: 0;
  transform: translateY(10px);
  filter: blur(6px);
}

.auth-title-leave-to {
  opacity: 0;
  transform: translateY(-10px);
  filter: blur(6px);
}

@media (prefers-reduced-motion: reduce) {
  .auth-title-enter-active,
  .auth-title-leave-active {
    transition: none;
  }
}
</style>
