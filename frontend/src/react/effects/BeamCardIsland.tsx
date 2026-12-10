import { BorderBeam, type BorderBeamColorVariant, type BorderBeamSize } from 'border-beam'

export interface BeamCardIslandProps {
  theme: 'dark' | 'light'
  active?: boolean
  size?: BorderBeamSize
  colorVariant?: BorderBeamColorVariant
  title: string
  description: string
  actionLabel?: string
  onAction?: () => void
}

/**
 * BeamCard · 流光卡片（border-beam 1:1）。
 *
 * 只用于 Help 页的宣传卡；运行中任务卡继续用原生 BorderBeam.vue，
 * 避免每张 Vue 卡一个 React root。
 */
export default function BeamCardIsland({
  theme,
  active = true,
  size = 'line',
  colorVariant = 'colorful',
  title,
  description,
  actionLabel,
  onAction
}: BeamCardIslandProps) {
  return (
    <BorderBeam
      size={size}
      colorVariant={colorVariant}
      strength={0.75}
      active={active}
      theme={theme}
      style={{ display: 'block', width: '100%' }}
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 16,
          padding: '18px 20px',
          borderRadius: 16,
          border: '1px solid var(--border, rgba(255, 255, 255, 0.1))',
          background: 'var(--surface-2, #262626)',
          color: 'var(--text, #ececec)'
        }}
      >
        <div style={{ minWidth: 0 }}>
          <p style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>{title}</p>
          <p
            style={{
              margin: '4px 0 0',
              fontSize: 12,
              lineHeight: '18px',
              color: 'var(--text-3, #9b9b9b)'
            }}
          >
            {description}
          </p>
        </div>
        {actionLabel ? (
          <button
            type="button"
            onClick={onAction}
            style={{
              flex: 'none',
              height: 32,
              padding: '0 14px',
              border: 'none',
              borderRadius: 999,
              background: 'var(--accent, #ececec)',
              color: 'var(--accent-contrast, #0d0d0d)',
              fontSize: 12,
              fontWeight: 500,
              cursor: 'pointer'
            }}
          >
            {actionLabel}
          </button>
        ) : null}
      </div>
    </BorderBeam>
  )
}
