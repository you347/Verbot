<script setup lang="ts">
/**
 * 本文件用途：Composer 输入框下方常驻元信息行（P3 Composer 拆分第一批）。
 * 左：工作区 chip / 手动路径输入；右：Plan 只读提示 / 权限菜单。
 *
 * 纯展示 + 局部编辑态 UI：不取数、不直接调用后端；路径解析、原生目录选择、
 * 权限确认等业务动作全部由 ComposerBar 通过事件处理（保持单一逻辑归属）。
 */
import { nextTick, ref, watch } from 'vue'
import type { PermissionMode } from '@/api/task'
import { DEFAULT_WORKSPACE_LABEL } from '@/api/workspace'
import PermissionMenu from '@/components/workbench/PermissionMenu.vue'

const props = defineProps<{
  /** 当前工作区（已解析的 canonical 路径；空=默认工作区） */
  workspace_path: string
  /** chip 展示文本（父级按叶子名/默认工作区计算） */
  workspace_chip_text: string
  /** 会话已确定工作区：锁定不可改选 */
  locked_workspace: boolean
  /** 工作区内联编辑态 */
  ws_editing: boolean
  /** 权限菜单展示值（运行中只读展示当前任务真实权限） */
  permission_menu_value: PermissionMode
  /** 当前任务未结束：权限只读 */
  permission_locked: boolean
  /** 运行中但后端未返回权限值 */
  permission_unknown: boolean
}>()

/** 工作区草稿 + 模式（v-model 由 ComposerBar 持有） */
const ws_draft = defineModel<string>('ws_draft', { required: true })
const mode = defineModel<'plan' | 'goal'>('mode', { required: true })

const emit = defineEmits<{
  /** 点击工作区 chip（父级决定原生目录选择器或目录树） */
  'pick-workspace': []
  /** 点击手动编辑工作区路径 */
  'start-edit-ws': []
  /** 手动编辑提交（blur / Enter） */
  'commit-ws': []
  /** 手动编辑按键（父级处理 IME 选字守卫 + Enter 提交） */
  'ws-keydown': [event: KeyboardEvent]
  /** 选择权限模式（父级走 apply_permission_choice 确认） */
  'permission-pick': [value: PermissionMode]
}>()

const ws_input = ref<HTMLInputElement | null>(null)

/** 进入编辑态后聚焦并全选，便于直接补全绝对路径 */
watch(
  () => props.ws_editing,
  (editing) => {
    if (!editing) return
    void nextTick(() => {
      ws_input.value?.focus()
      ws_input.value?.select()
    })
  }
)

function on_ws_keydown(event: KeyboardEvent): void {
  emit('ws-keydown', event)
}

function on_ws_blur(): void {
  emit('commit-ws')
}

function on_permission_select(value: PermissionMode): void {
  emit('permission-pick', value)
}

function switch_to_goal(): void {
  mode.value = 'goal'
}
</script>

<template>
  <div class="composer__meta" data-composer-meta>
    <div class="composer__ws">
      <template v-if="props.ws_editing">
        <input
          ref="ws_input"
          v-model="ws_draft"
          class="ws-chip__input"
          type="text"
          placeholder="输入工作区绝对路径…"
          aria-label="工作区路径"
          spellcheck="false"
          @keydown="on_ws_keydown"
          @blur="on_ws_blur"
        />
      </template>
      <template v-else>
        <button
          type="button"
          class="ws-chip"
          :class="{ 'is-default': !props.workspace_path, 'is-locked': props.locked_workspace }"
          :disabled="props.locked_workspace"
          :title="
            props.locked_workspace
              ? '工作区已随会话锁定'
              : props.workspace_path || DEFAULT_WORKSPACE_LABEL
          "
          @click="emit('pick-workspace')"
        >
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z" />
          </svg>
          <span class="ws-chip__label">{{ props.workspace_chip_text }}</span>
        </button>
        <button
          v-if="!props.locked_workspace && props.workspace_path"
          type="button"
          class="ws-chip__edit"
          title="手动输入工作区路径"
          aria-label="手动输入工作区路径"
          @click="emit('start-edit-ws')"
        >
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
            stroke-linecap="round"
            stroke-linejoin="round"
            aria-hidden="true"
          >
            <path d="M4 20h4L19 9l-4-4L4 16v4z" />
            <path d="m13.5 6.5 4 4" />
          </svg>
        </button>
      </template>
    </div>

    <div class="composer__meta-right">
      <!-- 任务默认直接执行（goal）；选中 Plan 时提示只读，并可一键切回 -->
      <button
        v-if="mode === 'plan'"
        type="button"
        class="plan-chip"
        title="Plan 模式：只读调研 + 计划 + 提问，不执行写操作；点击切回直接执行"
        @click="switch_to_goal"
      >
        <span class="plan-chip__dot" aria-hidden="true" />
        Plan 只读
        <span class="plan-chip__x" aria-hidden="true">×</span>
      </button>

      <!-- 权限模式：评审图格式菜单；运行中只读展示当前任务实际权限 -->
      <PermissionMenu
        :model-value="props.permission_menu_value"
        :locked="props.permission_locked"
        :unknown="props.permission_unknown"
        @select="on_permission_select"
      />
    </div>
  </div>
</template>

<style scoped>
/* Plan 模式提示：只读调研 + 计划 + 提问；点击切回默认执行 */
.plan-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-pill, 999px);
  background: var(--surface-2);
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  white-space: nowrap;
  cursor: pointer;
  transition: background 120ms ease, color 120ms ease;
}
.plan-chip:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.plan-chip__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--st-waiting);
}
.plan-chip__x {
  color: var(--text-4);
}

/* 输入框下方常驻元信息行：工作区（左）· Plan / 权限（右） */
.composer__meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 28px;
  margin-top: 8px;
  padding: 0 4px;
}
.composer__ws {
  display: flex;
  align-items: center;
  gap: 2px;
  min-width: 0;
}
.ws-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: min(320px, 46vw);
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  line-height: 18px;
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.ws-chip:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}
.ws-chip.is-default {
  color: var(--text-3);
}
.ws-chip:disabled {
  cursor: default;
  opacity: 0.72;
}
.ws-chip svg {
  flex: none;
}
.ws-chip__label {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}
.ws-chip__edit {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 24px;
  height: 24px;
  padding: 0;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-3);
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.ws-chip__edit:hover {
  background: var(--surface-hover);
  color: var(--text);
}
.ws-chip__input {
  width: 260px;
  max-width: 46vw;
  height: 28px;
  padding: 0 8px;
  border: 1px solid var(--border-accent);
  border-radius: var(--radius-sm);
  background: var(--surface);
  color: var(--text);
  font: inherit;
  font-size: 12px;
  outline: none;
  box-shadow: 0 0 0 2px color-mix(in srgb, var(--brand) 14%, transparent);
}
.composer__meta-right {
  display: flex;
  align-items: center;
  gap: 2px;
  flex: none;
}
.composer__meta :deep(.arc-select__btn) {
  height: 28px;
  padding: 0 8px;
  border-radius: var(--radius-sm);
  color: var(--text-2);
  font-size: 12px;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.composer__meta :deep(.arc-select__btn:hover:not(:disabled)) {
  background: var(--surface-hover);
  color: var(--text);
}
.composer__meta :deep(.arc-select__chevron) {
  color: var(--text-3);
}
.composer__meta :deep(.arc-select.is-danger .arc-select__btn) {
  background: var(--st-error-tint);
  color: var(--st-error);
}

/* v3 收敛：28px 扁平 chip（覆盖早期胶囊样式） */
.plan-chip {
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--st-waiting);
  font-size: 12px;
  gap: 4px;
  transition: background 120ms var(--ease-out);
}
.plan-chip:hover {
  background: var(--st-waiting-tint);
  color: var(--st-waiting);
}
.plan-chip__x {
  color: var(--text-3);
}

/* 窄屏 / 触屏：保证 36–44px 热区与元信息行可换行 */
@media (max-width: 640px) {
  .composer__meta {
    flex-wrap: wrap;
  }
  .ws-chip__input {
    width: 200px;
  }
}
@media (max-width: 767px), (pointer: coarse) {
  .composer__meta :deep(.arc-select__btn),
  .composer__meta :deep(.perm-trigger),
  .ws-chip,
  .plan-chip {
    height: 40px;
  }
}
</style>
