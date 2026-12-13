<script setup lang="ts">
/**
 * 来源声明（必须保留）：视觉参考 LeiBox「soft-action-wheel」/ withAnimationUI
 *   原组件形态：纯 Vue 弹簧环形菜单（6 个动作、顺时针错峰收拢/散开，960×960 画布、固定英文图标）。
 *   版权归 LeiBox / 原组件作者所有。
 * 本文件用途：把上述环形菜单适配为工作台空态的「快捷操作轮」（轻量版，不引入原引擎与任何依赖）。
 * 适配差异：
 *   - 960×960 画布 → 148×148 紧凑舞台；固定英文图标 → 复用 AppIcon（plus/search/sliders/sparkle/clock/mic）；
 *   - 原弹簧引擎 → CSS transition + 逐项 transition-delay：展开顺时针错峰 42ms，收拢逆序 24ms；
 *   - prefers-reduced-motion 下取消位移与错峰，只做瞬时显隐；
 *   - 自包含：不取数、不发请求，只 emit('select', key) 交由宿主处理。
 * 无障碍：触发钮 aria-expanded / aria-haspopup，动作区 role="menu" + 动作 role="menuitem"；
 *   Esc 关闭并回焦触发钮、点击外部/焦点移出关闭、方向键 + Home/End 在动作间移动、Enter/Space 原生触发。
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import AppIcon from '@/components/shell/AppIcon.vue'
import type { IconName } from '@/components/shell/icons'

/** 单个快捷动作 */
interface QuickActionItem {
  /** 动作标识（emit select 的载荷） */
  key: string
  /** 动作名（视觉隐藏的可读文本 + title） */
  label: string
  /** 复用 AppIcon 的图标名 */
  icon: IconName
}

const props = withDefaults(
  defineProps<{
    /** 动作列表；默认内置 6 项（新建/聚焦输入、搜索、工具、智能体、定时、语音） */
    items?: QuickActionItem[]
  }>(),
  {
    items: (): QuickActionItem[] => [
      { key: 'focus', label: '新建 / 聚焦输入', icon: 'plus' },
      { key: 'search', label: '全局搜索', icon: 'search' },
      { key: 'tools', label: '工具中心', icon: 'sliders' },
      { key: 'agents', label: '智能体', icon: 'sparkle' },
      { key: 'schedules', label: '定时任务', icon: 'clock' },
      { key: 'voice', label: '语音助手', icon: 'mic' }
    ]
  }
)

const emit = defineEmits<{ select: [key: string] }>()

/** 环形半径（px）：与样式里的舞台边长 148px 对应（18 + 20 = 73 ≤ 74） */
const RING_RADIUS = 53
/** 画布中心作为 0° 基准：首项在正上方，按 360/n 顺时针分布 */
const START_ANGLE = -90
/** 展开/收拢的错峰步长（ms） */
const STAGGER_OPEN = 42
const STAGGER_CLOSE = 24

/** aria-controls 用的稳定 id（同页多实例不冲突） */
let seq = 0
seq += 1
const menu_id = `quick-wheel-menu-${seq}`

const open = ref(false)
const root_ref = ref<HTMLDivElement | null>(null)
const trigger_ref = ref<HTMLButtonElement | null>(null)

/** 每个动作相对圆心的位移（顺时针对称分布） */
const positions = computed(() =>
  props.items.map((_, i) => {
    const angle = ((START_ANGLE + (360 / Math.max(props.items.length, 1)) * i) * Math.PI) / 180
    return {
      dx: Math.round(Math.cos(angle) * RING_RADIUS * 100) / 100,
      dy: Math.round(Math.sin(angle) * RING_RADIUS * 100) / 100
    }
  })
)

/** 单项样式：位移 + 按开合方向错峰的 transition-delay */
function item_style(index: number): Record<string, string> {
  const pos = positions.value[index] ?? { dx: 0, dy: 0 }
  const delay = open.value
    ? index * STAGGER_OPEN
    : (props.items.length - 1 - index) * STAGGER_CLOSE
  return {
    '--dx': `${pos.dx}px`,
    '--dy': `${pos.dy}px`,
    transitionDelay: `${delay}ms`
  }
}

/** 动作按钮（按 DOM 顺序，供方向键遍历） */
function item_buttons(): HTMLButtonElement[] {
  const root = root_ref.value
  if (!root) return []
  return Array.from(root.querySelectorAll<HTMLButtonElement>('.wheel__item'))
}

function toggle(): void {
  open.value = !open.value
}

function close(restore_focus = false): void {
  if (!open.value) return
  open.value = false
  if (restore_focus) trigger_ref.value?.focus()
}

/** 选中动作：先收拢（保留收拢动画），再交给宿主路由/聚焦 */
function pick(item: QuickActionItem): void {
  open.value = false
  emit('select', item.key)
  // 鼠标点选后焦点仍留在本组件（宿主可能要聚焦输入框，异步 nextTick 会覆盖这次回焦）
  trigger_ref.value?.focus()
}

function open_and_focus_first(): void {
  open.value = true
  void nextTick(() => item_buttons()[0]?.focus())
}

/** 键盘：Esc 关闭回焦；方向键/Home/End 在动作间移动；闭合并向下键直接展开 */
function on_keydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    if (!open.value) return
    event.preventDefault()
    close(true)
    return
  }
  if (!open.value) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
      event.preventDefault()
      open_and_focus_first()
    }
    return
  }
  const step_keys = ['ArrowDown', 'ArrowRight', 'ArrowUp', 'ArrowLeft', 'Home', 'End']
  if (!step_keys.includes(event.key)) return
  const list = item_buttons()
  if (!list.length) return
  const active = document.activeElement
  const current = list.indexOf(active as HTMLButtonElement)
  const next =
    event.key === 'Home'
      ? 0
      : event.key === 'End'
        ? list.length - 1
        : event.key === 'ArrowDown' || event.key === 'ArrowRight'
          ? current < 0
            ? 0
            : (current + 1) % list.length
          : current <= 0
            ? list.length - 1
            : current - 1
  event.preventDefault()
  list[next]?.focus()
}

/** 焦点移出组件（Tab 走到别处）即收拢，避免隐形菜单留在展开态 */
function on_focusout(event: FocusEvent): void {
  const root = root_ref.value
  if (!root || !open.value) return
  const next = event.relatedTarget
  if (next instanceof Node && root.contains(next)) return
  open.value = false
}

/** 点击外部关闭（pointerdown 捕获，先于外部按钮的 click） */
function on_document_pointerdown(event: PointerEvent): void {
  const root = root_ref.value
  if (!root) return
  const target = event.target
  if (target instanceof Node && root.contains(target)) return
  open.value = false
}

watch(open, (visible) => {
  if (typeof document === 'undefined') return
  if (visible) document.addEventListener('pointerdown', on_document_pointerdown, true)
  else document.removeEventListener('pointerdown', on_document_pointerdown, true)
})

onBeforeUnmount(() => {
  if (typeof document === 'undefined') return
  document.removeEventListener('pointerdown', on_document_pointerdown, true)
})
</script>

<template>
  <div
    ref="root_ref"
    class="wheel"
    :class="{ 'is-open': open }"
    data-quick-wheel
    @keydown="on_keydown"
    @focusout="on_focusout"
  >
    <span class="wheel__orbit" aria-hidden="true" />

    <div :id="menu_id" class="wheel__items" role="menu" aria-label="快捷操作" :aria-hidden="!open">
      <button
        v-for="(item, i) in items"
        :key="item.key"
        type="button"
        class="wheel__item"
        role="menuitem"
        data-quick-action
        :data-action="item.key"
        :title="item.label"
        :aria-label="item.label"
        :tabindex="open ? 0 : -1"
        :style="item_style(i)"
        @click="pick(item)"
      >
        <AppIcon :name="item.icon" :size="17" />
      </button>
    </div>

    <button
      ref="trigger_ref"
      type="button"
      class="wheel__trigger"
      :aria-expanded="open"
      aria-haspopup="menu"
      :aria-controls="menu_id"
      :aria-label="open ? '收起快捷操作' : '展开快捷操作'"
      @click="toggle"
    >
      <AppIcon name="plus" :size="20" :stroke="1.8" />
    </button>
  </div>
</template>

<style scoped>
/* ======================= 环形舞台（148×148） ======================= */
.wheel {
  position: relative;
  flex: none;
  width: 148px;
  height: 148px;
  /* 触发器 46 + 半径 53 + 动作钮半径 20 = 73 ≤ 74，任何姿态都不越出舞台 */
}

/* 环形轨道：常驻低透明度，展开时提亮，给出「这是一圈动作」的暗示 */
.wheel__orbit {
  position: absolute;
  inset: 11px;
  border: 1px dashed color-mix(in srgb, var(--border-strong, rgba(255, 255, 255, 0.16)) 72%, transparent);
  border-radius: var(--radius-pill, 999px);
  background: radial-gradient(
    circle at 50% 46%,
    color-mix(in srgb, var(--accent, #ececec) 7%, transparent),
    transparent 68%
  );
  opacity: 0.55;
  pointer-events: none;
  transition: opacity 220ms ease, transform 320ms cubic-bezier(0.2, 1.2, 0.4, 1);
}
.wheel.is-open .wheel__orbit {
  opacity: 1;
  transform: scale(1.035);
}

/* 动作容器：不参与布局，动作钮以圆心为原点做位移 */
.wheel__items {
  position: absolute;
  inset: 0;
}

/* 单个动作：收起时缩回圆心并隐藏；展开时按 --dx/--dy 出环 */
.wheel__item {
  position: absolute;
  left: 50%;
  top: 50%;
  width: 40px;
  height: 40px;
  margin: -20px 0 0 -20px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid var(--border, rgba(255, 255, 255, 0.1));
  border-radius: var(--radius-pill, 999px);
  background: var(--surface, #262626);
  box-shadow: var(--shadow-sm, 0 1px 2px rgba(0, 0, 0, 0.3));
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  opacity: 0;
  pointer-events: none;
  transform: translate(0, 0) scale(0.42);
  /* 收起态不可被 Tab 到（tabindex=-1），也不进无障碍树（容器 aria-hidden） */
  transition:
    transform 340ms cubic-bezier(0.18, 1.28, 0.36, 1),
    opacity 180ms ease,
    background 120ms ease,
    border-color 120ms ease,
    color 120ms ease;
}
.wheel.is-open .wheel__item {
  opacity: 1;
  pointer-events: auto;
  transform: translate(var(--dx, 0), var(--dy, 0)) scale(1);
  transition:
    transform 380ms cubic-bezier(0.18, 1.3, 0.36, 1),
    opacity 200ms ease,
    background 120ms ease,
    border-color 120ms ease,
    color 120ms ease;
}
.wheel__item:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  border-color: var(--border-strong, rgba(255, 255, 255, 0.16));
  color: var(--text, #ececec);
}
.wheel__item:focus-visible,
.wheel__trigger:focus-visible {
  outline: 2px solid var(--accent-text, #ececec);
  outline-offset: 2px;
}

/* 触发钮：46px 圆形，plus 展开时旋成 × */
.wheel__trigger {
  position: absolute;
  left: 50%;
  top: 50%;
  width: 46px;
  height: 46px;
  margin: -23px 0 0 -23px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid var(--border-strong, rgba(255, 255, 255, 0.16));
  border-radius: var(--radius-pill, 999px);
  background: color-mix(in srgb, var(--surface, #262626) 88%, var(--bg, #212121));
  box-shadow: var(--shadow-sm, 0 1px 2px rgba(0, 0, 0, 0.3));
  color: var(--text-2, #b4b4b4);
  cursor: pointer;
  transition:
    transform 240ms cubic-bezier(0.2, 1.2, 0.4, 1),
    background 140ms ease,
    border-color 140ms ease,
    color 140ms ease;
}
.wheel__trigger:hover {
  background: var(--surface-hover, rgba(255, 255, 255, 0.1));
  border-color: var(--border-strong, rgba(255, 255, 255, 0.16));
  color: var(--text, #ececec);
}
.wheel.is-open .wheel__trigger {
  transform: rotate(45deg);
  color: var(--text, #ececec);
}

/* ======================= 减少动态：只留瞬时显隐 ======================= */
@media (prefers-reduced-motion: reduce) {
  .wheel__orbit,
  .wheel__item,
  .wheel__trigger {
    transition: none;
  }
  .wheel__item {
    transition-delay: 0ms;
  }
  .wheel.is-open .wheel__orbit {
    transform: none;
  }
  .wheel.is-open .wheel__trigger {
    transform: none;
  }
}
</style>