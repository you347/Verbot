<script setup lang="ts">
/**
 * 本文件用途：权限菜单（评审图格式）—— 触发器 + 向上展开的选项浮层。
 *
 * 形态：
 *   - 顶部标题「如何批准 Agent 的操作？」+「了解更多」；
 *   - 每项：图标 + 标题 + 说明 + 选中勾选；
 *   - 完全访问橙色警示；只读为真实支持的第四档；
 *   - locked=true 时只读展示当前任务实际权限，不提供修改入口（运行中/等待输入）。
 *
 * 安全约束：组件自身不做确认弹窗，选择只上抛 select，由 ComposerBar 统一做危险确认。
 */
import { computed, nextTick, onMounted, onScopeDispose, ref, watch } from 'vue'
import type { PermissionMode } from '@/api/task'
import {
  PERMISSION_OPTIONS,
  permission_label,
  type PermissionIcon
} from '@/utils/permission'

const props = withDefaults(
  defineProps<{
    modelValue: PermissionMode
    /** 当前任务未结束：只读展示实际权限，不可修改 */
    locked?: boolean
    /** 旧任务未记录权限模式时的诚实占位 */
    unknown?: boolean
  }>(),
  { locked: false, unknown: false }
)

const emit = defineEmits<{ select: [value: PermissionMode] }>()

const root_ref = ref<HTMLElement | null>(null)
const trigger_ref = ref<HTMLButtonElement | null>(null)
const pop_ref = ref<HTMLElement | null>(null)
const open = ref(false)
const help_open = ref(false)
/** fixed 定位（视口空间不足自动翻转/限高），避免被空态滚动容器裁剪 */
const pop_style = ref<Record<string, string>>({})

const current_option = computed(
  () => PERMISSION_OPTIONS.find((option) => option.value === props.modelValue) ?? null
)

const current_label = computed(() => {
  if (props.locked && props.unknown) return '未记录'
  return current_option.value?.label ?? permission_label(props.modelValue)
})

const is_danger = computed(
  () => !props.locked && props.modelValue === 'danger_full_access'
)

const trigger_title = computed(() => {
  if (props.locked) {
    return props.unknown
      ? '当前任务未记录权限模式（旧任务），按执行时默认策略处理；运行中不可修改'
      : `当前任务权限：${current_label.value}（由任务创建时确定，运行中不可修改；继续回答沿用此权限）`
  }
  return `本次任务权限：${current_label.value}（点击切换）`
})

function update_position(): void {
  const trigger = trigger_ref.value
  if (!trigger || !open.value || typeof window === 'undefined') return
  const rect = trigger.getBoundingClientRect()
  const vw = window.innerWidth
  const vh = window.innerHeight
  const width = Math.min(360, Math.max(200, vw - 24))
  const left = Math.max(12, Math.min(rect.right - width, vw - width - 12))
  const gap = 8
  const measured = pop_ref.value?.offsetHeight ?? 0
  const estimated = measured || 320
  const space_above = rect.top - gap - 8
  const space_below = vh - rect.bottom - gap - 8
  const place_above = space_above >= Math.min(estimated, 240) || space_above >= space_below
  if (place_above) {
    pop_style.value = {
      left: `${left}px`,
      bottom: `${Math.max(8, vh - rect.top + gap)}px`,
      width: `${width}px`,
      maxHeight: `${Math.max(160, Math.min(space_above, 420))}px`
    }
  } else {
    const top = rect.bottom + gap
    pop_style.value = {
      left: `${left}px`,
      top: `${top}px`,
      width: `${width}px`,
      maxHeight: `${Math.max(160, Math.min(space_below, 420))}px`
    }
  }
}

function on_viewport_change(event: Event): void {
  if (!open.value) return
  if (
    event.type === 'scroll' &&
    pop_ref.value &&
    event.target instanceof Node &&
    pop_ref.value.contains(event.target)
  ) {
    return
  }
  update_position()
}

function toggle(): void {
  if (props.locked) return
  open.value = !open.value
  if (open.value) {
    update_position()
    void nextTick(update_position)
  }
}

function close(restore_focus = false): void {
  open.value = false
  if (restore_focus) {
    // 关闭后把键盘焦点还给触发按钮，避免 Teleport 浮层消失后焦点丢到 body
    void nextTick(() => trigger_ref.value?.focus())
  }
}

function choose(value: PermissionMode): void {
  if (props.locked) return
  open.value = false
  emit('select', value)
  void nextTick(() => trigger_ref.value?.focus())
}

function close_on_document_click(event: MouseEvent): void {
  if (!open.value) return
  if (!(event.target instanceof Node)) return
  // 浮层已 Teleport 到 body：触发器与浮层内部点击都不应触发关闭
  if (root_ref.value?.contains(event.target) || pop_ref.value?.contains(event.target)) return
  close()
}

watch(open, (value) => {
  if (!value) {
    help_open.value = false
    window.removeEventListener('resize', on_viewport_change)
    window.removeEventListener('scroll', on_viewport_change, true)
    return
  }
  window.addEventListener('resize', on_viewport_change)
  window.addEventListener('scroll', on_viewport_change, true)
  void nextTick(update_position)
})

onMounted(() => document.addEventListener('click', close_on_document_click))
onScopeDispose(() => {
  document.removeEventListener('click', close_on_document_click)
  window.removeEventListener('resize', on_viewport_change)
  window.removeEventListener('scroll', on_viewport_change, true)
})

/** 图标路径（线性 SVG；不引入新依赖） */
const ICON_PATHS: Record<PermissionIcon, string[]> = {
  hand: [
    'M18 11V6a2 2 0 0 0-4 0v5',
    'M14 10V4a2 2 0 0 0-4 0v2',
    'M10 10.5V6a2 2 0 0 0-4 0v8',
    'M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6a2 2 0 0 1 2.83-2.82L7 15'
  ],
  bot: [
    'M12 8V4',
    'M12 2h.01',
    'M5 11a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2v5a4 4 0 0 1-4 4H9a4 4 0 0 1-4-4z',
    'M9 13h.01',
    'M15 13h.01',
    'M9 17h6'
  ],
  alert: ['M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z', 'M12 8v5', 'M12 16h.01'],
  eye: [
    'M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z',
    'M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z'
  ]
}
</script>

<template>
  <div
    ref="root_ref"
    class="perm-menu"
    :class="{ 'is-open': open, 'is-locked': locked }"
    @click.stop
    @keydown.esc="close(true)"
  >
    <button
      ref="trigger_ref"
      type="button"
      class="perm-trigger"
      :class="{ 'is-danger': is_danger, 'is-locked': locked }"
      :disabled="locked"
      :aria-expanded="open"
      aria-haspopup="menu"
      :aria-label="`权限模式：${current_label}`"
      :title="trigger_title"
      @click="toggle"
    >
      <svg
        v-if="locked"
        class="perm-trigger__lock"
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
        <rect x="5" y="11" width="14" height="10" rx="2" />
        <path d="M8 11V8a4 4 0 0 1 8 0v3" />
      </svg>
      <span class="perm-trigger__label">
        {{ locked ? `当前任务 · ${current_label}` : `本次任务 · ${current_label}` }}
      </span>
      <svg
        v-if="!locked"
        class="perm-trigger__chev"
        width="12"
        height="12"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="m6 9 6 6 6-6" />
      </svg>
    </button>

    <!--
      Teleport 到 body：fixed 定位不再受祖先动画/包含块影响（例如空态入场动画的
      transform 会让 fixed 相对祖先定位，导致菜单跑到窗口右上角/被裁切）。
    -->
    <Teleport to="body">
      <Transition name="perm-pop">
        <div
          v-if="open && !locked"
          ref="pop_ref"
          class="perm-pop"
          :style="pop_style"
          role="menu"
          aria-label="权限模式"
          @keydown.esc="close(true)"
        >
          <div class="perm-pop__head">
            <span>如何批准 Agent 的操作？</span>
            <button
              type="button"
              class="perm-pop__help-btn"
              :aria-expanded="help_open"
              @click="help_open = !help_open"
            >
              {{ help_open ? '收起说明' : '了解更多' }}
            </button>
          </div>

          <div v-if="help_open" class="perm-pop__help">
            <ul>
              <li>手动审批：写文件、执行命令等重要操作由你确认。</li>
              <li>自动审批：低风险操作自动通过，高风险或越界操作仍会询问你。</li>
              <li>完全访问：仅对本次新任务生效，不继承到后续任务或排队消息。</li>
              <li>只读：仅阅读与分析，不修改文件或执行命令。</li>
            </ul>
          </div>

          <div class="perm-list" role="none">
            <button
              v-for="option in PERMISSION_OPTIONS"
              :key="option.value"
              type="button"
              class="perm-opt"
              :class="{ 'is-danger': option.tone === 'danger', 'is-selected': option.value === modelValue }"
              role="menuitemradio"
              :aria-checked="option.value === modelValue"
              @click="choose(option.value)"
            >
              <span class="perm-opt__icon" aria-hidden="true">
                <svg
                  width="19"
                  height="19"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.7"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                >
                  <path v-for="(d, i) in ICON_PATHS[option.icon]" :key="i" :d="d" />
                </svg>
              </span>
              <span class="perm-opt__body">
                <span class="perm-opt__title">{{ option.label }}</span>
                <span class="perm-opt__desc">{{ option.description }}</span>
              </span>
              <svg
                v-if="option.value === modelValue"
                class="perm-opt__check"
                width="16"
                height="16"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="2.2"
                stroke-linecap="round"
                stroke-linejoin="round"
                aria-hidden="true"
              >
                <path d="m5 12 4.5 4.5L19 7" />
              </svg>
            </button>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<style scoped>
.perm-menu {
  position: relative;
  display: inline-flex;
  flex: none;
}

.perm-trigger {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  padding: 0 8px;
  border: 0;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  line-height: 18px;
  white-space: nowrap;
  cursor: pointer;
  transition:
    background 120ms var(--ease-out),
    color 120ms var(--ease-out);
}
.perm-trigger:hover:not(:disabled) {
  background: var(--surface-hover);
  color: var(--text);
}
.perm-trigger:focus-visible {
  outline: 2px solid var(--ring);
  outline-offset: 1px;
}
.perm-trigger:disabled {
  cursor: default;
  opacity: 0.86;
}
.perm-trigger.is-locked {
  color: var(--text-3);
}
.perm-trigger.is-danger {
  color: var(--st-waiting);
}
.perm-trigger.is-danger:hover:not(:disabled) {
  color: var(--st-waiting);
  background: var(--st-waiting-tint);
}
.perm-trigger__lock {
  flex: none;
}
.perm-trigger__label {
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 220px;
}
.perm-trigger__chev {
  flex: none;
  color: var(--text-3);
  transition: transform 140ms var(--ease-out);
}
.perm-menu.is-open .perm-trigger__chev {
  transform: rotate(180deg);
}

/* 选项浮层：对齐评审图（顶部说明 + 标题/描述 + 右侧勾选）；fixed 定位由 JS 避让视口 */
.perm-pop {
  position: fixed;
  z-index: 130;
  width: 360px;
  max-width: calc(100vw - 24px);
  padding: 10px 8px 8px;
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  background: var(--surface-elevated);
  box-shadow: var(--shadow-lg);
  color: var(--text);
  text-align: left;
  overflow-y: auto;
}
.perm-pop__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 4px 10px 8px;
  font-size: 13px;
  line-height: 20px;
  color: var(--text-2);
}
.perm-pop__help-btn {
  flex: none;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  line-height: 18px;
  text-decoration: underline;
  text-underline-offset: 3px;
  cursor: pointer;
}
.perm-pop__help-btn:hover {
  color: var(--text);
}
.perm-pop__help {
  margin: 0 8px 8px;
  padding: 8px 10px;
  border-radius: var(--radius-md);
  background: var(--surface-2);
  font-size: 12px;
  line-height: 18px;
  color: var(--text-2);
}
.perm-pop__help ul {
  margin: 0;
  padding-left: 16px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.perm-pop__help li {
  margin: 0;
}

.perm-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.perm-opt {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 54px;
  padding: 8px 10px;
  border: 0;
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text);
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 120ms var(--ease-out);
}
.perm-opt:hover,
.perm-opt:focus-visible {
  background: var(--surface-hover);
  outline: none;
}
.perm-opt:focus-visible {
  box-shadow: inset 0 0 0 1px var(--brand);
}
.perm-opt__icon {
  flex: none;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  color: var(--text-2);
}
.perm-opt__body {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.perm-opt__title {
  font-size: 14px;
  font-weight: var(--fw-medium);
  line-height: 20px;
  color: var(--text);
}
.perm-opt__desc {
  font-size: 12px;
  line-height: 18px;
  color: var(--text-3);
}
.perm-opt__check {
  flex: none;
  color: var(--st-done);
}
.perm-opt.is-danger .perm-opt__icon,
.perm-opt.is-danger .perm-opt__title {
  color: var(--st-waiting);
}
.perm-opt.is-danger .perm-opt__desc {
  color: color-mix(in srgb, var(--st-waiting) 80%, var(--text-3));
}

.perm-pop-enter-active,
.perm-pop-leave-active {
  transition:
    opacity 140ms var(--ease-out),
    transform 140ms var(--ease-out);
}
.perm-pop-enter-from,
.perm-pop-leave-to {
  opacity: 0;
  transform: translateY(4px);
}

@media (prefers-reduced-motion: reduce) {
  .perm-trigger,
  .perm-trigger__chev,
  .perm-opt,
  .perm-pop-enter-active,
  .perm-pop-leave-active {
    transition: none;
  }
}
</style>
