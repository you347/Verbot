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
import DragHandle from '@/components/pet/DragHandle.vue'
import type { PetEmotion, PetState, Rect } from '@/components/pet/types'
import { useMotionPlayer } from '@/components/pet/useMotionPlayer'
import { CLIPS } from '@/components/pet/motionClips'

/**
 * PET-14：情绪标签 → VoiceAvatar 附加姿势的注入通道。
 * 为什么走 provide/inject 而不是 prop：中间层 `PetStage.vue` 的 prop 类型是
 * 「5 态 / 3 表情」的窄联合，且它不在本卡（也不在任何 Lane）的可写白名单里；
 * 情绪是跨层的展示态，不该由 PetStage 负责透传，inject 正好不动它一行。
 * key 用字符串常量：`components/pet/types.ts` 依设计 §5.3 必须保持零运行时代码，
 * 不能在那里放 `Symbol()`。VoiceAvatar.vue 的 `inject` 用的是同名常量。
 */
const PET_EMOTION_KEY = 'pet:emotion'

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
  emo_shy: { state: 'idle', expression: 'smile', scanning: false }
}

/** 情绪态前缀：`emo_<tag>` 是浮窗与主窗口之间唯一的「情绪载带」（payload 结构不变） */
const EMOTION_PREFIX = 'emo_'

/** 6 个合法情绪标签（白名单，与后端 emotion.py 同源；未匹配一律 neutral） */
const EMOTION_TAGS: readonly PetEmotion[] = ['neutral', 'happy', 'excited', 'sad', 'worried', 'shy']

/** 动作 5：情绪动作 1.2s~2.0s 后自动回落 idle，取区间中位 1.6s */
const EMOTION_HOLD_MS = 1600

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
/** 最近一次派发的轮次标识（设计 §5.3 payload.turn_id；只用于排障时对齐「哪条回复演了哪个表情」） */
const turn_id = ref('')

/* ---------------- PET-14 · 情绪演出（回落 / 冷却 / 优先级） ---------------- */

/** 注入给 VoiceAvatar 的情绪叠加层（业务态一律复位为 neutral） */
const pet_emotion = ref<PetEmotion>('neutral')
provide<Ref<PetEmotion>>(PET_EMOTION_KEY, pet_emotion)

/* ---------------- PET-32 / Wave7 · 动作 player 接线 + 启动 greet ---------------- */
/**
 * 动作时间线 runner（Lane C）+ clips（Lane B）。provide 两个冻结字符串通道给 VoiceAvatar（Lane A）inject：
 * motion_active 供 gaze 门控、motion_overlay 供目标合并最后一层。key 与 A 的 inject 同名、不进 types.ts。
 * player 自有 rAF，独立于 avatar frame；这里只实例化与接线，不重写 A/B/C。
 */
const player = useMotionPlayer(CLIPS)
provide('pet:motion-active', player.active)
provide('pet:motion-overlay', player.overlay)
/** 启动 greet 仅一次/mount（§1.6）；后续 visible toggle 不重播 */
let greeted = false

/** 回落定时器：只保留一个，连续新消息刷新它（动作 5「不叠加」） */
let emotion_timer = 0
/** 每个情绪标签最近一次触发时刻（冷却判据） */
const emotion_last_at: Record<PetEmotion, number> = {
  neutral: 0, happy: 0, excited: 0, sad: 0, worried: 0, shy: 0
}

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

/**
 * D-4：尺寸档位中心锚定后，按所在显示器的工作区（屏幕边界减任务栏）夹紧窗口。
 * Rust 的 `pet_set_size_ratio` 主路径只校验禁区、不校验工作区，超小屏上中心锚定会把窗口推出屏幕；
 * 这里读实际几何后用既有 `pet_move_to`（物理像素，duration 0）把窗口拉回工作区，不新增 IPC。
 * 窗口比工作区还大时（超小屏 + 150%）钉在工作区左上角，至少保证左上角可见。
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

  // PET-32 / Wave7 §1.6：启动首次可见播一次 greet（微笑+鞠躬+身体摆动，物理带手/袖）。
  // 仅一次/mount；reduced-motion 时 play 恒 false 由 C 保证，不另判；不在 on_pet_visible 里重播。
  if (!greeted) {
    greeted = true
    player.play('greet')
  }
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
  // PET-14：卸载必须清掉情绪回落定时器，不留孤儿 timeout（动作 5）
  if (emotion_timer) {
    window.clearTimeout(emotion_timer)
    emotion_timer = 0
  }
  // PET-32：卸载清动作 player 的 rAF 与 visibility 监听，不留孤儿（§1.3 dispose）
  player.dispose()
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