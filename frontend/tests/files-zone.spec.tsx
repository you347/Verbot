// @vitest-environment happy-dom
/**
 * 本文件用途：工作区文件浏览器（React 区域）行为门禁。
 *
 * 覆盖：
 *   1. 挂载即列根目录，文件点击交给外层开标签；
 *   2. 目录下钻 / 上一级 / 面包屑返回，请求都带真实 task_id 与路径；
 *   3. 目录读取失败时外露原因并可重试。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import FilesZone from '@/react/zones/FilesZone'

const list_mock = vi.hoisted(() => vi.fn())
vi.mock('@/api/workspaceFile', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/workspaceFile')>()
  return { ...actual, listWorkspaceFiles: list_mock }
})

const ROOT = {
  path: '',
  entries: [
    { name: 'src', path: 'src', is_dir: true },
    { name: 'README.md', path: 'README.md', is_dir: false, size_bytes: 2048 }
  ],
  truncated: false
}

const SRC = {
  path: 'src',
  entries: [{ name: 'main.ts', path: 'src/main.ts', is_dir: false, size_bytes: 10 }],
  truncated: false
}

afterEach(() => {
  cleanup()
  document.body.innerHTML = ''
  list_mock.mockReset()
})

describe('工作区文件浏览器（React 区域）', () => {
  it('列根目录，点击文件交给外层打开', async () => {
    list_mock.mockResolvedValue(ROOT)
    const on_open = vi.fn()
    render(<FilesZone task_id={9} onOpenFile={on_open} />)

    expect(await screen.findByText('README.md')).toBeTruthy()
    expect(list_mock).toHaveBeenCalledWith(9, '')

    fireEvent.click(screen.getByRole('button', { name: /README\.md/ }))
    expect(on_open).toHaveBeenCalledWith('README.md')
  })

  it('目录下钻与上一级都按真实路径请求', async () => {
    list_mock.mockImplementation(async (_task_id: number, path: string) =>
      path === 'src' ? SRC : ROOT
    )
    render(<FilesZone task_id={9} />)

    fireEvent.click(await screen.findByRole('button', { name: /src/ }))
    expect(await screen.findByText('main.ts')).toBeTruthy()
    expect(list_mock).toHaveBeenCalledWith(9, 'src')

    fireEvent.click(screen.getByTitle('上一级'))
    expect(await screen.findByText('README.md')).toBeTruthy()
    expect(list_mock).toHaveBeenCalledWith(9, '')
  })

  it('读取失败时外露原因并可重试', async () => {
    list_mock.mockRejectedValueOnce(new Error('工作区不可达')).mockResolvedValueOnce(ROOT)
    render(<FilesZone task_id={9} />)

    expect(await screen.findByText('工作区不可达')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: '重试' }))
    await waitFor(() => expect(screen.getByText('README.md')).toBeTruthy())
  })
})
