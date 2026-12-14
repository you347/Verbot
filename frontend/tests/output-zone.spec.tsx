// @vitest-environment happy-dom
/**
 * 本文件用途：产出预览（React 区域）行为门禁。
 *
 * 覆盖：
 *   1. 文本产出走 content 接口并交给 CodeBlock（展示层用桩，避免 shiki WASM）；
 *   2. 图片产出走 blob → object URL，卸载时 revoke；
 *   3. HTML 产出下载后按文本解码写入 srcdoc；
 *   4. docx 结构化预览渲染段落与表格；
 *   5. 文本接口失败时外露原因。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import OutputZone from '@/react/zones/OutputZone'
import type { OutputItem } from '@/api/resource'

const res_mock = vi.hoisted(() => ({
  getOutputContent: vi.fn(),
  getOutputPreview: vi.fn(),
  download_blob: vi.fn()
}))

vi.mock('@/api/resource', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/resource')>()
  return { ...actual, ...res_mock }
})

// beUI CodeBlock 内部用 shiki，node 测试环境没有 WASM 运行面；只桩展示层
vi.mock('@/react/beui-host/adapters/FileCode', () => ({
  default: ({ code, filename }: { code: string; filename: string }) => (
    <pre data-testid="file-code" data-filename={filename}>
      {code}
    </pre>
  )
}))

const BASE = {
  agent_id: 1,
  task_id: 9,
  file_path: '',
  is_deleted: false,
  created_at: '2026-12-10T10:00:00'
}

const TEXT: OutputItem = { ...BASE, id: 42, file_name: '报告.md', file_type: 'md' }
const IMAGE: OutputItem = { ...BASE, id: 43, file_name: '图.png', file_type: 'png' }
const HTML: OutputItem = { ...BASE, id: 44, file_name: 'page.html', file_type: 'html' }
const DOCX: OutputItem = { ...BASE, id: 45, file_name: '文档.docx', file_type: 'docx' }

const LIMITS = {
  max_blocks: 200,
  max_table_rows: 50,
  max_table_cols: 20,
  max_sheets: 5,
  max_sheet_rows: 100,
  max_sheet_cols: 20,
  max_cell_chars: 200
}

const original_create = URL.createObjectURL
const original_revoke = URL.revokeObjectURL

afterEach(() => {
  cleanup()
  document.body.innerHTML = ''
  URL.createObjectURL = original_create
  URL.revokeObjectURL = original_revoke
  res_mock.getOutputContent.mockReset()
  res_mock.getOutputPreview.mockReset()
  res_mock.download_blob.mockReset()
})

describe('产出预览（React 区域）', () => {
  it('文本产出走 content 接口，下载按钮回传产出', async () => {
    res_mock.getOutputContent.mockResolvedValue({
      path: '',
      name: '报告.md',
      size_bytes: 10,
      content: '# 标题',
      truncated: false,
      binary: false
    })
    const on_download = vi.fn()
    render(<OutputZone output={TEXT} onDownload={on_download} />)

    const code = await screen.findByTestId('file-code')
    expect(code.textContent).toBe('# 标题')
    expect(res_mock.getOutputContent).toHaveBeenCalledWith(42)

    fireEvent.click(screen.getByRole('button', { name: '下载' }))
    expect(on_download).toHaveBeenCalledWith(TEXT)
  })

  it('图片产出 blob → object URL，卸载时 revoke', async () => {
    const create_url = vi.fn(() => 'blob:mock-image')
    const revoke_url = vi.fn()
    URL.createObjectURL = create_url as unknown as typeof URL.createObjectURL
    URL.revokeObjectURL = revoke_url as unknown as typeof URL.revokeObjectURL
    res_mock.download_blob.mockResolvedValue(new Blob(['x']))

    const view = render(<OutputZone output={IMAGE} />)
    await waitFor(() => expect(screen.getByRole('img')).toBeTruthy())
    expect(screen.getByRole('img').getAttribute('src')).toBe('blob:mock-image')

    view.unmount()
    expect(revoke_url).toHaveBeenCalledWith('blob:mock-image')
  })

  it('HTML 产出下载后按文本解码写入 srcdoc', async () => {
    res_mock.download_blob.mockResolvedValue(new Blob(['<h1>hi</h1>']))
    render(<OutputZone output={HTML} />)

    await waitFor(() => {
      const frame = document.querySelector('iframe[title="HTML 预览"]')
      expect(frame?.getAttribute('srcdoc')).toBe('<h1>hi</h1>')
    })
  })

  it('docx 结构化预览渲染段落与表格', async () => {
    res_mock.getOutputPreview.mockResolvedValue({
      id: 45,
      file_name: '文档.docx',
      file_type: 'docx',
      kind: 'docx',
      source: 'live',
      from_snapshot: false,
      size_bytes: 10,
      truncated: false,
      limits: LIMITS,
      docx: {
        blocks: [
          { type: 'paragraph', text: '正文段落', style: 'Heading1' },
          { type: 'table', rows: [['A', 'B']] }
        ],
        truncated: false
      }
    })
    render(<OutputZone output={DOCX} />)

    expect(await screen.findByText('正文段落')).toBeTruthy()
    expect(screen.getByText('A')).toBeTruthy()
    expect(screen.getByText('B')).toBeTruthy()
  })

  it('文本接口失败时外露原因', async () => {
    res_mock.getOutputContent.mockRejectedValue(new Error('该文件不支持文本预览'))
    render(<OutputZone output={TEXT} />)
    expect(await screen.findByText('该文件不支持文本预览')).toBeTruthy()
  })
})
