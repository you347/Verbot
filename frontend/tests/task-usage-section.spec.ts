// @vitest-environment happy-dom
/**
 * 本文件用途：右栏「成本」块（TaskUsageSection）门禁。
 * 覆盖：
 *   1. loading：请求未返回前明确读取中；
 *   2. 成功：已用/预算、调用次数、平均单次输入、估算行提示、Top 调用（模型 / in/out / 耗时 / 失败 / 估算）；
 *   3. 缓存字段 cached_* 为 null 时整行隐藏（不写 0），非 null 时展示；
 *   4. 缓存命中率：cache_hit_rate 非 null 才写百分比；cache_reported_rows=0 → 「缓存未上报」，绝不写 0%；
 *   5. 工具统计：tool_calls>0 才显示「工具 N 次 · 成功 X · 失败 Y · 重复 Z」；
 *   6. 上下文指标：近 3 轮输入中位数 / 每轮输入变化（保留正负号），缺失隐藏；
 *   7. 按 run 列表：按接口顺序、attempt 缺失回退 run 短码 / 「无 run」，runs 为空整块隐藏；
 *   8. token_budget=null → 「未设预算 · 已用 X」，不伪造预算入口；
 *   9. 空数据（llm_calls=0）→ 「暂无调用记录」，不造行；
 *  10. 503 / 网络失败 / 404 → 「成本数据暂不可用」+ 重试，重试成功后回到 data；
 *  11. 切换 task_id：旧请求迟到结果被 seq 丢弃；
 *  12. 参数校验：task_id 非正整数 / top 越界时不发请求。
 * 边界：全部响应为 FIXTURE（手工构造的契约样本）；只 mock @/api/taskUsage，不碰网络。
 */
import { createApp, h, nextTick, ref, type App } from 'vue'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '@/api/request'
import type { TaskUsageData, TopCall, UsageRun } from '@/api/taskUsage'

const usage_mock = vi.hoisted(() => ({ getTaskUsage: vi.fn() }))

vi.mock('@/api/taskUsage', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/api/taskUsage')>()
  return { ...actual, getTaskUsage: usage_mock.getTaskUsage }
})

import TaskUsageSection from '@/components/workbench/TaskUsageSection.vue'

/* -------------------------------------------------------------------------- */
/* FIXTURE（契约样本，非真实后端数据）                                          */
/* -------------------------------------------------------------------------- */

const TASK_ID = 7

function call(overrides: Partial<TopCall> = {}): TopCall {
  return {
    id: 1,
    run_id: null,
    model_name: 'qwen3-coder',
    input_tokens: 60000,
    output_tokens: 8000,
    llm_calls: 1,
    duration_ms: 2400,
    success: true,
    is_estimated: false,
    cached_input_tokens: null,
    created_at: '2026-12-10T10:05:00',
    ...overrides
  }
}

function run(overrides: Partial<UsageRun> = {}): UsageRun {
  return {
    run_id: 'run_abc12345',
    attempt_no: 1,
    input_tokens: 80000,
    output_tokens: 12000,
    llm_calls: 8,
    estimated_rows: 0,
    average_input_tokens: 10000,
    cached_input_tokens: null,
    cache_reported_rows: 0,
    cache_hit_rate: null,
    started_at: '2026-12-10T10:00:00',
    ended_at: '2026-12-10T10:04:00',
    ...overrides
  }
}

function usage(overrides: Partial<TaskUsageData> = {}): TaskUsageData {
  return {
    task_id: TASK_ID,
    token_budget: 200000,
    input_tokens: 123456,
    output_tokens: 23456,
    llm_calls: 12,
    estimated_rows: 2,
    average_input_tokens: 10288,
    cached_input_tokens: null,
    cache_creation_input_tokens: null,
    cache_reported_rows: 0,
    cache_hit_rate: null,
    tool_calls: 0,
    tool_success: 0,
    tool_failed: 0,
    duplicate_tool_calls: 0,
    recent_median_input_tokens: null,
    first_input_tokens: 60000,
    last_input_tokens: 180000,
    input_growth_per_turn: null,
    top_calls: [
      call({ run_id: 'run_abc12345' }),
      call({
        id: 2,
        run_id: null,
        model_name: 'deepseek-v3',
        input_tokens: 40000,
        output_tokens: 4000,
        duration_ms: 700,
        success: false,
        is_estimated: true,
        cached_input_tokens: 1000,
        created_at: '2026-12-10T10:03:00'
      })
    ],
    runs: [],
    by_model: [
      {
        model_name: 'qwen3-coder',
        input_tokens: 80000,
        output_tokens: 12000,
        llm_calls: 8,
        estimated_rows: 0
      },
      {
        model_name: 'deepseek-v3',
        input_tokens: 43456,
        output_tokens: 11456,
        llm_calls: 4,
        estimated_rows: 2
      }
    ],
    ...overrides
  }
}

interface Deferred<T> {
  promise: Promise<T>
  resolve: (value: T) => void
  reject: (reason?: unknown) => void
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void
  let reject!: (reason?: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

/* -------------------------------------------------------------------------- */
/* 挂载底座                                                                    */
/* -------------------------------------------------------------------------- */

let app: App<Element> | null = null

function mount(task_id: number): void {
  const host = document.createElement('div')
  document.body.appendChild(host)
  app = createApp(TaskUsageSection, { task_id })
  app.mount(host)
}

function state(): string {
  return document.querySelector('[data-usage-state]')?.getAttribute('data-usage-state') ?? ''
}

function text(selector: string): string {
  return document.querySelector(selector)?.textContent ?? ''
}

beforeEach(() => {
  usage_mock.getTaskUsage.mockReset()
})

afterEach(() => {
  app?.unmount()
  app = null
  document.body.replaceChildren()
  vi.clearAllMocks()
})

/* -------------------------------------------------------------------------- */
/* 1. loading                                                                  */
/* -------------------------------------------------------------------------- */

describe('成本块 · loading', () => {
  it('请求未返回前显示读取中，成功后进入 data', async () => {
    const pending = deferred<TaskUsageData>()
    usage_mock.getTaskUsage.mockReturnValueOnce(pending.promise)
    mount(TASK_ID)
    await nextTick()

    expect(state()).toBe('loading')
    expect(text('[data-usage-loading]')).toContain('正在读取成本数据')
    expect(usage_mock.getTaskUsage).toHaveBeenCalledWith(TASK_ID)

    pending.resolve(usage())
    await vi.waitFor(() => expect(state()).toBe('data'))
  })
})

/* -------------------------------------------------------------------------- */
/* 2. 成功：总量 / 平均 / estimated / Top / 缓存 null 隐藏                       */
/* -------------------------------------------------------------------------- */

describe('成本块 · 成功', () => {
  it('展示已用/预算、调用次数、平均单次输入、估算提示与 Top 调用；缓存 null 整行隐藏', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(usage())
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    // 已用 = 123456 + 23456 = 146912 → 146.9k；预算 200000 → 200.0k、73%
    const used = document.querySelector<HTMLElement>('[data-usage-total]')
    expect(used?.textContent).toContain('已用 146.9k / 200.0k tokens')
    expect(used?.textContent).toContain('73%')
    expect(used?.getAttribute('title')).toBe('146,912 tokens')

    expect(text('[data-usage-calls]')).toBe('12')
    expect(document.querySelector<HTMLElement>('[data-usage-calls]')?.getAttribute('title')).toBe('12')
    expect(text('[data-usage-avg]')).toBe('10.3k')
    expect(document.querySelector<HTMLElement>('[data-usage-avg]')?.getAttribute('title')).toBe(
      '10,288 tokens'
    )

    // estimated_rows>0 必须可见
    const estimated = document.querySelector('[data-usage-estimated]')
    expect(estimated?.textContent).toContain('2 行')
    expect(estimated?.textContent).toContain('估算')

    // Top 调用：模型 / input/output / 耗时 / 失败与估算标签
    const rows = Array.from(document.querySelectorAll('[data-usage-call]'))
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toContain('qwen3-coder')
    expect(rows[0].textContent).toContain('in 60.0k')
    expect(rows[0].textContent).toContain('out 8,000')
    expect(rows[0].textContent).toContain('2.4 s')
    expect(rows[0].querySelector('[data-usage-call-failed]')).toBeNull()
    expect(rows[0].querySelector('[data-usage-call-estimated]')).toBeNull()

    expect(rows[1].textContent).toContain('deepseek-v3')
    expect(rows[1].textContent).toContain('700 ms')
    expect(rows[1].querySelector('[data-usage-call-failed]')?.textContent).toContain('失败')
    expect(rows[1].querySelector('[data-usage-call-estimated]')?.textContent).toContain('估算')
    // 单次缓存非 null 时展示
    expect(rows[1].textContent).toContain('缓存 1,000')

    // Top 调用行：run_id 非空时显示短码，null 时不渲染
    const run_chip = rows[0].querySelector('[data-usage-call-run]')
    expect(run_chip?.textContent?.trim()).toBe('abc12345')
    expect(run_chip?.getAttribute('title')).toBe('run_abc12345')
    expect(rows[1].querySelector('[data-usage-call-run]')).toBeNull()

    // 合计缓存字段为 null：整行不渲染，不写 0
    expect(document.querySelector('[data-usage-cached]')).toBeNull()
    expect(document.querySelector('[data-usage-cache-creation]')).toBeNull()
    expect(document.body.textContent).not.toContain('缓存输入')
    expect(document.body.textContent).not.toContain('缓存写入')

    // cache_reported_rows=0 → 「缓存未上报」，绝不写 0%
    expect(text('[data-usage-cache-unreported]')).toContain('缓存未上报')
    expect(document.querySelector('[data-usage-cache-rate]')).toBeNull()
    expect(document.body.textContent).not.toContain('缓存命中 0%')

    // runs 为空 / 无工具 / 无上下文指标：整块与整行都不渲染
    expect(document.querySelector('[data-usage-runs]')).toBeNull()
    expect(document.body.textContent).not.toContain('按 run')
    expect(document.querySelector('[data-usage-tools]')).toBeNull()
    expect(document.querySelector('[data-usage-median]')).toBeNull()
    expect(document.querySelector('[data-usage-growth]')).toBeNull()
    expect(document.querySelector('[data-usage-context]')).toBeNull()
  })

  it('缓存字段非 null 时展示精确值（k/M 之外保留 title），命中率非 null 才写百分比', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(
      usage({
        cached_input_tokens: 8000,
        cache_creation_input_tokens: 2000,
        cache_reported_rows: 4,
        cache_hit_rate: 0.325
      })
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    const cached = document.querySelector<HTMLElement>('[data-usage-cached]')
    expect(cached?.textContent).toContain('缓存输入')
    expect(cached?.textContent).toContain('8,000')
    const created = document.querySelector<HTMLElement>('[data-usage-cache-creation]')
    expect(created?.textContent).toContain('缓存写入')
    expect(created?.textContent).toContain('2,000')

    // 命中率来自 cache_hit_rate（0..1），四舍五入到 0.1 位
    const rate = document.querySelector<HTMLElement>('[data-usage-cache-rate]')
    expect(rate?.textContent).toContain('缓存命中')
    expect(rate?.textContent).toContain('32.5%')
    expect(document.querySelector('[data-usage-cache-unreported]')).toBeNull()
  })

  it('已上报且命中率为 0：展示真实 0%，不是「未上报」', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(
      usage({ cache_reported_rows: 3, cache_hit_rate: 0, cached_input_tokens: 0 })
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(text('[data-usage-cache-rate]')).toContain('缓存命中')
    expect(text('[data-usage-cache-rate]')).toContain('0%')
    expect(document.querySelector('[data-usage-cache-unreported]')).toBeNull()
  })

  it('token_budget=null：显示「未设预算 · 已用 X」，不伪造预算', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(usage({ token_budget: null }))
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(text('[data-usage-total]')).toContain('未设预算 · 已用 146.9k tokens')
    expect(document.querySelector('[data-usage-budget-pct]')).toBeNull()
  })
})

/* -------------------------------------------------------------------------- */
/* 2b. P0 计量：按 run / 工具统计 / 上下文指标                                  */
/* -------------------------------------------------------------------------- */

describe('成本块 · 按 run', () => {
  it('按接口顺序展示：attempt 优先，缺失回退 run 短码 / 「无 run」，含调用次数与 in/out/平均输入', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(
      usage({
        runs: [
          run(),
          run({
            run_id: 'run_zz999999',
            attempt_no: null,
            input_tokens: 20000,
            output_tokens: 3000,
            llm_calls: 2,
            average_input_tokens: null
          }),
          run({
            run_id: null,
            attempt_no: null,
            input_tokens: 5000,
            output_tokens: 500,
            llm_calls: 1,
            average_input_tokens: 5000
          })
        ]
      })
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(document.querySelector('[data-usage-runs]')).not.toBeNull()
    const rows = Array.from(document.querySelectorAll('[data-usage-run]'))
    expect(rows).toHaveLength(3)

    // 第 1 行：有 attempt → 显示「第 1 次」，不再显示 run 短码
    expect(rows[0].textContent).toContain('第 1 次')
    expect(rows[0].textContent).toContain('8 次调用')
    expect(rows[0].textContent).toContain('in 80.0k')
    expect(rows[0].textContent).toContain('out 12.0k')
    expect(rows[0].querySelector('[data-usage-run-avg]')?.textContent).toContain('平均输入 10.0k')

    // 第 2 行：attempt 缺失 → run 短码；平均输入为 null 时隐藏
    expect(rows[1].textContent).toContain('zz999999')
    expect(rows[1].textContent).toContain('2 次调用')
    expect(rows[1].querySelector('.usage__run-label')?.getAttribute('title')).toBe('run_zz999999')
    expect(rows[1].querySelector('[data-usage-run-avg]')).toBeNull()

    // 第 3 行：run_id / attempt 都缺失 → 「无 run」，不伪造归属
    expect(rows[2].textContent).toContain('无 run')
    expect(rows[2].textContent).toContain('in 5,000')
    expect(rows[2].textContent).toContain('out 500')
  })

  it('runs=[]：整块不渲染', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(usage({ runs: [] }))
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(document.querySelector('[data-usage-runs]')).toBeNull()
    expect(document.body.textContent).not.toContain('按 run')
  })
})

describe('成本块 · 工具统计', () => {
  it('tool_calls>0：显示工具 N 次 · 成功 X · 失败 Y · 重复 Z', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(
      usage({ tool_calls: 7, tool_success: 5, tool_failed: 2, duplicate_tool_calls: 1 })
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(text('[data-usage-tools]')).toContain('工具 7 次 · 成功 5 · 失败 2 · 重复 1')
  })

  it('tool_calls=0：整行不渲染', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(usage({ tool_calls: 0 }))
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(document.querySelector('[data-usage-tools]')).toBeNull()
    expect(document.body.textContent).not.toContain('工具 0 次')
  })
})

describe('成本块 · 上下文指标', () => {
  it('中位数与每轮输入变化展示真实值（k/M 口径）', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(
      usage({ recent_median_input_tokens: 8500, input_growth_per_turn: 18000 })
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(text('[data-usage-median]')).toContain('近 3 轮输入中位数')
    expect(text('[data-usage-median]')).toContain('8,500')
    expect(text('[data-usage-growth]')).toContain('每轮输入变化 +18.0k')
  })

  it('负增长保留负号；中位数缺失只隐藏该行', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(
      usage({ recent_median_input_tokens: null, input_growth_per_turn: -2400 })
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(text('[data-usage-growth]')).toContain('每轮输入变化 -2,400')
    expect(document.querySelector('[data-usage-median]')).toBeNull()
    expect(document.body.textContent).not.toContain('近 3 轮输入中位数')
  })

  it('两个指标都缺失：整块不渲染', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(
      usage({ recent_median_input_tokens: null, input_growth_per_turn: null })
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('data'))

    expect(document.querySelector('[data-usage-context]')).toBeNull()
    expect(document.body.textContent).not.toContain('每轮输入变化')
  })
})

/* -------------------------------------------------------------------------- */
/* 3. 空数据                                                                   */
/* -------------------------------------------------------------------------- */

describe('成本块 · 空数据', () => {
  it('llm_calls=0：显示「暂无调用记录」，不造调用行', async () => {
    usage_mock.getTaskUsage.mockResolvedValueOnce(
      usage({
        input_tokens: 0,
        output_tokens: 0,
        llm_calls: 0,
        estimated_rows: 0,
        average_input_tokens: null,
        top_calls: []
      })
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('empty'))

    expect(text('[data-usage-empty]')).toContain('暂无调用记录')
    expect(document.querySelectorAll('[data-usage-call]')).toHaveLength(0)
    expect(document.querySelector('[data-usage-total]')).toBeNull()
  })

  it('task_id 非法：组件不发请求，给明确空态', async () => {
    mount(0)
    await nextTick()
    expect(usage_mock.getTaskUsage).not.toHaveBeenCalled()
    expect(state()).toBe('empty')
    expect(text('[data-usage-empty]')).toContain('任务 ID 非法')
  })
})

/* -------------------------------------------------------------------------- */
/* 4. 错误与重试                                                               */
/* -------------------------------------------------------------------------- */

describe('成本块 · 错误与重试', () => {
  it('503（50001）：成本数据暂不可用 + 重试，重试成功后回到 data', async () => {
    usage_mock.getTaskUsage.mockRejectedValueOnce(
      new ApiError(50001, '用量服务不可达')
    )
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('error'))

    expect(text('[data-usage-error-title]')).toContain('成本数据暂不可用')
    expect(text('[data-usage-error]')).toContain('用量服务暂不可达')
    expect(document.querySelector('[data-usage-retry]')).not.toBeNull()
    expect(document.body.textContent).not.toContain('暂无调用记录')

    usage_mock.getTaskUsage.mockResolvedValueOnce(usage())
    document.querySelector<HTMLButtonElement>('[data-usage-retry]')?.click()
    await vi.waitFor(() => expect(state()).toBe('data'))
    expect(usage_mock.getTaskUsage).toHaveBeenCalledTimes(2)
  })

  it('网络失败：归入错误态并可重试', async () => {
    usage_mock.getTaskUsage.mockRejectedValueOnce(new ApiError(-1, 'Network Error'))
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('error'))

    expect(text('[data-usage-error-title]')).toContain('成本数据暂不可用')
    expect(text('[data-usage-error]')).toContain('网络异常')
    expect(document.querySelector('[data-usage-retry]')).not.toBeNull()
  })

  it('404（40401）：按错误态展示，不伪造「暂无调用记录」', async () => {
    usage_mock.getTaskUsage.mockRejectedValueOnce(new ApiError(40401, '任务不存在'))
    mount(TASK_ID)
    await vi.waitFor(() => expect(state()).toBe('error'))

    expect(text('[data-usage-error-title]')).toContain('成本数据暂不可用')
    expect(text('[data-usage-error]')).toContain('404')
    expect(document.body.textContent).not.toContain('暂无调用记录')
  })
})

/* -------------------------------------------------------------------------- */
/* 5. 切换 task_id：旧请求结果丢弃                                              */
/* -------------------------------------------------------------------------- */

describe('成本块 · 切换任务防竞态', () => {
  it('切到新任务后，旧任务迟到的响应不覆盖当前读数', async () => {
    const old_task = deferred<TaskUsageData>()
    const new_task = deferred<TaskUsageData>()
    usage_mock.getTaskUsage
      .mockReturnValueOnce(old_task.promise)
      .mockReturnValueOnce(new_task.promise)

    const current = ref(7)
    const host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp({ render: () => h(TaskUsageSection, { task_id: current.value }) })
    app.mount(host)
    await nextTick()
    expect(usage_mock.getTaskUsage).toHaveBeenNthCalledWith(1, 7)

    current.value = 8
    await nextTick()
    expect(usage_mock.getTaskUsage).toHaveBeenNthCalledWith(2, 8)

    new_task.resolve(
      usage({ task_id: 8, input_tokens: 50000, output_tokens: 0, average_input_tokens: 50000, top_calls: [] })
    )
    await vi.waitFor(() => expect(state()).toBe('data'))
    expect(text('[data-usage-total]')).toContain('已用 50.0k')

    // 旧任务迟到：seq 不匹配，直接丢弃
    old_task.resolve(usage({ task_id: 7, input_tokens: 10000, output_tokens: 0 }))
    await nextTick()
    await nextTick()
    expect(text('[data-usage-total]')).toContain('已用 50.0k')
    expect(document.body.textContent).not.toContain('已用 10.0k')
  })
})

/* -------------------------------------------------------------------------- */
/* 6. 任务状态变化：run 完成/终态后重拉                                         */
/* -------------------------------------------------------------------------- */

describe('成本块 · 任务状态变化重拉', () => {
  it('run 进入终态后重新拉取，避免显示上一轮 run 的旧成本', async () => {
    usage_mock.getTaskUsage
      .mockResolvedValueOnce(
        usage({ input_tokens: 174435, output_tokens: 8063, llm_calls: 13 })
      )
      .mockResolvedValueOnce(
        usage({ input_tokens: 520085, output_tokens: 9729, llm_calls: 33 })
      )

    const status = ref('executing')
    const host = document.createElement('div')
    document.body.appendChild(host)
    app = createApp({
      render: () => h(TaskUsageSection, { task_id: TASK_ID, task_status: status.value })
    })
    app.mount(host)

    await vi.waitFor(() => expect(state()).toBe('data'))
    expect(text('[data-usage-total]')).toContain('182.5k')

    status.value = 'done'
    await nextTick()
    await vi.waitFor(() => expect(usage_mock.getTaskUsage).toHaveBeenCalledTimes(2))
    await vi.waitFor(() => expect(text('[data-usage-total]')).toContain('529.8k'))
  })
})

/* -------------------------------------------------------------------------- */
/* 7. API 参数校验                                                             */
/* -------------------------------------------------------------------------- */

describe('成本块 · API 参数校验', () => {
  it('task_id / top 非法时拒绝且不发请求', async () => {
    const actual = await vi.importActual<typeof import('@/api/taskUsage')>('@/api/taskUsage')
    await expect(actual.getTaskUsage(0)).rejects.toThrow('非法任务 ID')
    await expect(actual.getTaskUsage(1.5)).rejects.toThrow('非法任务 ID')
    await expect(actual.getTaskUsage(TASK_ID, 0)).rejects.toThrow('top 必须是 1..10 的整数')
    await expect(actual.getTaskUsage(TASK_ID, 11)).rejects.toThrow('top 必须是 1..10 的整数')
    expect(usage_mock.getTaskUsage).not.toHaveBeenCalled()
  })
})