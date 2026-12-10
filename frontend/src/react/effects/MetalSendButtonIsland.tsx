import { MetalFx } from 'metal-fx'

import './effects-island.css'

export type SendMode = 'send' | 'stop' | 'voice' | 'pending' | 'blocked'

export interface MetalSendButtonIslandProps {
  theme: 'dark' | 'light'
  mode: SendMode
  disabled: boolean
  label: string
  onActivate: () => void
}

function Icon({ mode }: { mode: SendMode }) {
  if (mode === 'stop') {
    return (
      <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
        <rect x="1.5" y="1.5" width="9" height="9" rx="1.5" fill="currentColor" />
      </svg>
    )
  }
  if (mode === 'pending') {
    return <span className="vb-send__spinner" aria-hidden="true" />
  }
  if (mode === 'voice') {
    return (
      <svg
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        <path d="M5 10v4M9 7v10M13 5v14M17 8v8M21 10v4" />
      </svg>
    )
  }
  return (
    <svg
      width="17"
      height="17"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.1"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 19V5M5.5 11.5 12 5l6.5 6.5" />
    </svg>
  )
}

/**
 * MetalButton · 金属发送键（metal-fx 1:1）。
 *
 * 用真实 <button> 承载发送/停止/语音/等待四态；点击只回调 Vue 的
 * primary_action，业务语义仍由 ComposerBar 持有。WebGL2 不可用时
 * MetalFx 自动降级为普通按钮。
 */
export default function MetalSendButtonIsland({
  theme,
  mode,
  disabled,
  label,
  onActivate
}: MetalSendButtonIslandProps) {
  return (
    <MetalFx
      variant="circle"
      preset="silver"
      theme={theme}
      strength={0.9}
      innerShadow
      normalizeHostStyles={false}
      className="vb-metal-send"
    >
      <button
        type="button"
        className={`vb-send vb-send--${mode}`}
        disabled={disabled}
        aria-label={label}
        title={label}
        onMouseDown={(event) => event.preventDefault()}
        onClick={onActivate}
      >
        <Icon mode={mode} />
      </button>
    </MetalFx>
  )
}
