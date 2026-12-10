import { BorderBeam } from "border-beam";

/**
 * BeamCard · 流光卡片（border-beam）
 *
 * 在子元素外圈跑一条辉光：md 绕整圈、line 只走底边、pulse-* 做呼吸。
 * theme 需要显式传入 "dark" | "light"，因为宿主切换的是 .dark class，
 * 而库的 "auto" 只跟随系统 prefers-color-scheme。
 */
export default function BeamCard({
  children,
  size = "md",
  colorVariant = "colorful",
  strength = 0.7,
  active = true,
  theme = "auto",
  className = "",
  ...rest
}) {
  return (
    <BorderBeam
      size={size}
      colorVariant={colorVariant}
      strength={strength}
      active={active}
      theme={theme}
      className={className}
      {...rest}
    >
      {children}
    </BorderBeam>
  );
}
