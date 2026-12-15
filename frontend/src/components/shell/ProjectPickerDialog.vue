<script setup lang="ts">
/**
 * 本文件用途：新建任务前选择项目（工作区由项目派生）。
 * 依据：需求「直接新建任务，工作区从创建的项目里选取」。
 * 说明：列出可执行项目；未选项目不能开始；支持内联新建项目。
 */
import { computed, ref, watch } from 'vue'
import { useProjectStore } from '@/stores/project'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  picked: [project_id: number]
  create: []
}>()

const project_store = useProjectStore()
const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value)
})

const active_id = ref<number | null>(null)

watch(visible, async (open) => {
  if (!open) return
  active_id.value = project_store.selected_project_id
  await project_store.load(false, true).catch(() => undefined)
})

function pick(): void {
  if (active_id.value == null) return
  project_store.select(active_id.value)
  visible.value = false
  emit('picked', active_id.value)
}
</script>

<template>
  <el-dialog v-model="visible" title="选择项目" width="480px" append-to-body>
    <p class="pp__hint">任务会在所选项目的工作区里执行；工作区由项目决定。</p>

    <div v-if="project_store.task_projects.length" class="pp__list">
      <button
        v-for="project in project_store.task_projects"
        :key="project.id"
        type="button"
        class="pp__row"
        :class="{ 'is-active': active_id === project.id }"
        @click="active_id = project.id"
        @dblclick="pick"
      >
        <AppIcon name="folder" :size="18" />
        <span class="pp__name">{{ project.name }}</span>
        <span class="pp__path" :title="project.workspace_path">{{ project.workspace_path }}</span>
        <span class="pp__count">{{ project.session_count }}</span>
      </button>
    </div>
    <p v-else class="pp__empty">还没有项目。先创建一个本地项目，再用它作为任务工作区。</p>

    <template #footer>
      <el-button text @click="emit('create')">
        <AppIcon name="plus" :size="14" />
        新建项目
      </el-button>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :disabled="active_id == null" @click="pick">开始</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.pp__hint {
  margin: 0 0 12px;
  font-size: 12px;
  color: var(--text-3, #9aa0ae);
}
.pp__list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 320px;
  overflow: auto;
}
.pp__row {
  display: grid;
  grid-template-columns: 20px minmax(0, auto) minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: 10px;
  background: transparent;
  color: inherit;
  cursor: pointer;
  text-align: left;
}
.pp__row:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.05));
}
.pp__row.is-active {
  border-color: color-mix(in srgb, var(--vb-cyan) 42%, transparent);
  background: var(--vb-cyan-tint);
}
.pp__name {
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
}
.pp__path {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  color: var(--text-3, #9aa0ae);
}
.pp__count {
  font-size: 12px;
  color: var(--text-3, #9aa0ae);
}
.pp__empty {
  margin: 0;
  padding: 24px 0;
  text-align: center;
  font-size: 13px;
  color: var(--text-3, #9aa0ae);
}
</style>
