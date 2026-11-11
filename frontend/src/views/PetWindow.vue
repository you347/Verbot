<script setup lang="ts">
/**
 * 本文件用途：/pet 桌面浮窗的页面层——把 Rust 下发的 PetState 映射成
 * VoiceAvatar 的 (state, expression, scanning) 三件套，汇总角色 / 气泡 / 手柄
 * 三块命中区上报给 Rust，并处理可见性与降级。
 * 边界：不挂 AppLayout、不引 AppSidebar、不加 data-tauri-drag-region；
 *       穿透判定、吸附、避让全在 Rust；浏览器直开时所有 invoke 走 no-op。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import PetStage from '@/components/pet/PetStage.vue'
import SpeechBubble from '@/components/pet/SpeechBubble.vue'
import PetSizeMenu from '@/components/pet/PetSizeMenu.vue'
import DragHandle from '@/components/pet/DragHandle.vue'
import type { PetState, Rect } from '@/components/pet/types'

type AvatarState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error'
type AvatarExpression = 'neutral' | 'smile' | 'sad'

interface PetView {
  state: AvatarState
  expression: AvatarExpression
  scanning: boolean
}

/** §8.3 映射表：hide 不进入画面（走淡出卸载），这里给一个不闪的占位 */
const MAP: Record<PetState, PetView> = {
  idle: { state: 'idle', expression: 'neutral', scanning: false },
  listen: { state: 'listening', expression: 'neutral', scanning: false },
  think: { state: 'thinking', expression: 'neutral', scanning: false },
  speak: { state: 'speaking', expression: 'neutral', scanning: false },
  success: { state: 'idle', expression: 'smile', scanning: false },
  fail: { state: 'error', expression: 'sad', scanning: false },
  scan: { state: 'thinking', expression: 'neutral', scanning: true },
  dodge: { state: 'idle', expression: 'neutral', scanning: false },
  hide: { state: 'idle', expression: 'neutral', scanning: false }
}

interface PetStatePayload {
  state?: PetState
  text?: string
  level?: number
}

interface RectSource {
  rect: () => Rect | null
}

interface TauriApi {
  core?: { invoke?: (name: string, args?: Record<string, unknown>) => Promise<unknown> }
  event?: { listen?: (event: string, handler: (e: { payload: unknown }) => void) => Promise<() => void> }
}

function tauri(): TauriApi | null {
  return (window as unknown as { __TAURI__?: TauriApi }).__TAURI__ ?? null
}

/** 浏览器直开时 __TAURI__ 不存在 → 静默返回，页面照常渲染 */
function invoke(cmd: string, args: Record<string, unknown>): void {
  const t = tauri()
  if (!t?.core?.invoke) return
  t.core.invoke(cmd, args).catch((err: unknown) => console.warn(`[pet] ${cmd} 调用失败`, err))
}

/** Rust 的 Err(String) 会原样作为 promise 拒绝值；兼容被包装成 { message } 的情况 */
function error_text(err: unknown): string {
  if (typeof err === 'string') return err
  if (err && typeof err === 'object' && 'message' in err) {
    return String((err as { message: unknown }).message)
  }
  return String(err)
}

/** 需要知道成败的命令；浏览器直开（无 __TAURI__）按成功 no-op */
async function invoke_checked(
  cmd: string,
  args: Record<string, unknown>
): Promise<{ ok: true } | { ok: false; error: string }> {
  const t = tauri()
  if (!t?.core?.invoke) return { ok: true }
  try {
    await t.core.invoke(cmd, args)
    return { ok: true }
  } catch (err) {
    return { ok: false, error: error_text(err) }
  }
}

const pet_state = ref<PetState>('idle')
const text = ref('')
const level = ref(0)

const view = computed<PetView>(() => MAP[pet_state.value])
const tone = computed<'normal' | 'warn'>(() => (pet_state.value === 'fail' ? 'warn' : 'normal'))

const doc_hidden = ref(false)
const hiding = ref(false)
const unloaded = ref(false)
/** 只控制 canvas 是否挂载：隐藏后留 portrait.png，不是把整页 display:none */
const visible = computed(() => !doc_hidden.value && !unloaded.value)

const reduced = ref(false)
const paused = computed(() => reduced.value)

const root_ref = ref<HTMLDivElement | null>(null)
const stage_ref = ref<RectSource | null>(null)
const bubble_ref = ref<RectSource | null>(null)
const handle_ref = ref<RectSource | null>(null)
const menu_ref = ref<RectSource | null>(null)

/** 形象尺寸档位：相对 100% 的比例；窗口尺寸由 Rust 按同一比例缩放，
 *  VoiceAvatar 的 zoom 是「角色高度占容器高度」的倍率（见其 fit()），
 *  容器随窗口一起放大时视觉已按比例放大，不能再乘 ratio（否则 150% 会变成 225% 并被裁切）。 */
const PET_ZOOM_KEY = 'verbot.pet.zoom'
const PET_RATIOS: readonly number[] = [0.3, 0.5, 1, 1.5]
const PET_ZOOM = 0.95

/** localStorage 可能被手改成任意字符串 → 非四档之一一律回落 100% */
function read_ratio(): number {
  try {
    const raw = window.localStorage.getItem(PET_ZOOM_KEY)
    if (raw === null) return 1
    const v = Number(raw)
    return Number.isFinite(v) && PET_RATIOS.includes(v) ? v : 1
  } catch {
    return 1
  }
}

const pet_ratio = ref<number>(read_ratio())

const menu_open = ref(false)
const menu_pos = reactive({ x: 0, y: 0 })

const MIN_INTERVAL = 100
const HIDE_FADE = 200

let ro: ResizeObserver | null = null
let raf_id = 0
let timer_id = 0
let hide_timer = 0
let last_emit = 0
let last_key = '[]'
let mq_ref: MediaQueryList | null = null
let unlisteners: Array<() => void> = []
let disposed = false

function collect_regions(): Rect[] {
  const out: Rect[] = []
  for (const src of [stage_ref.value, bubble_ref.value, handle_ref.value, menu_ref.value]) {
    const r = src?.rect() ?? null
    if (r && r.w > 0 && r.h > 0) out.push(r)
  }
  return out
}

/** 值不变不发：Rust 侧只在 hit 翻转时调 set_ignore_cursor_events，重复上报无意义 */
function emit_regions(): void {
  const regions = collect_regions()
  const key = JSON.stringify(regions)
  if (key === last_key) return
  last_key = key
  last_emit = performance.now()
  invoke('pet_report_hit_regions', { regions })
}

/** ResizeObserver + rAF 节流，最小间隔 100ms（≤ 10 次/秒） */
function schedule_emit(): void {
  if (raf_id || timer_id) return
  const wait = Math.max(0, MIN_INTERVAL - (performance.now() - last_emit))
  if (wait > 0) {
    timer_id = window.setTimeout(() => {
      timer_id = 0
      schedule_emit()
    }, wait)
    return
  }
  raf_id = requestAnimationFrame(() => {
    raf_id = 0
    emit_regions()
  })
}

/** 档位变化：持久化 + 同步窗口尺寸（Rust 中心锚定，撞禁区时自动找最近合法落点）+ 重算命中区。
 *  失败时 Rust 已保证窗口尺寸/位置未变，这里把档位回退到旧值，并把「原因 + 下一步」上屏。 */
let ratio_seq = 0
let ratio_syncing = false

async function apply_ratio(v: number, old: number, seq: number): Promise<void> {
  const res = await invoke_checked('pet_set_size_ratio', { ratio: v })
  if (seq !== ratio_seq) return
  if (res.ok) {
    schedule_emit()
    return
  }
  ratio_syncing = true
  pet_ratio.value = old
  try {
    window.localStorage.setItem(PET_ZOOM_KEY, String(old))
  } catch {
    /* 隐私模式等写入失败不影响本次会话 */
  }
  await nextTick()
  ratio_syncing = false
  apply_state('fail')
  text.value = res.error
  schedule_emit()
}

watch(pet_ratio, (v, old) => {
  try {
    window.localStorage.setItem(PET_ZOOM_KEY, String(v))
  } catch {
    /* 隐私模式等写入失败不影响本次会话 */
  }
  if (ratio_syncing) return
  const seq = ++ratio_seq
  void apply_ratio(v, old ?? 1, seq)
})

/** 打开菜单：记录窗口内光标坐标，随后按菜单实测尺寸夹回窗口内（靠边自动内收） */
function on_contextmenu(e: MouseEvent): void {
  menu_pos.x = Math.round(e.clientX)
  menu_pos.y = Math.round(e.clientY)
  menu_open.value = true
  schedule_emit()
  void nextTick(clamp_menu)
}

function clamp_menu(): void {
  const r = menu_ref.value?.rect() ?? null
  if (!r) return
  const max_x = Math.max(4, window.innerWidth - r.w - 4)
  const max_y = Math.max(4, window.innerHeight - r.h - 4)
  const nx = Math.min(Math.max(4, menu_pos.x), max_x)
  const ny = Math.min(Math.max(4, menu_pos.y), max_y)
  if (nx === menu_pos.x && ny === menu_pos.y) return
  menu_pos.x = nx
  menu_pos.y = ny
  schedule_emit()
}

function close_menu(): void {
  menu_open.value = false
  schedule_emit()
}

function apply_state(next: PetState): void {
  window.clearTimeout(hide_timer)
  if (next === 'hide') {
    pet_state.value = next
    hiding.value = true
    hide_timer = window.setTimeout(() => {
      unloaded.value = true
    }, HIDE_FADE)
    return
  }
  hiding.value = false
  unloaded.value = false
  pet_state.value = next
}

function on_pet_state(payload: unknown): void {
  const p = (payload ?? {}) as PetStatePayload
  if (p.state && p.state in MAP) apply_state(p.state)
  text.value = typeof p.text === 'string' ? p.text : ''
  level.value = typeof p.level === 'number' ? p.level : 0
  schedule_emit()
}

function on_pet_visible(payload: unknown): void {
  const p = (payload ?? {}) as { visible?: boolean }
  unloaded.value = p.visible === false
  if (p.visible !== false) hiding.value = false
  schedule_emit()
}

function on_visibility(): void {
  doc_hidden.value = document.hidden
  schedule_emit()
}

function on_reduced(e: MediaQueryListEvent): void {
  reduced.value = e.matches
}

function setup_observer(): void {
  const root = root_ref.value
  if (!root || typeof ResizeObserver === 'undefined') return
  ro = new ResizeObserver(() => schedule_emit())
  ro.observe(root)
  root.querySelectorAll('.pet-stage, .pet-bubble, .pet-drag-handle').forEach((el) => ro?.observe(el))
}

onMounted(async () => {
  // 动作 7：挂载先报空命中区（全穿透是最安全的默认值）
  invoke('pet_report_hit_regions', { regions: [] })

  // 冷启动恢复上次档位：窗口由 Rust 重建，非 100% 档需主动把窗口尺寸调回去；
  // 若当前布局放不下，同样回退 100% 并提示原因。
  if (pet_ratio.value !== 1) {
    const seq = ++ratio_seq
    void apply_ratio(pet_ratio.value, 1, seq)
  }

  doc_hidden.value = document.hidden
  document.addEventListener('visibilitychange', on_visibility)

  mq_ref = window.matchMedia('(prefers-reduced-motion: reduce)')
  reduced.value = mq_ref.matches
  mq_ref.addEventListener('change', on_reduced)

  await nextTick()
  setup_observer()
  schedule_emit()

  const t = tauri()
  if (!t?.event?.listen) return
  const pairs: Array<[string, (e: { payload: unknown }) => void]> = [
    ['pet://state', (e) => on_pet_state(e.payload)],
    ['pet://dodge', () => apply_state('dodge')],
    ['pet://visible', (e) => on_pet_visible(e.payload)]
  ]
  for (const [name, handler] of pairs) {
    try {
      const off = await t.event.listen(name, handler)
      if (disposed) {
        off()
        continue
      }
      unlisteners.push(off)
    } catch (err: unknown) {
      console.warn(`[pet] 订阅 ${name} 失败`, err)
    }
  }
})

onBeforeUnmount(() => {
  disposed = true
  ro?.disconnect()
  ro = null
  if (raf_id) cancelAnimationFrame(raf_id)
  if (timer_id) window.clearTimeout(timer_id)
  if (hide_timer) window.clearTimeout(hide_timer)
  document.removeEventListener('visibilitychange', on_visibility)
  mq_ref?.removeEventListener('change', on_reduced)
  unlisteners.forEach((off) => off())
  unlisteners = []
})
</script>

<template>
  <div ref="root_ref" class="pet-window" :class="{ 'is-hiding': hiding }">
    <div class="pet-window__stage">
      <PetStage
        ref="stage_ref"
        :state="view.state"
        :expression="view.expression"
        :scanning="view.scanning"
        :paused="paused"
        :visible="visible"
        :level="level"
        :zoom="PET_ZOOM"
        @contextmenu="on_contextmenu"
      />
    </div>
    <SpeechBubble ref="bubble_ref" class="pet-window__bubble" :text="text" :tone="tone" />
    <DragHandle ref="handle_ref" />
    <PetSizeMenu
      ref="menu_ref"
      v-model="pet_ratio"
      :open="menu_open"
      :style="{ left: menu_pos.x + 'px', top: menu_pos.y + 'px' }"
      @close="close_menu"
    />
  </div>
</template>

<style scoped>
/* Tauri 透明窗口：全局主题的 body/#app 背景必须置空，否则会显示一块不透明底色 */
:global(html),
:global(body),
:global(#app) {
  background: transparent !important;
}

.pet-window {
  position: fixed;
  inset: 0;
  overflow: hidden;
  background: transparent;
  /* 整窗不接鼠标事件：空白处交给 Rust 的 ignore_cursor，气泡与手柄各自 auto */
  pointer-events: none;
  opacity: 1;
  transition: opacity 200ms var(--ease-out);
}

.pet-window.is-hiding {
  opacity: 0;
}

.pet-window__stage {
  position: absolute;
  inset: 0;
}

.pet-window__bubble {
  position: absolute;
  left: 50%;
  bottom: var(--sp-3);
  transform: translateX(-50%);
}

@media (prefers-reduced-motion: reduce) {
  .pet-window {
    transition: opacity 200ms linear;
  }
}
</style>