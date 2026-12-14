<script setup lang="ts">
/**
 * 注册生日选择器的 Vue 薄壳：v-model + 稳定 React loader。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

const props = withDefaults(defineProps<{ modelValue?: string }>(), { modelValue: '' })
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const load_picker = () => import('@/react/beui-host/adapters/BirthdayPicker')

const island_props = computed(() => ({
  value: props.modelValue || null,
  onChange: (value: string | null) => emit('update:modelValue', value ?? '')
}))
</script>

<template>
  <ReactIsland :module="load_picker" :component-props="island_props" />
</template>
