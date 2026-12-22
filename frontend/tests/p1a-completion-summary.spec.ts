// @vitest-environment happy-dom
/**
 * P1-A 任务完成摘要门禁：
 *   1. 纯派生模型：成功/失败/取消三终态、用时、产出、文件变更、验证结果与「未验证」降级；
 *   2. 数据真实性：任务状态不取工具成功、文件计数只认 snapshot、缺少测试/校验事件显示未验证；
 *   3. 组件：TaskCompletionSummary 结构、事件、禁用态；
 *   4. 接线：ConversationPanel 组合 + Dashboard 动作接线。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { createApp, nextTick } from 'vue'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { OutputItem } from '@/api/resource'
import type { TaskChangeOverview } from '@/react/chat/changeMapping'
import type { WorkbenchStep, WorkbenchTaskCard, WorkbenchTaskHeader } from '@/components/workbench/types'
import {
  build_task_completion_summary,
  classify_check_commands,
  format_duration_between,
  format_duration_seconds
} from '@/components/workbench/completionSummary'
import TaskCompletionSummary from '@/components/workbench/TaskCompletionSummary.vue'

const ROOT = process.cwd()
const CONVERSATION = readFileSync(
  resolve(ROOT, 'src/components/workbench/ConversationPanel.vue'),
  'utf8'
)
const DASHBOARD = readFileSync(resolve(ROOT, 'src/views/Dashboard.vue'), 'utf8')

function header(over: Partial<WorkbenchTaskHeader> = {}): WorkbenchTaskHeader {
  return {
    id: 7,
    title: '分析项目并优化',
    status: 'done',
    command_mode: 'goal',
    workspace_path: 'C:/ws',
    agent_name: 'Verbot',
    model_name: 'qwen',
    skills: [],
    started_at: '2026-12-22T10:00:00.000+08:00',
    completed_at: '2026-12-22T10:02:14.000+08:00',
    result_summary: '已检查前后端架构，并整理出 8 个优化项。',
    error_message: null,
    ...over
  }
}

function step(
  step_order: number,
  tool_used: string,
  status: string,
  input_params: Record<string, unknown> | null = null,
  over: Partial<WorkbenchStep> = {}
): WorkbenchStep {
  return {
    id: step_order,
    step_order,
    description: `步骤 ${step_order}`,
    tool_used,
    status,
    duration_ms: 100,
    input_params,
    output_result: null,
    ...over
  }
}

function output(id: number, file_name: string, over: Partial<OutputItem> = {}): OutputItem {
  return {
    id,
    agent_id: 1,
    task_id: 7,
    file_name,
    file_type: 'md',
    file_path: `C:/ws/output/${file_name}`,
    file_size: 2048,
    is_deleted: false,
    created_at: '2026-12-22T10:02:00.000+08:00',
    ...over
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
    counts: { added: 1, modified: 4, deleted: 0 },
    files: [],
    total: 5,
    truncated: false,
    ...over
  }
}

function card(over: Partial<WorkbenchTaskCard> = {}): WorkbenchTaskCard {
  return {
    id: 7,
    title: '分析项目并优化',
    status: 'done',
    created_at: '2026-12-22T09:59:58.000+08:00',
    ...over
  }
}

describe('P1-A 完成摘要 · 纯派生模型', () => {
  it('成功终态：状态/用时/完成内容/产出/文件变更/验证结果均有真实来源', () => {
    const outputs = [
      output(1, '架构评审报告.md'),
      output(2, '前端改造建议.docx', { file_type: 'word', file_size: 4096 })
    ]
    const steps = [
      step(1, 'file_read', 'done', { path: 'C:/ws/a.ts' }),
      step(2, 'shell_exec', 'done', { command: 'npm run type-check' }),
      step(3, 'shell_exec', 'done', { command: 'npm run build' }),
      step(4, 'file_write', 'done', { path: 'C:/ws/a.ts' })
    ]
    const verifications = new Map([
      [
        4,
        {
          status: 'verified',
          reason: '写后回读哈希一致',
          evidence: { path: 'C:/ws/a.ts', size: 120, hash: 'abcdef0123456789' }
        }
      ]
    ])

    const view = build_task_completion_summary({
      task: header(),
      task_card: card(),
      steps,
      verification_by_step: verifications,
      outputs,
      changes: overview()
    })!

    expect(view.outcome).toBe('done')
    expect(view.title).toBe('任务已完成')
    expect(view.icon).toBe('check')
    expect(view.duration_label).toBe('2 分 14 秒')
    expect(view.narrative_label).toBe('完成内容')
    expect(view.narrative).toBe('已检查前后端架构，并整理出 8 个优化项。')
    expect(view.narrative_fallback).toBe(false)

    expect(view.outputs.map((o) => o.name)).toEqual(['架构评审报告.md', '前端改造建议.docx'])
    expect(view.output_count).toBe(2)
    expect(view.outputs_state).toBe('ready')

    expect(view.changes.source).toBe('snapshot')
    expect(view.changes.lines.map((l) => l.label)).toEqual(['修改 4 个文件', '新增 1 个文件'])
    expect(view.changes.has_changes).toBe(true)

    const labels = view.verifications.map((v) => `${v.label}:${v.result}:${v.tone}`)
    expect(labels).toEqual([
      '类型检查:通过:verified',
      '构建:通过:verified',
      '测试:未验证:unverified',
      '写后校验:通过:verified'
    ])
    expect(view.verifications[2]?.detail).toBe('未发现测试执行记录')
    expect(view.can_view_changes).toBe(true)
    expect(view.can_view_process).toBe(true)
  })

  it('写后校验：中间 apply_patch 失败已被同路径 file_edit 修复时不判失败并注明已修复', () => {
    const steps = [
      step(7, 'apply_patch', 'error', { path: 'C:/ws/sample-notes.md' }),
      step(9, 'file_edit', 'done', { path: 'C:/ws/sample-notes.md' })
    ]
    const verifications = new Map([
      [
        7,
        {
          status: 'failed',
          reason: '工具自报失败：补丁中没有可应用的 @@ hunk',
          evidence: { path: 'C:/ws/sample-notes.md' }
        }
      ],
      [
        9,
        {
          status: 'verified',
          reason: '回读一致',
          evidence: { path: 'C:/ws/sample-notes.md' }
        }
      ]
    ])
    const view = build_task_completion_summary({
      task: header(),
      steps,
      verification_by_step: verifications,
      outputs: [],
      changes: overview({ counts: { added: 1, modified: 1, deleted: 0 }, total: 2 })
    })!
    const write = view.verifications.find((v) => v.label === '写后校验')!
    expect(write).toBeTruthy()
    expect(write.result).toBe('通过')
    expect(write.tone).toBe('verified')
    expect(write.detail).toContain('已修复 1')
  })

  it('写后校验：apply_patch 失败后无后续同路径修复仍显示失败（不吞失败）', () => {
    const steps = [step(7, 'apply_patch', 'error', { path: 'C:/ws/sample-notes.md' })]
    const verifications = new Map([
      [
        7,
        {
          status: 'failed',
          reason: '工具自报失败：补丁中没有可应用的 @@ hunk',
          evidence: { path: 'C:/ws/sample-notes.md' }
        }
      ]
    ])
    const view = build_task_completion_summary({
      task: header(),
      steps,
      verification_by_step: verifications,
      outputs: [],
      changes: overview()
    })!
    const write = view.verifications.find((v) => v.label === '写后校验')!
    expect(write.result).toBe('失败')
    expect(write.tone).toBe('failed')
  })

  it('缺少真实验证事件时显示「未验证」，绝不伪造通过', () => {
    const view = build_task_completion_summary({
      task: header({ result_summary: null }),
      outputs: [],
      changes: overview({
        available: false,
        source: 'none',
        files_evidence: 'none',
        counts: null,
        files: [],
        total: 0
      })
    })!

    expect(view.verifications).toHaveLength(1)
    expect(view.verifications[0]?.label).toBe('验证结果')
    expect(view.verifications[0]?.result).toBe('未验证')
    expect(view.verifications[0]?.tone).toBe('unverified')
    expect(view.verifications.some((v) => v.tone === 'verified')).toBe(false)
    expect(view.narrative_fallback).toBe(true)
    expect(view.changes.text_fallback).toBe('未检测到文件变更')
  })

  it('工具步骤失败不被当作任务成功，状态只取任务状态；失败检查显示失败', () => {
    const view = build_task_completion_summary({
      task: header({ status: 'done' }),
      steps: [step(2, 'shell_exec', 'failed', { command: 'npx vitest run' })],
      outputs: [],
      changes: null
    })!
    expect(view.outcome).toBe('done')
    expect(view.title).toBe('任务已完成')
    const test_item = view.verifications.find((v) => v.label === '测试')
    expect(test_item?.result).toBe('失败')
    expect(test_item?.tone).toBe('failed')
  })

  it('snapshot 有文件变更但没有写后校验记录 → 写后校验显示未验证', () => {
    const view = build_task_completion_summary({
      task: header(),
      steps: [step(1, 'file_write', 'done', { path: 'C:/ws/a.ts' })],
      changes: overview()
    })!
    const write_item = view.verifications.find((v) => v.label === '写后校验')
    expect(write_item?.result).toBe('未验证')
    expect(write_item?.tone).toBe('unverified')
  })

  it('失败终态：标题/失败原因来自任务真实字段', () => {
    const view = build_task_completion_summary({
      task: header({
        status: 'error',
        started_at: '2026-12-22T10:00:00.000+08:00',
        completed_at: '2026-12-22T10:00:45.000+08:00',
        result_summary: null,
        error_message: '测试命令执行失败'
      }),
      steps: [step(1, 'shell_exec', 'failed', { command: 'npm test' })],
      outputs_error: '网络错误'
    })!
    expect(view.outcome).toBe('failed')
    expect(view.title).toBe('任务失败')
    expect(view.icon).toBe('x')
    expect(view.duration_label).toBe('45 秒')
    expect(view.narrative_label).toBe('失败原因')
    expect(view.narrative).toBe('测试命令执行失败')
    expect(view.outputs_state).toBe('error')
    expect(view.outputs_error).toBe('网络错误')
    expect(view.verifications[0]?.label).toBe('测试')
    expect(view.verifications[0]?.tone).toBe('failed')
    expect(view.can_view_process).toBe(true)
  })

  it('取消终态：任务已取消 + 诚实兜底说明', () => {
    const view = build_task_completion_summary({
      task: header({ status: 'cancelled', result_summary: null, completed_at: null }),
      task_card: card({ status: 'cancelled', completed_at: '2026-12-22T10:00:30.000+08:00' })
    })!
    expect(view.outcome).toBe('cancelled')
    expect(view.title).toBe('任务已取消')
    expect(view.icon).toBe('minus')
    expect(view.duration_label).toBe('30 秒')
    expect(view.narrative_label).toBe('执行结果')
    expect(view.narrative).toContain('任务已取消')
    expect(view.narrative_fallback).toBe(true)
  })

  it('steps 降级：只说明触碰文件，不伪造修改/新增计数', () => {
    const view = build_task_completion_summary({
      task: header(),
      changes: overview({
        source: 'steps',
        files_evidence: 'step',
        counts: null,
        files: [
          {
            path: 'a.ts',
            change_type: 'touched',
            additions: null,
            deletions: null,
            status: 'done',
            evidence: 'step'
          }
        ],
        total: 1,
        reason_code: 'snapshot_disabled'
      })
    })!
    expect(view.changes.lines).toEqual([])
    expect(view.changes.tone).toBe('warning')
    expect(view.changes.text_fallback).toContain('仅记录触碰 1 个文件')
    expect(view.changes.text_fallback).toContain('无法确认实际写入结果')
    expect(view.changes.has_changes).toBe(true)
    expect(view.can_view_changes).toBe(true)
  })

  it('变更证据加载中/不可用按真实状态展示', () => {
    const loading = build_task_completion_summary({
      task: header(),
      changes_loading: true
    })!
    expect(loading.changes.state).toBe('loading')
    expect(loading.changes.text_fallback).toBe('读取文件变更中…')
    expect(loading.can_view_changes).toBe(false)

    const failed = build_task_completion_summary({
      task: header(),
      changes_error: '503 服务不可用'
    })!
    expect(failed.changes.state).toBe('error')
    expect(failed.changes.tone).toBe('error')
    expect(failed.changes.text_fallback).toContain('文件变更证据暂不可用')
    expect(failed.changes.has_changes).toBe(false)
  })

  it('快照部分完整 / 明细失败给出明确提示', () => {
    const partial = build_task_completion_summary({
      task: header(),
      changes: overview({ checkpoint_status: 'partial', detail_error: true })
    })!
    expect(partial.changes.notes).toContain('快照仅部分完整，变更统计可能不完整')
    expect(partial.changes.notes).toContain('文件明细读取失败，仅显示可确认的统计')
    expect(partial.changes.tone).toBe('warning')
  })

  it('非终态（executing / waiting_input）不生成摘要', () => {
    expect(build_task_completion_summary({ task: header({ status: 'executing' }) })).toBeNull()
    expect(build_task_completion_summary({ task: header({ status: 'waiting_input' }) })).toBeNull()
  })

  it('用时与命令分类纯函数', () => {
    expect(format_duration_seconds(134)).toBe('2 分 14 秒')
    expect(format_duration_seconds(60)).toBe('1 分钟')
    expect(format_duration_seconds(3660)).toBe('1 小时 1 分')
    expect(format_duration_seconds(0.4)).toBe('不到 1 秒')
    expect(format_duration_between('bad', '2026-12-22T10:00:00Z')).toBe('')
    expect(
      classify_check_commands('npm run type-check && npm run build ; npx vitest run')
    ).toEqual(['typecheck', 'build', 'test'])
    expect(classify_check_commands('npm run lint')).toEqual([])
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

function mount_summary(
  props: Record<string, unknown>,
  handlers: Record<string, (...args: unknown[]) => void> = {}
): HTMLElement {
  const host = document.createElement('div')
  document.body.appendChild(host)
  const app = createApp(TaskCompletionSummary, { ...props, ...handlers })
  app.mount(host)
  mounted.push({ app, host })
  return host
}

describe('TaskCompletionSummary 组件', () => {
  it('渲染摘要结构与数据，输出/后续动作上抛真实事件', async () => {
    const outputs = [output(1, '架构评审报告.md')]
    const summary = build_task_completion_summary({
      task: header(),
      steps: [
        step(1, 'shell_exec', 'done', { command: 'npm run type-check' }),
        step(2, 'shell_exec', 'done', { command: 'npm run build' })
      ],
      outputs,
      changes: overview()
    })!
    const onOpenOutput = vi.fn()
    const onOpenFiles = vi.fn()
    const onOpenChanges = vi.fn()
    const onContinueOptimize = vi.fn()
    const onViewProcess = vi.fn()

    const host = mount_summary(
      { summary },
      { onOpenOutput, onOpenFiles, onOpenChanges, onContinueOptimize, onViewProcess }
    )
    await nextTick()

    const root = host.querySelector('[data-completion-summary]')
    expect(root?.getAttribute('data-outcome')).toBe('done')
    expect(root?.textContent).toContain('任务已完成')
    expect(root?.textContent).toContain('用时 2 分 14 秒')
    for (const label of ['完成内容', '产出', '文件变更', '验证结果']) {
      expect(root?.textContent).toContain(label)
    }
    expect(root?.textContent).toContain('修改 4 个文件')
    expect(root?.textContent).toContain('新增 1 个文件')
    expect(root?.querySelector('[data-verification-item][data-tone="verified"]')?.textContent).toContain(
      '类型检查'
    )
    expect(root?.querySelector('[data-verification-item][data-tone="unverified"]')?.textContent).toContain(
      '未验证'
    )

    host.querySelector<HTMLButtonElement>('[data-artifact-item]')?.click()
    expect(onOpenOutput).toHaveBeenCalledWith(outputs[0])
    host.querySelector<HTMLButtonElement>('[data-next-action="files"]')?.click()
    host.querySelector<HTMLButtonElement>('[data-next-action="changes"]')?.click()
    host.querySelector<HTMLButtonElement>('[data-next-action="continue"]')?.click()
    host.querySelector<HTMLButtonElement>('[data-next-action="process"]')?.click()
    expect(onOpenFiles).toHaveBeenCalledTimes(1)
    expect(onOpenChanges).toHaveBeenCalledTimes(1)
    expect(onContinueOptimize).toHaveBeenCalledTimes(1)
    expect(onViewProcess).toHaveBeenCalledTimes(1)
  })

  it('无变更/无步骤时对应动作禁用；无产出显示诚实空态', async () => {
    const summary = build_task_completion_summary({
      task: header({ result_summary: null }),
      outputs: [],
      changes: overview({
        available: false,
        source: 'none',
        files_evidence: 'none',
        counts: null,
        files: [],
        total: 0
      })
    })!
    const host = mount_summary({ summary })
    await nextTick()
    const changes_btn = host.querySelector<HTMLButtonElement>('[data-next-action="changes"]')
    const process_btn = host.querySelector<HTMLButtonElement>('[data-next-action="process"]')
    expect(changes_btn?.disabled).toBe(true)
    expect(process_btn?.disabled).toBe(true)
    expect(changes_btn?.getAttribute('title')).toContain('没有可查看的文件变更')
    expect(process_btn?.getAttribute('title')).toContain('没有可查看的执行步骤')
    expect(host.textContent).toContain('本次任务没有产出文件')
    expect(host.textContent).toContain('未检测到文件变更')
  })
})

/* ------------------------------ 接线门禁 ------------------------------ */

describe('P1-A 接线门禁', () => {
  it('ConversationPanel 组合摘要组件并传入真实 props / 上抛动作', () => {
    expect(CONVERSATION).toContain("import TaskCompletionSummary from './TaskCompletionSummary.vue'")
    // P3：摘要派生收拢到 TaskPresentation 展示模型，由 ConversationPanel 消费
    expect(CONVERSATION).toContain('build_task_presentation')
    expect(
      readFileSync(
        resolve(ROOT, 'src/components/workbench/taskPresentation.ts'),
        'utf8'
      )
    ).toContain('build_task_completion_summary')
    expect(CONVERSATION).toContain('load_task_change_overview')
    expect(CONVERSATION).toContain('<TaskCompletionSummary')
    expect(CONVERSATION).toContain('outputs: props.outputs')
    expect(CONVERSATION).toContain('outputs_error: props.outputs_error')
    expect(CONVERSATION).toContain("emit('open-output', $event)")
    expect(CONVERSATION).toContain("@open-files=\"emit('open-files')\"")
    expect(CONVERSATION).toContain("@open-changes=\"emit('open-changes')\"")
    expect(CONVERSATION).toContain("@continue-optimize=\"emit('continue-optimize')\"")
    expect(CONVERSATION).toContain('@view-process="scroll_to_process"')
    // 终态摘要出现时不再重复渲染旧 L1 结论
    expect(CONVERSATION).toContain('v-if="conclusion_visible && !completion_summary"')
  })

  it('Dashboard 传入当前任务产出并接线摘要动作', () => {
    expect(DASHBOARD).toContain(':outputs="outputs"')
    expect(DASHBOARD).toContain(':outputs_error="outputs_error"')
    expect(DASHBOARD).toContain('@open-output="open_preview"')
    expect(DASHBOARD).toContain('@open-files="on_summary_open_files"')
    expect(DASHBOARD).toContain('@open-changes="on_summary_open_changes"')
    expect(DASHBOARD).toContain('@continue-optimize="on_summary_continue_optimize"')
    expect(DASHBOARD).toContain('commands.open_files_tab()')
    expect(DASHBOARD).toContain('commands.open_changes_tab()')
    expect(DASHBOARD).toContain('基于本次任务的结果继续优化：')
  })
})
