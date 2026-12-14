/**
 * 登录 / 注册页标题适配器：beUI TextCascade。
 *
 * 切换「登录 / 注册 / 找回密码 / 网页授权」时，旧标题逐字下落、新标题逐字落位。
 * 读屏由 h1 的 aria-label 兜底，动画本身是装饰。
 */
import { TextCascade } from "@beui/components/motion/text-cascade";
import BeUISurface from "../BeUISurface";

export interface AuthTitleProps {
  text: string;
}

export default function AuthTitle({ text }: AuthTitleProps) {
  return (
    <BeUISurface className="h-auto w-full">
      <TextCascade text={text} className="text-[var(--fs-2xl)] font-semibold leading-[var(--lh-tight)] text-vb-text" />
    </BeUISurface>
  );
}
