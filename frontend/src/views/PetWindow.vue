<script setup lang="ts">
/**
 * 本文件用途：/pet 桌面浮窗的页面层——把 Rust 下发的 PetState 映射成
 * VoiceAvatar 的 (state, expression, scanning) 三件套，汇总角色 / 气泡 / 手柄
 * 三块命中区上报给 Rust，并处理可见性与降级。
 * PET-14（Wave 4 Lane A）额外负责：MAP 的 6 个 `emo_*` 情绪态、情绪 → 附加姿势的
 * provide 通道、1.6s 自动回落 idle、同情绪 10s 冷却、忙态（speak/listen/think/hide）丢弃。
 * 边界：不挂 AppLayout、不引 AppSidebar、不加 data-tauri-drag-region；
 *       穿透判定、吸附、避让全在 Rust；浏览器直开时所有 invoke 走 no-op。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, provide, reactive, ref, watch } from 'vue'
import type { Ref } from 'vue'
import PetStage from '@/components/pet/PetStage.vue'
import SpeechBubble from '@/components/pet/SpeechBubble.vue'
import PetSizeMenu from '@/components/pet/PetSizeMenu.vue'
import PetActionPanel from '@/components/pet/PetActionPanel.vue'
import DragHandle from '@/components/pet/DragHandle.vue'
import type { PetEmotion, PetState, Rect } from '@/components/pet/types'
import { EMOTION_LABELS } from '@/stores/pet'

/**
 * PET-14：情绪标签 → VoiceAvatar 附加姿势的注入通道。
 * 为什么走 provide/inject 而不是 prop：中间层 `PetStage.vue` 的 prop 类型是
 * 「5 态 / 3 表情」的窄联合，且它不在本卡（也不在任何 Lane）的可写白名单里；
 * 情绪是跨层的展示态，不该由 PetStage 负责透传，inject 正好不动它一行。
 * key 用字符串常量：`components/pet/types.ts` 依设计 §5.3 必须保持零运行时代码，
 * 不能在那里放 `Symbol()`。VoiceAvatar.vue 的 `inject` 用的是同名常量。
 */
const PET_EMOTION_KEY = 'pet:emotion'

/**
 * 表情强度倍率（soft 0.7 / normal 1 / strong 1.3）的注入通道。
 * 与 PET_EMOTION_KEY 同理走 provide/inject：VoiceAvatar 在 /voice 页与浮窗共用，
 * 默认值 1 保证无 provider 的宿主行为不变。key 必须与 VoiceAvatar 逐字一致。
 */
const PET_INTENSITY_KEY = 'pet:emotionIntensity'

type AvatarState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error'
type AvatarExpression = 'neutral' | 'smile' | 'sad'

interface PetView {
  state: AvatarState
  expression: AvatarExpression
  scanning: boolean
}

/** §8.3 映射表：hide 不进入画面（走淡出卸载），这里给一个不闪的占位。
 *  最后 6 条是 PET-14 的情绪态（卡 动作 4 的定案表），附加姿势经 `pet_emotion` 注入给 VoiceAvatar。 */
const MAP: Record<PetState, PetView> = {
  idle: { state: 'idle', expression: 'neutral', scanning: false },
  listen: { state: 'listening', expression: 'neutral', scanning: false },
  think: { state: 'thinking', expression: 'neutral', scanning: false },
  speak: { state: 'speaking', expression: 'neutral', scanning: false },
  success: { state: 'idle', expression: 'smile', scanning: false },
  fail: { state: 'error', expression: 'sad', scanning: false },
  scan: { state: 'thinking', expression: 'neutral', scanning: true },
  dodge: { state: 'idle', expression: 'neutral', scanning: false },
  hide: { state: 'idle', expression: 'neutral', scanning: false },
  emo_neutral: { state: 'idle', expression: 'neutral', scanning: false },
  emo_happy: { state: 'idle', expression: 'smile', scanning: false },
  emo_excited: { state: 'idle', expression: 'smile', scanning: false },
  emo_sad: { state: 'idle', expression: 'sad', scanning: false },
  emo_worried: { state: 'thinking', expression: 'sad', scanning: false },
  emo_shy: { state: 'idle', expression: 'smile', scanning: false },
  emo_surprised: { state: 'idle', expression: 'neutral', scanning: false },
  emo_angry: { state: 'idle', expression: 'sad', scanning: false },
  emo_confused: { state: 'thinking', expression: 'neutral', scanning: false },
  emo_sleepy: { state: 'idle', expression: 'neutral', scanning: false },
  emo_proud: { state: 'idle', expression: 'smile', scanning: false }
}

/** 情绪态前缀：`emo_<tag>` 是浮窗与主窗口之间唯一的「情绪载带」（payload 结构不变） */
const EMOTION_PREFIX = 'emo_'

/** 情绪标签（与后端 emotion.py / stores/pet.ts 同源；2026-12-16 扩到 11 档） */
const EMOTION_TAGS: readonly PetEmotion[] = EMOTION_LABELS

/** 情绪动作 2.4s 后自动回落 idle（2026-12-16 延长，避免表情刚出现就消失） */
const EMOTION_HOLD_MS = 2400

/** 动作 5：同一情绪 10s 内最多触发 1 次，避免连续消息抖动 */
const EMOTION_COOLDOWN_MS = 10_000

/** 忙态（优先级 speaking > listening > thinking > 情绪 > idle）：情绪不得打断它们 */
const EMOTION_BLOCKED_STATES: readonly PetState[] = ['speak', 'listen', 'think', 'hide']

function is_emotion_state(value: PetState): boolean {
  return value.startsWith(EMOTION_PREFIX)
}

/** `emo_happy` → `'happy'`；非法后缀回落 `neutral` 并记 warn（动作 6：不抛异常） */
function emotion_of_state(value: PetState): PetEmotion {
  const tag = value.slice(EMOTION_PREFIX.length)
  if (!(EMOTION_TAGS as readonly string[]).includes(tag)) {
    console.warn(`[pet] 未知情绪态 ${value}，回落 neutral`)
    return 'neutral'
  }
  return tag as PetEmotion
}

interface PetStatePayload {
  state?: PetState
  text?: string
  level?: number
  turn_id?: string
}

interface RectSource {
  rect: () => Rect | null
}

/** D-4 用到的 Tauri window 只读 API 子集；权限由 capabilities 的 `core:default` 覆盖
 *  （allow-current-monitor / allow-outer-position / allow-inner-size），不需要新增 IPC。 */
interface PhysicalPoint {
  x: number
  y: number
}

interface PhysicalSize {
  width: number
  height: number
}

interface MonitorInfo {
  workArea?: { position: PhysicalPoint; size: PhysicalSize }
}

interface TauriWindowHandle {
  currentMonitor?: () => Promise<MonitorInfo | null>
  outerPosition?: () => Promise<PhysicalPoint>
  innerSize?: () => Promise<PhysicalSize>
}

interface TauriApi {
  core?: { invoke?: (name: string, args?: Record<string, unknown>) => Promise<unknown> }
  event?: { listen?: (event: string, handler: (e: { payload: unknown }) => void) => Promise<() => void> }
  window?: { getCurrentWindow?: () => TauriWindowHandle }
}

function tauri(): TauriApi | null {
  return (window as unknown as { __TAURI__?: TauriApi }).__TAURI__ ?? null
}

/** 浏览器直开时 __TAURI__ 不存在 → 静默返回，页面照常渲染 */
function invoke(cmd: string, args: Record<string, unknown>): void {
  const t = tauri()
  if (!t?.core?.invoke) return
  t.core.invoke(cmd, args).catch((err: unknown) => {
    console.warn(`[pet] ${cmd} 调用失败`, err)
    // 浮窗没有可读控制台：把失败原因经既有可用的 pet_dispatch 回传给壳（Rust 打到 stderr）
    if (cmd !== 'pet_dispatch' && t.core?.invoke) {
      void t.core
        .invoke('pet_dispatch', {
          state: 'debug',
          text: `${cmd}: ${err instanceof Error ? err.message : String(err)}`
        })
        .catch(() => {})
    }
  })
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
/** 最近一次派发的轮次标识（设计 §5.3 payload.turn_id；只用于排障时对齐「哪条回复演了哪个表情」） */
const turn_id = ref('')

/* ---------------- PET-14 · 情绪演出（回落 / 冷却 / 优先级） ---------------- */

/** 注入给 VoiceAvatar 的情绪叠加层（业务态一律复位为 neutral） */
const pet_emotion = ref<PetEmotion>('neutral')
provide<Ref<PetEmotion>>(PET_EMOTION_KEY, pet_emotion)

/* ---------------- P0-2 · 表情强度（轻 / 中 / 强，持久化） ---------------- */

const PET_INTENSITY_STORE_KEY = 'verbot.pet.emotionIntensity'
const INTENSITY_FACTORS = { soft: 0.7, normal: 1, strong: 1.3 } as const
type EmotionIntensity = keyof typeof INTENSITY_FACTORS
const INTENSITY_TAGS: readonly EmotionIntensity[] = ['soft', 'normal', 'strong']

function is_intensity(value: unknown): value is EmotionIntensity {
  return typeof value === 'string' && (INTENSITY_TAGS as readonly string[]).includes(value)
}

/** localStorage 被手改成任意值 → 一律回落 normal（与 read_ratio 同口径） */
function read_intensity(): EmotionIntensity {
  try {
    const raw = window.localStorage.getItem(PET_INTENSITY_STORE_KEY)
    return is_intensity(raw) ? raw : 'normal'
  } catch {
    return 'normal'
  }
}

const emotion_intensity = ref<EmotionIntensity>(read_intensity())
const emotion_factor = computed<number>(() => INTENSITY_FACTORS[emotion_intensity.value])
provide<Ref<number>>(PET_INTENSITY_KEY, emotion_factor)

function set_intensity(value: EmotionIntensity): void {
  if (!is_intensity(value)) return
  emotion_intensity.value = value
}

watch(emotion_intensity, (v) => {
  try {
    window.localStorage.setItem(PET_INTENSITY_STORE_KEY, v)
  } catch {
    /* 隐私模式等写入失败不影响本次会话 */
  }
})

/** 回落定时器：只保留一个，连续新消息刷新它（动作 5「不叠加」） */
let emotion_timer = 0
/** 每个情绪标签最近一次触发时刻（冷却判据；按白名单动态初始化，扩档不必改这里） */
const emotion_last_at: Record<PetEmotion, number> = Object.fromEntries(
  EMOTION_LABELS.map((tag) => [tag, 0])
) as Record<PetEmotion, number>

function clear_emotion(): void {
  if (emotion_timer) {
    window.clearTimeout(emotion_timer)
    emotion_timer = 0
  }
  pet_emotion.value = 'neutral'
}

/** 到点回落：情绪叠加层无条件清掉；状态标签只在「还在演情绪」时才回落，别把中途进来的业务态拉回 idle */
function fall_back_to_idle(): void {
  emotion_timer = 0
  pet_emotion.value = 'neutral'
  if (!is_emotion_state(pet_state.value)) return
  apply_state('idle')
  schedule_emit()
}

/**
 * 情绪派发：忙态（speak/listen/think/hide）优先 → 丢弃；同一情绪 10s 内只演一次。
 * @returns 是否真的演了（false = 被优先级或冷却拦下）
 */
function try_emotion(next: PetState): boolean {
  const tag = emotion_of_state(next)
  if (EMOTION_BLOCKED_STATES.includes(pet_state.value)) {
    console.warn(`[pet] ${pet_state.value} 进行中，情绪 ${tag} 丢弃（不排队）`)
    return false
  }
  const now = Date.now()
  if (now - emotion_last_at[tag] < EMOTION_COOLDOWN_MS) {
    // 冷却：不重置正在演的定时器，也不重演（连续消息抖动比慢半拍更难看）
    if (pet_state.value !== next) console.warn(`[pet] 情绪 ${tag} 10s 内已触发过，丢弃`)
    return false
  }
  emotion_last_at[tag] = now
  pet_emotion.value = tag
  apply_state(next)
  if (emotion_timer) window.clearTimeout(emotion_timer)
  emotion_timer = window.setTimeout(fall_back_to_idle, EMOTION_HOLD_MS)
  return true
}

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
const panel_ref = ref<RectSource | null>(null)

/** 形象尺寸档位：相对 100% 的比例；窗口尺寸由 Rust 按同一比例缩放，
 *  VoiceAvatar 的 zoom 是「角色高度占容器高度」的倍率（见其 fit()），
 *  容器随窗口一起放大时视觉已按比例放大，不能再乘 ratio（否则大档位会被双重放大并被裁切）。 */
const PET_ZOOM_KEY = 'verbot.pet.zoom'
const PET_RATIOS: readonly number[] = [0.3, 0.5, 1]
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

/* ---------------- 手动表情/动作面板（左键点击浮窗） ---------------- */
const panel_open = ref(false)
const panel_pos = reactive({ x: 0, y: 0 })
/** 手动情绪演出时长：比自动情绪（1.6s）略长，手点之后要看得清 */
const MANUAL_EMOTION_HOLD_MS = 3200

/* ---------------- P1-1 · 双击分部位互动 ---------------- */

/** 双击触发的演出时长（短促反馈，不抢面板） */
const PART_EMOTION_HOLD_MS = 1600
/**
 * 单击延迟：留出双击判定窗口。浏览器先派发 detail=1 的 click、再派发 detail=2，
 * 若单击立即开面板，双击的第一下会让面板闪一下再被收起。
 */
const ACTIVATE_DELAY_MS = 260

/**
 * 双击落点 → 表情（按轮廓命中区的纵向三等分）：
 * 上=头 → 害羞（被摸头），中=脸 → 惊讶，下=身体 → 生气（被戳）。
 */
function part_emotion_at(client_y: number): PetEmotion {
  const r = stage_ref.value?.rect() ?? null
  // 模型未就绪 / 轮廓未采到时，退回整窗三等分（浮窗几乎铺满，误差可接受）
  const top = r?.y ?? 0
  const height = r?.h || window.innerHeight || 1
  const ratio = (client_y - top) / height
  if (ratio < 1 / 3) return 'shy'
  if (ratio < 2 / 3) return 'surprised'
  return 'angry'
}

/* ---------------- P0-3 · 调试：循环演示 ---------------- */

const LOOP_INTERVAL_MS = 2000
/** 略短于间隔，留 100ms 让两档之间看得见「回正 → 下一档」 */
const LOOP_HOLD_MS = 1900
const loop_demo = ref(false)
/** 循环从哪一档开始（中性 → 开心 → … 顺序走一圈，便于逐档比对） */
const loop_index = ref(0)
let loop_timer = 0

function stop_loop_demo(): void {
  loop_demo.value = false
  if (loop_timer) {
    window.clearTimeout(loop_timer)
    loop_timer = 0
  }
}

function tick_loop_demo(): void {
  loop_timer = 0
  if (!loop_demo.value) return
  const tag = EMOTION_TAGS[loop_index.value % EMOTION_TAGS.length]
  loop_index.value = (loop_index.value + 1) % EMOTION_TAGS.length
  manual_emotion(tag, LOOP_HOLD_MS)
  loop_timer = window.setTimeout(tick_loop_demo, LOOP_INTERVAL_MS)
}

function toggle_loop_demo(): void {
  if (loop_demo.value) {
    stop_loop_demo()
    return
  }
  loop_demo.value = true
  loop_index.value = 0
  tick_loop_demo()
}

/* ---------------- P1-2 · 空闲随机微表情 ---------------- */

const PET_IDLE_EMOTION_KEY = 'verbot.pet.idleEmotion'
const IDLE_EMOTION_MIN_MS = 20_000
const IDLE_EMOTION_MAX_MS = 40_000
/** 空闲微表情时长：比手动短，像「走神一下」 */
const IDLE_EMOTION_HOLD_MS = 1800
const IDLE_EMOTION_POOL: readonly PetEmotion[] = ['happy', 'shy', 'confused', 'sleepy', 'proud']

/** 布尔开关的 localStorage 读取：缺省值由调用方给，异常一律回落缺省 */
function read_flag(key: string, fallback: boolean): boolean {
  try {
    const raw = window.localStorage.getItem(key)
    if (raw === null) return fallback
    return raw === '1'
  } catch {
    return fallback
  }
}

const idle_emotion_enabled = ref<boolean>(read_flag(PET_IDLE_EMOTION_KEY, true))
let idle_emotion_timer = 0

watch(idle_emotion_enabled, (on) => {
  try {
    window.localStorage.setItem(PET_IDLE_EMOTION_KEY, on ? '1' : '0')
  } catch {
    /* 隐私模式等写入失败不影响本次会话 */
  }
  if (on) schedule_idle_emotion()
  else clear_idle_emotion_timer()
})

function toggle_idle_emotion(): void {
  idle_emotion_enabled.value = !idle_emotion_enabled.value
}

function clear_idle_emotion_timer(): void {
  if (idle_emotion_timer) {
    window.clearTimeout(idle_emotion_timer)
    idle_emotion_timer = 0
  }
}

/** 深夜（22:00–6:00）把池子向「困倦」倾斜，其余时段均匀分布 */
function pick_idle_emotion(): PetEmotion {
  const hour = new Date().getHours()
  const pool: readonly PetEmotion[] =
    hour >= 22 || hour < 6
      ? ['sleepy', 'sleepy', 'sleepy', 'confused', 'shy']
      : IDLE_EMOTION_POOL
  return pool[Math.floor(Math.random() * pool.length)]
}

/** 只保留一个定时器：任何状态变化都重排，避免两次演出撞车 */
function schedule_idle_emotion(): void {
  clear_idle_emotion_timer()
  if (disposed || !visible.value || !idle_emotion_enabled.value) return
  const span = IDLE_EMOTION_MAX_MS - IDLE_EMOTION_MIN_MS
  idle_emotion_timer = window.setTimeout(
    fire_idle_emotion,
    IDLE_EMOTION_MIN_MS + Math.random() * span
  )
}

function fire_idle_emotion(): void {
  idle_emotion_timer = 0
  if (disposed || !visible.value || !idle_emotion_enabled.value) return
  // 忙态 / 面板或菜单开着 / 正在演别的表情 / 循环演示中 → 本轮跳过，重新排期
  if (
    panel_open.value ||
    menu_open.value ||
    loop_demo.value ||
    pet_state.value !== 'idle' ||
    pet_emotion.value !== 'neutral'
  ) {
    schedule_idle_emotion()
    return
  }
  manual_emotion(pick_idle_emotion(), IDLE_EMOTION_HOLD_MS)
  schedule_idle_emotion()
}

watch(visible, (on) => {
  if (on) {
    schedule_idle_emotion()
    return
  }
  // 浮窗收起时：空闲随机与循环演示都不该继续空转
  clear_idle_emotion_timer()
  stop_loop_demo()
})

/* ---------------- P2-1 · 全屏免打扰 ---------------- */

/**
 * P2：全屏应用（游戏 / 视频 / 会议）在前台时由 Rust 自动收起浮窗，退出全屏再恢复。
 * 开关持久化在前端，挂载时下发给壳；Rust 默认也是开，所以浏览器直开时行为不变。
 */
const PET_DND_KEY = 'verbot.pet.dnd'
const dnd_enabled = ref<boolean>(read_flag(PET_DND_KEY, true))

watch(dnd_enabled, (on) => {
  try {
    window.localStorage.setItem(PET_DND_KEY, on ? '1' : '0')
  } catch {
    /* 隐私模式等写入失败不影响本次会话 */
  }
})

function toggle_dnd(): void {
  dnd_enabled.value = !dnd_enabled.value
  invoke('pet_set_dnd', { enabled: dnd_enabled.value })
}

/* ---------------- P2-3 · 边缘吸附开关（右键菜单） ---------------- */

const PET_SNAP_KEY = 'verbot.pet.snap'
const snap_enabled = ref<boolean>(read_flag(PET_SNAP_KEY, true))

// watch 只负责持久化；下发命令放在 toggle 里，点一下必定发一次，不依赖 watch 的调度时机
watch(snap_enabled, (on) => {
  try {
    window.localStorage.setItem(PET_SNAP_KEY, on ? '1' : '0')
  } catch {
    /* 隐私模式等写入失败不影响本次会话 */
  }
})

function toggle_snap(): void {
  snap_enabled.value = !snap_enabled.value
  invoke('pet_set_snap', { enabled: snap_enabled.value })
}

const MIN_INTERVAL = 100
/** PET-24 / G6-D1：待机低频上报间隔，≈4 次/秒（须 ≥200ms，远低于 MIN_INTERVAL 的 10/s 上限） */
const IDLE_EMIT_INTERVAL = 250
const HIDE_FADE = 200

let ro: ResizeObserver | null = null
let raf_id = 0
let timer_id = 0
let hide_timer = 0
let idle_emit_timer = 0
let last_emit = 0
let last_key = '[]'
let mq_ref: MediaQueryList | null = null
let unlisteners: Array<() => void> = []
let disposed = false

function collect_regions(): Rect[] {
  const out: Rect[] = []
  for (const src of [stage_ref.value, bubble_ref.value, handle_ref.value, menu_ref.value, panel_ref.value]) {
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

/**
 * D-4：尺寸档位中心锚定后，按所在显示器的工作区（屏幕边界减任务栏）夹紧窗口。
 * Rust 的 `pet_set_size_ratio` 主路径只校验禁区、不校验工作区，超小屏上中心锚定会把窗口推出屏幕；
 * 这里读实际几何后用既有 `pet_move_to`（物理像素，duration 0）把窗口拉回工作区，不新增 IPC。
 * 窗口比工作区还大时（超小屏 + 大档位）钉在工作区左上角，至少保证左上角可见。
 * 读数失败（浏览器直开 / 显示器枚举为空）静默跳过；返回下发的落点，无需移动时返回 null。
 * Tauri v2 全局 API：显示器 getter 是**模块函数** `window.__TAURI__.window.currentMonitor()`，
 * 不在 `getCurrentWindow()` 返回的 Window 实例上（实例只有 outerPosition/innerSize）。
 * PET-21 曾在实例上取它导致守卫恒真、运行时不可达（G-6 G6-D2），勿再踩。
 */
async function clamp_to_work_area(): Promise<PhysicalPoint | null> {
  const t = tauri()
  const win = t?.window?.getCurrentWindow?.()
  // TauriApi.window 的静态类型只声明了 getCurrentWindow；白名单禁止改函数外类型，
  // 这里就地收窄出模块函数（运行时实测存在），不动接口定义。
  const currentMonitor = (
    t?.window as { currentMonitor?: () => Promise<MonitorInfo | null> } | undefined
  )?.currentMonitor
  if (!currentMonitor || !win?.outerPosition || !win.innerSize) return null
  try {
    const [monitor, pos, size] = await Promise.all([
      currentMonitor(),
      win.outerPosition(),
      win.innerSize()
    ])
    const wa = monitor?.workArea
    if (!wa) return null
    const max_x = wa.position.x + wa.size.width - size.width
    const max_y = wa.position.y + wa.size.height - size.height
    // 窗口大于工作区时 max_* 会小于工作区原点，外层 Math.max 保证左上角不被推出
    const x = Math.max(wa.position.x, Math.min(pos.x, max_x))
    const y = Math.max(wa.position.y, Math.min(pos.y, max_y))
    if (x === pos.x && y === pos.y) return null
    invoke('pet_move_to', { x, y, duration_ms: 0 })
    return { x, y }
  } catch (err) {
    console.warn('[pet] 工作区夹紧读数失败，跳过', err)
    return null
  }
}

async function apply_ratio(v: number, old: number, seq: number): Promise<void> {
  const res = await invoke_checked('pet_set_size_ratio', { ratio: v })
  if (seq !== ratio_seq) return
  if (res.ok) {
    // D-4：中心锚定完成后无条件夹紧一次（四档都走这里，冷启动的 100% 档同样适用）
    await clamp_to_work_area()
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
  if (panel_open.value) close_panel()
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

/* ---------------- 手动表情/动作：面板开关与执行 ---------------- */

/** 单击延迟开面板的定时器（双击判定窗口内可取消） */
let activate_timer = 0

function clear_activate_timer(): void {
  if (activate_timer) {
    window.clearTimeout(activate_timer)
    activate_timer = 0
  }
}

function open_panel_at(x: number, y: number): void {
  panel_pos.x = Math.round(x)
  panel_pos.y = Math.round(y)
  panel_open.value = true
  schedule_emit()
  void nextTick(clamp_panel)
}

/**
 * 左键点角色：单击开/收面板；双击按落点部位演一个短表情（不开面板）。
 * 双击判定用 click.detail（浏览器已替我们数了连击），第一下延迟 ACTIVATE_DELAY_MS 才开面板，
 * 否则「先弹面板 → 第二下又被收起」会闪一下。
 * 面板/菜单开着时优先收起（此时不做双击判定，保持「点空白先关浮层」的直觉）。
 */
function on_stage_activate(e: MouseEvent): void {
  if (menu_open.value) {
    close_menu()
    return
  }
  if (panel_open.value) {
    close_panel()
    return
  }
  if (e.detail >= 2) {
    clear_activate_timer()
    manual_emotion(part_emotion_at(e.clientY), PART_EMOTION_HOLD_MS)
    return
  }
  clear_activate_timer()
  const x = e.clientX
  const y = e.clientY
  activate_timer = window.setTimeout(() => {
    activate_timer = 0
    open_panel_at(x, y)
  }, ACTIVATE_DELAY_MS)
}

/** 与 clamp_menu 同口径：按面板实测尺寸夹回窗口内，靠边自动内收 */
function clamp_panel(): void {
  const r = panel_ref.value?.rect() ?? null
  if (!r) return
  const max_x = Math.max(4, window.innerWidth - r.w - 4)
  const max_y = Math.max(4, window.innerHeight - r.h - 4)
  const nx = Math.min(Math.max(4, panel_pos.x), max_x)
  const ny = Math.min(Math.max(4, panel_pos.y), max_y)
  if (nx === panel_pos.x && ny === panel_pos.y) return
  panel_pos.x = nx
  panel_pos.y = ny
  schedule_emit()
}

function close_panel(): void {
  panel_open.value = false
  // 循环演示只在面板开着时有意义：关面板就停，避免用户以为「关掉还在自动演」
  stop_loop_demo()
  schedule_emit()
}

/**
 * 手点表情：绕过 10s 冷却与忙态丢弃（用户主动触发，优先级最高），
 * 但仍走同一条回落链路（默认 MANUAL_EMOTION_HOLD_MS 后回 idle），不叠加第二个定时器。
 * @param hold_ms 演出时长；双击分部位 / 循环演示 / 空闲微表情各自有自己的时长
 */
function manual_emotion(tag: PetEmotion, hold_ms: number = MANUAL_EMOTION_HOLD_MS): void {
  clear_emotion()
  emotion_last_at[tag] = Date.now()
  pet_emotion.value = tag
  apply_state(`emo_${tag}` as PetState)
  emotion_timer = window.setTimeout(fall_back_to_idle, hold_ms)
}

function on_pick(kind: 'emotion' | 'clip', value: string): void {
  if (kind === 'emotion') manual_emotion(value as PetEmotion)
  else console.warn(`[pet] 动作已下线，忽略 clip：${value}`)
  close_panel()
}

/** 主窗口/后端下发的表情（AI 自主控制）：text 更新气泡，emotion 立即演出；clip 已下线 */
function on_pet_action(payload: unknown): void {
  // 用户把浮窗收起来时不强行演出（AI 动作不得把宠物叫醒）
  if (!visible.value) return
  const p = (payload ?? {}) as { clip?: unknown; text?: unknown; emotion?: unknown }
  if (typeof p.text === 'string') text.value = p.text
  if (typeof p.emotion === 'string' && (EMOTION_TAGS as readonly string[]).includes(p.emotion)) {
    manual_emotion(p.emotion as PetEmotion)
  }
  if (typeof p.clip === 'string' && p.clip) {
    console.warn(`[pet] 动作已下线，忽略 clip：${p.clip}`)
  }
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
  if (p.state && p.state in MAP) {
    if (is_emotion_state(p.state)) {
      // 情绪态：文案照更新（气泡跟的是这一条回复），演出则受优先级与冷却约束
      try_emotion(p.state)
    } else {
      // 业务态：清掉情绪叠加与回落定时器，避免 1.6s 到点把 speak/listen 拉回 idle
      clear_emotion()
      apply_state(p.state)
    }
  }
  text.value = typeof p.text === 'string' ? p.text : ''
  level.value = typeof p.level === 'number' ? p.level : 0
  if (p.turn_id !== undefined) turn_id.value = String(p.turn_id)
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

  // 冷启动恢复上次档位：无条件下发一次，100% 档也必须调（D-2）。
  // 页面 reload 不会重建 Rust 窗口，若 stored=1 而窗口停在上次的其它档位，跳过 apply_ratio
  // 就不会缩回 100%；且 pet_ratio 值未变不触发 watch，用户只能「先选别的档再选回来」。
  // 非 100% 档若当前布局放不下，同样回退 100% 并提示原因。
  {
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

  // P1-2：空闲随机微表情从挂载起排期（开关关闭时 schedule 内部直接返回）
  schedule_idle_emotion()
  // P2-1：把持久化的免打扰开关同步给壳（Rust 默认开，这里只处理用户关掉的情况）
  invoke('pet_set_dnd', { enabled: dnd_enabled.value })
  // P2-3：吸附开关同理，关掉后拖到哪停在哪
  invoke('pet_set_snap', { enabled: snap_enabled.value })

  // PET-24 / G6-D1：低频周期上报。rect() 原本只在事件时被读 → 长待机无事件时 IPC 冻结
  // （冷启动停 55%/90% 保守矩形，有事件后停在该次实测值），而 Rust 的命中判定用的是 IPC 值。
  // 复用 schedule_emit 的 100ms 节流与 last_key 去重：轮廓稳态时不发，摆动时约 4 次/秒刷新；
  // 只消除待机冻结，不承诺 <8px 恒达标（同帧稳健性留 G-6 复测）。
  idle_emit_timer = window.setInterval(() => {
    if (disposed || !visible.value) return
    schedule_emit()
  }, IDLE_EMIT_INTERVAL)

  const t = tauri()
  if (!t?.event?.listen) return
  const pairs: Array<[string, (e: { payload: unknown }) => void]> = [
    ['pet://state', (e) => on_pet_state(e.payload)],
    ['pet://action', (e) => on_pet_action(e.payload)],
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

  // 启动默认显示：Rust 侧 pet 窗口创建即隐藏，挂载订阅完成后自叫醒一次（用户裁决默认常在）。
  invoke('pet_set_visible', { visible: true })
})

onBeforeUnmount(() => {
  disposed = true
  ro?.disconnect()
  ro = null
  if (raf_id) cancelAnimationFrame(raf_id)
  if (timer_id) window.clearTimeout(timer_id)
  if (hide_timer) window.clearTimeout(hide_timer)
  if (idle_emit_timer) {
    window.clearInterval(idle_emit_timer)
    idle_emit_timer = 0
  }
  // PET-14：卸载清掉情绪回落定时器，不留孤儿 timeout（动作 5）
  if (emotion_timer) {
    window.clearTimeout(emotion_timer)
    emotion_timer = 0
  }
  // P0-3 / P1-1 / P1-2：循环演示、单击延迟、空闲随机一律随卸载清掉
  stop_loop_demo()
  clear_activate_timer()
  clear_idle_emotion_timer()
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
        @activate="on_stage_activate"
        @contextmenu="on_contextmenu"
      />
    </div>
    <SpeechBubble ref="bubble_ref" class="pet-window__bubble" :text="text" :tone="tone" />
    <!-- P1-3：拖窗口的起止给一个短表情反馈（惊讶 → 害羞） -->
    <DragHandle
      ref="handle_ref"
      @drag-start="manual_emotion('surprised')"
      @drag-end="manual_emotion('shy', PART_EMOTION_HOLD_MS)"
    />
    <PetActionPanel
      ref="panel_ref"
      :open="panel_open"
      :current="pet_emotion"
      :intensity="emotion_intensity"
      :loop="loop_demo"
      :idle="idle_emotion_enabled"
      :dnd="dnd_enabled"
      :style="{ left: panel_pos.x + 'px', top: panel_pos.y + 'px' }"
      @pick="on_pick"
      @close="close_panel"
      @update:intensity="set_intensity"
      @toggle-loop="toggle_loop_demo"
      @toggle-idle="toggle_idle_emotion"
      @toggle-dnd="toggle_dnd"
    />
    <PetSizeMenu
      ref="menu_ref"
      v-model="pet_ratio"
      :open="menu_open"
      :dnd="dnd_enabled"
      :snap="snap_enabled"
      :style="{ left: menu_pos.x + 'px', top: menu_pos.y + 'px' }"
      @close="close_menu"
      @toggle-dnd="toggle_dnd"
      @toggle-snap="toggle_snap"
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