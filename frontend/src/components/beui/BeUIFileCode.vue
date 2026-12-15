<script setup lang="ts">
/**
 * 文本/代码文件内容 → beUI CodeBlock（React 岛）。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'

/** beUI 只内置这 6 种语法；其余扩展名收敛到 text，避免 shiki 找不到 grammar。 */
type BeUILanguage = 'bash' | 'diff' | 'json' | 'text' | 'tsx' | 'typescript'

const props = withDefaults(
  defineProps<{
    code: string
    filename: string
    language?: BeUILanguage
    truncated?: boolean
    /** 定位行（1-based），着色并滚到可视区 */
    highlightLine?: number
  }>(),
  { language: 'text', truncated: false, highlightLine: 0 }
)

const emit = defineEmits<{ error: [unknown] }>()

const load_code = () => import('@/react/beui-host/adapters/FileCode')

const island_props = computed(() => ({
  code: props.code,
  filename: props.filename,
  language: props.language,
  truncated: props.truncated,
  highlightLine: props.highlightLine || undefined
}))
</script>

<template>
  <ReactIsland
    :module="load_code"
    :component-props="island_props"
    class="beui-file-code"
    @error="emit('error', $event)"
  />
</template>

<style scoped>
.beui-file-code {
  display: block;
  width: 100%;
}
</style>
