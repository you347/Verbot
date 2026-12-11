// @vitest-environment happy-dom
/**
 * Libraries.dev 视觉层门禁（worktree feat/libraries-effects）。
 * 只验证 DOM 结构与 reduced-motion 降级，不验证 WebGL 像素。
 */
import { createApp, h, nextTick, type App } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'

import ProjectActiveFx from '@/components/effects/ProjectActiveFx.vue'
import GeneratedImageFx from '@/components/effects/GeneratedImageFx.vue'
import SettingsLayout from '@/components/pages/SettingsLayout.vue'

let app: App<Element> | null = null

function mount(component: any, props: Record<string, unknown> = {}, slot?: () => any): HTMLElement {
  const host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp({ render: () => h(component, props, slot ? { default: slot } : undefined) })
  app.mount(host)
  return host
}

afterEach(() => {
  app?.unmount()
  app = null
  document.body.replaceChildren()
  vi.restoreAllMocks()
})

describe('ProjectActiveFx', () => {
  it('active 行渲染 border-beam，非 active 不渲染', async () => {
    mount(ProjectActiveFx, { active: true }, () => h('button', '项目 A'))
    await nextTick()
    expect(document.querySelector('[data-border-beam]')).not.toBeNull()
    app?.unmount()
    document.body.replaceChildren()

    mount(ProjectActiveFx, { active: false }, () => h('button', '项目 B'))
    await nextTick()
    expect(document.querySelector('[data-border-beam]')).toBeNull()
  })
})

describe('SettingsLayout', () => {
  it('当前分区导航项渲染流光，其余不渲染', async () => {
    mount(SettingsLayout, {
      title: '设置',
      groups: [
        { id: 'profile', label: '个人资料' },
        { id: 'appearance', label: '外观' }
      ]
    })
    await nextTick()
    expect(document.querySelectorAll('[data-border-beam]').length).toBe(1)
    expect(document.querySelector('.sp__nav-item.is-active')?.textContent).toContain('个人资料')
  })
})

describe('GeneratedImageFx', () => {
  it('prefers-reduced-motion 时退回普通 img，不挂 React/WebGL', async () => {
    vi.stubGlobal(
      'matchMedia',
      vi.fn().mockReturnValue({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() })
    )
    mount(GeneratedImageFx, { src: 'blob:mock', alt: '生成图' })
    await nextTick()
    const img = document.querySelector('img.generated-image__plain') as HTMLImageElement | null
    expect(img).not.toBeNull()
    expect(img?.getAttribute('alt')).toBe('生成图')
    expect(document.querySelector('[data-react-island]')).toBeNull()
  })
})