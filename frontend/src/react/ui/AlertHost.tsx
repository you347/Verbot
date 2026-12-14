/**
 * 全局产品提示宿主：把 `@/ui/message` 的队列渲染成右上角 beUI Alert。
 *
 * 由 `react/ui/mountAlertHost.ts` 挂到 body，因此登录页、工作台、任意路由都能看到；
 * 主题由 BeUISurface 提供（.vb-beui + .dark），不会污染 Verbot 根令牌。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  AlertAction,
  AlertClose,
  AlertContent,
  AlertDescription,
  AlertIcon,
  AlertTitle,
  type AlertVariant
} from "@beui/components/motion/alert";
import BeUISurface from "../beui-host/BeUISurface";
import {
  dismiss_alert,
  subscribe_alerts,
  type AppAlert,
  type AppAlertKind
} from "@/ui/message";

const VARIANT: Record<AppAlertKind, AlertVariant> = {
  success: "success",
  error: "destructive",
  warning: "warning",
  info: "info"
};

function AlertItem({
  item,
  onDismiss
}: {
  item: AppAlert;
  onDismiss: (id: string) => void;
}) {
  const [open, setOpen] = useState(true);
  const timer = useRef<number | null>(null);
  const remove_timer = useRef<number | null>(null);

  const clear_timer = useCallback((): void => {
    if (timer.current != null) {
      window.clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  /** Alert 的退场动画约 120ms；动画结束后再从队列移除，避免留下空壳节点 */
  const schedule_remove = useCallback((): void => {
    if (remove_timer.current != null) return;
    remove_timer.current = window.setTimeout(() => {
      remove_timer.current = null;
      onDismiss(item.id);
    }, 180);
  }, [item.id, onDismiss]);

  const close = useCallback((): void => {
    clear_timer();
    setOpen(false);
    schedule_remove();
  }, [clear_timer, schedule_remove]);

  const schedule = useCallback((): void => {
    clear_timer();
    if (item.duration > 0 && open) {
      timer.current = window.setTimeout(close, item.duration);
    }
  }, [clear_timer, close, item.duration, open]);

  useEffect(() => {
    schedule();
    return clear_timer;
  }, [schedule, clear_timer]);

  useEffect(() => {
    return () => {
      if (remove_timer.current != null) {
        window.clearTimeout(remove_timer.current);
        remove_timer.current = null;
      }
    };
  }, []);

  return (
    <div
      data-alert-id={item.id}
      className="pointer-events-auto"
      onMouseEnter={clear_timer}
      onMouseLeave={schedule}
    >
      <Alert
        variant={VARIANT[item.kind]}
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) schedule_remove();
        }}
        labels={{ dismiss: "关闭提示" }}
        className="shadow-2xl"
      >
        <AlertIcon />
        <AlertContent>
          <AlertTitle>{item.title}</AlertTitle>
          {item.description ? <AlertDescription>{item.description}</AlertDescription> : null}
          {item.action ? (
            <AlertAction>
              <button
                type="button"
                onClick={() => {
                  item.action?.run();
                  close();
                }}
                className="rounded-full border border-current/30 px-3 py-1 text-xs font-medium transition-opacity hover:opacity-80"
              >
                {item.action.label}
              </button>
            </AlertAction>
          ) : null}
        </AlertContent>
        <AlertClose onClick={close} />
      </Alert>
    </div>
  );
}

export default function AlertHost() {
  const [items, setItems] = useState<AppAlert[]>([]);

  useEffect(() => subscribe_alerts(setItems), []);

  return (
    <BeUISurface
      className="pointer-events-none fixed right-4 top-4 flex h-auto flex-col gap-2"
      style={{ width: "min(380px, calc(100vw - 2rem))", zIndex: 3000 }}
    >
      <div role="region" aria-label="产品提示" className="flex flex-col gap-2">
        {items.map((item) => (
          <AlertItem key={item.id} item={item} onDismiss={dismiss_alert} />
        ))}
      </div>
    </BeUISurface>
  );
}
