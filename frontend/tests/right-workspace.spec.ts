// @vitest-environment happy-dom
/**
 * 本文件用途：右栏标签工作区 + 第二右栏（洞察）渲染门禁。
 *
 * 覆盖：
 *   1. RightWorkspace 空态展示「从这里开始」与 7 个入口；
 *   2. RightInsightsPanel 收起时渲染右缘「洞察」把手；
 *   3. RightInsightsPanel 展开时渲染拖拽把手、健康与连接、生态派发区。
 * 说明：只断言组件自身渲染，不发起真实网络；外部 API 全部 mock。
 */
import { createApp, nextTick, type App } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('@/api/integration', () => ({
  getIntegrationStatus: vi.fn(async () => ({
    python: { configured: true, reachable: true, detail: '服务正常' },
    kwey: { configured: false, reachable: false, detail: '未配置' },
    daymind: { configured: false, reachable: false, detail: '未配置' },
    kwey_base_url: null,
    daymind_base_url: 'http://127.0.0.1:3000',
    checked_at: '2026-12-10T22:00:00'
  })),
  listDayMindTasks: vi.fn(async () => ({ configured: false, tasks: [] })),
  listDispatches: vi.fn(async () => []),
  dispatchIntegration: vi.fn(),
  getKweyNote: vi.fn()
}))

vi.mock('@/api/workspace', () => ({
  resolveWorkspace: vi.fn(async () => ({ host_path: '/tmp/ws' }))
}))

vi.mock('@/api/desktop', () => ({
  is_desktop: () => false,
  desktop_open_in_explorer: vi.fn(async () => ({ ok: true, reason: 'opened' })),
  desktop_open_preview_window: vi.fn(async () => ({ ok: true, reason: 'opened' }))
}))

vi.mock('@/api/workspaceFile', () => ({
  file_basename: (path: string) => path.split('/').pop() ?? path,
  listWorkspaceFiles: vi.fn(async () => ({ path: '', entries: [], truncated: false })),
  downloadWorkspaceFile: vi.fn(),
  getWorkspaceFileContent: vi.fn(),
  getWorkspaceFilePreview: vi.fn(),
  getWorkspaceFileTicket: vi.fn(),
  workspace_preview_url: vi.fn(() => ''),
  is_html_file: vi.fn(() => false),
  is_image_file: vi.fn(() => false),
  is_pdf_file: vi.fn(() => false),
  office_kind_of: vi.fn(() => null),
  file_extension: vi.fn(() => '')
}))

vi.mock('@/api/resource', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/resource')>()
  return {
    ...actual,
    download_blob: vi.fn(async () => new Blob(['x'])),
    save_blob: vi.fn(),
    download_error_message: vi.fn(() => '下载失败')
  }
})

import RightWorkspace from '@/components/workbench/RightWorkspace.vue'
import RightInsightsPanel from '@/components/workbench/RightInsightsPanel.vue'

let mounted: { el: HTMLElement; app: App } | null = null

function mount(component: object, props: Record<string, unknown>): HTMLElement {
  const el = document.createElement('div')
  document.body.appendChild(el)
  const app = createApp(component, props)
  app.mount(el)
  mounted = { el, app }
  return el
}

afterEach(() => {
  if (mounted) {
    mounted.app.unmount()
    mounted.el.remove()
    mounted = null
  }
  document.body.innerHTML = ''
})

describe('右栏标签工作区', () => {
  it('空态展示「从这里开始」与 7 个入口', async () => {
    const el = mount(RightWorkspace, {})
    await nextTick()
    expect(el.textContent).toContain('从这里开始')
    expect(el.querySelectorAll('.rw__start-item').length).toBe(7)
    const text = el.textContent ?? ''
    for (const label of ['任务摘要', '文件', '浏览器', '侧边对话', '代码变更', '终端', '部署站点']) {
      expect(text).toContain(label)
    }
  })
})

describe('第二右栏（洞察）', () => {
  it('收起时渲染右缘把手', async () => {
    const el = mount(RightInsightsPanel, { visible: false })
    await nextTick()
    expect(el.querySelector('.ri-strip')).toBeTruthy()
    expect(el.textContent).toContain('洞察')
  })

  it('展开时渲染拖拽把手、健康与连接、生态派发', async () => {
    const el = mount(RightInsightsPanel, { visible: true })
    await nextTick()
    await nextTick()
    expect(el.querySelector('.ri__handle')).toBeTruthy()
    expect(el.textContent).toContain('健康与连接')
    expect(el.textContent).toContain('关键指标')
    expect(el.textContent).toContain('生态派发')
    expect(el.textContent).toContain('今日日程')
  })
})
