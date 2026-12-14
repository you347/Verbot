<script setup lang="ts">
/**
 * 「发送即跳过提问」确认框的 Vue 薄壳。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(defineProps<{ open?: boolean }>(), { open: false })
const emit = defineEmits<{
  cancel: []
  confirm: [remember: boolean]
}>()

const load_confirm = () => import('@/react/beui-host/adapters/ClarifySkipConfirm')

const island_props = computed(() => ({
  open: props.open,
  on_cancel: () => emit('cancel'),
  on_confirm: (remember: boolean) => emit('confirm', remember)
}))
</script>

<template>
  <ReactIsland :module="load_confirm" :component-props="island_props" />
</template>
