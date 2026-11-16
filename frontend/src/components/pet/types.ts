/**
 * PET-14（Wave 4 Lane A）追加：6 个情绪态 `emo_*`。
 * - 依据 doc/电子规划/p4/cards/PET-14-EMOTION.md 动作 4，Rust 侧 `pet_dispatch(state: String)`
 *   是自由字符串透传，新增取值不触碰 desktop/src-tauri（设计 §5.3 的 payload 结构不变）；
 * - 事件总表与信封 {type,timestamp,data} 不变，只是 `state` 的取值域从 9 个扩到 15 个；
 * - 情绪标签本身（6 个，白名单不可扩）见下方 PetEmotion。
 */
export type PetState =
  | 'idle' | 'listen' | 'think' | 'speak' | 'success'
  | 'fail' | 'scan' | 'dodge' | 'hide'
  | 'emo_neutral' | 'emo_happy' | 'emo_excited' | 'emo_sad' | 'emo_worried' | 'emo_shy'

/** PET-14 情绪标签白名单：只能这 6 个，未匹配一律 neutral（不许猜、不许扩） */
export type PetEmotion = 'neutral' | 'happy' | 'excited' | 'sad' | 'worried' | 'shy'
export interface Rect { x: number; y: number; w: number; h: number }
/** 浮窗形象尺寸档位（相对 100% 的比例），与 PetSizeMenu 的 LEVELS 同源 */
export type PetSizeRatio = 0.3 | 0.5 | 1 | 1.5
export interface Diagnostics {
  visible: boolean; ignore_cursor: boolean; cursor_local: { x: number; y: number } | null
  hit_regions: Rect[]; forbidden_count: number; last_dispatch: string | null; last_move: { x: number; y: number } | null
}