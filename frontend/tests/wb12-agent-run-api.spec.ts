/**
 * 本文件用途：WB-12 AgentRun 读模型 API adapter 单测（纯映射 + HTTP 适配）。
 * 依据：WB-7 已签契约 contracts/openapi/java-api.yaml#taskAgentRuns / AgentRunItem（additive）。
 * 边界：
 *   - 本文件中的 run 对象全部是 **FIXTURE（契约样本）**，按 WB-7 报告 §2.2 的真实序列化示例构造，
 *     只用于 reducer/API 门禁，**不是本卡运行时的后端响应**，不证明真实 E2E；
 *   - 不发真实网络请求（http.get 被 spy 拦截），不冒充真后端/真任务验收。
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, http } from '@/api/request'
import {
  AGENT_RUN_SHORT_ID_LENGTH,
  attempt_label,
  describe_agent_run_error,
  latest_run_by_task,
  listTaskAgentRuns,
  normalize_agent_run_list,
  run_state_label,
  short_agent_run_id,
  type AgentRunItem
} from '@/api/agentRun'

/** FIXTURE（契约样本，非真后端）：字段按 OpenAPI AgentRunItem，值取自 WB-7 报告的真实序列化样例 */
const FIXTURE_RUNS: AgentRunItem[] = [
  {
    agent_run_id: '0c832891-f5c9-4a0c-9a2b-ce895426e3ee',
    task_id: 10714171343,
    parent_task_id: null,
    parent_agent_id: null,
    agent_id: 1,
    agent_name: '百炼助手',
    status: 'done',
    run_state: 'ended',
    attempt_no: 1,
    started_at: null,
    ended_at: '2026-11-23T18:27:20',
    ended_reason: 'completed',
    workspace_path: 'C:\\Users\\Lenovo\\Desktop\\Verbot\\demo-workspace',
    summary: 'FIXTURE 父任务摘要'
  },
  {
    agent_run_id: '1a455e3a-8e32-4c44-9a9a-95c03eec230a',
    task_id: 10714171344,
    parent_task_id: 10714171343,
    parent_agent_id: 1,
    agent_id: 1,
    agent_name: '百炼助手',
    status: 'done',
    run_state: 'ended',
    attempt_no: 1,
    started_at: '2026-11-23T18:27:06',
    ended_at: '2026-11-23T18:27:09',
    ended_reason: 'completed',
    workspace_path: 'C:\\Users\\Lenovo\\Desktop\\Verbot\\demo-workspace',
    summary: 'FIXTURE 子任务 A 摘要'
  },
  {
    agent_run_id: '0fa610a1-5ace-4e0e-b096-e1a9835f5894',
    task_id: 10714171345,
    parent_task_id: 10714171343,
    parent_agent_id: 1,
    agent_id: 1,
    agent_name: '百炼助手',
    status: 'done',
    run_state: 'ended',
    attempt_no: 1,
    started_at: '2026-11-23T18:27:11',
    ended_at: '2026-11-23T18:27:15',
    ended_reason: 'completed',
    workspace_path: 'C:\\Users\\Lenovo\\Desktop\\Verbot\\demo-workspace',
    summary: 'FIXTURE 子任务 B 摘要'
  }
]

/** 只保留 OpenAPI 必填字段的最小行（用于可选字段缺失用例） */
function minimal_run(overrides: Record<string, unknown> = {}): Record<string, unknown> {
  return {
    agent_run_id: 'run-min-1',
    task_id: 501,
    agent_id: 7,
    status: 'executing',
    run_state: 'running',
    attempt_no: 1,
    ...overrides
  }
}

afterEach(() => {
  vi.restoreAllMocks()
})

describe('WB-12 AgentRun API · normalize_agent_run_list', () => {
  it('合法响应：3 行原样映射，父子/attempt/agent_name 保留，服务端排序不重排', () => {
    const data = normalize_agent_run_list({ runs: FIXTURE_RUNS })
    expect(data.runs).toHaveLength(3)
    expect(data.runs.map((run) => run.task_id)).toEqual([10714171343, 10714171344, 10714171345])
    expect(data.runs[0]).toMatchObject({
      agent_run_id: '0c832891-f5c9-4a0c-9a2b-ce895426e3ee',
      task_id: 10714171343,
      parent_task_id: null,
      parent_agent_id: null,
      agent_id: 1,
      agent_name: '百炼助手',
      status: 'done',
      run_state: 'ended',
      attempt_no: 1,
      ended_reason: 'completed'
    })
    expect(data.runs[1]).toMatchObject({
      parent_task_id: 10714171343,
      parent_agent_id: 1,
      started_at: '2026-11-23T18:27:06'
    })
  })

  it('空数组合法（自身与子任务都无 run；不伪造占位）', () => {
    expect(normalize_agent_run_list({ runs: [] })).toEqual({ runs: [] })
  })

  it('data/runs 结构异常 → 抛错（接口漂移不当空结果）', () => {
    expect(() => normalize_agent_run_list(null)).toThrow(/data 不是对象/)
    expect(() => normalize_agent_run_list([])).toThrow(/data 不是对象/)
    expect(() => normalize_agent_run_list({})).toThrow(/data.runs 不是数组/)
    expect(() => normalize_agent_run_list({ runs: 'nope' })).toThrow(/data.runs 不是数组/)
    expect(() => normalize_agent_run_list({ runs: [null] })).toThrow(/第 1 行不是对象/)
  })

  it('必填字段缺失/非法 → 抛错（不造 run_id / 状态 / attempt）', () => {
    expect(() =>
      normalize_agent_run_list({ runs: [minimal_run({ agent_run_id: '' })] })
    ).toThrow(/缺少 agent_run_id/)
    expect(() =>
      normalize_agent_run_list({ runs: [minimal_run({ agent_run_id: undefined })] })
    ).toThrow(/缺少 agent_run_id/)
    expect(() => normalize_agent_run_list({ runs: [minimal_run({ task_id: 0 })] })).toThrow(
      /task_id/
    )
    expect(() => normalize_agent_run_list({ runs: [minimal_run({ agent_id: null })] })).toThrow(
      /agent_id/
    )
    expect(() => normalize_agent_run_list({ runs: [minimal_run({ status: '   ' })] })).toThrow(
      /缺少 status/
    )
    expect(() => normalize_agent_run_list({ runs: [minimal_run({ run_state: undefined })] })).toThrow(
      /缺少 run_state/
    )
    expect(() => normalize_agent_run_list({ runs: [minimal_run({ attempt_no: 0 })] })).toThrow(
      /attempt_no/
    )
  })

  it('可选字段缺失 → null；未知 run_state 保留原文（不猜状态）', () => {
    const data = normalize_agent_run_list({ runs: [minimal_run({ run_state: 'queued' })] })
    expect(data.runs[0]).toEqual({
      agent_run_id: 'run-min-1',
      task_id: 501,
      parent_task_id: null,
      parent_agent_id: null,
      agent_id: 7,
      agent_name: null,
      status: 'executing',
      run_state: 'queued',
      attempt_no: 1,
      started_at: null,
      ended_at: null,
      ended_reason: null,
      workspace_path: null,
      summary: null
    })
  })

  it('可选字段为空白字符串 → null（展示「—」，不冒充内容）', () => {
    const data = normalize_agent_run_list({
      runs: [
        minimal_run({
          agent_name: '   ',
          started_at: '',
          ended_at: '  ',
          ended_reason: '',
          workspace_path: '',
          summary: ''
        })
      ]
    })
    expect(data.runs[0].agent_name).toBeNull()
    expect(data.runs[0].started_at).toBeNull()
    expect(data.runs[0].ended_at).toBeNull()
    expect(data.runs[0].ended_reason).toBeNull()
    expect(data.runs[0].workspace_path).toBeNull()
    expect(data.runs[0].summary).toBeNull()
  })
})

describe('WB-12 AgentRun API · listTaskAgentRuns（FIXTURE，非真后端）', () => {
  it('GET /tasks/{id}/agent-runs：路径 / silent / 信封 data.runs 拆包', async () => {
    const spy = vi.spyOn(http, 'get').mockResolvedValue({ runs: FIXTURE_RUNS })
    const data = await listTaskAgentRuns(10714171343)
    expect(spy).toHaveBeenCalledWith(
      '/api/v1/tasks/10714171343/agent-runs',
      undefined,
      { silent: true }
    )
    expect(data.runs).toHaveLength(3)
    expect(data.runs[0].agent_run_id).toBe(FIXTURE_RUNS[0].agent_run_id)
  })

  it('task_id 非法（0/负数/NaN）→ 拒绝且不发请求（与后端 40001 同口径）', async () => {
    const spy = vi.spyOn(http, 'get')
    await expect(listTaskAgentRuns(0)).rejects.toMatchObject({ code: 400 })
    await expect(listTaskAgentRuns(-3)).rejects.toBeInstanceOf(ApiError)
    await expect(listTaskAgentRuns(Number.NaN)).rejects.toMatchObject({ code: 400 })
    expect(spy).not.toHaveBeenCalled()
  })

  it('接口漂移（runs 非数组）→ reject，不静默成空', async () => {
    vi.spyOn(http, 'get').mockResolvedValue({ runs: null })
    await expect(listTaskAgentRuns(42)).rejects.toThrow(/data.runs 不是数组/)
  })
})

describe('WB-12 AgentRun API · latest_run_by_task', () => {
  it('同一 task 多 attempt 取 attempt_no 最大者；不同 task 互不影响', () => {
    const child = FIXTURE_RUNS[1]
    const retry: AgentRunItem = {
      ...child,
      agent_run_id: 'retry-attempt-2-run',
      attempt_no: 2
    }
    const map = latest_run_by_task([child, retry, FIXTURE_RUNS[0]])
    expect(map.get(10714171344)?.agent_run_id).toBe('retry-attempt-2-run')
    expect(map.get(10714171344)?.attempt_no).toBe(2)
    expect(map.get(10714171343)?.attempt_no).toBe(1)
    expect(map.size).toBe(2)
    expect(latest_run_by_task([]).size).toBe(0)
  })

  it('同 attempt 取响应中靠后的行（契约排序 attempt,id 升序）', () => {
    const first = { ...FIXTURE_RUNS[1], agent_run_id: 'same-attempt-first' }
    const second = { ...FIXTURE_RUNS[1], agent_run_id: 'same-attempt-second' }
    const map = latest_run_by_task([first, second])
    expect(map.get(10714171344)?.agent_run_id).toBe('same-attempt-second')
  })
})

describe('WB-12 AgentRun API · 展示辅助（缺失「—」，不造数据）', () => {
  it('短码：UUID 取前 8 位；短 ID 原样；缺失/空白为空串（组件显示「—」）', () => {
    expect(AGENT_RUN_SHORT_ID_LENGTH).toBe(8)
    expect(short_agent_run_id('0c832891-f5c9-4a0c-9a2b-ce895426e3ee')).toBe('0c832891')
    expect(short_agent_run_id('run-1')).toBe('run-1')
    expect(short_agent_run_id('  1a455e3a-8e32  ')).toBe('1a455e3a')
    expect(short_agent_run_id(null)).toBe('')
    expect(short_agent_run_id(undefined)).toBe('')
    expect(short_agent_run_id('   ')).toBe('')
  })

  it('run_state 标签：契约枚举中文；未知原样；缺失「—」', () => {
    expect(run_state_label('pending')).toBe('待运行')
    expect(run_state_label('running')).toBe('运行中')
    expect(run_state_label('ended')).toBe('已结束')
    expect(run_state_label('queued')).toBe('queued')
    expect(run_state_label(null)).toBe('—')
    expect(run_state_label('  ')).toBe('—')
  })

  it('attempt 展示：正数 #n；缺失/非法「—」', () => {
    expect(attempt_label(1)).toBe('#1')
    expect(attempt_label(3)).toBe('#3')
    expect(attempt_label(null)).toBe('—')
    expect(attempt_label(undefined)).toBe('—')
    expect(attempt_label(0)).toBe('—')
    expect(attempt_label(-2)).toBe('—')
  })

  it('降级文案：404/400/401 明确；其它保留原因', () => {
    expect(describe_agent_run_error(new ApiError(40401, '任务不存在'))).toContain('404')
    expect(describe_agent_run_error(new ApiError(404, 'Not Found'))).toContain('404')
    expect(describe_agent_run_error(new ApiError(40001, '参数错误'))).toContain('400')
    expect(describe_agent_run_error(new ApiError(40101, '未登录'))).toContain('401')
    expect(describe_agent_run_error(new ApiError(50001, '服务器错误'))).toBe('服务器错误')
    expect(describe_agent_run_error(new Error('network down'))).toBe('network down')
    expect(describe_agent_run_error('oops')).toBe('AgentRun 读模型加载失败')
  })
})