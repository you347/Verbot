/**
 * 本文件用途：D1-2 产物 lineage 前端纯函数单测（零 IO、不挂载组件）。
 * 依据契约：doc/电子规划/ag/cards/D1-2-OUTPUT-LINEAGE.md（V-4：旧行「—」）。
 * 覆盖：run 短码（空 → 「—」/前 8 字符）、step 展示、source_tool 展示。
 * 说明：vitest 底座禁止 import .vue（vitest.config.ts 注释），故钉 api/resource.ts 内的纯函数；
 *       Outputs.vue 的 DOM 展示由类型检查 + 主控真 DOM 验收。
 */
import { describe, expect, it } from 'vitest'
import {
  output_run_short,
  output_step_label,
  output_tool_label,
  type OutputDetail,
  type OutputItem
} from '@/api/resource'

describe('output_run_short（D1-2 lineage）', () => {
  it('旧行 / 空值 → 「—」', () => {
    expect(output_run_short(null)).toBe('—')
    expect(output_run_short(undefined)).toBe('—')
    expect(output_run_short('')).toBe('—')
    expect(output_run_short('   ')).toBe('—')
  })

  it('有 run_id → 取前 8 字符短码', () => {
    expect(output_run_short('11111111-2222-3333-4444-555555555555')).toBe('11111111')
    expect(output_run_short('abc')).toBe('abc')
  })
})

describe('output_step_label（D1-2 lineage）', () => {
  it('旧行 → 「—」；有值 → step N（0 也不伪造为「—」）', () => {
    expect(output_step_label(null)).toBe('—')
    expect(output_step_label(undefined)).toBe('—')
    expect(output_step_label(1)).toBe('step 1')
    expect(output_step_label(12)).toBe('step 12')
    expect(output_step_label(0)).toBe('step 0')
  })
})

describe('output_tool_label（D1-2 lineage）', () => {
  it('旧行 / 空白 → 「—」；去空格原样展示', () => {
    expect(output_tool_label(null)).toBe('—')
    expect(output_tool_label(undefined)).toBe('—')
    expect(output_tool_label('   ')).toBe('—')
    expect(output_tool_label('file_write')).toBe('file_write')
    expect(output_tool_label(' office_docx_write ')).toBe('office_docx_write')
  })
})

describe('OutputItem lineage 字段（additive）', () => {
  it('三字段均可空；旧行形状仍可用', () => {
    const legacy: OutputItem = {
      id: 1,
      agent_id: null,
      task_id: null,
      file_name: 'a.txt',
      file_type: 'txt',
      file_path: '/tmp/a.txt',
      is_deleted: false,
      created_at: '2026-11-25T00:00:00'
    }
    const withLineage: OutputItem = {
      ...legacy,
      run_id: '11111111-2222-3333-4444-555555555555',
      step_order: 3,
      source_tool: 'office_docx_write'
    }
    expect(output_run_short(legacy.run_id)).toBe('—')
    expect(output_step_label(legacy.step_order)).toBe('—')
    expect(output_tool_label(legacy.source_tool)).toBe('—')
    expect(output_run_short(withLineage.run_id)).toBe('11111111')
    expect(output_step_label(withLineage.step_order)).toBe('step 3')
    expect(output_tool_label(withLineage.source_tool)).toBe('office_docx_write')
  })

  it('OutputDetail 可承接旧行（无 is_deleted）与 lineage 字段', () => {
    const detail: OutputDetail = {
      id: 1,
      user_id: 7,
      agent_id: 5,
      task_id: 50,
      file_name: 'a.docx',
      file_type: 'word',
      file_path: '/tmp/a.docx',
      file_size: 10,
      run_id: null,
      step_order: null,
      source_tool: null,
      created_at: '2026-11-25T00:00:00'
    }
    expect(output_run_short(detail.run_id)).toBe('—')
    expect(output_step_label(detail.step_order)).toBe('—')
    expect(output_tool_label(detail.source_tool)).toBe('—')
  })
})