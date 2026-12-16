/**
 * 本文件用途：WB-7A Stage A 自动拆解前端门禁（类型门禁 + API 端点门禁）。
 * 依据：WB-7A 卡 §5 —— decompose 零副作用、不改任务状态；只有确认后才走 superviseTask。
 * 说明：自动拆解 UI 入口原在任务详情抽屉内；抽屉整体下线后本文件只保留 API/类型契约门禁。
 */
import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'
import type {
  TaskDecomposeData,
  TaskDecomposeRequest,
  TaskDecomposeSubtask
} from '@/api/task'

const API = readFileSync(new URL('../src/api/task.ts', import.meta.url), 'utf8')

describe('WB-7A api/task.ts · decomposeTask', () => {
  it('新增类型与调用：POST /api/v1/tasks/{id}/decompose，默认 silent + 40s 超时', () => {
    expect(API).toContain('export interface TaskDecomposeRequest')
    expect(API).toContain('export interface TaskDecomposeSubtask')
    expect(API).toContain('export interface TaskDecomposeData')
    expect(API).toContain('export function decomposeTask(')
    expect(API).toContain('`/api/v1/tasks/${task_id}/decompose`')
    expect(API).toContain('DECOMPOSE_TIMEOUT_MS = 40000')
    expect(API).toMatch(/options: RequestOptions = \{ silent: true \}/)
  })

  it('类型契约：max_subtasks/instruction、agent_id/description/depends_on/reason', () => {
    const request: TaskDecomposeRequest = { max_subtasks: 3, instruction: '优先只读' }
    const subtask: TaskDecomposeSubtask = {
      agent_id: 7,
      description: '审查接口命名',
      depends_on: [0],
      reason: '只读审查'
    }
    const data: TaskDecomposeData = { subtasks: [subtask] }
    expect(request.max_subtasks).toBe(3)
    expect(data.subtasks[0].depends_on).toEqual([0])
  })
})
