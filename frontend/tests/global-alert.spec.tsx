// @vitest-environment happy-dom
/**
 * 本文件用途：全局产品提示（beUI Alert）门禁。
 * 覆盖：
 *   1. ElMessage 兼容壳把成功/失败消息推进右上角 Alert 队列；
 *   2. 关闭按钮可移除提示；同标题去重；
 *   3. 401 使用常驻「登录已过期」提示并带重新登录动作；
 *   4. AutoImport 把全项目 ElMessage 指到本地桥，而不是 element-plus。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import AlertHost from '@/react/ui/AlertHost'
import {
  alert_session_expired,
  clear_alerts,
  ElMessage,
  push_alert
} from '@/ui/message'

afterEach(() => {
  cleanup()
  clear_alerts()
})

describe('全局 beUI Alert', () => {
  it('ElMessage.error 推进右上角 Alert，并可关闭', async () => {
    render(<AlertHost />)
    ElMessage.error('登录失败：密码错误')

    expect(await screen.findByText('登录失败：密码错误')).toBeTruthy()
    fireEvent.click(screen.getByLabelText('关闭提示'))
    await waitFor(() => {
      expect(screen.queryByText('登录失败：密码错误')).toBeNull()
    })
  })

  it('同标题同类型的可见提示去重', async () => {
    render(<AlertHost />)
    ElMessage.warning('网络不稳定')
    ElMessage.warning('网络不稳定')

    await waitFor(() => {
      expect(screen.getAllByText('网络不稳定')).toHaveLength(1)
    })
  })

  it('401 常驻提示带「重新登录」动作', async () => {
    render(<AlertHost />)
    alert_session_expired()

    expect(await screen.findByText('登录已过期')).toBeTruthy()
    expect(screen.getByText('重新登录')).toBeTruthy()
  })

  it('自动消失后整条提示从 DOM 移除，不留下空壳节点', async () => {
    render(<AlertHost />)
    push_alert({ kind: 'info', title: '自动消失', duration: 40 })
    expect(await screen.findByText('自动消失')).toBeTruthy()
    await waitFor(() => {
      expect(screen.queryByText('自动消失')).toBeNull()
      expect(document.querySelector('[data-alert-id]')).toBeNull()
    })
  })

  it('队列上限为 4，超出时丢弃最旧一条', async () => {
    render(<AlertHost />)
    for (let i = 1; i <= 5; i++) push_alert({ kind: 'info', title: `提示 ${i}` })

    await waitFor(() => {
      expect(screen.queryByText('提示 1')).toBeNull()
      expect(screen.getByText('提示 5')).toBeTruthy()
    })
  })
})

describe('ElMessage 迁移门禁', () => {
  it('AutoImport 把 ElMessage 指向 @/ui/message', () => {
    const source = readFileSync(resolve(process.cwd(), 'vite.config.ts'), 'utf8')
    expect(source).toContain("'@/ui/message': ['ElMessage']")
    // AutoImport 不再用 ElementPlusResolver；Components 仍保留一个（普通组件按需注册）
    expect(source.match(/resolvers: \[ElementPlusResolver\(\)\]/g) ?? []).toHaveLength(1)
  })
})
