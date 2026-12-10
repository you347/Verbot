import { MetalFx } from "metal-fx";

/**
 * MetalButton · 金属按钮（metal-fx）
 *
 * 给单个按钮/图标套一圈实时液态金属与游走光晕（WebGL2，失败时自动降级为原按钮）。
 * variant="button" 是胶囊，variant="circle" 是圆形；preset 决定金属色。
 * theme 需要显式传 "dark" | "light"，库的 auto 只跟随系统主题。
 */
export default function MetalButton({
  children,
  variant = "button",
  preset = "chromatic",
  theme = "auto",
  strength = 1,
  normalizeHostStyles = false,
  className = "",
  ...rest
}) {
  return (
    <MetalFx
      variant={variant}
      preset={preset}
      theme={theme}
      strength={strength}
      normalizeHostStyles={normalizeHostStyles}
      className={className}
      {...rest}
    >
      {children}
    </MetalFx>
  );
}
