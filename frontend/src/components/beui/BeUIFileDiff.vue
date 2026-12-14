<script setup lang="ts">
/**
 * 版本差异 → beUI FileDiff（React 岛）。
 *
 * 行数据由 `utils/diff` 产出，字段名在本组件里改形，模板侧不需要关心 beUI 的类型。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

type BeUILanguage = 'bash' | 'diff' | 'json' | 'text' | 'tsx' | 'typescript'

interface DiffRowInput {
  kind: 'same' | 'add' | 'del'
  left_no: number | null
  right_no: number | null
  text: string
}

const props = withDefaults(
  defineProps<{
    file: string
    rows: DiffRowInput[]
    language?: BeUILanguage
    copyText?: string
  }>(),
  { language: 'text', copyText: '' }
)

const emit = defineEmits<{ error: [unknown] }>()

const load_diff = () => import('@/react/beui-host/adapters/DiffView')

const island_props = computed(() => ({
  file: props.file,
  rows: props.rows,
  language: props.language,
  copyText: props.copyText || undefined
}))
</script>

<template>
  <ReactIsland
    :module="load_diff"
    :component-props="island_props"
    class="beui-diff"
    @error="emit('error', $event)"
  />
</template>

<style scoped>
.beui-diff {
  display: block;
  width: 100%;
}
</style>
