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
 *   4. PET-14（Wave 4 Lane A）：接收浮窗注入的情绪标签，叠加 11 档「附加姿势 + 表情」
 *      （2026-12-16 由 6 档扩到 11 档，并加入 ParamBodyAngleY 作为身体上下/真跳位移源），
 *      只使用 `current` 里已有的 20 个参数，`prefers-reduced-motion` 下只切表情不做位移。
 * 边界：模型体积约 12MB（moc3 8.3MB 无法压缩 + 贴图 4MB），只在语音页加载一次；
 *      浮球用的是 portrait.png，不触发这里。
 */

import { inject, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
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
  /** PIXI 的共享 ticker：maxFPS 决定渲染/物理更新频率（P2 低功耗靠它降档） */
  ticker?: { maxFPS: number }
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

/** 顺序固定：core → pixi → unsafe-eval → cubism4（cubism4 挂载 PIXI.live2d，必须最后） */
function ensure_engine(): Promise<void> {
  if (!engine_promise) {
    engine_promise = (async () => {
      await inject_script(`${ENGINE_BASE}/live2dcubismcore.min.js`)
      await inject_script(`${ENGINE_BASE}/pixi.min.js`)
      /**
       * 外壳的 CSP 是 `script-src 'self'`（禁 eval，见 lib.rs 的 EMBEDDED_WEB_CSP），
       * 而 pixi v5 的 ShaderSystem 初始化时会用 `new Function` 生成 uniform 同步函数，
       * 在严格 CSP 下直接 throw：`Current environment does not allow unsafe-eval`。
       * `@pixi/unsafe-eval` 是官方为这种环境提供的补丁（版本与 pixi 5.3.12 逐一对应），
       * 必须在创建 PIXI.Application 之前、pixi 之后加载；它自执行、只改 ShaderSystem。
       */
      await inject_script(`${ENGINE_BASE}/unsafe-eval.min.js`)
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
  /**
   * 2026-12-16：移除 Param37（Brows Raise 是物理输出，由眉形驱动，直接写会被每帧覆盖），
   * 换成 ParamBodyAngleY（身体上下输入）。它同时是「真跳」的位移源（见 frame 的 jump_px）。
   */
  ParamBodyAngleY: 0,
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

/**
 * 情绪强度倍率（由 PetWindow 注入：0.7 轻 / 1 中 / 1.3 强）。
 * 无 provider 的宿主（/voice 页）默认 1，行为与改动前一致。
 * key 同样必须与 PetWindow 的常量逐字一致（理由同 PET_EMOTION_KEY）。
 */
const PET_INTENSITY_KEY = 'pet:emotionIntensity'
const pet_intensity = inject<Ref<number>>(PET_INTENSITY_KEY, ref<number>(1))

/** 倍率读一次就夹到 [0.5, 1.5]：localStorage 可能被手改成任意值 */
function intensity_factor(): number {
  const raw = pet_intensity.value
  if (!Number.isFinite(raw)) return 1
  return Math.max(0.5, Math.min(1.5, raw))
}

/* ------------------------------ 表情演出 / 鼠标牵引分离 ------------------------------ */

/**
 * 表情演出中 = 情绪非 neutral。
 * 手动/AI 表情演出期间：姿态强制回 idle 基线、忽略业务态与 expression、口型闭合、鼠标锁定；
 * 表情结束（emotion 回落 neutral）立即恢复业务态与鼠标牵引。
 */
const POSTURE_PARAMS: ReadonlySet<string> = new Set([
  'ParamAngleX', 'ParamAngleY', 'ParamAngleZ',
  'ParamEyeBallX', 'ParamEyeBallY',
  'ParamBodyAngleX', 'ParamBodyAngleY', 'ParamBodyAngleZ', 'ParamBreath'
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
      // 幅度加大：笑得更开、歪头更多、身体跟着侧倾，避免「只有嘴动了」的观感
      pose = {
        ParamAngleZ: 10, ParamBodyAngleZ: 9, ParamBodyAngleX: 3, ParamAngleY: -2,
        ParamMouthForm: 1,
        ParamEyeLSmile: 1, ParamEyeRSmile: 1, ParamEyeLOpen: 0.9, ParamEyeROpen: 0.9,
        ParamBrowLForm: 0.55, ParamBrowRForm: 0.55,
        ParamBrowLAngle: 0.35, ParamBrowRAngle: 0.35
      }
      break
    case 'excited':
      // 大幅歪头 + 身体侧倾；「短促」由 frame() 叠在 ParamAngleZ 上的减幅摆动实现
      pose = {
        ParamAngleZ: 24, ParamBodyAngleZ: 18, ParamBodyAngleY: 4, ParamBodyAngleX: 4,
        ParamMouthForm: 1, ParamEyeLSmile: 1, ParamEyeRSmile: 1,
        ParamEyeLOpen: 1, ParamEyeROpen: 1,
        ParamBrowLForm: 0.75, ParamBrowRForm: 0.75,
        ParamBrowLAngle: 0.45, ParamBrowRAngle: 0.45,
        Param38: 0.7
      }
      break
    case 'sad':
      // 低头更深、眉梢下压、嘴角下拉、身体下沉
      pose = {
        ParamAngleY: -20, ParamAngleZ: -8, ParamBodyAngleY: -5, ParamBodyAngleZ: -7,
        ParamEyeBallY: -0.75, ParamMouthForm: -1,
        ParamEyeLSmile: 0, ParamEyeRSmile: 0,
        // 「眼眶下垂」：模型没有眼睑下垂参数，用更低的睁眼 + 眉梢下压 + 眼球向下逼近
        ParamEyeLOpen: 0.42, ParamEyeROpen: 0.42,
        ParamBrowLForm: -1, ParamBrowRForm: -1,
        ParamBrowLAngle: -0.95, ParamBrowRAngle: -0.95
      }
      break
    case 'worried':
      // 歪头 + 眉形内收（左右反向）+ 视线侧移；先抹掉 thinking 的皱眉基线
      pose = {
        ParamAngleZ: -18, ParamAngleY: -6, ParamBodyAngleZ: -7,
        ParamEyeBallX: -0.5, ParamEyeLSmile: 0, ParamEyeRSmile: 0,
        ParamBrowLAngle: -0.9, ParamBrowRAngle: 0.9,
        ParamBrowLForm: -0.7, ParamBrowRForm: -0.7,
        ParamMouthForm: -0.55
      }
      break
    case 'shy':
      // 侧头 + 眯眼笑 + 收瞳孔；被夸时的「不好意思」
      pose = {
        ParamAngleX: -24, ParamAngleY: -4, ParamAngleZ: 18, ParamBodyAngleZ: 8,
        ParamEyeLSmile: 1, ParamEyeRSmile: 1,
        ParamEyeLOpen: 0.45, ParamEyeROpen: 0.45,
        ParamMouthForm: 0.65, Param38: 0.5
      }
      break
    case 'surprised':
      // 瞪眼 + 瞳孔收缩 + 眉高抬 + 身体后仰（上扬），区别于 excited 的侧倾
      pose = {
        ParamAngleY: 8, ParamBodyAngleY: 5, ParamAngleZ: 3,
        ParamEyeLOpen: 1, ParamEyeROpen: 1,
        ParamEyeLSmile: 0, ParamEyeRSmile: 0,
        ParamBrowLForm: 0.9, ParamBrowRForm: 0.9,
        ParamBrowLAngle: 0.7, ParamBrowRAngle: 0.7,
        ParamMouthForm: 0.2, Param38: 1
      }
      break
    case 'angry':
      // 压眉 + 瞪视 + 嘴角下压 + 身体前压；与 sad 的区别是眉角度与睁眼
      pose = {
        ParamAngleY: -10, ParamAngleZ: -10, ParamBodyAngleZ: -9, ParamBodyAngleY: -2,
        ParamMouthForm: -1,
        ParamEyeLSmile: 0, ParamEyeRSmile: 0,
        ParamEyeLOpen: 0.95, ParamEyeROpen: 0.95,
        ParamBrowLForm: -1, ParamBrowRForm: -1,
        ParamBrowLAngle: -0.9, ParamBrowRAngle: -0.9,
        ParamEyeBallY: -0.2
      }
      break
    case 'confused':
      // 一高一低的眉毛 + 歪头 + 视线偏一侧：最容易被读成「困惑」
      pose = {
        ParamAngleZ: 20, ParamAngleX: 10, ParamBodyAngleZ: 6,
        ParamBrowLForm: 0.8, ParamBrowRForm: -0.8,
        ParamBrowLAngle: 0.7, ParamBrowRAngle: -0.7,
        // 困惑：眼球向上看（EyeBallY 正），嘴微张 + 嘴角下压做「努嘴」
        ParamMouthForm: -0.5, ParamMouthOpenY: 0.22,
        ParamEyeBallX: 0.2, ParamEyeBallY: 0.7,
        ParamEyeLSmile: 0, ParamEyeRSmile: 0
      }
      break
    case 'sleepy':
      // 半闭眼 + 眼皮微笑 + 头下沉 + 身体下沉，呼吸交给常驻正弦
      pose = {
        // 困倦：眼睛几乎闭合（0.04）+ 笑眼让眼型弯，张嘴打哈欠
        ParamEyeLOpen: 0.04, ParamEyeROpen: 0.04,
        ParamEyeLSmile: 0.2, ParamEyeRSmile: 0.2,
        ParamAngleY: -10, ParamAngleZ: 14, ParamBodyAngleY: -3, ParamBodyAngleZ: 5,
        ParamMouthForm: -0.15, ParamMouthOpenY: 0.9,
        ParamBrowLForm: -0.6, ParamBrowRForm: -0.6,
        Param38: 0.15
      }
      break
    case 'proud':
      // 昂头 + 挑眉 + 半眯眼笑 + 身体后仰，表达「得意」
      pose = {
        ParamAngleX: 10, ParamAngleY: 7, ParamAngleZ: -12,
        ParamBodyAngleZ: -8, ParamBodyAngleY: 4,
        ParamMouthForm: 1,
        ParamEyeLSmile: 0.95, ParamEyeRSmile: 0.95,
        ParamEyeLOpen: 0.85, ParamEyeROpen: 0.85,
        ParamBrowLForm: 0.7, ParamBrowRForm: 0.7,
        ParamBrowLAngle: 0.5, ParamBrowRAngle: -0.2
      }
      break
    case 'neutral':
    default:
      pose = {}
  }
  const scaled = scale_emotion(pose, intensity_factor())
  if (with_posture) return scaled
  const filtered: Record<string, number> = {}
  for (const [id, value] of Object.entries(scaled)) {
    if (!POSTURE_PARAMS.has(id)) filtered[id] = value
  }
  return filtered
}

/**
 * 表情强度缩放：**按参数语义**缩放，而不是一律乘系数。
 *   - 睁眼类（EyeOpen）的「中性值」是 1，乘系数会让强档反而睁得更大 → 用 1-(1-v)*k；
 *   - 其余按 v*k，并按模型参数的安全区间 clamp（Angle* ±30、BodyAngle* ±20、0~1 类夹在 0~1）；
 *   - 只在 0.7 / 1 / 1.3 三档上调，调用方已把倍率夹到 [0.5, 1.5]。
 */
function scale_emotion(pose: Record<string, number>, k: number): Record<string, number> {
  if (k === 1) return pose
  const out: Record<string, number> = {}
  for (const [id, v] of Object.entries(pose)) {
    let next: number
    if (id === 'ParamEyeLOpen' || id === 'ParamEyeROpen') {
      // 睁眼语义：越强越接近闭合，弱档少闭一点（保留原值里「睁大」的 1）
      next = 1 - (1 - v) * k
    } else {
      next = v * k
    }
    if (id === 'ParamEyeLOpen' || id === 'ParamEyeROpen' ||
        id === 'ParamMouthOpenY' || id === 'Param38' || id === 'ParamBreath') {
      next = Math.max(0, Math.min(1, next))
    } else if (id.startsWith('ParamBodyAngle')) {
      next = Math.max(-20, Math.min(20, next))
    } else if (id.startsWith('ParamAngle')) {
      next = Math.max(-30, Math.min(30, next))
    } else {
      next = Math.max(-1, Math.min(1, next))
    }
    out[id] = next
  }
  return out
}

/**
 * 情绪微动画：让「静态表情」持续有生命感。
 * 返回的是**叠加增量**（加到已算好的目标值上），只写 `current` 里已有的键，幅度控制在 ±0.12/±2°。
 * - 由于是叠加，必须在视线锁定、口型、excited 摆动全部算完之后再加；
 * - 困倦用慢速开合做「慢眨眼」，惊讶额外停止常规眨眼（见 frame）；
 * - prefers-reduced-motion 下整体不叠加（与情绪姿势的 with_posture 口径一致）。
 */
function micro_emotion(emotion: PetEmotion, t: number, k: number): Record<string, number> {
  if (reduced_motion) return {}
  const a = Math.min(1.2, k)
  switch (emotion) {
    case 'happy':
      return {
        ParamBrowLForm: Math.sin(t * 3.1) * 0.06 * a,
        ParamBrowRForm: Math.sin(t * 3.1 + 0.4) * 0.06 * a,
        ParamMouthForm: Math.sin(t * 2.3) * 0.05 * a,
        ParamAngleZ: Math.sin(t * 1.9) * 2 * a
      }
    case 'excited':
      // angleZ 的大幅摆动已在 frame 里，这里只补身体的轻微弹跳
      return { ParamBodyAngleY: Math.sin(t * 6) * 1.2 * a }
    case 'sad':
      // 嘴角轻颤 + 眼皮一点点往下坠，表现「忍住不哭」
      return {
        ParamMouthForm: Math.sin(t * 6.2) * 0.045 * a,
        ParamEyeLOpen: -Math.abs(Math.sin(t * 0.9)) * 0.05 * a,
        ParamEyeROpen: -Math.abs(Math.sin(t * 0.9)) * 0.05 * a,
        ParamAngleZ: Math.sin(t * 1.1) * 1.2 * a
      }
    case 'worried':
      // 眼球缓慢游移（在侧看与正视之间来回）
      return {
        ParamEyeBallX: Math.sin(t * 0.8) * 0.1 * a,
        ParamEyeBallY: Math.sin(t * 1.3 + 0.6) * 0.05 * a,
        ParamAngleZ: Math.sin(t * 1.2) * 1.6 * a
      }
    case 'confused':
      // 一高一低的眉毛轻轻交替 + 眼球游移
      return {
        ParamEyeBallX: Math.sin(t * 0.7) * 0.12 * a,
        ParamBrowLForm: Math.sin(t * 2.1) * 0.07 * a,
        ParamBrowRForm: -Math.sin(t * 2.1) * 0.07 * a,
        ParamAngleZ: Math.sin(t * 1.5) * 1.8 * a
      }
    case 'sleepy':
      // 慢眨眼（0.55 rad/s ≈ 11s 一轮）+ 点头
      return {
        ParamEyeLOpen: -Math.max(0, Math.sin(t * 0.55)) * 0.04 * a,
        ParamEyeROpen: -Math.max(0, Math.sin(t * 0.55)) * 0.04 * a,
        ParamAngleY: Math.sin(t * 0.62) * 1.8 * a,
        ParamBodyAngleY: Math.sin(t * 0.5) * 1.2 * a
      }
    case 'shy':
      return {
        ParamAngleZ: Math.sin(t * 2.4) * 1.5 * a,
        ParamEyeLOpen: -Math.abs(Math.sin(t * 1.7)) * 0.04 * a,
        ParamEyeROpen: -Math.abs(Math.sin(t * 1.7)) * 0.04 * a
      }
    case 'angry':
      // 高频小幅发抖：生气时「气得发抖」
      return {
        ParamAngleZ: Math.sin(t * 12) * 0.8 * a,
        ParamBrowLForm: -Math.abs(Math.sin(t * 2.6)) * 0.05 * a
      }
    case 'surprised':
      // 僵住：极小的抖动（眨眼在 frame 里被停掉）
      return {
        ParamAngleZ: Math.sin(t * 10) * 0.7 * a,
        ParamBrowLForm: Math.sin(t * 8) * 0.04 * a
      }
    case 'proud':
      // 得意地轻晃头
      return {
        ParamAngleZ: Math.sin(t * 1.3) * 2.2 * a,
        ParamAngleY: Math.sin(t * 0.9) * 1.2 * a,
        ParamEyeLSmile: Math.sin(t * 2.0) * 0.05 * a
      }
    case 'neutral':
    default:
      return {}
  }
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
  new Set(([
    'neutral', 'happy', 'excited', 'sad', 'worried', 'shy',
    'surprised', 'angry', 'confused', 'sleepy', 'proud'
  ] as PetEmotion[])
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

/** 表情结束后的「快速回正」窗口：用更大的缓动系数，避免角色慢慢飘回初始 */
let settle_fast_until = Number.NEGATIVE_INFINITY
let was_gaze_locked = false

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

/**
 * P2 低功耗：逐帧驱动分两档。
 * 待机/思考等「只有呼吸和眨眼」的场景 30fps 足够；表情演出与播报/聆听（口型、微动画在动）
 * 才回到 60fps。rAF 本身仍然只在窗口可见时跑（WebView2 隐藏窗口会暂停绘制）。
 */
const IDLE_FRAME_MS = 1000 / 30
const ACTIVE_FRAME_MS = 1000 / 60
let last_draw_at = 0
let last_fps = 0

function frame(): void {
  const m = model.value
  if (!m) return
  const now = performance.now()
  const active =
    pet_emotion.value !== 'neutral' ||
    props.state === 'speaking' ||
    props.state === 'listening'
  // 真正省电的是 PIXI ticker：它同时驱动 Live2D 的物理/贴图更新与渲染。
  // 只节流本文件的参数写入而不同步降 ticker，渲染仍会按 60fps 跑。
  const want_fps = active ? 60 : 30
  if (want_fps !== last_fps) {
    last_fps = want_fps
    if (app.value?.ticker) app.value.ticker.maxFPS = want_fps
  }
  if (now - last_draw_at < (active ? ACTIVE_FRAME_MS : IDLE_FRAME_MS)) return
  last_draw_at = now
  try {
    const core = m.internalModel.coreModel
    const t = now / 1000
    // 表情演出中：强制回 idle 基线、忽略业务态与 expression、口型闭合、鼠标锁定。
    const emotion_active = pet_emotion.value !== 'neutral'
    const gaze_locked = emotion_active
    // 表情结束：快速回正 + 丢掉旧指针位置，等下一次鼠标移动再跟随，避免突然甩头。
    if (was_gaze_locked && !gaze_locked) {
      pointer.active = false
      settle_fast_until = now + 200
    }
    was_gaze_locked = gaze_locked

    const base = {
      ...pose_of(emotion_active ? 'idle' : props.state),
      ...(emotion_active ? {} : expression_of(props.expression))
    }
    const pose = compose_pose(base)
    const target: Record<string, number> = { ...current, ...pose }

    // 表情演出中：头与眼球停在 pose 值，不跟随指针，也不留指针牵引的残值。
    if (gaze_locked) {
      target.ParamAngleX = pose.ParamAngleX ?? 0
      target.ParamAngleY = pose.ParamAngleY ?? 0
      target.ParamEyeBallX = pose.ParamEyeBallX ?? 0
      target.ParamEyeBallY = pose.ParamEyeBallY ?? 0
    }

    // 呼吸与身体微摆：所有状态都保留，否则像一张静止贴图。
    const breath_pose = pose.ParamBreath
    target.ParamBreath = Math.max(
      0,
      Math.min(1, (breath_pose === undefined ? 0.5 : breath_pose) + Math.sin(t * 1.6) * 0.3)
    )
    target.ParamBodyAngleX = (pose.ParamBodyAngleX ?? 0) + Math.sin(t * 0.7) * 1.6
    target.ParamBodyAngleZ = (pose.ParamBodyAngleZ ?? 0) + Math.sin(t * 0.5 + 1.2) * 1.2

    // 视线跟随（只影响眼球与头部小角度，不做大幅转头）；表情演出中暂停，结束后恢复
    if (!gaze_locked && pointer.active) {
      target.ParamEyeBallX = (target.ParamEyeBallX ?? 0) * 0.35 + pointer.x * 0.75
      target.ParamEyeBallY = (target.ParamEyeBallY ?? 0) * 0.35 + pointer.y * 0.55
      target.ParamAngleX = pointer.x * 10
      target.ParamAngleY = pointer.y * 7
    }

    // PET-14：excited 的「幅度更大 + 短促」用现有 ParamAngleZ 做减幅摆动（强度档同步缩放）
    if (pet_emotion.value === 'excited' && !reduced_motion) {
      const k = intensity_factor()
      const swing = 12 * Math.min(1, k)
      target.ParamAngleZ = Math.max(-30, Math.min(30, 18 * k + Math.sin(t * 7) * swing))
    }

    // 口型：播报用合成包络（装饰性），聆听用真实麦克风能量，其余闭合；
    // 表情演出期间强制闭合（回初始状态）。
    if (!emotion_active && props.state === 'speaking') {
      const env =
        0.5 +
        0.5 *
          Math.sin(t * 11.3) *
          (0.55 + 0.45 * Math.sin(t * 3.1 + 0.7) * Math.sin(t * 1.7))
      target.ParamMouthOpenY = Math.max(0, Math.min(1, env)) * 0.75
    } else if (!emotion_active && props.state === 'listening') {
      target.ParamMouthOpenY = Math.max(0, Math.min(1, props.level)) * 0.18
    } else {
      // 表情层可给一个很小的开口（如「困惑」的努嘴）；其余表情默认闭合
      target.ParamMouthOpenY = emotion_active ? (pose.ParamMouthOpenY ?? 0) : 0
    }

    const blink_value = tick_blink(now)
    // 惊讶：瞪眼 = 停止常规眨眼（仍保留 tick_blink 的计时，避免恢复后立刻补一次）
    if (pet_emotion.value !== 'surprised') {
      target.ParamEyeLOpen = Math.min(target.ParamEyeLOpen ?? 1, blink_value)
      target.ParamEyeROpen = Math.min(target.ParamEyeROpen ?? 1, blink_value)
    }

    // 情绪微动画：只加增量、只碰已有键；必须放在口型/视线/excited 摆动之后
    if (emotion_active) {
      const micro = micro_emotion(pet_emotion.value, t, intensity_factor())
      for (const id of Object.keys(micro)) {
        if (!(id in target)) continue
        const v = (target[id] ?? 0) + micro[id]
        // 0~1 语义的参数（睁眼/张嘴/皱眉档位）叠加后仍要留在这段区间里
        target[id] =
          id === 'ParamEyeLOpen' || id === 'ParamEyeROpen' ||
          id === 'ParamMouthOpenY' || id === 'Param38'
            ? Math.max(0, Math.min(1, v))
            : v
      }
    }

    const ease = now < settle_fast_until ? 0.3 : 0.14
    for (const id of Object.keys(current)) {
      const to = target[id] ?? current[id]
      const next = current[id] + (to - current[id]) * ease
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

    /**
     * 2026-12-22 实机修复（桌宠降级为静态图）：桌面壳默认以 --disable-gpu 启动 WebView2，
     * 浏览器此时只能走 SwiftShader 软件 WebGL；PIXI 默认 FAIL_IF_MAJOR_PERFORMANCE_CAVEAT=true
     * 会把软件渲染视为"重大性能缺陷"而直接判定 WebGL unsupported → 加载失败降级。
     * 明确关闭该门槛后再创建 Application，Live2D 才能在软件 WebGL 下正常渲染。
     */
    const pixi_settings = (
      window as unknown as { PIXI?: { settings?: { FAIL_IF_MAJOR_PERFORMANCE_CAVEAT?: boolean } } }
    ).PIXI?.settings
    if (pixi_settings) pixi_settings.FAIL_IF_MAJOR_PERFORMANCE_CAVEAT = false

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
    /**
     * 2026-12-16 关键修复：关闭 pixi-live2d-display 内置的自动眨眼/自动呼吸。
     * 它们在 internalModel.update 里每帧写 ParamEyeLOpen/ROpen 与 ParamBreath，
     * 会把表情层写的「半闭眼 / 眯眼 / 深呼吸」覆盖回睁眼——这是困倦、难过眼睛一直很大的根因。
     * 眨眼仍由本文件的 tick_blink 负责，呼吸由 frame() 的正弦负责。
     */
    const internals = m.internalModel as unknown as {
      eyeBlink?: unknown
      breath?: unknown
    }
    internals.eyeBlink = null
    internals.breath = null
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