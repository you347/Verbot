/**
 * 本文件用途：悬浮助手在「主窗口」侧的状态与命令出口。
 * 依据契约：
 *   - doc/电子规划/p4/悬浮助手-升级设计.md §5.2（命令表）/ §5.3（PetState）
 *   - doc/电子规划/p4/cards/PET-3-SAFEZONE.md 动作 5
 * 主要责任：
 *   1. 保存最近一次派发的状态/文案/等级，以及最近一次安全区上报的统计；
 *   2. 把 dispatch / set_visible / move_to / report_safe_zones 四个动作转成 Tauri 命令；
 *   3. 浏览器态（无 `__TAURI__`）静默 no-op，available=false，绝不抛错、绝不弹窗。
 *   4. PET-14（Wave 4 Lane A）：把闲聊情绪标签映射成 `emo_*` 浮窗状态并派发，
 *      忙态（播报/听写/思考/隐藏）按「丢弃不排队」处理，另带前端兜底分类器与来源记账。
 * 说明：
 *   - 类型一律从 `@/components/pet/types` 取，本文件不重复定义 PetState / Rect；
 *   - 避让、吸附、淡出全在 Rust（PET-1），本 store 只做「转发 + 记账」。
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import type { PetEmotion, PetState, Rect } from '@/components/pet/types'
import { is_tauri_runtime, tauri_invoke } from '@/api/tauri'

/** 安全区上报体，字段名与设计 §5.2 逐字对齐 */
export interface SafeZonePayload {
  origin: { x: number, y: number }
  scale: number
  viewport: { w: number, h: number }
  forbidden: Rect[]
}

/** pet_move_to 的默认动画时长（设计 §7.3：400ms 平滑，不做瞬移） */
const DEFAULT_MOVE_MS = 400

/* ---------------------------------------------------------------------------
 * PET-14（Wave 4 Lane A）· 情绪标签 → 浮窗状态
 * ------------------------------------------------------------------------- */

/**
 * 情绪标签白名单（11 个，与 ai-python/app/core/emotion.py 的 EMOTION_LABELS 逐字对齐）。
 * 2026-12-16 用户裁决：在原有 6 档基础上新增 surprised / angry / confused / sleepy / proud；
 * 新增档位只由「手动面板 / pet_emote 工具」显式触发，不参与闲聊词袋自动分类
 * （词袋规则仍只产出原 6 档，避免关键词误判把普通句子演成惊讶/生气）。
 */
export const EMOTION_LABELS: readonly PetEmotion[] = [
  'neutral', 'happy', 'excited', 'sad', 'worried', 'shy',
  'surprised', 'angry', 'confused', 'sleepy', 'proud'
]

/** 11 档情绪 → 浮窗 PetState（动作 4 的唯一映射点；Rust 侧是自由字符串，无需改动） */
export const EMOTION_PET_STATE: Record<PetEmotion, PetState> = {
  neutral: 'emo_neutral',
  happy: 'emo_happy',
  excited: 'emo_excited',
  sad: 'emo_sad',
  worried: 'emo_worried',
  shy: 'emo_shy',
  surprised: 'emo_surprised',
  angry: 'emo_angry',
  confused: 'emo_confused',
  sleepy: 'emo_sleepy',
  proud: 'emo_proud'
}

/**
 * 忙态：优先级 speaking > listening > thinking > 情绪 > idle（动作 5）。
 * 这些状态进行中一律不派发情绪动作。
 * `hide` 也列进来：浮窗已淡出卸载，一条闲聊回复不该把它叫醒（动作 6「不打扰既有业务态」）。
 */
const BUSY_STATES: readonly PetState[] = ['speak', 'listen', 'think', 'hide']

/** 当前状态是否允许被情绪动作打断 */
export function is_interruptible(current: PetState): boolean {
  return !BUSY_STATES.includes(current)
}

/** 未知 / 非法 emotion 一律回落 neutral（动作 6），不抛异常 */
export function to_emotion(value: unknown): PetEmotion {
  return typeof value === 'string' && (EMOTION_LABELS as readonly string[]).includes(value)
    ? (value as PetEmotion)
    : 'neutral'
}

/* --- 前端兜底分类器：与 ai-python/app/core/emotion.py 同一套规则的字面移植 -------
 * 单一真源是后端；这里只在后端没带 emotion 时兜底，并在 store 里标
 * emotion_source = 'frontend_fallback'（禁止把兜底写成后端已下发）。
 * 优先级与后端一致：worried > sad > shy > excited > happy > neutral。 */
const WORRIED_WORDS = ['怎么办', '咋办', '出错了', '出问题了', '报错', '失败', '有问题', '不对劲', '坏了', '糟了', '完了', '担心', '紧张', '害怕', '不安', '焦虑', '急死', '求助', '帮帮我', '救命', '不会吧', 'error', 'failed', 'broken']
const SAD_WORDS = ['难过', '伤心', '失落', '郁闷', '沮丧', '失望', '难受', '无聊', '没意思', '唉', '好累', '累了', '对不起', '抱歉', '遗憾', '可惜', '再见', '拜拜', '下次聊', '先走了', '哭了', '想哭', '惨', 'sad', 'upset']
const SHY_WORDS = ['害羞', '不好意思', '羞涩', '过奖', '哪里哪里', '夸张了', '低调', '偷偷', '捂脸', '别夸', '唔', '呃', 'emm', '嗯哼', 'shy']
const EXCITED_WORDS = ['哇', '天哪', '我的天', '我去', '竟然', '居然', '太棒了', '太开心', '激动', '惊喜', '绝了', '冲呀', '冲啊', '万岁', 'yay', 'wow', 'amazing']
const HAPPY_WORDS = ['谢谢', '感谢', '多谢', '辛苦了', '真棒', '好棒', '不错', '厉害', '赞', '优秀', '喜欢', '开心', '高兴', '满意', '太好了', '好耶', '完美', '靠谱', '给力', 'thanks', 'great', 'nice']

/** 感叹号密集阈值 / 叠词阈值（与后端 EXCLAMATION_THRESHOLD、REDUPLICATION_THRESHOLD 一致） */
const EXCLAMATION_THRESHOLD = 2
/** 连续同一字符 ≥3 次（哈哈哈 / 冲冲冲）；标点后缀单独排除 */
const REDUPLICATION_RE = /(.)\1{2,}/
const NON_REDUPLICATING = ' \t\r\n,.!?;:、。，！？；：…—-·~～"\'“”‘’()（）[]【】*'

function has_reduplication(text: string): boolean {
  const m = REDUPLICATION_RE.exec(text)
  return !!m && !NON_REDUPLICATING.includes(m[1])
}

/** 纯规则、零 IO、零 LLM；未匹配回落 neutral */
export function classify_emotion_local(text: string): PetEmotion {
  if (typeof text !== 'string' || !text.trim()) return 'neutral'
  const t = text.toLowerCase()
  const hit = (words: readonly string[]) => words.some((w) => t.includes(w))
  if (hit(WORRIED_WORDS)) return 'worried'
  if (hit(SAD_WORDS)) return 'sad'
  if (hit(SHY_WORDS)) return 'shy'
  let bangs = 0
  for (const ch of t) if (ch === '!' || ch === '！') bangs += 1
  if (hit(EXCITED_WORDS) || bangs >= EXCLAMATION_THRESHOLD || has_reduplication(t)) return 'excited'
  if (hit(HAPPY_WORDS)) return 'happy'
  return 'neutral'
}

export const usePetStore = defineStore('pet', () => {
  const visible = ref(false)
  const state = ref<PetState>('idle')
  const text = ref('')
  const level = ref(0)
  /** 最近一次成功上报安全区的本地时间戳（ms）；0 表示尚未上报 */
  const safe_reported_at = ref(0)
  /** 最近一次成功上报的禁区条数 */
  const forbidden_count = ref(0)
  /** Rust 侧命令是否可用（浏览器态恒为 false） */
  const available = ref(false)
  /** PET-14：最近一次派发到浮窗的情绪标签 */
  const emotion = ref<PetEmotion>('neutral')
  /** PET-14：情绪标签来源。`rule` = 后端下发，`frontend_fallback` = 前端本地兜底，'' = 尚未派发 */
  const emotion_source = ref<'rule' | 'frontend_fallback' | ''>('')
  /** PET-14：最近一次因忙态（播报/听写/思考/隐藏）而被丢弃的情绪，0 = 没有丢弃过 */
  const last_emotion_dropped_at = ref(0)

  /**
   * 统一守卫 + 统一错误吞掉。
   * 返回 true 表示命令真的调用成功（用于区分「浏览器 no-op」与「Rust 已收到」）。
   */
  async function call(command: string, args?: Record<string, unknown>): Promise<boolean> {
    if (!is_tauri_runtime()) return false
    try {
      await tauri_invoke(command, args)
      available.value = true
      return true
    } catch (err) {
      available.value = false
      console.warn(`[pet] ${command} 调用失败：`, err)
      return false
    }
  }

  /**
   * 派发浮窗状态（idle/listen/think/speak/success/fail/scan/dodge/hide + PET-14 的 6 个 emo_*）。
   * `next_emotion` 只用于本地记账（浮窗侧从 `emo_*` 状态名反推情绪），不改变 §5.2 的命令入参。
   */
  async function dispatch(
    next_state: PetState,
    next_text?: string,
    next_level?: number,
    turn_id?: string,
    next_emotion?: PetEmotion
  ): Promise<void> {
    state.value = next_state
    if (next_text !== undefined) text.value = next_text
    if (next_level !== undefined) level.value = next_level
    if (next_emotion !== undefined) emotion.value = next_emotion

    const args: Record<string, unknown> = { state: next_state }
    if (next_text !== undefined) args.text = next_text
    if (next_level !== undefined) args.level = next_level
    if (turn_id !== undefined) args.turn_id = turn_id

    await call('pet_dispatch', args)
  }

  /**
   * PET-14 动作 3 / 动作 5：把情绪标签派发成 `emo_*` 浮窗状态。
   *
   * 打断策略选**丢弃**（不排队）：情绪只是 1.2~2.0s 的装饰性演出，绑定的是「这一条回复」；
   * 排队会让它在播报结束、用户已经看下一条时才演出，语义错位，还可能积压成一串抖动。
   * 忙态判定用优先级 speaking > listening > thinking > 情绪 > idle（动作 5）。
   *
   * @param busy 外部忙信号（如 TTS `playing`）；store 自己的 `state` 只反映已派发过的状态。
   * @returns true = 已派发；false = 被丢弃（含浏览器态，浏览器态由 `call()` 兜成 no-op）。
   */
  async function dispatch_emotion(
    next_emotion: unknown,
    options: { text?: string, turn_id?: string, busy?: boolean, source?: 'rule' | 'frontend_fallback' } = {}
  ): Promise<boolean> {
    const tag = to_emotion(next_emotion)
    if (options.busy || !is_interruptible(state.value)) {
      last_emotion_dropped_at.value = Date.now()
      return false
    }
    emotion_source.value = options.source ?? 'rule'
    await dispatch(EMOTION_PET_STATE[tag], options.text, undefined, options.turn_id, tag)
    return true
  }

  /**
   * AI 自主控制入口（WS `pet_action` → 本方法 → 壳）：
   * 2026-12-16 动作已下线（模型无手臂骨骼，动作会变形），只处理 emotion / text；
   * 旧客户端仍可能带 clip，这里忽略并告警，不引入第二套协议。
   */
  async function play_action(clip?: string, text?: string, emotion?: unknown): Promise<void> {
    if (typeof clip === 'string' && clip) {
      console.warn(`[pet] 动作已下线，忽略 clip：${clip}`)
    }
    const tag = typeof emotion === 'string' && (EMOTION_LABELS as readonly string[]).includes(emotion)
      ? (emotion as PetEmotion)
      : undefined
    if (tag) {
      await dispatch(EMOTION_PET_STATE[tag], text, undefined, undefined, tag)
      return
    }
    if (typeof text === 'string') await dispatch('idle', text)
  }

  /** 显示/隐藏浮窗 */
  async function set_visible(next_visible: boolean): Promise<void> {    visible.value = next_visible
    await call('pet_set_visible', { visible: next_visible })
  }

  /**
   * 移动浮窗。
   * x / y 为屏幕左上角起算的物理像素（与 Tauri Position::Physical 一致），
   * 既不是 CSS px，原点也不在主窗口；调用方不要先除 scale_factor。
   */
  async function move_to(x: number, y: number, duration_ms: number = DEFAULT_MOVE_MS): Promise<void> {
    await call('pet_move_to', { x, y, duration_ms })
  }

  /** 上报安全区（一次全量，不做增量） */
  async function report_safe_zones(payload: SafeZonePayload): Promise<void> {
    const ok = await call('pet_report_safe_zones', {
      origin: payload.origin,
      scale: payload.scale,
      viewport: payload.viewport,
      forbidden: payload.forbidden
    })
    if (!ok) return
    safe_reported_at.value = Date.now()
    forbidden_count.value = payload.forbidden.length
  }

  return {
    visible,
    state,
    text,
    level,
    safe_reported_at,
    forbidden_count,
    available,
    emotion,
    emotion_source,
    last_emotion_dropped_at,
    dispatch,
    dispatch_emotion,
    play_action,
    set_visible,
    move_to,
    report_safe_zones
  }
})