// @vitest-environment happy-dom
/**
 * 本文件用途：K2-TAURI（AA-17）前端门禁 —— 开关默认值、Tauri 检测/no-op、命令入参、
 *   通知点击深链解析与路由归一，以及接线点（router / main / notification store）的静态检查。
 * 说明：这是前端单测，不启动 Tauri 壳；真实通知弹出/点击由 Rust 侧实现，
 *   其可验证边界记录在 doc/电子规划/ag/report/K2-TAURI-报告.md。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  DESKTOP_NOTIFY_ACTIVATED_EVENT,
  desktop_activation_target,
  desktop_notify,
  is_desktop,
  normalize_desktop_activation,
  normalize_task_id,
  on_desktop_activation,
  parse_task_deep_link,
  task_deep_link
} from '@/api/desktop'
import {
  DESKTOP_NOTIFICATIONS_KEY,
  bind_desktop_notify_activation,
  desktop_notifications_enabled,
  set_desktop_notifications_enabled,
  useDesktopNotify
} from '@/composables/useDesktopNotify'

type TauriStub = { core?: { invoke?: ReturnType<typeof vi.fn> }; event?: { listen?: ReturnType<typeof vi.fn> } }

function install_tauri(stub: TauriStub): void {
  ;(window as unknown as { __TAURI__?: TauriStub }).__TAURI__ = stub
}

function uninstall_tauri(): void {
  delete (window as unknown as { __TAURI__?: TauriStub }).__TAURI__
}

beforeEach(() => {
  uninstall_tauri()
  const storage = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: vi.fn((key: string) => storage.get(key) ?? null),
    setItem: vi.fn((key: string, value: string) => storage.set(key, value)),
    removeItem: vi.fn((key: string) => storage.delete(key)),
    clear: vi.fn(() => storage.clear()),
  })
  localStorage.clear()
  vi.restoreAllMocks()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

/* -------------------------------------------------------------------------- */
/* 1. 浏览器 no-op / 开关默认 false                                            */
/* -------------------------------------------------------------------------- */

describe('K2-TAURI · 浏览器环境 no-op 与开关默认值', () => {
  it('无 __TAURI__ 时 is_desktop=false，desktop_notify 返回 not-desktop 且不抛错', async () => {
    expect(is_desktop()).toBe(false)
    await expect(desktop_notify({ title: '任务完成', body: '纪要已生成' })).resolves.toEqual({
      delivered: false,
      reason: 'not-desktop'
    })
  })

  it('无 event API 时订阅返回空卸载函数（不抛错）', async () => {
    const off = await on_desktop_activation(() => {
      throw new Error('浏览器不应收到桌面通知点击')
    })
    expect(typeof off).toBe('function')
    expect(() => off()).not.toThrow()
  })

  it('开关默认 false，只认字符串 "true"，写入同步持久化', () => {
    expect(DESKTOP_NOTIFICATIONS_KEY).toBe('desktop.notifications.enabled')
    expect(desktop_notifications_enabled()).toBe(false)

    localStorage.setItem(DESKTOP_NOTIFICATIONS_KEY, 'yes')
    expect(desktop_notifications_enabled()).toBe(false)

    set_desktop_notifications_enabled(true)
    expect(localStorage.getItem(DESKTOP_NOTIFICATIONS_KEY)).toBe('true')
    expect(desktop_notifications_enabled()).toBe(true)

    set_desktop_notifications_enabled(false)
    expect(desktop_notifications_enabled()).toBe(false)
  })

  it('composable：浏览器 supported=false，notify 恒 not-desktop', async () => {
    const desktop = useDesktopNotify()
    expect(desktop.supported).toBe(false)
    expect(desktop.enabled.value).toBe(false)
    await expect(desktop.notify('t', 'b', 1, { priority: 'high' })).resolves.toEqual({
      delivered: false,
      reason: 'not-desktop'
    })
  })
})

/* -------------------------------------------------------------------------- */
/* 2. Tauri 环境：开关 / 优先级 / 焦点 / invoke 入参                            */
/* -------------------------------------------------------------------------- */

describe('K2-TAURI · Tauri 环境下的发送门禁与命令入参', () => {
  it('supported=true 但开关关闭 → disabled，不调用 invoke', async () => {
    const invoke = vi.fn()
    install_tauri({ core: { invoke } })
    const desktop = useDesktopNotify()
    expect(desktop.supported).toBe(true)
    expect(desktop.enabled.value).toBe(false)

    await expect(desktop.notify('t', 'b', 1, { priority: 'high', force: true })).resolves.toEqual({
      delivered: false,
      reason: 'disabled'
    })
    expect(invoke).not.toHaveBeenCalled()
  })

  it('开关开启但优先级非 high → priority（不弹系统通知）', async () => {
    const invoke = vi.fn().mockResolvedValue({ delivered: true, reason: 'sent' })
    install_tauri({ core: { invoke } })
    set_desktop_notifications_enabled(true)

    const desktop = useDesktopNotify()
    const result = await desktop.notify('普通提醒', '仅站内', 12, { priority: 'normal' })
    expect(result.reason).toBe('priority')
    expect(invoke).not.toHaveBeenCalled()
  })

  it('主窗可见且聚焦 → focused（只站内）', async () => {
    const invoke = vi.fn().mockResolvedValue({ delivered: true, reason: 'sent' })
    install_tauri({ core: { invoke } })
    set_desktop_notifications_enabled(true)
    vi.spyOn(document, 'hasFocus').mockReturnValue(true)

    const result = await useDesktopNotify().notify('待审批', '请确认', 12, { priority: 'high' })
    expect(result.reason).toBe('focused')
    expect(invoke).not.toHaveBeenCalled()
  })

  it('未聚焦 + high → 调用 desktop_notify，title/body 去空格、task_id 归一为字符串', async () => {
    const invoke = vi.fn().mockResolvedValue({ delivered: true, reason: 'sent' })
    install_tauri({ core: { invoke } })
    set_desktop_notifications_enabled(true)
    vi.spyOn(document, 'hasFocus').mockReturnValue(false)

    const result = await useDesktopNotify().notify('  任务完成  ', ' 纪要已生成 ', 12, {
      priority: 'high'
    })
    expect(result).toEqual({ delivered: true, reason: 'sent' })
    expect(invoke).toHaveBeenCalledTimes(1)
    expect(invoke.mock.calls[0][0]).toBe('desktop_notify')
    expect(invoke.mock.calls[0][1]).toEqual({
      title: '任务完成',
      body: '纪要已生成',
      task_id: '12'
    })
  })

  it('非法 task_id 不发（只开主窗）；空标题返回 invalid 且不调用 invoke', async () => {
    const invoke = vi.fn().mockResolvedValue({ delivered: true, reason: 'sent' })
    install_tauri({ core: { invoke } })

    await desktop_notify({ title: '提醒', body: '正文', task_id: 'new' })
    expect(invoke.mock.calls[0][1]).toEqual({ title: '提醒', body: '正文' })

    invoke.mockClear()
    await expect(desktop_notify({ title: '   ', body: '正文' })).resolves.toEqual({
      delivered: false,
      reason: 'invalid',
      error: '通知标题不能为空'
    })
    expect(invoke).not.toHaveBeenCalled()
  })

  it('Rust Err / invoke 异常 → reason=error + 可读错误，不向外抛', async () => {
    const invoke = vi
      .fn()
      .mockRejectedValueOnce('系统通知权限未授予：请在系统设置 → 通知中允许 Verbot Desktop 后重试')
      .mockRejectedValueOnce(new Error('IPC 通道已关闭'))
    install_tauri({ core: { invoke } })

    await expect(desktop_notify({ title: 't', body: 'b' })).resolves.toEqual({
      delivered: false,
      reason: 'error',
      error: '系统通知权限未授予：请在系统设置 → 通知中允许 Verbot Desktop 后重试'
    })
    await expect(desktop_notify({ title: 't', body: 'b' })).resolves.toEqual({
      delivered: false,
      reason: 'error',
      error: 'IPC 通道已关闭'
    })
  })
})

/* -------------------------------------------------------------------------- */
/* 3. 深链解析（/tasks/{id}、verbot://、?task=）                               */
/* -------------------------------------------------------------------------- */

describe('K2-TAURI · 任务深链解析', () => {
  it.each([
    ['/tasks/12', '12'],
    ['/task/12/', '12'],
    ['/tasks/12?tab=steps', '12'],
    ['?task=12', '12'],
    ['?task_id=12', '12'],
    ['task=12', '12'],
    ['task_id=12', '12'],
    ['12', '12'],
    ['#/tasks/12', '12'],
    ['http://localhost:5175/tasks/12', '12'],
    ['http://localhost:5175/#/tasks/12', '12'],
    ['verbot://tasks/12', '12'],
    ['verbot://task/12', '12']
  ])('%s → task_id=%s', (raw, expected) => {
    const parsed = parse_task_deep_link(raw)
    expect(parsed).toEqual({ task_id: expected, path: `/tasks/${expected}` })
  })

  it('非法深链一律 null（不把 new / 0 / 负数 / 脚本当任务）', () => {
    for (const raw of [
      '',
      '   ',
      '/tasks/new',
      '/tasks/0',
      '/tasks/0012',
      '/tasks/-1',
      '/tasks/abc',
      '0',
      '-1',
      'javascript:alert(1)',
      'verbot://tasks/new',
      '/tasks//12',
      'x'.repeat(2049)
    ]) {
      expect(parse_task_deep_link(raw), raw).toBeNull()
    }
    for (const raw of [null, undefined, 12, {}, []]) {
      expect(parse_task_deep_link(raw)).toBeNull()
    }
  })

  it('normalize_task_id / task_deep_link 与前端任务 ID 口径一致', () => {
    expect(normalize_task_id(12)).toBe('12')
    expect(normalize_task_id(' 12 ')).toBe('12')
    expect(normalize_task_id(0)).toBeNull()
    expect(normalize_task_id(1.5)).toBeNull()
    expect(normalize_task_id('new')).toBeNull()
    expect(task_deep_link(12)).toBe('/tasks/12')
    expect(task_deep_link('abc')).toBeNull()
  })

  it('点击事件 payload 归一：task_id 优先，其次 deep_link；都没有则不深链', () => {
    expect(normalize_desktop_activation({ task_id: 12 })).toEqual({
      task_id: '12',
      deep_link: '/tasks/12'
    })
    expect(normalize_desktop_activation({ task_id: null, deep_link: '/tasks/7' })).toEqual({
      task_id: '7',
      deep_link: '/tasks/7'
    })
    expect(normalize_desktop_activation({})).toEqual({ task_id: null, deep_link: null })

    expect(desktop_activation_target({ task_id: 12 })).toEqual({
      name: 'task_detail',
      params: { task_id: '12' }
    })
    expect(desktop_activation_target({})).toBeNull()
  })
})

/* -------------------------------------------------------------------------- */
/* 4. 点击事件订阅与路由跳转                                                    */
/* -------------------------------------------------------------------------- */

describe('K2-TAURI · 通知点击 → 路由深链', () => {
  it('订阅 desktop://notify-activated，按 task_id 跳 task_detail；卸载调用 unlisten', async () => {
    const handlers: Array<(event: { payload: unknown }) => void> = []
    const unlisten = vi.fn()
    const listen = vi.fn(async (_name: string, handler: (event: { payload: unknown }) => void) => {
      handlers.push(handler)
      return unlisten
    })
    install_tauri({ core: { invoke: vi.fn() }, event: { listen } })

    let received: unknown = null
    const off = await on_desktop_activation((activation) => {
      received = activation
    })
    expect(listen).toHaveBeenCalledTimes(1)
    expect(listen.mock.calls[0][0]).toBe(DESKTOP_NOTIFY_ACTIVATED_EVENT)

    handlers[0]({ payload: { task_id: 12 } })
    expect(received).toEqual({ task_id: '12', deep_link: '/tasks/12' })

    // 无 task_id 的点击由 Rust 只打开主窗，前端不产生导航
    received = null
    handlers[0]({ payload: { task_id: null, deep_link: null } })
    expect(received).toBeNull()

    off()
    expect(unlisten).toHaveBeenCalledTimes(1)
  })

  it('bind_desktop_notify_activation 把事件转成 router.push(task_detail)', async () => {
    const handlers: Array<(event: { payload: unknown }) => void> = []
    install_tauri({
      core: { invoke: vi.fn() },
      event: {
        listen: vi.fn(async (_name: string, handler: (event: { payload: unknown }) => void) => {
          handlers.push(handler)
          return vi.fn()
        })
      }
    })

    const push = vi.fn().mockResolvedValue(undefined)
    const off = bind_desktop_notify_activation({ push })
    await vi.waitFor(() => expect(handlers).toHaveLength(1))

    handlers[0]({ payload: { task_id: 7 } })
    expect(push).toHaveBeenCalledWith({ name: 'task_detail', params: { task_id: '7' } })

    off()
  })

  it('unmount 早于 listen resolve 时立即 unlisten（无孤儿监听）', async () => {
    let resolve_listen: ((off: () => void) => void) | null = null
    const unlisten = vi.fn()
    install_tauri({
      core: { invoke: vi.fn() },
      event: {
        listen: vi.fn(
          () =>
            new Promise<() => void>((resolve) => {
              resolve_listen = resolve
            })
        )
      }
    })

    const off = bind_desktop_notify_activation({ push: vi.fn() })
    off()
    expect(resolve_listen).not.toBeNull()
    resolve_listen!(unlisten)
    await vi.waitFor(() => expect(unlisten).toHaveBeenCalledTimes(1))
  })
})

/* -------------------------------------------------------------------------- */
/* 5. 接线点静态门禁（不 import .vue）                                          */
/* -------------------------------------------------------------------------- */

describe('K2-TAURI · 接线点静态门禁', () => {
  const router_src = readFileSync(resolve(process.cwd(), 'src/router/index.ts'), 'utf8')
  const main_src = readFileSync(resolve(process.cwd(), 'src/main.ts'), 'utf8')
  const store_src = readFileSync(resolve(process.cwd(), 'src/stores/notification.ts'), 'utf8')
  const api_src = readFileSync(resolve(process.cwd(), 'src/api/desktop.ts'), 'utf8')
  const pkg = JSON.parse(
    readFileSync(resolve(process.cwd(), 'package.json'), 'utf8')
  ) as { dependencies: Record<string, string>; devDependencies: Record<string, string> }

  it('router 增加 deeplink 入口并复用 task_detail 旧链接归一', () => {
    expect(router_src).toContain("import { parse_task_deep_link } from '@/api/desktop'")
    expect(router_src).toMatch(/path: 'deeplink'/)
    expect(router_src).toMatch(/const parsed = parse_task_deep_link\(raw\)/)
    expect(router_src).toMatch(/name: 'task_detail', params: \{ task_id: parsed\.task_id \}/)
  })

  it('main.ts 启动时绑定通知点击深链（浏览器由 composable no-op）', () => {
    expect(main_src).toContain(
      "import { bind_desktop_notify_activation } from './composables/useDesktopNotify'"
    )
    expect(main_src).toContain('bind_desktop_notify_activation(router)')
  })

  it('notification store 只把 high 优先级镜像到系统通知（开关/焦点在 composable）', () => {
    expect(store_src).toContain(
      "import { useDesktopNotify } from '@/composables/useDesktopNotify'"
    )
    expect(store_src).toMatch(/const desktop_notify = useDesktopNotify\(\)/)
    expect(store_src).toMatch(/if \(data\.priority === 'high'\)/)
    expect(store_src).toMatch(/desktop_notify\.notify\(/)
  })

  it('桌面 API 经 @/api/tauri 模块桥接（#3：发布版关闭 withGlobalTauri）', () => {
    const tauri_src = readFileSync('src/api/tauri.ts', 'utf8')
    expect(api_src).toContain("from './tauri'")
    expect(api_src).toContain("'desktop_notify'")
    expect(tauri_src).toContain('@tauri-apps/api/core')
    expect(tauri_src).toContain('@tauri-apps/api/event')
    expect(tauri_src).toContain('@tauri-apps/api/window')
    expect(pkg.dependencies['@tauri-apps/api']).toBeTruthy()
  })
})