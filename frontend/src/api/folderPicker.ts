/**
 * 本文件用途：桌面端「原生文件夹选择器」的唯一出口（Tauri v2 `tauri-plugin-dialog`）。
 * 依据：工作区选择卡（Qoder 式工作区选择）—— 桌面端用系统原生文件夹选择器拿真实绝对路径，
 *      浏览器端保留现有目录树兜底。
 * 主要责任：
 *   1. 只在 Tauri 壳内调用原生对话框（`is_desktop()` 复用 api/desktop.ts 的探测口径）；
 *   2. 只做「选目录」：`open({ directory: true })`，不做任何额外文件读写；
 *   3. 结果三态明确：`ok=false`（不可用/调用失败 → 调用方回退目录树）、
 *      `ok=true, path=null`（用户取消）、`ok=true, path=...`（选中）。
 * 说明：
 *   - 选择结果**可能是宿主（Windows）绝对路径**，必须再调 `POST /api/v1/workspaces/resolve`
 *     换成容器路径（映射与白名单都在后端），本模块不拼接也不裁剪路径；
 *   - 不在浏览器里动态 import 桌面依赖：浏览器恒 `ok=false`。
 */
import { is_desktop } from '@/api/desktop'

/** 原生对话框的最小鸭子类型（只声明本文件用到的 open） */
export interface NativeDialogApi {
  open?: (options?: Record<string, unknown>) => Promise<unknown>
}

/** 原生选择结果：ok=false 表示「原生不可用或调用失败」，path=null 且 ok=true 表示用户取消 */
export interface NativePickResult {
  ok: boolean
  path: string | null
}

/** 取原生 dialog 插件：兼容测试注入的 `window.__TAURI__.dialog` 桩，否则懒加载 `@tauri-apps/plugin-dialog`（发布版 #3 关闭 withGlobalTauri） */
async function load_dialog(): Promise<NativeDialogApi | null> {
  const global_dialog = (
    window as unknown as { __TAURI__?: { dialog?: NativeDialogApi } }
  ).__TAURI__?.dialog
  if (typeof global_dialog?.open === 'function') {
    return global_dialog
  }
  try {
    const module = await import('@tauri-apps/plugin-dialog')
    return typeof module.open === 'function' ? { open: module.open } : null
  } catch {
    return null
  }
}

/**
 * 打开原生文件夹选择器。
 *
 * @param title 对话框标题（默认「选择工作区目录」）
 * @returns 三态结果，见 {@link NativePickResult}
 */
export async function pick_directory_native(
  title = '选择工作区目录'
): Promise<NativePickResult> {
  if (!is_desktop()) return { ok: false, path: null }
  const dialog = await load_dialog()
  if (typeof dialog?.open !== 'function') return { ok: false, path: null }
  try {
    const picked = await dialog.open({
      directory: true,
      multiple: false,
      title
      // 只选目录即可；不预置起始路径，避免把容器路径（/workspaces）塞进宿主选择器
    })
    return { ok: true, path: normalize_native_pick(picked) }
  } catch (error) {
    console.warn('[desktop] 原生文件夹选择失败，回退目录树：', error)
    return { ok: false, path: null }
  }
}

/**
 * 归一化 plugin-dialog 的返回值：`string` / `string[]` / `null` / `{ path }`。
 * 只接受非空字符串；数组取第一项（multiple: false 时不会出现）。
 */
export function normalize_native_pick(value: unknown): string | null {
  if (typeof value === 'string') {
    const text = value.trim()
    return text ? text : null
  }
  if (Array.isArray(value)) {
    return normalize_native_pick(value[0])
  }
  if (value && typeof value === 'object') {
    const record = value as { path?: unknown }
    return normalize_native_pick(record.path)
  }
  return null
}