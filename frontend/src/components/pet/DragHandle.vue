<script setup lang="ts">
/**
 * 本文件用途：浮窗左上角的 24 × 24 拖拽手柄——只有这块能拖窗口，
 * 整窗 data-tauri-drag-region 会让「点角色」变成「拖窗口」，本卡明令禁止。
 * 边界：吸附 / 避让 / 安全区全部在 Rust，前端只把落点交回去。
 */
import { ref } from 'vue'
import type { Rect } from '@/components/pet/types'

interface TauriWindowLike {
  startDragging?: () => Promise<void>
  outerPosition?: () => Promise<{ x: number; y: number }>
}

const root = ref<HTMLDivElement | null>(null)
const dragging = ref(false)

/**
 * 拖拽起止事件：浮窗侧用它给表情反馈（开始 → 惊讶，结束 → 害羞）。
 * 为什么在这里而不是 VoiceAvatar：浮窗里 `:deep(.voice-avatar){pointer-events:none}`，
 * 角色本体收不到 pointerdown，真正能拖的入口只有这个手柄。
 */
const emit = defineEmits<{ drag_start: []; drag_end: [] }>()

/** 无 Tauri 环境（浏览器直开）时全部返回 null，调用点自行短路 */
function current_window(): TauriWindowLike | null {
  const t = (
    window as unknown as {
      __TAURI__?: {
        window?: { getCurrentWindow?: () => TauriWindowLike }
        webviewWindow?: { getCurrentWebviewWindow?: () => TauriWindowLike }
      }
    }
  ).__TAURI__
  if (!t) return null
  return t.window?.getCurrentWindow?.() ?? t.webviewWindow?.getCurrentWebviewWindow?.() ?? null
}

function invoke(cmd: string, args: Record<string, unknown>): void {
  const t = (
    window as unknown as {
      __TAURI__?: { core?: { invoke?: (name: string, a?: Record<string, unknown>) => Promise<unknown> } }
    }
  ).__TAURI__
  if (!t?.core?.invoke) return
  t.core.invoke(cmd, args).catch((err: unknown) => console.warn(`[pet] ${cmd} 调用失败`, err))
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms))
}

async function on_pointer_down(e: PointerEvent): Promise<void> {
  if (e.button !== 0) return
  const win = current_window()
  if (!win?.startDragging) return
  e.preventDefault()
  try {
    dragging.value = true
    emit('drag_start')
    await win.startDragging()
    // startDragging 在 Windows 上会阻塞到鼠标抬起，这里再等一拍读数，避免拿到拖动前的旧位置
    await sleep(180)
    const pos = await win.outerPosition?.()
    if (!pos) return
    // pet_move_to 的 x/y 是屏幕物理像素（见 悬浮助手-升级设计.md §5.4），
    // outerPosition() 已是物理值，这里不得再除 scale_factor
    invoke('pet_move_to', {
      x: Math.round(pos.x),
      y: Math.round(pos.y),
      duration_ms: 0
    })
  } catch (err: unknown) {
    console.warn('[pet] startDragging 失败', err)
  } finally {
    dragging.value = false
    emit('drag_end')
  }
}

function rect(): Rect | null {
  const el = root.value
  if (!el) return null
  const r = el.getBoundingClientRect()
  if (!r.width || !r.height) return null
  return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) }
}

defineExpose({ rect })
</script>

<template>
  <div
    ref="root"
    class="pet-drag-handle"
    :data-dragging="dragging"
    aria-hidden="true"
    @pointerdown="on_pointer_down"
  >
    <span class="pet-drag-handle__grip" />
  </div>
</template>

<style scoped>
.pet-drag-handle {
  position: absolute;
  top: var(--sp-2);
  left: var(--sp-2);
  width: 24px;
  height: 24px;
  display: grid;
  place-items: center;
  box-sizing: border-box;
  border: 0.5px solid color-mix(in srgb, var(--border) 90%, transparent);
  border-radius: var(--radius-sm);
  background: color-mix(in srgb, var(--surface) 72%, transparent);
  cursor: grab;
  pointer-events: auto;
  touch-action: none;
  transition: background var(--dur-fast) var(--ease-out);
}

.pet-drag-handle:hover {
  background: color-mix(in srgb, var(--surface-3) 82%, transparent);
}

.pet-drag-handle[data-dragging='true'] {
  cursor: grabbing;
}

.pet-drag-handle__grip {
  width: 10px;
  height: 10px;
  color: color-mix(in srgb, var(--text) 55%, transparent);
  background-image: radial-gradient(currentColor 1px, transparent 1px);
  background-size: 4px 4px;
  background-position: 0 0;
}
</style>