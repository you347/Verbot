/**
 * 消息元信息适配器：beUI ActionSwap。
 *
 * 一条消息底部同时做两件事：
 *   1. 角色标识（你 / Agent）用 ActionSwapText 呈现，切换角色时逐字对滚；
 *   2. 复制按钮用 ActionSwapButton 在「复制 ↔ 已复制」之间做图标 + 文案互换，
 *      不用 toast 打断阅读。
 */
import { ActionSwapButton, ActionSwapText, type ActionSwapItem } from "@beui/components/motion/action-swap";
import { cn } from "@beui/lib/utils";
import BeUISurface from "../BeUISurface";

export type MessageRole = "user" | "agent";

export interface MessageMetaProps {
  role: MessageRole;
  /** 已格式化的时间（HH:mm）；空串时不显示。 */
  time?: string;
  copied?: boolean;
  align?: "left" | "right";
  on_copy?: () => void;
}

/* 显式给宽高：无 width/height 的内联 SVG 会按 300×150 布局，
   在 16×16 的图标盒里被 overflow-hidden 裁掉，只剩一个空按钮。 */
const COPY_ICON = (
  <svg
    width={16}
    height={16}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={1.7}
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <rect x="9" y="9" width="11" height="11" rx="2" />
    <path d="M5 15V5a2 2 0 0 1 2-2h10" />
  </svg>
);

const CHECK_ICON = (
  <svg
    width={16}
    height={16}
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    strokeWidth={2.2}
    strokeLinecap="round"
    strokeLinejoin="round"
  >
    <path d="m5 12.5 4.5 4.5L19 7.5" />
  </svg>
);

const COPY_ITEMS: ActionSwapItem[] = [
  { id: "copy", label: "复制", ariaLabel: "复制这条消息", icon: COPY_ICON },
  { id: "copied", label: "已复制", ariaLabel: "已复制到剪贴板", icon: CHECK_ICON }
];

export default function MessageMeta({
  role,
  time = "",
  copied = false,
  align = "left",
  on_copy
}: MessageMetaProps) {
  return (
    <BeUISurface className="h-auto w-auto">
      <div
        data-message-meta={role}
        className={cn(
          "flex items-center gap-2 text-[11px] leading-none",
          align === "right" ? "flex-row-reverse" : "flex-row"
        )}
      >
        <span
          className={cn(
            "inline-flex items-center gap-1.5 rounded-full border px-2 py-[3px] font-medium",
            role === "user"
              ? "border-[color-mix(in_srgb,var(--st-done)_28%,transparent)] text-[var(--st-done)]"
              : "border-[color-mix(in_srgb,var(--st-running)_28%,transparent)] text-[var(--st-running)]"
          )}
        >
          <span
            aria-hidden
            className={cn(
              "size-1.5 rounded-full",
              role === "user" ? "bg-[var(--st-done)]" : "bg-[var(--st-running)]"
            )}
          />
          <ActionSwapText value={role} animation="cascade">
            {role === "user" ? "你" : "Agent"}
          </ActionSwapText>
        </span>

        {time ? <span className="tabular-nums text-vb-text-3">{time}</span> : null}

        <ActionSwapButton
          items={COPY_ITEMS}
          value={copied ? "copied" : "copy"}
          onValueChange={() => on_copy?.()}
          variant="ghost"
          size="icon"
          iconOnly
          aria-label={copied ? "已复制" : "复制"}
          className={cn(
            "size-8 shrink-0 rounded-full border border-vb-border bg-vb-surface-2/60 text-vb-text-2 transition-colors hover:border-vb-border-strong hover:text-vb-text",
            copied && "text-[var(--st-done)]"
          )}
        />
      </div>
    </BeUISurface>
  );
}
