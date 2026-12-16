<script setup lang="ts">
/**
 * 本文件用途：浮窗左键点击后的「表情」快捷面板。
 * 依据：桌宠手动可操作 + AI 自主控制改造（用户裁决：左键点宠物弹面板）。
 * 2026-12-16 用户裁决：动作已下线（模型无手臂骨骼，动作会变形），面板只保留表情。
 * 交互：点表情立即演一次情绪（3.2s 回落）；
 *       头部 ✕ 是唯一不依赖键盘焦点的退出路径（浮窗 focusable(false)，同 PetSizeMenu 结论）。
 * 边界：父级 .pet-window 是 pointer-events:none，面板自身必须显式 auto；
 *       位置由父级传入，面板只负责把自身矩形暴露给命中区上报（否则按钮点不到）。
 */
import { computed, ref } from 'vue'
import type { PetEmotion, Rect } from '@/components/pet/types'

/** 与后端 emotion.py / stores/pet.ts 同一套白名单（2026-12-16 扩到 11 档） */
const EMOTIONS: ReadonlyArray<{ tag: PetEmotion; label: string }> = [
  { tag: 'neutral', label: '平静' },
  { tag: 'happy', label: '开心' },
  { tag: 'excited', label: '兴奋' },
  { tag: 'sad', label: '难过' },
  { tag: 'worried', label: '担心' },
  { tag: 'shy', label: '害羞' },
  { tag: 'surprised', label: '惊讶' },
  { tag: 'angry', label: '生气' },
  { tag: 'confused', label: '困惑' },
  { tag: 'sleepy', label: '困倦' },
  { tag: 'proud', label: '得意' }
]

const LABELS: Record<PetEmotion, string> = Object.fromEntries(
  EMOTIONS.map((item) => [item.tag, item.label])
) as Record<PetEmotion, string>

/** 强度三档：与 PetWindow 的 INTENSITY_FACTORS（0.7 / 1 / 1.3）一一对应 */
type EmotionIntensity = 'soft' | 'normal' | 'strong'
const INTENSITY_OPTIONS: ReadonlyArray<{ tag: EmotionIntensity; label: string }> = [
  { tag: 'soft', label: '轻' },
  { tag: 'normal', label: '中' },
  { tag: 'strong', label: '强' }
]
const INTENSITY_LABELS: Record<EmotionIntensity, string> = { soft: '轻', normal: '中', strong: '强' }

const props = withDefaults(
  defineProps<{
    open?: boolean
    /** 当前正在演的表情（调试区展示用） */
    current?: PetEmotion
    /** 当前强度档位 */
    intensity?: EmotionIntensity
    /** 循环演示是否在跑 */
    loop?: boolean
    /** 空闲随机微表情是否开启 */
    idle?: boolean
    /** P2：全屏免打扰是否开启（全屏应用在前台时自动收起浮窗） */
    dnd?: boolean
  }>(),
  { open: false, current: 'neutral', intensity: 'normal', loop: false, idle: true, dnd: true }
)

const emit = defineEmits<{
  pick: [kind: 'emotion' | 'clip', value: string]
  close: []
  'update:intensity': [value: EmotionIntensity]
  'toggle-loop': []
  'toggle-idle': []
  'toggle-dnd': []
}>()

const current_label = computed(() => LABELS[props.current] ?? LABELS.neutral)
const intensity_label = computed(() => INTENSITY_LABELS[props.intensity] ?? '中')

const root = ref<HTMLDivElement | null>(null)

/** 与 PetSizeMenu 同写法：不可见/未布局（w/h<=0）返回 null，命中区只收有效矩形 */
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
  <div v-if="open" ref="root" class="pet-actions" role="dialog" aria-label="表情面板">
    <button
      type="button"
      class="pet-actions__close"
      aria-label="关闭表情面板"
      @click="emit('close')"
    >✕</button>

    <!-- 调试区：当前表情 + 强度 -->
    <p class="pet-actions__meta" aria-live="polite">
      <span class="pet-actions__now">当前：{{ current_label }}</span>
      <span class="pet-actions__dim">强度 {{ intensity_label }}</span>
    </p>

    <div class="pet-actions__group pet-actions__group--seg" role="group" aria-label="表情强度">
      <button
        v-for="item in INTENSITY_OPTIONS"
        :key="item.tag"
        type="button"
        class="pet-actions__item pet-actions__item--seg"
        :class="{ 'is-on': intensity === item.tag }"
        :aria-pressed="intensity === item.tag"
        @click="emit('update:intensity', item.tag)"
      >{{ item.label }}</button>
    </div>

    <div class="pet-actions__toggles" role="group" aria-label="演示开关">
      <button
        type="button"
        class="pet-actions__toggle"
        :class="{ 'is-on': loop }"
        :aria-pressed="loop"
        @click="emit('toggle-loop')"
      >循环演示</button>
      <button
        type="button"
        class="pet-actions__toggle"
        :class="{ 'is-on': idle }"
        :aria-pressed="idle"
        aria-label="空闲随机微表情"
        @click="emit('toggle-idle')"
      >空闲随机</button>
      <button
        type="button"
        class="pet-actions__toggle"
        :class="{ 'is-on': dnd }"
        :aria-pressed="dnd"
        aria-label="全屏免打扰"
        title="全屏应用在前台时自动收起"
        @click="emit('toggle-dnd')"
      >免打扰</button>
    </div>

    <div class="pet-actions__group" role="group" aria-label="表情">
      <button
        v-for="item in EMOTIONS"
        :key="item.tag"
        type="button"
        class="pet-actions__item"
        @click="emit('pick', 'emotion', item.tag)"
      >{{ item.label }}</button>
    </div>
  </div>
</template>

<style scoped>
.pet-actions {
  position: absolute;
  z-index: 13;
  display: grid;
  gap: 4px;
  /* 宽度跟随浮窗：50% 档窗口只有 180 逻辑像素，固定 196 会把右侧裁掉 */
  width: min(196px, calc(100vw - 8px));
  min-width: 0;
  /* 高度同理：小档位窗口只有 260 逻辑高，超出时必须滚动而不是溢出窗口 */
  max-height: calc(100vh - 8px);
  overflow-y: auto;
  padding: var(--sp-1, 4px);
  border: 0.5px solid color-mix(in srgb, var(--border) 90%, transparent);
  border-radius: var(--radius-lg);
  /* 略降不透明度：面板不可避免会盖住角色，至少让桌宠轮廓透出来 */
  background: color-mix(in srgb, var(--surface) 84%, transparent);
  box-shadow: 0 10px 28px color-mix(in srgb, #000 28%, transparent);
  backdrop-filter: blur(12px);
  pointer-events: auto;
  user-select: none;
  scrollbar-width: thin;
}

.pet-actions__close {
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

.pet-actions__group {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 2px;
}

/* 调试区：当前表情 / 强度（只读展示，不占交互） */
.pet-actions__meta {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 6px;
  margin: 0;
  padding: 0 8px 2px;
  font-size: var(--fs-xs, 11px);
  line-height: 1.4;
  color: var(--text-2);
  white-space: nowrap;
}

.pet-actions__now {
  color: var(--text);
}

.pet-actions__group--seg {
  gap: 4px;
}

.pet-actions__toggles {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 2px;
}

.pet-actions__item--seg,
.pet-actions__toggle {
  text-align: center;
}

.pet-actions__toggle {
  padding: 3px 6px;
  border: 0;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text-2);
  font-size: var(--fs-xs, 11px);
  line-height: 1.5;
  cursor: pointer;
  white-space: nowrap;
}

.pet-actions__item--seg.is-on,
.pet-actions__toggle.is-on {
  background: color-mix(in srgb, var(--accent) 22%, transparent);
  color: var(--text);
}

.pet-actions__toggle:hover,
.pet-actions__toggle:focus-visible {
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  color: var(--text);
}

.pet-actions__item {
  padding: 4px 6px;
  border: 0;
  border-radius: var(--radius-md, 8px);
  background: transparent;
  color: var(--text);
  font-size: var(--fs-sm);
  line-height: 1.5;
  cursor: pointer;
  white-space: nowrap;
}

.pet-actions__item--clip {
  color: var(--text-2);
}

.pet-actions__close:hover,
.pet-actions__close:focus-visible,
.pet-actions__item:hover,
.pet-actions__item:focus-visible {
  background: color-mix(in srgb, var(--accent) 14%, transparent);
  color: var(--text);
}

/* 小档位浮窗（≤240 逻辑像素宽）：三列放不下「循环演示/空闲随机/免打扰」和两字表情，
   改成两列 + 小字号，避免右侧被窗口裁掉，也让面板矮一点、少挡角色。 */
@media (max-width: 240px) {
  .pet-actions__group,
  .pet-actions__toggles {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .pet-actions__item,
  .pet-actions__toggle {
    padding: 3px 4px;
    font-size: var(--fs-xs, 11px);
  }

  .pet-actions__meta {
    padding: 0 6px 2px;
  }
}
</style>
