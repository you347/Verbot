/**
 * 登录 / 注册字段适配器：beUI Input。
 *
 * 作用：把「错误抖动 + 红色描边 + 成功勾线 + 右侧动作」这三态做进输入框，
 * 替换登录页原来只有悬浮标签的裸 input。校验规则仍留在 Login.vue，
 * 这里只接收 error / success 两个布尔或文案。
 */
import type { ReactNode } from "react";
import { AnimatedNumber } from "@beui/components/motion/animated-number";
import { Input } from "@beui/components/motion/input";
import BeUISurface from "../BeUISurface";

export type AuthFieldIcon = "user" | "lock" | "phone" | "mail" | "shield";

const ICON_STROKE = {
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.8,
  strokeLinecap: "round",
  strokeLinejoin: "round"
} as const;

const FIELD_ICONS: Record<AuthFieldIcon, ReactNode> = {
  user: (
    <svg viewBox="0 0 24 24" aria-hidden {...ICON_STROKE}>
      <circle cx="12" cy="8" r="3.6" />
      <path d="M4.5 20c.9-3.6 3.8-5.6 7.5-5.6s6.6 2 7.5 5.6" />
    </svg>
  ),
  lock: (
    <svg viewBox="0 0 24 24" aria-hidden {...ICON_STROKE}>
      <rect x="4.5" y="10" width="15" height="10.5" rx="2.6" />
      <path d="M8 10V7.6a4 4 0 0 1 8 0V10" />
    </svg>
  ),
  phone: (
    <svg viewBox="0 0 24 24" aria-hidden {...ICON_STROKE}>
      <rect x="6.5" y="2.8" width="11" height="18.4" rx="2.8" />
      <path d="M10.6 18.2h2.8" />
    </svg>
  ),
  mail: (
    <svg viewBox="0 0 24 24" aria-hidden {...ICON_STROKE}>
      <rect x="3.2" y="5.2" width="17.6" height="13.6" rx="2.8" />
      <path d="m4.4 7 7.6 5.6L19.6 7" />
    </svg>
  ),
  shield: (
    <svg viewBox="0 0 24 24" aria-hidden {...ICON_STROKE}>
      <path d="M12 3.2 19 6v5.4c0 4.2-2.8 7.4-7 9.4-4.2-2-7-5.2-7-9.4V6l7-2.8Z" />
      <path d="m9 12.2 2.2 2.2L15.4 10" />
    </svg>
  )
};

const EYE_ICON = (
  <svg viewBox="0 0 24 24" aria-hidden {...ICON_STROKE}>
    <path d="M2.4 12S6 5.8 12 5.8 21.6 12 21.6 12 18 18.2 12 18.2 2.4 12 2.4 12Z" />
    <circle cx="12" cy="12" r="2.8" />
  </svg>
);

const EYE_OFF_ICON = (
  <svg viewBox="0 0 24 24" aria-hidden {...ICON_STROKE}>
    <path d="M4 4.4 20 20" />
    <path d="M9.6 5.9A10.6 10.6 0 0 1 12 5.8c6 0 9.6 6.2 9.6 6.2a17 17 0 0 1-2.6 3.4M6.3 7.6A16.6 16.6 0 0 0 2.4 12S6 18.2 12 18.2c1.2 0 2.3-.2 3.3-.7" />
  </svg>
);

export interface AuthFieldProps {
  /** input 的 id，Label 的 for 靠它关联。 */
  id: string;
  label: string;
  value: string;
  /** 原生输入类型，默认 text。 */
  type?: "text" | "password" | "tel" | "email";
  icon?: AuthFieldIcon;
  autocomplete?: string;
  maxlength?: number;
  inputmode?: "text" | "numeric" | "tel" | "email";
  placeholder?: string;
  /** 字符串时在框下显示提示并抖动，布尔 true 只抖动不显示文案。 */
  error?: string;
  /** 校验通过时画一个勾。 */
  success?: boolean;
  /** 右侧动作：密码可见性切换 / 发送验证码。 */
  right?: "none" | "password" | "send";
  revealed?: boolean;
  send_label?: string;
  /** 大于 0 时验证码按钮显示倒计时（由 beUI AnimatedNumber 滚动）。 */
  send_seconds?: number;
  send_disabled?: boolean;
  on_change?: (value: string) => void;
  on_right_click?: () => void;
}

export default function AuthField({
  id,
  label,
  value,
  type = "text",
  icon,
  autocomplete,
  maxlength,
  inputmode,
  placeholder,
  error,
  success = false,
  right = "none",
  revealed = false,
  send_label = "发送验证码",
  send_seconds = 0,
  send_disabled = false,
  on_change,
  on_right_click
}: AuthFieldProps) {
  const counting = right === "send" && send_seconds > 0;

  const right_node =
    right === "password" ? (
      <button
        type="button"
        aria-label={revealed ? "隐藏密码" : "显示密码"}
        aria-pressed={revealed}
        onClick={on_right_click}
        className="grid place-items-center text-vb-text-3 transition-colors hover:text-vb-text"
      >
        {revealed ? EYE_OFF_ICON : EYE_ICON}
      </button>
    ) : right === "send" ? (
      <button
        type="button"
        disabled={send_disabled || counting}
        onClick={on_right_click}
        className="mr-1 inline-flex w-auto! items-center justify-center gap-0.5 rounded-full px-3 text-xs font-medium text-vb-text-2 transition-colors hover:bg-vb-surface-2 hover:text-vb-text disabled:cursor-not-allowed disabled:text-vb-text-3 disabled:hover:bg-transparent"
      >
        {counting ? (
          <>
            <AnimatedNumber value={send_seconds} duration={0.35} startOnView={false} />
            s
          </>
        ) : (
          send_label
        )}
      </button>
    ) : null;

  return (
    <BeUISurface className="h-auto w-full">
      <div data-auth-field={id}>
        <Input
          id={id}
          label={label}
          value={value}
          type={type}
          placeholder={placeholder}
          autoComplete={autocomplete}
          maxLength={maxlength}
          inputMode={inputmode}
          onChange={(next) => on_change?.(next)}
          error={error}
          success={success}
          reserveErrorLine
          leftIcon={icon ? FIELD_ICONS[icon] : undefined}
          rightIcon={right_node}
          classNames={{
            label: "text-xs text-vb-text-2",
            field: "border-vb-border-strong bg-vb-surface",
            // 发送验证码按钮比默认图标宽，给 input 留出文字空间。
            input: right === "send" ? "pr-28" : undefined
          }}
        />
      </div>
    </BeUISurface>
  );
}
