import { BotAvatar, type BotAvatarState, type BotAvatarType } from 'bot-avatars'

/**
 * AgentAvatar 的 React 岛内容（bot-avatars 1:1）。
 *
 * 体型/颜色由 Agent 配置或稳定派生值传入；状态只映射
 * default / working / sleeping 三态，不在本组件里猜业务状态。
 */
export interface AgentAvatarIslandProps {
  type?: BotAvatarType
  state?: BotAvatarState
  size?: number
  color?: string
  theme?: 'dark' | 'light'
  interactive?: boolean
  paused?: boolean
  seed?: number
  face?: 'eyes' | 'mouth'
}

export default function AgentAvatarIsland({
  type = 'clover',
  state = 'default',
  size = 64,
  color,
  theme = 'dark',
  interactive = false,
  paused = false,
  seed,
  face = 'eyes'
}: AgentAvatarIslandProps) {
  return (
    <span
      data-agent-avatar
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        flex: 'none',
        lineHeight: 0
      }}
    >
      <BotAvatar
        type={type}
        state={state}
        size={size}
        color={color || undefined}
        theme={theme}
        interactive={interactive}
        paused={paused}
        seed={seed}
        face={face}
      />
    </span>
  )
}
