import { ThinkingOrb } from "thinking-orbs";

/**
 * OrbThinking · 思考球（thinking-orbs）
 *
 * 九种手调状态的 AI 等待指示器，替代传统三点 spinner。
 * size 只有 64（聊天头像位）、32（紧凑头像位）、20（正文内联位）三档。
 * theme="auto" 会向上查找 .dark / data-theme，跟随本项目的主题开关。
 */
export default function OrbThinking({
  state = "working",
  size = 64,
  speed = 1,
  paused = false,
  theme = "auto",
  color,
  label,
  className = "",
  ...rest
}) {
  return (
    <span className={`inline-flex shrink-0 items-center justify-center ${className}`} data-orb-thinking>
      <ThinkingOrb
        state={state}
        size={size}
        speed={speed}
        paused={paused}
        theme={theme}
        color={color}
        aria-label={label ?? `AI ${state}`}
        {...rest}
      />
    </span>
  );
}
