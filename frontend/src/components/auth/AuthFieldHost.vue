<script setup lang="ts">
/**
 * 登录 / 注册字段的 Vue 薄壳：v-model + 右侧动作事件，转发给 beUI Input 适配器。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
import type { AuthFieldIcon } from '@/react/beui-host/adapters/AuthField'

const props = withDefaults(
  defineProps<{
    id: string
    label: string
    modelValue?: string
    type?: 'text' | 'password' | 'tel' | 'email'
    icon?: AuthFieldIcon
    autocomplete?: string
    maxlength?: number
    inputmode?: 'text' | 'numeric' | 'tel' | 'email'
    placeholder?: string
    error?: string
    success?: boolean
    right?: 'none' | 'password' | 'send'
    revealed?: boolean
    send_label?: string
    send_seconds?: number
    send_disabled?: boolean
  }>(),
  {
    modelValue: '',
    type: 'text',
    icon: undefined,
    autocomplete: undefined,
    maxlength: undefined,
    inputmode: undefined,
    placeholder: undefined,
    error: '',
    success: false,
    right: 'none',
    revealed: false,
    send_label: '发送验证码',
    send_seconds: 0,
    send_disabled: false
  }
)

const emit = defineEmits<{
  'update:modelValue': [value: string]
  'right-click': []
}>()

const load_field = () => import('@/react/beui-host/adapters/AuthField')

const island_props = computed(() => ({
  id: props.id,
  label: props.label,
  value: props.modelValue,
  type: props.type,
  icon: props.icon,
  autocomplete: props.autocomplete,
  maxlength: props.maxlength,
  inputmode: props.inputmode,
  placeholder: props.placeholder,
  error: props.error,
  success: props.success,
  right: props.right,
  revealed: props.revealed,
  send_label: props.send_label,
  send_seconds: props.send_seconds,
  send_disabled: props.send_disabled,
  on_change: (value: string) => emit('update:modelValue', value),
  on_right_click: () => emit('right-click')
}))
</script>

<template>
  <ReactIsland :module="load_field" :component-props="island_props" />
</template>
