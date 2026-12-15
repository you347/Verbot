<script setup lang="ts">
/**
 * 助手消息正文的 Vue 薄壳：把 GFM / 文件 chip / 终端 / Diff / 产物折叠栏交给 React 渲染，
 * 事件回传给父组件，由 Dashboard 统一驱动右侧面板。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
import type { ArtifactFile, DiffLine } from '@/react/chat/types'
import type { TerminalOpenPayload } from '@/react/chat/MessageContent'

const props = withDefaults(
  defineProps<{
    content: string
    metadata?: Record<string, unknown>
    streaming?: boolean
    /** 任务变更接口按 task_id 映射出的产物文件（后端真实增删行数） */
    changes_artifacts?: ArtifactFile[]
  }>(),
  { metadata: undefined, streaming: false, changes_artifacts: undefined }
)

const emit = defineEmits<{
  'open-link': [url: string]
  'open-file': [path: string, line?: number]
  'open-diff': [path: string, language: string, lines: DiffLine[]]
  'open-terminal': [payload: TerminalOpenPayload]
}>()

const load_content = () => import('@/react/chat/MessageContent')

const island_props = computed(() => ({
  content: props.content,
  metadata: props.metadata,
  streaming: props.streaming,
  changes_artifacts: props.changes_artifacts,
  on_open_link: (url: string) => emit('open-link', url),
  on_open_file: (path: string, line?: number) => emit('open-file', path, line),
  on_open_diff: (path: string, language: string, lines: DiffLine[]) =>
    emit('open-diff', path, language, lines),
  on_open_terminal: (payload: TerminalOpenPayload) => emit('open-terminal', payload)
}))
</script>

<template>
  <ReactIsland :module="load_content" :component-props="island_props" />
</template>
