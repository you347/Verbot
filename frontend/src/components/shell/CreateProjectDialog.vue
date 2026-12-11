<script setup lang="ts">
/**
 * 本文件用途：创建本地项目弹窗（参考图1）。
 * 依据契约：POST /api/v1/projects（name + workspace_path）。
 * 说明：文件夹通过既有 WorkspacePicker（GET /files/browse）逐级选择；
 *       选择后自动用文件夹名填充项目名（用户可改）。
 */
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useProjectStore } from '@/stores/project'
import type { ProjectItem } from '@/api/projects'
import WorkspacePicker from '@/components/WorkspacePicker.vue'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  created: [project: ProjectItem]
}>()

const project_store = useProjectStore()

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value)
})

const name = ref('')
const workspace_path = ref('')
const saving = ref(false)
/** 打开目录树的初始路径（用户已选过时从父级开始） */
const picker_initial = ref('')
const picker_open = ref(false)

const can_submit = computed(
  () => name.value.trim().length > 0 && workspace_path.value.trim().length > 0 && !saving.value
)

watch(visible, (open) => {
  if (open) {
    name.value = ''
    workspace_path.value = ''
    picker_initial.value = ''
  }
})

/** 选择文件夹：回填路径，名称空时自动取最后一段 */
function on_folder_selected(path: string): void {
  workspace_path.value = path
  picker_open.value = false
  if (!name.value.trim()) {
    const parts = path.replace(/\\/g, '/').split('/').filter(Boolean)
    name.value = parts[parts.length - 1] ?? ''
  }
}

async function submit(): Promise<void> {
  if (!can_submit.value) return
  saving.value = true
  try {
    const project = await project_store.create({
      name: name.value.trim(),
      workspace_path: workspace_path.value.trim()
    })
    ElMessage.success(`项目「${project.name}」已创建`)
    visible.value = false
    emit('created', project)
  } catch (error) {
    ElMessage.error(error instanceof Error ? error.message : '创建项目失败')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    title="创建本地项目"
    width="520px"
    append-to-body
    :close-on-click-modal="!saving"
  >
    <div class="cp">
      <label class="cp__label">名称</label>
      <el-input v-model="name" maxlength="100" placeholder="输入项目名称" clearable>
        <template #prefix>
          <AppIcon name="folder" :size="16" />
        </template>
      </el-input>

      <label class="cp__label">文件夹</label>
      <div class="cp__folder">
        <button type="button" class="cp__folder-btn" @click="picker_open = true">
          <AppIcon name="folder" :size="28" />
          <b>{{ workspace_path ? '更换本地文件夹' : '添加本地文件夹' }}</b>
          <span>将文件夹内容用作项目上下文</span>
        </button>
        <p v-if="workspace_path" class="cp__path" :title="workspace_path">
          {{ workspace_path }}
        </p>
      </div>
    </div>

    <template #footer>
      <el-button :disabled="saving" @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" :disabled="!can_submit" @click="submit">
        创建项目
      </el-button>
    </template>

    <WorkspacePicker
      v-model="picker_open"
      :initial-path="picker_initial"
      @select="on_folder_selected"
    />
  </el-dialog>
</template>

<style scoped>
.cp {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.cp__label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-1, #e6e8ee);
}
.cp__folder {
  border: 1px solid var(--line, rgba(255, 255, 255, 0.12));
  border-radius: 10px;
  padding: 18px;
  background: var(--bg-2, rgba(255, 255, 255, 0.02));
}
.cp__folder-btn {
  width: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 14px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: inherit;
  cursor: pointer;
}
.cp__folder-btn:hover {
  background: var(--bg-hover, rgba(255, 255, 255, 0.05));
}
.cp__folder-btn b {
  font-size: 14px;
  font-weight: 600;
}
.cp__folder-btn span {
  font-size: 12px;
  color: var(--text-3, #9aa0ae);
}
.cp__path {
  margin: 8px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: var(--bg-1, rgba(0, 0, 0, 0.2));
  font-size: 12px;
  color: var(--text-2, #c3c7d1);
  word-break: break-all;
}
</style>
