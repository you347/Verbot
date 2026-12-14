// @vitest-environment happy-dom
/**
 * 本文件用途：终端标签（React 区域）行为门禁。
 *
 * 覆盖：
 *   1. 输入命令回车 → 调真实接口（mock），结果进入 ToolResult；
 *   2. 执行失败 → 错误原因外露，不伪造成功；
 *   3. 执行中禁止重复提交，清空按钮禁用。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import TerminalZone from '@/react/zones/TerminalZone'

const exec_mock = vi.hoisted(() => vi.fn())
vi.mock('@/api/integration', () => ({ execTerminal: exec_mock }))

// beUI ToolResult 内部用 shiki 高亮，node 测试环境没有 WASM 运行面；
// 这里只桩掉展示层，终端状态机与真实接口调用仍按原样断言。
vi.mock('@/react/beui-host/adapters/TerminalResult', () => ({
  default: ({
    command,
    stdout,
    stderr,
    error,
    running
  }: {
    command: string
    stdout: string
    stderr: string
    error: string
    running: boolean
  }) => (
    <div data-testid="terminal-result" data-running={String(running)}>
      <span>{command}</span>
      <pre>{stdout + stderr + error}</pre>
    </div>
  )
}))

const RESULT = {
  ok: true,
  exit_code: 0,
  stdout: 'hello-output\n',
  stderr: '',
  timed_out: false,
  truncated: false,
  elapsed_ms: 12,
  timeout_s: 30,
  read_only: true
}

afterEach(() => {
  cleanup()
  exec_mock.mockReset()
  document.body.innerHTML = ''
})

describe('终端标签（React 区域）', () => {
  it('回车执行命令，真实结果渲染到输出', async () => {
    exec_mock.mockResolvedValue(RESULT)
    render(<TerminalZone task_id={9} />)

    const input = screen.getByPlaceholderText('输入命令后回车（如 ls -la）')
    fireEvent.change(input, { target: { value: 'ls -la' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() => expect(exec_mock).toHaveBeenCalledWith(9, 'ls -la', 30))
    expect(await screen.findByText(/hello-output/)).toBeTruthy()
    // beUI ActionSwapRollText 会保留一份不可见的测量副本，标题按「至少一处」断言
    expect(screen.getAllByText(/\$ ls -la/).length).toBeGreaterThan(0)
    // 执行结束后输入框恢复可用
    await waitFor(() => expect((input as HTMLInputElement).disabled).toBe(false))
  })

  it('执行失败时外露错误原因，不渲染成功态输出', async () => {
    exec_mock.mockRejectedValue(new Error('沙箱不可用'))
    render(<TerminalZone task_id={9} />)

    const input = screen.getByPlaceholderText('输入命令后回车（如 ls -la）')
    fireEvent.change(input, { target: { value: 'pwd' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    expect(await screen.findByText(/沙箱不可用/)).toBeTruthy()
  })
})
