<script setup lang="ts">
/**
 * 弧形下拉：执行 Agent / 权限模式等离散选项，交互与「选择模型」一致。
 *
 * 触发器沿用输入条胶囊样式；悬停或点击展开，内部是 beUI ArcPicker
 * （弯曲列表 + 括号框，滚动/拖拽即选中）。选项值由父级受控：
 * 子组件只发 change，父级不同意时值自然保持原样（如完全访问二次确认被取消）。
 */
import { onMounted, onScopeDispose, ref } from 'vue'
import ModelArcPickerHost, { type ModelArcOption } from './ModelArcPickerHost.vue'

const props = withDefaults(
  defineProps<{
    modelValue: string
    options: ModelArcOption[]
    /** 触发器上显示的文字 */
    label: string
    /** 弧形面板标题 / 无障碍名称 */
    aria_label?: string
    title?: string
    disabled?: boolean
    /** danger=完全访问这类高风险选项的警示色 */
    tone?: 'default' | 'danger'
    /** 面板相对触发器的对齐方向（靠右的触发器用 right，避免横向溢出） */
    align?: 'left' | 'right'
  }>(),
  {
    aria_label: '选择',
    title: '',
    disabled: false,
    tone: 'default',
    align: 'left'
  }
)
const emit = defineEmits<{ change: [value: string] }>()

const open = ref(false)
let open_timer: ReturnType<typeof setTimeout> | null = null
let close_timer: ReturnType<typeof setTimeout> | null = null

function clear_open_timer(): void {
  if (open_timer !== null) {
    clearTimeout(open_timer)
    open_timer = null
  }
}

function clear_close_timer(): void {
  if (close_timer !== null) {
    clearTimeout(close_timer)
    close_timer = null
  }
}

/** 悬停 120ms 展开（与模型面板同一节奏），避免划过就弹 */
function hover_in(): void {
  if (props.disabled) return
  clear_close_timer()
  if (open.value || open_timer !== null) return
  open_timer = setTimeout(() => {
    open_timer = null
    open.value = true
  }, 120)
}

/** 离开 220ms 再收起：留出从触发器移到面板的过桥时间 */
function hover_out(): void {
  clear_open_timer()
  clear_close_timer()
  close_timer = setTimeout(() => {
    close_timer = null
    open.value = false
  }, 220)
}

function toggle_menu(): void {
  if (props.disabled) return
  clear_open_timer()
  clear_close_timer()
  open.value = !open.value
}

function on_pick(value: string): void {
  open.value = false
  emit('change', value)
}

function close(): void {
  clear_open_timer()
  clear_close_timer()
  open.value = false
}

onMounted(() => document.addEventListener('click', close))
onScopeDispose(() => document.removeEventListener('click', close))
</script>

<template>
  <div
    class="arc-select"
    :class="{ 'is-danger': tone === 'danger', 'is-locked': disabled }"
    @mouseenter="hover_in"
    @mouseleave="hover_out"
    @click.stop
    @keydown.esc="close"
  >
    <button
      type="button"
      class="arc-select__btn"
      :disabled="disabled"
      :title="title"
      :aria-label="aria_label"
      :aria-expanded="open"
      @click.stop="toggle_menu"
    >
      <span class="arc-select__label">{{ label }}</span>
      <svg
        class="arc-select__chevron"
        width="12"
        height="12"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        aria-hidden="true"
      >
        <path d="m6 9 6 6 6-6" />
      </svg>
    </button>

    <div
      v-if="open"
      class="arc-select__pop"
      :class="`arc-select__pop--${align}`"
      @click.stop
      @mouseenter="hover_in"
    >
      <p class="arc-select__head">{{ aria_label }}</p>
      <ModelArcPickerHost
        :options="options"
        :value="modelValue"
        :aria_label="aria_label"
        :visible_count="Math.min(options.length, 5)"
        @change="on_pick"
      />
    </div>
  </div>
</template>

<style scoped>
.arc-select {
  position: relative;
  display: inline-flex;
  flex: none;
  white-space: nowrap;
}

/* 与模型选择触发器同一形态：32px 胶囊、透明底、hover 才出色 */
.arc-select__btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 32px;
  padding: 0 10px 0 12px;
  border: none;
  border-radius: var(--radius-pill, 999px);
  background: transparent;
  color: var(--text-2, #b4b4b4);
  font: inherit;
  font-size: 12.5px;
  cursor: pointer;
  max-width: 220px;
}
.arc-select__btn:hover:not(:disabled) {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
}
.arc-select__btn:disabled {
  cursor: not-allowed;
}
.arc-select__label {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  max-width: 140px;
}
.arc-select__chevron {
  flex: none;
  color: var(--text-3, #9b9b9b);
}

.arc-select.is-locked {
  opacity: 0.62;
}
.arc-select.is-danger .arc-select__btn {
  background: var(--st-error-tint, rgba(255, 90, 71, 0.16));
  color: var(--st-error, #ff5a47);
}
.arc-select.is-danger .arc-select__chevron {
  color: currentColor;
}

.arc-select__pop {
  position: absolute;
  bottom: calc(100% + 8px);
  z-index: 120;
  width: 300px;
  max-width: min(300px, calc(100vw - 24px));
  padding: 12px 12px 8px;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.12));
  border-radius: 14px;
  background: var(--surface, #1d1f25);
  box-shadow: 0 18px 48px rgba(0, 0, 0, 0.45);
  overflow: hidden;
}
.arc-select__pop--left {
  left: 0;
}
.arc-select__pop--right {
  right: 0;
}
.arc-select__head {
  margin: 0 0 8px;
  font-size: 12px;
  color: var(--text-3, #9b9b9b);
}

/* 窄屏与模型面板一致：贴底整宽，不再浮在触发器上方 */
@media (max-width: 640px) {
  .arc-select__pop {
    position: fixed;
    left: 12px;
    right: 12px;
    top: auto;
    bottom: calc(72px + env(safe-area-inset-bottom, 0px));
    width: auto;
    max-width: none;
    max-height: 60dvh;
    overflow: auto;
    border-radius: 16px;
  }
}
</style>
