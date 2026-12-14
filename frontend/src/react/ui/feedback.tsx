/**
 * React 侧的轻量反馈组件：Toast + 确认框。
 *
 * 迁移期不引 Element Plus（那是 Vue 组件库），也不用 window.confirm（样式与应用割裂）。
 * 用一个模块级事件总线，任何 React 页面只要渲染 <FeedbackHost /> 就能调用：
 *   toast_success('已保存');  const ok = await confirm_action('确定删除？');
 *
 * 边界：这是 UI 反馈，不是业务状态；不进 Pinia，也不跨页面持久化。
 */
import { useEffect, useState } from "react";
import {
  AnimatedToastStack,
  useAnimatedToastStack,
  type ToastInput
} from "@beui/components/motion/animated-toast-stack";
import { cn } from "@beui/lib/utils";
import BeUISurface from "../beui-host/BeUISurface";

export type ToastKind = "success" | "error" | "warning" | "info";

/**
 * 模块级桥：业务代码可以在任意地方调用 toast_*，真正的渲染与计时交给
 * beUI 的 useAnimatedToastStack（堆叠、hover 暂停、滑动关闭、状态图标）。
 */
let show_bridge: ((input: ToastInput) => void) | null = null;
let toast_pending: ToastInput[] = [];

function push(kind: ToastKind, text: string): void {
  // beUI toast 没有 warning 状态；warning 复用 neutral，避免语义被误读成 error
  const input: ToastInput = {
    title: text,
    status: kind === "warning" ? "neutral" : kind
  };
  if (show_bridge) show_bridge(input);
  else toast_pending = [...toast_pending, input];
}

export const toast_success = (text: string): void => push("success", text);
export const toast_error = (text: string): void => push("error", text);
export const toast_warning = (text: string): void => push("warning", text);
export const toast_info = (text: string): void => push("info", text);

/** 每个 React 页面挂一个（页面各自是独立 root，无法共享 DOM 容器）。 */
export function ToastHost() {
  const { toasts, showToast, dismissToast, pause, resume } = useAnimatedToastStack({
    defaultDuration: 3200,
    limit: 4
  });

  useEffect(() => {
    show_bridge = showToast;
    if (toast_pending.length) {
      const queued = toast_pending;
      toast_pending = [];
      queued.forEach((input) => showToast(input));
    }
    return () => {
      show_bridge = null;
    };
  }, [showToast]);

  return (
    <BeUISurface className="h-auto w-auto">
      <AnimatedToastStack
        toasts={toasts}
        onDismiss={dismissToast}
        position="bottom-center"
        fixed
        portal={false}
        onPause={pause}
        onResume={resume}
        labels={{ dismiss: "关闭通知", region: "通知", more: "{count} 条更多" }}
      />
    </BeUISurface>
  );
}

/* ------------------------------- 确认框 ------------------------------- */

interface ConfirmRequest {
  title: string;
  text: string;
  danger?: boolean;
  resolve: (ok: boolean) => void;
}

let pending: ConfirmRequest | null = null;
const confirm_listeners = new Set<(req: ConfirmRequest | null) => void>();

function emit_confirm(): void {
  confirm_listeners.forEach((fn) => fn(pending));
}

export function confirm_action(
  text: string,
  options: { title?: string; danger?: boolean } = {},
): Promise<boolean> {
  return new Promise<boolean>((resolve) => {
    pending = {
      title: options.title ?? "确认操作",
      text,
      danger: options.danger,
      resolve,
    };
    emit_confirm();
  });
}

export function ConfirmHost() {
  const [req, set_req] = useState<ConfirmRequest | null>(pending);

  useEffect(() => {
    confirm_listeners.add(set_req);
    return () => {
      confirm_listeners.delete(set_req);
    };
  }, []);

  if (!req) return null;

  const close = (ok: boolean): void => {
    req.resolve(ok);
    pending = null;
    emit_confirm();
  };

  return (
    <div className="fixed inset-0 z-[70] flex items-center justify-center">
      <div className="absolute inset-0 bg-black/45" onClick={() => close(false)} aria-hidden="true" />
      <div className="relative w-[380px] rounded-vb-xl border border-vb-border bg-vb-surface p-5 shadow-2xl">
        <h3 className="text-[14px] font-semibold text-vb-text">{req.title}</h3>
        <p className="mt-2 text-[13px] leading-relaxed text-vb-text-2">{req.text}</p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => close(false)}
            className="h-8 rounded-vb-md border border-vb-border px-3 text-[12.5px] text-vb-text-2 hover:bg-vb-surface-hover"
          >
            取消
          </button>
          <button
            type="button"
            onClick={() => close(true)}
            className={cn(
              "h-8 rounded-vb-md px-3 text-[12.5px] font-medium",
              req.danger
                ? "bg-vb-error text-white hover:opacity-90"
                : "bg-vb-accent text-[var(--accent-contrast,#0d0d0d)] hover:opacity-90",
            )}
          >
            确定
          </button>
        </div>
      </div>
    </div>
  );
}

/** 一个页面同时需要 toast 与 confirm 时挂这个。 */
export function FeedbackHost() {
  return (
    <>
      <ToastHost />
      <ConfirmHost />
    </>
  );
}
