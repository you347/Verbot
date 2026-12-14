/**
 * 「发送即跳过提问」确认框：beUI Checkbox + 原生对话框外壳。
 *
 * 用户没勾过「不再提醒」时，在输入框直接发送会先弹这一层：
 * 说明消息会先排队、Agent 按默认假设继续；勾选后写入本地偏好，下次直接跳过。
 */
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Checkbox } from "@beui/components/motion/checkbox";
import { get_beui_portal_root } from "@beui/lib/portal-root";

export interface ClarifySkipConfirmProps {
  open: boolean;
  on_cancel: () => void;
  on_confirm: (remember: boolean) => void;
}

export default function ClarifySkipConfirm({ open, on_cancel, on_confirm }: ClarifySkipConfirmProps) {
  const [remember, set_remember] = useState(false);

  useEffect(() => {
    if (open) set_remember(false);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const on_key = (event: KeyboardEvent): void => {
      if (event.key === "Escape") on_cancel();
    };
    window.addEventListener("keydown", on_key);
    return () => window.removeEventListener("keydown", on_key);
  }, [open, on_cancel]);

  if (!open) return null;

  return createPortal(
    <div
      className="vb-beui fixed inset-0 z-[80] grid place-items-center bg-black/45 p-4"
      role="dialog"
      aria-modal="true"
      aria-label="跳过提问确认"
      data-clarify-skip-confirm
    >
      <div className="w-full max-w-[420px] rounded-2xl border border-border bg-card p-5 text-card-foreground shadow-xl">
        <p className="m-0 text-sm font-semibold">发送将跳过这次提问</p>
        <p className="mt-1.5 mb-0 text-xs leading-relaxed text-muted-foreground">
          Agent 会按默认假设继续执行。这条消息会先进入队列，等本轮结束后再发送。
        </p>

        <div className="mt-4">
          <Checkbox
            checked={remember}
            onCheckedChange={set_remember}
            label="下次不再提醒"
            description="之后直接跳过提问并把消息加入队列"
          />
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={on_cancel}
            className="inline-flex h-9 items-center rounded-full border border-border px-4 text-xs font-medium text-foreground transition-colors hover:bg-muted/60"
          >
            取消
          </button>
          <button
            type="button"
            onClick={() => on_confirm(remember)}
            className="inline-flex h-9 items-center rounded-full bg-primary px-4 text-xs font-medium text-primary-foreground transition-opacity hover:opacity-90"
          >
            跳过并发送
          </button>
        </div>
      </div>
    </div>,
    get_beui_portal_root()
  );
}
