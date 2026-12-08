<script setup lang="ts">
/**
 * 来源声明（必须保留）：
 *   视觉参考 LeiBox「border-beam」目录
 *   （https://leibox.pantoria.cn/ · border-beam@1.4.1 · Jakub Antalik · https://libraries.dev/beam，MIT）。
 *   原包是 React 组件，会连带 React / @base-ui / lucide 依赖，无法直接装进本仓库；
 *   本文件只复用其公开的 MIT 视觉概念（光带绕圆角矩形周长匀速游走），以零依赖纯 Vue + CSS 重写。
 * 本文件用途：运行中卡片（任务卡 / 工具卡）外圈的一圈流光，纯装饰，不参与任何业务判定。
 * 适配差异：
 *   - 原「小光块沿圆角周长走一圈」→ conic-gradient 拖尾光带 + 双层 mask(exclude) 只保留外圈那一圈，
 *     靠旋转渐变起始角推进（@property 注册角度，Chromium/WebView2 连续插值）；
 *   - 颜色 / 厚度 / 时长 / 圆角全部走 CSS 变量（--bb-color / --bb-size / --bb-duration / --bb-radius），
 *     明暗主题只吃主题令牌，不写死白/黑；
 *   - prefers-reduced-motion: reduce → 停动画，退化为静态细边；
 *   - 绝对定位 + pointer-events:none：不改父级布局、不挡点击、不遮内容，父元素需自行 position:relative。
 * 边界：不取数、不发事件、不增删父级节点。
 */
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    /** 是否点亮；false 时不渲染任何节点（避免空壳） */
    active?: boolean
    /** 圆角：默认 inherit（跟随父级 border-radius），也可传 var(--radius-lg, 12px) */
    radius?: string
    /** 光带厚度（px），默认 2；工具卡可降到 1.5 减小强度 */
    size?: number
    /** 光带颜色，默认 var(--accent)（明暗主题由主题令牌决定） */
    color?: string
    /** 绕行一周的秒数，默认 4 */
    duration?: number
  }>(),
  {
    active: true,
    radius: 'inherit',
    size: 2,
    color: 'var(--accent)',
    duration: 4
  }
)

/**
 * 只把「非 inherit」的圆角写进变量：CSS 侧用 var(--bb-radius, inherit) 兜底，
 * 这样默认就跟着父级圆角走，也允许调用方从外部用 --bb-radius 覆盖。
 */
const beam_style = computed<Record<string, string>>(() => {
  const size = Number.isFinite(props.size) ? Math.max(0.5, Number(props.size)) : 2
  const duration = Number.isFinite(props.duration) ? Math.max(0.5, Number(props.duration)) : 4
  const style: Record<string, string> = {
    '--bb-size': `${size}px`,
    '--bb-color': props.color,
    '--bb-duration': `${duration}s`
  }
  const radius = String(props.radius ?? '').trim()
  if (radius && radius !== 'inherit') style['--bb-radius'] = radius
  return style
})
</script>

<template>
  <span
    v-if="active"
    class="border-beam"
    :style="beam_style"
    aria-hidden="true"
    data-border-beam
  />
</template>

<style scoped>
/*
 * 角度属性注册：让 conic-gradient 的起始角可被 @keyframes 连续插值。
 * 不支持 @property 的浏览器里 var(--bb-angle, 0deg) 退化为静态光弧 —— 仍然是一条细光边，不会消失。
 */
@property --bb-angle {
  syntax: '<angle>';
  inherits: false;
  initial-value: 0deg;
}

.border-beam {
  position: absolute;
  inset: 0;
  padding: var(--bb-size, 2px);
  border-radius: var(--bb-radius, inherit);
  /* 纯装饰：不吃指针事件，也不占父级布局 */
  pointer-events: none;
  overflow: hidden;
  /* 双层遮罩相减：整框遮罩里挖掉内容框，只剩下 size 厚的一圈（即「边框」本身） */
  -webkit-mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  mask-composite: exclude;
  /* 两层背景：上层是一条拖尾光带（大半圈全透明，末段渐亮到峰值再收掉，宽卡上像一道掠过的光），
     下层是一圈极淡的同色底边 —— 让「运行中」在光带转到别处时也读得出来 */
  background:
    conic-gradient(
      from var(--bb-angle, 0deg),
      transparent 0turn,
      transparent 0.62turn,
      color-mix(in srgb, var(--bb-color, var(--accent)) 0%, transparent) 0.66turn,
      color-mix(in srgb, var(--bb-color, var(--accent)) 55%, transparent) 0.74turn,
      var(--bb-color, var(--accent)) 0.8turn,
      color-mix(in srgb, var(--bb-color, var(--accent)) 22%, transparent) 0.845turn,
      transparent 0.87turn
    ),
    linear-gradient(
      color-mix(in srgb, var(--bb-color, var(--accent)) 10%, transparent),
      color-mix(in srgb, var(--bb-color, var(--accent)) 10%, transparent)
    );
  animation: border-beam-sweep var(--bb-duration, 4s) linear infinite;
}

@keyframes border-beam-sweep {
  from {
    --bb-angle: 0deg;
  }
  to {
    --bb-angle: 360deg;
  }
}

/* 减少动态：停转，只留一圈静态细边（颜色同样取主题令牌） */
@media (prefers-reduced-motion: reduce) {
  .border-beam {
    animation: none;
    background: color-mix(in srgb, var(--bb-color, var(--accent)) 40%, transparent);
    opacity: 0.75;
  }
}
</style>