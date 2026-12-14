// @vitest-environment happy-dom
/**
 * 本文件用途：桌面端左侧栏折叠状态门禁。
 *
 * 覆盖：
 *   1. 默认展开；
 *   2. toggle 后写 localStorage（刷新后保持）；
 *   3. 新 Pinia 实例从持久化恢复折叠状态。
 */
import { beforeEach, describe, expect, it } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useUiStore } from '@/stores/ui'

const COLLAPSED_KEY = 'verbot.sidebar.collapsed'

/** happy-dom 未暴露 localStorage 时用同语义内存实现补上 */
function install_storage(): void {
  const map = new Map<string, string>()
  const fake: Storage = {
    getItem: (key: string) => map.get(key) ?? null,
    setItem: (key: string, value: string) => {
      map.set(key, String(value))
    },
    removeItem: (key: string) => {
      map.delete(key)
    },
    clear: () => {
      map.clear()
    },
    key: (index: number) => Array.from(map.keys())[index] ?? null,
    get length() {
      return map.size
    }
  }
  Object.defineProperty(window, 'localStorage', { configurable: true, value: fake })
}

beforeEach(() => {
  install_storage()
  setActivePinia(createPinia())
})

describe('桌面端左侧栏折叠', () => {
  it('默认展开；切换后写入持久化，新建实例可恢复', () => {
    const ui = useUiStore()
    expect(ui.side_collapsed).toBe(false)

    ui.toggleSideCollapsed()
    expect(ui.side_collapsed).toBe(true)
    expect(window.localStorage.getItem(COLLAPSED_KEY)).toBe('1')

    // 模拟刷新：新的 Pinia 实例从 localStorage 恢复
    setActivePinia(createPinia())
    const restored = useUiStore()
    expect(restored.side_collapsed).toBe(true)

    restored.toggleSideCollapsed()
    expect(restored.side_collapsed).toBe(false)
    expect(window.localStorage.getItem(COLLAPSED_KEY)).toBe('0')
  })
})
