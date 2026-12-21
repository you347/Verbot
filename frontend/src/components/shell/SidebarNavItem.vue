<script setup lang="ts">
/**
 * 侧栏导航项：30px 高，18px 图标 + 14px 文字，选中态用 --surface-hover 实底。
 * 只负责"一行导航长什么样"，不含任何路由表或业务逻辑。
 */
import { computed } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import AppIcon from './AppIcon.vue'
import type { IconName } from './icons'

const props = withDefaults(
  defineProps<{
    to: string
    label: string
    icon?: IconName | null
    badge?: number | null
    /** 状态色（来自 utils/status.ts 的 --st-* 令牌），有值时在图标位画一枚 6px 圆点 */
    dot?: string | null
    /** 会话轮次：>1 时在右侧显示等宽读数（同一聊天区多轮合并成一行） */
    count?: number | null
    /** 最近任务这类次要项：缩进、无图标、文字降一级 */
    muted?: boolean
    title?: string
  }>(),
  { icon: null, badge: null, dot: null, count: null, muted: false, title: undefined }
)

const route = useRoute()

/** 子路径（如 /agents/12）也要点亮父级 /agents */
const is_active = computed(() => {
  // 带查询串的是"动作入口"（如 /tasks?new=1），不是位置，任何路由下都不点亮
  if (props.to.includes('?')) return false
  const target = props.to
  if (target === '/') return route.path === '/'
  return route.path === target || route.path.startsWith(`${target}/`)
})

const badge_text = computed(() => {
  const n = props.badge
  if (!n || n <= 0) return ''
  return n > 99 ? '99+' : String(n)
})

/** 轮次只在多轮时显示，一轮就是普通一条，不要出现「1」这种噪音 */
const count_text = computed(() => {
  const n = props.count
  if (!n || n <= 1) return ''
  return n > 99 ? '99+' : String(n)
})
</script>

<template>
  <RouterLink
    :to="to"
    class="snav"
    :class="{ 'is-active': is_active, 'is-muted': muted }"
    :title="title ?? label"
    :aria-current="is_active ? 'page' : undefined"
  >
    <AppIcon v-if="icon" :name="icon" :size="18" class="snav__icon" />
    <i v-else-if="dot" class="snav__dot" :style="{ background: dot }" aria-hidden="true" />
    <span class="snav__label">{{ label }}</span>
    <span v-if="count_text" class="snav__count" :aria-label="`${count_text} 轮`">{{ count_text }}</span>
    <span v-if="badge_text" class="snav__badge">{{ badge_text }}</span>
  </RouterLink>
</template>

<style scoped>
.snav {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  height: 34px;
  padding: 0 10px;
  border-radius: var(--radius-md);
  font-size: var(--vb-font-sidebar-size, 14px);
  line-height: 20px;
  color: var(--text-2);
  text-align: left;
  transition:
    background var(--dur-fast) var(--ease-out),
    color var(--dur-fast) var(--ease-out);
}
.snav:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.snav.is-active {
  position: relative;
  background: color-mix(in srgb, var(--brand) 10%, var(--surface-hover));
  color: var(--text);
  font-weight: var(--fw-medium);
}
/* 选中态导线：品牌紫只做小面积指示，不铺大面积底色 */
.snav.is-active::before {
  content: '';
  position: absolute;
  left: 0;
  top: 50%;
  width: 2px;
  height: 14px;
  border-radius: 2px;
  background: var(--brand);
  transform: translateY(-50%);
}
.snav__icon {
  flex: none;
  width: 17px;
  height: 17px;
  color: currentColor;
  opacity: 0.82;
}
.snav.is-active .snav__icon {
  color: var(--brand);
  opacity: 1;
}
.snav__label {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.snav__badge {
  flex: none;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: var(--radius-pill);
  background: var(--brand-tint-strong);
  color: var(--brand);
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1;
}
/* 会话轮次：等宽、次要色，只在 >1 轮出现 */
.snav__count {
  flex: none;
  font-family: var(--font-mono);
  font-size: var(--fs-xs);
  font-variant-numeric: tabular-nums;
  color: var(--text-4);
}

/* 会话行：hover / active 用色阶表达，不靠描边；active 在左侧留一道 2px 主色导线 */
.snav.is-muted {
  height: 26px;
  font-size: 13px;
  color: var(--text-2);
  padding-left: 8px;
}
.snav.is-muted:hover {
  color: var(--text);
}
.snav.is-muted.is-active {
  color: var(--text);
  background: linear-gradient(
    to right,
    var(--brand) 0 2px,
    color-mix(in srgb, var(--brand) 10%, transparent) 2px 100%
  );
}
/* 状态点占图标位，宽 18 与图标同宽，文字基线不跳 */
.snav__dot {
  width: 18px;
  flex: none;
  display: flex;
  align-items: center;
  justify-content: flex-start;
}
.snav__dot::before {
  content: '';
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: inherit;
  margin-left: 1px;
}

/* 触屏：导航行至少 44px 高，拇指点击不误触 */
@media (max-width: 767px), (pointer: coarse) {
  .snav,
  .snav.is-muted {
    height: 44px;
  }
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