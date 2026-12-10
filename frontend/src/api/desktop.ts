/**
 * 本文件用途：桌面壳（Tauri v2）能力的前端出口 —— 系统通知 + 深链解析。
 * 依据契约：
 *   - doc/电子规划/ag/cards/K2-TAURI.md（AA-17：通知权限/未聚焦/点击深链）
 *   - doc/电子规划/ag/design/R-Batch5-AA-Phase2-规划.md §2 裁定 6、§3 配置
 * 主要责任：
 *   1. 探测 Tauri 环境（withGlobalTauri 的 `window.__TAURI__`），浏览器直开一律 no-op；
 *   2. 把系统通知转成 Rust 命令 `desktop_notify(title, body, task_id?)`；
 *   3. 解析通知点击/OS 深链（`/tasks/{id}`、`verbot://tasks/{id}`、`?task={id}`）为路由目标。
 * 说明：
 *   - Rust 侧另有「主窗已聚焦则只走站内」「2s 防抖」「权限失败返回可读错误」三重保护，
 *     本层只做环境探测与入参归一化，失败绝不抛给调用方；
 *   - 浏览器 no-op 返回 `reason: 'not-desktop'`，与「开关关闭」「优先级不足」可区分。
 */

/** 系统通知点击后 Rust 向前端 main webview 派发的事件名（与 desktop/src-tauri/src/notify.rs 一致） */
export const DESKTOP_NOTIFY_ACTIVATED_EVENT = 'desktop://notify-activated'

/** 深链只接受正整数任务 ID（与 DB tasks.id 一致；拒绝 `new` / 路径注入 / 负数） */
const TASK_ID_RE = /^[1-9]\d{0,18}$/

/** 相对 URL 解析基准（仅用于把站内路径转成 URL 对象，不参与网络请求） */
const LINK_BASE = 'http://desktop.local'

/** Tauri 全局 API 的最小鸭子类型（只声明本文件用到的部分） */
export interface DesktopTauriApi {
  core?: {
    invoke?: (command: string, args?: Record<string, unknown>) => Promise<unknown>
  }
  event?: {
    listen?: (
      event: string,
      handler: (event: { payload: unknown }) => void
    ) => Promise<unknown>
  }
}

/** 取 `window.__TAURI__`；浏览器 / SSR 恒为 null */
export function desktop_tauri(): DesktopTauriApi | null {
  if (typeof window === 'undefined') return null
  return (window as unknown as { __TAURI__?: DesktopTauriApi }).__TAURI__ ?? null
}

/** 是否运行在 Tauri 桌面壳内（只认 core.invoke，避免半初始化环境误判） */
export function is_desktop(): boolean {
  return typeof desktop_tauri()?.core?.invoke === 'function'
}

/* -------------------------------------------------------------------------- */
/* 系统通知                                                                   */
/* -------------------------------------------------------------------------- */

/** `desktop_notify` 入参（task_id 可选：没有就只打开主窗，不深链） */
export interface DesktopNotifyRequest {
  title: string
  body: string
  task_id?: string | number | null
}

/**
 * 通知结果。`reason` 取值：
 *   sent / focused（主窗已聚焦，只站内）/ throttled（2s 防抖）/
 *   not-desktop / disabled / priority / invalid / error
 */
export interface DesktopNotifyOutcome {
  delivered: boolean
  reason: string
  /** reason === 'error' 时的可读错误（来自 Rust Err 或 invoke 异常） */
  error?: string
}

/** 任务 ID 归一化：正整数或纯数字字符串；其余一律 null */
export function normalize_task_id(value: unknown): string | null {
  if (typeof value === 'number') {
    return Number.isSafeInteger(value) && value > 0 ? String(value) : null
  }
  if (typeof value === 'string') {
    const text = value.trim()
    return TASK_ID_RE.test(text) ? text : null
  }
  return null
}

/** 调用 Rust 命令发系统通知；浏览器 / 失败均返回结构化结果，不抛错 */
export async function desktop_notify(
  request: DesktopNotifyRequest
): Promise<DesktopNotifyOutcome> {
  const tauri = desktop_tauri()
  const invoke = tauri?.core?.invoke
  if (typeof invoke !== 'function') {
    return { delivered: false, reason: 'not-desktop' }
  }

  const title = typeof request?.title === 'string' ? request.title.trim() : ''
  const body = typeof request?.body === 'string' ? request.body.trim() : ''
  if (!title) {
    return { delivered: false, reason: 'invalid', error: '通知标题不能为空' }
  }

  const args: Record<string, unknown> = { title, body }
  const task_id = normalize_task_id(request?.task_id)
  if (task_id) args.task_id = task_id

  try {
    const raw = await invoke.call(tauri?.core, 'desktop_notify', args)
    const record = (raw ?? {}) as { delivered?: unknown; reason?: unknown }
    const delivered = record.delivered === true
    return {
      delivered,
      reason:
        typeof record.reason === 'string' && record.reason
          ? record.reason
          : delivered
            ? 'sent'
            : 'unknown'
    }
  } catch (err) {
    return { delivered: false, reason: 'error', error: error_message(err) }
  }
}

/** invoke 异常转可读文本（Tauri 的 Err(String) 直接就是字符串） */
function error_message(err: unknown): string {
  if (typeof err === 'string' && err.trim()) return err
  if (err instanceof Error && err.message) return err.message
  try {
    const text = JSON.stringify(err)
    if (text && text !== '{}') return text
  } catch {
    /* 循环引用等：退回 String() */
  }
  return String(err)
}

/* -------------------------------------------------------------------------- */
/* 深链解析                                                                   */
/* -------------------------------------------------------------------------- */

/** 解析结果：任务 ID + 规范路径（`/tasks/{id}`，与 router/index.ts 的旧链接约定一致） */
export interface TaskDeepLink {
  task_id: string
  path: string
}

function task_link(task_id: string): TaskDeepLink {
  return { task_id, path: `/tasks/${task_id}` }
}

/** 把绝对/站内 URL 转成 URL 对象；不合法的 scheme 一律拒绝 */
function to_url(text: string): URL | null {
  try {
    if (/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) return new URL(text)
    // 裸 hash 路由（`#/tasks/12`）：去掉 `#` 后按站内路径解析
    const path = text.startsWith('#') ? text.slice(1) : text
    if (path.startsWith('/') || path.startsWith('?')) return new URL(path, LINK_BASE)
    if (/^tasks?=/i.test(path)) return new URL(`/?${path}`, LINK_BASE)
  } catch {
    return null
  }
  return null
}

/**
 * 解析任务深链。接受：
 *   - `/tasks/12`、`/task/12/`、`/tasks/12?tab=x`
 *   - `?task=12`、`?task_id=12`、`task=12`（裸 query）
 *   - `verbot://tasks/12`、`verbot://task/12`、`desktop://tasks/12`（自定义协议）
 *   - 完整 URL（`http://localhost:5175/tasks/12`，含 hash 路由 `#/tasks/12`）
 *   - 裸任务 ID（`12`，来自 `?task=12` 的 query 值）
 * 其余（`/tasks/new`、`javascript:`、空串、超长文本、非数字 ID）返回 null。
 */
export function parse_task_deep_link(raw: unknown): TaskDeepLink | null {
  if (typeof raw !== 'string') return null
  const text = raw.trim()
  if (!text || text.length > 2048) return null

  // 裸任务 ID / 裸 query：?task=12 的 query 值本身、命令面板手动输入
  const bare_id = normalize_task_id(text)
  if (bare_id) return task_link(bare_id)
  if (/^task(_id)?=/i.test(text)) {
    const url = to_url(`?${text}`)
    const query_id = url
      ? normalize_task_id(url.searchParams.get('task') ?? url.searchParams.get('task_id'))
      : null
    return query_id ? task_link(query_id) : null
  }

  const url = to_url(text)
  if (!url) return null

  // hash 路由（createWebHashHistory 风格链接）：先按 hash 里的路径再解析一次
  if (url.hash) {
    const from_hash = parse_task_deep_link(url.hash.replace(/^#/, ''))
    if (from_hash) return from_hash
  }

  const query_id = normalize_task_id(
    url.searchParams.get('task') ?? url.searchParams.get('task_id')
  )
  if (query_id) return task_link(query_id)

  // 自定义协议的 URL 形态是 host='tasks' + pathname='/12'，需要拼回路径。
  // 只对 http/https 用 pathname；`verbot://tasks/12` 与 `desktop://tasks/12` 都走拼接，
  // 不把 scheme 写成白名单，避免新增一个协议就静默返回 null。
  let path = url.pathname
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    path = `/${url.hostname}${url.pathname}`
  }

  const match = /^\/tasks?\/([^/]+)\/?$/.exec(path)
  if (!match) return null
  let decoded: string
  try {
    decoded = decodeURIComponent(match[1])
  } catch {
    return null
  }
  const id = normalize_task_id(decoded)
  return id ? task_link(id) : null
}

/** 任务 ID → 规范深链路径；非法 ID 返回 null */
export function task_deep_link(task_id: unknown): string | null {
  const id = normalize_task_id(task_id)
  return id ? task_link(id).path : null
}

/* -------------------------------------------------------------------------- */
/* 资源管理器 / 独立预览窗口（右栏增强）                                      */
/* -------------------------------------------------------------------------- */

/** 打开结果：浏览器/失败均返回结构化结果，不抛错 */
export interface DesktopActionOutcome {
  ok: boolean
  reason: string
  error?: string
}

/** 在系统资源管理器打开绝对目录（仅桌面壳；浏览器返回 not-desktop） */
export async function desktop_open_in_explorer(
  path: string
): Promise<DesktopActionOutcome> {
  const tauri = desktop_tauri()
  const invoke = tauri?.core?.invoke
  if (typeof invoke !== 'function') {
    return { ok: false, reason: 'not-desktop' }
  }
  const trimmed = (path || '').trim()
  if (!trimmed) {
    return { ok: false, reason: 'invalid', error: '路径为空' }
  }
  try {
    await invoke.call(tauri?.core, 'open_in_explorer', { path: trimmed })
    return { ok: true, reason: 'opened' }
  } catch (err) {
    return { ok: false, reason: 'error', error: error_message(err) }
  }
}

/**
 * 打开独立预览窗口。
 *
 * - 桌面壳：Rust 新建可缩放 WebviewWindow（可全屏）；
 * - 浏览器：window.open 新窗口；弹窗被拦截时返回 blocked。
 */
export async function desktop_open_preview_window(
  url: string,
  title = 'Verbot 预览'
): Promise<DesktopActionOutcome> {
  const trimmed = (url || '').trim()
  if (!trimmed) {
    return { ok: false, reason: 'invalid', error: '预览地址为空' }
  }
  const tauri = desktop_tauri()
  const invoke = tauri?.core?.invoke
  if (typeof invoke === 'function') {
    try {
      await invoke.call(tauri?.core, 'open_preview_window', { url: trimmed, title })
      return { ok: true, reason: 'opened' }
    } catch (err) {
      return { ok: false, reason: 'error', error: error_message(err) }
    }
  }
  const opened = window.open(trimmed, '_blank', 'width=1080,height=760')
  if (opened) {
    try {
      opened.opener = null
    } catch {
      /* 跨域窗口允许失败：预览页本身不依赖 opener */
    }
    return { ok: true, reason: 'opened' }
  }
  return {
    ok: false,
    reason: 'blocked',
    error: '浏览器拦截了新窗口，请允许弹窗后重试'
  }
}

/* -------------------------------------------------------------------------- */
/* 通知点击激活                                                               */
/* -------------------------------------------------------------------------- */

/** Rust 事件 payload 归一化结果（task_id 为 null 时只需打开主窗，不深链） */
export interface DesktopActivation {
  task_id: string | null
  deep_link: string | null
}

/** 归一化 `desktop://notify-activated` payload：优先 task_id，其次 deep_link */
export function normalize_desktop_activation(payload: unknown): DesktopActivation {
  const record = (payload ?? {}) as Record<string, unknown>
  const task_id =
    normalize_task_id(record.task_id) ??
    parse_task_deep_link(record.deep_link)?.task_id ??
    null
  return { task_id, deep_link: task_id ? task_link(task_id).path : null }
}

/** 路由目标（与 router/index.ts 的 `task_detail` 命名路由兼容，最终落到工作台 ?task=） */
export interface DesktopRouteTarget {
  name: 'task_detail'
  params: { task_id: string }
}

/** 激活 payload → 路由目标；无任务 ID 返回 null（主窗已被 Rust 打开，不改当前页面） */
export function desktop_activation_target(payload: unknown): DesktopRouteTarget | null {
  const activation = normalize_desktop_activation(payload)
  return activation.task_id
    ? { name: 'task_detail', params: { task_id: activation.task_id } }
    : null
}

/**
 * 订阅系统通知点击事件。浏览器 / 无 event API 时返回空卸载函数，不抛错。
 * handler 只在 payload 含合法 task_id 时触发（无 task_id 的点击由 Rust 只打开主窗）。
 */
export async function on_desktop_activation(
  handler: (activation: DesktopActivation) => void
): Promise<() => void> {
  const listen = desktop_tauri()?.event?.listen
  if (typeof listen !== 'function') return () => {}
  try {
    const unlisten = await listen.call(desktop_tauri()?.event, DESKTOP_NOTIFY_ACTIVATED_EVENT, (event) => {
      const activation = normalize_desktop_activation(event?.payload)
      if (activation.task_id) handler(activation)
    })
    return typeof unlisten === 'function' ? (unlisten as () => void) : () => {}
  } catch (err) {
    console.warn('[desktop] 订阅通知点击事件失败：', err)
    return () => {}
  }
}