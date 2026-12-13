// @vitest-environment happy-dom
/**
 * 本文件用途：部署站点标签（React 区域）行为门禁。
 *
 * 覆盖：
 *   1. 挂载即拉真实站点列表，预览回调给绝对地址；
 *   2. 发布调用真实接口并把新站点插到列表首位；
 *   3. 列表不可达时外露错误原因，不伪装成「没有站点」。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import DeploySitesZone from '@/react/zones/DeploySitesZone'

const site_mock = vi.hoisted(() => ({
  listSites: vi.fn(),
  createSite: vi.fn(),
  deleteSite: vi.fn()
}))

vi.mock('@/api/site', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/site')>()
  return { ...actual, ...site_mock }
})

const SITE = {
  id: 1,
  task_id: 9,
  name: '演示站点',
  entry_path: 'index.html',
  url: '/api/v1/public-sites/tok/',
  status: 'active',
  created_at: '2026-12-10T10:00:00'
}

afterEach(() => {
  cleanup()
  document.body.innerHTML = ''
  site_mock.listSites.mockReset()
  site_mock.createSite.mockReset()
  site_mock.deleteSite.mockReset()
})

describe('部署站点标签（React 区域）', () => {
  it('挂载即拉列表，预览回调给绝对地址', async () => {
    site_mock.listSites.mockResolvedValue([SITE])
    const on_open = vi.fn()
    render(<DeploySitesZone task_id={9} task_title="测试任务" onOpenSite={on_open} />)

    expect(await screen.findByText('演示站点')).toBeTruthy()
    expect(site_mock.listSites).toHaveBeenCalledWith(9)

    fireEvent.click(screen.getByRole('button', { name: '预览' }))
    expect(on_open).toHaveBeenCalledWith(`${window.location.origin}/api/v1/public-sites/tok/`)
  })

  it('发布调用真实接口，并把新站点插到首位', async () => {
    site_mock.listSites.mockResolvedValue([])
    site_mock.createSite.mockResolvedValue({ ...SITE, id: 2, name: '新站点' })
    render(<DeploySitesZone task_id={9} task_title="测试任务" />)

    await screen.findByText(/这个任务还没有发布站点/)
    fireEvent.change(screen.getByPlaceholderText('站点名称'), { target: { value: '新站点' } })
    fireEvent.click(screen.getByRole('button', { name: '发布' }))

    await waitFor(() =>
      expect(site_mock.createSite).toHaveBeenCalledWith({
        task_id: 9,
        name: '新站点',
        entry_path: 'index.html'
      })
    )
    expect(await screen.findByText('新站点')).toBeTruthy()
  })

  it('列表不可达时外露错误原因', async () => {
    site_mock.listSites.mockRejectedValue(new Error('站点服务不可达'))
    render(<DeploySitesZone task_id={9} />)
    expect(await screen.findByText('站点服务不可达')).toBeTruthy()
  })
})
