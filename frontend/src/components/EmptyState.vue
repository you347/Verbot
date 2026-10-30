<script setup lang="ts">
/**
 * 统一空态：符号 + 标题 + 说明 + 可选操作按钮。
 * 制图风格：不用插画，用几何符号（◇ ▤ ○ 等），保持和整体设计系统一致。
 */
interface Props {
  /** 几何符号（默认 ◇） */
  mark?: string
  /** 主标题 */
  title: string
  /** 说明文案 */
  desc?: string
  /** 操作按钮文字（为空时不显示按钮） */
  actionLabel?: string
  /** 操作点击回调 */
  onAction?: () => void
  /** 尺寸：sm（紧凑，用于卡片内）/ md（默认，用于页面主体） */
  size?: 'sm' | 'md'
}

withDefaults(defineProps<Props>(), {
  mark: '◇',
  desc: '',
  actionLabel: '',
  size: 'md'
})
</script>

<template>
  <div class="es" :class="`es--${size}`">
    <span class="es__mark" aria-hidden="true">{{ mark }}</span>
    <p class="es__title">{{ title }}</p>
    <p v-if="desc" class="es__desc">{{ desc }}</p>
    <button
      v-if="actionLabel && onAction"
      v-ripple
      type="button"
      class="es__act"
      @click="onAction"
    >
      {{ actionLabel }}
    </button>
  </div>
</template>

<style scoped>
.es {
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
}
.es--md {
  padding: var(--sp-10) var(--sp-4);
  gap: var(--sp-1);
}
.es--sm {
  padding: var(--sp-6) var(--sp-3);
  gap: var(--sp-1);
}

.es__mark {
  font-size: var(--fs-xl);
  color: var(--text-4);
  line-height: 1;
}
.es--sm .es__mark {
  font-size: var(--fs-lg);
}

.es__title {
  margin: 0;
  font-size: var(--fs-md);
  font-weight: var(--fw-semibold);
  color: var(--text-2);
}
.es--sm .es__title {
  font-size: var(--fs-sm);
}

.es__desc {
  margin: 0;
  font-family: var(--font-ui);
  /* 说明句是中文正文，紧凑档也不再往下掉 —— 12px 是地板 */
  font-size: var(--fs-xs);
  line-height: 1.5;
  color: var(--text-3);
}

.es__act {
  margin-top: var(--sp-2);
  height: 32px;
  padding: 0 var(--sp-3);
  border-radius: var(--radius-md);
  border: 1px solid var(--border-strong);
  background: transparent;
  font-size: var(--fs-sm);
  font-weight: var(--fw-medium);
  color: var(--text-2);
  transition:
    background var(--dur-mid) var(--ease-out),
    border-color var(--dur-mid) var(--ease-out),
    color var(--dur-mid) var(--ease-out),
    transform var(--dur-fast) var(--ease-out);
}
.es__act:hover {
  background: var(--surface-2);
  color: var(--text);
  border-color: var(--text-3);
}
.es__act:active {
  transform: translateY(1px) scale(0.985);
}

/* 降低动效：系统开启「减少动态效果」时一律立即到位 */
@media (prefers-reduced-motion: reduce) {
  *,
  *::before,
  *::after {
    animation-duration: 0.001ms !important;
    animation-iteration-count: 1 !important;
    transition-duration: 0.001ms !important;
  }
}
</style>