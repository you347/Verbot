/**
 * PET-14（Wave 4 Lane A）追加：情绪态 `emo_*`。
 * - 依据 doc/电子规划/p4/cards/PET-14-EMOTION.md 动作 4，Rust 侧 `pet_dispatch(state: String)`
 *   是自由字符串透传，新增取值不触碰 desktop/src-tauri（设计 §5.3 的 payload 结构不变）；
 * - 事件总表与信封 {type,timestamp,data} 不变，只是 `state` 的取值域扩到 9 + N 个；
 * - 情绪标签见下方 PetEmotion（2026-12-16 用户裁决：由 6 档扩到 11 档）。
 */
export type PetState =
  | 'idle' | 'listen' | 'think' | 'speak' | 'success'
  | 'fail' | 'scan' | 'dodge' | 'hide'
  | 'emo_neutral' | 'emo_happy' | 'emo_excited' | 'emo_sad' | 'emo_worried' | 'emo_shy'
  | 'emo_surprised' | 'emo_angry' | 'emo_confused' | 'emo_sleepy' | 'emo_proud'

/** 情绪标签白名单：未匹配一律 neutral；取值必须与 ai-python/app/core/emotion.py 逐字一致 */
export type PetEmotion =
  | 'neutral' | 'happy' | 'excited' | 'sad' | 'worried' | 'shy'
  | 'surprised' | 'angry' | 'confused' | 'sleepy' | 'proud'
export interface Rect { x: number; y: number; w: number; h: number }
/** 浮窗形象尺寸档位（相对 100% 的比例），与 PetSizeMenu 的 LEVELS 同源 */
export type PetSizeRatio = 0.3 | 0.5 | 1
export interface Diagnostics {
  visible: boolean; ignore_cursor: boolean; cursor_local: { x: number; y: number } | null
  hit_regions: Rect[]; forbidden_count: number; last_dispatch: string | null; last_move: { x: number; y: number } | null
}