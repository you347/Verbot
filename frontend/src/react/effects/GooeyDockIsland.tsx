import { useState } from 'react'
import { Liquid } from 'liquid-gooey'

import './effects-island.css'

export interface GooeyDockIslandProps {
  theme: 'dark' | 'light'
  onNewTask: () => void
  onVoice: () => void
  onHelp: () => void
}

function PlusIcon({ open }: { open: boolean }) {
  return (
    <svg
      className={`vb-dock-icon${open ? ' is-open' : ''}`}
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      aria-hidden="true"
    >
      <path d="M12 5v14M5 12h14" />
    </svg>
  )
}

function PencilIcon() {
  return (
    <svg
      width="17"
      height="17"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12.5 20H21" />
      <path d="M16.6 3.6a2.2 2.2 0 0 1 3.1 3.1L7.4 19l-4.2 1 1-4.2Z" />
    </svg>
  )
}

function HelpIcon() {
  return (
    <svg
      width="17"
      height="17"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="9" />
      <path d="M9.6 9.3A2.5 2.5 0 0 1 14.5 10c0 1.7-2.5 2-2.5 3.6M12 17h.01" />
    </svg>
  )
}

/**
 * GooeyDock · 液态快捷坞（liquid-gooey 1:1）。
 *
 * 三个真实动作向上展开：新建任务 / 语音助手 / 帮助。
 * fill 与按钮背景都吃 --surface-3，液面才能和按钮无缝融合。
 */
export default function GooeyDockIsland({
  theme,
  onNewTask,
  onVoice,
  onHelp
}: GooeyDockIslandProps) {
  const [open, setOpen] = useState(false)
  const fill = 'var(--surface-3, #303030)'
  const shadow =
    theme === 'dark'
      ? '0 16px 38px rgba(0, 0, 0, 0.55)'
      : '0 16px 38px rgba(0, 0, 0, 0.14)'

  const run = (action: () => void) => () => {
    setOpen(false)
    action()
  }

  return (
    <div style={{ width: 48, height: 196 }} data-gooey-dock>
      <Liquid
        blur={8}
        contrast={20}
        fill={fill}
        shadow={shadow}
        filterPadding={36}
        style={{
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'flex-end',
          justifyContent: 'flex-end',
          gap: 6,
          width: '100%',
          height: '100%'
        }}
      >
        <Liquid.Item x={0} y={open ? 0 : 150} transition="bouncy" delay={80}>
          <button
            type="button"
            className="vb-dock-btn"
            aria-label="新建任务"
            title="新建任务"
            tabIndex={open ? 0 : -1}
            onClick={run(onNewTask)}
          >
            <PencilIcon />
          </button>
        </Liquid.Item>

        <Liquid.Item x={0} y={open ? 0 : 100} transition="bouncy">
          <button
            type="button"
            className="vb-dock-btn"
            aria-label="帮助"
            title="帮助"
            tabIndex={open ? 0 : -1}
            onClick={run(onHelp)}
          >
            <HelpIcon />
          </button>
        </Liquid.Item>

        <Liquid.Item x={0} y={open ? 0 : 50} transition="bouncy" delay={40}>
          <button
            type="button"
            className="vb-dock-btn"
            aria-label="语音助手"
            title="语音助手"
            tabIndex={open ? 0 : -1}
            onClick={run(onVoice)}
          >
            <span
              style={{
                width: 17,
                height: 17,
                borderRadius: '50%',
                border: '1.7px solid currentColor',
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center'
              }}
              aria-hidden="true"
            >
              <span
                style={{
                  width: 5,
                  height: 9,
                  borderRadius: 3,
                  background: 'currentColor'
                }}
              />
            </span>
          </button>
        </Liquid.Item>

        <Liquid.Item x={0} y={0} transition="bouncy">
          <button
            type="button"
            className="vb-dock-btn"
            aria-label={open ? '收起快捷动作' : '展开快捷动作'}
            title={open ? '收起快捷动作' : '展开快捷动作'}
            aria-expanded={open}
            onClick={() => setOpen((value) => !value)}
          >
            <PlusIcon open={open} />
          </button>
        </Liquid.Item>
      </Liquid>
    </div>
  )
}
