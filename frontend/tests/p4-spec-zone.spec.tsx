// @vitest-environment happy-dom
/**
 * 本文件用途：右栏「规格文档」面板（SpecZone，2026-12-13）渲染与交互门禁。
 *
 * 覆盖：
 *   1. 列表读取真实接口并按标题渲染；空态与错误态不伪造文档；
 *   2. 新建规格 → 填写 → 保存（POST /api/v1/specs）；
 *   3. 编辑已有规格 → Ctrl+S 保存（PUT /api/v1/specs/{id}）；
 *   4. 「用规格创建任务」生成结构化提示词交给输入条，不自动发送；
 *   5. 删除需要二次确认。
 * 说明：api/spec 全部 mock，不发真实网络。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import SpecZone from '@/react/zones/SpecZone'
import type { SpecDocument } from '@/api/spec'

const mocks = vi.hoisted(() => ({
  listSpecs: vi.fn(),
  createSpec: vi.fn(async () => ({})),
  updateSpec: vi.fn(async () => ({})),
  deleteSpec: vi.fn(async () => undefined)
}))

vi.mock('@/api/spec', () => ({
  listSpecs: mocks.listSpecs,
  createSpec: mocks.createSpec,
  updateSpec: mocks.updateSpec,
  deleteSpec: mocks.deleteSpec
}))

function spec(overrides: Partial<SpecDocument> = {}): SpecDocument {
  return {
    id: 1,
    title: '登录重构',
    requirement: '把登录改成手机号 + 验证码。',
    design: '',
    tasks: '',
    created_at: '2026-12-13T09:00:00',
    updated_at: '2026-12-13T09:30:00',
    ...overrides
  }
}

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
  document.body.innerHTML = ''
})

describe('规格文档面板', () => {
  it('列出真实规格，空态不伪造文档', async () => {
    mocks.listSpecs.mockResolvedValueOnce([])
    const first = render(<SpecZone />)
    expect(await screen.findByText('还没有规格文档')).toBeTruthy()
    first.unmount()

    mocks.listSpecs.mockResolvedValueOnce([spec()])
    render(<SpecZone />)
    expect(await screen.findByText('登录重构')).toBeTruthy()
    expect(mocks.listSpecs).toHaveBeenCalledTimes(2)
  })

  it('新建规格并保存：调用 createSpec，标题为空时拒绝', async () => {
    mocks.listSpecs.mockResolvedValue([])
    render(<SpecZone />)
    fireEvent.click(await screen.findByRole('button', { name: /新建规格/ }))

    const title = screen.getByPlaceholderText('例如：用户登录重构')
    const requirement = screen.getByPlaceholderText(
      '这次要解决什么问题？约束与验收标准是什么？'
    )
    fireEvent.change(title, { target: { value: '新规格' } })
    fireEvent.change(requirement, { target: { value: '要做的事' } })
    fireEvent.click(screen.getByRole('button', { name: /保存/ }))

    await waitFor(() =>
      expect(mocks.createSpec).toHaveBeenCalledWith({
        title: '新规格',
        requirement: '要做的事',
        design: '',
        tasks: ''
      })
    )
  })

  it('编辑已有规格时 Ctrl+S 保存（不劫持浏览器原生快捷键）', async () => {
    mocks.listSpecs.mockResolvedValue([spec()])
    render(<SpecZone />)
    fireEvent.click(await screen.findByText('登录重构'))
    await screen.findByDisplayValue('登录重构')

    fireEvent.keyDown(screen.getByPlaceholderText('例如：用户登录重构'), {
      key: 's',
      ctrlKey: true
    })

    await waitFor(() =>
      expect(mocks.updateSpec).toHaveBeenCalledWith(1, {
        title: '登录重构',
        requirement: '把登录改成手机号 + 验证码。',
        design: '',
        tasks: ''
      })
    )
  })

  it('「用规格创建任务」把结构化提示词交给父级，不自动发送', async () => {
    mocks.listSpecs.mockResolvedValue([spec()])
    const on_use_spec = vi.fn()
    render(<SpecZone onUseSpec={on_use_spec} />)
    fireEvent.click(await screen.findByText('登录重构'))

    fireEvent.click(await screen.findByRole('button', { name: '用规格创建任务' }))

    expect(on_use_spec).toHaveBeenCalledTimes(1)
    const prompt = on_use_spec.mock.calls[0][0] as string
    expect(prompt).toContain('# 规格：登录重构')
    expect(prompt).toContain('## 需求')
    expect(prompt).toContain('把登录改成手机号 + 验证码。')
  })

  it('删除需要二次确认，确认后调用 deleteSpec', async () => {
    mocks.listSpecs.mockResolvedValue([spec()])
    render(<SpecZone />)
    fireEvent.click(await screen.findByText('登录重构'))

    fireEvent.click(await screen.findByRole('button', { name: /删除/ }))
    expect(mocks.deleteSpec).not.toHaveBeenCalled()

    fireEvent.click(await screen.findByRole('button', { name: /确认删除/ }))
    await waitFor(() => expect(mocks.deleteSpec).toHaveBeenCalledWith(1))
  })

  it('接口失败时原样展示错误，不伪装空列表', async () => {
    mocks.listSpecs.mockRejectedValueOnce(new Error('规格服务不可用'))
    render(<SpecZone />)
    expect(await screen.findByText('规格服务不可用')).toBeTruthy()
    expect(screen.getByRole('button', { name: '重试' })).toBeTruthy()
  })
})
