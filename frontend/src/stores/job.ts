/**
 * 本文件用途：Harness 后台 Job 独立 Store（H3B-F）。
 * 依据：
 *   - doc/电子规划/ag/cards/H3B-F-FRONTEND-JOB-UI.md
 *   - doc/电子规划/ag/design/R-Batch3B-规划.md  B3B-1 / B3B-2 / B3B-3
 *   - contracts/ws/events.md  §5.12 job_status / §5.13 job_output_available
 * 核心约束：
 *   1. Job 不塞进 TaskStore；本 store 只按 task_id 维护索引，组件按 task_id 引用。
 *   2. 轮询单飞（同 job 不并发 getJob），setTimeout 链退避 1/2/4/8s，
 *      visibilitychange 暂停/恢复，终态停止，dispose 清理 timer/监听。
 *   3. 输出正文只走 HTTP 游标 API；WS 仅提示。按 cursor 追加、seq 去重；
 *      响应 next_cursor 与预期（cursor + UTF-8 字节数）不一致时重载该流。
 *   4. 取消状态机 idle→requesting→cancel_requested→cancelled/cancel_failed；
 *      confirmed=false 时不得显示「已安全停止」。
 *   5. 人工重试同一原 Job 单飞，仅 failed/timed_out 可提交；成功后保留原 Job，
 *      将新 Job 加入 task 索引并启动轮询，409/其它错误内联可见。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as jobApi from '@/api/job'
import { ApiError } from '@/api/request'
import {
  isRetryableJobState,
  isTerminalJobState,
  type JobCancelData,
  type JobPublic,
  type JobRetryData,
  type JobState,
  type JobStream
} from '@/api/job'
import type { JobOutputAvailableEventData, JobStatusEventData } from '@/ws/client'

/* -------------------------------------------------------------------------- */
/* 常量                                                                       */
/* -------------------------------------------------------------------------- */

/** 轮询退避序列（毫秒）：1s → 2s → 4s → 8s 上限 */
export const JOB_POLL_DELAYS_MS = [1000, 2000, 4000, 8000] as const

/** 单次输出读取的最大字节数（契约上限 65536） */
export const JOB_OUTPUT_PAGE_BYTES = 65536

/** 单次提示触发的最大续拉页数（防止异常服务端拖死 UI） */
export const JOB_OUTPUT_MAX_PAGES = 8

/** 单流在内存中的最大字符数（仅显示末尾；光标语义不受影响） */
export const JOB_OUTPUT_MAX_CHARS = 1_000_000

/* -------------------------------------------------------------------------- */
/* 视图类型                                                                   */
/* -------------------------------------------------------------------------- */

/** 取消状态（B3B-3） */
export type JobCancelState =
  | 'idle'
  | 'requesting'
  | 'cancel_requested'
  | 'cancelled'
  | 'cancel_failed'

/** 单流输出视图（text/cursor/eof/truncated/pendingSeq + UI 辅助字段） */
export interface JobStreamView {
  text: string
  /** 已消费的字节偏移（下一请求的 cursor） */
  cursor: number
  /** HTTP 确认该流已读完 */
  eof: boolean
  /** 服务端配额截断标记 */
  truncated: boolean
  /** 服务端该流总字节数 */
  total_bytes: number
  /** 最近一次已消费的 WS seq（按 (job_id, stream) 去重） */
  pending_seq: number
  /** 当前是否有输出请求在途 */
  loading: boolean
  /** 最近一次读取错误（空串=无错） */
  error: string
  /** 410 OUTPUT_EXPIRED：输出已按保留期清理 */
  expired: boolean
  /** 因内存上限丢弃的前缀字符数（本地展示用，非服务端 truncated） */
  omitted_chars: number
}

/** 取消视图（confirmed 仅 cancelled 时为 true） */
export interface JobCancelView {
  state: JobCancelState
  confirmed: boolean
  error: string
}

function empty_stream(): JobStreamView {
  return {
    text: '',
    cursor: 0,
    eof: false,
    truncated: false,
    total_bytes: 0,
    pending_seq: 0,
    loading: false,
    error: '',
    expired: false,
    omitted_chars: 0
  }
}

function stream_key(job_id: string, stream: JobStream): string {
  return `${job_id}:${stream}`
}

function error_text(error: unknown): string {
  if (error instanceof Error && error.message) return error.message
  return '后台任务请求失败'
}

function error_code(error: unknown): number {
  return error instanceof ApiError ? error.code : -1
}

/** UTF-8 字节数（与 Java 输出游标的「字节偏移」口径一致） */
function utf8_bytes(text: string): number {
  if (!text) return 0
  return new TextEncoder().encode(text).length
}

/* -------------------------------------------------------------------------- */
/* Store                                                                      */
/* -------------------------------------------------------------------------- */

export const useJobStore = defineStore('job', () => {
  /* ---------------------------------- state --------------------------------- */
  /** job_id → JobPublic（HTTP 为权威；WS 只做 upsert 提示） */
  const jobs = ref<Map<string, JobPublic>>(new Map())
  /** task_id → job_id[]（稳定按 created_at DESC 展示） */
  const jobs_by_task = ref<Map<number, string[]>>(new Map())
  /** `${job_id}:${stream}` → 输出视图 */
  const outputs = ref<Map<string, JobStreamView>>(new Map())
  /** job_id → 取消状态机 */
  const cancels = ref<Map<string, JobCancelView>>(new Map())
  /** task_id → 列表拉取错误 */
  const task_errors = ref<Map<number, string>>(new Map())
  /** job_id → 详情刷新错误 */
  const job_errors = ref<Map<string, string>>(new Map())
  /** job_id → 人工重试请求错误（独立于详情/输出错误） */
  const retry_errors = ref<Map<string, string>>(new Map())
  /** job_id → 是否正在提交人工重试 */
  const retrying_jobs = ref<Map<string, boolean>>(new Map())

  /* --------------------------------- 轮询内部状态 ---------------------------- */
  interface PollEntry {
    timer: ReturnType<typeof setTimeout> | null
    in_flight: boolean
    /** 当前退避档位（0..JOB_POLL_DELAYS_MS.length-1） */
    step: number
  }
  const pollers = new Map<string, PollEntry>()
  const refresh_in_flight = new Map<string, Promise<void>>()
  const output_in_flight = new Map<string, Promise<void>>()
  const retry_in_flight = new Map<string, Promise<JobRetryData | null>>()
  const output_queued = new Set<string>()

  let disposed = false
  let page_visible = true
  let visibility_bound = false
  let visibility_listener: (() => void) | null = null

  /* --------------------------------- getters -------------------------------- */

  /** 非终态 Job（unknown 非终态，仍参与轮询；是否重跑由后端决定） */
  const activeJobIds = computed<string[]>(() =>
    [...jobs.value.values()]
      .filter((job) => !isTerminalJobState(job.state))
      .map((job) => job.job_id)
  )

  /** 非终态 Job 对象（列表/徽标展示用） */
  const activeJobs = computed<JobPublic[]>(() =>
    [...jobs.value.values()].filter((job) => !isTerminalJobState(job.state))
  )

  /** task_id → job_id[] 索引别名（卡要求的 byTask 口径） */
  const by_task = computed(() => jobs_by_task.value)

  /** 某任务下的 Job（created_at DESC, job_id DESC；不造数据） */
  function jobsForTask(task_id: number | null | undefined): JobPublic[] {
    if (task_id == null) return []
    const ids = jobs_by_task.value.get(task_id) ?? []
    return ids
      .map((job_id) => jobs.value.get(job_id))
      .filter((job): job is JobPublic => job != null)
      .sort(
        (a, b) =>
          String(b.created_at ?? '').localeCompare(String(a.created_at ?? '')) ||
          b.job_id.localeCompare(a.job_id)
      )
  }

  /** 最近一个匹配工具的后台 Job（工具卡入口兜底：只引用真实 Job） */
  function latestJobForTaskTool(
    task_id: number | null | undefined,
    tool: string
  ): JobPublic | null {
    const candidates = jobsForTask(task_id)
    return candidates.find((job) => !tool || job.tool === tool) ?? null
  }

  /** 单流输出视图（不存在返回 null，不隐式创建） */
  function streamOf(job_id: string, stream: JobStream): JobStreamView | null {
    return outputs.value.get(stream_key(job_id, stream)) ?? null
  }

  /** 取消视图（未发起过取消返回 null） */
  function cancelViewOf(job_id: string): JobCancelView | null {
    return cancels.value.get(job_id) ?? null
  }

  /** 是否已由服务端确认安全停止（只有 cancelled+confirmed 才为 true） */
  function isCancelConfirmed(job_id: string): boolean {
    const view = cancels.value.get(job_id)
    return view?.state === 'cancelled' && view.confirmed === true
  }

  function taskErrorOf(task_id: number | null | undefined): string {
    if (task_id == null) return ''
    return task_errors.value.get(task_id) ?? ''
  }

  function jobErrorOf(job_id: string): string {
    return job_errors.value.get(job_id) ?? ''
  }

  /** 人工重试错误（空串=无错） */
  function retryErrorOf(job_id: string): string {
    return retry_errors.value.get(job_id) ?? ''
  }

  /** 人工重试是否正在提交（按钮禁用/文案用） */
  function isJobRetrying(job_id: string): boolean {
    return retrying_jobs.value.get(job_id) === true
  }

  /* --------------------------------- 基础写入 -------------------------------- */

  function put_job(job: JobPublic): void {
    const next = new Map(jobs.value)
    next.set(job.job_id, job)
    jobs.value = next
    index_job(job.task_id, job.job_id)
  }

  function index_job(task_id: number, job_id: string): void {
    const ids = jobs_by_task.value.get(task_id) ?? []
    if (ids.includes(job_id)) return
    const next = new Map(jobs_by_task.value)
    next.set(task_id, [job_id, ...ids])
    jobs_by_task.value = next
  }

  function put_stream(key: string, view: JobStreamView): void {
    const next = new Map(outputs.value)
    next.set(key, view)
    outputs.value = next
  }

  function ensure_stream(job_id: string, stream: JobStream): JobStreamView {
    const key = stream_key(job_id, stream)
    const existing = outputs.value.get(key)
    if (existing) return existing
    const fresh = empty_stream()
    put_stream(key, fresh)
    return fresh
  }

  function patch_stream(key: string, patch: Partial<JobStreamView>): JobStreamView {
    const current = outputs.value.get(key) ?? empty_stream()
    const next: JobStreamView = { ...current, ...patch }
    put_stream(key, next)
    return next
  }

  function put_cancel(job_id: string, view: JobCancelView): void {
    const next = new Map(cancels.value)
    next.set(job_id, view)
    cancels.value = next
  }

  function set_task_error(task_id: number, message: string): void {
    const next = new Map(task_errors.value)
    if (message) next.set(task_id, message)
    else next.delete(task_id)
    task_errors.value = next
  }

  function set_job_error(job_id: string, message: string): void {
    const next = new Map(job_errors.value)
    if (message) next.set(job_id, message)
    else next.delete(job_id)
    job_errors.value = next
  }

  function set_retry_error(job_id: string, message: string): void {
    const next = new Map(retry_errors.value)
    if (message) next.set(job_id, message)
    else next.delete(job_id)
    retry_errors.value = next
  }

  function set_retrying(job_id: string, value: boolean): void {
    const next = new Map(retrying_jobs.value)
    if (value) next.set(job_id, true)
    else next.delete(job_id)
    retrying_jobs.value = next
  }

  /** 把服务端状态映射到本地取消状态机（只覆盖已发起取消的 Job） */
  function sync_cancel_from_state(job_id: string, state: JobState): void {
    const current = cancels.value.get(job_id)
    if (!current) return
    if (state === 'cancelled') {
      put_cancel(job_id, { state: 'cancelled', confirmed: true, error: '' })
      return
    }
    if (state === 'cancel_failed') {
      put_cancel(job_id, {
        state: 'cancel_failed',
        confirmed: false,
        error: current.error || '服务端未能停止该后台任务'
      })
      return
    }
    if (state === 'cancel_requested' && current.state !== 'cancel_requested') {
      put_cancel(job_id, { state: 'cancel_requested', confirmed: false, error: '' })
      return
    }
    // 已终态但不是 cancelled：服务端没有确认取消，不能保留「等待停止」的假象
    if (isTerminalJobState(state)) {
      put_cancel(job_id, {
        state: 'cancel_failed',
        confirmed: false,
        error: `任务已结束（${jobApi.jobStateLabel(state)}），未确认取消`
      })
    }
  }

  /* --------------------------------- 轮询实现 -------------------------------- */

  function poll_entry(job_id: string): PollEntry {
    let entry = pollers.get(job_id)
    if (!entry) {
      entry = { timer: null, in_flight: false, step: 0 }
      pollers.set(job_id, entry)
    }
    return entry
  }

  function clear_poll_timer(entry: PollEntry): void {
    if (entry.timer !== null) {
      clearTimeout(entry.timer)
      entry.timer = null
    }
  }

  function stop_polling(job_id: string): void {
    const entry = pollers.get(job_id)
    if (!entry) return
    clear_poll_timer(entry)
    pollers.delete(job_id)
  }

  function schedule_poll(job_id: string, step: number): void {
    if (disposed || !page_visible) return
    const entry = poll_entry(job_id)
    if (entry.in_flight) return
    clear_poll_timer(entry)
    entry.step = Math.max(0, Math.min(step, JOB_POLL_DELAYS_MS.length - 1))
    entry.timer = setTimeout(() => {
      entry.timer = null
      void run_poll(job_id)
    }, JOB_POLL_DELAYS_MS[entry.step])
  }

  /** 为活动 Job 安排轮询（已有 timer 或在途时不重复安排） */
  function ensure_polling(job_id: string): void {
    if (disposed || !page_visible) return
    const job = jobs.value.get(job_id)
    if (job && isTerminalJobState(job.state)) {
      stop_polling(job_id)
      return
    }
    const entry = pollers.get(job_id)
    if (entry && (entry.timer !== null || entry.in_flight)) return
    schedule_poll(job_id, entry?.step ?? 0)
  }

  /** WS 提示/可见性恢复后把该 Job 的退避重置到 1s，并重新安排一次 */
  function kick_poll(job_id: string): void {
    if (disposed || !page_visible) return
    const job = jobs.value.get(job_id)
    if (job && isTerminalJobState(job.state)) {
      stop_polling(job_id)
      return
    }
    const entry = poll_entry(job_id)
    entry.step = 0
    if (entry.in_flight) return
    schedule_poll(job_id, 0)
  }

  async function run_poll(job_id: string): Promise<void> {
    const entry = pollers.get(job_id)
    if (!entry || disposed || !page_visible || entry.in_flight) return
    entry.in_flight = true
    try {
      await refreshJob(job_id)
    } catch {
      // 轮询失败不终止循环：按既有退避继续，下一轮再试
    } finally {
      entry.in_flight = false
    }
    // stop_polling（终态/404/dispose）会删除 entry：删除后不再续排
    if (!pollers.has(job_id)) return
    const job = jobs.value.get(job_id)
    if (disposed || !page_visible) return
    if (!job || isTerminalJobState(job.state)) {
      stop_polling(job_id)
      return
    }
    entry.step = Math.min(entry.step + 1, JOB_POLL_DELAYS_MS.length - 1)
    schedule_poll(job_id, entry.step)
  }

  /* --------------------------------- 输出实现 -------------------------------- */

  /** 输出读取（每 job+stream 单飞；在途时只记一次补拉，结束后再跑一轮） */
  function pullOutput(job_id: string, stream: JobStream): Promise<void> {
    const key = stream_key(job_id, stream)
    const running = output_in_flight.get(key)
    if (running) {
      output_queued.add(key)
      return running
    }
    const promise = pull_output_loop(job_id, stream).finally(() => {
      output_in_flight.delete(key)
      if (output_queued.delete(key) && !disposed) {
        void pullOutput(job_id, stream)
      }
    })
    output_in_flight.set(key, promise)
    return promise
  }

  /** 把响应追加到流；cursor 缺口时重载一次（仍不一致则报错，不猜测内容） */
  async function pull_output_loop(job_id: string, stream: JobStream): Promise<void> {
    const key = stream_key(job_id, stream)
    let view = ensure_stream(job_id, stream)
    if (view.eof || view.expired) return

    patch_stream(key, { loading: true, error: '' })
    let reloads = 0
    try {
      for (let page = 0; page < JOB_OUTPUT_MAX_PAGES; page += 1) {
        view = outputs.value.get(key) ?? ensure_stream(job_id, stream)
        if (view.eof || view.expired || disposed) break

        const cursor = view.cursor
        const data = await jobApi.getJobOutput(job_id, {
          stream,
          cursor,
          max_bytes: JOB_OUTPUT_PAGE_BYTES
        })
        if (!data || data.stream !== stream) {
          throw new Error('输出流响应不匹配')
        }

        const chunk = typeof data.chunk === 'string' ? data.chunk : ''
        const expected_next = cursor + utf8_bytes(chunk)
        if (data.next_cursor !== expected_next) {
          // 缺口：本地 cursor 与服务端字节偏移不一致 → 重载该流（从 0 重新拉）
          if (reloads >= 1) throw new Error('输出游标不一致')
          reloads += 1
          patch_stream(key, {
            ...empty_stream(),
            pending_seq: view.pending_seq,
            loading: true
          })
          continue
        }

        view = outputs.value.get(key) ?? ensure_stream(job_id, stream)
        let text = view.text + chunk
        let omitted_chars = view.omitted_chars
        if (text.length > JOB_OUTPUT_MAX_CHARS) {
          const drop = text.length - JOB_OUTPUT_MAX_CHARS
          omitted_chars += drop
          text = text.slice(drop)
        }
        const next_view: JobStreamView = {
          ...view,
          text,
          omitted_chars,
          cursor: data.next_cursor,
          eof: view.eof || data.eof === true,
          truncated: view.truncated || data.truncated === true,
          total_bytes: Number(data.total_bytes ?? data.next_cursor) || 0,
          loading: true,
          error: ''
        }
        put_stream(key, next_view)

        if (data.eof === true || chunk.length === 0) break
        if (data.next_cursor >= next_view.total_bytes) break
      }
    } catch (error) {
      const code = error_code(error)
      const message = error_text(error)
      if (code === 410) {
        patch_stream(key, {
          expired: true,
          eof: true,
          loading: false,
          error: ''
        })
      } else {
        patch_stream(key, { loading: false, error: message })
      }
      return
    }
    // 关闭 loading（若期间被重载/更新，保留最新内容）
    const latest = outputs.value.get(key)
    if (latest) put_stream(key, { ...latest, loading: false })
  }

  /** 轮询到 running/终态且服务端字节数增加时触发对应流补拉 */
  function maybe_pull_output(job: JobPublic): void {
    for (const stream of ['stdout', 'stderr'] as const) {
      const key = stream_key(job.job_id, stream)
      const view = outputs.value.get(key)
      if (view && (view.eof || view.expired)) continue
      const total = Number(stream === 'stdout' ? job.stdout_bytes : job.stderr_bytes) || 0
      const never_fetched = !view
      const has_new_bytes = view != null && total > view.total_bytes
      const has_unread = view != null && view.cursor < view.total_bytes
      const settle_terminal = isTerminalJobState(job.state) && view != null && !view.eof
      if (
        (never_fetched && (stream === 'stdout' || total > 0)) ||
        has_new_bytes ||
        has_unread ||
        settle_terminal
      ) {
        void pullOutput(job.job_id, stream)
      }
    }
  }

  /* --------------------------------- 任务/详情 ------------------------------- */

  /** 按 task_id 拉取 Job 列表（抽屉打开时；失败记录在 task_errors，不弹全局提示） */
  async function fetchJobs(task_id: number, limit = 50): Promise<void> {
    if (disposed) return
    bind_visibility()
    try {
      const data = await jobApi.listJobs({ task_id, limit })
      const returned = Array.isArray(data?.jobs) ? data.jobs : []
      const returned_ids: string[] = []
      for (const job of returned) {
        put_job(job)
        returned_ids.push(job.job_id)
        if (isTerminalJobState(job.state)) stop_polling(job.job_id)
        else ensure_polling(job.job_id)
      }
      // 与 WS/工具卡发现但列表未返回的 Job 合并，避免丢引用
      const existing = jobs_by_task.value.get(task_id) ?? []
      const merged = Array.from(new Set([...returned_ids, ...existing]))
      const next = new Map(jobs_by_task.value)
      next.set(task_id, merged)
      jobs_by_task.value = next
      set_task_error(task_id, '')
    } catch (error) {
      set_task_error(task_id, error_text(error))
    }
  }

  /** 单飞刷新 Job 详情（HTTP 权威；终态停止轮询并补齐输出） */
  async function do_refresh_job(job_id: string): Promise<void> {
    try {
      const job = await jobApi.getJob(job_id)
      if (!job || job.job_id !== job_id) throw new Error('后台任务响应不匹配')
      put_job(job)
      set_job_error(job_id, '')
      sync_cancel_from_state(job_id, job.state)
      if (isTerminalJobState(job.state)) {
        stop_polling(job_id)
        // 终态补齐两条流，拿到最终 eof/truncated 标记
        void pullOutput(job_id, 'stdout')
        void pullOutput(job_id, 'stderr')
      } else {
        ensure_polling(job_id)
        maybe_pull_output(job)
      }
    } catch (error) {
      set_job_error(job_id, error_text(error))
      if (error_code(error) === 404 || error_code(error) === 40401) {
        stop_polling(job_id)
      }
    }
  }

  function refreshJob(job_id: string): Promise<void> {
    const running = refresh_in_flight.get(job_id)
    if (running) return running
    const promise = do_refresh_job(job_id).finally(() => {
      refresh_in_flight.delete(job_id)
    })
    refresh_in_flight.set(job_id, promise)
    return promise
  }

  /** 打开 Job 输出：首次需要详情则拉一次；随后补拉 stdout */
  async function openJob(job_id: string): Promise<void> {
    if (disposed) return
    bind_visibility()
    if (!jobs.value.has(job_id)) {
      await refreshJob(job_id)
    }
    const job = jobs.value.get(job_id)
    if (job && !isTerminalJobState(job.state)) ensure_polling(job_id)
    await pullOutput(job_id, 'stdout')
  }

  /* --------------------------------- 取消 ---------------------------------- */

  /**
   * 取消 Job（状态机：idle→requesting→cancel_requested→cancelled/cancel_failed）。
   *
   * 只有响应 state=cancelled 且 confirmed=true 才进入 cancelled；
   * cancel_requested/confirmed=false 时 UI 必须显示「等待确认」而不是「已安全停止」。
   */
  async function cancelJob(job_id: string): Promise<JobCancelData | null> {
    const current = cancels.value.get(job_id)
    if (
      current &&
      (current.state === 'requesting' ||
        current.state === 'cancel_requested' ||
        current.state === 'cancelled')
    ) {
      return null
    }

    put_cancel(job_id, { state: 'requesting', confirmed: false, error: '' })
    try {
      const data = await jobApi.cancelJob(job_id)
      const state = data?.state ?? 'unknown'
      const confirmed = data?.confirmed === true && state === 'cancelled'

      // 用取消响应更新 Job 状态（服务端为权威；不补造 finished_at 等响应未携带字段）
      const existing = jobs.value.get(job_id)
      if (existing) {
        const next: JobPublic = {
          ...existing,
          state,
          cancelled: state === 'cancelled' ? true : existing.cancelled
        }
        put_job(next)
      }
      if (isTerminalJobState(state)) {
        stop_polling(job_id)
        // 终态后补齐两条流，拿到最终 eof/truncated 标记
        void pullOutput(job_id, 'stdout')
        void pullOutput(job_id, 'stderr')
      } else {
        ensure_polling(job_id)
      }

      if (state === 'cancelled') {
        put_cancel(job_id, { state: 'cancelled', confirmed: true, error: '' })
      } else if (state === 'cancel_failed') {
        put_cancel(job_id, {
          state: 'cancel_failed',
          confirmed: false,
          error: '服务端未能停止该后台任务'
        })
      } else if (isTerminalJobState(state)) {
        put_cancel(job_id, {
          state: 'cancel_failed',
          confirmed: false,
          error: `任务已结束（${jobApi.jobStateLabel(state)}），未执行停止`
        })
      } else {
        put_cancel(job_id, { state: 'cancel_requested', confirmed, error: '' })
      }
      return data
    } catch (error) {
      const code = error_code(error)
      put_cancel(job_id, {
        state: 'cancel_failed',
        confirmed: false,
        error:
          code === 409
            ? '任务状态未知（unknown），无法确认取消'
            : error_text(error)
      })
      return null
    }
  }

  /* --------------------------------- 人工重试 -------------------------------- */

  /** 提交人工重试（同一原 Job 单飞；成功后加入新 Job 并启动轮询） */
  function retryJob(job_id: string): Promise<JobRetryData | null> {
    const running = retry_in_flight.get(job_id)
    if (running) return running

    const source = jobs.value.get(job_id)
    if (!source) {
      set_retry_error(job_id, '后台任务尚未加载，无法重试')
      return Promise.resolve(null)
    }
    if (!isRetryableJobState(source.state)) {
      set_retry_error(job_id, '当前 Job 状态不可重试（仅失败/超时可重试）')
      return Promise.resolve(null)
    }

    bind_visibility()
    set_retrying(job_id, true)
    set_retry_error(job_id, '')
    const promise = do_retry_job(job_id).finally(() => {
      retry_in_flight.delete(job_id)
    })
    retry_in_flight.set(job_id, promise)
    return promise
  }

  async function do_retry_job(job_id: string): Promise<JobRetryData | null> {
    try {
      const data = await jobApi.retryJob(job_id)
      if (!data?.job?.job_id || !data.retried_from || !Number.isFinite(data.retry_depth)) {
        throw new Error('重试响应不完整')
      }
      if (data.job.job_id === job_id) throw new Error('重试响应未创建新 Job')

      // 顶层 retried_from/retry_depth 与 JobPublic 同源；补全可选展示字段，不猜值。
      const created: JobPublic = {
        ...data.job,
        retry_of_job_id: data.job.retry_of_job_id ?? data.retried_from,
        retry_depth: data.job.retry_depth ?? data.retry_depth
      }
      put_job(created)
      set_retry_error(job_id, '')
      if (isTerminalJobState(created.state)) stop_polling(created.job_id)
      else ensure_polling(created.job_id)
      return { ...data, job: created }
    } catch (error) {
      const prefix = error_code(error) === 409 ? '重试冲突（409）' : '重试失败'
      set_retry_error(job_id, `${prefix}：${error_text(error)}`)
      return null
    } finally {
      set_retrying(job_id, false)
    }
  }

  /* ------------------------------- WS 事件入口 ------------------------------ */

  /**
   * events.md §5.12 job_status：upsert 短元数据。
   *
   * 终态不可回退：已终态时忽略晚到的非终态/其它终态事件（HTTP 刷新仍可覆盖）。
   * 收到后下一次 HTTP 刷新为权威；活动 Job 重置退避到 1s。
   * H2-03/L3：事件已带 retry_of_job_id/retry_depth，命中时直接落库（不再等 HTTP 补全）。
   */
  function applyJobStatus(data: JobStatusEventData, timestamp?: string): void {
    if (!data || !data.job_id) return
    const existing = jobs.value.get(data.job_id)
    if (existing && isTerminalJobState(existing.state) && existing.state !== data.state) {
      return
    }
    const state = data.state
    const next: JobPublic = {
      job_id: data.job_id,
      task_id: data.task_id ?? existing?.task_id ?? 0,
      run_id: existing?.run_id ?? null,
      retry_of_job_id: data.retry_of_job_id ?? existing?.retry_of_job_id ?? null,
      retry_depth: data.retry_depth ?? existing?.retry_depth ?? 0,
      agent_id: existing?.agent_id ?? null,
      tool: existing?.tool ?? '',
      state,
      attempt_no: existing?.attempt_no ?? 0,
      timeout_seconds: existing?.timeout_seconds ?? 0,
      exit_code: data.exit_code ?? existing?.exit_code ?? null,
      timed_out: existing?.timed_out ?? state === 'timed_out',
      cancelled: existing?.cancelled ?? state === 'cancelled',
      truncated: existing?.truncated ?? false,
      stdout_bytes: data.stdout_bytes ?? existing?.stdout_bytes ?? 0,
      stderr_bytes: data.stderr_bytes ?? existing?.stderr_bytes ?? 0,
      error_code: data.error_code ?? existing?.error_code ?? null,
      error_message: existing?.error_message ?? null,
      cancel_requested_at: existing?.cancel_requested_at ?? null,
      created_at: existing?.created_at ?? timestamp ?? new Date().toISOString(),
      started_at: existing?.started_at ?? null,
      finished_at: existing?.finished_at ?? null,
      output_retention_until: existing?.output_retention_until ?? null
    }
    put_job(next)
    sync_cancel_from_state(data.job_id, state)
    if (isTerminalJobState(state)) {
      stop_polling(data.job_id)
      void pullOutput(data.job_id, 'stdout')
      void pullOutput(data.job_id, 'stderr')
    } else {
      kick_poll(data.job_id)
      maybe_pull_output(next)
    }
  }

  /**
   * events.md §5.13 job_output_available：仅提示，不携带正文。
   *
   * 按 (job_id, stream) 的 seq 去重；重复/乱序丢弃，随后从本地 cursor 拉 HTTP。
   * 返回是否接受该提示（测试/诊断用）。
   */
  function applyOutputAvailable(data: JobOutputAvailableEventData): boolean {
    if (!data || !data.job_id || (data.stream !== 'stdout' && data.stream !== 'stderr')) {
      return false
    }
    const key = stream_key(data.job_id, data.stream)
    const view = ensure_stream(data.job_id, data.stream)
    const seq = Number(data.seq)
    if (Number.isFinite(seq) && seq > 0) {
      if (seq <= view.pending_seq) return false
      patch_stream(key, {
        pending_seq: seq,
        total_bytes: Math.max(
          view.total_bytes,
          (Number(data.offset) || 0) + (Number(data.length) || 0)
        )
      })
    }
    void pullOutput(data.job_id, data.stream)
    return true
  }

  /** 新 WS 连接建立时清空每流 seq 基线（服务端进程重启后 seq 从 1 重新开始） */
  function resetOutputSeqBaselines(): void {
    if (outputs.value.size === 0) return
    const next = new Map(outputs.value)
    for (const [key, view] of next) {
      next.set(key, { ...view, pending_seq: 0 })
    }
    outputs.value = next
  }

  /* ----------------------------- 可见性 / 清理 ------------------------------ */

  /** 页面隐藏时暂停全部轮询（timer 清空；在途请求完成后不再续排） */
  function pausePolling(): void {
    page_visible = false
    for (const entry of pollers.values()) clear_poll_timer(entry)
  }

  /** 页面恢复可见时重新轮询活动 Job（退避重置到 1s） */
  function resumePolling(): void {
    page_visible = true
    for (const job_id of activeJobIds.value) {
      const entry = pollers.get(job_id)
      if (entry) {
        entry.step = 0
        if (!entry.in_flight) schedule_poll(job_id, 0)
      } else {
        ensure_polling(job_id)
      }
    }
  }

  function bind_visibility(): void {
    if (visibility_bound) return
    if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') {
      return
    }
    visibility_listener = () => {
      if (document.visibilityState === 'visible') resumePolling()
      else pausePolling()
    }
    document.addEventListener('visibilitychange', visibility_listener)
    visibility_bound = true
    if (document.visibilityState === 'hidden') pausePolling()
  }

  /** 清理 timer/监听（组件卸载/登出时调用；不影响已落库数据） */
  function dispose(): void {
    disposed = true
    for (const entry of pollers.values()) clear_poll_timer(entry)
    pollers.clear()
    refresh_in_flight.clear()
    output_in_flight.clear()
    retry_in_flight.clear()
    output_queued.clear()
    if (
      visibility_bound &&
      visibility_listener &&
      typeof document !== 'undefined' &&
      typeof document.removeEventListener === 'function'
    ) {
      document.removeEventListener('visibilitychange', visibility_listener)
    }
    visibility_bound = false
    visibility_listener = null
  }

  // 构造期即绑定可见性（document 不存在时安全跳过，测试可显式 pause/resume）
  bind_visibility()

  return {
    // state
    jobs,
    jobs_by_task,
    outputs,
    cancels,
    task_errors,
    job_errors,
    retry_errors,
    retrying_jobs,
    // getters
    activeJobIds,
    activeJobs,
    by_task,
    jobsForTask,
    latestJobForTaskTool,
    streamOf,
    cancelViewOf,
    isCancelConfirmed,
    taskErrorOf,
    jobErrorOf,
    retryErrorOf,
    isJobRetrying,
    // actions
    fetchJobs,
    refreshJob,
    openJob,
    pullOutput,
    cancelJob,
    retryJob,
    applyJobStatus,
    applyOutputAvailable,
    resetOutputSeqBaselines,
    pausePolling,
    resumePolling,
    dispose
  }
})