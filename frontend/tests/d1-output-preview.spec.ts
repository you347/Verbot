/**
 * 本文件用途：D1-3 Office 预览前端纯函数单测（零 IO、不挂载组件）。
 * 依据契约：doc/电子规划/ag/cards/D1-3-OUTPUTS-UI.md（V-4：word/excel 走预览端点，其它类型不变）。
 * 说明：vitest 底座禁止 import .vue（vitest.config.ts 注释），故钉 api/resource.ts 的
 *       类型判定与展示函数；OutputPreview.vue 的渲染由 type-check + 主控真 DOM 验收。
 */
import { describe, expect, it } from 'vitest'
import {
  output_preview_kind,
  output_source_label,
  type OutputPreviewData
} from '@/api/resource'

describe('output_preview_kind（D1-3）', () => {
  it('word/docx → docx；excel/xlsx → xlsx（含大小写与空白）', () => {
    expect(output_preview_kind('word')).toBe('docx')
    expect(output_preview_kind('docx')).toBe('docx')
    expect(output_preview_kind('WORD')).toBe('docx')
    expect(output_preview_kind('excel')).toBe('xlsx')
    expect(output_preview_kind('xlsx')).toBe('xlsx')
    expect(output_preview_kind('Excel')).toBe('xlsx')
  })

  it('text/image/pdf/空值 → null（继续走既有预览路径，零回归）', () => {
    for (const type of ['txt', 'md', 'json', 'csv', 'pdf', 'image', 'png', 'doc', 'xls', '', null, undefined]) {
      expect(output_preview_kind(type)).toBeNull()
    }
  })
})

describe('output_source_label（快照/当前）', () => {
  it('snapshot → 快照；live → 当前；未知 → 「—」', () => {
    expect(output_source_label('snapshot')).toBe('快照')
    expect(output_source_label('live')).toBe('当前')
    expect(output_source_label(null)).toBe('—')
    expect(output_source_label(undefined)).toBe('—')
    expect(output_source_label('other')).toBe('—')
  })
})

describe('OutputPreviewData（additive 契约形状）', () => {
  it('docx 响应字段（含 from_snapshot / limits / blocks）可承接', () => {
    const data: OutputPreviewData = {
      id: 7,
      file_name: '报告.docx',
      file_type: 'word',
      kind: 'docx',
      source: 'snapshot',
      from_snapshot: true,
      size_bytes: 2048,
      truncated: false,
      limits: {
        max_blocks: 300,
        max_table_rows: 50,
        max_table_cols: 20,
        max_sheets: 10,
        max_sheet_rows: 200,
        max_sheet_cols: 26,
        max_cell_chars: 500
      },
      docx: {
        blocks: [
          { type: 'paragraph', text: '标题', style: 'Heading1' },
          { type: 'table', rows: [['A1', 'B1']] }
        ],
        truncated: false
      }
    }
    expect(output_preview_kind(data.file_type)).toBe('docx')
    expect(output_source_label(data.source)).toBe('快照')
    expect(data.docx?.blocks[1].rows?.[0][1]).toBe('B1')
    expect(data.xlsx).toBeUndefined()
  })

  it('xlsx 响应字段（sheet/公式原文/截断标记）可承接', () => {
    const data: OutputPreviewData = {
      id: 8,
      file_name: '表.xlsx',
      file_type: 'excel',
      kind: 'xlsx',
      source: 'live',
      from_snapshot: false,
      size_bytes: 4096,
      truncated: true,
      limits: {
        max_blocks: 300,
        max_table_rows: 50,
        max_table_cols: 20,
        max_sheets: 10,
        max_sheet_rows: 200,
        max_sheet_cols: 26,
        max_cell_chars: 500
      },
      xlsx: {
        sheets: [
          { name: '汇总', rows: [['合计', '=SUM(B2:B3)']], truncated: true }
        ],
        truncated: false
      }
    }
    expect(output_preview_kind(data.file_type)).toBe('xlsx')
    expect(output_source_label(data.source)).toBe('当前')
    expect(data.xlsx?.sheets[0].name).toBe('汇总')
    expect(data.xlsx?.sheets[0].rows[0][1]).toBe('=SUM(B2:B3)')
    expect(data.truncated).toBe(true)
    expect(data.docx).toBeUndefined()
  })
})