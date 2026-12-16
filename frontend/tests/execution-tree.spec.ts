/**
 * 本文件用途：执行树派生逻辑单测（零 IO、不挂载组件、不 import .vue）。
 * 依据：执行树 L0–L4 规范（阶段分组 / 工具计数 / 修复闭环 / 失败外露 / 不造数）。
 * 覆盖：reasoning 吸收、相邻同类合并、修复组切分、计数文案、耗时读数、终态归一、
 *       阶段文案、未知工具与尾部思考兜底。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import {
  derive_execution_groups,
  derive_phase_label,
  effective_phases,
  execution_counts,
  format_duration,
  is_command_tool,
  step_phase,
  summarize_execution_counts
} from '@/components/workbench/executionTree'
import { buildThinkingChain } from '@/components/workbench/thinkingChainMapper'
import type { WorkbenchStep } from '@/components/workbench/types'

/* ------------------------------ fixtures ------------------------------ */

function step(
  over: Partial<WorkbenchStep> & { id: number; step_order: number }
): WorkbenchStep {
  return {
    id: over.id,
    step_order: over.step_order,
    parent_step_id: over.parent_step_id ?? null,
    description: over.description ?? `步骤 ${over.step_order}`,
    step_type: over.step_type ?? null,
    tool_used: over.tool_used ?? '',
    tags: over.tags ?? null,
    status: over.status ?? 'done',
    duration_ms: over.duration_ms ?? 0,
    input_params: over.input_params ?? null,
    output_result: over.output_result ?? null
  }
}

function card_of(step_item: WorkbenchStep): { step: WorkbenchStep; approval: null } {
  return { step: step_item, approval: null }
}

/** 一条包含思考 → 探索 → 编辑 → 失败命令 → 修复的典型步骤链 */
function typical_steps(): WorkbenchStep[] {
  return [
    step({
      id: 1,
      step_order: 1,
      step_type: 'subaction',
      tool_used: '',
      status: 'done',
      duration_ms: 800,
      description: '先检查依赖与路由结构',
      output_result: '先检查依赖与路由结构，再读取入口文件。'
    }),
    step({
      id: 2,
      step_order: 2,
      step_type: 'search',
      tool_used: 'grep',
      status: 'done',
      duration_ms: 200
    }),
    step({
      id: 3,
      step_order: 3,
      step_type: 'action',
      tool_used: 'file_read',
      status: 'done',
      duration_ms: 1000
    }),
    step({
      id: 4,
      step_order: 4,
      step_type: 'action',
      tool_used: 'file_edit',
      status: 'done',
      duration_ms: 300
    }),
    step({
      id: 5,
      step_order: 5,
      step_type: 'action',
      tool_used: 'shell_exec',
      status: 'error',
      duration_ms: 500,
      output_result: 'FAIL tests/auth.test.ts · Expected 401, got 500'
    }),
    step({
      id: 6,
      step_order: 6,
      step_type: 'action',
      tool_used: 'shell_exec',
      status: 'done',
      duration_ms: 700
    })
  ]
}

/** 真实任务 6 的形态：每轮 reasoning 后接一个 file_search（含一次失败） */
function interleaved_steps(): WorkbenchStep[] {
  return [
    step({ id: 11, step_order: 1, step_type: 'subaction', duration_ms: 1317 }),
    step({
      id: 12,
      step_order: 2,
      step_type: 'action',
      tool_used: 'file_search',
      status: 'error',
      duration_ms: 0
    }),
    step({ id: 13, step_order: 3, step_type: 'subaction', duration_ms: 1101 }),
    step({ id: 14, step_order: 4, step_type: 'search', tool_used: 'file_search', duration_ms: 28 }),
    step({ id: 15, step_order: 5, step_type: 'subaction', duration_ms: 1090 }),
    step({ id: 16, step_order: 6, step_type: 'search', tool_used: 'file_search', duration_ms: 27 }),
    step({ id: 17, step_order: 7, step_type: 'subaction', duration_ms: 1036 }),
    step({ id: 18, step_order: 8, step_type: 'search', tool_used: 'file_search', duration_ms: 70 })
  ]
}

/* ------------------------------ 分组 ------------------------------ */

describe('derive_execution_groups · 阶段分组', () => {
  it('reasoning 并入其后的工具阶段：连续只读工具合成一个 L2 组', () => {
    const steps = interleaved_steps()
    const groups = derive_execution_groups(steps, steps.map(card_of), false)

    // 8 步只产出 2 组：失败的探索组 + 修复组（不再每轮碎成一个「规划」组）
    expect(groups.map((group) => group.phase)).toEqual(['explore', 'explore'])
    expect(groups.map((group) => group.repair)).toEqual([false, true])
    expect(groups[0].steps.map((item) => item.id)).toEqual([11, 12])
    expect(groups[1].steps.map((item) => item.id)).toEqual([13, 14, 15, 16, 17, 18])
    // 思考不丢：作为 L3 保留在组内
    expect(groups[0].reasoning).toHaveLength(1)
    expect(groups[1].reasoning).toHaveLength(3)
  })

  it('相邻同类合并，首次失败之后单独成「修复」组', () => {
    const steps = typical_steps()
    const groups = derive_execution_groups(steps, steps.map(card_of), false)

    expect(groups.map((group) => group.phase)).toEqual([
      'explore',
      'edit',
      'command',
      'command'
    ])
    expect(groups.map((group) => group.repair)).toEqual([false, false, false, true])
    expect(groups.map((group) => group.id)).toEqual([
      'step-explore-1',
      'step-edit-4',
      'step-command-5',
      'repair-command-6'
    ])
    expect(groups[0].reasoning).toHaveLength(1)
    expect(groups[0].cards.map((card) => card.step.id)).toEqual([2, 3])
  })

  it('有效阶段：无工具步骤取其后第一个工具的阶段；尾部思考保留规划', () => {
    const steps = [
      step({ id: 1, step_order: 1, tool_used: '' }),
      step({ id: 2, step_order: 2, tool_used: 'file_edit' }),
      step({ id: 3, step_order: 3, tool_used: '' })
    ]
    expect(effective_phases(steps)).toEqual(['edit', 'edit', 'plan'])
  })

  it('空步骤不产出组（不造占位）', () => {
    expect(derive_execution_groups([], [], false)).toEqual([])
  })

  it('未知工具归「工具调用」；孤立尾部思考保留「思考过程」组', () => {
    const mixed = [
      step({ id: 1, step_order: 1, tool_used: '', step_type: 'subaction' }),
      step({ id: 2, step_order: 2, tool_used: 'some_new_tool', step_type: 'action' })
    ]
    const mixed_groups = derive_execution_groups(mixed, mixed.map(card_of), false)
    expect(mixed_groups.map((group) => group.phase)).toEqual(['other'])
    expect(mixed_groups[0].counts.other).toBe(1)
    expect(mixed_groups[0].counts_text).toBe('调用工具 1 次')
    expect(mixed_groups[0].reasoning).toHaveLength(1)

    const trailing = [step({ id: 3, step_order: 3, tool_used: '', status: 'done' })]
    const trailing_groups = derive_execution_groups(trailing, [], false)
    expect(trailing_groups.map((group) => group.phase)).toEqual(['plan'])
    expect(trailing_groups[0].title).toBe('思考过程')
  })
})

/* ------------------------------ 计数 / 耗时 / 状态 ------------------------------ */

describe('derive_execution_groups · 计数与读数', () => {
  it('工具计数按真实步骤累加，文案中文且带单位', () => {
    const steps = typical_steps()
    const groups = derive_execution_groups(steps, steps.map(card_of), false)

    expect(groups[0].counts).toEqual({ search: 1, read: 1, edit: 0, command: 0, other: 0 })
    expect(groups[0].counts_text).toBe('检索 1 次 · 读取 1 个文件')
    expect(groups[1].counts_text).toBe('修改 1 个文件')
    expect(groups[2].counts_text).toBe('运行 1 条命令')
  })

  it('组耗时为组内全部步骤 duration_ms 之和；不足 1s 用 ms', () => {
    const steps = typical_steps()
    const groups = derive_execution_groups(steps, steps.map(card_of), false)

    expect(groups[0].duration_ms).toBe(2000)
    expect(groups[0].duration_text).toBe('2.0s')
    expect(groups[2].duration_text).toBe('500ms')
  })

  it('失败组：失败数外露、failed 为真、修复组正常完成', () => {
    const steps = typical_steps()
    const groups = derive_execution_groups(steps, steps.map(card_of), false)

    expect(groups[2].failed_count).toBe(1)
    expect(groups[2].failed).toBe(true)
    expect(groups[2].done).toBe(false)
    expect(groups[3].failed).toBe(false)
    expect(groups[3].done).toBe(true)
  })

  it('终态任务中残留 running 的步骤按已完成归一（不永久转圈）', () => {
    const steps = [
      step({ id: 1, step_order: 1, tool_used: 'grep', status: 'running', duration_ms: 100 })
    ]
    const running = derive_execution_groups(steps, steps.map(card_of), true)
    expect(running[0].active).toBe(true)
    expect(running[0].done).toBe(false)

    const finished = derive_execution_groups(steps, steps.map(card_of), false)
    expect(finished[0].active).toBe(false)
    expect(finished[0].done).toBe(true)
  })
})

/* ------------------------------ 阶段文案 ------------------------------ */

describe('derive_phase_label · 当前意图', () => {
  it('按 active 步骤的真实工具给出探索/修改/运行命令文案', () => {
    const read = [step({ id: 1, step_order: 1, tool_used: 'file_read', status: 'running' })]
    expect(derive_phase_label(read, true)).toBe('正在探索代码库')

    const edit = [step({ id: 1, step_order: 1, tool_used: 'file_edit', status: 'running' })]
    expect(derive_phase_label(edit, true)).toBe('正在修改文件')

    const run = [step({ id: 1, step_order: 1, tool_used: 'shell_exec', status: 'running' })]
    expect(derive_phase_label(run, true)).toBe('正在运行命令')
  })

  it('失败之后的 active 步骤 → 正在修复并复测', () => {
    const steps = [
      step({ id: 1, step_order: 1, tool_used: 'shell_exec', status: 'error' }),
      step({ id: 2, step_order: 2, tool_used: 'shell_exec', status: 'running' })
    ]
    expect(derive_phase_label(steps, true)).toBe('正在修复并复测')
  })

  it('无 active 步骤 → 正在思考；任务结束 → 空串（由 L1 切换完成态）', () => {
    const steps = [step({ id: 1, step_order: 1, tool_used: 'grep', status: 'done' })]
    expect(derive_phase_label(steps, true)).toBe('正在思考')
    expect(derive_phase_label(steps, false)).toBe('')
  })
})

/* ------------------------------ 模型思考内容 ------------------------------ */

describe('buildThinkingChain · 模型思考内容', () => {
  it('无工具步骤的 output_result 映射为可展开全文（detail），工具步骤不映射', () => {
    const view = buildThinkingChain([
      step({
        id: 1,
        step_order: 1,
        step_type: 'subaction',
        tool_used: '',
        description: '先确认输出位置',
        output_result: '先确认输出位置，再写入文件。\n\n第二段思考：需要校验语法。'
      }),
      step({ id: 2, step_order: 2, tool_used: 'file_write', output_result: '写入成功' })
    ])

    const reasoning = view.steps[0]
    expect(reasoning.title).toBe('先确认输出位置')
    expect(reasoning.detail).toContain('第二段思考：需要校验语法。')
    expect(view.steps[1].detail).toBeUndefined()
  })

  it('ThinkingStepItem 渲染「已思考」前缀与灰底全文面板', () => {
    const source = readFileSync(
      new URL('../src/components/workbench/ThinkingStepItem.vue', import.meta.url),
      'utf8'
    )
    expect(source).toContain('已思考')
    expect(source).toContain('tc-item__think-prefix')
    expect(source).toContain('tc-item__detail')
    expect(source).toContain('background: var(--surface-2')
    expect(source).toContain('展开思考内容')
  })
})

/* ------------------------------ 顶部摘要与命令块（截图同款） ------------------------------ */

describe('顶部摘要与命令块', () => {
  it('execution_counts/summarize：按真实工具计数，输出「已修改 N 个文件，执行 M 条命令」', () => {
    const steps = typical_steps()
    const counts = execution_counts(steps)
    expect(counts).toEqual({ search: 1, read: 1, edit: 1, command: 2, other: 0 })
    expect(summarize_execution_counts(counts)).toBe(
      '已修改 1 个文件，执行 2 条命令，读取 1 个文件，检索 1 次'
    )
    expect(summarize_execution_counts(execution_counts([]))).toBe('')
    expect(is_command_tool('shell_exec')).toBe(true)
    expect(is_command_tool('code_exec')).toBe(true)
    expect(is_command_tool('file_read')).toBe(false)
  })

  it('ExecutionTree 使用顶部思考块 + CommandBlock 渲染命令；ToolCallCard 保留校验透传', () => {
    const tree = readFileSync(
      new URL('../src/components/workbench/ExecutionTree.vue', import.meta.url),
      'utf8'
    )
    expect(tree).toContain('think__block')
    expect(tree).toContain('CommandBlock')
    expect(tree).toContain('is_command_step(card.step)')
    expect(tree).toContain('verifications.get(card.step.step_order)')

    const command = readFileSync(
      new URL('../src/components/workbench/CommandBlock.vue', import.meta.url),
      'utf8'
    )
    expect(command).toContain('cmd__prompt')
    expect(command).toContain('cmd__out')
    expect(command).toContain('展开全部')
    expect(command).toContain('命令已执行')
  })
})

/* ------------------------------ 工具函数 ------------------------------ */

describe('format_duration / step_phase', () => {
  it('耗时读数：0/非法不显示，<1s 毫秒，<10s 一位小数', () => {
    expect(format_duration(0)).toBe('')
    expect(format_duration(null)).toBe('')
    expect(format_duration(Number.NaN)).toBe('')
    expect(format_duration(420)).toBe('420ms')
    expect(format_duration(1250)).toBe('1.3s')
    expect(format_duration(12_800)).toBe('13s')
  })

  it('工具 → 阶段映射只按真实工具名，不认识就归 other', () => {
    expect(step_phase(step({ id: 1, step_order: 1, tool_used: '' }))).toBe('plan')
    expect(step_phase(step({ id: 2, step_order: 2, tool_used: 'code_search' }))).toBe('explore')
    expect(step_phase(step({ id: 3, step_order: 3, tool_used: 'apply_patch' }))).toBe('edit')
    expect(step_phase(step({ id: 4, step_order: 4, tool_used: 'shell_exec' }))).toBe('command')
    expect(step_phase(step({ id: 5, step_order: 5, tool_used: 'unknown_tool' }))).toBe('other')
  })
})
