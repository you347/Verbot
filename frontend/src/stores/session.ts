/**
 * 本文件用途：会话（Session）维度的全局状态 —— 侧栏列表、聊天消息流、分页游标。
 * 依据契约：
 *   - contracts/openapi/java-api.yaml（session 段：/sessions、/sessions/{id}/messages）
 *   - contracts/ws/events.md 5.3（conversation_message 带 session_id）
 * 主要责任：
 *   1. 维护侧栏会话列表（GET /sessions）与改名/置顶/删除后的局部同步；
 *   2. 维护当前会话的跨 task 消息流（GET /sessions/{id}/messages，升序）+ 向上翻页游标；
 *   3. 维护当前会话的任务卡片数据（GET /tasks?session_id=），供消息流按 task 边界渲染；
 *   4. 消费 WS conversation_message：只有属于当前会话才追加，其它会话只标脏等侧栏刷新。
 * 说明：`stores/task.ts` 仍管任务详情与实时步骤；聊天消息源从本 store 出，不再用 task.messages。
 */
import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import * as sessionApi from '@/api/session'
import type {
  SessionListItem,
  SessionListQuery,
  SessionMessagesData,
  SessionStatus
} from '@/api/session'
import * as taskApi from '@/api/task'
import type { ConversationMessage, TaskDetail, TaskListItem } from '@/api/task'
import type {
  AssistantDeltaEventData,
  ConversationMessageEventData
} from '@/ws/client'
import { EMOTION_LABELS, classify_emotion_local, usePetStore } from '@/stores/pet'
import { useTtsStore } from '@/stores/tts'
import { bindPetTaskState } from '@/composables/usePetTaskState'

/** 单页历史消息条数（与服务端默认一致：1~200） */
const MESSAGES_PAGE_SIZE = 50

/** 会话内任务卡片一次拉取上限（轮次过大时只渲染最近这些，状态点仍以列表项为准） */
const SESSION_TASKS_PAGE_SIZE = 100

/** 消息持久化 key 前缀（带版本号；只保存 status=complete 的消息） */
const CHAT_STORAGE_PREFIX = 'verbot.chat.v2.'

/** 前端扩展字段（不改后端协议）：渲染状态、服务端 seq、乐观消息临时 ID */
export interface ChatMessage extends ConversationMessage {
  status?: 'streaming' | 'complete'
  /** 服务端单调递增序号；仅在后端下发时用于多端合并，不使用客户端时钟排序 */
  seq?: number
  /** 乐观插入的客户端临时 ID，用于服务端确认后做 id 映射替换 */
  client_id?: string
}

let temp_id_counter = 0

/** 生成负数临时 id（避免与历史正数 id / 合成 -task_id 冲突） */
function next_temp_id(): number {
  temp_id_counter += 1
  return -(Date.now() * 1000 + temp_id_counter)
}

function new_client_id(): string {
  temp_id_counter += 1
  return `tmp-${Date.now()}-${temp_id_counter}`
}

function normalize_message(item: ConversationMessage): ChatMessage {
  if ((item as ChatMessage).status) return item as ChatMessage
  const streaming = is_temp_stream_message(item) && (item.metadata as { streaming?: boolean } | undefined)?.streaming === true
  return { ...item, status: streaming ? 'streaming' : 'complete' }
}

function storage_key(session_id: string): string {
  return `${CHAT_STORAGE_PREFIX}${session_id}`
}

/** 读取会话持久化消息（只保留 complete；保持写入时的数组顺序） */
function load_persisted_messages(session_id: string): ChatMessage[] {
  try {
    if (typeof localStorage === 'undefined') return []
    const raw = localStorage.getItem(storage_key(session_id))
    if (!raw) return []
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter((item): item is ChatMessage => !!item && typeof item === 'object' && typeof (item as ChatMessage).content === 'string')
      .map((item) => normalize_message(item))
      .filter((item) => item.status === 'complete')
  } catch {
    return []
  }
}

/** 只持久化 complete 消息，避免刷新后恢复半截流式内容 */
function save_persisted_messages(session_id: string | null, list: readonly ChatMessage[]): void {
  if (!session_id || typeof localStorage === 'undefined') return
  try {
    const complete = list
      .filter((item) => item.status === 'complete')
      .map((item) => {
        const copy: ChatMessage = { ...item, status: 'complete' }
        return copy
      })
    localStorage.setItem(storage_key(session_id), JSON.stringify(complete))
  } catch {
    /* quota / 隐私模式忽略，不影响在线聊天 */
  }
}

function clear_persisted_messages(session_id: string | null): void {
  if (!session_id || typeof localStorage === 'undefined') return
  try {
    localStorage.removeItem(storage_key(session_id))
  } catch {
    /* ignore */
  }
}

/** 待写入消息流的一条（实时事件没有落库 ID，用 0 占位） */
function to_message(
  data: ConversationMessageEventData,
  created_at = new Date().toISOString()
): ChatMessage {
  const raw = data as ConversationMessageEventData & { id?: number; seq?: number }
  return {
    id: typeof raw.id === 'number' && raw.id > 0 ? raw.id : 0,
    task_id: data.task_id,
    session_id: data.session_id,
    role: data.role,
    content: data.content,
    created_at,
    metadata: data.metadata,
    status: 'complete',
    ...(typeof raw.seq === 'number' ? { seq: raw.seq } : {})
  }
}

/** 按 id 去重（id 为 0 / 负数的实时或乐观消息不参与去重） */
function dedupe(list: ChatMessage[]): ChatMessage[] {
  const seen = new Set<number>()
  const out: ChatMessage[] = []
  for (const item of list) {
    if (item.id > 0) {
      if (seen.has(item.id)) continue
      seen.add(item.id)
    }
    out.push(item)
  }
  return out
}

/** 流式临时消息标记（落库 conversation_message 到达后由 {@link dropTempStreamMessages} 清理） */
function is_temp_stream_message(item: ConversationMessage): boolean {
  return item.role === 'assistant' && (item.metadata as { stream_temp?: boolean } | undefined)?.stream_temp === true
}

/**
 * 把服务端快照合并进现有有序数组（**绝不重新排序**）：
 * - 已有正 id 消息保持相对顺序，同 id 时原位替换（保留 client_id 等本地扩展字段）；
 * - 本地临时行（id<=0 的乐观用户消息 / 流式助手占位）先匹配对应的服务端行，
 *   匹配成功后落到该服务端行的位置（历史在前、当前轮在后），未匹配的留在末尾；
 * - 新恢复的服务端行按服务端顺序插入到首个 id 更大的已有行之前，不按客户端时钟重排；
 * - 服务端若是多端增量且带 seq，先按 seq 升序准备 incoming。
 */
function merge_server_snapshot(
  existing: readonly ChatMessage[],
  incoming: readonly ChatMessage[]
): ChatMessage[] {
  const ordered_incoming = (incoming as ChatMessage[]).map(normalize_message)
  if (ordered_incoming.some((item) => typeof item.seq === 'number')) {
    ordered_incoming.sort((a, b) => (a.seq ?? 0) - (b.seq ?? 0))
  }
  const existing_norm = (existing as ChatMessage[]).map(normalize_message)
  const base = existing_norm.filter((item) => item.id > 0)
  const pending = existing_norm.filter((item) => item.id <= 0)

  // incoming 去重（同 id 只认第一条），并建立 id → 下标索引
  const incoming_list: ChatMessage[] = []
  const incoming_id_index = new Map<number, number>()
  for (const item of ordered_incoming) {
    if (item.id > 0) {
      if (incoming_id_index.has(item.id)) continue
      incoming_id_index.set(item.id, incoming_list.length)
    }
    incoming_list.push(item)
  }

  const base_by_id = new Map<number, ChatMessage>()
  for (const item of base) {
    if (!base_by_id.has(item.id)) base_by_id.set(item.id, item)
  }

  // 为 pending 寻找对应的服务端行（pending 相对 incoming 反查，避免多轮同文绑错轮次）
  const pending_to_incoming = new Map<number, number>()
  const incoming_to_pending = new Map<number, number>()
  const taken_by_pending = new Set<number>()
  for (let pi = 0; pi < pending.length; pi += 1) {
    const p = pending[pi]
    const accept = (k: number): boolean => {
      const s = incoming_list[k]
      if (!s || s.id <= 0) return false
      if (taken_by_pending.has(k)) return false
      if (base_by_id.has(s.id)) return false
      return true
    }
    let idx = -1
    if (is_temp_stream_message(p) && p.task_id != null) {
      // 同一 task 最后一条 assistant 服务端消息（最终回答）收敛掉流式占位
      for (let k = incoming_list.length - 1; k >= 0; k -= 1) {
        if (accept(k) && incoming_list[k].role === 'assistant' && incoming_list[k].task_id === p.task_id) {
          idx = k
          break
        }
      }
    }
    if (idx < 0 && p.task_id != null) {
      for (let k = incoming_list.length - 1; k >= 0; k -= 1) {
        const s = incoming_list[k]
        if (
          accept(k) &&
          s.role === p.role &&
          s.content === p.content &&
          s.task_id === p.task_id
        ) {
          idx = k
          break
        }
      }
    }
    if (idx < 0 && p.task_id == null) {
      // 乐观用户消息可能尚未绑定 task_id：按角色 + 内容匹配最新一条，避免粘到旧轮次同文消息上
      for (let k = incoming_list.length - 1; k >= 0; k -= 1) {
        const s = incoming_list[k]
        if (accept(k) && s.role === p.role && s.content === p.content) {
          idx = k
          break
        }
      }
    }
    if (idx >= 0) {
      taken_by_pending.add(idx)
      pending_to_incoming.set(pi, idx)
      incoming_to_pending.set(idx, pi)
    }
  }

  // 基础序列：已有正 id 行保持原有相对顺序，同 id 的 incoming 原位替换
  const used_incoming = new Set<number>()
  const merged: ChatMessage[] = []
  for (const item of base) {
    const server_idx = incoming_id_index.get(item.id)
    if (server_idx != null && !used_incoming.has(server_idx)) {
      const server = incoming_list[server_idx]
      merged.push({ ...item, ...server, task_id: server.task_id ?? item.task_id, status: 'complete' })
      used_incoming.add(server_idx)
    } else {
      merged.push(item)
    }
  }

  // incoming 中尚未落位的行按服务端顺序插入到首个 id 更大的已有行之前：
  // 历史行必然排在本地临时行/新一轮消息之前。
  for (let k = 0; k < incoming_list.length; k += 1) {
    if (used_incoming.has(k)) continue
    const server = incoming_list[k]
    if (server.id > 0 && base_by_id.has(server.id)) continue
    const pi = incoming_to_pending.get(k)
    let resolved: ChatMessage
    if (pi != null) {
      const p = pending[pi]
      resolved = {
        ...p,
        ...server,
        task_id: server.task_id ?? p.task_id,
        client_id: p.client_id,
        status: 'complete'
      }
    } else {
      resolved = { ...server, status: 'complete' }
    }
    let insert_at = merged.length
    if (resolved.id > 0) {
      const pos = merged.findIndex((m) => m.id > 0 && m.id > resolved.id)
      if (pos >= 0) insert_at = pos
    }
    merged.splice(insert_at, 0, resolved)
  }

  // 尚未与服务端对上的本地临时行（乐观用户消息 / 流式助手占位）保留在末尾
  for (let pi = 0; pi < pending.length; pi += 1) {
    if (pending_to_incoming.has(pi)) continue
    merged.push(pending[pi])
  }
  return dedupe(merged)
}

/**
 * 把一条 assistant_delta 应用到消息列表（纯函数，不修改入参）。
 *
 * - 按 `message_id` 找到同一轮的临时助手气泡并顺序拼接 delta；
 * - `done=true` 且 `discard=true`：删除临时气泡（如工具调用轮流式结果被丢弃）；
 * - `done=true` 且 `discard=false`：保留拼接结果并标记流结束，等待落库消息收敛；
 * - 同一 `message_id` 的临时气泡仅保留一条，不产生重复 ID（id=0）。
 */
export function applyAssistantDeltaToMessages(
  list: readonly ChatMessage[],
  data: AssistantDeltaEventData
): ChatMessage[] {
  const index = list.findIndex(
    (item) =>
      is_temp_stream_message(item) &&
      (item.metadata as { message_id?: string } | undefined)?.message_id === data.message_id
  )
  if (data.done && data.discard) {
    if (index < 0) return [...list]
    const next = [...list]
    next.splice(index, 1)
    return next
  }
  if (index >= 0) {
    const current = list[index]
    const metadata = {
      ...(current.metadata ?? {}),
      streaming: !data.done,
      ...(data.done ? { stream_done: true } : {})
    }
    const next = [...list]
    next[index] = {
      ...current,
      content: current.content + (data.delta ?? ''),
      metadata,
      status: data.done ? 'complete' : 'streaming'
    }
    return next
  }
  if (!data.delta && data.done) return [...list]
  const created: ChatMessage = {
    id: 0,
    task_id: data.task_id,
    session_id: data.session_id,
    role: 'assistant',
    content: data.delta ?? '',
    created_at: new Date().toISOString(),
    status: data.done ? 'complete' : 'streaming',
    client_id: new_client_id(),
    metadata: {
      stream_temp: true,
      streaming: !data.done,
      message_id: data.message_id,
      agent_id: data.agent_id,
      ...(data.done ? { stream_done: true } : {})
    }
  }
  // 流式助手回复必须是数组最后一项；用户乐观消息已在它之前
  return [...list, created]
}

/** 丢弃某一任务下所有流式临时助手气泡（落库 assistant 消息到达时收敛用） */
export function dropTempStreamMessages(
  list: readonly ChatMessage[],
  task_id: number | null
): ChatMessage[] {
  if (task_id == null) return [...list]
  return list.filter((item) => !(is_temp_stream_message(item) && item.task_id === task_id))
}

/**
 * 去重「实时 user 回显」与「持久化 user 行」。
 *
 * Python 在任务启动时会推一条 id=0 的 `conversation_message(role=user)` 实时回显，
 * Java 同时把同一条消息写入 `conversation_logs`；会话加载/WS 再到达时会出现两个气泡。
 * 这里仅在**同一 task_id + 完全同文**时丢弃 id=0 回显；带 `metadata.steered` 的插话
 * （有意重复）永不丢弃，不同轮次的同文也不互相影响。
 */
export function reconcile_echoed_user_messages(
  list: readonly ChatMessage[]
): ChatMessage[] {
  const persisted = new Set<string>()
  for (const item of list) {
    if (item.id > 0 && item.role === 'user' && item.task_id != null) {
      persisted.add(`${item.task_id}\u0000${item.content}`)
    }
  }
  const seen_echo = new Set<string>()
  return list.filter((item) => {
    if (item.role !== 'user' || item.task_id == null) return true
    if ((item.metadata as { steered?: boolean; optimistic?: boolean } | undefined)?.steered) return true
    if ((item.metadata as { optimistic?: boolean } | undefined)?.optimistic) return true
    const key = `${item.task_id}\u0000${item.content}`
    if (item.id > 0) return true
    if (item.id === 0) {
      // 已有持久化行 → 丢弃回显；没有持久化行时，同一 task 同文的多条回显也只留第一条。
      if (persisted.has(key) || seen_echo.has(key)) return false
      seen_echo.add(key)
    }
    return true
  })
}

/**
 * 一轮任务的「用户原始指令」兜底（真实来源 TaskDetail.input_text）。
 *
 * 后端只在执行期写 conversation_message；被取消/报错在落库前的任务没有对话行，
 * 但它的 input_text 仍是用户真实说过的话。会话级快照缺该端点时按 task 扇出取回，
 * 用本结构承载，再由 {@link mergeRoundInstructions} 归并进消息流（不伪造助手回复）。
 */
export interface RoundInstruction {
  task_id: number
  content: string
  created_at: string
  session_id: string | null
}

/**
 * 兼容保留的时间比较器（仅测试/旧工具使用，聊天渲染**不再**按它重排）。
 * 时间只用于展示；消息顺序以数组顺序为准，多端同步使用服务端 seq。
 */
export function compareMessageTime(a: ConversationMessage, b: ConversationMessage): number {
  const ta = a.task_id ?? 0
  const tb = b.task_id ?? 0
  if (ta === tb) {
    // 同轮首条用户指令必须排在助手回复/工具消息之前；实时回显的到达时间晚于任务开始，
    // 不能让它按「到达时间」掉到最终回答后面。steered 插话仍按真实时间排序。
    const a_initial_user =
      a.role === 'user' &&
      a.id === 0 &&
      !(a.metadata as { steered?: boolean } | undefined)?.steered
    const b_initial_user =
      b.role === 'user' &&
      b.id === 0 &&
      !(b.metadata as { steered?: boolean } | undefined)?.steered
    if (a_initial_user !== b_initial_user) return a_initial_user ? -1 : 1
    if (a.created_at < b.created_at) return -1
    if (a.created_at > b.created_at) return 1
    return a.id - b.id
  }
  if (a.created_at < b.created_at) return -1
  if (a.created_at > b.created_at) return 1
  return ta - tb
}

/**
 * 纯函数（零 IO）：把「缺用户消息的轮次」用 input_text 合成一条 user 气泡。
 *
 * - 真实消息里已有该 task 的 user 行 → 不合成；
 * - 合成消息 id = -task_id（负数），插到同轮第一条消息之前，否则追加到末尾；
 * - **不按时间重排**，保持数组顺序。
 */
export function mergeRoundInstructions(
  messages: readonly ChatMessage[],
  instructions: readonly RoundInstruction[]
): ChatMessage[] {
  const have_user = new Set<number>()
  for (const m of messages) {
    if (m.role === 'user' && m.task_id != null) have_user.add(m.task_id)
  }
  const merged: ChatMessage[] = messages.map(normalize_message)
  // 兜底指令此前只能从任务列表扇出；按服务端单调 task_id 排列，不使用客户端时钟
  const ordered_instructions = [...instructions].sort((a, b) => a.task_id - b.task_id)
  for (const ins of ordered_instructions) {
    if (!ins.content || have_user.has(ins.task_id)) continue
    have_user.add(ins.task_id)
    const synthetic: ChatMessage = {
      id: -ins.task_id,
      task_id: ins.task_id,
      session_id: ins.session_id,
      role: 'user',
      content: ins.content,
      created_at: ins.created_at,
      metadata: { synthetic_instruction: true },
      status: 'complete'
    }
    const first_idx = merged.findIndex((m) => m.task_id === ins.task_id)
    if (first_idx >= 0) merged.splice(first_idx, 0, synthetic)
    else merged.push(synthetic)
  }
  return merged
}

/**
 * V2-A3：把「对话 API 最新一页」合并进现有消息流（不覆盖清屏、不重排）。
 * 只做原位替换与末尾追加；多端新消息按服务端顺序 / seq 合并。
 */
export function merge_recovered_messages(
  existing: readonly ChatMessage[],
  incoming: readonly ConversationMessage[]
): ChatMessage[] {
  return reconcile_echoed_user_messages(
    merge_server_snapshot(existing, incoming as ChatMessage[])
  )
}

export const useSessionStore = defineStore('session', () => {
  /* ---------------------------------- state --------------------------------- */
  /** 侧栏会话列表（一 Session 一行） */
  const sessions = ref<SessionListItem[]>([])
  /** 侧栏总条数（后端 total，用于「还有更多」判断） */
  const sessions_total = ref(0)
  const sessions_loading = ref(false)
  /** 侧栏是否需要在下次进入时静默刷新（其它会话来了实时消息） */
  const sessions_dirty = ref(false)

  /** 当前打开的会话 */
  const current_session_id = ref<string | null>(null)
  /** 当前会话唯一的有序消息数组（含 user / assistant / 流式回复，顺序以数组为准） */
  const messages = ref<ChatMessage[]>([])
  const messages_loading = ref(false)
  const loading_older = ref(false)
  /** 是否还有更早的消息 */
  const has_more = ref(false)
  /** 上一页最旧消息 ID（下一次 before_id） */
  const next_before_id = ref<number | null>(null)

  /** 当前会话的顶层任务（任务卡片数据源，按 created_at 升序） */
  const tasks = ref<TaskListItem[]>([])
  const tasks_loading = ref(false)

  /**
   * 每轮用户指令兜底（task_id → input_text）。会话消息为空（任务取消/报错未落对话行）时，
   * 由 ensureRoundInstructions 扇出 getTask 填充；切会话清空，同会话刷新只增不清，
   * 保证 merged_messages 在重载期间不闪空、增量 append 时既有轮次节点身份稳定。
   */
  const round_instructions = ref<Map<number, RoundInstruction>>(new Map())

  /* --------------------------------- getters -------------------------------- */
  const current_session = computed<SessionListItem | null>(
    () => sessions.value.find((s) => s.session_id === current_session_id.value) ?? null
  )

  /** task_id → 任务列表项，消息流渲染任务卡片时按 task_id 回查 */
  const task_map = computed<Map<number, TaskListItem>>(
    () => new Map(tasks.value.map((t) => [t.id, t]))
  )

  /** 当前会话最新一条任务（输入条锁定 / 发送禁用判断用） */
  const latest_task = computed<TaskListItem | null>(() => {
    const id = current_session.value?.last_task_id ?? null
    if (id != null) {
      const hit = task_map.value.get(id)
      if (hit) return hit
    }
    return tasks.value.length ? tasks.value[tasks.value.length - 1] : null
  })

  /**
   * 渲染用消息流 = 真实对话行 + 缺用户消息轮次的 input_text 兜底（升序归并）。
   * 中栏只读本计算属性；messages 仓仍是纯真实行（WS append-only），兜底单独存放，
   * 真实 user 行到达时 mergeRoundInstructions 自动丢弃同轮合成气泡，不重复。
   */
  const merged_messages = computed<ChatMessage[]>(() =>
    mergeRoundInstructions(messages.value, Array.from(round_instructions.value.values()))
  )

  /** 把当前有序数组同步写入 localStorage（仅 complete 消息） */
  function persist_current(): void {
    save_persisted_messages(current_session_id.value, messages.value)
  }

  /** 新会话首次发送时绑定当前会话并恢复该会话本地缓存（如刷新前未落库的乐观用户消息） */
  function begin_session(session_id: string): void {
    if (current_session_id.value === session_id) return
    current_session_id.value = session_id
    messages.value = load_persisted_messages(session_id)
    tasks.value = []
    round_instructions.value = new Map()
    has_more.value = false
    next_before_id.value = null
  }

  /* --------------------------------- actions -------------------------------- */

  /** 拉取会话列表；成功后清掉脏标记 */
  async function fetchSessions(query: SessionListQuery = {}): Promise<void> {
    sessions_loading.value = true
    try {
      const result = await sessionApi.listSessions({ page: 1, size: 50, ...query })
      sessions.value = result.records
      sessions_total.value = result.total
      sessions_dirty.value = false
    } finally {
      sessions_loading.value = false
    }
  }

  /** 侧栏静默刷新（WS 收到其它会话消息、或改名/删除后调用） */
  async function refreshSessions(): Promise<void> {
    await fetchSessions()
  }

  /** 用 PATCH 的返回值就地替换一行，避免整表重拉造成闪烁 */
  function upsert_session(item: SessionListItem): void {
    const index = sessions.value.findIndex((s) => s.session_id === item.session_id)
    if (index >= 0) sessions.value[index] = item
    else sessions.value.unshift(item)
  }

  /** 改名 / 置顶 / 归档 */
  async function patchSession(
    session_id: string,
    payload: sessionApi.SessionPatchRequest
  ): Promise<SessionListItem> {
    const updated = await sessionApi.patchSession(session_id, payload)
    upsert_session(updated)
    return updated
  }

  /** 快捷重命名 */
  function renameSession(session_id: string, title: string): Promise<SessionListItem> {
    return patchSession(session_id, { title })
  }

  /** 快捷置顶切换 */
  function togglePin(session_id: string, pinned: boolean): Promise<SessionListItem> {
    return patchSession(session_id, { pinned })
  }

  /** 归档 / 取消归档 */
  function archiveSession(session_id: string, status: SessionStatus): Promise<SessionListItem> {
    return patchSession(session_id, { status })
  }

  /** 软删除会话；失败（会话内有非终态任务）时抛出，由调用方提示 */
  async function removeSession(session_id: string): Promise<void> {
    await sessionApi.deleteSession(session_id)
    sessions.value = sessions.value.filter((s) => s.session_id !== session_id)
    clear_persisted_messages(session_id)
    if (current_session_id.value === session_id) reset_current()
  }

  /**
   * 打开会话：清空上一次的消息与任务，再并发拉首屏。
   *
   * 同一会话重复调用会重新拉取（用于刷新），不保留旧消息，避免状态点与消息错位；
   * 但 round_instructions 只增不清（同会话），保证重载期间 merged_messages 不闪空、
   * 增量 append 时既有轮次节点身份稳定。首屏拉完再扇出补齐缺用户消息轮次的 input_text。
   */
  async function openSession(session_id: string): Promise<void> {
    if (current_session_id.value !== session_id) {
      // 先用本地 complete 消息恢复（刷新后顺序与刷新前一致），再与服务端快照原位合并
      messages.value = load_persisted_messages(session_id)
      tasks.value = []
      round_instructions.value = new Map()
      has_more.value = false
      next_before_id.value = null
    } else if (!messages.value.length) {
      messages.value = load_persisted_messages(session_id)
    }
    current_session_id.value = session_id
    await Promise.allSettled([fetchSessionMessages(session_id), fetchSessionTasks(session_id)])
    await ensureRoundInstructions(session_id)
  }

  /**
   * 会话级快照兜底（无 /sessions/{id}/snapshot 端点时按 task 扇出归并）。
   *
   * 只为「消息流里没有 user 行、且尚未取过指令」的任务拉详情取 input_text；
   * 正常会话（后端已落对话行）零额外请求。取回写入 round_instructions（只增不清），
   * 由 merged_messages 归并。请求期间切会话则丢弃过期响应。
   */
  async function ensureRoundInstructions(session_id: string): Promise<void> {
    const have_user = new Set<number>()
    for (const m of messages.value) {
      if (m.role === 'user' && m.task_id != null) have_user.add(m.task_id)
    }
    const missing = tasks.value.filter(
      (t) => !have_user.has(t.id) && !round_instructions.value.has(t.id)
    )
    if (!missing.length) return
    const details = await Promise.all(
      missing.map((t) => taskApi.getTask(t.id).catch(() => null))
    )
    if (current_session_id.value !== session_id) return
    const next = new Map(round_instructions.value)
    details.forEach((d: TaskDetail | null, i) => {
      if (!d || !d.input_text) return
      const t = missing[i]
      next.set(d.id, {
        task_id: d.id,
        content: d.input_text,
        created_at: d.started_at ?? t.created_at,
        session_id: d.session_id ?? session_id
      })
    })
    round_instructions.value = next
  }

  /** 拉取当前会话首屏消息（覆盖式） */
  async function fetchSessionMessages(
    session_id: string,
    limit = MESSAGES_PAGE_SIZE
  ): Promise<SessionMessagesData> {
    messages_loading.value = true
    try {
      const data = await sessionApi.listSessionMessages(session_id, { limit })
      // 请求期间用户可能已切会话，丢弃过期响应
      if (current_session_id.value !== session_id) return data
      // 保留本地有序数组（含乐观用户消息），服务端快照只做原位 id 映射与末尾补全
      messages.value = reconcile_echoed_user_messages(
        merge_server_snapshot(messages.value, data.items)
      )
      persist_current()
      has_more.value = data.has_more
      next_before_id.value = data.next_before_id
      return data
    } finally {
      messages_loading.value = false
    }
  }

  /**
   * V2-A3：断线恢复时按对话 API 合并当前会话消息。
   *
   * 只读拉取（GET /sessions/{id}/messages），不覆盖清屏；失败向上抛出，由恢复编排
   * 置「同步失败」并保留旧消息。分页状态仅在本地原本没有消息时按首页初始化，
   * 已有向上翻页进度不被重置。
   */
  async function reconcileSessionMessages(session_id: string): Promise<void> {
    const data = await sessionApi.listSessionMessages(session_id, { limit: MESSAGES_PAGE_SIZE })
    // 请求期间用户可能已切会话，丢弃过期响应
    if (current_session_id.value !== session_id) return
    const had_messages = messages.value.length > 0
    messages.value = merge_recovered_messages(messages.value, data.items)
    persist_current()
    if (!had_messages) {
      has_more.value = data.has_more
      next_before_id.value = data.next_before_id
    }
  }

  /** 向上翻页：把更早的一页拼到消息流前面 */
  async function loadOlderMessages(): Promise<void> {
    const session_id = current_session_id.value
    const before_id = next_before_id.value
    if (!session_id || before_id == null || loading_older.value || !has_more.value) return
    loading_older.value = true
    try {
      const data = await sessionApi.listSessionMessages(session_id, {
        before_id,
        limit: MESSAGES_PAGE_SIZE
      })
      if (current_session_id.value !== session_id) return
      messages.value = reconcile_echoed_user_messages(
        dedupe([...data.items.map(normalize_message), ...messages.value])
      )
      has_more.value = data.has_more
      next_before_id.value = data.next_before_id
    } finally {
      loading_older.value = false
    }
  }

  /** 拉取当前会话的顶层任务（任务卡片数据源，后端按创建时间升序返回） */
  async function fetchSessionTasks(session_id: string): Promise<void> {
    tasks_loading.value = true
    try {
      const result = await taskApi.listTasks({
        session_id,
        page: 1,
        size: SESSION_TASKS_PAGE_SIZE
      })
      if (current_session_id.value !== session_id) return
      tasks.value = [...result.records].sort((a, b) =>
        a.created_at < b.created_at ? -1 : a.created_at > b.created_at ? 1 : a.id - b.id
      )
    } finally {
      tasks_loading.value = false
    }
  }

  /** 就地更新一条任务卡片（WS task_progress / 轮询后同步状态点用） */
  function upsert_task(item: TaskListItem): void {
    const index = tasks.value.findIndex((t) => t.id === item.id)
    if (index >= 0) tasks.value[index] = item
    else tasks.value.push(item)
  }

  /**
   * 消费 conversation_message（events.md 5.3）。
   *
   * 只有 `session_id` 等于当前会话才追加到消息流；其它会话仅置脏，
   * 由侧栏在合适时机 `refreshSessions()`（避免每来一条消息就整表重拉）。
   */
  function applyConversation(data: ConversationMessageEventData): void {
    if (data.session_id !== current_session_id.value) {
      sessions_dirty.value = true
      return
    }
    const incoming = to_message(data)
    const list = [...messages.value]
    if (data.role === 'user') {
      // 优先复用尚未映射的乐观消息 / 实时回显：原位替换（tmp-id → server-id），
      // 绝不追加到数组末尾，否则会掉到助手回复下方。
      const optimistic_idx = list.findIndex((item) => {
        if (item.role !== 'user' || item.content !== incoming.content) return false
        if (item.id > 0) return false
        const meta = item.metadata as { steered?: boolean; optimistic?: boolean; stream_temp?: boolean } | undefined
        if (meta?.steered) return false
        if (incoming.task_id != null && item.task_id != null && item.task_id !== incoming.task_id) return false
        return true
      })
      const persisted_idx = list.findIndex(
        (item) =>
          item.role === 'user' &&
          item.id > 0 &&
          item.content === incoming.content &&
          (incoming.task_id == null || item.task_id === incoming.task_id)
      )
      if (optimistic_idx >= 0) {
        const current = list[optimistic_idx]
        list[optimistic_idx] = {
          ...current,
          ...incoming,
          // 服务端确认后的 id 映射替换，保留原数组位置
          id: incoming.id > 0 ? incoming.id : current.id,
          task_id: incoming.task_id ?? current.task_id,
          metadata: { ...(current.metadata ?? {}), ...(incoming.metadata ?? {}) },
          client_id: current.client_id,
          status: 'complete'
        }
      } else if (persisted_idx < 0) {
        list.push(incoming)
      } else if (incoming.id > 0) {
        // 同一条已存在但之前是占位/id=0，原位升级 id
        const current = list[persisted_idx]
        if (current.id <= 0) list[persisted_idx] = { ...current, ...incoming, status: 'complete' }
      }
    } else if (data.role === 'assistant') {
      const temp_idx = list.findIndex(
        (item) => is_temp_stream_message(item) && item.task_id === data.task_id
      )
      if (temp_idx >= 0) {
        // 用落库助手消息原位替换流式临时消息，避免顺序跳动
        const current = list[temp_idx]
        list[temp_idx] = {
          ...current,
          ...incoming,
          id: incoming.id > 0 ? incoming.id : current.id,
          metadata: { ...(current.metadata ?? {}), ...(incoming.metadata ?? {}), stream_temp: false },
          status: 'complete'
        }
        // 同一任务多余的临时气泡清理掉
        for (let i = list.length - 1; i > temp_idx; i -= 1) {
          if (is_temp_stream_message(list[i]) && list[i].task_id === data.task_id) list.splice(i, 1)
        }
      } else if (list.some((item) => incoming.id > 0 && item.id === incoming.id)) {
        // 重复事件：忽略
      } else {
        list.push(incoming)
      }
    } else {
      list.push(incoming)
    }
    messages.value = reconcile_echoed_user_messages(dedupe(list))
    persist_current()
    dispatch_pet_emotion(data)
  }

  /** 消费 assistant_delta：当前会话内实时拼接流式助手消息（其它会话忽略） */
  function applyAssistantDelta(data: AssistantDeltaEventData): void {
    if (data.session_id !== current_session_id.value) return
    messages.value = applyAssistantDeltaToMessages(messages.value, data)
    persist_current()
  }

  /**
   * PET-14 动作 3：闲聊回复 → 浮窗情绪演出。这里就是 `pet.dispatch` 的**第一个真实生产者**。
   *
   * - 只在 `role === 'assistant'` 且 `metadata.mode === 'chitchat'` 时派发（非闲聊**不派发**，
   *   避免和 agent_status / task_progress 的业务状态打架）；
   * - 后端没带 emotion 时用与后端**同一套规则**在本地兜底，来源标 `frontend_fallback`
   *   （这不是后端已下发，报告与 console 记账都按这个口径）；
   * - 播报进行中（TTS `playing`）一律丢弃不排队——动作 5 的优先级 speaking > … > 情绪；
   * - 浏览器态无 `__TAURI__` 时 store 内部 no-op，不抛错、不弹窗。
   */
  function dispatch_pet_emotion(data: ConversationMessageEventData): void {
    if (data.role !== 'assistant') return
    const metadata = data.metadata
    if (!metadata || metadata.mode !== 'chitchat') return

    const raw = typeof metadata.emotion === 'string' ? metadata.emotion.trim() : ''
    let source: 'rule' | 'frontend_fallback' = 'rule'
    let emotion = raw
    if (!emotion) {
      // 后端未下发（老版本 / 分类失败回落）：本地兜底，来源如实标注
      emotion = classify_emotion_local(data.content)
      source = 'frontend_fallback'
      console.info(`[pet] 后端未下发 emotion，前端兜底为 ${emotion}（emotion_source=frontend_fallback）`)
    } else if (!(EMOTION_LABELS as readonly string[]).includes(emotion)) {
      // 非法取值：回落 neutral + 记一条 warn，不抛异常（动作 6）
      console.warn(`[pet] 未知 emotion 取值 ${JSON.stringify(raw)}，回落 neutral`)
      emotion = 'neutral'
    }

    void usePetStore().dispatch_emotion(emotion, {
      text: data.content,
      turn_id: String(data.task_id),
      busy: useTtsStore().playing,
      source
    })
  }

  /**
   * 本地消息/乐观消息插入（追加到数组末尾），并立即写 localStorage。
   * - 用户发送时以 optimistic=true 调用：立即上屏，不等接口返回；
   * - 返回创建的 ChatMessage，便于服务端确认后按 client_id 做 id 映射。
   */
  function append_local_message(
    session_id: string,
    role: string,
    content: string,
    task_id: number | null = null,
    options?: { metadata?: Record<string, unknown>; optimistic?: boolean; id?: number }
  ): ChatMessage | null {
    if (session_id !== current_session_id.value) return null
    const optimistic = options?.optimistic === true
    const created: ChatMessage = {
      id: options?.id ?? (optimistic ? next_temp_id() : 0),
      task_id,
      session_id,
      role,
      content,
      created_at: new Date().toISOString(),
      status: 'complete',
      ...(optimistic ? { client_id: new_client_id() } : {}),
      metadata: {
        ...(options?.metadata ?? {}),
        ...(optimistic ? { optimistic: true } : {})
      }
    }
    messages.value = [...messages.value, created]
    persist_current()
    return created
  }

  /** 服务端确认后只更新本地乐观消息的 task_id，不重建数组、不重排 */
  function bind_local_message_task(
    session_id: string,
    client_or_id: string | number,
    task_id: number
  ): void {
    if (session_id !== current_session_id.value || task_id == null) return
    const index = messages.value.findIndex((item) =>
      typeof client_or_id === 'string'
        ? item.client_id === client_or_id
        : item.id === client_or_id || item.client_id === String(client_or_id)
    )
    if (index < 0) return
    const next = [...messages.value]
    next[index] = { ...next[index], task_id }
    messages.value = next
    persist_current()
  }

  /** 服务端确认后只做 id 映射替换（tmp-id → server-id），保持数组位置 */
  function map_local_message_id(
    session_id: string,
    client_or_id: string | number,
    server_id: number,
    task_id?: number | null
  ): void {
    if (session_id !== current_session_id.value) return
    const index = messages.value.findIndex((item) =>
      typeof client_or_id === 'string'
        ? item.client_id === client_or_id
        : item.id === client_or_id || item.client_id === String(client_or_id)
    )
    if (index < 0) return
    const next = [...messages.value]
    next[index] = {
      ...next[index],
      id: server_id,
      task_id: task_id ?? next[index].task_id,
      status: 'complete'
    }
    messages.value = next
    persist_current()
  }

  function remove_local_message(session_id: string, client_or_id: string | number): void {
    if (session_id !== current_session_id.value) return
    messages.value = messages.value.filter((item) =>
      typeof client_or_id === 'string'
        ? item.client_id !== client_or_id
        : item.id !== client_or_id && item.client_id !== String(client_or_id)
    )
    persist_current()
  }

  /** 重置会话：清空该会话 localStorage 与内存消息，回到初始状态 */
  function reset_session(session_id: string | null = current_session_id.value): void {
    clear_persisted_messages(session_id)
    if (session_id == null || session_id === current_session_id.value) {
      reset_current()
    }
  }

  /** 清空当前会话态（切到新建会话 / 删除后） */
  function reset_current(): void {
    current_session_id.value = null
    messages.value = []
    tasks.value = []
    round_instructions.value = new Map()
    has_more.value = false
    next_before_id.value = null
    messages_loading.value = false
    loading_older.value = false
  }

  // PET-19：任务成功/告警/空闲 → 浮窗（一次性订阅，不改变任何既有导出签名）
  void bindPetTaskState()

  return {
    // state
    sessions,
    sessions_total,
    sessions_loading,
    sessions_dirty,
    current_session_id,
    messages,
    messages_loading,
    loading_older,
    has_more,
    next_before_id,
    tasks,
    tasks_loading,
    // getters
    current_session,
    task_map,
    latest_task,
    merged_messages,
    // actions
    fetchSessions,
    refreshSessions,
    patchSession,
    renameSession,
    togglePin,
    archiveSession,
    removeSession,
    openSession,
    ensureRoundInstructions,
    fetchSessionMessages,
    reconcileSessionMessages,
    loadOlderMessages,
    fetchSessionTasks,
    upsert_task,
    applyConversation,
    applyAssistantDelta,
    append_local_message,
    bind_local_message_task,
    map_local_message_id,
    remove_local_message,
    begin_session,
    reset_session,
    reset_current
  }
})