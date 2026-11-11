<script setup lang="ts">
/**
 * 本文件用途：浮窗里的 Live2D 舞台。
 * 只做三件事：把业务态透传给 VoiceAvatar（含 zoom = 0.95）、
 * 在模型未就绪 / 失败时停在 portrait.png、对外暴露用于命中区上报的角色矩形。
 * 边界：不改 VoiceAvatar 的任何既有行为；卸载 canvas 由 visible 控制（v-if）。
 */
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import VoiceAvatar from '@/components/VoiceAvatar.vue'
import type { Rect } from '@/components/pet/types'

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

const emit = defineEmits<{ contextmenu: [event: MouseEvent] }>()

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
})

onBeforeUnmount(() => {
  stop_probe()
})

/** 角色命中区：按实际占位收窄（55% 宽 / 90% 高 / 居中），整块画布都能点会挡住角色旁边的空气 */
function rect(): Rect | null {
  const el = root.value
  if (!el) return null
  const r = el.getBoundingClientRect()
  if (!r.width || !r.height) return null
  const w = Math.round(r.width * 0.55)
  const h = Math.round(r.height * 0.9)
  return {
    x: Math.round(r.left + (r.width - w) / 2),
    y: Math.round(r.top + (r.height - h) / 2),
    w,
    h
  }
}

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
    <div class="pet-stage__hit" @contextmenu.prevent="emit('contextmenu', $event)" />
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

/* 与 rect() 的 55% 宽 / 90% 高严格同框，不扩大可交互面积 */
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