// @vitest-environment happy-dom
/**
 * 本文件用途：右栏「浏览器」React 区域的行为门禁。
 *
 * 覆盖：
 *   1. 空态渲染「从这里开始浏览」与三个快捷站点；
 *   2. 输入裸域名回车后补全 https:// 并渲染 iframe；
 *   3. 「↗」把当前地址交给外部打开回调。
 * 说明：不发起真实网络请求（iframe 不会真正加载），只断言 DOM 与回调。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import BrowserZone from '@/react/zones/BrowserZone'

afterEach(() => cleanup())

describe('右栏浏览器（React 区域）', () => {
  it('空态显示引导语与快捷站点', () => {
    render(<BrowserZone />)
    expect(screen.getByText('从这里开始浏览')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Bing' })).toBeTruthy()
    expect(screen.getByRole('button', { name: '本地前端' })).toBeTruthy()
  })

  it('输入裸域名回车后补全 https:// 并渲染 iframe', () => {
    render(<BrowserZone />)
    const input = screen.getByPlaceholderText('输入网址，如 example.com')
    fireEvent.change(input, { target: { value: 'example.com' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    const frame = document.querySelector('iframe')
    expect(frame).toBeTruthy()
    expect(frame?.getAttribute('src')).toBe('https://example.com')
  })

  it('点「在新标签打开」把当前地址交给外部打开回调', () => {
    const on_external = vi.fn()
    render(<BrowserZone initial_url="https://example.com" onExternalOpen={on_external} />)
    fireEvent.click(screen.getByTitle('在新标签打开'))
    expect(on_external).toHaveBeenCalledWith('https://example.com')
  })

  it('已输入网址时给出禁止内嵌提示', () => {
    render(<BrowserZone initial_url="https://example.com" />)
    expect(screen.getByText(/X-Frame-Options/)).toBeTruthy()
  })
})
