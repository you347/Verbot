/**
 * Vitest 全局 setup：默认按“减少动态效果”运行组件测试。
 *
 * 原因：happy-dom 对 Web Animations 的 cancel 会抛出 AbortError；motion 在
 * 组件卸载/切换时取消 layout/pulse 动画会形成 unhandled rejection，污染测试结果。
 * 生产环境仍按用户系统偏好决定动画；这里只让测试走 reduced-motion 分支。
 */
import { vi } from 'vitest'

if (typeof window !== 'undefined') {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: query.includes('prefers-reduced-motion'),
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn()
    }))
  })
}
