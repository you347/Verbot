/**
 * 本文件用途：Tauri v2 桌面能力的统一桥接（安全修复 #3）。
 *
 * 背景：发布构建关闭 `withGlobalTauri` 后，`window.__TAURI__` 不再注入；
 * 桌面调用必须通过 `@tauri-apps/api` 的模块导入（按需引入）完成。为兼容既有单测
 * 对 `window.__TAURI__` 桩的用法，本桥接优先使用全局桩（若存在），否则走模块 API；
 * 浏览器直开（非 Tauri 环境）恒返回 no-op / null，不抛错。
 *
 * 说明：`@tauri-apps/api` 是桌面壳暴露的标准前端 SDK；本模块不新增任何自定义 IPC 命令。
 */
import { invoke as core_invoke, isTauri } from '@tauri-apps/api/core'
import { listen as core_listen } from '@tauri-apps/api/event'
import { availableMonitors, currentMonitor, getCurrentWindow } from '@tauri-apps/api/window'
import { getCurrentWebviewWindow } from '@tauri-apps/api/webviewWindow'

type TauriEventHandler = (event: { payload: unknown }) => void

interface GlobalTauriLike {
  core?: {
    invoke?: (command: string, args?: Record<string, unknown>) => Promise<unknown>
  }
  event?: {
    listen?: (event: string, handler: TauriEventHandler) => Promise<() => void>
  }
  window?: {
    getCurrentWindow?: () => Record<string, unknown>
    currentMonitor?: () => Promise<Record<string, unknown> | null>
    availableMonitors?: () => Promise<Array<Record<string, unknown>>>
  }
  webviewWindow?: {
    getCurrentWebviewWindow?: () => Record<string, unknown>
  }
}

function global_tauri(): GlobalTauriLike | null {
  if (typeof window === 'undefined') return null
  return (window as unknown as { __TAURI__?: GlobalTauriLike }).__TAURI__ ?? null
}

function module_runtime(): boolean {
  try {
    return isTauri()
  } catch {
    return false
  }
}

/** 是否处于 Tauri 运行时（含测试注入的全局桩） */
export function is_tauri_runtime(): boolean {
  const global = global_tauri()
  if (global && typeof global.core?.invoke === 'function') return true
  return module_runtime()
}

/** 调用 Rust 命令（仅 Tauri 环境；调用方需先用 is_tauri_runtime 守卫） */
export async function tauri_invoke(
  command: string,
  args?: Record<string, unknown>
): Promise<unknown> {
  const global = global_tauri()
  if (typeof global?.core?.invoke === 'function') {
    return global.core.invoke(command, args)
  }
  return core_invoke(command, args)
}

/** 监听 Tauri 事件，返回卸载函数；回调收到 `{ payload }` 形态 */
export async function tauri_listen(
  event: string,
  handler: TauriEventHandler
): Promise<() => void> {
  const global = global_tauri()
  if (typeof global?.event?.listen === 'function') {
    const un = await global.event.listen(event, handler)
    return typeof un === 'function' ? un : () => {}
  }
  const un = await core_listen(event, (e) => handler({ payload: e.payload }))
  return typeof un === 'function' ? un : () => {}
}

/** 当前 Tauri 窗口句柄；浏览器 / 测试无桩时返回 null */
export function tauri_current_window(): Record<string, unknown> | null {
  const global = global_tauri()
  const from_global =
    global?.window?.getCurrentWindow?.() ?? global?.webviewWindow?.getCurrentWebviewWindow?.()
  if (from_global) return from_global
  if (!module_runtime()) return null
  try {
    return getCurrentWindow() as unknown as Record<string, unknown>
  } catch {
    try {
      return getCurrentWebviewWindow() as unknown as Record<string, unknown>
    } catch {
      return null
    }
  }
}

/** 当前窗口标签（main / pet / ...）；非 Tauri 或读取失败返回空串 */
export function tauri_current_window_label(): string {
  try {
    const window_handle = tauri_current_window()
    const label = window_handle?.label
    return typeof label === 'string' ? label : ''
  } catch {
    return ''
  }
}

/** 当前显示器信息；浏览器 / 失败返回 null */
export async function tauri_current_monitor(): Promise<Record<string, unknown> | null> {
  const global = global_tauri()
  if (typeof global?.window?.currentMonitor === 'function') {
    return (await global.window.currentMonitor()) ?? null
  }
  if (!module_runtime()) return null
  try {
    return (await currentMonitor()) as unknown as Record<string, unknown> | null
  } catch {
    return null
  }
}

/** 所有显示器信息；浏览器 / 失败返回空数组 */
export async function tauri_available_monitors(): Promise<Array<Record<string, unknown>>> {
  const global = global_tauri()
  if (typeof global?.window?.availableMonitors === 'function') {
    return (await global.window.availableMonitors()) ?? []
  }
  if (!module_runtime()) return []
  try {
    return (await availableMonitors()) as unknown as Array<Record<string, unknown>>
  } catch {
    return []
  }
}
