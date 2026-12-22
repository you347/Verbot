// @vitest-environment happy-dom
/**
 * 本文件用途：工作区选择卡前端门禁 —— 原生文件夹选择器适配、resolve 接口封装、组件接线与 Tauri 侧权限。
 * 覆盖：
 *   1. `normalize_native_pick`：string / 数组 / {path} / null / 空白；
 *   2. `pick_directory_native`：浏览器（无 __TAURI__）恒 null；Tauri 桩下调 dialog.open 且只选目录；
 *   3. `resolveWorkspace`：POST /api/v1/workspaces/resolve，空输入也发（normalized 为空=默认工作区）；
 *   4. 接线（静态）：ComposerBar 走「原生优先 + 目录树回退 + 默认工作区 chip」；Dashboard 不强制工作区；
 *   5. 桌面端（静态）：Cargo.toml / lib.rs / capabilities / package.json 都装了 dialog 插件。
 * 边界：这是前端单测 + 接线静态检查，不启动 Tauri 壳；真实原生对话框弹出见报告「未验证项」。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { is_desktop } from '@/api/desktop'
import { normalize_native_pick, pick_directory_native } from '@/api/folderPicker'
import { DEFAULT_WORKSPACE_LABEL, resolveWorkspace } from '@/api/workspace'
import { http } from '@/api/request'

vi.mock('@/api/request', () => ({
  http: {
    post: vi.fn()
  }
}))

const repo = resolve(__dirname, '..', '..')
const read = (...parts: string[]): string => readFileSync(resolve(repo, ...parts), 'utf8')

type TauriStub = {
  core?: { invoke?: ReturnType<typeof vi.fn> }
  dialog?: { open?: ReturnType<typeof vi.fn> }
}

function install_tauri(stub: TauriStub): void {
  ;(window as unknown as { __TAURI__?: TauriStub }).__TAURI__ = stub
}

function uninstall_tauri(): void {
  delete (window as unknown as { __TAURI__?: TauriStub }).__TAURI__
}

beforeEach(() => {
  uninstall_tauri()
  vi.mocked(http.post).mockReset()
})

afterEach(() => {
  uninstall_tauri()
  vi.restoreAllMocks()
})

/* -------------------------------------------------------------------------- */
/* 1. 原生选择结果归一                                                        */
/* -------------------------------------------------------------------------- */

describe('工作区选择卡 · normalize_native_pick', () => {
  it.each([
    ['字符串', 'D:\\work\\proj', 'D:\\work\\proj'],
    ['去首尾空白', '  /home/u/proj  ', '/home/u/proj'],
    ['数组取第一项', ['/a/b'], '/a/b'],
    ['对象取 path', { path: '/c/d' }, '/c/d'],
    ['嵌套对象', { path: ['/e/f'] }, '/e/f']
  ])('%s → 原样路径', (_label, input, expected) => {
    expect(normalize_native_pick(input)).toBe(expected)
  })

  it.each([
    ['null', null],
    ['undefined', undefined],
    ['空串', ''],
    ['空白串', '   '],
    ['空数组', []],
    ['空对象', {}],
    ['数字', 42]
  ])('%s → null（用户取消/无效值）', (_label, input) => {
    expect(normalize_native_pick(input)).toBeNull()
  })
})

/* -------------------------------------------------------------------------- */
/* 2. 原生文件夹选择器                                                        */
/* -------------------------------------------------------------------------- */

describe('工作区选择卡 · pick_directory_native', () => {
  it('浏览器（无 __TAURI__）→ ok=false（调用方走目录树）', async () => {
    expect(is_desktop()).toBe(false)
    await expect(pick_directory_native()).resolves.toEqual({ ok: false, path: null })
  })

  it('桌面端 → 调 dialog.open({directory:true, multiple:false}) 并返回 ok+绝对路径', async () => {
    const open = vi.fn().mockResolvedValue('D:\\work\\proj')
    install_tauri({ core: { invoke: vi.fn() }, dialog: { open } })

    const result = await pick_directory_native('选择工作区目录')

    expect(result).toEqual({ ok: true, path: 'D:\\work\\proj' })
    expect(open).toHaveBeenCalledTimes(1)
    const options = open.mock.calls[0][0] as Record<string, unknown>
    expect(options.directory).toBe(true)
    expect(options.multiple).toBe(false)
    expect(options.title).toBe('选择工作区目录')
  })

  it('桌面端用户取消（open 返回 null）→ ok=true 且 path=null（不回退目录树）', async () => {
    install_tauri({ core: { invoke: vi.fn() }, dialog: { open: vi.fn().mockResolvedValue(null) } })

    await expect(pick_directory_native()).resolves.toEqual({ ok: true, path: null })
  })

  it('dialog.open 抛错 → ok=false（调用方回退目录树，不向用户抛错）', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    install_tauri({
      core: { invoke: vi.fn() },
      dialog: { open: vi.fn().mockRejectedValue(new Error('permission denied')) }
    })

    await expect(pick_directory_native()).resolves.toEqual({ ok: false, path: null })
  })
})

/* -------------------------------------------------------------------------- */
/* 3. resolve 接口封装                                                        */
/* -------------------------------------------------------------------------- */

describe('工作区选择卡 · resolveWorkspace', () => {
  it('传路径 → POST /api/v1/workspaces/resolve（silent），返回 normalized_path', async () => {
    vi.mocked(http.post).mockResolvedValue({
      input_path: 'D:\\work\\proj',
      normalized_path: '/workspaces/proj',
      display_path: '/workspaces/proj'
    })

    const data = await resolveWorkspace('D:\\work\\proj')

    expect(http.post).toHaveBeenCalledWith(
      '/api/v1/workspaces/resolve',
      { path: 'D:\\work\\proj' },
      { silent: true }
    )
    expect(data.normalized_path).toBe('/workspaces/proj')
  })

  it('空输入 → 仍然发请求且 path 为空串（默认工作区由服务端决定）', async () => {
    vi.mocked(http.post).mockResolvedValue({
      input_path: '',
      normalized_path: '',
      display_path: ''
    })

    const data = await resolveWorkspace(null)

    expect(http.post).toHaveBeenCalledWith(
      '/api/v1/workspaces/resolve',
      { path: '' },
      { silent: true }
    )
    expect(data.normalized_path).toBe('')
  })

  it('默认工作区文案固定（chip 与提示共用同一常量）', () => {
    expect(DEFAULT_WORKSPACE_LABEL).toBe('默认工作区（首次发送时创建）')
  })
})

/* -------------------------------------------------------------------------- */
/* 4. 组件 / 页面接线（静态）                                                 */
/* -------------------------------------------------------------------------- */

describe('工作区选择卡 · 前端接线', () => {
  const composer = read('frontend', 'src', 'components', 'workbench', 'ComposerBar.vue')

  it('桌面端优先原生选择器，解析失败明确报错且不回退目录树', () => {
    expect(composer).toContain("from '@/api/folderPicker'")
    expect(composer).toContain('pick_directory_native()')
    expect(composer).toContain('native.ok')
    expect(composer).toContain("from '@/api/workspace'")
    expect(composer).toContain('resolveWorkspace(')
    // 桌面端失败不再回退容器目录树
    expect(composer).toContain('系统文件夹选择器不可用')
    expect(composer).toContain('不再回退容器目录树')
    // 浏览器仍打开服务端目录树
    expect(composer).toContain('picker_open.value = true')
    expect(composer).toContain('is_desktop()')
  })

  it('工作区为空时显示「默认工作区（首次发送时创建）」', () => {
    expect(composer).toContain('DEFAULT_WORKSPACE_LABEL')
    expect(composer).toContain('ctx-chip--default')
    expect(composer).toContain('workspace_chip_text')
  })

  it('工作区入口已隐藏；会话锁定分支仍生效', () => {
    expect(composer).toContain('if (props.locked_workspace) return')
    // 输入条不再展示工作区 chip 与工具条按钮
    expect(composer).not.toContain('清除工作区为默认工作区')
    expect(composer).not.toContain('会话工作区已锁定')
    // Dashboard 仍把会话锁定值传给输入条
    expect(read('frontend', 'src', 'views', 'Dashboard.vue')).toContain(
      ':locked_workspace="chat_session_id != null"'
    )
  })

  it('Dashboard 发送任务时不再强制要求工作区', () => {
    const dashboard = read('frontend', 'src', 'views', 'Dashboard.vue')
    expect(dashboard).not.toContain('请选择工作区')
    // 空工作区原样提交：默认工作区由后端在首次发送时创建
    expect(dashboard).toContain('workspace_path: composer_workspace.value')
  })

  it('新建任务可选择权限模式并随消息下发', () => {
    const composer = read('frontend', 'src', 'components', 'workbench', 'ComposerBar.vue')
    const composer_meta = read('frontend', 'src', 'components', 'workbench', 'ComposerMetaBar.vue')
    const menu = read('frontend', 'src', 'components', 'workbench', 'PermissionMenu.vue')
    const permission = read('frontend', 'src', 'utils', 'permission.ts')
    expect(composer).toContain("defineModel<PermissionMode>('permission_mode'")
    // P3 拆分：权限菜单渲染在 ComposerMetaBar，ComposerBar 负责状态与事件接线
    expect(composer).toContain('ComposerMetaBar')
    expect(composer).toContain('@permission-pick="on_permission_pick"')
    expect(composer_meta).toContain('PermissionMenu')
    expect(menu).toContain('如何批准 Agent 的操作？')
    for (const label of ['手动审批', '自动审批', '完全访问']) {
      expect(permission).toContain(label)
    }
    expect(permission).toContain('danger_full_access')
    const dashboard = read('frontend', 'src', 'views', 'Dashboard.vue')
    expect(dashboard).toContain('permission_mode: composer_permission.value')
    expect(dashboard).toContain('v-model:permission_mode="composer_permission"')
  })
})

/* -------------------------------------------------------------------------- */
/* 5. 桌面壳（Tauri 2）接线（静态）                                           */
/* -------------------------------------------------------------------------- */

describe('工作区选择卡 · Tauri 原生对话框接线', () => {
  it('Cargo 依赖与插件初始化都在位', () => {
    const cargo = read('desktop', 'src-tauri', 'Cargo.toml')
    expect(cargo).toContain('tauri-plugin-dialog = "2"')
    const lib = read('desktop', 'src-tauri', 'src', 'lib.rs')
    expect(lib).toContain('tauri_plugin_dialog::init()')
  })

  it('capability 只开放 dialog:allow-open（最小权限）', () => {
    const caps = JSON.parse(
      read('desktop', 'src-tauri', 'capabilities', 'default.json')
    ) as { permissions: string[] }
    expect(caps.permissions).toContain('dialog:allow-open')
    expect(caps.permissions).not.toContain('dialog:default')
    expect(caps.permissions).not.toContain('dialog:allow-save')
  })

  it('npm 依赖在 frontend 与 desktop 两个包都声明（前端 import 可解析）', () => {
    const frontend_pkg = JSON.parse(read('frontend', 'package.json')) as {
      dependencies: Record<string, string>
    }
    const desktop_pkg = JSON.parse(read('desktop', 'package.json')) as {
      dependencies: Record<string, string>
    }
    expect(frontend_pkg.dependencies['@tauri-apps/plugin-dialog']).toBeTruthy()
    expect(desktop_pkg.dependencies['@tauri-apps/plugin-dialog']).toBeTruthy()
  })
})