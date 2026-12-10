/**
 * React 岛基础设施门禁（2026-12-10）。
 *
 * 覆盖：Vite/tsconfig 的 React 配置、ReactIsland 生命周期、
 * 六个 effect 的 Vue 包装与 React 岛文件存在且按需加载。
 */
import { existsSync, readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const VITE_SRC = readFileSync(new URL('../vite.config.ts', import.meta.url), 'utf8')
const TSCONFIG_SRC = readFileSync(new URL('../tsconfig.json', import.meta.url), 'utf8')
const ISLAND_SRC = readFileSync(
  new URL('../src/components/react/ReactIsland.vue', import.meta.url),
  'utf8'
)
const THEME_SRC = readFileSync(
  new URL('../src/composables/useEffectTheme.ts', import.meta.url),
  'utf8'
)

const EFFECT_WRAPPERS = [
  'BeamCard.vue',
  'OrbThinking.vue',
  'GooeyDock.vue',
  'VoiceComposerGlow.vue',
  'AgentAvatar.vue',
  'MetalSendButton.vue'
]
const EFFECT_ISLANDS = [
  'BeamCardIsland.tsx',
  'OrbThinkingIsland.tsx',
  'GooeyDockIsland.tsx',
  'VoiceComposerIsland.tsx',
  'AgentAvatarIsland.tsx',
  'MetalSendButtonIsland.tsx'
]

describe('Vite / tsconfig', () => {
  it('注册 plugin-react 并把 React 抽到 vendor-react', () => {
    expect(VITE_SRC).toContain("@vitejs/plugin-react")
    expect(VITE_SRC).toContain('react()')
    expect(VITE_SRC).toContain("dedupe: ['react', 'react-dom']")
    expect(VITE_SRC).toContain("return 'vendor-react'")
  })

  it('tsconfig 使用 react-jsx 且 include 覆盖 tsx', () => {
    expect(TSCONFIG_SRC).toContain('"jsx": "react-jsx"')
    expect(TSCONFIG_SRC).toContain('src/**/*.tsx')
  })
})

describe('ReactIsland 生命周期', () => {
  it('createRoot / render / unmount 与错误降级都在', () => {
    expect(ISLAND_SRC).toContain('createRoot')
    expect(ISLAND_SRC).toContain('root.render')
    expect(ISLAND_SRC).toContain('current.unmount()')
    expect(ISLAND_SRC).toContain("emit('error'")
    expect(ISLAND_SRC).toContain('mountDelay')
  })

  it('主题桥显式解析 dark/light', () => {
    expect(THEME_SRC).toContain("ui.theme === 'light' ? 'light' : 'dark'")
  })
})

describe('六个 effect 的包装与岛文件', () => {
  it('Vue 包装全部存在', () => {
    for (const file of EFFECT_WRAPPERS) {
      expect(
        existsSync(new URL(`../src/components/effects/${file}`, import.meta.url))
      ).toBe(true)
    }
  })

  it('React 岛全部存在', () => {
    for (const file of EFFECT_ISLANDS) {
      expect(existsSync(new URL(`../src/react/effects/${file}`, import.meta.url))).toBe(true)
    }
  })

  it('Vue 包装用动态 import 按需加载', () => {
    for (const file of EFFECT_WRAPPERS) {
      const source = readFileSync(
        new URL(`../src/components/effects/${file}`, import.meta.url),
        'utf8'
      )
      expect(source).toContain('import(')
      expect(source).toContain('ReactIsland')
    }
  })
})
