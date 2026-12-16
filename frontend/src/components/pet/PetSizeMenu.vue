<script setup lang="ts">
/**
 * 本文件用途：浮窗右键形象后的「桌宠设置」菜单——尺寸档位（30% / 50% / 100%）
 *              + 两个开关（全屏免打扰 / 边缘吸附）。
 * 依据：P2 完成后用户裁决「把免打扰与吸附做成右键菜单设置项」。
 * 交互：role=menu + menuitemradio（尺寸）/ menuitemcheckbox（开关）；显式关闭按钮（✕，纯指针点击）；
 *       Esc 关闭；window capture pointerdown 在菜单外关闭。
 *       开关点击不关闭菜单（便于一次调多项），尺寸点击仍按原行为关闭。
 * 真壳可达性（PET-15）：浮窗建窗 focusable(false)（desktop/src-tauri/src/pet.rs:153，
 *       D41「不抢焦点」刻意设计），真壳里收不到键盘事件，Esc 分支仅浏览器态可用；
 *       pointerdown 只在窗口内有效，点在桌面（窗口外）收不到事件。
 *       因此头部 ✕ 按钮是真壳里唯一不依赖焦点、不依赖选中档位即可退出菜单的路径。
 * 边界：父级 .pet-window 是 pointer-events:none，故菜单自身必须显式 auto；
 *       位置由父级通过 left/top 传入，菜单只负责把自身矩形暴露给命中区上报。
 *       小档位窗口（30% = 156 逻辑高）下菜单会超出窗口，故限制为 100vh 内滚动。
 */
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import type { PetSizeRatio, Rect } from '@/components/pet/types'

const LEVELS: ReadonlyArray<{ ratio: PetSizeRatio; label: string }> = [
  { ratio: 0.3, label: '30%' },
  { ratio: 0.5, label: '50%' },
  { ratio: 1, label: '100%' }
]

/** 设置项：key 决定 emit 的事件名，label 是菜单文案，hint 用于悬停解释
 *  （菜单最窄只有 104px，标签必须短；完整语义放 title） */
const SETTINGS: ReadonlyArray<{ key: 'dnd' | 'snap'; label: string; hint: string }> = [
  { key: 'dnd', label: '免打扰', hint: '全屏应用在前台时自动收起桌宠' },
  { key: 'snap', label: '边缘吸附', hint: '松手后自动贴近屏幕工作区边缘' }
]

const props = withDefaults(
  defineProps<{ modelValue?: number; open?: boolean; dnd?: boolean; snap?: boolean }>(),
  { modelValue: 1, open: false, dnd: true, snap: true }
)

const emit = defineEmits<{
  'update:modelValue': [value: number]
  close: []
  'toggle-dnd': []
  'toggle-snap': []
}>()

const root = ref<HTMLDivElement | null>(null)
let listening = false

function on_keydown(e: KeyboardEvent): void {
  if (e.key !== 'Escape') return
  e.stopPropagation()
  emit('close')
}

/** 点在菜单外（含角色命中层、气泡、手柄）即关闭；点在桌面（窗口外）收不到事件，属真实限制 */
function on_pointerdown(e: PointerEvent): void {
  const el = root.value
  const t = e.target as Node | null
  if (el && t && el.contains(t)) return
  emit('close')
}

function attach(): void {
  if (listening) return
  listening = true
  window.addEventListener('keydown', on_keydown, true)
  window.addEventListener('pointerdown', on_pointerdown, true)
}

function detach(): void {
  if (!listening) return
  listening = false
  window.removeEventListener('keydown', on_keydown, true)
  window.removeEventListener('pointerdown', on_pointerdown, true)
}

watch(
  () => props.open,
  (on) => {
    if (on) void nextTick(attach)
    else detach()
  },
  { immediate: true }
)

onBeforeUnmount(detach)

function choose(ratio: PetSizeRatio): void {
  emit('update:modelValue', ratio)
  emit('close')
}

/** 开关项：不关菜单，允许连续切换两项 */
function toggle(key: 'dnd' | 'snap'): void {
  if (key === 'dnd') emit('toggle-dnd')
  else emit('toggle-snap')
}

/** 开关当前值（模板里按 key 取，避免两个 v-if 分支） */
function setting_on(key: 'dnd' | 'snap'): boolean {
  return key === 'dnd' ? props.dnd : props.snap
}

/** 与 SpeechBubble.vue 同写法：不可见/未布局（w/h<=0）返回 null，命中区只收有效矩形 */
function rect(): Rect | null {
  const el = root.value
  if (!el) return null
  const r = el.getBoundingClientRect()
  if (!r.width || !r.height) return null
  return {
    x: Math.round(r.left),
    y: Math.round(r.top),
    w: Math.round(r.width),
    h: Math.round(r.height)
  }
}

defineExpose({ rect })
</script>

<template>
  <div v-if="open" ref="root" class="pet-size" role="menu" aria-label="桌宠设置">
    <button
      type="button"
      class="pet-size__close"
      role="menuitem"
      aria-label="关闭设置菜单"
      @click="emit('close')"
    >✕</button>
    <button
      v-for="level in LEVELS"
      :key="level.ratio"
      type="button"
      class="pet-size__item"
      role="menuitemradio"
      :aria-checked="props.modelValue === level.ratio"
      @click="choose(level.ratio)"
    >
      <span class="pet-size__check" aria-hidden="true">{{ props.modelValue === level.ratio ? '✓' : '' }}</span>
      <span class="pet-size__label">{{ level.label }}</span>
    </button>

    <div class="pet-size__sep" role="separator" />
    <button
      v-for="item in SETTINGS"
      :key="item.key"
      type="button"
      class="pet-size__item"
      role="menuitemcheckbox"
      :aria-checked="setting_on(item.key)"
      :title="item.hint"
      @click="toggle(item.key)"
    >
      <span class="pet-size__check" aria-hidden="true">{{ setting_on(item.key) ? '✓' : '' }}</span>
      <span class="pet-size__label">{{ item.label }}</span>
    </button>
  </div>
</template>

<style scoped>
.pet-size {
  position: absolute;
  z-index: 12;
  display: grid;
  gap: 2px;
  min-width: 104px;
  padding: var(--sp-1, 4px);
  border: 0.5px solid color-mix(in srgb, var(--border) 90%, transparent);
  border-radius: var(--radius-lg);
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  box-shadow: 0 10px 28px color-mix(in srgb, #000 28%, transparent);
  backdrop-filter: blur(12px);
  pointer-events: auto;
  user-select: none;
  /* 30% 档浮窗只有 156 逻辑高，菜单（6 项）必须能在窗口内滚动，否则底部开关点不到 */
  max-height: calc(100vh - 8px);
  overflow-y: auto;
  scrollbar-width: thin;
}

.pet-size__sep {
  height: 1px;
  margin: 2px 6px;
  background: color-mix(in srgb, var(--border) 90%, transparent);
}

.pet-size__item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text);
  font-size: var(--fs-sm);
  line-height: 1.5;
  text-align: left;
  cursor: pointer;
}

/* 显式关闭入口（PET-15）：与 .pet-size__item 同族样式，纯指针点击生效；
   真壳无键盘焦点，Esc 不可达，本按钮是唯一不依赖焦点/档位的退出路径 */
.pet-size__close {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  padding: 4px 8px;
  border: 0;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text-2);
  font-size: var(--fs-sm);
  line-height: 1.5;
  cursor: pointer;
}

.pet-size__close:hover,
.pet-size__close:focus-visible {
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  color: var(--text);
}

.pet-size__item:hover,
.pet-size__item:focus-visible {
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}

.pet-size__item[aria-checked='true'] {
  color: var(--accent);
}

.pet-size__check {
  width: 1em;
  flex: none;
}

.pet-size__label {
  flex: 1;
}
</style>
