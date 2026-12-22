// @vitest-environment happy-dom
/**
 * P1-B 文件变更审查门禁：
 *   1. 纯模型：排序（删除→修改→新增→无法确认）、写入状态区分、来源工具调用、差异可用性；
 *   2. 不伪造：steps 降级无 diff / 无计数 / failed 与 unconfirmed 区分；
 *   3. 组件：行渲染、四类动作上抛、无差异/无来源禁用；
 *   4. 接线：摘要组件 / ConversationPanel / Dashboard 目录打开。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createApp, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { TaskChangeOverview } from '@/react/chat/changeMapping'
import type { WorkbenchStep } from '@/components/workbench/types'
import {
  build_file_change_review,
  FILE_WRITE_STATE_LABELS
} from '@/components/workbench/fileChangeReview'
import FileChangeReview from '@/components/workbench/FileChangeReview.vue'

const ROOT = process.cwd()
const CONVERSATION = readFileSync(
  resolve(ROOT, 'src/components/workbench/ConversationPanel.vue'),
  'utf8'
)
const SUMMARY = readFileSync(
  resolve(ROOT, 'src/components/workbench/TaskCompletionSummary.vue'),
  'utf8'
)
const DASHBOARD = readFileSync(resolve(ROOT, 'src/views/Dashboard.vue'), 'utf8')

const DIFF = '--- a/src/a.ts\n+++ b/src/a.ts\n@@ -1 +1 @@\n-const a = 1\n+const a = 2\n'

function step(
  order: number,
  tool: string,
  status: string,
  input_params: Record<string, unknown>
): WorkbenchStep {
  return {
    id: order,
    step_order: order,
    description: `step ${order}`,
    tool_used: tool,
    status,
    duration_ms: 10,
    input_params,
    output_result: null
  }
}

function overview(over: Partial<TaskChangeOverview> = {}): TaskChangeOverview {
  return {
    available: true,
    source: 'snapshot',
    files_evidence: 'snapshot',
    diff_available: true,
    snapshot_enabled: true,
    reason_code: null,
    detail_error: false,
    checkpoint_status: 'completed',
    checkpoint_id: 'cp_12345678',
    counts: { added: 1, modified: 1, deleted: 1 },
    files: [],
    total: 0,
    truncated: false,
    ...over
  }
}

describe('P1-B fileChangeReview 纯模型', () => {
  it('snapshot：顺序为删除→修改→新增，状态已写入磁盘，可看差异/来源', () => {
    const review = build_file_change_review({
      overview: overview({
        files: [
          {
            path: 'src/new.ts',
            change_type: 'added',
            additions: 92,
            deletions: 0,
            evidence: 'snapshot',
            binary: false,
            diff: DIFF
          },
          {
            path: 'src/del.ts',
            change_type: 'deleted',
            additions: 0,
            deletions: 30,
            evidence: 'snapshot',
            binary: false,
            diff: DIFF
          },
          {
            path: 'src/mod.ts',
            change_type: 'modified',
            additions: 28,
            deletions: 12,
            evidence: 'snapshot',
            binary: false,
            diff: DIFF
          }
        ],
        total: 3
      }),
      steps: [step(5, 'file_edit', 'done', { path: 'C:/ws/src/mod.ts' })]
    })

    expect(review.rows.map((r) => r.path)).toEqual(['src/del.ts', 'src/mod.ts', 'src/new.ts'])
    expect(review.rows.map((r) => r.badge)).toEqual(['D', 'M', 'A'])
    expect(review.rows.map((r) => r.write_state_label)).toEqual([
      '已写入磁盘',
      '已写入磁盘',
      '已写入磁盘'
    ])
    const mod = review.rows.find((r) => r.path === 'src/mod.ts')!
    expect(mod.additions_label).toBe('+28')
    expect(mod.deletions_label).toBe('-12')
    expect(mod.can_diff).toBe(true)
    expect(mod.source_tool).toBe('file_edit')
    expect(mod.source_step_order).toBe(5)
    expect(mod.source_label).toBe('file_edit · step 5')
    expect(mod.can_view_source).toBe(true)
    expect(mod.can_open_file).toBe(true)
    expect(mod.can_open_dir).toBe(true)
  })

  it('steps 降级：failed=已尝试但失败，done=无法确认；无 diff/计数不伪造', () => {
    const review = build_file_change_review({
      overview: overview({
        source: 'steps',
        files_evidence: 'step',
        counts: null,
        files: [
          {
            path: 'src/ok.ts',
            change_type: 'touched',
            additions: null,
            deletions: null,
            tool: 'file_write',
            step_order: 3,
            status: 'done',
            evidence: 'step'
          },
          {
            path: 'src/bad.ts',
            change_type: 'touched',
            additions: null,
            deletions: null,
            tool: 'file_write',
            step_order: 4,
            status: 'failed',
            evidence: 'step'
          }
        ],
        total: 2
      })
    })
    expect(review.rows.map((r) => r.path)).toEqual(['src/bad.ts', 'src/ok.ts'])
    const bad = review.rows[0]!
    expect(bad.badge).toBe('?')
    expect(bad.write_state).toBe('failed')
    expect(bad.write_state_label).toBe('已尝试但失败')
    expect(bad.additions).toBeNull()
    expect(bad.additions_label).toBe('')
    expect(bad.can_diff).toBe(false)
    expect(bad.source_label).toBe('file_write · step 4')
    const ok = review.rows[1]!
    expect(ok.write_state).toBe('unconfirmed')
    expect(ok.write_state_label).toBe('无法确认')
    expect(ok.can_diff).toBe(false)
    expect(review.source_note).toContain('仅记录触碰文件')
  })

  it('四类写入状态标签齐备；二进制/无 diff 不可查看差异', () => {
    expect(FILE_WRITE_STATE_LABELS).toEqual({
      written: '已写入磁盘',
      generated_unwritten: '已生成但未写入',
      failed: '已尝试但失败',
      unconfirmed: '无法确认'
    })
    const review = build_file_change_review({
      overview: overview({
        files: [
          {
            path: 'assets/logo.png',
            change_type: 'modified',
            additions: 0,
            deletions: 0,
            evidence: 'snapshot',
            binary: true,
            diff: 'Binary files differ'
          },
          {
            path: 'src/no-diff.ts',
            change_type: 'modified',
            additions: 1,
            deletions: 0,
            evidence: 'snapshot',
            binary: false,
            diff: ''
          }
        ],
        total: 2
      })
    })
    expect(review.rows[0]?.can_diff).toBe(false)
    expect(review.rows[0]?.note).toContain('二进制文件不提供文本差异')
    expect(review.rows[1]?.can_diff).toBe(false)
    expect(review.rows[1]?.write_state_label).toBe('已写入磁盘')
  })

  it('部分快照/截断/加载/错误均如实说明', () => {
    const partial = build_file_change_review({
      overview: overview({
        checkpoint_status: 'partial',
        truncated: true,
        detail_error: true,
        files: [
          {
            path: 'a.ts',
            change_type: 'modified',
            additions: 1,
            deletions: 1,
            evidence: 'snapshot',
            diff: DIFF
          }
        ],
        total: 1
      })
    })
    expect(partial.source_note).toContain('部分快照')
    expect(partial.source_note).toContain('文件明细读取失败')
    expect(partial.source_note).toContain('已截断')
    expect(partial.rows[0]?.note).toContain('快照仅部分完整')

    expect(build_file_change_review({ loading: true }).state).toBe('loading')
    const err = build_file_change_review({ error: '503 unavailable' })
    expect(err.state).toBe('error')
    expect(err.error_text).toBe('503 unavailable')
    expect(
      build_file_change_review({
        overview: overview({ available: false, files: [], total: 0 })
      }).rows
    ).toEqual([])
  })
})

/* ------------------------------ 组件 ------------------------------ */

const mounted: { app: ReturnType<typeof createApp>; host: HTMLElement }[] = []
afterEach(() => {
  for (const entry of mounted.splice(0)) {
    entry.app.unmount()
    entry.host.remove()
  }
  document.body.innerHTML = ''
})

function mount_review(
  props: Record<string, unknown>,
  handlers: Record<string, (...args: unknown[]) => void> = {}
): HTMLElement {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(FileChangeReview, { ...props, ...handlers })
  app.mount(host)
  mounted.push({ app, host })
  return host
}

describe('FileChangeReview 组件', () => {
  it('渲染行、写入状态与动作；点击查看差异/打开文件/目录/来源上抛事件', async () => {
    const review = build_file_change_review({
      overview: overview({
        files: [
          {
            path: 'src/mod.ts',
            change_type: 'modified',
            additions: 28,
            deletions: 12,
            evidence: 'snapshot',
            binary: false,
            diff: DIFF,
            tool: 'file_edit',
            step_order: 2
          }
        ],
        total: 1
      })
    })
    const onOpenDiff = vi.fn()
    const onOpenFile = vi.fn()
    const onOpenDirectory = vi.fn()
    const onViewSource = vi.fn()
    const host = mount_review(
      { review },
      {
        onOpenDiff,
        onOpenFile,
        onOpenDirectory,
        onViewSource
      }
    )
    await nextTick()

    expect(host.querySelector('[data-file-change-review]')?.textContent).toContain('文件变更 · 1 个文件')
    const row = host.querySelector<HTMLElement>('[data-change-row]')
    expect(row?.getAttribute('data-change-path')).toBe('src/mod.ts')
    expect(row?.getAttribute('data-write-state')).toBe('written')
    expect(row?.textContent).toContain('已写入磁盘')
    expect(row?.textContent).toContain('+28')
    expect(row?.textContent).toContain('-12')

    host.querySelector<HTMLButtonElement>('[data-change-action="diff"]')?.click()
    host.querySelector<HTMLButtonElement>('[data-change-action="file"]')?.click()
    host.querySelector<HTMLButtonElement>('[data-change-action="directory"]')?.click()
    host.querySelector<HTMLButtonElement>('[data-change-action="source"]')?.click()
    expect(onOpenDiff).toHaveBeenCalledTimes(1)
    const [diff_path, language, lines] = onOpenDiff.mock.calls[0] as [
      string,
      string,
      unknown[]
    ]
    expect(diff_path).toBe('src/mod.ts')
    expect(language).toBe('diff')
    expect(lines.length).toBeGreaterThan(0)
    expect(onOpenFile).toHaveBeenCalledWith('src/mod.ts')
    expect(onOpenDirectory).toHaveBeenCalledWith('src/mod.ts')
    expect(onViewSource).toHaveBeenCalledWith(2)
  })

  it('steps 降级行：禁用查看差异与来源（来源未知时），展示无法确认状态', async () => {
    const review = build_file_change_review({
      overview: overview({
        source: 'steps',
        files_evidence: 'step',
        counts: null,
        files: [
          {
            path: 'src/unknown.ts',
            change_type: 'touched',
            additions: null,
            deletions: null,
            evidence: 'step',
            status: 'done'
          }
        ],
        total: 1
      })
    })
    const host = mount_review({ review })
    await nextTick()
    expect(host.textContent).toContain('无法确认')
    const diff_btn = host.querySelector<HTMLButtonElement>('[data-change-action="diff"]')
    const source_btn = host.querySelector<HTMLButtonElement>('[data-change-action="source"]')
    expect(diff_btn?.disabled).toBe(true)
    expect(source_btn?.disabled).toBe(true)
    expect(diff_btn?.getAttribute('title')).toContain('仅记录触碰')
  })
})

/* ------------------------------ 接线门禁 ------------------------------ */

describe('P1-B 接线门禁', () => {
  it('TaskCompletionSummary 内嵌文件变更审查并转发动作', () => {
    expect(SUMMARY).toContain("import FileChangeReview from './FileChangeReview.vue'")
    expect(SUMMARY).toContain('<FileChangeReview')
    expect(SUMMARY).toContain('@open-diff="on_open_diff"')
    expect(SUMMARY).toContain('@open-file="on_open_file"')
    expect(SUMMARY).toContain('@open-directory="on_open_directory"')
    expect(SUMMARY).toContain('@view-source="on_view_source"')
  })

  it('ConversationPanel / Dashboard 接线目录打开与差异/文件动作', () => {
    expect(CONVERSATION).toContain("'open-directory': [path: string]")
    expect(CONVERSATION).toContain('@open-directory="on_open_directory"')
    expect(CONVERSATION).toContain('@open-diff="on_open_diff"')
    expect(CONVERSATION).toContain('@open-file="on_open_file"')
    expect(DASHBOARD).toContain('@open-directory="on_change_open_directory"')
    expect(DASHBOARD).toContain('async function on_change_open_directory(')
    expect(DASHBOARD).toContain('desktop_open_in_explorer(host_dir)')
  })
})
