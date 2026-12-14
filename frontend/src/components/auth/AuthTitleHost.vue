<script setup lang="ts">
/**
 * 登录页标题的 Vue 薄壳：模式切换时由 TextCascade 逐字换标题。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = defineProps<{ text: string }>()

const load_title = () => import('@/react/beui-host/adapters/AuthTitle')

const island_props = computed(() => ({ text: props.text }))
</script>

<template>
  <ReactIsland :module="load_title" :component-props="island_props" />
</template>
