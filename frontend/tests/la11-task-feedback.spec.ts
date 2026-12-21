// @vitest-environment happy-dom
/**
 * LA-11 / D1 前端门禁：任务完成处的显式「有用 / 没用」评价。
 *
 * 覆盖：
 *   1. 已完成任务显示反馈按钮；执行中任务不显示；
 *   2. 点击「有用」调用 submitTaskFeedback(task_id, true)，成功后展示影响条数并禁用重复点击；
 *   3. 开关关闭（disabled）时给出说明且不锁定按钮；
 *   4. 未召回（no_recall）给出说明。
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick, type App } from 'vue'
import { createPinia, setActivePinia } from 'pinia'
import TaskCard from '@/components/workbench/TaskCard.vue'

const mocks = vi.hoisted(() => ({
  submitTaskFeedback: vi.fn(),
  message_success: vi.fn(),
  message_error: vi.fn()
}))

vi.mock('@/api/task', () => ({
  submitTaskFeedback: mocks.submitTaskFeedback
}))

vi.mock('@/ui/message', () => ({
  ElMessage: {
    success: mocks.message_success,
    error: mocks.message_error,
    warning: vi.fn()
  }
}))

const apps: App[] = []

function mount_card(status: string): HTMLElement {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(TaskCard, {
    task_id: 9,
    round: 1,
    task: { id: 9, title: '整理周报', status, created_at: '2026-12-21T10:00:00' }
  })
  app.use(createPinia())
  app.mount(host)
  apps.push(app)
  return host
}

async function flush(): Promise<void> {
  await nextTick()
  await Promise.resolve()
  await nextTick()
}

beforeEach(() => {
  setActivePinia(createPinia())
  mocks.submitTaskFeedback.mockReset()
  mocks.message_success.mockReset()
  mocks.message_error.mockReset()
})

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount()
  document.body.innerHTML = ''
})

describe('LA-11 任务显式评价', () => {
  it('仅已完成任务显示反馈入口', async () => {
    const running = mount_card('executing')
    await flush()
    expect(running.querySelector('[data-se-task-feedback]')).toBeNull()

    const done = mount_card('done')
    await flush()
    expect(done.querySelector('[data-se-task-feedback]')).not.toBeNull()
    expect(done.querySelector('[data-se-feedback="useful"]')?.textContent).toContain('有用')
    expect(done.querySelector('[data-se-feedback="not_useful"]')?.textContent).toContain('没用')
  })

  it('点击有用：提交 true，展示影响条数并禁用重复点击', async () => {
    mocks.submitTaskFeedback.mockResolvedValue({
      task_id: 9,
      signal: 'explicit_positive',
      applied: 2,
      private_count: 2,
      shared_count: 0,
      duplicate: false,
      disabled: false,
      no_recall: false
    })
    const host = mount_card('done')
    await flush()

    ;(host.querySelector('[data-se-feedback="useful"]') as HTMLButtonElement).click()
    await flush()

    expect(mocks.submitTaskFeedback).toHaveBeenCalledTimes(1)
    expect(mocks.submitTaskFeedback).toHaveBeenCalledWith(9, true)
    expect(host.textContent).toContain('影响 2 条记忆')
    const useful = host.querySelector('[data-se-feedback="useful"]') as HTMLButtonElement
    const notUseful = host.querySelector('[data-se-feedback="not_useful"]') as HTMLButtonElement
    expect(useful.disabled).toBe(true)
    expect(notUseful.disabled).toBe(true)
    expect(mocks.message_success).toHaveBeenCalled()
  })

  it('开关关闭 / 未召回：提示说明且不锁定按钮', async () => {
    mocks.submitTaskFeedback.mockResolvedValueOnce({
      task_id: 9,
      signal: '',
      applied: 0,
      private_count: 0,
      shared_count: 0,
      duplicate: false,
      disabled: true,
      no_recall: false
    })
    const host = mount_card('done')
    await flush()
    ;(host.querySelector('[data-se-feedback="not_useful"]') as HTMLButtonElement).click()
    await flush()
    expect(host.textContent).toContain('学习反馈未开启')
    expect(
      (host.querySelector('[data-se-feedback="not_useful"]') as HTMLButtonElement).disabled
    ).toBe(false)

    mocks.submitTaskFeedback.mockResolvedValueOnce({
      task_id: 9,
      signal: 'explicit_negative',
      applied: 0,
      private_count: 0,
      shared_count: 0,
      duplicate: false,
      disabled: false,
      no_recall: true
    })
    ;(host.querySelector('[data-se-feedback="not_useful"]') as HTMLButtonElement).click()
    await flush()
    expect(host.textContent).toContain('未召回记忆')
  })
})
