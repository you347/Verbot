export type PetState =
  | 'idle' | 'listen' | 'think' | 'speak' | 'success'
  | 'fail' | 'scan' | 'dodge' | 'hide'
export interface Rect { x: number; y: number; w: number; h: number }
/** 浮窗形象尺寸档位（相对 100% 的比例），与 PetSizeMenu 的 LEVELS 同源 */
export type PetSizeRatio = 0.3 | 0.5 | 1 | 1.5
export interface Diagnostics {
  visible: boolean; ignore_cursor: boolean; cursor_local: { x: number; y: number } | null
  hit_regions: Rect[]; forbidden_count: number; last_dispatch: string | null; last_move: { x: number; y: number } | null
}