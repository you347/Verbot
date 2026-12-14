/**
 * 登录 / 注册提交按钮适配器：beUI StatefulButton + Magnetic。
 *
 * idle → loading → success / error 由 Vue 的提交状态驱动，文案在按钮内做
 * 模糊互换、宽度自动过渡；外层 Magnetic 让主 CTA 轻微跟随鼠标。
 */
import { StatefulButton } from "@beui/components/motion/button";
import { Magnetic } from "@beui/components/motion/magnetic";
import BeUISurface from "../BeUISurface";

export type AuthSubmitState = "idle" | "loading" | "success" | "error";

export interface AuthSubmitProps {
  label: string;
  state?: AuthSubmitState;
  loading_text?: string;
  success_text?: string;
  error_text?: string;
  disabled?: boolean;
  /** 表单内默认 submit，回车与点击都走 form 的 submit 事件。 */
  type?: "submit" | "button";
}

export default function AuthSubmit({
  label,
  state = "idle",
  loading_text = "处理中…",
  success_text = "完成",
  error_text = "请重试",
  disabled = false,
  type = "submit"
}: AuthSubmitProps) {
  return (
    <BeUISurface className="h-auto w-full">
      <Magnetic strength={0.14} className="block w-full">
        <StatefulButton
          type={type}
          state={state}
          disabled={disabled}
          loadingText={loading_text}
          successText={success_text}
          errorText={error_text}
          // 关键 CTA 用内联色，绕开全局 button 重置与工具类的层叠差异：
          // 深色主题＝浅底深字，浅色主题＝深底浅字，两种主题都保证对比。
          style={{ backgroundColor: "var(--text)", color: "var(--bg)" }}
          className="h-11 w-full hover:opacity-90"
        >
          {label}
        </StatefulButton>
      </Magnetic>
    </BeUISurface>
  );
}
