import { ThinkingOrb, type OrbSize, type OrbState } from 'thinking-orbs'

/**
 * OrbThinking 的 React 岛内容。
 *
 * 只做一层轻包装：把 Vue 侧解析好的 state/size/theme 原样交给 thinking-orbs。
 * 视觉与 chatgpt_ui 中的 OrbThinking 完全一致。
 */
export interface OrbThinkingIslandProps {
  state?: OrbState
  size?: OrbSize
  speed?: number
  paused?: boolean
  theme?: 'dark' | 'light'
  label?: string
}

export default function OrbThinkingIsland({
  state = 'working',
  size = 20,
  speed = 1,
  paused = false,
  theme = 'dark',
  label
}: OrbThinkingIslandProps) {
  return (
    <span
      data-orb-thinking
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        lineHeight: 0,
        flex: 'none'
      }}
    >
      <ThinkingOrb
        state={state}
        size={size}
        speed={speed}
        paused={paused}
        theme={theme}
        aria-label={label ?? `AI ${state}`}
      />
    </span>
  )
}
