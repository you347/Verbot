/**
 * 桌面端自动更新（Tauri updater + process 插件）。
 *
 * 约束：
 * - 仅 Tauri 桌面运行时启用；普通浏览器返回 null / false（no-op）。
 * - 更新源（latest.json URL）与验签公钥由发布构建注入 plugins.updater 配置；
 *   仓库内不保存私钥/证书。开发构建未配置 updater 时 check() 抛错，这里静默吞掉。
 * - 使用动态 import，避免浏览器构建未安装插件或非桌面环境加载原生插件桥。
 */
import { is_tauri_runtime } from './tauri'

export interface DesktopUpdateInfo {
  version: string
  current_version: string
  notes?: string
  date?: string
}

/** 检查是否存在可用更新；无更新/未启用 updater/网络失败统一返回 null（不打断启动）。 */
export async function check_desktop_update(): Promise<DesktopUpdateInfo | null> {
  if (!is_tauri_runtime()) return null
  try {
    const updater = await import('@tauri-apps/plugin-updater')
    const update = await updater.check()
    if (!update) return null
    return {
      version: String(update.version ?? ''),
      current_version: String(update.currentVersion ?? ''),
      notes: update.body,
      date: update.date
    }
  } catch {
    return null
  }
}

/** 下载并安装更新，完成后重启应用；成功返回 true（实际上会重启进程）。 */
export async function install_desktop_update(): Promise<boolean> {
  if (!is_tauri_runtime()) return false
  try {
    const updater = await import('@tauri-apps/plugin-updater')
    const process_plugin = await import('@tauri-apps/plugin-process')
    const update = await updater.check()
    if (!update) return false
    await update.downloadAndInstall()
    await process_plugin.relaunch()
    return true
  } catch {
    return false
  }
}
