/**
 * 本文件用途：R-11F 写后校验证据卡（短证据投影 + 组件接线门禁）。
 * 依据：R-11 卡（验证证据 + Office/exec 探针）；R-11P 报告 §1 字段口径。
 * 边界：
 *   - 事件/详情均为 **FIXTURE（脱敏样例）**，不是真实任务/后端数据；
 *   - 仓库 vitest 不加载 plugin-vue：组件行为用源码门禁（readFileSync + regex），
 *     纯投影用真实模块函数测试；不 import 任何 .vue；
 *   - 不新增契约字段：只消费既有 verification_result 事件与 TaskStep 可选字段。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type { EventItem } from '@/api/events'
import {
  evidence_refs,
  format_evidence_size,
  normalize_verification,
  verification_from_event,
  verification_index_from_events,
  verification_view
} from '@/components/workbench/verification'

const TOOL_CARD = readFileSync(
  new URL('../src/components/workbench/ToolCallCard.vue', import.meta.url),
  'utf8'
)
const TASK_DRAWER = readFileSync(
  new URL('../src/components/workbench/TaskDrawer.vue', import.meta.url),
  'utf8'
)
const TRACKER = readFileSync(
  new URL('../src/components/workbench/TaskTrackerPanel.vue', import.meta.url),
  'utf8'
)
const CONVERSATION = readFileSync(
  new URL('../src/components/workbench/ConversationPanel.vue', import.meta.url),
  'utf8'
)
const EXECUTION_TREE = readFileSync(
  new URL('../src/components/workbench/ExecutionTree.vue', import.meta.url),
  'utf8'
)
const API_TASK = readFileSync(new URL('../src/api/task.ts', import.meta.url), 'utf8')

let fixture_seq = 0

/** FIXTURE：构造一条 canonical 事件样本（非真实后端数据） */
function evt(
  type: string,
  payload: Record<string, unknown>,
  overrides: Partial<EventItem> = {}
): EventItem {
  fixture_seq += 1
  return {
    event_id: `evt-r11f-${String(fixture_seq).padStart(8, '0')}`,
    stream_id: 'task:42',
    seq: fixture_seq,
    type,
    actor: 'python',
    task_id: 42,
    occurred_at: `2026-11-28T02:04:${String(fixture_seq).padStart(2, '0')}`,
    payload,
    ...overrides
  }
}

/** R-11P §1 样例（docx，路径已缩短；hash 用脱敏占位） */
const DOCX_EVIDENCE = {
  path: '<ws>/报告.docx',
  format: 'docx',
  probe_at: '2026-11-28T02:04:24+00:00',
  exists: true,
  size: 35484,
  paragraph_count: 1,
  table_count: 1,
  header_checked: true,
  header_ok: true
}

describe('R-11F 校验证据投影 · 有证据', () => {
  it('docx 证据：status/原因/path/size/hash 前 12 位/probe_at/format/表数全部展示', () => {
    const view = verification_view({
      status: 'verified',
      reason: 'Office 回读一致（段落/表数/表头）',
      blocks_completion: false,
      evidence: { ...DOCX_EVIDENCE, hash: '0123456789abcdef0123' }
    })
    expect(view).not.toBeNull()
    expect(view?.label).toBe('通过')
    expect(view?.tone).toBe('verified')
    expect(view?.reason).toContain('回读一致')
    expect(view?.blocks_completion).toBe(false)
    expect(view?.has_evidence).toBe(true)

    const labels = view?.refs.map((ref) => ref.label)
    expect(labels).toEqual(['path', 'size', 'hash', 'probe_at', 'format', '表数', '段落'])
    const map = Object.fromEntries((view?.refs ?? []).map((ref) => [ref.label, ref.value]))
    expect(map.path).toBe('<ws>/报告.docx')
    expect(map.size).toBe('34.7 KB')
    // hash 只给前 12 位，完整 hash 不上屏
    expect(map.hash).toBe('0123456789ab')
    expect(map.probe_at).toBe('2026-11-28T02:04:24+00:00')
    expect(map.format).toBe('docx')
    expect(map['表数']).toBe('1')
    expect(format_evidence_size(35484)).toBe('34.7 KB')
  })

  it('exec 声明式交付物：exit_code=0 保留，hash 取前 12 位', () => {
    const raw = verification_from_event(
      evt('verification_result', {
        step_order: 7,
        tool: 'shell_exec',
        status: 'verified',
        reason: '声明交付物存在（只读检查，未执行命令）',
        evidence: {
          path: '<ws>/out.txt',
          format: 'txt',
          exists: true,
          size: 5,
          hash: '2cf24dba5fb0a30e',
          exit_code: 0,
          probe_at: '2026-11-28T02:04:24+00:00'
        }
      })
    )
    const view = verification_view(raw)
    const map = Object.fromEntries((view?.refs ?? []).map((ref) => [ref.label, ref.value]))
    expect(view?.label).toBe('通过')
    expect(map.exit_code).toBe('0')
    expect(map.hash).toBe('2cf24dba5fb0')
    expect(map.size).toBe('5 B')
  })

  it('只挑已知短字段：正文/密钥/嵌套对象/未知证据键不上屏', () => {
    const view = verification_view({
      status: 'verified',
      evidence: {
        path: 'a.txt',
        content: 'RAW BODY',
        token: 'secret',
        stdout: '...',
        nested: { a: 1 },
        sheets: ['s1', 's2']
      }
    })
    expect(view?.refs.map((ref) => ref.label)).toEqual(['path'])
    const normalized = normalize_verification({
      status: 'verified',
      evidence: { path: 'a.txt', content: 'RAW BODY', token: 'secret' }
    })
    expect(Object.keys(normalized?.evidence ?? {})).toEqual(['path'])
  })
})

describe('R-11F 校验证据投影 · 无证据（优雅降级）', () => {
  it('状态存在但无 evidence：只给状态/原因，refs 为空（不造明细）', () => {
    const view = verification_view({
      status: 'unverified',
      reason: 'exec 未声明 expected_path，保持未验证'
    })
    expect(view?.label).toBe('未验证')
    expect(view?.tone).toBe('unverified')
    expect(view?.refs).toEqual([])
    expect(view?.has_evidence).toBe(false)
    expect(evidence_refs(null)).toEqual([])
  })

  it('无校验事件/无状态：返回 null（组件整块不渲染）', () => {
    expect(verification_view(null)).toBeNull()
    expect(verification_view(undefined)).toBeNull()
    expect(verification_view({})).toBeNull()
    expect(verification_view({ status: '   ' })).toBeNull()
    expect(verification_from_event(evt('tool_call_started', { step_order: 1 }))).toBeNull()

    const index = verification_index_from_events([
      evt('tool_call_started', { step_order: 1, tool: 'file_read' }),
      evt('verification_result', { tool: 'file_read', status: 'verified' }) // 缺 step_order → 无法定位，丢弃
    ])
    expect(index.size).toBe(0)
  })

  it('无证据的 verification 事件仍可按 step_order 命中（状态在、明细缺）', () => {
    const index = verification_index_from_events([
      evt('verification_result', {
        step_order: 3,
        tool: 'shell_exec',
        status: 'unverified',
        reason: '未声明交付物'
      })
    ])
    expect(index.get(3)?.status).toBe('unverified')
    expect(verification_view(index.get(3))?.has_evidence).toBe(false)
  })
})

describe('R-11F 校验证据投影 · failed', () => {
  it('failed：既有失败色调 + 原因 + exit_code/表数；阻断标记保留', () => {
    const view = verification_view({
      status: 'failed',
      reason: '表头不一致：期望「名称」实际「名字」',
      blocks_completion: true,
      evidence: {
        path: '<ws>/报告.docx',
        table_count: 2,
        exit_code: 1
      }
    })
    expect(view?.label).toBe('失败')
    expect(view?.tone).toBe('failed')
    expect(view?.blocks_completion).toBe(true)
    expect(view?.reason).toContain('表头不一致')
    expect(view?.refs.map((ref) => ref.label)).toEqual(['path', 'exit_code', '表数'])
    expect(view?.refs.find((ref) => ref.label === 'exit_code')?.value).toBe('1')
    expect(view?.refs.find((ref) => ref.label === '表数')?.value).toBe('2')
  })

  it('四态标签与色调；skipped 中性', () => {
    const statuses = ['verified', 'failed', 'unverified', 'skipped']
    expect(statuses.map((status) => verification_view({ status })?.label)).toEqual([
      '通过',
      '失败',
      '未验证',
      '跳过'
    ])
    expect(statuses.map((status) => verification_view({ status })?.tone)).toEqual([
      'verified',
      'failed',
      'unverified',
      'skipped'
    ])
  })
})

describe('R-11F 组件接线门禁（不 import .vue）', () => {
  it('api/task.ts：TaskStep.verification 为可选字段（不新增必填契约字段）', () => {
    expect(API_TASK).toContain('export interface TaskStepVerification')
    expect(API_TASK).toContain('export interface TaskVerificationEvidence')
    expect(API_TASK).toContain('verification?: TaskStepVerification | null')
    expect(API_TASK).toContain("'unverified'")
  })

  it('ToolCallCard：可选 verification prop + 证据区 + 无证据降级 + 既有状态色', () => {
    expect(TOOL_CARD).toContain('verification?: TaskStepVerification | null')
    expect(TOOL_CARD).toContain('verification_view')
    expect(TOOL_CARD).toContain('data-r11-verify')
    expect(TOOL_CARD).toContain('无证据明细（仅校验状态）')
    expect(TOOL_CARD).toMatch(
      /\.tcard__verify\.is-failed \.tcard__verify-badge \{[^}]*var\(--st-error/
    )
    expect(TOOL_CARD).toMatch(
      /\.tcard__verify\.is-unverified \.tcard__verify-badge \{[^}]*var\(--st-waiting/
    )
  })

  it('TaskDrawer：按 step_order 关联既有 verification_result 事件，无事件不渲染', () => {
    expect(TASK_DRAWER).toContain('useEventTraceStore')
    expect(TASK_DRAWER).toContain('verification_index_from_events')
    expect(TASK_DRAWER).toContain('verification_by_step')
    expect(TASK_DRAWER).toContain('data-r11-step-verify')
    expect(TASK_DRAWER).toContain('data-r11-step-evidence')
    expect(TASK_DRAWER).toContain('无证据明细（仅校验状态）')
    expect(TASK_DRAWER).toMatch(
      /\.se-drawer__verify-chip\.is-failed \{[^}]*var\(--st-error/
    )
    expect(TASK_DRAWER).toMatch(
      /\.se-drawer__verify-chip\.is-unverified \{[^}]*var\(--st-waiting/
    )
  })

  it('TaskTrackerPanel：工具卡透传当前步骤校验；verification 卡补原因/证据', () => {
    expect(TRACKER).toContain(':verification="tool_verification(item)"')
    expect(TRACKER).toContain('verification_index_from_events')
    expect(TRACKER).toContain('data-r11-trace-reason')
    expect(TRACKER).toContain('data-r11-trace-evidence')
  })

  it('ConversationPanel/ExecutionTree：中栏工具卡按 step_order 透传校验（事件未加载则空）', () => {
    expect(CONVERSATION).toContain('useEventTraceStore')
    expect(CONVERSATION).toContain('verification_index_from_events')
    expect(CONVERSATION).toContain(':verifications="verification_by_step"')
    expect(EXECUTION_TREE).toContain('verifications.get(card.step.step_order)')
  })
})