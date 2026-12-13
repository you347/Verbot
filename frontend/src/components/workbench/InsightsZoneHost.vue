<script setup lang="ts">
/**
 * 洞察侧栏的 Vue 侧薄壳（React 区域化 · 阶段 0）。
 *
 * 只做三件事：把 props 透传、把 React 回调转成 Vue emit、挂载 React 根。
 * 真正的界面在 `src/react/zones/InsightsZone.tsx`，内部直接用 beUI 原生组件组合，
 * 不再经过逐组件包装。
 */
import { computed } from 'vue'
import ReactIsland from '@/components/react/ReactIsland.vue'
import type {
  WorkbenchStep,
  WorkbenchTaskCard,
  WorkbenchTaskHeader
} from './types'

type InsightsTabKind =
  | 'task'
  | 'files'
  | 'browser'
  | 'sidechat'
  | 'changes'
  | 'terminal'
  | 'sites'

const props = withDefaults(
  defineProps<{
    /** 整个右栏是否启用（右栏工作区收起时一起弹回 0 宽） */
    enabled?: boolean
    visible: boolean
    task?: WorkbenchTaskHeader | null
    session_tasks?: WorkbenchTaskCard[]
    steps?: WorkbenchStep[]
    workspace_path?: string
    agent_id?: number | null
    outputs_count?: number
    round_count?: number
  }>(),
  {
    enabled: true,
    task: null,
    session_tasks: () => [],
    steps: () => [],
    workspace_path: '',
    agent_id: null,
    outputs_count: 0,
    round_count: 0
  }
)

const emit = defineEmits<{
  open: []
  close: []
  'new-task': []
  'select-task': [task_id: number]
  'open-tab': [kind: InsightsTabKind]
  'open-workspace': []
}>()

/** module loader 必须是稳定函数，避免 ReactIsland 重复 import */
const load_zone = () => import('@/react/zones/InsightsZone')

const island_props = computed(() => ({
  enabled: props.enabled,
  visible: props.visible,
  task: props.task,
  session_tasks: props.session_tasks,
  steps: props.steps,
  workspace_path: props.workspace_path,
  agent_id: props.agent_id,
  outputs_count: props.outputs_count,
  round_count: props.round_count,
  onOpen: () => emit('open'),
  onClose: () => emit('close'),
  onNewTask: () => emit('new-task'),
  onSelectTask: (task_id: number) => emit('select-task', task_id),
  onOpenTab: (kind: InsightsTabKind) => emit('open-tab', kind),
  onOpenWorkspace: () => emit('open-workspace')
}))
</script>

<template>
  <ReactIsland :module="load_zone" :component-props="island_props" class="insights-zone-host" />
</template>

<style scoped>
/* 两层包装都不参与布局：让 aside 直接成为 Dashboard 的 flex 子项，
   否则多出来的一层 div 会把固定宽度和 shrink-0 拦住。 */
.insights-zone-host {
  display: contents;
}

.insights-zone-host :deep(.vb-island) {
  display: contents;
}
</style>
