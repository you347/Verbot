/**
 * P1-A 变更概览映射门禁（changeMapping）：
 * snapshot 真实计数 / 快照详情失败降级 / steps 仅触碰不伪造计数 / 读取失败可重试。
 */
import { beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  getTaskChanges: vi.fn(),
  getTaskChangeSet: vi.fn()
}))

vi.mock('@/api/changeEvidence', () => ({
  getTaskChanges: mocks.getTaskChanges,
  getTaskChangeSet: mocks.getTaskChangeSet
}))

import {
  clear_task_change_artifacts_cache,
  load_task_change_artifacts,
  load_task_change_overview
} from '@/react/chat/changeMapping'

function summary(over: Record<string, unknown> = {}) {
  return {
    task_id: 7,
    available: true,
    diff_available: true,
    source: 'snapshot',
    snapshot_enabled: true,
    reason_code: null,
    checkpoints: [
      {
        checkpoint_id: 'cp_12345678',
        created_at: '2026-12-22T10:01:00.000+08:00',
        status: 'completed',
        file_count: 3,
        change_counts: { added: 1, modified: 2, deleted: 0, unchanged: 5 },
        diff_available: true,
        reverted_at: null
      }
    ],
    touched_files: [],
    truncated: false,
    ...over
  }
}

function change_file(path: string, change_type: 'added' | 'modified' | 'deleted') {
  return {
    path,
    change_type,
    binary: false,
    before_size: 10,
    after_size: 20,
    additions: change_type === 'added' ? 20 : 4,
    deletions: change_type === 'deleted' ? 10 : 1,
    diff: '--- a\n+++ b\n@@ -1 +1 @@\n-a\n+b\n',
    diff_truncated: false
  }
}

beforeEach(() => {
  clear_task_change_artifacts_cache()
  mocks.getTaskChanges.mockReset()
  mocks.getTaskChangeSet.mockReset()
})

describe('P1-A changeMapping 变更概览', () => {
  it('snapshot：保留真实计数与文件类型，产物映射用真实增删行', async () => {
    mocks.getTaskChanges.mockResolvedValue(summary())
    mocks.getTaskChangeSet.mockResolvedValue({
      task_id: 7,
      checkpoint_id: 'cp_12345678',
      created_at: '2026-12-22T10:01:00.000+08:00',
      files: [
        change_file('src/a.ts', 'modified'),
        change_file('src/b.ts', 'modified'),
        change_file('src/new.ts', 'added')
      ],
      diff: '',
      truncated: false
    })

    const overview = await load_task_change_overview(7)
    expect(overview.available).toBe(true)
    expect(overview.source).toBe('snapshot')
    expect(overview.files_evidence).toBe('snapshot')
    expect(overview.counts).toEqual({ added: 1, modified: 2, deleted: 0 })
    expect(overview.files.map((f) => `${f.change_type}:${f.path}`)).toEqual([
      'modified:src/a.ts',
      'modified:src/b.ts',
      'added:src/new.ts'
    ])
    expect(overview.detail_error).toBe(false)

    const artifacts = await load_task_change_artifacts(7)
    expect(artifacts).toEqual([
      { path: 'src/a.ts', added: 4, removed: 1 },
      { path: 'src/b.ts', added: 4, removed: 1 },
      { path: 'src/new.ts', added: 20, removed: 1 }
    ])
    // 同任务复用缓存：不重复请求
    await load_task_change_overview(7)
    expect(mocks.getTaskChanges).toHaveBeenCalledTimes(1)
  })

  it('多 checkpoint 聚合：历史轮次修改（sample-notes 修改）与最新新增（report 新增）都保留', async () => {
    mocks.getTaskChanges.mockResolvedValue(
      summary({
        checkpoints: [
          {
            checkpoint_id: 'cp_latest_added',
            created_at: '2026-12-22T06:16:29Z',
            status: 'completed',
            file_count: 1,
            change_counts: { added: 1, modified: 0, deleted: 0, unchanged: 0 },
            diff_available: true,
            reverted_at: null
          },
          {
            checkpoint_id: 'cp_edit_2',
            created_at: '2026-12-22T06:16:26Z',
            status: 'completed',
            file_count: 1,
            change_counts: { added: 0, modified: 1, deleted: 0, unchanged: 0 },
            diff_available: true,
            reverted_at: null
          },
          {
            checkpoint_id: 'cp_edit_1',
            created_at: '2026-12-22T06:16:25Z',
            status: 'completed',
            file_count: 1,
            change_counts: { added: 0, modified: 1, deleted: 0, unchanged: 0 },
            diff_available: true,
            reverted_at: null
          }
        ]
      })
    )
    mocks.getTaskChangeSet.mockImplementation(async (_taskId: number, checkpointId: string) => {
      if (checkpointId === 'cp_latest_added') {
        return {
          task_id: 7,
          checkpoint_id: checkpointId,
          created_at: '2026-12-22T06:16:29Z',
          files: [change_file('report.md', 'added')],
          diff: '',
          truncated: false
        }
      }
      return {
        task_id: 7,
        checkpoint_id: checkpointId,
        created_at: '2026-12-22T06:16:25Z',
        files: [change_file('sample-notes.md', 'modified')],
        diff: '',
        truncated: false
      }
    })

    const overview = await load_task_change_overview(7)
    expect(overview.source).toBe('snapshot')
    expect(overview.files_evidence).toBe('snapshot')
    expect(overview.counts).toEqual({ added: 1, modified: 1, deleted: 0 })
    expect(overview.total).toBe(2)
    expect(overview.files.map((f) => `${f.change_type}:${f.path}`).sort()).toEqual([
      'added:report.md',
      'modified:sample-notes.md'
    ])
    expect(overview.detail_error).toBe(false)
  })

  it('快照详情失败但有触碰记录：降级 steps，counts 为 null（不伪造修改数）', async () => {
    mocks.getTaskChanges.mockResolvedValue(
      summary({
        source: 'snapshot',
        touched_files: [
          { path: 'src/a.ts', tool: 'file_write', step_order: 2, status: 'done', evidence: 'step' },
          { path: 'src/bad.ts', tool: 'file_write', step_order: 3, status: 'failed', evidence: 'step' }
        ]
      })
    )
    mocks.getTaskChangeSet.mockRejectedValue(new Error('snapshot service 503'))

    const overview = await load_task_change_overview(7)
    expect(overview.source).toBe('steps')
    expect(overview.files_evidence).toBe('step')
    expect(overview.counts).toBeNull()
    expect(overview.detail_error).toBe(true)
    expect(overview.total).toBe(2)
    expect(overview.files.every((f) => f.additions === null && f.deletions === null)).toBe(true)

    const artifacts = await load_task_change_artifacts(7)
    expect(artifacts).toEqual([{ path: 'src/a.ts', added: 0, removed: 0 }])
  })

  it('快照详情失败且无触碰记录：保留 checkpoint 真实计数并标记 detail_error', async () => {
    mocks.getTaskChanges.mockResolvedValue(summary())
    mocks.getTaskChangeSet.mockRejectedValue(new Error('network'))

    const overview = await load_task_change_overview(7)
    expect(overview.source).toBe('snapshot')
    expect(overview.files_evidence).toBe('none')
    expect(overview.detail_error).toBe(true)
    expect(overview.counts).toEqual({ added: 1, modified: 2, deleted: 0 })
    expect(overview.total).toBe(3)
    expect(await load_task_change_artifacts(7)).toEqual([])
  })

  it('无变更证据：available=false 保留真实 reason_code', async () => {
    mocks.getTaskChanges.mockResolvedValue({
      task_id: 7,
      available: false,
      diff_available: false,
      source: 'steps',
      snapshot_enabled: false,
      reason_code: 'snapshot_disabled',
      checkpoints: [],
      touched_files: [],
      truncated: false
    })
    const overview = await load_task_change_overview(7)
    expect(overview.available).toBe(false)
    expect(overview.source).toBe('steps')
    expect(overview.reason_code).toBe('snapshot_disabled')
    expect(await load_task_change_artifacts(7)).toEqual([])
  })

  it('接口失败清除缓存：下次可重试成功', async () => {
    mocks.getTaskChanges.mockRejectedValueOnce(new Error('temporary'))
    await expect(load_task_change_overview(7)).rejects.toThrow('temporary')
    mocks.getTaskChanges.mockResolvedValue(
      summary({
        checkpoints: [],
        source: 'steps',
        touched_files: [
          { path: 'x.ts', tool: 'file_edit', step_order: 1, status: 'done', evidence: 'step' }
        ]
      })
    )
    const retry = await load_task_change_overview(7)
    expect(retry.source).toBe('steps')
    expect(retry.total).toBe(1)
    expect(mocks.getTaskChanges).toHaveBeenCalledTimes(2)
  })
})
