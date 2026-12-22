// @vitest-environment happy-dom
/**
 * 本文件用途：聊天输入条「＋」菜单与快捷键（2026-12-13）前端门禁。
 *
 * 覆盖：
 *   1. ComposerPlusMenu 根菜单分组（上传附件 / Verbot 的文件 / 我的产物 / 命令 / 插件 / 技能）；
 *   2. 无任务时「Verbot 的文件」禁用；有任务时按工作区目录挂附件（路径拼成绝对路径）；
 *   3. 命令子菜单（Side Chat / Spec / Plan / Goal / Browser）与 spec 命令事件；
 *   4. Esc 逐级返回、上传附件直达文件选择、插件未接入说明；
 *   5. ComposerBar：Enter 发送 / Shift+Enter 换行 / Esc 关闭 ＋ 菜单，且旧的模式分段控件已移除；
 *   6. workspaceController 在右栏未挂载时排队并在登记后补发。
 * 说明：所有外部接口 mock，不发真实网络；断言的是组件自身行为与源码接线。
 *       项目未安装 @vue/test-utils，这里直接用 createApp 挂载并以 props 回调接收 emit。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import ComposerPlusMenu from '@/components/workbench/ComposerPlusMenu.vue'
import type { Attachment } from '@/api/task'
import {
  register_workspace_commands,
  run_workspace_command,
  type WorkspaceCommands
} from '@/react/host/workspaceController'

const mocks = vi.hoisted(() => ({
  listWorkspaceFiles: vi.fn(async () => ({
    path: '',
    parent_path: null,
    entries: [
      { name: 'notes.txt', path: 'notes.txt', is_dir: false, size_bytes: 12 },
      { name: 'docs', path: 'docs', is_dir: true }
    ]
  })),
  listOutputs: vi.fn(async () => ({
    records: [
      {
        id: 7,
        task_id: 9,
        file_name: 'report.md',
        file_type: 'md',
        file_path: '/output/report.md',
        is_deleted: false
      }
    ],
    total: 1,
    page: 1,
    size: 20
  })),
  listSkills: vi.fn(async () => [
    { id: 3, name: '网页检索', skill_code: 'web_search', phase: 'builtin' }
  ])
}))

vi.mock('@/api/workspaceFile', () => ({
  file_extension: (name: string) =>
    name.includes('.') ? (name.split('.').pop() ?? '').toLowerCase() : '',
  listWorkspaceFiles: mocks.listWorkspaceFiles
}))

vi.mock('@/api/resource', () => ({ listOutputs: mocks.listOutputs }))

vi.mock('@/api/agent', () => ({ listSkills: mocks.listSkills }))

// happy-dom 环境下 import.meta.url 不是 file: 协议，源码门禁按工作目录解析
const SRC = resolve(process.cwd(), 'src')
const COMPOSER_SRC = readFileSync(resolve(SRC, 'components/workbench/ComposerBar.vue'), 'utf8')
const DASH_SRC = readFileSync(resolve(SRC, 'views/Dashboard.vue'), 'utf8')
const ZONE_SRC = readFileSync(resolve(SRC, 'react/zones/WorkspaceZone.tsx'), 'utf8')

interface Handlers {
  attach?: (attachment: Attachment) => void
  command?: (command: string) => void
  pick_files?: () => void
  set_open?: (open: boolean) => void
  navigate?: (path: string) => void
}

const apps: App[] = []

function mount_menu(props: Record<string, unknown> = {}, handlers: Handlers = {}): void {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(ComposerPlusMenu, {
    open: true,
    task_id: 9,
    workspace_path: '/workspaces/t9',
    ...props,
    onAttach: handlers.attach,
    onCommand: handlers.command,
    onPickFiles: handlers.pick_files,
    onNavigate: handlers.navigate,
    'onUpdate:open': handlers.set_open
  })
  app.mount(host)
  apps.push(app)
}

function root_labels(): string[] {
  return Array.from(document.querySelectorAll('.pmenu__root .pmenu__label')).map(
    (node) => node.textContent ?? ''
  )
}

function find_button(text: string): HTMLButtonElement {
  const button = Array.from(document.querySelectorAll<HTMLButtonElement>('.pmenu button')).find(
    (node) => (node.textContent ?? '').includes(text)
  )
  if (!button) throw new Error(`menu button not found: ${text}`)
  return button
}

function flush(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0))
}

function press_escape(): void {
  window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
}

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount()
  vi.clearAllMocks()
  document.body.innerHTML = ''
})

describe('＋ 菜单分组', () => {
  it('根菜单按参考图分组，且不出现飞书入口', async () => {
    mount_menu()
    await nextTick()
    expect(root_labels()).toEqual([
      '上传附件',
      'Verbot 的文件',
      '我的产物',
      '命令',
      '插件',
      '技能'
    ])
    expect(document.querySelector('.pmenu__sep')).toBeTruthy()
    expect(document.body.textContent).not.toContain('飞书')
  })

  it('无任务时「Verbot 的文件」禁用并说明原因', async () => {
    mount_menu({ task_id: null })
    await nextTick()
    const row = Array.from(document.querySelectorAll('.pmenu__root .pmenu__row')).find((node) =>
      (node.textContent ?? '').includes('Verbot 的文件')
    )
    expect(row?.getAttribute('aria-disabled')).toBe('true')
    expect(row?.getAttribute('title')).toContain('先选择或创建任务')
  })

  it('「上传附件」直接触发文件选择并关闭菜单', async () => {
    const pick_files = vi.fn()
    const set_open = vi.fn()
    mount_menu({}, { pick_files, set_open })
    await nextTick()
    find_button('上传附件').click()
    expect(pick_files).toHaveBeenCalledTimes(1)
    expect(set_open).toHaveBeenLastCalledWith(false)
  })

  it('插件入口跳转插件市场，不再显示“未接入”说明', async () => {
    const navigate = vi.fn()
    const set_open = vi.fn()
    mount_menu({}, { navigate, set_open })
    await nextTick()
    find_button('插件').click()
    expect(navigate).toHaveBeenCalledWith('/marketplace')
    expect(set_open).toHaveBeenLastCalledWith(false)
  })
})

describe('＋ 菜单子面板', () => {
  it('「Verbot 的文件」按任务工作区列目录，点击文件拼成绝对路径附件', async () => {
    const attach = vi.fn()
    mount_menu({}, { attach })
    await nextTick()
    find_button('Verbot 的文件').click()
    await flush()
    await nextTick()

    expect(mocks.listWorkspaceFiles).toHaveBeenCalledWith(9, '')
    find_button('notes.txt').click()

    expect(attach).toHaveBeenCalledWith({
      type: 'file',
      path: '/workspaces/t9/notes.txt',
      name: 'notes.txt'
    })
  })

  it('「我的产物」列出真实产物并作为 output 附件', async () => {
    const attach = vi.fn()
    mount_menu({}, { attach })
    await nextTick()
    find_button('我的产物').click()
    await flush()
    await nextTick()

    find_button('report.md').click()
    expect(attach).toHaveBeenCalledWith({
      type: 'output',
      id: 7,
      path: '/output/report.md',
      name: 'report.md'
    })
  })

  it('「技能」列出内置技能并作为 skill 附件', async () => {
    const attach = vi.fn()
    mount_menu({}, { attach })
    await nextTick()
    find_button('技能').click()
    await flush()
    await nextTick()

    find_button('网页检索').click()
    expect(attach).toHaveBeenCalledWith({ type: 'skill', id: 3, name: '网页检索' })
  })

  it('「命令」列出五项，Spec 发出 spec 命令', async () => {
    const command = vi.fn()
    const set_open = vi.fn()
    mount_menu({}, { command, set_open })
    await nextTick()
    find_button('命令').click()
    await nextTick()

    const labels = Array.from(document.querySelectorAll('.pmenu__sub .pmenu__label')).map(
      (node) => node.textContent
    )
    expect(labels).toEqual(['Side Chat', 'Spec', 'Plan', 'Goal', 'Browser'])

    find_button('Spec').click()
    expect(command).toHaveBeenCalledWith('spec')
    expect(set_open).toHaveBeenLastCalledWith(false)
  })

  it('Esc 先回到根菜单，再关闭', async () => {
    const set_open = vi.fn()
    mount_menu({}, { set_open })
    await nextTick()
    find_button('命令').click()
    await nextTick()
    expect(document.querySelector('.pmenu__sub')).toBeTruthy()

    press_escape()
    await nextTick()
    expect(document.querySelector('.pmenu__sub')).toBeFalsy()
    expect(set_open).not.toHaveBeenCalled()

    press_escape()
    await nextTick()
    expect(set_open).toHaveBeenLastCalledWith(false)
  })
})

describe('输入条快捷键与接线（源码门禁）', () => {
  it('Enter 发送、Shift+Enter 换行：只拦截无 Shift 的 Enter', () => {
    expect(COMPOSER_SRC).toContain("if (event.key === 'Enter' && !event.shiftKey)")
    expect(COMPOSER_SRC).toContain('event.preventDefault()')
    expect(COMPOSER_SRC).toContain('Enter 发送 · Shift+Enter 换行')
  })

  it('Esc 依次关 ＋ 菜单 / 斜杠菜单、取消听写、停止任务', () => {
    expect(COMPOSER_SRC).toContain("if (event.key === 'Escape')")
    expect(COMPOSER_SRC).toContain('if (plus_open.value)')
    expect(COMPOSER_SRC.indexOf('if (plus_open.value)')).toBeLessThan(
      COMPOSER_SRC.indexOf("if (menu_kind.value !== 'none')")
    )
    expect(COMPOSER_SRC).toContain('cancel_dictation()')
    expect(COMPOSER_SRC).toContain("emit('stop')")
  })

  it('Plan/Goal 入口保留，默认直接执行；Plan 显示只读提示', () => {
    expect(COMPOSER_SRC).not.toContain('mode-switch')
    expect(COMPOSER_SRC).toContain("if (command === 'plan' || command === 'goal')")
    expect(COMPOSER_SRC).toContain("label: '/plan'")
    // P3 拆分：Plan 只读 chip 移至 ComposerMetaBar，仍由 ComposerBar 的 mode 双向绑定驱动
    expect(
      readFileSync(resolve(SRC, 'components/workbench/ComposerMetaBar.vue'), 'utf8')
    ).toContain('Plan 只读')
    expect(COMPOSER_SRC).toContain('ComposerMetaBar')
    expect(COMPOSER_SRC).toContain('v-model:mode="mode"')
    expect(DASH_SRC).toContain("const composer_mode = ref<'plan' | 'goal'>('goal')")
  })

  it('Dashboard 接线：命令打开右栏标签，规格可回填输入条', () => {
    expect(DASH_SRC).toContain('run_workspace_command')
    expect(DASH_SRC).toContain('on_composer_open_zone')
    expect(DASH_SRC).toContain('commands.open_spec(seed)')
    expect(DASH_SRC).toContain('apply_spec_to_composer')
    expect(DASH_SRC).toContain(':task_id="selected_task_id"')
    expect(DASH_SRC).toContain('@open-zone="on_composer_open_zone"')
    expect(DASH_SRC).toContain('@use_spec="apply_spec_to_composer"')
  })

  it('右栏标签模型新增 spec 标签', () => {
    expect(ZONE_SRC).toContain('| "spec"')
    expect(ZONE_SRC).toContain('function open_spec(seed?: string): void')
    expect(ZONE_SRC).toContain('kind === "spec"')
  })
})

describe('右栏命令总线排队', () => {
  it('右栏未挂载时排队，登记后补发', () => {
    const calls: string[] = []
    const commands: WorkspaceCommands = {
      open_task_tab: () => calls.push('task'),
      open_files_tab: () => calls.push('files'),
      open_changes_tab: () => calls.push('changes'),
      open_terminal_tab: () => calls.push('terminal'),
      open_sites_tab: () => calls.push('sites'),
      open_side_chat: () => calls.push('sidechat'),
      open_spec: (seed?: string) => calls.push(`spec:${seed ?? ''}`),
      open_browser: () => calls.push('browser'),
      open_file: () => calls.push('file'),
      open_diff: () => calls.push('diff'),
      open_terminal_result: () => calls.push('terminal-result'),
      open_output: () => calls.push('output'),
      open_link: () => calls.push('link'),
      open_workspace: () => calls.push('workspace')
    }

    // 模块内 getter 可能被其它用例登记过：先注销一次
    const unregister = register_workspace_commands(() => null)
    unregister()

    run_workspace_command((c) => c.open_spec('登录重构'))
    expect(calls).toEqual([])

    const unregister_real = register_workspace_commands(() => commands)
    expect(calls).toEqual(['spec:登录重构'])
    unregister_real()
  })
})
