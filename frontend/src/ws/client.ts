/**
 * 本文件用途：WebSocket 客户端（前端唯一实时通道）。
 * 依据契约：contracts/ws/events.md（逐字对齐第 2/3/4/5/6/8 节）
 *   - 端点：ws://localhost:8000/ws/agent_status?token={JWT}，服务提供方为 Python(FastAPI)，Java 不提供 WS
 *   - 心跳：30 秒（服务端 ping，客户端回复 pong）
 *   - 重连：指数退避 [1000,2000,4000,8000,16000,30000] 毫秒，最多 10 次
 *   - 重连后：调用 GET /api/v1/agents/status 做全量状态恢复
 * 主要责任：
 *   1. 建立 / 关闭连接、心跳保活、指数退避自动重连；
 *   2. 把事件（agent_status/task_progress/conversation_message/notification/plan_review/plan_updated/tts_request/
 *      job_status/job_output_available）分发到对应 Pinia Store；
 *   3. 连接建立/重连成功后触发全量恢复（由 main.ts 注入的具体拉取逻辑，避免本文件耦合业务细节）。
 *
 * V2-A3（事件补拉与重连恢复）：
 *   - 信封 additive 消费 event_id/seq/stream_id/run_id/task_id（旧服务端缺省时照常处理）；
 *   - dispatch 前按 event_id 去重、按 stream_id+seq 判重复/乱序/缺口；缺口只触发恢复，
 *     不丢事件、不阻塞后续分发；
 *   - onopen/重连、visibilitychange 可见、手动重试、检测到 gap 时调 main.ts 注入的
 *     权威恢复回调（去抖+单飞）；恢复状态经 wsSyncState 供顶栏状态条展示。
 *   - 不改退避策略/端点/心跳，恢复只读不写（不调 execute/confirm/permission）。
 *
 * V2-A6（WS ticket 与传输隐私）：
 *   - 连接/每次重连前先调 Java POST /api/v1/ws-ticket 取新 ticket，URL 只带
 *     `?ticket=`，用户 JWT 不再出现在 WS URL；
 *   - ticket 不写 localStorage/sessionStorage/console，不缓存跨连接复用；
 *   - 取 ticket 失败进入既有指数退避（不无限快速重试），原因写入 wsSyncState.error；
 *   - 旧后端 404 明确提示版本不匹配；默认**不**回退 URL JWT，仅构建期
 *     `VITE_WS_ALLOW_JWT_QUERY=true` 显式开关 + Python 同开关时临时回退。
 */
import { reactive } from 'vue'
import { ApiError, getToken } from '@/api/request'
import { fetchWsTicket } from '@/api/wsTicket'
import type { AgentStatus } from '@/api/agent'
import { useAgentStore } from '@/stores/agent'
import { useTaskStore } from '@/stores/task'
import { useSessionStore } from '@/stores/session'
import { useNotificationStore } from '@/stores/notification'
import { useEventTraceStore } from '@/stores/eventTrace'
import { useJobStore } from '@/stores/job'
import { usePetStore } from '@/stores/pet'
import type { EventItem } from '@/api/events'
import type { JobState } from '@/api/job'

/* -------------------------------------------------------------------------- */
/* 事件类型（data 字段与 contracts/ws/events.md 第 5 节逐字对齐）              */
/* -------------------------------------------------------------------------- */

/** 事件名（snake_case，events.md 第 4 节事件总表） */
export type WsEventType =
  | 'agent_status'
  | 'task_progress'
  | 'conversation_message'
  | 'assistant_delta'
  | 'notification'
  | 'plan_review'
  | 'plan_updated'
  | 'tts_request'
  | 'tool_permission_request'
  | 'job_status'
  | 'job_output_available'
  | 'pet_action'

/**
 * events.md 5.13 pet_action（AI 自主控制桌宠，additive）。
 * Python 工具 pet_emote / pet_motion / pet_say / pet_move 经 WS 直接下发；
 * 前端收到后转成 Tauri 命令，浮窗侧不直连 WS。
 */
export interface PetActionEventData {
  /** 动作名（greet/nod/bow/sway/bob），可缺省 */
  clip?: string
  /** 情绪标签（neutral/happy/excited/sad/worried/shy），可缺省 */
  emotion?: string
  /** 气泡文案（≤80 字），可缺省 */
  text?: string
  /** 屏幕物理坐标移动，可缺省 */
  move?: { x: number, y: number, duration_ms?: number }
}

/** 操作许可事件（高风险工具执行前） */
export interface ToolPermissionEventData {
  request_id: string
  task_id: number
  agent_id: number
  /** shell_exec / code_exec */
  tool: string
  /** 工具入参（含命令原文） */
  args: Record<string, unknown>
  workspace_path: string
  risk: string
  /** 等待秒数，超时按拒绝 */
  expires_in: number
  reason: string
  /* ---- V2-A1（additive）：审批与参数/策略绑定 + 补拉所需字段 ---- */
  run_id?: string | null
  /** 规范化参数 SHA-256（键排序/UTF-8） */
  args_hash?: string | null
  /** Mandate 策略版本 */
  policy_version?: string | null
  /** 对应任务步骤序号（用于工具卡审批徽标） */
  step_order?: number | null
  /** LLM tool_call_id（用于工具卡审批徽标） */
  tool_call_id?: string | null
  /** 过期时间 ISO 8601（UTC） */
  expires_at?: string | null
}

/**
 * events.md 5.12 job_status（H3A-C 新增，H3B-F 前端接线）。
 *
 * 仅短元数据；不携带输出正文/命令原文/宿主路径/容器/租约等内部字段。
 * 前端收到后以 `GET /api/v1/jobs/{job_id}` 拉取权威状态与计数。
 */
export interface JobStatusEventData {
  job_id: string
  task_id: number
  state: JobState
  /** 进程退出码；未取到/非进程退出为 null */
  exit_code?: number | null
  /** 失败分类码（≤64）；无错误为 null */
  error_code?: string | null
  /** 已落盘 stdout 字节数（非正文） */
  stdout_bytes?: number
  /** 已落盘 stderr 字节数（非正文） */
  stderr_bytes?: number
  /** H2-03/L3 additive：本 Job 由哪个人工重试 Job 派生（首跑为 null/缺省） */
  retry_of_job_id?: string | null
  /** H2-03/L3 additive：人工重试层数（0=首跑） */
  retry_depth?: number
}

/**
 * events.md 5.13 job_output_available（H3A-C 新增，H3B-F 前端接线）。
 *
 * 只是「有新字节」的提示，不是输出内容；HTTP 输出游标 API 才是读取真源。
 * `seq` 为发送进程内同一 (job_id, stream) 单调递增，不得跨进程比较。
 */
export interface JobOutputAvailableEventData {
  job_id: string
  stream: 'stdout' | 'stderr'
  /** 本批新增字节的起始字节偏移（写入前位置） */
  offset: number
  /** 本批新增字节数（>0；不携带内容） */
  length: number
  /** 进程内同一 job_id+stream 单调递增（1,2,3…） */
  seq: number
  /** true = 该流已收口，之后不会再有新字节 */
  final: boolean
}

/** 通用消息信封（events.md 第 3 节 + V2-A3 additive 可判漏字段） */
export interface WsEnvelope<T> {
  type: WsEventType
  /** ISO 8601，格式 yyyy-MM-ddTHH:mm:ss.SSSZ */
  timestamp: string
  data: T
  /* ---- V2-A3（additive）：旧服务端不发送时全部缺省，按旧消息处理 ---- */
  /** 发送侧唯一事件 ID（evt-<32hex>；前端据此幂等去重） */
  event_id?: string | null
  /** 进程内按 stream_id 单调递增（进程重启可重置；不得跨进程比较） */
  seq?: number | null
  /** 事件流：task:{id} / session:{id} / user:{id} / global */
  stream_id?: string | null
  /** 运行 ID（服务端从 data 提取，缺失为 null） */
  run_id?: string | null
  /** 任务 ID（服务端从 data 提取，缺失为 null） */
  task_id?: number | null
}

/** events.md 5.1 agent_status */
export interface AgentStatusEventData {
  agent_id: number
  agent_name: string
  status: AgentStatus
  /** 当前任务 ID，idle 时为 null */
  task_id: number | null
  message: string
}

/** events.md 5.2 task_progress */
export interface TaskProgressEventData {
  task_id: number
  agent_id: number
  step_order: number
  total_steps: number
  /** 0-100 */
  progress: number
  step_description: string
  tool_used: string
  /** 步骤类型（search/action/subaction/deadend/running/finish；P2.7） */
  step_type?: string | null
  /** 父步骤 ID（分层/嵌套；P2.7） */
  parent_step_id?: number | null
  /** 步骤标签（文件/来源；P2.7） */
  tags?: { icon: string; label: string; color?: string | null }[] | null
}

/** events.md 5.3 conversation_message 的 metadata 字段 */
export interface ConversationMessageMetadata {
  tool_name?: string
  latency_ms?: number
  /** PET-14：闲聊模式标记（当前后端只会在意图为 chitchat 时带 `"chitchat"`） */
  mode?: string
  /** PET-14：情绪标签，取值白名单 6 个（neutral/happy/excited/sad/worried/shy）；非闲聊不带该字段 */
  emotion?: string
  /** PET-14：标签来源。`rule` = 后端规则分类下发；`frontend_fallback` 只由前端本地记账写入 */
  emotion_source?: string
  [key: string]: unknown
}

/** events.md 5.3 conversation_message */
export interface ConversationMessageEventData {
  task_id: number
  /** 会话 ID（P4.5）；前端按它过滤当前聊天、侧栏刷新 */
  session_id: string
  agent_id: number
  role: string
  content: string
  metadata?: ConversationMessageMetadata
}

/**
 * 5.3b assistant_delta：LLM 流式增量（最终以 conversation_message 落库为准）。
 *
 * - 同一 ``message_id`` 的 delta 顺序拼接为一条临时助手气泡；
 * - ``done=true`` 且 ``discard=true`` 表示该轮流式结果被丢弃（如工具调用轮），前端删除临时气泡；
 * - ``done=true`` 且 ``discard=false`` 为流结束（保留拼接结果，等待落库消息收敛）。
 */
export interface AssistantDeltaEventData {
  task_id: number
  agent_id: number
  session_id: string
  message_id: string
  delta: string
  done: boolean
  discard?: boolean
}

/** events.md 5.4 notification */
export interface NotificationEventData {
  notification_type: string
  agent_id: number
  agent_name: string
  title: string
  content: string
  priority: string
}

/** events.md 5.5 plan_review 的步骤项 */
export interface PlanReviewStep {
  /** 步骤序号，从 1 开始 */
  order: number
  description: string
  tool: string
}

/** events.md 5.5 plan_review */
export interface PlanReviewEventData {
  task_id: number
  agent_id: number
  steps: PlanReviewStep[]
  /** R-02 additive：计划规范化 SHA-256（旧 Python 不发送 → undefined） */
  plan_hash?: string | null
  /** R-02 additive：计划版本（每次生成/编辑 +1） */
  plan_version?: number | null
  /** 2026-12-13：Plan 模式只读计划（展示用；无确认/修改动作） */
  readonly?: boolean
}

/**
 * events.md 5.11 plan_updated（R-02 新增）。
 *
 * 计划被修改/重规划后广播，结构与 plan_review 相同（另带可选 instruction）；
 * 前端整体替换待确认计划并提示「计划已更新，请重新确认」。
 */
export interface PlanUpdatedEventData extends PlanReviewEventData {
  /** 可选：触发本次更新的用户意见 */
  instruction?: string | null
}

/**
 * events.md 5.6 tts_request。
 * P4.5/T44-R1 起增加可选 scene；旧后端不传时前端退化为只看总开关。
 */
export interface TtsRequestEventData {
  agent_id: number
  text: string
  session_id: string
  /** 播报场景；缺省表示旧事件，不按 tts_scenes 过滤 */
  scene?: 'error' | 'waiting_input' | 'done' | 'status_change'
}

/** 连接状态（供 UI 显示实时通道在线/离线） */
export type WsConnectionState = 'idle' | 'connecting' | 'open' | 'reconnecting' | 'closed'

/* -------------------------------------------------------------------------- */
/* V2-A3：信封判漏（event_id 去重 / stream+seq 判重/乱序/缺口）               */
/* -------------------------------------------------------------------------- */

/** 单个事件流的游标状态（页面/任务切换按 stream_id 隔离，不串流） */
export interface WsStreamState {
  stream_id: string
  /** 当前连接内已见过的最大 seq；0 = 尚未建立基线 */
  last_seq: number
  /** 最近一次恢复成功的时间（毫秒时间戳；仅作展示） */
  last_sync_at: number | null
  /** 该流是否正在恢复 */
  recovering: boolean
  /** 最近一次恢复失败原因（空串=无错） */
  error: string
  /** 是否检测到 seq 缺口/乱序（恢复成功后清除） */
  gap: boolean
}

/** 信封判定结果 */
export interface WsEnvelopeVerdict {
  /** 是否继续分发到 store/订阅者（false=丢弃） */
  dispatch: boolean
  /** 判定原因（日志/测试可读） */
  reason: 'legacy' | 'first' | 'in_order' | 'event_seen' | 'duplicate' | 'out_of_order' | 'gap'
  /** 是否需要触发一次权威数据恢复（缺口/乱序） */
  needs_recovery: boolean
}

/** event_id 去重集合上限（短 LRU，避免无限增长） */
export const WS_SEEN_EVENT_LIMIT = 512

/** 缺口语义封装：event_id 幂等 + 每流 seq 基线。 */
export class WsStreamRegistry {
  private streams = new Map<string, WsStreamState>()
  /** 已见 event_id（Map 迭代顺序=插入顺序，超限淘汰最旧） */
  private seen_events = new Map<string, true>()

  /** 查看某流状态（不存在返回 undefined；不创建） */
  state_of(stream_id: string): WsStreamState | undefined {
    return this.streams.get(stream_id)
  }

  /** 当前所有流快照（供 UI/日志） */
  snapshot(): WsStreamState[] {
    return [...this.streams.values()].map((state) => ({ ...state }))
  }

  /** 已保留的 event_id 数量（测试用） */
  get seen_event_count(): number {
    return this.seen_events.size
  }

  private ensure(stream_id: string): WsStreamState {
    let state = this.streams.get(stream_id)
    if (!state) {
      state = {
        stream_id,
        last_seq: 0,
        last_sync_at: null,
        recovering: false,
        error: '',
        gap: false
      }
      this.streams.set(stream_id, state)
    }
    return state
  }

  private remember(event_id: string): void {
    this.seen_events.set(event_id, true)
    while (this.seen_events.size > WS_SEEN_EVENT_LIMIT) {
      const oldest = this.seen_events.keys().next().value
      if (oldest === undefined) break
      this.seen_events.delete(oldest)
    }
  }

  /**
   * 判定一条业务信封：
   * - 无 ``stream_id/seq`` 的旧消息 → 照常分发（不误判）；
   * - ``event_id`` 已见 → 丢弃；
   * - 首次见到该流 → 建立基线（不因 seq 从中间开始就误报缺口，连接建立时已统一恢复）；
   * - ``seq === last_seq`` → 重复丢弃；``seq < last_seq`` → 乱序丢弃并触发恢复；
   * - ``seq === last_seq + 1`` → 正常；``seq > last_seq + 1`` → 缺口，**事件照常分发**
   *   并触发恢复（不丢事件、不阻塞后续分发）。
   */
  inspect(envelope: Pick<WsEnvelope<unknown>, 'event_id' | 'seq' | 'stream_id'>): WsEnvelopeVerdict {
    const event_id = typeof envelope.event_id === 'string' ? envelope.event_id.trim() : ''
    if (event_id && this.seen_events.has(event_id)) {
      return { dispatch: false, reason: 'event_seen', needs_recovery: false }
    }
    if (event_id) this.remember(event_id)

    const stream_id = typeof envelope.stream_id === 'string' ? envelope.stream_id.trim() : ''
    const seq = Number(envelope.seq)
    if (!stream_id || !Number.isFinite(seq) || seq <= 0) {
      return { dispatch: true, reason: 'legacy', needs_recovery: false }
    }

    const state = this.ensure(stream_id)
    if (state.last_seq <= 0) {
      state.last_seq = seq
      return { dispatch: true, reason: 'first', needs_recovery: false }
    }
    if (seq === state.last_seq) {
      return { dispatch: false, reason: 'duplicate', needs_recovery: false }
    }
    if (seq < state.last_seq) {
      // 乱序/迟到：不重复分发（避免消息双份），交给权威数据恢复补齐
      state.gap = true
      return { dispatch: false, reason: 'out_of_order', needs_recovery: true }
    }
    if (seq > state.last_seq + 1) {
      state.last_seq = seq
      state.gap = true
      return { dispatch: true, reason: 'gap', needs_recovery: true }
    }
    state.last_seq = seq
    return { dispatch: true, reason: 'in_order', needs_recovery: false }
  }

  /**
   * 新连接建立：清空每流 seq 基线。
   * 服务端进程重启后 seq 会从 1 重新开始；若沿用旧基线会误判「全部乱序」。
   * event_id 去重保留（跨重连仍有意义，且长度有界）。
   */
  reset_connection(): void {
    for (const state of this.streams.values()) state.last_seq = 0
  }

  begin_recovery(): void {
    for (const state of this.streams.values()) state.recovering = true
  }

  finish_recovery(now: number = Date.now()): void {
    for (const state of this.streams.values()) {
      state.recovering = false
      state.last_sync_at = now
      state.gap = false
      state.error = ''
    }
  }

  fail_recovery(message: string): void {
    for (const state of this.streams.values()) {
      state.recovering = false
      state.error = message
    }
  }
}

/** 重连回放最多携带的流数量（与服务端 MAX_RESUME_STREAMS 一致） */
export const WS_RESUME_MAX_STREAMS = 20

/**
 * 由当前流游标快照构造重连回放查询参数（形如 `&resume=task:12:8,session:ab:3`）。
 *
 * 仅携带 last_seq>0 的非全局流，按游标从大到小取前 N 条；无可用流返回空串。
 * 必须在 `reset_connection()` 之前调用，否则游标已被清零。
 */
export function buildResumeQuery(snapshot: readonly WsStreamState[]): string {
  const pairs = snapshot
    .filter(
      (state) =>
        state.last_seq > 0 && state.stream_id && state.stream_id !== 'global'
    )
    .sort((a, b) => b.last_seq - a.last_seq)
    .slice(0, WS_RESUME_MAX_STREAMS)
    .map((state) => `${state.stream_id}:${state.last_seq}`)
  if (!pairs.length) return ''
  return `&resume=${encodeURIComponent(pairs.join(','))}`
}

/* -------------------------------------------------------------------------- */
/* V2-A3：可见的同步状态（供顶栏状态条，不新增全局弹窗）                       */
/* -------------------------------------------------------------------------- */

export type WsSyncPhase = 'idle' | 'syncing' | 'synced' | 'failed'

export interface WsSyncSnapshot {
  /** 连接状态（与通道状态同步，组件只订阅这一份快照） */
  connection: WsConnectionState
  /** 恢复阶段：idle=未恢复过；syncing=恢复中；synced=已同步；failed=同步失败可重试 */
  phase: WsSyncPhase
  /** 本次恢复触发原因：open/reconnect/visibility/gap/manual/... */
  reason: string
  /** 最近一次恢复成功的 ISO 时间（展示 HH:mm:ss） */
  last_sync_at: string | null
  /** 最近一次恢复失败原因（空串=无错） */
  error: string
}

/** 全局单例同步状态（模块级 reactive；组件直接 import 使用） */
export const wsSyncState = reactive<WsSyncSnapshot>({
  connection: 'idle',
  phase: 'idle',
  reason: '',
  last_sync_at: null,
  error: ''
})

/* -------------------------------------------------------------------------- */
/* V2-A3：重连/可见性恢复编排                                                  */
/* -------------------------------------------------------------------------- */

/** 恢复去抖（毫秒）：缺口风暴/连续可见性事件合并为一次 */
export const RECOVERY_DEBOUNCE_MS = 300
/** 单次恢复最多续拉的 canonical 事件页数（防止断线过久时无界翻页） */
export const RECOVERY_EVENT_PAGE_MAX = 3

/** 恢复结果（供日志/测试断言；不含任何伪造状态） */
export interface RealtimeRecoveryResult {
  task_id: number | null
  session_id: string | null
  /** 任务详情是否成功刷新（权威步骤/状态） */
  task_detail: boolean
  /** 会话消息是否成功按对话 API 合并 */
  messages: boolean
  /** 会话任务卡片是否成功刷新（终态/状态点权威） */
  session_tasks: boolean
  /** 待审批是否成功补拉（A1 action；内部失败不抛出） */
  approvals: boolean
  /** canonical 事件实际拉取页数（0=无任务/失败前未拉） */
  event_pages: number
  /** 计划确认恢复动作 */
  plan_action: 'restored' | 'cleared' | 'unchanged' | 'none'
}

function describe_recovery_error(error: unknown): string {
  if (error instanceof Error && error.message) return error.message
  return '同步失败'
}

/** 任务终态/执行中：计划已不再 pending，恢复时清理本地残留 plan_review */
const PLAN_SETTLED_STATUSES = new Set(['executing', 'retrying', 'done', 'error', 'cancelled'])

/** 把 TaskDetail.plan_steps 规范化为 plan_review.steps（缺失字段不伪造描述） */
function normalize_plan_steps(raw: unknown): PlanReviewStep[] {
  if (!Array.isArray(raw)) return []
  const steps: PlanReviewStep[] = []
  raw.forEach((item, index) => {
    if (!item || typeof item !== 'object') return
    const record = item as { order?: unknown; description?: unknown; tool?: unknown }
    const description = typeof record.description === 'string' ? record.description.trim() : ''
    if (!description) return
    const order = Number(record.order)
    const tool = typeof record.tool === 'string' ? record.tool.trim() : ''
    steps.push({
      order: Number.isFinite(order) && order > 0 ? Math.trunc(order) : index + 1,
      description,
      tool: tool || 'none'
    })
  })
  return steps
}

/**
 * 从 canonical 事件判定计划是否仍处于「待确认」：
 * - 见到 ``plan_confirmed`` → 已确认；
 * - 最后一条计划/澄清事件是 ``clarify_requested``（之后没有 ``clarify_resumed``）→
 *   当前在等用户补充（clarify 挂起也是 waiting_input），**不能**重弹计划确认。
 * 事件按接口顺序（同流 seq 升序）扫描；没见到相关事件时全部为 false（由调用方回退到详情判断）。
 */
function plan_hint_from_events(events: readonly EventItem[]): {
  confirmed: boolean
  clarify_pending: boolean
} {
  let confirmed = false
  let clarify_pending = false
  for (const event of events) {
    switch (event.type) {
      case 'plan_requested':
        confirmed = false
        clarify_pending = false
        break
      case 'plan_confirmed':
        confirmed = true
        clarify_pending = false
        break
      case 'clarify_requested':
        clarify_pending = true
        break
      case 'clarify_resumed':
        if (clarify_pending) clarify_pending = false
        break
      default:
        break
    }
  }
  return { confirmed, clarify_pending }
}

/**
 * 计划确认恢复：以任务详情（status + plan_steps + steps）与 canonical 事件为准。
 * - 已确认/已执行（有 steps、plan_confirmed 事件）/已终态 → 清理同任务残留 plan_review；
 * - clarify 挂起（clarify_requested 未 resume）→ 不重弹计划确认；
 * - 仍 pending（planning/waiting_input 且尚无执行步骤/澄清）且本地无 plan_review
 *   → 用 plan_steps 重新挂起。
 */
function restore_plan_from_detail(
  store: ReturnType<typeof useTaskStore>,
  events: readonly EventItem[] = []
): RealtimeRecoveryResult['plan_action'] {
  const task = store.current_task
  if (!task) return 'none'
  const plan = store.plan_review
  const status = String(task.status ?? '')
  const hint = plan_hint_from_events(events)

  const clear_stale = (): boolean => {
    if (!plan || plan.task_id !== task.id) return false
    store.clearPlanReview()
    return true
  }

  if (PLAN_SETTLED_STATUSES.has(status) || hint.confirmed) {
    return clear_stale() ? 'cleared' : 'unchanged'
  }
  if (status !== 'planning' && status !== 'waiting_input') return 'unchanged'
  if (hint.clarify_pending) return 'unchanged'
  // 已产生执行步骤 ⇒ 计划已确认并进入执行（clarify 挂起也会是 waiting_input），不得重弹确认
  if (Array.isArray(task.steps) && task.steps.length > 0) {
    return clear_stale() ? 'cleared' : 'unchanged'
  }
  if (plan) return 'unchanged'
  const steps = normalize_plan_steps(task.plan_steps)
  if (!steps.length) return 'unchanged'
  const restored: PlanReviewEventData = { task_id: task.id, agent_id: task.agent_id, steps }
  // R-02：有权威 hash/version 才带上（旧后端没有 → 保持旧形状，不塞 null）
  if (task.plan_hash) restored.plan_hash = task.plan_hash
  if (typeof task.plan_version === 'number') restored.plan_version = task.plan_version
  store.applyPlanReview(restored)
  return 'restored'
}

/** 按 cursor 续拉 canonical 事件（只读；最多 RECOVERY_EVENT_PAGE_MAX 页） */
async function pull_canonical_events(
  store: ReturnType<typeof useEventTraceStore>,
  task_id: number
): Promise<number> {
  await store.load(task_id, { force: true })
  let state = store.state_of(task_id)
  if (!state.loaded_once && state.error) throw new Error(state.error)

  let pages = 1
  while (pages < RECOVERY_EVENT_PAGE_MAX) {
    state = store.state_of(task_id)
    if (!state.has_more || state.loading || state.degraded) break
    const cursor_before = state.cursor
    await store.load_more(task_id)
    const after = store.state_of(task_id)
    pages += 1
    if (!after.loaded_once && after.error) throw new Error(after.error)
    if (!after.has_more || after.cursor === cursor_before) break
  }
  return pages
}

/**
 * V2-A3 权威恢复（只读/合并，不调用 execute/confirm/permission 等写接口）。
 *
 * 合并顺序（后写的权威数据优先，旧 WS 事件不得把终态改回 running）：
 *   1. 任务详情（status/steps/plan_steps）—— 任务终态与步骤的权威来源；
 *   2. 会话消息（对话 API，按 id/回显去重合并）+ 会话任务卡片（终态/状态点）；
 *   3. canonical 事件 —— 从本地 cursor 续拉（最多 3 页），推进 EventTrace 游标；
 *   4. 计划确认 —— 详情 status/plan_steps/steps + canonical clarify/plan 事件（仍 pending 才展示）；
 *   5. 待审批 —— 复用 A1 ``rehydratePendingApprovals``（已过期/已决定不复活）。
 *
 * 失败时保留各 store 旧数据并抛出聚合错误（由 wsClient 置 ``failed`` 供 UI 重试）。
 */
export async function recoverRealtimeState(): Promise<RealtimeRecoveryResult> {
  const session_store = useSessionStore()
  const task_store = useTaskStore()
  const trace_store = useEventTraceStore()

  const session_id = session_store.current_session_id ?? null
  const task_id = task_store.current_task?.id ?? null
  const errors: string[] = []
  const result: RealtimeRecoveryResult = {
    task_id,
    session_id,
    task_detail: false,
    messages: false,
    session_tasks: false,
    approvals: false,
    event_pages: 0,
    plan_action: 'none'
  }

  // 恢复期间用户可能切任务：迟到响应不得覆盖当前任务（也不补拉旧任务审批）
  let active_task_id = task_id
  if (task_id != null) {
    try {
      // 覆盖式写入服务端详情：终态以服务端为准（不会被旧 WS 事件回退）
      result.task_detail = await task_store.reconcileTaskDetail(task_id)
      if (!result.task_detail) active_task_id = null
    } catch (error) {
      errors.push(`任务详情：${describe_recovery_error(error)}`)
    }
  }

  if (session_id) {
    try {
      await session_store.reconcileSessionMessages(session_id)
      result.messages = true
    } catch (error) {
      errors.push(`消息：${describe_recovery_error(error)}`)
    }
    try {
      // 任务卡片状态点/终态以服务端列表为准（断线期间完成的任务不能一直显示执行中）
      await session_store.fetchSessionTasks(session_id)
      result.session_tasks = true
    } catch (error) {
      errors.push(`任务列表：${describe_recovery_error(error)}`)
    }
  }

  // 先拉 canonical 事件：计划是否仍 pending 需要参考 clarify/plan 事件（避免 clarify 挂起被误判成待确认）
  let canonical_events: EventItem[] = []
  if (active_task_id != null) {
    try {
      result.event_pages = await pull_canonical_events(trace_store, active_task_id)
      canonical_events = trace_store.state_of(active_task_id).events
    } catch (error) {
      errors.push(`事件补拉：${describe_recovery_error(error)}`)
    }
  }

  if (active_task_id != null) {
    // 详情刷新失败时保留本地计划弹窗原状（不能用过期详情清掉/重建待确认计划）
    if (result.task_detail) {
      result.plan_action = restore_plan_from_detail(task_store, canonical_events)
    }
    try {
      await task_store.rehydratePendingApprovals(active_task_id)
      result.approvals = true
    } catch (error) {
      errors.push(`待审批：${describe_recovery_error(error)}`)
    }
  }

  if (errors.length) throw new Error(errors.join('；'))
  return result
}

/** 数据事件处理器 */
type DataHandler<T> = (data: T, envelope: WsEnvelope<T>) => void

/* -------------------------------------------------------------------------- */
/* 重连策略（events.md 第 6 节给出的官方退避序列）                             */
/* -------------------------------------------------------------------------- */

const RECONNECT_DELAYS_MS = [1000, 2000, 4000, 8000, 16000, 30000] as const
const MAX_RETRIES = 10
/** 1008 Policy Violation：服务端策略性拒绝（Origin 白名单 / ticket 永久失效），不自动重连 */
const WS_CLOSE_POLICY_VIOLATION = 1008
/** 心跳间隔 30 秒（events.md 第 2 节） */
const HEARTBEAT_INTERVAL_MS = 30_000

/* -------------------------------------------------------------------------- */
/* V2-A6：ticket 获取失败分类与迁移开关（默认绝不回退 URL JWT）                */
/* -------------------------------------------------------------------------- */

/**
 * 构建期显式开关：仅当旧后端（无 /ws-ticket）且部署方明确开启时，才允许回退
 * `?token=`（Python 侧必须同时 `WS_ALLOW_JWT_QUERY=true`）。默认关闭。
 * 运行时读取 import.meta.env，便于测试用 vi.stubEnv 覆盖。
 */
function legacy_query_token_fallback_enabled(): boolean {
  // env.d.ts 不在 A6 白名单内：用局部类型扩展读取构建期变量，不改全局声明
  const env = import.meta.env as ImportMetaEnv & { readonly VITE_WS_ALLOW_JWT_QUERY?: string }
  return env.VITE_WS_ALLOW_JWT_QUERY === 'true'
}

/** 取 ticket 端点不存在（旧后端 / 旧网关）：HTTP 404 或业务码 40401。 */
function is_ticket_endpoint_missing(error: unknown): boolean {
  if (error instanceof ApiError) return error.code === 40401 || error.code === 404
  const status = (error as { response?: { status?: number } } | null)?.response?.status
  return status === 404
}

/** 面向 wsSyncState.error 的可读原因（不含任何 ticket/JWT 明文）。 */
function describe_ticket_error(error: unknown): string {
  if (is_ticket_endpoint_missing(error)) {
    return '后端不支持 WS ticket（版本不匹配）：请将前后端升级到同一版本'
  }
  if (error instanceof Error && error.message) return `获取 WS ticket 失败：${error.message}`
  return '获取 WS ticket 失败'
}

class WsClient {
  private socket: WebSocket | null = null
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  /** 已重试次数（events.md 第 6 节 reconnectStrategy.retries） */
  private retries = 0
  /** 手动关闭标记：为 true 时不再自动重连 */
  private manualClose = false
  private state: WsConnectionState = 'idle'
  /** V2-A6：取 ticket 请求在途（防止 connect 重入并发申请多张） */
  private ticketFetching = false

  private dataHandlers = new Map<WsEventType, Set<DataHandler<never>>>()
  private stateHandlers = new Set<(state: WsConnectionState) => void>()
  /** 全量恢复逻辑（由 main.ts 注入：GET /api/v1/agents/status） */
  private fullRestoreHandler: (() => Promise<void>) | null = null
  /** V2-A3：权威数据恢复逻辑（由 main.ts 注入：recoverRealtimeState） */
  private recoveryHandler: (() => Promise<unknown>) | null = null
  /** V2-A3：信封判漏注册表（event_id 去重 + 每流 seq） */
  private streamRegistry = new WsStreamRegistry()
  private recoveryTimer: ReturnType<typeof setTimeout> | null = null
  private recoveryRunning = false
  private recoveryQueued = false
  private recoveryQueuedReason = ''

  constructor() {
    // V2-A3：页面从后台恢复可见时补拉一次权威数据（HTTP 只读；不依赖 WS 是否仍 open）
    if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') {
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState !== 'visible') return
        if (this.state !== 'open' && this.state !== 'reconnecting') return
        this.requestRealtimeRecovery('visibility', 0)
      })
    }
  }

  /* ------------------------------- 配置注入 ------------------------------- */

  /** 注入「重连后全量恢复」回调（events.md 第 6 节） */
  setFullRestoreHandler(handler: () => Promise<void>): void {
    this.fullRestoreHandler = handler
  }

  /** 注入「重连/可见性/缺口后权威数据恢复」回调（V2-A3；main.ts 装配） */
  setRealtimeRecoveryHandler(handler: () => Promise<unknown>): void {
    this.recoveryHandler = handler
  }

  /** 手动重试同步（状态条「同步失败（重试）」/用户显式操作） */
  retryRealtimeSync(): void {
    this.requestRealtimeRecovery('manual', 0)
  }

  /** 当前各事件流游标快照（诊断/测试；只读副本） */
  get streamStates(): WsStreamState[] {
    return this.streamRegistry.snapshot()
  }

  /* ------------------------------- 状态查询 ------------------------------- */

  get isConnected(): boolean {
    return this.socket?.readyState === WebSocket.OPEN
  }

  get currentState(): WsConnectionState {
    return this.state
  }

  get retryCount(): number {
    return this.retries
  }

  /* ------------------------------- 事件订阅 ------------------------------- */

  /** 订阅某类事件（例如 Voice 页订阅 tts_request） */
  on<T>(type: WsEventType, handler: DataHandler<T>): void {
    const set = this.dataHandlers.get(type) ?? new Set<DataHandler<never>>()
    set.add(handler as unknown as DataHandler<never>)
    this.dataHandlers.set(type, set)
  }

  /** 取消订阅 */
  off<T>(type: WsEventType, handler: DataHandler<T>): void {
    this.dataHandlers.get(type)?.delete(handler as unknown as DataHandler<never>)
  }

  /** 订阅连接状态变化 */
  onStateChange(handler: (state: WsConnectionState) => void): void {
    this.stateHandlers.add(handler)
  }

  /* ------------------------------- 生命周期 ------------------------------- */

  /**
   * 建立连接（登录成功后调用）。
   * 若本地无 Token 则直接拒绝——取 ticket 的 HTTP 请求仍需用户 JWT（events.md 第 2 节）。
   *
   * V2-A6：先向 Java 换取短期一次性 ticket，再用 `?ticket=` 建 WS；
   * 取 ticket 失败进入既有指数退避；每次重连都会重新取（不复用旧 ticket）。
   */
  connect(): void {
    const token = getToken()
    if (!token) {
      // 无 Token 不建立连接，登录态由路由守卫负责引导
      return
    }
    if (this.socket && (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)) {
      return
    }
    if (this.ticketFetching) {
      // 已有取 ticket 请求在途：不并发重复申请
      return
    }

    this.manualClose = false
    this.setState(this.retries > 0 ? 'reconnecting' : 'connecting')
    void this.openWithTicket(token)
  }

  /** 取 ticket → 建 WS；失败按退避重试，不静默吞错。 */
  private async openWithTicket(token: string): Promise<void> {
    this.ticketFetching = true
    try {
      let ticket: string
      try {
        ticket = (await fetchWsTicket()).ticket
      } catch (error) {
        if (this.manualClose) return
        this.markTicketError(describe_ticket_error(error))

        if (legacy_query_token_fallback_enabled() && is_ticket_endpoint_missing(error)) {
          // 构建期显式迁移开关：仅旧后端 + 显式开启时回退；默认绝不把 JWT 放回 URL
          wsSyncState.reason = 'ticket-legacy'
          const resumeQuery = buildResumeQuery(this.streamRegistry.snapshot())
          this.openSocket(
            this.buildSocketUrl(`token=${encodeURIComponent(token)}${resumeQuery}`)
          )
          return
        }

        this.scheduleReconnect()
        return
      }

      if (this.manualClose) return
      // 重连回放：带上当前各流游标，服务端补发断线期间遗漏的事件
      const resumeQuery = buildResumeQuery(this.streamRegistry.snapshot())
      this.openSocket(
        this.buildSocketUrl(`ticket=${encodeURIComponent(ticket)}${resumeQuery}`)
      )
    } finally {
      this.ticketFetching = false
    }
  }

  /** 拼 WS URL（安装版优先用运行时配置；开发期经 Vite /ws 代理）。 */
  private buildSocketUrl(query: string): string {
    const runtime_ws =
      typeof window !== 'undefined' ? window.__VERBOT_CONFIG__?.wsUrl : undefined
    const baseUrl =
      runtime_ws ||
      import.meta.env.VITE_WS_URL ||
      (import.meta.env.DEV
        ? `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws/agent_status`
        : 'ws://localhost:8000/ws/agent_status')
    return `${baseUrl}?${query}`
  }

  /** 建 WebSocket 并挂事件；构造失败按退避重试。 */
  private openSocket(url: string): void {
    try {
      this.socket = new WebSocket(url)
    } catch {
      this.scheduleReconnect()
      return
    }

    this.socket.onopen = () => this.handleOpen()
    this.socket.onmessage = (event) => this.handleMessage(event)
    this.socket.onerror = () => {
      // 错误细节交由 onclose 统一处理，避免重复弹窗
    }
    this.socket.onclose = (event) => this.handleClose(event)
  }

  /** 记录取 ticket 失败（可见状态；不含 ticket/JWT 明文）。 */
  private markTicketError(message: string): void {
    wsSyncState.phase = 'failed'
    wsSyncState.reason = 'ticket'
    wsSyncState.error = message
  }

  /** 主动关闭（登出或组件卸载），不触发自动重连 */
  close(): void {
    this.manualClose = true
    this.stopHeartbeat()
    this.clearReconnectTimer()
    this.clearRecoveryTimer()
    this.retries = 0
    if (this.socket) {
      this.socket.onopen = null
      this.socket.onmessage = null
      this.socket.onerror = null
      this.socket.onclose = null
      if (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING) {
        this.socket.close(1000, 'client logout')
      }
      this.socket = null
    }
    this.setState('closed')
    this.markRealtimeConnected(false)
  }

  /* ------------------------------- 内部实现 ------------------------------- */

  private handleOpen(): void {
    // 连接成功：重置退避计数并启动心跳（events.md 第 6 节 reconnectStrategy.reset）
    const wasReconnect = this.retries > 0
    this.retries = 0
    this.setState('open')
    // V2-A6：ticket 获取失败是连接前错误；连接已建立后清掉该状态，避免状态条误显示
    if (wsSyncState.reason === 'ticket') {
      wsSyncState.phase = 'idle'
      wsSyncState.error = ''
    }
    this.markRealtimeConnected(true)
    this.startHeartbeat()
    // V2-A3：新连接从零建立 seq 基线（服务端进程重启后 seq 会重置，不能沿用旧基线）
    this.streamRegistry.reset_connection()
    // H3B-F：job_output_available 的 seq 也是进程内口径；新连接清空每流基线
    try {
      useJobStore().resetOutputSeqBaselines()
    } catch {
      // Pinia 未就绪时忽略（与其它 store 分发一致）
    }
    // 连接建立与断线重连后均做一次全量恢复：增量通道无法补齐断线期间遗漏的状态
    void this.runFullRestore(wasReconnect)
    // V2-A3：消息/步骤/计划/审批/run 终态的权威恢复（单飞去抖；失败可见可重试）
    this.requestRealtimeRecovery(wasReconnect ? 'reconnect' : 'open', 0)
  }

  private handleClose(event?: CloseEvent): void {
    this.stopHeartbeat()
    this.markRealtimeConnected(false)
    if (this.manualClose) {
      this.setState('closed')
      return
    }
    // 1008 = Policy Violation。服务端为避免 Uvicorn 把 accept 前的 close 映射成 HTTP 403，
    // 改为「先 accept 再 close 1008」，因此浏览器会先触发 onopen 再 onclose。若这里照旧重连，
    // handleOpen 已把 retries 归零，MAX_RETRIES 永远达不到，会退化成每秒取票 + 全量恢复的死循环。
    // 策略性拒绝（Origin 白名单/Ticket 永久失效）属于终态，重连无意义，直接停止并提示刷新。
    if (event?.code === WS_CLOSE_POLICY_VIOLATION) {
      this.retries = MAX_RETRIES
      this.setState('closed')
      wsSyncState.phase = 'failed'
      wsSyncState.reason = 'rejected'
      wsSyncState.error = event.reason || '连接被服务端拒绝（1008），请刷新页面或检查登录状态'
      return
    }
    this.scheduleReconnect()
  }

  /** 指数退避重连（最多 10 次） */
  private scheduleReconnect(): void {
    if (this.retries >= MAX_RETRIES) {
      this.setState('closed')
      // 达到最大重试次数：交由 UI 提示用户手动刷新（不在此处弹窗，避免网络恢复后残留提示）
      return
    }
    const delay = RECONNECT_DELAYS_MS[Math.min(this.retries, RECONNECT_DELAYS_MS.length - 1)]
    this.retries += 1
    this.setState('reconnecting')
    this.clearReconnectTimer()
    this.reconnectTimer = setTimeout(() => this.connect(), delay)
  }

  /** 心跳：每 30 秒发送一次应用层 ping，保持连接与反向代理活性 */
  private startHeartbeat(): void {
    this.stopHeartbeat()
    this.heartbeatTimer = setInterval(() => {
      this.send({ type: 'ping', timestamp: new Date().toISOString(), data: {} })
    }, HEARTBEAT_INTERVAL_MS)
  }

  private stopHeartbeat(): void {
    if (this.heartbeatTimer !== null) {
      clearInterval(this.heartbeatTimer)
      this.heartbeatTimer = null
    }
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
  }

  private clearRecoveryTimer(): void {
    if (this.recoveryTimer !== null) {
      clearTimeout(this.recoveryTimer)
      this.recoveryTimer = null
    }
  }

  /**
   * 请求一次权威恢复（去抖 + 单飞）。
   *
   * - 连接建立、重连、可见性恢复、手动重试、检测到 seq 缺口都会调用；
   * - 去抖窗口内的多次请求合并为一次（避免缺口风暴打成请求风暴）；
   * - 已在恢复中时只排队一次，当前恢复结束后再跑一轮（不并发写 store）。
   */
  private requestRealtimeRecovery(reason: string, delay_ms = RECOVERY_DEBOUNCE_MS): void {
    if (!this.recoveryHandler) return
    wsSyncState.reason = reason
    this.clearRecoveryTimer()
    this.recoveryTimer = setTimeout(() => {
      this.recoveryTimer = null
      void this.runRealtimeRecovery(reason)
    }, Math.max(0, delay_ms))
  }

  private async runRealtimeRecovery(reason: string): Promise<void> {
    if (!this.recoveryHandler) return
    if (this.recoveryRunning) {
      this.recoveryQueued = true
      this.recoveryQueuedReason = reason
      return
    }

    this.recoveryRunning = true
    wsSyncState.phase = 'syncing'
    wsSyncState.reason = reason
    wsSyncState.error = ''
    this.streamRegistry.begin_recovery()
    try {
      await this.recoveryHandler()
      const now = Date.now()
      wsSyncState.phase = 'synced'
      wsSyncState.last_sync_at = new Date(now).toISOString()
      this.streamRegistry.finish_recovery(now)
    } catch (error) {
      // 恢复失败：保留旧数据，状态条显示原因与重试入口（不静默清空）
      const message = error instanceof Error && error.message ? error.message : '同步失败'
      wsSyncState.phase = 'failed'
      wsSyncState.error = message
      this.streamRegistry.fail_recovery(message)
    } finally {
      this.recoveryRunning = false
      if (this.recoveryQueued) {
        this.recoveryQueued = false
        const queued_reason = this.recoveryQueuedReason || reason
        this.recoveryQueuedReason = ''
        this.requestRealtimeRecovery(queued_reason, 0)
      }
    }
  }

  /** 发送原始对象（自动序列化） */
  send(payload: Record<string, unknown>): void {
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(JSON.stringify(payload))
    }
  }

  /** 处理文本帧：区分心跳帧与业务事件帧 */
  private handleMessage(event: MessageEvent): void {
    const raw = typeof event.data === 'string' ? event.data : ''
    if (!raw) return

    // 兼容服务端纯文本心跳帧
    if (raw === 'ping') {
      this.send({ type: 'pong', timestamp: new Date().toISOString(), data: {} })
      return
    }
    if (raw === 'pong') {
      return
    }

    let envelope: WsEnvelope<unknown>
    try {
      envelope = JSON.parse(raw) as WsEnvelope<unknown>
    } catch {
      // 非 JSON 帧忽略，避免脏数据污染业务
      return
    }
    if (!envelope || typeof envelope.type !== 'string') return

    // 应用层心跳：收到 ping 回 pong
    if ((envelope.type as string) === 'ping') {
      this.send({ type: 'pong', timestamp: new Date().toISOString(), data: {} })
      return
    }
    if ((envelope.type as string) === 'pong') {
      return
    }

    // V2-A3：分发前先按 event_id 去重、按 stream_id+seq 判重复/乱序/缺口。
    // 旧服务端不带新字段时 verdict=legacy，照常分发（不误判）。
    const verdict = this.streamRegistry.inspect(envelope)
    if (verdict.dispatch) {
      this.dispatchToStores(envelope)
      this.emitToHandlers(envelope)
    }
    if (verdict.needs_recovery) {
      // 缺口/乱序只触发一次权威恢复（去抖+单飞），当前事件已按判定处理，不阻塞后续分发
      this.requestRealtimeRecovery(`gap:${verdict.reason}`)
    }
  }

  /** 把事件分发到对应 Pinia Store */
  private dispatchToStores(envelope: WsEnvelope<unknown>): void {
    try {
      switch (envelope.type) {
        case 'agent_status':
          useAgentStore().applyAgentStatus(envelope.data as AgentStatusEventData)
          break
        case 'task_progress': {
          const data = envelope.data as TaskProgressEventData
          useAgentStore().applyTaskProgress(data)
          useTaskStore().applyProgress(data)
          break
        }
        case 'conversation_message': {
          const data = envelope.data as ConversationMessageEventData
          // 会话维度：聊天页消息流（P4.5）
          useSessionStore().applyConversation(data)
          // 任务维度：消息中心（Messages 页仍读 task_store.messages）
          useTaskStore().applyConversation(data)
          break
        }
        case 'assistant_delta': {
          const data = envelope.data as AssistantDeltaEventData
          useSessionStore().applyAssistantDelta(data)
          useTaskStore().applyAssistantDelta(data)
          break
        }
        case 'notification':
          useNotificationStore().applyNotification(envelope.data as NotificationEventData)
          break
        case 'pet_action': {
          // AI 自主控制桌宠：移动与演出分开派发，缺字段即不动作（不猜）
          const data = envelope.data as PetActionEventData
          const pet = usePetStore()
          if (data.move && Number.isFinite(data.move.x) && Number.isFinite(data.move.y)) {
            void pet.move_to(data.move.x, data.move.y, data.move.duration_ms ?? 400)
          }
          if (data.clip || data.emotion || typeof data.text === 'string') {
            void pet.play_action(data.clip, data.text, data.emotion)
          }
          break
        }
        case 'plan_review':
          useTaskStore().applyPlanReview(envelope.data as PlanReviewEventData)
          break
        case 'plan_updated':
          useTaskStore().applyPlanUpdated(envelope.data as PlanUpdatedEventData)
          break
        case 'tool_permission_request':
          useTaskStore().applyToolPermission(
            envelope.data as ToolPermissionEventData
          )
          break
        case 'job_status':
          // §5.12：仅短元数据 upsert；权威状态以 HTTP GET /jobs/{id} 为准
          useJobStore().applyJobStatus(
            envelope.data as JobStatusEventData,
            envelope.timestamp
          )
          break
        case 'job_output_available':
          // §5.13：只提示有新字节；正文由 JobStore 走 HTTP 游标拉取
          useJobStore().applyOutputAvailable(
            envelope.data as JobOutputAvailableEventData
          )
          break
        case 'tts_request':
          // TODO(P1)：tts_request 由 Voice 页/播报模块通过 on('tts_request') 订阅并播放语音；
          // 骨架不在此处直接播放，避免默认行为与用户播报开关冲突。
          break
        default:
          // 未知事件类型：忽略以保持向前兼容
          break
      }
    } catch {
      // Store 未初始化（如未挂载 Pinia）时静默忽略，避免影响实时链路
    }
  }

  /** 把事件转发给页面级订阅者 */
  private emitToHandlers(envelope: WsEnvelope<unknown>): void {
    const handlers = this.dataHandlers.get(envelope.type)
    if (!handlers) return
    for (const handler of handlers) {
      try {
        ;(handler as unknown as DataHandler<unknown>)(envelope.data, envelope)
      } catch {
        // 单个订阅者异常不影响其他订阅者
      }
    }
  }

  /** 全量恢复：调用 GET /api/v1/agents/status（events.md 第 6 节） */
  private async runFullRestore(wasReconnect: boolean): Promise<void> {
    if (this.fullRestoreHandler) {
      try {
        await this.fullRestoreHandler()
      } catch {
        // 全量恢复失败不阻断增量通道，下次重连会再次尝试
        void wasReconnect
      }
    }
    // V2-A1：重连后补拉当前任务的 pending 审批（映射不到任务时静默跳过）。
    // V2-A3 的统一恢复（recoverRealtimeState）也会补拉一次；A1 action 幂等，重复调用不产生副作用。
    try {
      const store = useTaskStore()
      const taskId = store.current_task?.id
      if (taskId) {
        await store.rehydratePendingApprovals(taskId)
      }
    } catch {
      // 补拉失败不影响实时链路；下次重连/任务加载会重试
    }
  }

  private setState(state: WsConnectionState): void {
    this.state = state
    // V2-A3：同步状态条与连接状态共用一份快照
    wsSyncState.connection = state
    for (const handler of this.stateHandlers) {
      try {
        handler(state)
      } catch {
        // 忽略订阅者异常
      }
    }
  }

  private markRealtimeConnected(connected: boolean): void {
    try {
      useAgentStore().setRealtimeConnected(connected)
    } catch {
      // Pinia 未就绪时忽略
    }
  }
}

/** 全局单例：全应用共用一条 WebSocket 连接 */
export const wsClient = new WsClient()