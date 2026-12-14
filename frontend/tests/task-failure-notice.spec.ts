/**
 * 本文件用途：任务失败提示（beUI Alert + Collapsible）门禁。
 * 覆盖：友好摘要归类、兜底文案、ConversationPanel 接线、原始详情保留。
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { describe_task_failure } from '@/react/beui-host/adapters/TaskFailureNotice'

const PANEL = readFileSync(
  resolve(process.cwd(), 'src/components/workbench/ConversationPanel.vue'),
  'utf8'
)
const ADAPTER = readFileSync(
  resolve(process.cwd(), 'src/react/beui-host/adapters/TaskFailureNotice.tsx'),
  'utf8'
)

describe('任务失败友好摘要', () => {
  it('超时 / 网络 / 预算 / 权限 / 模型 / 工具分别归类', () => {
    expect(describe_task_failure('request timed out after 60s').title).toBe('执行超时')
    expect(describe_task_failure('fetch failed: ECONNREFUSED').title).toBe('网络连接中断')
    expect(describe_task_failure('token budget exhausted').title).toBe('任务超出预算')
    expect(describe_task_failure('permission denied: workspace').title).toBe('操作权限不足')
    expect(describe_task_failure('api key invalid').title).toBe('模型调用失败')
    expect(describe_task_failure('shell command exited 1').title).toBe('工具执行失败')
  })

  it('匹配不到时给统一兜底，不把原始英文错误当标题', () => {
    const summary = describe_task_failure('unexpected dagger failure xyz')
    expect(summary.title).toBe('任务执行失败')
    expect(summary.hint).toContain('展开')
  })

  it('失败步骤的输出也参与归类', () => {
    const summary = describe_task_failure('', {
      step_order: 3,
      tool: 'shell_exec',
      description: '执行命令',
      output: 'Permission denied'
    })
    expect(summary.title).toBe('操作权限不足')
  })
})

describe('任务失败提示接线', () => {
  it('ConversationPanel 用 React 岛替换旧 failure 块', () => {
    expect(PANEL).toContain("import TaskFailureNoticeHost from './TaskFailureNoticeHost.vue'")
    expect(PANEL).toMatch(/<TaskFailureNoticeHost\s+v-if="task_error \|\| failed_step"/)
    expect(PANEL).toContain(':failed_step="failed_step"')
    expect(PANEL).toContain(':result_summary="header?.result_summary"')
    expect(PANEL).not.toContain('class="failure"')
  })

  it('适配器保留原始错误与折叠详情', () => {
    expect(ADAPTER).toContain('Collapsible')
    expect(ADAPTER).toContain('data-failure-raw')
    expect(ADAPTER).toContain('data-failure-step')
    expect(ADAPTER).toContain('查看详细信息')
  })
})
