/**
 * 本文件用途：WB-4 定时任务失败可见（API additive 字段 + Schedules.vue 行内徽标）源码门禁。
 * 依据：doc/电子规划/ag/cards/WB-4-JOBS.md（W-D3 已批准 / W-D5 首批范围已签）。
 * 边界：
 *   - 本文件是静态门禁（readFileSync + 正则），不 import .vue、不发真实请求；
 *   - 不证明真库/真跑，migration 应用与真跑证据由主控统一执行（见 WB-4 报告）。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type { ScheduleLastStatus, ScheduledTaskItem } from '@/api/schedule'

const API = readFileSync(new URL('../src/api/schedule.ts', import.meta.url), 'utf8')
const VIEW = readFileSync(new URL('../src/views/Schedules.vue', import.meta.url), 'utf8')
/** 仓库既有文件为 CRLF：多行断言统一回 LF，避免行尾风格导致假失败 */
const VIEW_LF = VIEW.replace(/\r\n/g, '\n')

/** FIXTURE（契约样本）：失败一次后的列表项，仅用于类型/字段门禁 */
const FAILED_FIXTURE: ScheduledTaskItem = {
  id: 7,
  name: '每日产出汇总',
  agent_id: 5,
  input_text: '汇总今天的产出',
  command_mode: 'goal',
  workspace_path: 'C:\\Users\\demo\\workspace',
  token_budget: null,
  schedule_kind: 'daily',
  schedule_hour: 9,
  schedule_minute: 0,
  schedule_weekday: null,
  interval_minutes: null,
  enabled: true,
  next_run_at: '2026-11-24T09:00:00',
  last_run_at: null,
  last_task_id: null,
  run_count: 0,
  created_at: '2026-11-23T09:00:00',
  last_status: 'failed',
  last_error: 'Python 未启动',
  last_attempt_at: '2026-11-23T09:00:01'
}

describe('WB-4 api/schedule.ts · ScheduledTaskItem additive 字段', () => {
  it('声明 last_status / last_error / last_attempt_at 三字段（可空）', () => {
    expect(API).toContain('last_status: ScheduleLastStatus | null')
    expect(API).toContain('last_error: string | null')
    expect(API).toContain('last_attempt_at: string | null')
    expect(API).toContain("export type ScheduleLastStatus = 'succeeded' | 'failed'")
  })

  it('失败样本类型可赋值；未知状态不会被收窄成新枚举（保留 null=从未派发）', () => {
    const status: ScheduleLastStatus = FAILED_FIXTURE.last_status as ScheduleLastStatus
    expect(status).toBe('failed')
    const never: ScheduledTaskItem = {
      ...FAILED_FIXTURE,
      last_status: null,
      last_error: null,
      last_attempt_at: null
    }
    expect(never.last_status).toBeNull()
  })

  it('不新增接口/依赖：仍然只有既有 5 个 schedule 调用', () => {
    expect(API).not.toContain('WebSocket')
    expect(API).not.toContain('EventSource')
    const exports = API.match(/export function /g) ?? []
    expect(exports.length).toBe(5)
  })
})

describe('WB-4 Schedules.vue · 行内失败徽标 + 错误摘要', () => {
  it('仅当 last_status=failed 时显示徽标，并带错误摘要与完整 title', () => {
    expect(VIEW).toContain("v-if=\"row.last_status === 'failed'\"")
    expect(VIEW).toContain('class="sc-fail"')
    expect(VIEW).toContain(':title="row.last_error ?? \'最近一次派发失败\'"')
    expect(VIEW).toContain('{{ row.last_error ?? \'未知原因\' }}')
    // 成功/从未失败时保持原有"上次运行/尚未运行"文案
    expect(VIEW).toContain("row.last_run_at ? `上次 ${format_relative_time(row.last_run_at)}` : '尚未运行'")
  })

  it('立即运行失败：提示错误而不是假成功/跳转旧任务', () => {
    expect(VIEW).toContain("updated.last_status === 'failed'")
    expect(VIEW).toContain('ElMessage.error(`派发失败：${updated.last_error ?? \'未知原因\'}`)')
    // 失败分支在 success/跳转之前 return
    const fail_idx = VIEW.indexOf("updated.last_status === 'failed'")
    const success_idx = VIEW.indexOf("ElMessage.success('已派发一次')")
    expect(fail_idx).toBeGreaterThan(0)
    expect(success_idx).toBeGreaterThan(fail_idx)
    expect(VIEW_LF).toContain('return\n    }\n    ElMessage.success')
  })

  it('不重排 IA / 不加其它动作：操作列仍是 立即运行/编辑/暂停/删除', () => {
    expect(VIEW).toContain('立即运行')
    expect(VIEW).toContain('删除')
    expect(VIEW).not.toContain('事件日志')
    expect(VIEW).not.toContain('重试本任务')
  })
})