<script setup lang="ts">
/**
 * 空态主行动按钮的 Vue 薄壳：点击语义与普通 button 一致。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{ label: string; disabled?: boolean }>(),
  { disabled: false }
)
const emit = defineEmits<{ click: [] }>()

const load_cta = () => import('@/react/beui-host/adapters/ExpandingCta')

const island_props = computed(() => ({
  label: props.label,
  disabled: props.disabled,
  on_click: () => emit('click')
}))
</script>

<template>
  <ReactIsland :module="load_cta" :component-props="island_props" />
</template>
