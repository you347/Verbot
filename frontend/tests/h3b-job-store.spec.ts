/**
 * 本文件用途：H3B-F 前端 Job UI 门禁（JobStore 行为 + JobOutput/TaskDrawer/WS 接线）。
 * 依据：doc/电子规划/ag/cards/H3B-F-FRONTEND-JOB-UI.md；
 *       contracts/ws/events.md §5.12/5.13；contracts/openapi/java-api.yaml Job* DTO。
 * 覆盖：
 *   1. Job 列表按 task_id 索引；详情轮询单飞、退避 1/2/4/8s、visibility 暂停/恢复、终态停止；
 *   2. WS job_output_available 按 (job_id, stream) 的 seq 去重；HTTP 游标追加/eof/truncated/410；
 *   3. 游标缺口（next_cursor != cursor + UTF-8 字节数）重载该流；
 *   4. 取消状态机 idle→requesting→cancel_requested→cancelled/cancel_failed，未确认不显示安全停止；
 *   5. 人工重试门禁/确认/单飞/成功入列并轮询/409 错误可见；
 *   6. 组件/WS 接线静态门禁（仓库测试底座禁止 import .vue，沿用 readFileSync 风格）。
 * 说明：HTTP adapter 用 vi.mock 桩掉，不是真实后端/浏览器 E2E（由 Gate 3B 负责）。
 */
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { ApiError } from '@/api/request'
import type { JobCancelData, JobOutputData, JobPublic, JobRetryData } from '@/api/job'
import type { JobOutputAvailableEventData, JobStatusEventData } from '@/ws/client'

vi.mock('@/api/job', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/job')>()
  return {
    ...actual,
    listJobs: vi.fn(),
    getJob: vi.fn(),
    getJobOutput: vi.fn(),
    cancelJob: vi.fn(),
    retryJob: vi.fn()
  }
})

import {
  cancelJob,
  getJob,
  getJobOutput,
  isRetryableJobState,
  isTerminalJobState,
  jobStateLabel,
  listJobs,
  retryJob
} from '@/api/job'
import { JOB_POLL_DELAYS_MS, useJobStore } from '@/stores/job'

const mocked_list = vi.mocked(listJobs)
const mocked_get = vi.mocked(getJob)
const mocked_output = vi.mocked(getJobOutput)
const mocked_cancel = vi.mocked(cancelJob)
const mocked_retry = vi.mocked(retryJob)

const TASK_ID = 7
const JOB_ID = '3f2b8c1e-9d4a-4c6e-8b7a-1f0e2d3c4b5a'
const JOB_ID_2 = '8a1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d'

/* -------------------------------------------------------------------------- */
/* Fixtures                                                                    */
/* -------------------------------------------------------------------------- */

function job(overrides: Partial<JobPublic> = {}): JobPublic {
  return {
    job_id: JOB_ID,
    task_id: TASK_ID,
    run_id: 'run-1',
    retry_of_job_id: null,
    retry_depth: 0,
    agent_id: 3,
    tool: 'shell_exec',
    state: 'running',
    attempt_no: 1,
    timeout_seconds: 900,
    exit_code: null,
    timed_out: false,
    cancelled: false,
    truncated: false,
    stdout_bytes: 0,
    stderr_bytes: 0,
    error_code: null,
    error_message: null,
    cancel_requested_at: null,
    created_at: '2026-11-28T10:00:00.000Z',
    started_at: null,
    finished_at: null,
    output_retention_until: null,
    ...overrides
  }
}

function output(overrides: Partial<JobOutputData> = {}): JobOutputData {
  return {
    job_id: JOB_ID,
    stream: 'stdout',
    chunk: '',
    next_cursor: 0,
    eof: false,
    truncated: false,
    total_bytes: 0,
    ...overrides
  }
}

function status_event(
  overrides: Partial<JobStatusEventData> = {}
): JobStatusEventData {
  return {
    job_id: JOB_ID,
    task_id: TASK_ID,
    state: 'running',
    exit_code: null,
    error_code: null,
    stdout_bytes: 0,
    stderr_bytes: 0,
    ...overrides
  }
}

function hint(
  overrides: Partial<JobOutputAvailableEventData> = {}
): JobOutputAvailableEventData {
  return {
    job_id: JOB_ID,
    stream: 'stdout',
    offset: 0,
    length: 5,
    seq: 1,
    final: false,
    ...overrides
  }
}

function cancel_data(overrides: Partial<JobCancelData> = {}): JobCancelData {
  return {
    job_id: JOB_ID,
    state: 'cancel_requested',
    confirmed: false,
    ...overrides
  }
}

function retry_data(overrides: Partial<JobRetryData> = {}): JobRetryData {
  return {
    job: job({
      job_id: JOB_ID_2,
      state: 'queued',
      retry_of_job_id: JOB_ID,
      retry_depth: 1,
      created_at: '2026-11-28T10:01:00.000Z'
    }),
    retried_from: JOB_ID,
    retry_depth: 1,
    ...overrides
  }
}

function deferred<T>(): {
  promise: Promise<T>
  resolve: (value: T) => void
  reject: (reason?: unknown) => void
} {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

let store: ReturnType<typeof useJobStore> | null = null

beforeEach(() => {
  setActivePinia(createPinia())
  vi.useFakeTimers()
  vi.resetAllMocks()
  mocked_output.mockResolvedValue(output())
})

afterEach(() => {
  store?.dispose()
  store = null
  vi.useRealTimers()
  vi.resetAllMocks()
})

/* -------------------------------------------------------------------------- */
/* 纯函数                                                                      */
/* -------------------------------------------------------------------------- */

describe('H3B-F api/job · 状态词表与终态判定', () => {
  it('终态集合与契约一致；unknown 非终态', () => {
    for (const state of ['succeeded', 'failed', 'timed_out', 'cancelled', 'cancel_failed']) {
      expect(isTerminalJobState(state)).toBe(true)
    }
    for (const state of ['queued', 'running', 'cancel_requested', 'unknown', '', null]) {
      expect(isTerminalJobState(state)).toBe(false)
    }
  })

  it('中文标签覆盖九态，未知不冒充真实状态', () => {
    expect(jobStateLabel('queued')).toBe('排队中')
    expect(jobStateLabel('cancel_requested')).toBe('取消请求中')
    expect(jobStateLabel('cancelled')).toBe('已取消')
    expect(jobStateLabel('cancel_failed')).toBe('取消失败')
    expect(jobStateLabel('bogus')).toBe('状态未知')
    expect(jobStateLabel(null)).toBe('状态未知')
  })

  it('人工重试仅放行 failed/timed_out，unknown/cancelled/cancel_failed 均禁止', () => {
    expect(isRetryableJobState('failed')).toBe(true)
    expect(isRetryableJobState('timed_out')).toBe(true)
    for (const state of [
      'queued',
      'running',
      'cancel_requested',
      'succeeded',
      'unknown',
      'cancelled',
      'cancel_failed',
      '',
      null
    ]) {
      expect(isRetryableJobState(state)).toBe(false)
    }
  })
})

/* -------------------------------------------------------------------------- */
/* 列表 / 轮询                                                                 */
/* -------------------------------------------------------------------------- */

describe('H3B-F JobStore · 索引与单飞轮询', () => {
  it('fetchJobs 按 task_id 索引，并启动单飞轮询（在途期间不重复 getJob）', async () => {
    const pending = deferred<JobPublic>()
    mocked_list.mockResolvedValue({ jobs: [job({ state: 'running' })], next_cursor: null })
    mocked_get.mockReturnValue(pending.promise)

    store = useJobStore()
    await store.fetchJobs(TASK_ID)

    expect(mocked_list).toHaveBeenCalledWith({ task_id: TASK_ID, limit: 50 })
    expect(store.jobs.size).toBe(1)
    expect(store.jobsForTask(TASK_ID).map((row) => row.job_id)).toEqual([JOB_ID])
    expect(store.jobsForTask(999)).toEqual([])
    expect(store.activeJobIds).toEqual([JOB_ID])

    // 1s 后第一次刷新进入在途
    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[0])
    expect(mocked_get).toHaveBeenCalledTimes(1)

    // 在途期间即使时间推进也不并发
    await vi.advanceTimersByTimeAsync(5000)
    expect(mocked_get).toHaveBeenCalledTimes(1)

    pending.resolve(job({ state: 'running' }))
    await pending.promise
    await Promise.resolve()

    // 成功后按第二档 2s 续排
    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[1])
    expect(mocked_get).toHaveBeenCalledTimes(2)
  })

  it('退避 1s→2s→4s→8s 上限（每次成功后进入下一档）', async () => {
    mocked_list.mockResolvedValue({ jobs: [job({ state: 'running' })], next_cursor: null })
    mocked_get.mockResolvedValue(job({ state: 'running' }))

    store = useJobStore()
    await store.fetchJobs(TASK_ID)

    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[0])
    expect(mocked_get).toHaveBeenCalledTimes(1)

    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[1] - 1)
    expect(mocked_get).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(1)
    expect(mocked_get).toHaveBeenCalledTimes(2)

    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[2] - 1)
    expect(mocked_get).toHaveBeenCalledTimes(2)
    await vi.advanceTimersByTimeAsync(1)
    expect(mocked_get).toHaveBeenCalledTimes(3)

    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[3] - 1)
    expect(mocked_get).toHaveBeenCalledTimes(3)
    await vi.advanceTimersByTimeAsync(1)
    expect(mocked_get).toHaveBeenCalledTimes(4)

    // 上限保持 8s（不继续增长到 16s）
    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[3] - 1)
    expect(mocked_get).toHaveBeenCalledTimes(4)
    await vi.advanceTimersByTimeAsync(1)
    expect(mocked_get).toHaveBeenCalledTimes(5)
  })

  it('visibility 暂停/恢复：隐藏时零轮询，恢复后 1s 内重新拉取', async () => {
    mocked_list.mockResolvedValue({ jobs: [job({ state: 'running' })], next_cursor: null })
    mocked_get.mockResolvedValue(job({ state: 'running' }))

    store = useJobStore()
    await store.fetchJobs(TASK_ID)
    store.pausePolling()

    await vi.advanceTimersByTimeAsync(60_000)
    expect(mocked_get).not.toHaveBeenCalled()

    store.resumePolling()
    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[0])
    expect(mocked_get).toHaveBeenCalledTimes(1)
  })

  it('终态刷新后停止轮询（不再续排 timer）', async () => {
    mocked_list.mockResolvedValue({ jobs: [job({ state: 'queued' })], next_cursor: null })
    mocked_get.mockResolvedValue(job({ state: 'succeeded', exit_code: 0 }))

    store = useJobStore()
    await store.fetchJobs(TASK_ID)
    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[0])

    expect(mocked_get).toHaveBeenCalledTimes(1)
    expect(store.activeJobIds).toEqual([])
    expect(store.jobs.get(JOB_ID)?.state).toBe('succeeded')

    await vi.advanceTimersByTimeAsync(60_000)
    expect(mocked_get).toHaveBeenCalledTimes(1)
  })

  it('dispose 清理 timer：之后不再发详情请求', async () => {
    mocked_list.mockResolvedValue({ jobs: [job({ state: 'running' })], next_cursor: null })
    mocked_get.mockResolvedValue(job({ state: 'running' }))

    store = useJobStore()
    await store.fetchJobs(TASK_ID)
    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[0])
    expect(mocked_get).toHaveBeenCalledTimes(1)

    store.dispose()
    await vi.advanceTimersByTimeAsync(60_000)
    expect(mocked_get).toHaveBeenCalledTimes(1)
  })
})

/* -------------------------------------------------------------------------- */
/* 输出游标                                                                    */
/* -------------------------------------------------------------------------- */

describe('H3B-F JobStore · 输出游标与 WS 提示', () => {
  it('job_output_available 按 seq 去重；新 seq 从本地 cursor 续拉并追加', async () => {
    mocked_output
      .mockResolvedValueOnce(
        output({ chunk: 'hello', next_cursor: 5, total_bytes: 5, eof: false })
      )
      .mockResolvedValueOnce(
        output({ chunk: '', next_cursor: 5, total_bytes: 5, eof: true })
      )

    store = useJobStore()
    expect(store.applyOutputAvailable(hint({ seq: 1 }))).toBe(true)
    await vi.advanceTimersByTimeAsync(0)
    await Promise.resolve()
    expect(mocked_output).toHaveBeenCalledTimes(1)
    expect(mocked_output.mock.calls[0][1]).toMatchObject({ stream: 'stdout', cursor: 0 })

    // 重复 seq 丢弃（不重复拉取）
    expect(store.applyOutputAvailable(hint({ seq: 1 }))).toBe(false)
    await vi.advanceTimersByTimeAsync(0)
    expect(mocked_output).toHaveBeenCalledTimes(1)

    // 新 seq：从 cursor=5 续拉
    expect(store.applyOutputAvailable(hint({ seq: 2, offset: 5, length: 0 }))).toBe(true)
    await vi.advanceTimersByTimeAsync(0)
    await Promise.resolve()
    expect(mocked_output).toHaveBeenCalledTimes(2)
    expect(mocked_output.mock.calls[1][1]).toMatchObject({ stream: 'stdout', cursor: 5 })

    const view = store.streamOf(JOB_ID, 'stdout')
    expect(view?.text).toBe('hello')
    expect(view?.cursor).toBe(5)
    expect(view?.eof).toBe(true)
    expect(view?.pending_seq).toBe(2)
  })

  it('响应 next_cursor 与预期（cursor + UTF-8 字节数）不一致时重载该流', async () => {
    mocked_output
      .mockReset()
      .mockResolvedValueOnce(
        output({ chunk: 'abc', next_cursor: 10, total_bytes: 10, eof: false })
      )
      .mockResolvedValueOnce(
        output({ chunk: 'abcd', next_cursor: 4, total_bytes: 4, eof: true })
      )

    store = useJobStore()
    await store.pullOutput(JOB_ID, 'stdout')

    expect(mocked_output.mock.calls[0][1]).toMatchObject({ cursor: 0 })
    // 缺口后从 0 重载
    expect(mocked_output.mock.calls[1][1]).toMatchObject({ cursor: 0 })
    const view = store.streamOf(JOB_ID, 'stdout')
    expect(view?.text).toBe('abcd')
    expect(view?.cursor).toBe(4)
    expect(view?.eof).toBe(true)
  })

  it('按 cursor 追加多页；保留 truncated/eof 标记', async () => {
    mocked_output
      .mockReset()
      .mockResolvedValueOnce(
        output({ chunk: 'out-1', next_cursor: 5, total_bytes: 10, truncated: true })
      )
      .mockResolvedValueOnce(
        output({ chunk: 'out-2', next_cursor: 10, total_bytes: 10, eof: true })
      )

    store = useJobStore()
    await store.pullOutput(JOB_ID, 'stdout')

    expect(mocked_output.mock.calls[1][1]).toMatchObject({ cursor: 5 })
    const view = store.streamOf(JOB_ID, 'stdout')
    expect(view?.text).toBe('out-1out-2')
    expect(view?.cursor).toBe(10)
    expect(view?.truncated).toBe(true)
    expect(view?.eof).toBe(true)
  })

  it('410 标记输出过期并停止后续拉取', async () => {
    mocked_output.mockReset().mockRejectedValue(new ApiError(410, 'OUTPUT_EXPIRED'))

    store = useJobStore()
    await store.pullOutput(JOB_ID, 'stdout')

    const view = store.streamOf(JOB_ID, 'stdout')
    expect(view?.expired).toBe(true)
    expect(view?.eof).toBe(true)
    expect(view?.error).toBe('')

    await store.pullOutput(JOB_ID, 'stdout')
    expect(mocked_output).toHaveBeenCalledTimes(1)
  })

  it('resetOutputSeqBaselines 后同一 seq 可再次被接受（新 WS 连接口径）', () => {
    mocked_output.mockResolvedValue(output({ eof: true }))
    store = useJobStore()
    expect(store.applyOutputAvailable(hint({ seq: 3 }))).toBe(true)
    expect(store.applyOutputAvailable(hint({ seq: 3 }))).toBe(false)
    store.resetOutputSeqBaselines()
    expect(store.applyOutputAvailable(hint({ seq: 3 }))).toBe(true)
  })
})

/* -------------------------------------------------------------------------- */
/* WS job_status                                                              */
/* -------------------------------------------------------------------------- */

describe('H3B-F JobStore · job_status upsert', () => {
  it('upsert 到 jobs map 与 task 索引；终态不可回退到非终态', () => {
    store = useJobStore()
    store.applyJobStatus(status_event({ state: 'running', stdout_bytes: 10 }))
    expect(store.jobs.get(JOB_ID)?.state).toBe('running')
    expect(store.jobs.get(JOB_ID)?.stdout_bytes).toBe(10)
    expect(store.jobsForTask(TASK_ID)).toHaveLength(1)

    store.applyJobStatus(status_event({ state: 'succeeded', exit_code: 0 }))
    expect(store.jobs.get(JOB_ID)?.state).toBe('succeeded')

    // 晚到的旧事件不得把终态改回 running
    store.applyJobStatus(status_event({ state: 'running', stdout_bytes: 99 }))
    expect(store.jobs.get(JOB_ID)?.state).toBe('succeeded')
    expect(store.activeJobIds).toEqual([])
  })

  it('H2-03/L3：事件自带 retry 元数据时直接落库（不等 HTTP 刷新）', () => {
    store = useJobStore()
    const original = '11111111-1111-1111-1111-111111111111'
    store.applyJobStatus(
      status_event({ state: 'running', retry_of_job_id: original, retry_depth: 2 })
    )
    expect(store.jobs.get(JOB_ID)?.retry_of_job_id).toBe(original)
    expect(store.jobs.get(JOB_ID)?.retry_depth).toBe(2)
  })

  it('H2-03/L3：缺省字段视为首跑，且不覆盖已有的重试来源', () => {
    store = useJobStore()
    const original = '22222222-2222-2222-2222-222222222222'
    store.applyJobStatus(
      status_event({ state: 'running', retry_of_job_id: original, retry_depth: 1 })
    )
    // 旧服务端/丢字段的后续事件：保留已知来源，depth 不被抹成 0
    store.applyJobStatus(status_event({ state: 'running' }))
    expect(store.jobs.get(JOB_ID)?.retry_of_job_id).toBe(original)
    expect(store.jobs.get(JOB_ID)?.retry_depth).toBe(1)

    store.applyJobStatus(status_event({ job_id: JOB_ID_2, state: 'queued' }))
    expect(store.jobs.get(JOB_ID_2)?.retry_of_job_id).toBeNull()
    expect(store.jobs.get(JOB_ID_2)?.retry_depth).toBe(0)
  })
})

/* -------------------------------------------------------------------------- */
/* 取消状态机                                                                  */
/* -------------------------------------------------------------------------- */

describe('H3B-F JobStore · 取消状态机', () => {
  it('running 取消：requesting → cancel_requested（confirmed=false 不显示安全停止）→ cancelled', async () => {
    store = useJobStore()
    store.applyJobStatus(status_event({ state: 'running' }))
    mocked_cancel.mockResolvedValue(cancel_data({ state: 'cancel_requested', confirmed: false }))

    const pending = store.cancelJob(JOB_ID)
    expect(store.cancelViewOf(JOB_ID)?.state).toBe('requesting')
    expect(store.cancelViewOf(JOB_ID)?.confirmed).toBe(false)

    const data = await pending
    expect(data?.confirmed).toBe(false)
    expect(store.cancelViewOf(JOB_ID)?.state).toBe('cancel_requested')
    expect(store.cancelViewOf(JOB_ID)?.confirmed).toBe(false)
    expect(store.isCancelConfirmed(JOB_ID)).toBe(false)

    // WS 确认 cancelled 后才允许「已安全停止」
    store.applyJobStatus(status_event({ state: 'cancelled' }))
    expect(store.cancelViewOf(JOB_ID)?.state).toBe('cancelled')
    expect(store.cancelViewOf(JOB_ID)?.confirmed).toBe(true)
    expect(store.isCancelConfirmed(JOB_ID)).toBe(true)
  })

  it('cancel_requested 后服务端先完成 succeeded → cancel_failed（不保留等待停止假象）', async () => {
    store = useJobStore()
    store.applyJobStatus(status_event({ state: 'running' }))
    mocked_cancel.mockResolvedValue(cancel_data({ state: 'cancel_requested', confirmed: false }))
    await store.cancelJob(JOB_ID)
    expect(store.cancelViewOf(JOB_ID)?.state).toBe('cancel_requested')

    store.applyJobStatus(status_event({ state: 'succeeded', exit_code: 0 }))
    expect(store.cancelViewOf(JOB_ID)?.state).toBe('cancel_failed')
    expect(store.cancelViewOf(JOB_ID)?.confirmed).toBe(false)
    expect(store.cancelViewOf(JOB_ID)?.error).toContain('未确认取消')
    expect(store.isCancelConfirmed(JOB_ID)).toBe(false)
  })

  it('queued 取消：服务端 cancelled+confirmed=true 直接进入 cancelled', async () => {
    store = useJobStore()
    store.applyJobStatus(status_event({ state: 'queued' }))
    mocked_cancel.mockResolvedValue(cancel_data({ state: 'cancelled', confirmed: true }))

    const data = await store.cancelJob(JOB_ID)
    expect(data?.confirmed).toBe(true)
    expect(store.cancelViewOf(JOB_ID)?.state).toBe('cancelled')
    expect(store.isCancelConfirmed(JOB_ID)).toBe(true)
    expect(store.jobs.get(JOB_ID)?.state).toBe('cancelled')
  })

  it('409 JOB_UNKNOWN → cancel_failed（不假确认）', async () => {
    store = useJobStore()
    store.applyJobStatus(status_event({ state: 'unknown' }))
    mocked_cancel.mockRejectedValue(new ApiError(409, 'JOB_UNKNOWN'))

    const data = await store.cancelJob(JOB_ID)
    expect(data).toBeNull()
    expect(store.cancelViewOf(JOB_ID)?.state).toBe('cancel_failed')
    expect(store.cancelViewOf(JOB_ID)?.confirmed).toBe(false)
    expect(store.cancelViewOf(JOB_ID)?.error).toContain('状态未知')
    expect(store.isCancelConfirmed(JOB_ID)).toBe(false)
  })

  it('已终态取消幂等返回非 cancelled → cancel_failed，不声称安全停止', async () => {
    store = useJobStore()
    store.applyJobStatus(status_event({ state: 'succeeded' }))
    mocked_cancel.mockResolvedValue(cancel_data({ state: 'succeeded', confirmed: false }))

    await store.cancelJob(JOB_ID)
    expect(store.cancelViewOf(JOB_ID)?.state).toBe('cancel_failed')
    expect(store.cancelViewOf(JOB_ID)?.confirmed).toBe(false)
    expect(store.isCancelConfirmed(JOB_ID)).toBe(false)
  })

  it('requesting 期间重复点击只发一次 HTTP', async () => {
    store = useJobStore()
    store.applyJobStatus(status_event({ state: 'running' }))
    const pending = deferred<JobCancelData>()
    mocked_cancel.mockReturnValue(pending.promise)

    const first = store.cancelJob(JOB_ID)
    const second = store.cancelJob(JOB_ID)
    expect(await second).toBeNull()
    expect(mocked_cancel).toHaveBeenCalledTimes(1)

    pending.resolve(cancel_data())
    await first
  })
})

/* -------------------------------------------------------------------------- */
/* 人工重试                                                                  */
/* -------------------------------------------------------------------------- */

describe('H3B-F JobStore · 人工重试', () => {
  it('成功后保留原 Job，新 Job 入列表并启动轮询', async () => {
    const source = job({ state: 'failed', finished_at: '2026-11-28T10:00:30.000Z' })
    const created = retry_data()
    mocked_list.mockResolvedValue({ jobs: [source], next_cursor: null })
    mocked_retry.mockResolvedValue(created)
    mocked_get.mockResolvedValue(created.job)

    store = useJobStore()
    await store.fetchJobs(TASK_ID)
    const result = await store.retryJob(JOB_ID)

    expect(mocked_retry).toHaveBeenCalledWith(JOB_ID)
    expect(result?.job.job_id).toBe(JOB_ID_2)
    expect(store.jobs.get(JOB_ID)?.state).toBe('failed')
    expect(store.jobsForTask(TASK_ID).map((row) => row.job_id)).toEqual([JOB_ID_2, JOB_ID])
    expect(store.jobs.get(JOB_ID_2)).toMatchObject({
      retry_of_job_id: JOB_ID,
      retry_depth: 1,
      state: 'queued'
    })
    expect(store.activeJobIds).toEqual([JOB_ID_2])
    expect(store.retryErrorOf(JOB_ID)).toBe('')
    expect(store.isJobRetrying(JOB_ID)).toBe(false)

    await vi.advanceTimersByTimeAsync(JOB_POLL_DELAYS_MS[0] - 1)
    expect(mocked_get).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(mocked_get).toHaveBeenCalledTimes(1)
    expect(mocked_get).toHaveBeenCalledWith(JOB_ID_2)
  })

  it('同一原 Job 重试请求单飞，重复调用只发一次 HTTP', async () => {
    mocked_list.mockResolvedValue({ jobs: [job({ state: 'timed_out' })], next_cursor: null })
    const pending = deferred<JobRetryData>()
    mocked_retry.mockReturnValue(pending.promise)

    store = useJobStore()
    await store.fetchJobs(TASK_ID)
    const first = store.retryJob(JOB_ID)
    const second = store.retryJob(JOB_ID)

    expect(store.isJobRetrying(JOB_ID)).toBe(true)
    expect(mocked_retry).toHaveBeenCalledTimes(1)

    pending.resolve(retry_data())
    await first
    await second
    expect(store.isJobRetrying(JOB_ID)).toBe(false)
  })

  it.each(['JOB_NOT_RETRYABLE', 'JOB_RETRY_LIMIT'])(
    '409 %s 错误内联可见，不创建新 Job 也不启动轮询',
    async (code) => {
      mocked_list.mockResolvedValue({ jobs: [job({ state: 'failed' })], next_cursor: null })
      mocked_retry.mockRejectedValue(new ApiError(409, code))

      store = useJobStore()
      await store.fetchJobs(TASK_ID)
      const result = await store.retryJob(JOB_ID)

      expect(result).toBeNull()
      expect(store.retryErrorOf(JOB_ID)).toContain('409')
      expect(store.retryErrorOf(JOB_ID)).toContain(code)
      expect(store.jobsForTask(TASK_ID).map((row) => row.job_id)).toEqual([JOB_ID])
      expect(store.isJobRetrying(JOB_ID)).toBe(false)
      await vi.advanceTimersByTimeAsync(60_000)
      expect(mocked_get).not.toHaveBeenCalled()
    }
  )

  it.each(['unknown', 'cancelled', 'cancel_failed'] as const)(
    '%s 状态在 Store 侧拒绝重试，错误可见且不发 HTTP',
    async (state) => {
      mocked_list.mockResolvedValue({ jobs: [job({ state })], next_cursor: null })
      store = useJobStore()
      await store.fetchJobs(TASK_ID)

      expect(await store.retryJob(JOB_ID)).toBeNull()
      expect(mocked_retry).not.toHaveBeenCalled()
      expect(store.retryErrorOf(JOB_ID)).toContain('仅失败/超时可重试')
    }
  )
})

/* -------------------------------------------------------------------------- */
/* 组件 / WS 接线（静态门禁）                                                  */
/* -------------------------------------------------------------------------- */

/** 去掉注释后的代码（避免文件头注释里的契约字段/反例文本误伤门禁） */
function code_of(source: string): string {
  return source.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/[^\n]*/g, '')
}

const JOB_API = readFileSync(new URL('../src/api/job.ts', import.meta.url), 'utf8')
const JOB_STORE = readFileSync(new URL('../src/stores/job.ts', import.meta.url), 'utf8')
const JOB_OUTPUT = readFileSync(
  new URL('../src/components/workbench/JobOutput.vue', import.meta.url),
  'utf8'
)
const DRAWER = readFileSync(
  new URL('../src/components/workbench/TaskDrawer.vue', import.meta.url),
  'utf8'
)
const TOOL_CARD = readFileSync(
  new URL('../src/components/workbench/ToolCallCard.vue', import.meta.url),
  'utf8'
)
const WS_CLIENT = readFileSync(new URL('../src/ws/client.ts', import.meta.url), 'utf8')
const TASK_STORE = readFileSync(new URL('../src/stores/task.ts', import.meta.url), 'utf8')

describe('H3B-F api/job · 契约字段与端点', () => {
  it('五个公共端点、重试 DTO 与 JobCancelData.confirmed 存在', () => {
    expect(JOB_API).toContain("'/api/v1/jobs'")
    expect(JOB_API).toContain('/api/v1/jobs/${encodeURIComponent(job_id)}')
    expect(JOB_API).toContain('/output')
    expect(JOB_API).toContain('/cancel')
    expect(JOB_API).toContain('/retry')
    expect(JOB_API).toContain('export interface JobRetryData')
    expect(JOB_API).toContain('job: JobPublic')
    expect(JOB_API).toContain('retried_from: string')
    expect(JOB_API).toContain('retry_depth: number')
    expect(JOB_API).toContain('retry_of_job_id?: string | null')
    expect(JOB_API).toContain('confirmed: boolean')
    expect(JOB_API).toContain('next_cursor')
    expect(JOB_API).toContain('state: JobState')
  })

  it('公共 DTO 不出现内部字段（注释除外）', () => {
    const code = code_of(JOB_API)
    for (const field of [
      'worker_id',
      'fencing_token',
      'container_name',
      'spool_ref',
      'lease_expires_at'
    ]) {
      expect(code).not.toContain(field)
    }
  })
})

describe('H3B-F JobOutput.vue · 渲染与切换流', () => {
  it('stdout/stderr 页签、自动滚动、手动刷新、truncated/eof/过期标记', () => {
    expect(JOB_OUTPUT).toContain('defineProps<{ job_id: string }>()')
    expect(JOB_OUTPUT).toContain('data-job-output-tab="stdout"')
    expect(JOB_OUTPUT).toContain('data-job-output-tab="stderr"')
    expect(JOB_OUTPUT).toContain('select_stream(\'stdout\')')
    expect(JOB_OUTPUT).toContain('select_stream(\'stderr\')')
    expect(JOB_OUTPUT).toContain('data-job-output-auto-scroll')
    expect(JOB_OUTPUT).toContain('v-model="auto_scroll"')
    expect(JOB_OUTPUT).toContain('data-job-output-refresh')
    expect(JOB_OUTPUT).toContain('data-job-output-truncated')
    expect(JOB_OUTPUT).toContain('data-job-output-eof')
    expect(JOB_OUTPUT).toContain('data-job-output-expired')
    expect(JOB_OUTPUT).toContain('store.openJob(props.job_id)')
    expect(JOB_OUTPUT).toContain("store.pullOutput(props.job_id, active_stream.value)")
    // 长文本只渲染末尾窗口，避免 DOM 卡死
    expect(JOB_OUTPUT).toContain('JOB_OUTPUT_DISPLAY_LIMIT')
    expect(JOB_OUTPUT).toContain('text.slice(')
  })

  it('仅失败/超时展示重试，确认重复副作用后才请求，并展示来源/层数/错误', () => {
    expect(JOB_OUTPUT).toContain('isRetryableJobState(job.value?.state)')
    expect(JOB_OUTPUT).toContain('v-if="can_retry"')
    expect(JOB_OUTPUT).toContain('data-job-retry')
    expect(JOB_OUTPUT).toContain('将创建新后台任务并重新执行，可能重复副作用')
    expect(JOB_OUTPUT).toContain('data-job-retry-origin')
    expect(JOB_OUTPUT).toContain('job.retry_depth')
    expect(JOB_OUTPUT).toContain('job.retry_of_job_id')
    expect(JOB_OUTPUT).toContain('data-job-retry-error')
    expect(JOB_OUTPUT).toContain('store.retryErrorOf(props.job_id)')
    const confirm_at = JOB_OUTPUT.indexOf('await ElMessageBox.confirm')
    const retry_at = JOB_OUTPUT.indexOf('await store.retryJob(props.job_id)')
    expect(confirm_at).toBeGreaterThanOrEqual(0)
    expect(retry_at).toBeGreaterThan(confirm_at)
  })
})

describe('H3B-F TaskDrawer · 后台任务区', () => {
  it('按 task_id 拉取；状态徽标/字节数/取消/打开输出', () => {
    expect(DRAWER).toContain("import { useJobStore } from '@/stores/job'")
    expect(DRAWER).toContain('const job_store = useJobStore()')
    expect(DRAWER).toContain('job_store.fetchJobs(id)')
    expect(DRAWER).toContain('data-h3b-jobs')
    expect(DRAWER).toContain('data-h3b-job-cancel')
    expect(DRAWER).toContain('jobStateLabel(job.state)')
    expect(DRAWER).toContain('fmt_bytes(job.stdout_bytes)')
    expect(DRAWER).toContain('job_store.isCancelConfirmed')
    expect(DRAWER).toContain('data-h3b-job-safe')
    expect(DRAWER).toContain('data-h3b-job-pending')
    expect(DRAWER).toContain('<JobOutput')
    expect(DRAWER).toContain('job_store.cancelJob(job.job_id)')
  })

  it('重试按钮沿用状态门禁，确认后提交，并展示新 Job 来源/层数与错误', () => {
    expect(DRAWER).toContain('v-if="isRetryableJobState(job.state)"')
    expect(DRAWER).toContain('data-h3b-job-retry')
    expect(DRAWER).toContain('将创建新后台任务并重新执行，可能重复副作用')
    expect(DRAWER).toContain('data-h3b-job-retry-origin')
    expect(DRAWER).toContain('job.retry_depth')
    expect(DRAWER).toContain('job.retry_of_job_id')
    expect(DRAWER).toContain('data-h3b-job-retry-error')
    expect(DRAWER).toContain('job_store.retryErrorOf(job.job_id)')
    const confirm_at = DRAWER.indexOf('await ElMessageBox.confirm')
    const retry_at = DRAWER.indexOf('await job_store.retryJob(job.job_id)')
    expect(confirm_at).toBeGreaterThanOrEqual(0)
    expect(retry_at).toBeGreaterThan(confirm_at)
  })

  it('只按 task_id 引用，不把 Job 塞进 TaskStore', () => {
    expect(TASK_STORE).not.toContain('useJobStore')
    expect(TASK_STORE).not.toContain('job_status')
    expect(DRAWER).not.toContain('job_store.plan')
  })
})

describe('H3B-F ToolCallCard · 后台任务入口（最小）', () => {
  it('真实 job_id 才显示入口，输出仍走 JobOutput/HTTP', () => {
    expect(TOOL_CARD).toContain("import JobOutput from './JobOutput.vue'")
    expect(TOOL_CARD).toContain('job_id?: string | null')
    expect(TOOL_CARD).toContain('function extract_job_id(')
    expect(TOOL_CARD).toContain('candidates.length === 1')
    expect(TOOL_CARD).toContain('data-h3b-tool-job')
    expect(TOOL_CARD).toContain('<JobOutput')
    // 不把输出正文写进 WS/卡片本地拼接
    expect(TOOL_CARD).not.toContain('job_output_available')
  })
})

describe('H3B-F ws/client.ts · 事件接线', () => {
  it('声明并分发 job_status / job_output_available；新连接清空输出 seq 基线', () => {
    expect(WS_CLIENT).toContain("'job_status'")
    expect(WS_CLIENT).toContain("'job_output_available'")
    expect(WS_CLIENT).toContain('useJobStore().applyJobStatus')
    expect(WS_CLIENT).toContain('useJobStore().applyOutputAvailable')
    expect(WS_CLIENT).toContain('useJobStore().resetOutputSeqBaselines()')
    expect(WS_CLIENT).toContain('exit_code?: number | null')
    expect(WS_CLIENT).toContain('seq: number')
  })
})

describe('H3B-F JobStore · 轮询常量', () => {
  it('退避序列 1/2/4/8s，单次输出页 64KB', async () => {
    expect([...JOB_POLL_DELAYS_MS]).toEqual([1000, 2000, 4000, 8000])
    expect(JOB_STORE).toContain('JOB_OUTPUT_PAGE_BYTES = 65536')
  })
})