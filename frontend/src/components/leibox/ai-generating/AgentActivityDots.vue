<script setup lang="ts">
/**
 * 来源声明（必须保留）：LeiBox 官方「ai-generating」Vue 组件
 *   原组件：AiImageGeneration.vue / AiImageGenerationEngine.js（LeiBox，https://leibox.pantoria.cn/ai/packages/ai-generating）
 *   设计参考：LeiBox ai-generating 点阵加载动画（原设计「AI is designing the poster」点阵场）。
 *   版权归 LeiBox / 原组件作者所有；本文件仅做紧凑化适配。
 * 本文件用途：把上述点阵加载动画适配为 Verbot 的紧凑 Agent 活动指示器（思考链、任务卡共用）。
 * 适配差异：
 *   - 原「标题 + 卡片底 + 阴影 + 20×20」→ 无文案、容器透明、无阴影、10×10 点阵；
 *   - 点色改用 currentColor + opacity/scale，跟随外部主题文字色（明暗主题通用，不写死白底）；
 *   - 保留 destroy 清理、离屏停播、prefers-reduced-motion 停播（见 agentActivityEngine.ts）；
 *   - 尺寸由 size 决定，默认 36；指示器本身 aria-hidden，仅装饰。
 * 边界：本组件不取数、不发事件，不参与思考链/任务卡的业务判定。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  mountAgentActivityDots,
  type AgentActivityDotsHandle
} from './agentActivityEngine'

const props = withDefaults(
  defineProps<{
    /** 指示器边长（px），建议 22–36 */
    size?: number
    /** 暂停动画（保留当前位形），如宿主未激活 */
    paused?: boolean
    /** 强制减少动态（未传时跟随 prefers-reduced-motion） */
    reducedMotion?: boolean
    /** 可选可读文本：传给屏幕阅读器，不影响紧凑布局 */
    label?: string
  }>(),
  { size: 36, paused: false, reducedMotion: false, label: '' }
)

const host = ref<HTMLSpanElement | null>(null)
let handle: AgentActivityDotsHandle | null = null
let observer: IntersectionObserver | null = null
let media: MediaQueryList | null = null

/** 是否离屏（离屏停播，回到视口恢复） */
const offscreen = ref(false)
/** 系统级减少动态 */
const prefers_reduced = ref(false)

const box_style = computed(() => ({
  width: `${props.size}px`,
  height: `${props.size}px`
}))

const motion_reduced = computed(() => props.reducedMotion || prefers_reduced.value)

function sync_media(): void {
  prefers_reduced.value = Boolean(media?.matches)
}

/** 按当前暂停/离屏/减少动态状态同步动画启停 */
function sync_engine(): void {
  if (!handle) return
  handle.update({
    paused: props.paused || offscreen.value,
    reducedMotion: motion_reduced.value
  })
}

onMounted(() => {
  if (typeof window === 'undefined') return
  if (typeof window.matchMedia === 'function') {
    media = window.matchMedia('(prefers-reduced-motion: reduce)')
    sync_media()
    if (typeof media.addEventListener === 'function') media.addEventListener('change', sync_media)
  }

  const el = host.value
  if (!el) return
  handle = mountAgentActivityDots(el, {
    paused: props.paused || offscreen.value,
    reducedMotion: motion_reduced.value
  })

  // 离屏停播：IntersectionObserver 不可用时退化为「始终播放」，不影响渲染
  if (typeof IntersectionObserver === 'function') {
    observer = new IntersectionObserver((entries) => {
      const entry = entries[entries.length - 1]
      if (!entry) return
      offscreen.value = !entry.isIntersecting
      sync_engine()
    })
    observer.observe(el)
  }
})

watch([() => props.paused, motion_reduced], () => sync_engine())

onBeforeUnmount(() => {
  if (observer) {
    observer.disconnect()
    observer = null
  }
  if (media && typeof media.removeEventListener === 'function') {
    media.removeEventListener('change', sync_media)
  }
  media = null
  if (handle) {
    handle.destroy()
    handle = null
  }
})
</script>

<template>
  <span class="agent-activity" :style="box_style">
    <span ref="host" class="agent-activity__canvas" aria-hidden="true" />
    <span v-if="label" class="agent-activity__label">{{ label }}</span>
  </span>
</template>

<style scoped>
.agent-activity {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  vertical-align: middle;
  line-height: 0;
  overflow: hidden;
  /* 点阵取 currentColor：由宿主按主题令牌决定，明暗主题自动跟随 */
  color: inherit;
}

.agent-activity__canvas {
  display: block;
  width: 100%;
  height: 100%;
}

/* 可读文本仅供屏幕阅读器，不占紧凑布局 */
.agent-activity__label {
  position: absolute;
  width: 1px;
  height: 1px;
  margin: -1px;
  padding: 0;
  overflow: hidden;
  clip: rect(0 0 0 0);
  white-space: nowrap;
  border: 0;
}
</style>