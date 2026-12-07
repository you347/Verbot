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
import type { ConversationMessageEventData } from '@/ws/client'
import { EMOTION_LABELS, classify_emotion_local, usePetStore } from '@/stores/pet'
import { useTtsStore } from '@/stores/tts'
import { bindPetTaskState } from '@/composables/usePetTaskState'

/** 单页历史消息条数（与服务端默认一致：1~200） */
const MESSAGES_PAGE_SIZE = 50

/** 会话内任务卡片一次拉取上限（轮次过大时只渲染最近这些，状态点仍以列表项为准） */
const SESSION_TASKS_PAGE_SIZE = 100

/** 待写入消息流的一条（实时事件没有落库 ID，用 0 占位） */
function to_message(
  data: ConversationMessageEventData,
  created_at = new Date().toISOString()
): ConversationMessage {
  return {
    id: 0,
    task_id: data.task_id,
    session_id: data.session_id,
    role: data.role,
    content: data.content,
    created_at,
    metadata: data.metadata
  }
}

/** 按 id 去重（id 为 0 的实时消息不参与去重，允许连续同文） */
function dedupe(list: ConversationMessage[]): ConversationMessage[] {
  const seen = new Set<number>()
  const out: ConversationMessage[] = []
  for (const item of list) {
    if (item.id > 0) {
      if (seen.has(item.id)) continue
      seen.add(item.id)
    }
    out.push(item)
  }
  return out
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
  list: readonly ConversationMessage[]
): ConversationMessage[] {
  const persisted = new Set<string>()
  for (const item of list) {
    if (item.id > 0 && item.role === 'user' && item.task_id != null) {
      persisted.add(`${item.task_id}\u0000${item.content}`)
    }
  }
  const seen_echo = new Set<string>()
  return list.filter((item) => {
    if (item.role !== 'user' || item.task_id == null) return true
    if ((item.metadata as { steered?: boolean } | undefined)?.steered) return true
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
 * 消息时间升序比较器：created_at 升序 → 同刻按 task_id（轮次）→ 再按 id。
 * 合成指令 id 为负（-task_id），同轮里排在真实助手回复（id>0）之前。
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
 * 纯函数（零 IO）：把「缺用户消息的轮次」用 input_text 合成一条 user 气泡，与真实消息归并升序。
 *
 * - 真实消息里已有该 task 的 user 行 → 不合成（避免与后端落库指令重复）；
 * - 合成消息 id = -task_id（负数，不参与 id>0 去重；buildTurnIndex 给 tmp: 锚点）；
 * - 不改动入参；无可用指令时返回真实消息的升序副本。
 */
export function mergeRoundInstructions(
  messages: readonly ConversationMessage[],
  instructions: readonly RoundInstruction[]
): ConversationMessage[] {
  const have_user = new Set<number>()
  for (const m of messages) {
    if (m.role === 'user' && m.task_id != null) have_user.add(m.task_id)
  }
  const merged: ConversationMessage[] = [...messages]
  for (const ins of instructions) {
    if (!ins.content || have_user.has(ins.task_id)) continue
    have_user.add(ins.task_id)
    merged.push({
      id: -ins.task_id,
      task_id: ins.task_id,
      session_id: ins.session_id,
      role: 'user',
      content: ins.content,
      created_at: ins.created_at,
      metadata: { synthetic_instruction: true }
    })
  }
  merged.sort(compareMessageTime)
  return merged
}

/**
 * V2-A3：断线恢复时把「对话 API 最新一页」合并进现有消息流（不覆盖清屏）。
 *
 * 与 `fetchSessionMessages`（打开会话时覆盖式首屏）不同，恢复合并的约束是：
 *   - **不丢**：断线期间由对话 API 落库的消息补进来；恢复请求在途时新到的实时行保留；
 *   - **不重**：持久化行按 id 去重（同 id 以服务端为准）；user 实时回显交给
 *     `reconcile_echoed_user_messages`；assistant 实时行若与落库行同 task 同文，
 *     视为同一条（否则恢复后会双份）；
 *   - 升序输出（compareMessageTime），不改动入参数组。
 */
export function merge_recovered_messages(
  existing: readonly ConversationMessage[],
  incoming: readonly ConversationMessage[]
): ConversationMessage[] {
  const server_by_id = new Map<number, ConversationMessage>()
  for (const item of incoming) {
    if (item.id > 0) server_by_id.set(item.id, item)
  }
  const server_keys = new Set<string>()
  for (const item of server_by_id.values()) {
    if (item.task_id != null) {
      server_keys.add(`${item.role}\u0000${item.task_id}\u0000${item.content}`)
    }
  }

  const merged: ConversationMessage[] = []
  const used_server_ids = new Set<number>()
  for (const item of existing) {
    if (item.id > 0) {
      merged.push(server_by_id.get(item.id) ?? item)
      used_server_ids.add(item.id)
      continue
    }
    if (item.role === 'assistant' && item.task_id != null) {
      const key = `${item.role}\u0000${item.task_id}\u0000${item.content}`
      if (server_keys.has(key)) continue
    }
    merged.push(item)
  }
  for (const item of incoming) {
    if (item.id > 0 && !used_server_ids.has(item.id)) {
      merged.push(item)
      used_server_ids.add(item.id)
    }
  }
  return reconcile_echoed_user_messages(dedupe(merged)).sort(compareMessageTime)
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
  /** 当前会话的跨 task 消息流（按时间升序） */
  const messages = ref<ConversationMessage[]>([])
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
  const merged_messages = computed<ConversationMessage[]>(() =>
    mergeRoundInstructions(messages.value, Array.from(round_instructions.value.values()))
  )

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
      messages.value = []
      tasks.value = []
      round_instructions.value = new Map()
      has_more.value = false
      next_before_id.value = null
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
      messages.value = reconcile_echoed_user_messages(dedupe(data.items))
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
    messages.value = merge_recovered_messages(messages.value, dedupe(data.items))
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
        dedupe([...data.items, ...messages.value])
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
    messages.value = reconcile_echoed_user_messages([
      ...messages.value,
      to_message(data)
    ])
    dispatch_pet_emotion(data)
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

  /** 普通聊天消息落库后（发消息成功后）先占位，避免等待 WS 期间输入框无回显 */
  function append_local_message(
    session_id: string,
    role: string,
    content: string,
    task_id: number | null = null
  ): void {
    if (session_id !== current_session_id.value) return
    messages.value.push({
      id: 0,
      task_id,
      session_id,
      role,
      content,
      created_at: new Date().toISOString()
    })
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
    append_local_message,
    reset_current
  }
})