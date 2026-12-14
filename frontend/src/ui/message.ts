/**
 * 全局产品提示桥（Vue / React 共用）。
 *
 * 设计：
 *   - 模块级队列 + 订阅，不依赖 Pinia 或 Vue 生命周期，登录页、错误边界、React 区域都能调用；
 *   - 真正的 UI 由 `react/ui/AlertHost.tsx` 用 beUI Alert 渲染（右上角）；
 *   - `ElMessage` 是本模块导出的兼容壳，unplugin-auto-import 把全项目的 ElMessage
 *     指到这里，业务调用点不需要逐个改签名。
 *
 * 边界：只承载“产品提示”，不是业务状态；不持久化、不参与路由。
 */

export type AppAlertKind = "success" | "error" | "warning" | "info";

export interface AppAlertAction {
  label: string;
  run: () => void;
}

export interface AppAlert {
  id: string;
  kind: AppAlertKind;
  title: string;
  description?: string;
  /** 0 = 不自动关闭 */
  duration: number;
  action?: AppAlertAction;
  on_close?: () => void;
}

export interface AlertInput {
  kind?: AppAlertKind;
  title: string;
  description?: string;
  duration?: number;
  action?: AppAlertAction;
  on_close?: () => void;
}

const MAX_ALERTS = 4;

let alerts: AppAlert[] = [];
let seq = 0;
const listeners = new Set<(items: AppAlert[]) => void>();

function emit(): void {
  const snapshot = [...alerts];
  listeners.forEach((listener) => listener(snapshot));
}

function default_duration(kind: AppAlertKind): number {
  if (kind === "error") return 6000;
  if (kind === "warning") return 5000;
  return 3500;
}

/** 订阅当前提示列表；返回取消订阅函数（React 的 useEffect 直接 return 它） */
export function subscribe_alerts(listener: (items: AppAlert[]) => void): () => void {
  listeners.add(listener);
  listener([...alerts]);
  return () => {
    listeners.delete(listener);
  };
}

export function dismiss_alert(id: string): void {
  const target = alerts.find((item) => item.id === id);
  if (!target) return;
  alerts = alerts.filter((item) => item.id !== id);
  target.on_close?.();
  emit();
}

export function clear_alerts(): void {
  const closing = alerts;
  alerts = [];
  closing.forEach((item) => item.on_close?.());
  emit();
}

/** 推入一条提示；同标题的可见提示去重，超过上限时丢弃最旧的一条 */
export function push_alert(input: AlertInput): string | null {
  const title = String(input.title ?? "").trim();
  if (!title) return null;
  const kind = input.kind ?? "info";
  if (alerts.some((item) => item.title === title && item.kind === kind)) return null;

  seq += 1;
  const item: AppAlert = {
    id: `alert-${Date.now()}-${seq}`,
    kind,
    title,
    description: input.description,
    duration: input.duration ?? default_duration(kind),
    action: input.action,
    on_close: input.on_close
  };
  alerts = [...alerts, item].slice(-MAX_ALERTS);
  emit();
  return item.id;
}

export const alert_success = (title: string, description?: string): string | null =>
  push_alert({ kind: "success", title, description });

export const alert_error = (title: string, description?: string): string | null =>
  push_alert({ kind: "error", title, description });

export const alert_warning = (title: string, description?: string): string | null =>
  push_alert({ kind: "warning", title, description });

export const alert_info = (title: string, description?: string): string | null =>
  push_alert({ kind: "info", title, description });

/** 401 / Token 失效：常驻提示 + 重新登录动作（由 main.ts 的未授权回调触发） */
export function alert_session_expired(): void {
  push_alert({
    kind: "error",
    title: "登录已过期",
    description: "请重新登录后继续操作。",
    duration: 0,
    action: {
      label: "重新登录",
      run: () => {
        const redirect = `${window.location.pathname}${window.location.search}`
        window.location.assign(`/login?redirect=${encodeURIComponent(redirect)}`)
      }
    }
  });
}

/* ------------------------------- ElMessage 兼容壳 ------------------------------- */

type MessageType = "success" | "warning" | "info" | "error";

export interface ElMessageOptions {
  message?: string;
  type?: MessageType;
  duration?: number;
  showClose?: boolean;
  dangerouslyUseHTMLString?: boolean;
  grouping?: boolean;
  offset?: number;
  onClose?: () => void;
  [key: string]: unknown;
}

type MessageInput = string | ElMessageOptions;

export interface ElMessageApi {
  (input: MessageInput): void;
  success(input: MessageInput, options?: ElMessageOptions): void;
  warning(input: MessageInput, options?: ElMessageOptions): void;
  info(input: MessageInput, options?: ElMessageOptions): void;
  error(input: MessageInput, options?: ElMessageOptions): void;
  closeAll(): void;
}

function normalize(input: MessageInput, forced?: MessageType): ElMessageOptions {
  if (typeof input === "string") return { message: input, type: forced };
  return { ...input, type: forced ?? input.type };
}

function show_message(input: MessageInput, forced?: MessageType): void {
  const options = normalize(input, forced);
  const title = String(options.message ?? "").trim();
  if (!title) return;
  const kind: AppAlertKind =
    options.type === "error"
      ? "error"
      : options.type === "warning"
        ? "warning"
        : options.type === "success"
          ? "success"
          : "info";
  push_alert({
    kind,
    title,
    duration: options.duration,
    on_close: options.onClose
  });
}

export const ElMessage: ElMessageApi = Object.assign(
  (input: MessageInput) => show_message(input),
  {
    success: (input: MessageInput, options?: ElMessageOptions) =>
      show_message({ ...normalize(input), ...options }, "success"),
    warning: (input: MessageInput, options?: ElMessageOptions) =>
      show_message({ ...normalize(input), ...options }, "warning"),
    info: (input: MessageInput, options?: ElMessageOptions) =>
      show_message({ ...normalize(input), ...options }, "info"),
    error: (input: MessageInput, options?: ElMessageOptions) =>
      show_message({ ...normalize(input), ...options }, "error"),
    closeAll: () => clear_alerts()
  }
) as ElMessageApi;
