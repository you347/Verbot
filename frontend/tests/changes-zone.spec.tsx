// @vitest-environment happy-dom
/**
 * 本文件用途：变更证据面板（React 区域）行为门禁。
 *
 * 覆盖：
 *   1. snapshot：默认选最新 checkpoint 拉详情，点旧 checkpoint 重新拉取；
 *   2. 点文件按 path 下钻，二进制只显示摘要不渲染 Diff；
 *   3. steps 降级：明确说明只有触碰记录，不伪造 Diff；
 *   4. 503（50001）：外露不可达原因，重试成功后切回正常态。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { ApiError } from '@/api/request'
import ChangesZone from '@/react/zones/ChangesZone'
import type { TaskChangeSet, TaskChangesSummary } from '@/api/changeEvidence'

const changes_mock = vi.hoisted(() => ({
  getTaskChanges: vi.fn(),
  getTaskChangeSet: vi.fn()
}))

vi.mock('@/api/changeEvidence', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/changeEvidence')>()
  return { ...actual, ...changes_mock }
})

const TASK_ID = 42
const NEW_CP = 'cp_20261208abcd'
const OLD_CP = 'cp_20261207wxyz'

function snapshot_summary(): TaskChangesSummary {
  return {
    task_id: TASK_ID,
    available: true,
    diff_available: true,
    source: 'snapshot',
    snapshot_enabled: true,
    reason_code: null,
    checkpoints: [
      {
        checkpoint_id: OLD_CP,
        created_at: '2026-12-07T09:00:00',
        status: 'partial',
        file_count: 1,
        change_counts: { added: 0, modified: 1, deleted: 0, unchanged: 0 },
        reverted_at: null,
        diff_available: true
      },
      {
        checkpoint_id: NEW_CP,
        created_at: '2026-12-08T10:20:00',
        status: 'completed',
        file_count: 2,
        change_counts: { added: 1, modified: 1, deleted: 0, unchanged: 0 },
        reverted_at: null,
        diff_available: true
      }
    ],
    touched_files: [],
    truncated: false
  }
}

function change_set(checkpoint_id = NEW_CP): TaskChangeSet {
  return {
    task_id: TASK_ID,
    checkpoint_id,
    created_at: '2026-12-08T10:20:00',
    files: [
      {
        path: 'src/api/user.ts',
        change_type: 'modified',
        binary: false,
        before_size: 120,
        after_size: 160,
        additions: 4,
        deletions: 1,
        diff: '@@ -1,2 +1,4 @@\n-export const a = 1\n+export const a = 2\n',
        diff_truncated: false
      },
      {
        path: 'assets/logo.png',
        change_type: 'added',
        binary: true,
        before_size: 0,
        after_size: 20480,
        additions: 0,
        deletions: 0,
        diff: 'Binary files differ: 0 → 20480 B',
        diff_truncated: false
      }
    ],
    diff: '@@ -1,2 +1,4 @@\n-export const a = 1\n+export const a = 2\n',
    truncated: false
  }
}

const STEPS_SUMMARY: TaskChangesSummary = {
  task_id: TASK_ID,
  available: true,
  diff_available: false,
  source: 'steps',
  snapshot_enabled: true,
  reason_code: 'no_checkpoint',
  checkpoints: [],
  touched_files: [
    { path: 'src/api/user.ts', tool: 'file_edit', step_order: 2, status: 'done', evidence: 'step' }
  ],
  truncated: false
}

const NONE_SUMMARY: TaskChangesSummary = {
  task_id: TASK_ID,
  available: false,
  diff_available: false,
  source: 'none',
  snapshot_enabled: false,
  reason_code: 'snapshot_disabled',
  checkpoints: [],
  touched_files: [],
  truncated: false
}

afterEach(() => {
  cleanup()
  document.body.innerHTML = ''
  changes_mock.getTaskChanges.mockReset()
  changes_mock.getTaskChangeSet.mockReset()
})

describe('变更证据面板（React 区域）', () => {
  it('snapshot 默认选最新 checkpoint，点文件下钻后二进制只显示摘要', async () => {
    changes_mock.getTaskChanges.mockResolvedValue(snapshot_summary())
    changes_mock.getTaskChangeSet.mockImplementation(async (_task: number, cp: string, query: { path?: string }) => {
      const set = change_set(cp)
      if (!query?.path) return set
      return { ...set, files: set.files.filter((file) => file.path === query.path) }
    })

    render(<ChangesZone task_id={TASK_ID} />)

    // 默认选中最新 checkpoint 并拉聚合详情
    await waitFor(() =>
      expect(changes_mock.getTaskChangeSet).toHaveBeenCalledWith(TASK_ID, NEW_CP, {
        contextLines: 3
      })
    )
    expect(await screen.findByText('src/api/user.ts')).toBeTruthy()
    expect(document.querySelector('[data-change-state="snapshot"]')).toBeTruthy()

    // 点旧 checkpoint → 以旧 id 重新拉取
    fireEvent.click(document.querySelector(`[data-change-checkpoint="${OLD_CP}"]`) as HTMLElement)
    await waitFor(() =>
      expect(changes_mock.getTaskChangeSet).toHaveBeenCalledWith(TASK_ID, OLD_CP, {
        contextLines: 3
      })
    )

    // 二进制文件：只显示摘要
    fireEvent.click(document.querySelector('[data-change-file="assets/logo.png"]') as HTMLElement)
    expect(await screen.findByText('二进制文件，仅显示摘要')).toBeTruthy()
    expect(document.querySelector('[data-change-binary]')).toBeTruthy()
  })

  it('steps 降级明确说明没有 Diff，并列出触碰文件', async () => {
    changes_mock.getTaskChanges.mockResolvedValue(STEPS_SUMMARY)
    render(<ChangesZone task_id={TASK_ID} />)

    expect(await screen.findByText(/仅记录触碰文件，未启用工作区快照/)).toBeTruthy()
    expect(screen.getByText('src/api/user.ts')).toBeTruthy()
    expect(document.querySelector('[data-change-diff]')).toBeNull()
    expect(changes_mock.getTaskChangeSet).not.toHaveBeenCalled()
  })

  it('none 空态按 reason_code 说明原因', async () => {
    changes_mock.getTaskChanges.mockResolvedValue(NONE_SUMMARY)
    render(<ChangesZone task_id={TASK_ID} />)

    expect(await screen.findByText('本次任务没有变更证据')).toBeTruthy()
    expect(screen.getByText(/工作区快照未启用/)).toBeTruthy()
  })

  it('503 外露不可达原因，重试成功后切回 snapshot', async () => {
    changes_mock.getTaskChanges
      .mockRejectedValueOnce(new ApiError(50001, '快照服务不可达'))
      .mockResolvedValueOnce(snapshot_summary())
    changes_mock.getTaskChangeSet.mockResolvedValue(change_set())

    render(<ChangesZone task_id={TASK_ID} />)
    expect(await screen.findByText('变更证据暂不可用')).toBeTruthy()
    expect(screen.getByText(/快照证据服务（Python）当前不可达/)).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: '重试' }))
    await waitFor(() =>
      expect(document.querySelector('[data-change-state="snapshot"]')).toBeTruthy()
    )
  })
})
