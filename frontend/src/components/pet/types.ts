export type PetState =
  | 'idle' | 'listen' | 'think' | 'speak' | 'success'
  | 'fail' | 'scan' | 'dodge' | 'hide'
export interface Rect { x: number; y: number; w: number; h: number }
export interface Diagnostics {
  visible: boolean; ignore_cursor: boolean; cursor_local: { x: number; y: number } | null
  hit_regions: Rect[]; forbidden_count: number; last_dispatch: string | null; last_move: { x: number; y: number } | null
}