// @vitest-environment happy-dom
/**
 * 本文件用途：右栏标签工作区 + 第二右栏（洞察）渲染门禁。
 *
 * 覆盖：
 *   1. WorkspaceZone（React 区域）空态展示「从这里开始」与 7 个入口；
 *   2. WorkspaceZone 打开 / 关闭浏览器标签，关闭后回到空态；
 *   3. InsightsZone（React 区域）收起时渲染右缘「洞察」把手；
 *   4. InsightsZone 展开时渲染拖拽把手、健康与连接、生态派发区。
 * 说明：只断言组件自身渲染，不发起真实网络；外部 API 全部 mock。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import InsightsZone from '@/react/zones/InsightsZone'
import WorkspaceZone from '@/react/zones/WorkspaceZone'
import { workspace_commands } from '@/react/host/workspaceController'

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

afterEach(() => {
  cleanup()
  document.body.innerHTML = ''
})

describe('右栏标签工作区（React 区域）', () => {
  it('空态展示「从这里开始」与 7 个入口', async () => {
    render(<WorkspaceZone />)
    expect(await screen.findByText('从这里开始')).toBeTruthy()
    expect(document.querySelectorAll('[data-ws-start-item]').length).toBe(7)
    for (const label of ['任务摘要', '文件', '浏览器', '侧边对话', '代码变更', '终端', '部署站点']) {
      expect(screen.getByText(label)).toBeTruthy()
    }
  })

  it('打开浏览器标签 → 关闭 → 回到空态', async () => {
    render(<WorkspaceZone />)
    fireEvent.click(await screen.findByRole('button', { name: '浏览器' }))

    const tab = await screen.findByRole('tab')
    expect(tab.textContent).toContain('浏览器')
    expect(tab.getAttribute('aria-selected')).toBe('true')

    // 关闭按钮与 tab 是合法兄弟节点（不能嵌套交互控件），从父级容器查询
    fireEvent.click(within(tab.parentElement as HTMLElement).getByLabelText('关闭标签'))
    await waitFor(() => expect(screen.queryByRole('tab')).toBeNull())
    expect(screen.getByText('从这里开始')).toBeTruthy()
  })

  it('visible=false 时收起：aria-hidden + inert，内容保留', async () => {
    render(<WorkspaceZone visible={false} />)
    const aside = document.querySelector('aside')
    expect(aside?.getAttribute('aria-hidden')).toBe('true')
    expect(aside?.hasAttribute('inert')).toBe(true)
    // 空态内容仍在 DOM 里（重新打开不重建）
    expect(screen.getByText('从这里开始')).toBeTruthy()
  })

  it('命令总线：Vue 宿主转发的 open_browser 能打开标签', async () => {
    render(<WorkspaceZone />)
    await screen.findByText('从这里开始')

    act(() => {
      workspace_commands()?.open_browser()
    })

    const tab = await screen.findByRole('tab')
    expect(tab.textContent).toContain('浏览器')
  })
})

describe('第二右栏（洞察 · React 区域）', () => {
  it('收起时渲染右缘把手', async () => {
    render(<InsightsZone visible={false} />)
    const strip = await screen.findByTitle('打开洞察侧栏')
    expect(strip).toBeTruthy()
    expect(strip.textContent).toContain('洞察')
  })

  it('展开时渲染拖拽把手、健康与连接、生态派发', async () => {
    render(<InsightsZone visible={true} />)
    // 轮询首帧就会拉一次状态与生态，等它落到 DOM
    await screen.findByText('健康与连接')
    expect(screen.getByRole('separator', { name: '拖动调整洞察侧栏宽度' })).toBeTruthy()
    expect(screen.getByText('关键指标')).toBeTruthy()
    expect(screen.getByText('生态派发')).toBeTruthy()
    expect(screen.getByText('今日日程')).toBeTruthy()
  })
})
