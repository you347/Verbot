<script setup lang="ts">
/**
 * 本文件用途：语音助手的「形象」组件（Live2D 立绘 + 状态驱动）。
 * 依据：
 *   - 资产来自仓库内 desktopPet-master（胡桃 Live2D 模型，Cubism 4/5，109 个参数）；
 *   - 参数语义见 desktopPet-master/胡桃模型参数完整参考.md（ParamMouthOpenY / ParamEyeLOpen 等）；
 *   - 引擎为 Cubism 官方 Web 运行时 + pixi-live2d-display，作为静态资源放在 public/live2d/engine，
 *     不进主包（只在语音页按需注入 script，避免每个页面都背 600KB 运行时）。
 * 主要责任：
 *   1. 惰性加载引擎与模型，加载中显示骨架、失败降级为静态立绘（不黑屏、不假装成功）；
 *   2. 把业务状态（待机/聆听/思考/播报/异常）翻译成参数目标值，逐帧缓动逼近；
 *   3. 视线跟随指针、随机眨眼、呼吸起伏、播报时口型开合（装饰性，不是真实音素对齐）；
 *   4. PET-14（Wave 4 Lane A）：接收浮窗注入的情绪标签，叠加 6 档「附加姿势 + 表情」，
 *      只使用 `current` 里已有的 20 个参数，`prefers-reduced-motion` 下只切表情不做位移。
 * 边界：模型体积约 12MB（moc3 8.3MB 无法压缩 + 贴图 4MB），只在语音页加载一次；
 *      浮球用的是 portrait.png，不触发这里。
 */

import { computed, inject, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import type { Ref } from 'vue'
import type { PetEmotion } from '@/components/pet/types'

type AvatarState = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error'
type AvatarExpression = 'neutral' | 'smile' | 'sad'

/**
 * PET-14：浮窗侧（`views/PetWindow.vue`）把情绪标签经 provide 送进来。
 * key 必须与 PetWindow 的同名常量逐字一致——不能放进 `components/pet/types.ts`，
 * 那里按设计 §5.3 要求保持「零运行时代码」，不能放 `Symbol()`。
 * 默认值 ref('neutral')：/voice 页等**没有 provider** 的宿主行为与改动前完全一致
 * （neutral 叠加层是空表，不覆盖任何参数）。
 */
const PET_EMOTION_KEY = 'pet:emotion'

const props = withDefaults(
  defineProps<{
    state?: AvatarState
    level?: number
    zoom?: number
    expression?: AvatarExpression
    scanning?: boolean
    paused?: boolean
  }>(),
  {
    state: 'idle',
    level: 0,
    zoom: 0.55,
    expression: 'neutral',
    scanning: false,
    paused: false
  }
)

const ENGINE_BASE = '/live2d/engine'
const MODEL_URL = '/live2d/hutao/hutao.model3.json'
const PORTRAIT_URL = '/live2d/hutao/portrait.png'

const stage_ref = ref<HTMLDivElement | null>(null)
const loading = ref(true)
const failed = ref(false)
const error_text = ref('')

interface CoreModelLike {
  setParameterValueById(id: string, value: number, weight?: number): void
  getParameterValueById(id: string): number
}

interface Live2DModelLike {
  internalModel: { coreModel: CoreModelLike }
  anchor: { set(x: number, y: number): void }
  scale: { x: number; y: number; set(value: number): void }
  width: number
  height: number
  x: number
  y: number
  destroy(options?: boolean): void
}

interface PixiAppLike {
  stage: { addChild(child: unknown): void }
  view: HTMLCanvasElement
  renderer: { width: number; height: number; resize(w: number, h: number): void }
  destroy(removeView?: boolean, options?: Record<string, unknown>): void
}

/** 引擎脚本只注入一次：多组件实例 / 路由来回切换都复用同一个 Promise */
let engine_promise: Promise<void> | null = null

function inject_script(src: string): Promise<void> {
  const existing = document.querySelector<HTMLScriptElement>(`script[data-voice-avatar="${src}"]`)
  if (existing) {
    return existing.dataset.loaded === '1'
      ? Promise.resolve()
      : new Promise((resolve, reject) => {
          existing.addEventListener('load', () => resolve(), { once: true })
          existing.addEventListener('error', () => reject(new Error(`脚本加载失败：${src}`)), {
            once: true
          })
        })
  }
  return new Promise((resolve, reject) => {
    const el = document.createElement('script')
    el.src = src
    el.async = false
    el.dataset.voiceAvatar = src
    el.addEventListener(
      'load',
      () => {
        el.dataset.loaded = '1'
        resolve()
      },
      { once: true }
    )
    el.addEventListener('error', () => reject(new Error(`脚本加载失败：${src}`)), { once: true })
    document.head.appendChild(el)
  })
}

/** 顺序固定：core → pixi → cubism4（cubism4 挂载 PIXI.live2d，必须最后） */
function ensure_engine(): Promise<void> {
  if (!engine_promise) {
    engine_promise = (async () => {
      await inject_script(`${ENGINE_BASE}/live2dcubismcore.min.js`)
      await inject_script(`${ENGINE_BASE}/pixi.min.js`)
      await inject_script(`${ENGINE_BASE}/cubism4.min.js`)
    })().catch((err: unknown) => {
      engine_promise = null
      throw err
    })
  }
  return engine_promise
}

const app = shallowRef<PixiAppLike | null>(null)
const model = shallowRef<Live2DModelLike | null>(null)

/** 当前参数值（逐帧缓动到目标值，避免状态切换时表情瞬跳） */
const current: Record<string, number> = {
  ParamMouthOpenY: 0,
  ParamMouthForm: 0.2,
  ParamEyeLOpen: 1,
  ParamEyeROpen: 1,
  ParamEyeLSmile: 0,
  ParamEyeRSmile: 0,
  ParamAngleX: 0,
  ParamAngleY: 0,
  ParamAngleZ: 0,
  ParamEyeBallX: 0,
  ParamEyeBallY: 0,
  ParamBrowLForm: 0,
  ParamBrowRForm: 0,
  ParamBrowLAngle: 0,
  ParamBrowRAngle: 0,
  Param37: 0,
  Param38: 0,
  ParamBreath: 0.5,
  ParamBodyAngleX: 0,
  ParamBodyAngleZ: 0
}

/** 状态 → 表情目标值（数值依据模型参数参考；物理组参数一律不碰，交给物理引擎） */
function pose_of(state: AvatarState): Record<string, number> {
  switch (state) {
    case 'listening':
      return {
        ParamMouthForm: 0.05,
        ParamEyeLOpen: 1,
        ParamEyeROpen: 1,
        ParamEyeLSmile: 0,
        ParamEyeRSmile: 0,
        ParamAngleZ: 2.5,
        ParamBrowLForm: 0.2,
        ParamBrowRForm: 0.2,
        ParamBrowLAngle: 0.15,
        ParamBrowRAngle: 0.15,
        Param37: 0.5,
        Param38: 0,
        ParamEyeBallY: 0.12
      }
    case 'thinking':
      return {
        ParamMouthForm: -0.2,
        ParamEyeLOpen: 0.62,
        ParamEyeROpen: 0.62,
        ParamEyeLSmile: 0,
        ParamEyeRSmile: 0,
        ParamAngleZ: -3,
        ParamBrowLForm: -0.25,
        ParamBrowRForm: -0.25,
        ParamBrowLAngle: 0.45,
        ParamBrowRAngle: 0.45,
        Param37: 0.25,
        Param38: 0.35,
        ParamEyeBallX: -0.35,
        ParamEyeBallY: 0.3
      }
    case 'speaking':
      return {
        ParamMouthForm: 0.4,
        ParamEyeLOpen: 0.95,
        ParamEyeROpen: 0.95,
        ParamEyeLSmile: 0.35,
        ParamEyeRSmile: 0.35,
        ParamAngleZ: 1,
        ParamBrowLForm: 0.15,
        ParamBrowRForm: 0.15,
        ParamBrowLAngle: 0.1,
        ParamBrowRAngle: 0.1,
        Param37: 0.3,
        Param38: 0,
        ParamEyeBallY: 0.05
      }
    case 'error':
      return {
        ParamMouthForm: -0.65,
        ParamEyeLOpen: 0.78,
        ParamEyeROpen: 0.78,
        ParamEyeLSmile: 0,
        ParamEyeRSmile: 0,
        ParamAngleZ: -1.5,
        ParamBrowLForm: -0.85,
        ParamBrowRForm: -0.85,
        ParamBrowLAngle: -0.85,
        ParamBrowRAngle: -0.85,
        Param37: 0,
        Param38: 0,
        ParamEyeBallY: -0.1
      }
    case 'idle':
    default:
      return {
        ParamMouthForm: 0.3,
        ParamEyeLOpen: 1,
        ParamEyeROpen: 1,
        ParamEyeLSmile: 0.25,
        ParamEyeRSmile: 0.25,
        ParamAngleZ: 0,
        ParamBrowLForm: 0,
        ParamBrowRForm: 0,
        ParamBrowLAngle: 0,
        ParamBrowRAngle: 0,
        Param37: 0,
        Param38: 0,
        ParamEyeBallX: 0,
        ParamEyeBallY: 0
      }
  }
}

/**
 * 表情叠加层：只覆盖姿势表里已经存在的参数，不引入新参数，
 * 以免和状态姿势互相打架。neutral 返回空表 = 保持状态默认表情。
 */
function expression_of(expression: AvatarExpression): Record<string, number> {
  switch (expression) {
    case 'smile':
      return {
        ParamMouthForm: 0.75,
        ParamEyeLSmile: 0.85,
        ParamEyeRSmile: 0.85,
        ParamBrowLForm: 0.15,
        ParamBrowRForm: 0.15,
        ParamBrowLAngle: 0.1,
        ParamBrowRAngle: 0.1
      }
    case 'sad':
      return {
        ParamMouthForm: -0.5,
        ParamEyeLOpen: 0.8,
        ParamEyeROpen: 0.8,
        ParamEyeLSmile: 0,
        ParamEyeRSmile: 0,
        ParamBrowLForm: -0.6,
        ParamBrowRForm: -0.6,
        ParamBrowLAngle: -0.5,
        ParamBrowRAngle: -0.5
      }
    case 'neutral':
    default:
      return {}
  }
}

/* ------------------------------ PET-14 情绪叠加层 ------------------------------ */

/** 情绪标签（由 PetWindow 注入；无 provider 的宿主恒为 neutral → 叠加层是空表） */
const pet_emotion = inject<Ref<PetEmotion>>(PET_EMOTION_KEY, ref<PetEmotion>('neutral'))

/* ------------------------------ PET-29 演出 / 鼠标牵引分离 ------------------------------ */

/**
 * Wave7 §1.4：演出通道（Lane D 在 PetWindow provide；这里只消费）。
 * 与 PET_EMOTION_KEY 同口径：字符串常量、不进 types.ts；无 provider（/voice 页、浏览器直开）
 * 默认 false / null，渲染行为与改动前一致。
 */
const PET_MOTION_ACTIVE_KEY = 'pet:motion-active'
const PET_MOTION_OVERLAY_KEY = 'pet:motion-overlay'
const motion_active = inject<Ref<boolean>>(PET_MOTION_ACTIVE_KEY, ref(false))
const motion_overlay = inject<Ref<Record<string, number> | null>>(PET_MOTION_OVERLAY_KEY, ref(null))

/** Wave7 §1.5：演出中 = 情绪非 neutral / 非 idle 状态 / motion clip 播放中 */
const performing = computed(
  () => pet_emotion.value !== 'neutral' || props.state !== 'idle' || motion_active.value
)

/**
 * 「姿势位移」类参数：`prefers-reduced-motion: reduce` 时按动作 5 一律不演，
 * 只保留表情（嘴形 / 眉形 / 眼形 / 眉毛抬起 / 瞳孔）。
 */
const POSTURE_PARAMS: ReadonlySet<string> = new Set([
  'ParamAngleX', 'ParamAngleY', 'ParamAngleZ',
  'ParamEyeBallX', 'ParamEyeBallY',
  'ParamBodyAngleX', 'ParamBodyAngleZ', 'ParamBreath'
])

/**
 * 情绪 → 附加姿势目标值。**只允许出现 `current` 里已有的 20 个参数**（前置事实 6），
 * 不引入模型没有的参数；`neutral` 返回空表 = 完全保持状态默认表情。
 *
 * 与 `expression_of` 一样是「叠加层」，合并顺序 pose_of → expression_of → emotion_of，
 * 所以情绪可以覆盖状态与表情的同名参数。
 *
 * 说明（详见 PET-14 报告）：`ParamAngleX/Y`、`ParamEyeBallX/Y` 在 `frame()` 里会被
 * 「视线跟随」在指针活动过后整帧改写，所以每一档都另配了不受影响的参数，
 * 保证 6 档在真机上始终可区分；`excited` 的「短促大幅」用 `ParamAngleZ` 摆动 + `ParamBodyAngleZ` 侧倾实现。
 */
function emotion_of(emotion: PetEmotion, with_posture: boolean): Record<string, number> {
  let pose: Record<string, number>
  switch (emotion) {
    case 'happy':
      // 微笑更明确 + 眉梢略抬 + 头向左前方小角度
      pose = { ParamAngleZ: 5, ParamMouthForm: 0.8, ParamEyeLSmile: 0.9, ParamEyeRSmile: 0.9, ParamBrowLForm: 0.3, ParamBrowRForm: 0.3, Param37: 0.3 }
      break
    case 'excited':
      // 卡 动作 4 指定的「大幅 ParamAngleZ + ParamBodyAngleZ」：静态目标在这里给，
      // 「短促」由 frame() 里叠在 ParamAngleZ 上的减幅摆动实现（不新增参数、不额外起帧循环）。
      // 另加瞳孔收缩 + 眉毛抬起 + 瞪大的笑眼，保证与 happy/shy 两档肉眼可分。
      pose = { ParamAngleZ: 14, ParamBodyAngleZ: 10, ParamMouthForm: 1, ParamEyeLSmile: 1, ParamEyeRSmile: 1, ParamEyeLOpen: 1, ParamEyeROpen: 1, ParamBrowLForm: 0.45, ParamBrowRForm: 0.45, Param37: 0.7, Param38: 0.5 }
      break
    case 'sad':
      // 低头（AngleY 负向）+ 眉梢下压 + 嘴角下拉；expression 已是 sad，这里再压一档
      pose = { ParamAngleY: -8, ParamAngleZ: -4, ParamEyeBallY: -0.35, ParamMouthForm: -0.55, ParamEyeLSmile: 0, ParamEyeRSmile: 0, ParamBrowLForm: -0.75, ParamBrowRForm: -0.75, Param37: -0.45 }
      break
    case 'worried':
      // 歪头 + 眉形内收（左右反向）+ 视线侧移；状态是 thinking，所以要先抹掉思考位的皱眉
      pose = { ParamAngleZ: -10, ParamEyeBallX: -0.25, ParamEyeLSmile: 0, ParamEyeRSmile: 0, ParamBrowLAngle: -0.6, ParamBrowRAngle: 0.6, ParamBrowLForm: -0.4, ParamBrowRForm: -0.4, Param37: -0.2 }
      break
    case 'shy':
      // 眯眼笑 + 侧头（AngleX 侧偏）+ 收瞳孔；被夸时的「不好意思」
      pose = { ParamAngleX: -12, ParamAngleZ: 8, ParamEyeLSmile: 1, ParamEyeRSmile: 1, ParamEyeLOpen: 0.7, ParamEyeROpen: 0.7, ParamMouthForm: 0.35, Param37: 0.1, Param38: 0.3 }
      break
    case 'neutral':
    default:
      pose = {}
  }
  if (with_posture) return pose
  const filtered: Record<string, number> = {}
  for (const [id, value] of Object.entries(pose)) {
    if (!POSTURE_PARAMS.has(id)) filtered[id] = value
  }
  return filtered
}

/**
 * 情绪层会写入的全部参数键，由六档表自动求并集（新增档位不必改这里）。
 *
 * 必须有这张表：`frame()` 的目标值是 `{ ...current, ...pose }` 合并出来的，而 `current` 是
 * 逐帧累加的残值。`emotion_of('neutral')` 返回空表只意味着「这一档不写任何键」，不等于
 * 「把上一条情绪写过的键还回去」。真壳实测（PET-14 报告 §4.10）：`sad` 演完切回 neutral 之后
 * `ParamAngleY` 永久停在 -8、`shy` 之后 `ParamAngleX` 永久停在 -12，头一直歪着不回来。
 */
const EMOTION_KEYS: readonly string[] = Array.from(
  new Set((['neutral', 'happy', 'excited', 'sad', 'worried', 'shy'] as PetEmotion[])
    .flatMap((tag) => Object.keys(emotion_of(tag, true))))
)

/** 情绪层之外的基线（状态姿势 + 表情），供情绪结束时逐项归还 */
function compose_pose(base: Record<string, number>): Record<string, number> {
  const emotion = emotion_of(pet_emotion.value, !reduced_motion)
  const pose = { ...base, ...emotion }
  for (const id of EMOTION_KEYS) {
    if (!(id in emotion)) pose[id] = base[id] ?? 0
  }
  return pose
}

/**
 * Wave7 §1.5：motion overlay 是目标合并的最后一层
 * （pose_of → expression_of → emotion_of → overlay，最后写入者可覆盖同名）。
 *
 * 只认 `current` 里的 20 个参数（§1.1），其余键忽略。overlay 为 null（或本帧没有写某个
 * 曾写过的键）时，把 MOTION_KEYS 并集里的键归还「无 overlay 时的合并值」，无来源则归零——
 * 否则 current 的缓动残值会永久留在脸上（与 EMOTION_KEYS 的归还同理，防残值）。
 */
const MOTION_KEYS = new Set<string>()

function compose_motion(pose: Record<string, number>): Record<string, number> {
  const overlay = motion_overlay.value ?? {}
  for (const id of MOTION_KEYS) {
    if (!(id in overlay)) pose[id] = pose[id] ?? 0
  }
  for (const [id, value] of Object.entries(overlay)) {
    if (!(id in current) || !Number.isFinite(value)) continue
    pose[id] = value
    MOTION_KEYS.add(id)
  }
  return pose
}

/** Wave7 §1.5：idle→performing 上升沿后先回 base idle 的过渡时长（ms） */
const SETTLE_MS = 180
let settle_until = Number.NEGATIVE_INFINITY
let was_performing = false

/* ------------------------------ 视线跟随 ------------------------------ */

const pointer = { x: 0, y: 0, active: false }

function on_pointer_move(e: PointerEvent): void {
  const el = stage_ref.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  if (!rect.width || !rect.height) return
  pointer.x = Math.max(-1, Math.min(1, ((e.clientX - rect.left) / rect.width) * 2 - 1))
  pointer.y = Math.max(-1, Math.min(1, ((e.clientY - rect.top) / rect.height) * 2 - 1))
  pointer.active = true
}

/* ------------------------------ 眨眼 ------------------------------ */

const blink = { next: 0, closing: false, value: 1 }

function tick_blink(now: number): number {
  if (now >= blink.next) {
    blink.closing = true
  }
  if (blink.closing) {
    blink.value -= 0.18
    if (blink.value <= 0) {
      blink.value = 0
      blink.closing = false
      blink.next = now + 2200 + Math.random() * 3200
    }
  } else if (blink.value < 1) {
    blink.value = Math.min(1, blink.value + 0.12)
  }
  return blink.value
}

/* ------------------------------ 尺寸与构图 ------------------------------ */

/** 用户拖动出来的位移，相对「容器中心」。0 表示居中，resize 后依然保留 */
const offset = { x: 0, y: 0 }
/** 角色当前渲染尺寸（px），fit 时算一次，拖动夹取时复用 */
let rendered_w = 0
let rendered_h = 0
const dragging = ref(false)
const drag = { active: false, id: -1, px: 0, py: 0, ox: 0, oy: 0 }

/**
 * 取景：以「容器高度」为基准，zoom = 角色高度占容器高度的比例
 * （0.55 = 略高于半框，1 = 满框全身，2 = 半身，3 = 只剩头部）。
 * 不用宽度做基准：宽容器里宽度基准会把脸放到占满整屏，zoom 就失去调节意义了。
 * anchor.y 分两种情况，用 min 一并表达：
 *   zoom >= 1：顶边贴容器顶边，超出部分从底部裁掉（保住头部）；
 *   zoom <  1：角色比框矮，上下居中留白。
 */
function fit(): void {
  const el = stage_ref.value
  const a = app.value
  const m = model.value
  if (!el || !a || !m) return
  const w = el.clientWidth
  const h = el.clientHeight
  if (!w || !h) return
  a.renderer.resize(w, h)
  // 模型自身尺寸随 scale 缩放，除回去得到「scale=1 时的原始尺寸」，避免写死分辨率
  const s = m.scale.x || 1
  const natural_w = m.width / s
  const natural_h = m.height / s
  if (!natural_w || !natural_h) return
  const zoom = Math.max(0.2, props.zoom)
  const scale = (h / natural_h) * zoom
  m.scale.set(scale)
  m.anchor.set(0.5, Math.min(0.5, 1 / (2 * zoom)))
  rendered_w = natural_w * scale
  rendered_h = natural_h * scale
  place()
}

/**
 * 按 offset 摆位置，并夹住 offset：
 * 角色比框小时整只不许出框，比框大时只要求中心留在框内（否则会滑到看不见）。
 */
function place(): void {
  const el = stage_ref.value
  const m = model.value
  if (!el || !m || !rendered_w || !rendered_h) return
  const w = el.clientWidth
  const h = el.clientHeight
  if (!w || !h) return
  const min_x = rendered_w <= w ? rendered_w / 2 : 0
  const max_x = rendered_w <= w ? w - rendered_w / 2 : w
  const min_y = rendered_h <= h ? rendered_h / 2 : 0
  const max_y = rendered_h <= h ? h - rendered_h / 2 : h
  offset.x = Math.min(Math.max(offset.x, min_x - w / 2), max_x - w / 2)
  offset.y = Math.min(Math.max(offset.y, min_y - h / 2), max_y - h / 2)
  m.x = w / 2 + offset.x
  m.y = h / 2 + offset.y
}

/* ------------------------------ 拖动 ------------------------------ */

function on_drag_start(e: PointerEvent): void {
  if (!model.value || e.button !== 0) return
  drag.active = true
  drag.id = e.pointerId
  drag.px = e.clientX
  drag.py = e.clientY
  drag.ox = offset.x
  drag.oy = offset.y
  dragging.value = true
  const el = e.currentTarget as HTMLElement
  try {
    el.setPointerCapture?.(e.pointerId)
  } catch {
    /* 指针已抬起时捕获会抛 NotFoundError，此时让步进 move 仍能继续拖，不影响手感 */
  }
  e.preventDefault()
}

function on_drag_move(e: PointerEvent): void {
  if (!drag.active || e.pointerId !== drag.id) return
  // 指针在元素外抬起时可能收不到 pointerup（捕获失败的情形），按键已松就当场收尾
  if (e.buttons === 0) {
    on_drag_end(e)
    return
  }
  offset.x = drag.ox + (e.clientX - drag.px)
  offset.y = drag.oy + (e.clientY - drag.py)
  place()
}

function on_drag_end(e: PointerEvent): void {
  if (!drag.active || e.pointerId !== drag.id) return
  drag.active = false
  drag.id = -1
  dragging.value = false
  const el = e.currentTarget as HTMLElement | null
  if (el?.hasPointerCapture?.(e.pointerId)) el.releasePointerCapture(e.pointerId)
}

/* ------------------------------ 逐帧驱动 ------------------------------ */

let raf_id: number | null = null
let resize_observer: ResizeObserver | null = null
let reduced_motion = false

function frame(): void {
  const m = model.value
  if (!m) return
  try {
    const core = m.internalModel.coreModel
    const now = performance.now()
    const t = now / 1000

    // PET-29 / Wave7 §1.5：演出从 idle 基线起步的上升沿用 frame 自己的时钟记时；
    // 前 SETTLE_MS 目标回 base idle（不含 emotion/overlay），之后再交给演出层。
    const performing_now = performing.value
    if (performing_now && !was_performing) settle_until = now + SETTLE_MS
    was_performing = performing_now
    const settling = performing_now && now < settle_until

    const base = {
      ...pose_of(settling ? 'idle' : props.state),
      ...expression_of(props.expression)
    }
    const pose = settling ? base : compose_motion(compose_pose(base))
    const target: Record<string, number> = { ...current, ...pose }

    // 演出中 gaze 不参与目标：停在 pose 给出的头/眼值；pose 没写的归零，
    // 不留指针牵引的缓动残值（settle 期间同样适用）。
    if (performing_now) {
      target.ParamAngleX = pose.ParamAngleX ?? 0
      target.ParamAngleY = pose.ParamAngleY ?? 0
      target.ParamEyeBallX = pose.ParamEyeBallX ?? 0
      target.ParamEyeBallY = pose.ParamEyeBallY ?? 0
    }

    // 呼吸与身体微摆：所有状态都保留，否则像一张静止贴图
    target.ParamBreath = 0.5 + Math.sin(t * 1.6) * 0.4
    target.ParamBodyAngleX = Math.sin(t * 0.7) * 1.8
    // 身体微摆叠在情绪/状态的侧倾基线之上：直接赋值会把 excited 的 ParamBodyAngleZ 抹平
    // （真壳实测 excited 峰值只读到 -0.821，与 happy 的 -0.924 同量级，卡 动作 4 的「大幅侧倾」等于 0 效果）
    target.ParamBodyAngleZ = (pose.ParamBodyAngleZ ?? 0) + Math.sin(t * 0.5 + 1.2) * 1.2

    // 视线跟随（只影响眼球与头部小角度，不做大幅转头）；演出期间暂停牵引，回默认后自动恢复
    if (!performing_now && pointer.active) {
      target.ParamEyeBallX = (target.ParamEyeBallX ?? 0) * 0.35 + pointer.x * 0.75
      target.ParamEyeBallY = (target.ParamEyeBallY ?? 0) * 0.35 + pointer.y * 0.55
      target.ParamAngleX = pointer.x * 10
      target.ParamAngleY = pointer.y * 7
    }

    // PET-14：excited 的「幅度更大 + 短促」用现有 ParamAngleZ 做减幅摆动（不新增参数、不额外起帧循环）
    if (pet_emotion.value === 'excited' && !reduced_motion) {
      target.ParamAngleZ = 14 + Math.sin(t * 7) * 12
    }

    // 口型：播报用合成包络（装饰性），聆听用真实麦克风能量，其余闭合
    if (props.state === 'speaking') {
      const env =
        0.5 +
        0.5 *
          Math.sin(t * 11.3) *
          (0.55 + 0.45 * Math.sin(t * 3.1 + 0.7) * Math.sin(t * 1.7))
      target.ParamMouthOpenY = Math.max(0, Math.min(1, env)) * 0.75
    } else if (props.state === 'listening') {
      target.ParamMouthOpenY = Math.max(0, Math.min(1, props.level)) * 0.18
    } else {
      target.ParamMouthOpenY = 0
    }

    const blink_value = tick_blink(now)
    target.ParamEyeLOpen = Math.min(target.ParamEyeLOpen ?? 1, blink_value)
    target.ParamEyeROpen = Math.min(target.ParamEyeROpen ?? 1, blink_value)

    for (const id of Object.keys(current)) {
      const to = target[id] ?? current[id]
      const next = current[id] + (to - current[id]) * 0.14
      current[id] = next
      core.setParameterValueById(id, next)
    }
  } catch (err: unknown) {
    failed.value = true
    error_text.value = err instanceof Error ? err.message : String(err)
    stop_loop()
  }
}

function stop_loop(): void {
  if (raf_id !== null) {
    cancelAnimationFrame(raf_id)
    raf_id = null
  }
}

function start_loop(): void {
  if (raf_id !== null) return
  const loop = () => {
    frame()
    raf_id = requestAnimationFrame(loop)
  }
  raf_id = requestAnimationFrame(loop)
}

/**
 * 暂停态的一次性定格：把参数直接推到目标值，不做缓动。
 * 只用于 paused / prefers-reduced-motion，模型本身仍然保留（不销毁、不卸载）。
 */
function apply_pose(): void {
  const m = model.value
  if (!m) return
  try {
    const pose = {
      ...current,
      ...compose_pose({ ...pose_of(props.state), ...expression_of(props.expression) })
    }
    for (const id of Object.keys(current)) {
      const to = pose[id] ?? current[id]
      current[id] = to
      m.internalModel.coreModel.setParameterValueById(id, to)
    }
  } catch {
    /* 定格失败不影响页面渲染 */
  }
}

watch(
  () => [props.state, props.expression, props.paused, pet_emotion.value] as const,
  () => {
    if (props.paused) {
      // 先停 tick（呼吸/眨眼/注视都在 frame() 里），再把参数定格到当前状态
      stop_loop()
      apply_pose()
    } else if (model.value) {
      start_loop()
    }
  }
)

/* ------------------------------ 生命周期 ------------------------------ */

async function boot(): Promise<void> {
  const el = stage_ref.value
  if (!el) return
  try {
    await ensure_engine()
    const pixi = (window as unknown as { PIXI?: { Application: new (opts: Record<string, unknown>) => PixiAppLike } }).PIXI
    const live2d = (
      window as unknown as { PIXI?: { live2d?: { Live2DModel: { from(url: string): Promise<Live2DModelLike> } } } }
    ).PIXI?.live2d
    if (!pixi || !live2d) throw new Error('Live2D 运行时未就绪')

    const a = new pixi.Application({
      backgroundAlpha: 0,
      transparent: true,
      antialias: true,
      autoDensity: true,
      resolution: Math.min(window.devicePixelRatio || 1, 2),
      width: el.clientWidth || 320,
      height: el.clientHeight || 420
    })
    el.appendChild(a.view)
    app.value = a

    const m = await live2d.Live2DModel.from(MODEL_URL)
    a.stage.addChild(m)
    model.value = m
    fit()
    loading.value = false
    if (reduced_motion || props.paused) apply_pose()
    else start_loop()
  } catch (err: unknown) {
    failed.value = true
    loading.value = false
    error_text.value = err instanceof Error ? err.message : String(err)
  }
}

onMounted(() => {
  reduced_motion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
  blink.next = performance.now() + 1500
  window.addEventListener('pointermove', on_pointer_move)
  if (stage_ref.value) {
    resize_observer = new ResizeObserver(() => fit())
    resize_observer.observe(stage_ref.value)
  }
  void boot()
})

onBeforeUnmount(() => {
  stop_loop()
  window.removeEventListener('pointermove', on_pointer_move)
  resize_observer?.disconnect()
  resize_observer = null
  try {
    model.value?.destroy(true)
  } catch {
    /* 卸载阶段忽略 */
  }
  try {
    app.value?.destroy(true, { children: true, texture: true, baseTexture: true })
  } catch {
    /* 同上 */
  }
  model.value = null
  app.value = null
  const el = stage_ref.value
  if (el) el.innerHTML = ''
})
</script>

<template>
  <div
    class="voice-avatar"
    :data-state="state"
    :data-expression="expression"
    :data-dragging="dragging"
    @pointerdown="on_drag_start"
    @pointermove="on_drag_move"
    @pointerup="on_drag_end"
    @pointercancel="on_drag_end"
  >
    <div ref="stage_ref" class="voice-avatar__stage" aria-hidden="true" />
    <div v-if="scanning" class="voice-avatar__scan" aria-hidden="true" />
    <img v-if="failed" class="voice-avatar__fallback" :src="PORTRAIT_URL" alt="语音助手形象" />
    <div v-if="loading && !failed" class="voice-avatar__skeleton" aria-hidden="true">
      <span class="voice-avatar__shimmer" />
    </div>
    <p v-if="failed" class="voice-avatar__hint">
      立绘加载失败，已降级为静态形象：{{ error_text }}
    </p>
  </div>
</template>

<style scoped>
.voice-avatar {
  position: relative;
  width: 100%;
  height: 100%;
  overflow: hidden;
  border-radius: var(--radius-lg);
  /* 角色可以被鼠标/手指拖着走：光标和禁选用来表达「这块能抓」，touch-action 防拖动时页面跟着滚 */
  cursor: grab;
  user-select: none;
  touch-action: none;
  background:
    radial-gradient(
      120% 80% at 50% 8%,
      color-mix(in srgb, var(--accent) 18%, transparent),
      transparent 62%
    ),
    linear-gradient(180deg, var(--surface-2), var(--surface));
}

.voice-avatar[data-dragging='true'] {
  cursor: grabbing;
}

.voice-avatar__stage {
  position: absolute;
  inset: 0;
}
.voice-avatar__stage :deep(canvas) {
  display: block;
  width: 100% !important;
  height: 100% !important;
}

/* 扫描态：一条自上而下的细光带（纯装饰；prefers-reduced-motion 下不播） */
.voice-avatar__scan {
  position: absolute;
  inset: 0;
  pointer-events: none;
  background: linear-gradient(
    180deg,
    transparent 0%,
    color-mix(in srgb, var(--st-done) 22%, transparent) 48%,
    color-mix(in srgb, var(--st-done) 55%, transparent) 50%,
    transparent 52%
  );
  background-size: 100% 220%;
  animation: avatar-scan 2.4s linear infinite;
}

@keyframes avatar-scan {
  0% {
    background-position: 0 -110%;
  }
  100% {
    background-position: 0 110%;
  }
}

.voice-avatar__fallback {
  position: absolute;
  left: 50%;
  top: 50%;
  max-width: 46%;
  max-height: 50%;
  transform: translate(-50%, -50%);
  border-radius: var(--radius-pill, 999px);
  object-fit: contain;
}

.voice-avatar__skeleton {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
}

.voice-avatar__shimmer {
  height: 50%;
  aspect-ratio: 3 / 4;
  border-radius: 50% 50% 42% 42%;
  background: linear-gradient(
    100deg,
    color-mix(in srgb, var(--accent) 10%, transparent),
    color-mix(in srgb, var(--accent) 26%, transparent),
    color-mix(in srgb, var(--accent) 10%, transparent)
  );
  background-size: 220% 100%;
  animation: avatar-shimmer 1.5s var(--ease-in-out) infinite;
}

@keyframes avatar-shimmer {
  0% {
    background-position: 120% 0;
  }
  100% {
    background-position: -120% 0;
  }
}

.voice-avatar__hint {
  position: absolute;
  left: var(--sp-3);
  right: var(--sp-3);
  bottom: var(--sp-2);
  margin: 0;
  font-size: var(--fs-xs);
  color: var(--st-waiting);
  text-align: center;
}

/* 状态光晕：让「她在听 / 她在想 / 她在说」在形象本身上读得出来 */
.voice-avatar::after {
  content: '';
  position: absolute;
  inset: 0;
  pointer-events: none;
  border-radius: inherit;
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 22%, transparent);
  transition: box-shadow var(--dur-mid) var(--ease-out);
}
.voice-avatar[data-state='listening']::after {
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, var(--st-error) 40%, transparent),
    inset 0 -60px 80px -60px color-mix(in srgb, var(--st-error) 35%, transparent);
}
.voice-avatar[data-state='thinking']::after {
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, var(--st-waiting) 40%, transparent),
    inset 0 -60px 80px -60px color-mix(in srgb, var(--st-waiting) 35%, transparent);
}
.voice-avatar[data-state='speaking']::after {
  box-shadow:
    inset 0 0 0 1px color-mix(in srgb, var(--st-running) 45%, transparent),
    inset 0 -60px 80px -60px color-mix(in srgb, var(--st-running) 40%, transparent);
}
.voice-avatar[data-state='error']::after {
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--st-error) 55%, transparent);
}

@media (prefers-reduced-motion: reduce) {
  .voice-avatar__shimmer {
    animation: none;
  }
  .voice-avatar__scan {
    animation: none;
  }
}
</style>