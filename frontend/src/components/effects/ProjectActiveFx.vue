<script setup lang="ts">
/**
 * ProjectActiveFx · 项目行视觉层（border-beam + metal badge）
 *
 * 给项目树/项目选择器复用：active 行外圈一圈轻流光，当前项目右上角一个
 * 金属「当前」徽标。纯装饰，不接管点击、不改变项目状态；slot 内仍是调用方的
 * 项目行按钮，业务语义由项目树自己持有。
 */
import BorderBeam from '@/components/leibox/border-beam/BorderBeam.vue'
import MetalBadgeFx from '@/components/effects/MetalBadgeFx.vue'

withDefaults(
  defineProps<{
    active?: boolean
    current?: boolean
  }>(),
  {
    active: false,
    current: false
  }
)
</script>

<template>
  <div class="project-active-fx" :class="{ 'is-active': active }">
    <slot />
    <BorderBeam v-if="active" :size="1.5" :duration="6" />
    <span v-if="current && active" class="project-active-fx__badge">
      <MetalBadgeFx text="当前" />
    </span>
  </div>
</template>

<style scoped>
.project-active-fx {
  position: relative;
  min-width: 0;
  border-radius: var(--radius-md, 10px);
}

.project-active-fx__badge {
  position: absolute;
  top: 4px;
  right: 6px;
  z-index: 1;
  pointer-events: none;
}
</style>