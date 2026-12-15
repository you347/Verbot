<script setup lang="ts">
/**
 * 右栏工作区的 Vue 侧薄壳（React 区域化 · 阶段 1）。
 *
 * 三件事：
 *   1. 把 Dashboard 传来的 props 透传给 React 的 WorkspaceZone；
 *   2. 把 React 回调转成 Vue emit（stop / retry / edit_plan / preview / close / open-insights）；
 *   3. 用 defineExpose 把 React 侧登记的命令转发出去，保证 Dashboard 里
 *      `workspace_ref.open_file(...)` 这类调用不破。
 *
 * 真正的界面与标签模型在 `src/react/zones/WorkspaceZone.tsx`。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
import {
  workspace_commands,
  type TerminalResultPayload
} from '@/react/host/workspaceController'
import type { OutputItem } from '@/api/resource'
import type { DiffLine } from '@/react/chat/types'
import type {
  WorkbenchMessage,
  WorkbenchStep,
  WorkbenchTaskHeader
} from './types'

const props = withDefaults(
  defineProps<{
    task?: WorkbenchTaskHeader | null
    steps?: WorkbenchStep[]
    outputs?: OutputItem[]
    outputs_error?: string
    stop_phase?: 'idle' | 'requested' | 'stopped' | 'failed'
    can_stop?: boolean
    can_retry?: boolean
    loading?: boolean
    messages?: WorkbenchMessage[]
    agent_id?: number | null
    workspace_path?: string
    /** 窄屏抽屉形态：宽度 100%、无左边框 */
    overlay?: boolean
    /** 是否展开；收起时弹回 0 宽（标签内容保留） */
    visible?: boolean
  }>(),
  {
    task: null,
    steps: () => [],
    outputs: () => [],
    outputs_error: '',
    stop_phase: 'idle',
    can_stop: false,
    can_retry: false,
    loading: false,
    messages: () => [],
    agent_id: null,
    workspace_path: '',
    overlay: false,
    visible: true
  }
)

const emit = defineEmits<{
  stop: []
  retry: []
  edit_plan: []
  preview: [output: OutputItem]
  close: []
  'open-insights': []
  /** 规格面板「用规格创建任务」→ 父级填入输入条 */
  use_spec: [text: string]
}>()

/** module loader 必须是稳定函数，避免 ReactIsland 重复 import */
const load_zone = () => import('@/react/zones/WorkspaceZone')

const island_props = computed(() => ({
  task: props.task,
  steps: props.steps,
  outputs: props.outputs,
  outputs_error: props.outputs_error,
  stop_phase: props.stop_phase,
  can_stop: props.can_stop,
  can_retry: props.can_retry,
  loading: props.loading,
  messages: props.messages,
  agent_id: props.agent_id,
  workspace_path: props.workspace_path,
  overlay: props.overlay,
  visible: props.visible,
  onStop: () => emit('stop'),
  onRetry: () => emit('retry'),
  onEdit_plan: () => emit('edit_plan'),
  onPreview: (output: OutputItem) => emit('preview', output),
  onClose: () => emit('close'),
  onOpenInsights: () => emit('open-insights'),
  onUseSpec: (text: string) => emit('use_spec', text)
}))

/**
 * React 区域挂载前命令总线为空：此时调用是安全的空操作。
 * 所有命令调用都发生在用户交互后（预览、消息链接、洞察快捷入口），不存在首屏丢失。
 */
defineExpose({
  open_task_tab: () => workspace_commands()?.open_task_tab(),
  open_files_tab: () => workspace_commands()?.open_files_tab(),
  open_changes_tab: () => workspace_commands()?.open_changes_tab(),
  open_terminal_tab: () => workspace_commands()?.open_terminal_tab(),
  open_sites_tab: () => workspace_commands()?.open_sites_tab(),
  open_side_chat: () => workspace_commands()?.open_side_chat(),
  open_spec: (seed?: string) => workspace_commands()?.open_spec(seed),
  open_browser: (url?: string) => workspace_commands()?.open_browser(url),
  open_file: (path: string, task_id?: number | null, line?: number) =>
    workspace_commands()?.open_file(path, task_id, line),
  open_diff: (path: string, language: string, lines: DiffLine[]) =>
    workspace_commands()?.open_diff(path, language, lines),
  open_terminal_result: (payload: TerminalResultPayload) =>
    workspace_commands()?.open_terminal_result(payload),
  open_output: (output: OutputItem) => workspace_commands()?.open_output(output),
  open_link: (url: string) => workspace_commands()?.open_link(url),
  open_workspace: () => workspace_commands()?.open_workspace()
})
</script>

<template>
  <ReactIsland :module="load_zone" :component-props="island_props" class="workspace-zone-host" />
</template>

<style scoped>
/* 两层包装都不参与布局：让 aside 直接成为 Dashboard 的 flex 子项，
   否则多出来的一层 div 会把固定宽度和 shrink-0 拦住。 */
.workspace-zone-host {
  display: contents;
}

.workspace-zone-host :deep(.vb-island) {
  display: contents;
}
</style>
