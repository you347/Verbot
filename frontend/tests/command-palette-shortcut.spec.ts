// @vitest-environment happy-dom
/**
 * 本文件用途：全局命令面板快捷键门禁。
 * 覆盖：
 *   1. Ctrl+K / ⌘K 在任意焦点下开关面板，并阻止浏览器默认行为；
 *   2. Esc 关闭（面板未聚焦时也生效）；
 *   3. 长按重复事件不反复开关；Ctrl+Alt+K 不误触。
 * 说明：真实挂载 CommandPalette + Pinia，路由只桩 useRouter；不发真实网络请求
 *       （打开面板时的任务/智能体补拉已桩掉）。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, type App } from 'vue'
import { createPinia, setActivePinia, type Pinia } from 'pinia'

vi.mock('vue-router', () => ({
  useRouter: () => ({ push: vi.fn() })
}))

import CommandPalette from '@/components/CommandPalette.vue'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import { useUiStore } from '@/stores/ui'

let app: App | null = null
let host: HTMLElement | null = null
let pinia: Pinia

function press(key: string, init: KeyboardEventInit = {}): KeyboardEvent {
  const event = new KeyboardEvent('keydown', {
    key,
    bubbles: true,
    cancelable: true,
    ...init
  })
  window.dispatchEvent(event)
  return event
}

beforeEach(() => {
  // happy-dom 里裸 localStorage 不保证存在；ui store 初始化会读主题
  const storage = new Map<string, string>()
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => storage.set(key, String(value)),
      removeItem: (key: string) => storage.delete(key),
      clear: () => storage.clear(),
      key: (index: number) => [...storage.keys()][index] ?? null,
      get length() {
        return storage.size
      }
    }
  })

  pinia = createPinia()
  setActivePinia(pinia)
  // 面板打开时会补拉任务 / 智能体：桩掉，避免测试进程发真实请求
  vi.spyOn(useTaskStore(), 'fetchTasks').mockResolvedValue(undefined as never)
  vi.spyOn(useAgentStore(), 'fetchAgents').mockResolvedValue(undefined as never)

  host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(CommandPalette)
  app.use(pinia)
  app.mount(host)
})

afterEach(() => {
  app?.unmount()
  app = null
  host?.remove()
  host = null
  document.body.innerHTML = ''
})

describe('CommandPalette · 全局 Ctrl/Cmd+K', () => {
  it('Ctrl+K 打开、再按关闭；面板 teleport 到 body 并聚焦输入框', async () => {
    const ui = useUiStore()
    expect(ui.palette_open).toBe(false)

    const event = press('k', { ctrlKey: true })
    expect(event.defaultPrevented).toBe(true)
    expect(ui.palette_open).toBe(true)

    await vi.waitFor(
      () => {
        expect(document.body.querySelector('.cp')).not.toBeNull()
        expect(document.activeElement?.getAttribute('aria-label')).toBe('搜索或输入命令')
      },
      { timeout: 5_000 }
    )

    press('k', { ctrlKey: true })
    expect(ui.palette_open).toBe(false)
    // 关闭要走 Transition 离场：等节点真正移除
    await vi.waitFor(
      () => {
        expect(document.body.querySelector('.cp')).toBeNull()
      },
      { timeout: 5_000 }
    )
  })

  it('⌘K（metaKey）等效；Esc 在面板未聚焦时也能关闭', async () => {
    const ui = useUiStore()
    press('k', { metaKey: true })
    expect(ui.palette_open).toBe(true)

    press('Escape')
    expect(ui.palette_open).toBe(false)
  })

  it('长按重复事件与 Ctrl+Alt+K 不反复开关', () => {
    const ui = useUiStore()

    press('k', { ctrlKey: true })
    expect(ui.palette_open).toBe(true)

    // 长按产生的 repeat 事件应被忽略，但仍要吃掉浏览器默认行为
    const repeated = press('k', { ctrlKey: true, repeat: true })
    expect(repeated.defaultPrevented).toBe(true)
    expect(ui.palette_open).toBe(true)

    // Ctrl+Alt+K 是系统级组合，不归面板
    const alt = press('k', { ctrlKey: true, altKey: true })
    expect(alt.defaultPrevented).toBe(false)
    expect(ui.palette_open).toBe(true)
  })
})
