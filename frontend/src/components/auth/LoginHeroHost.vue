<script setup lang="ts">
/**
 * 登录页品牌侧栏的 Vue 薄壳（宽屏显示，窄屏隐藏）。
 */
import ReactIsland from '@/components/react/ReactIsland.vue'

const load_hero = () => import('@/react/beui-host/adapters/LoginHero')
const island_props = {}
</script>

<template>
  <ReactIsland :module="load_hero" :component-props="island_props" />
</template>
