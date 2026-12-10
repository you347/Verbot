import { BotAvatar } from "bot-avatars";

/**
 * AgentAvatar · 智能体头像（bot-avatars）
 *
 * 2D canvas 画的立体小机器人：会转头、眨眼、偶尔跳一下。
 * state：default（待命）/ working（忙碌）/ sleeping（休眠）。
 * 放在按钮里时建议 interactive={false}，避免画布抢走指针交互。
 */
export default function AgentAvatar({
  type = "clover",
  state = "default",
  size = 64,
  face = "eyes",
  interactive = false,
  theme = "auto",
  className = "",
  ...rest
}) {
  return (
    <span className={`inline-flex shrink-0 items-center justify-center ${className}`} data-agent-avatar>
      <BotAvatar
        type={type}
        state={state}
        size={size}
        face={face}
        interactive={interactive}
        theme={theme}
        {...rest}
      />
    </span>
  );
}
