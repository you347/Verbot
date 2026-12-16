<script setup lang="ts">
/**
 * 本文件用途：浮窗里的 Live2D 舞台。
 * 只做三件事：把业务态透传给 VoiceAvatar（含 zoom = 0.95）、
 * 在模型未就绪 / 失败时停在 portrait.png、对外暴露用于命中区上报的角色矩形。
 * PET-20：命中区不再写死 55%/90%，改由 silhouette.ts 从当前渲染帧实测 alpha 包围盒
 * （依据 G-5 报告 §2 J-6 / §3 D-5），仍只对外给 Rect，IPC 形状不变。
 * 边界：不改 VoiceAvatar 的任何既有行为；卸载 canvas 由 visible 控制（v-if）。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import VoiceAvatar from '@/components/VoiceAvatar.vue'
import type { Rect } from '@/components/pet/types'
import {
  create_silhouette_tracker,
  measure_canvas,
  read_alpha_frame,
  type FrameSample,
  type SilhouetteTracker
} from './silhouette'

type AvatarState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error'
type AvatarExpression = 'neutral' | 'smile' | 'sad'

const PORTRAIT_URL = '/live2d/hutao/portrait.png'
const LOAD_TIMEOUT = 8000
/** 100% 档的绘制倍率；档位由父级按 ZOOM * ratio 传入（ratio 与绘制倍率是两件事） */
const ZOOM = 0.95

const props = withDefaults(
  defineProps<{
    state?: AvatarState
    expression?: AvatarExpression
    scanning?: boolean
    paused?: boolean
    visible?: boolean
    level?: number
    zoom?: number
  }>(),
  {
    state: 'idle',
    expression: 'neutral',
    scanning: false,
    paused: false,
    visible: true,
    level: 0,
    zoom: ZOOM
  }
)

const emit = defineEmits<{ contextmenu: [event: MouseEvent]; activate: [event: MouseEvent] }>()

const root = ref<HTMLDivElement | null>(null)
const ready = ref(false)
const degraded = ref(false)

let probe: number | null = null
let deadline = 0

function stop_probe(): void {
  if (probe !== null) {
    window.clearInterval(probe)
    probe = null
  }
}

function degrade(reason: string): void {
  stop_probe()
  degraded.value = true
  console.warn(`[pet] ${reason}`)
}

/**
 * 就绪探测：VoiceAvatar 内部没有对外发 ready 事件，这里按它既有的 DOM 约定判断——
 * 骨架消失且 canvas 已插入 = 模型真的加载完成（pixi 的 canvas 在模型 from() 之前就插进去了，
 * 只看到 canvas 会误判成已就绪，所以两个条件必须同时成立）。
 */
function start_probe(): void {
  stop_probe()
  if (!props.visible || degraded.value) return
  ready.value = false
  deadline = performance.now() + LOAD_TIMEOUT
  probe = window.setInterval(() => {
    const el = root.value
    if (!el) return
    if (el.querySelector('.voice-avatar__hint')) {
      degrade('模型加载失败，停在静态立绘')
      return
    }
    if (el.querySelector('canvas') && !el.querySelector('.voice-avatar__skeleton')) {
      stop_probe()
      ready.value = true
      return
    }
    if (performance.now() > deadline) degrade('8 秒内未加载出模型，停在静态立绘')
  }, 120)
}

/* ------------------------------ PET-20 轮廓实测 ------------------------------ */

/** 最近一次实测矩形（viewport CSS px），也驱动右键壳跟随 */
const hit_rect = ref<Rect | null>(null)
let tracker: SilhouetteTracker | null = null
let track_raf: number | null = null
let track_warned = false
let stage_ro: ResizeObserver | null = null

function read_sample(): FrameSample | null {
  const canvas = root.value?.querySelector<HTMLCanvasElement>('canvas') ?? null
  if (!canvas) return null
  const mapping = measure_canvas(canvas)
  if (!mapping) return null
  const frame = read_alpha_frame(canvas)
  return frame ? { frame, mapping } : null
}

function stop_tracking(): void {
  if (track_raf !== null) {
    cancelAnimationFrame(track_raf)
    track_raf = null
  }
  tracker = null
  hit_rect.value = null
}

/**
 * 采样循环本身跑在 rAF 上，但真正的像素读回由 tracker 按 200ms 门闩节流；
 * 每帧只多一次时间比较，不在每帧扫 alpha（模型 12MB，逐帧读回会掉帧）。
 */
function start_tracking(): void {
  stop_tracking()
  track_warned = false
  tracker = create_silhouette_tracker({ sample: read_sample })
  const loop = (now: number): void => {
    const t = tracker
    if (!t) return
    const r = t.tick(now)
    if (r) {
      const cur = hit_rect.value
      if (!cur || cur.x !== r.x || cur.y !== r.y || cur.w !== r.w || cur.h !== r.h) {
        hit_rect.value = r
      }
    }
    if (!track_warned && t.stats.rejects >= 5) {
      track_warned = true
      console.warn('[pet] 轮廓采样连续失败，命中区暂用保守矩形，待 G-6 真壳复核')
    }
    track_raf = requestAnimationFrame(loop)
  }
  track_raf = requestAnimationFrame(loop)
}

watch([() => props.visible, ready], ([visible, is_ready]) => {
  if (visible && is_ready) start_tracking()
  else stop_tracking()
})

/** 姿势/表情/倍率变化：提前重采，但 tracker 的 min_gap 保证不会打成逐帧 */
watch(
  [() => props.state, () => props.expression, () => props.paused, () => props.zoom],
  () => tracker?.invalidate()
)

watch(
  () => props.visible,
  async (on) => {
    if (on) {
      degraded.value = false
      await nextTick()
      start_probe()
    } else {
      stop_probe()
      ready.value = false
      degraded.value = false
    }
  }
)

onMounted(() => {
  start_probe()
  if (root.value && typeof ResizeObserver !== 'undefined') {
    // 窗口尺寸/档位变化后旧矩形立即作废，避免拿旧坐标去报新窗口
    stage_ro = new ResizeObserver(() => {
      tracker?.reset()
      hit_rect.value = null
    })
    stage_ro.observe(root.value)
  }
})

onBeforeUnmount(() => {
  stop_probe()
  stop_tracking()
  stage_ro?.disconnect()
  stage_ro = null
})

/**
 * 角色命中区：优先返回 silhouette.ts 实测的 alpha 包围盒（200ms 节流 + 姿势变化即采）。
 * 模型未就绪 / 采样尚未成功时退回改造前的 55%×90% 保守矩形——它只是过渡回退，
 * 不再是最终口径（G-5 J-6 的 2~25px 恒定偏差来源就是把它当成了最终值）。
 */
function rect(): Rect | null {
  const el = root.value
  if (!el) return null
  const r = el.getBoundingClientRect()
  if (!r.width || !r.height) return null
  const measured = tracker?.current
  if (measured) return { ...measured }
  const w = Math.round(r.width * 0.55)
  const h = Math.round(r.height * 0.9)
  return {
    x: Math.round(r.left + (r.width - w) / 2),
    y: Math.round(r.top + (r.height - h) / 2),
    w,
    h
  }
}

/** 右键壳与实测命中区同框；未采到值时保持 CSS 的默认框 */
const hit_style = computed<Record<string, string> | undefined>(() => {
  const r = hit_rect.value
  const el = root.value
  if (!r || !el) return undefined
  const base = el.getBoundingClientRect()
  if (!base.width || !base.height) return undefined
  return {
    left: `${r.x - base.left}px`,
    top: `${r.y - base.top}px`,
    width: `${r.w}px`,
    height: `${r.h}px`,
    right: 'auto',
    bottom: 'auto'
  }
})

defineExpose({ rect })
</script>

<template>
  <div ref="root" class="pet-stage">
    <img
      class="pet-stage__portrait"
      :class="{ 'is-muted': ready }"
      :src="PORTRAIT_URL"
      alt=""
      aria-hidden="true"
    />
    <VoiceAvatar
      v-if="visible && !degraded"
      class="pet-stage__avatar"
      :class="{ 'is-ready': ready }"
      :state="state"
      :level="level"
      :zoom="zoom"
      :expression="expression"
      :scanning="scanning"
      :paused="paused"
    />
    <!-- 角色命中区透明壳：窗口与 .voice-avatar 都是 pointer-events:none，不加这层右键进不来 -->
    <div
      class="pet-stage__hit"
      :style="hit_style"
      @click="emit('activate', $event)"
      @contextmenu.prevent="emit('contextmenu', $event)"
    />
  </div>
</template>

<style scoped>
.pet-stage {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: hidden;
  background: transparent;
}

.pet-stage__portrait {
  position: absolute;
  inset: 0;
  margin: auto;
  max-width: 92%;
  max-height: 92%;
  object-fit: contain;
  opacity: 1;
  transition: opacity var(--dur-slow) var(--ease-out);
  pointer-events: none;
  user-select: none;
}

.pet-stage__portrait.is-muted {
  opacity: 0;
}

.pet-stage__avatar {
  position: absolute;
  inset: 0;
  opacity: 0;
  transition: opacity var(--dur-slow) var(--ease-out);
}

.pet-stage__avatar.is-ready {
  opacity: 1;
}

/* 透明窗里不能有实心底：中和 VoiceAvatar 自带的渐变压底、圆角与描边光晕 */
.pet-stage :deep(.voice-avatar) {
  background: none;
  border-radius: 0;
  pointer-events: none;
  cursor: default;
}

.pet-stage :deep(.voice-avatar::after) {
  display: none;
}

/* 默认框=模型尚未采到轮廓时的保守回退；就绪后由 :style 覆盖为实测 alpha 包围盒 */
.pet-stage__hit {
  position: absolute;
  left: 22.5%;
  right: 22.5%;
  top: 5%;
  bottom: 5%;
  pointer-events: auto;
  background: transparent;
  cursor: default;
}

@media (prefers-reduced-motion: reduce) {
  .pet-stage__portrait,
  .pet-stage__avatar {
    transition: opacity 200ms linear;
  }
}
</style>