/**
 * 本文件用途：桌面系统通知的 composable —— 开关、未聚焦判定、Tauri 调用与点击深链接线。
 * 依据契约：
 *   - doc/电子规划/ag/cards/K2-TAURI.md（AA-17）
 *   - doc/电子规划/ag/design/R-Batch5-AA-Phase2-规划.md §2 裁定 6、§3 配置
 * 主要责任：
 *   1. 开关 `desktop.notifications.enabled`（localStorage，默认 false，浏览器与壳一致）；
 *   2. 只有「Tauri 环境 + 开关开启 + high 优先级 + 主窗未聚焦」才走系统通知，
 *      其余全部返回结构化原因（站内消息不受影响）；
 *   3. 订阅 Rust 的通知点击事件，按深链 `/tasks/{task_id}` 跳转（无 task_id 只打开主窗）。
 * 说明：
 *   - 本文件不 import router，`bind_desktop_notify_activation(router)` 由 main.ts 注入，
 *     避免 router ↔ store/composable 的循环依赖；
 *   - 后端 DND 命中时不会推送 notification 事件，本层不另造通道，也不做重试/补偿。
 */
import { ref } from 'vue'
import type { Router } from 'vue-router'
import {
  desktop_activation_target,
  desktop_notify,
  is_desktop,
  on_desktop_activation,
  type DesktopNotifyOutcome
} from '@/api/desktop'

/** 开关键名与规划文档 §3 的配置项逐字一致；值为 'true' / 'false' */
export const DESKTOP_NOTIFICATIONS_KEY = 'desktop.notifications.enabled'

/** 读取开关；缺省 / 非法值 / 隐私模式一律 false（默认关闭是卡的硬要求） */
export function desktop_notifications_enabled(): boolean {
  try {
    return localStorage.getItem(DESKTOP_NOTIFICATIONS_KEY) === 'true'
  } catch {
    return false
  }
}

/** 写入开关；localStorage 不可写时只影响持久化，不抛错 */
export function set_desktop_notifications_enabled(enabled: boolean): void {
  try {
    localStorage.setItem(DESKTOP_NOTIFICATIONS_KEY, enabled ? 'true' : 'false')
  } catch {
    /* 隐私模式 / 配额满：忽略，开关回落默认 false */
  }
}

export interface DesktopNotifyOptions {
  /** 后端 event 优先级：只有 high 允许镜像到系统通知；normal/low 只站内 */
  priority?: string
  /** 绕过优先级过滤（仅显式用户动作/调试；默认 false） */
  force?: boolean
}

/** 仅依赖路由的 push 能力，避免 composable 持有完整 Router 实例。 */
export type DesktopRouterLike = Pick<Router, 'push'>

/** 站内可见且聚焦：只发站内消息，不弹系统通知 */
function app_in_foreground(): boolean {
  if (typeof document === 'undefined') return false
  const visible = document.visibilityState === 'visible'
  return visible && (typeof document.hasFocus !== 'function' || document.hasFocus())
}

export function useDesktopNotify() {
  /** 当前是否运行在 Tauri 壳内（浏览器恒 false） */
  const supported = is_desktop()
  /** 响应式开关（初值来自 localStorage；写入时同步持久化） */
  const enabled = ref(desktop_notifications_enabled())

  function set_enabled(value: boolean): void {
    set_desktop_notifications_enabled(value)
    enabled.value = desktop_notifications_enabled()
  }

  /**
   * 发送系统通知（受开关/优先级/前台判定约束）。
   * 返回值永不 reject：浏览器 no-op、开关关闭、优先级不足都返回 reason。
   */
  async function notify(
    title: string,
    body: string,
    task_id?: number | string | null,
    options: DesktopNotifyOptions = {}
  ): Promise<DesktopNotifyOutcome> {
    if (!supported) return { delivered: false, reason: 'not-desktop' }
    if (!desktop_notifications_enabled()) {
      enabled.value = false
      return { delivered: false, reason: 'disabled' }
    }
    enabled.value = true
    if (!options.force && options.priority !== 'high') {
      return { delivered: false, reason: 'priority' }
    }
    // 双重判定：这里先挡一层，Rust 侧还会再查一次窗口焦点（防御历史竞态）
    if (app_in_foreground()) return { delivered: false, reason: 'focused' }
    return desktop_notify({ title, body, task_id })
  }

  /** 任务级便捷入口：标题/正文 + 可点击深链 `/tasks/{task_id}` */
  async function notify_task(
    task_id: number | string,
    title: string,
    body: string,
    options: DesktopNotifyOptions = { priority: 'high' }
  ): Promise<DesktopNotifyOutcome> {
    return notify(title, body, task_id, options)
  }

  return { supported, enabled, set_enabled, notify, notify_task }
}

/**
 * 订阅 Rust 的通知点击事件并深链。返回值是卸载函数（浏览器恒为空函数）。
 * 无 task_id 的点击不改当前页面：Rust 已把主窗显示并取焦。
 */
export function bind_desktop_notify_activation(router: DesktopRouterLike): () => void {
  let disposed = false
  let unlisten: (() => void) | null = null

  void on_desktop_activation((activation) => {
    const target = desktop_activation_target(activation)
    if (!target) return
    try {
      void Promise.resolve(router.push(target)).catch(() => {
        /* 导航失败（如守卫重定向）不阻塞通知事件处理 */
      })
    } catch {
      /* router.push 同步异常同样吞掉 */
    }
  }).then((off) => {
    if (disposed) off()
    else unlisten = off
  })

  return () => {
    disposed = true
    if (unlisten) {
      unlisten()
      unlisten = null
    }
  }
}