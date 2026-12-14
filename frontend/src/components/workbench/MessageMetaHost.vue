<script setup lang="ts">
/**
 * 消息元信息的 Vue 薄壳：角色标识 + 时间 + 复制/已复制。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(
  defineProps<{
    role: 'user' | 'agent'
    time?: string
    copied?: boolean
    align?: 'left' | 'right'
  }>(),
  { time: '', copied: false, align: 'left' }
)
const emit = defineEmits<{ copy: [] }>()

const load_meta = () => import('@/react/beui-host/adapters/MessageMeta')

const island_props = computed(() => ({
  role: props.role,
  time: props.time,
  copied: props.copied,
  align: props.align,
  on_copy: () => emit('copy')
}))
</script>

<template>
  <ReactIsland :module="load_meta" :component-props="island_props" />
</template>
