import { VoiceBeam } from 'voice-glow'

/**
 * VoiceComposer 的 React 岛内容（voice-glow 1:1）。
 *
 * 只画声音反应光带：透明占位 child 撑满父级，Vue 侧的真实听写电平
 * 通过稳定 getter 传入，VoiceBeam 每帧采样，不触发 React 重渲染。
 */
export interface VoiceComposerIslandProps {
  active: boolean
  level: () => number
  theme: 'dark' | 'light'
  borderRadius?: number
}

export default function VoiceComposerIsland({
  active,
  level,
  theme,
  borderRadius = 27
}: VoiceComposerIslandProps) {
  return (
    <VoiceBeam
      type="default"
      active={active}
      level={level}
      theme={theme}
      borderRadius={borderRadius}
      strength={1}
      colorVariant="colorful"
      style={{ width: '100%', height: '100%' }}
    >
      <div style={{ width: '100%', height: '100%' }} />
    </VoiceBeam>
  )
}
