# SE-2 设计基线 · sessionId 分桶草稿状态模型

- 卡：`doc/电子规划/se/cards/SE-2-DRAFT-MODEL.md`（Wave1 · 纯设计）
- 依据：`SE-派发说明.md` §0 P2 / §3 / §6；`doc/架构决策记录.md` **D56**（Session 一等实体，`thread_id = session_id`）；SE-0 卡动作 6（草稿键形冻结）
- 状态：**设计基线（L2 附件 · 派生设计，非真源）**。跨卡契约只引用 `contracts/**`；本文不重新定义 backend 字段。
- 声明：文中所有时序图、伪码、时延/大小为**设计示意，非实测**；源码现状是只读核对（按符号名），不是真壳/浏览器实测。
- 本卡**零源码改动**；实现由 SE-5（基座接线）/ SE-7F（outbox 全元数据 payload 对齐）消费。

---

## 1. 一句话哲学 + 范围

> **草稿是「会话级、含全元数据、存于组件外 Pinia store」的客户端持久态：切会话『存旧读新』，发送『清草稿留偏好』，背景任务靠 WS + 服务端持久跨切走/刷新恢复。**

### 1.1 边界（谁拥有什么）

| 概念 | 归属 | 本文是否定义 |
|---|---|---|
| **草稿 draft** = 尚未发送的输入（文本/光标/附件/引用/命令/工作区/模型/模式/权限偏好） | 客户端 `composerDraft` store + 持久层 | **是（本文唯一真源）** |
| **outbox** = 运行中已提交、等待 flush/steer 的消息项 | SE-7F `messageQueue` store + IndexedDB | 否；只约定 payload 字段与本文字段同名（§7） |
| **两态 composer** = 展开/收敛的展示状态机 | SE-3 | 否；SE-3 消费本文的 `hasContent/cursor/prefs`，**不得另立草稿真源** |
| 消息 / 任务 / 运行态 | `stores/session.ts` + 后端 conversation_logs/tasks + WS | 否；草稿不写入消息仓、不参与任务状态机 |
| 会话身份 | D56：`sessions.session_id VARCHAR(64)`，主图 `thread_id = session_id` | 只引用，不重定义 |

### 1.2 与现状的关系（源码只读核对）

| 现状（Verbot 真实符号） | 目标（本文） |
|---|---|
| `ComposerBar.vue` 的 `DRAFT_KEY = 'verbot.composer.draft'`：**全局单例、纯文本** | `verbot.composer.draft.{session_id}`：**按 D56 session_id 分桶、含全元数据** |
| `watch(text)` 每次按键同步写 / 空串 `removeItem`（同文件 `草稿持久化` 段） | store 防抖写（300ms）+ 结构变更即时写 + 卸载/切会话 flush |
| `onMounted` 仅 `!text.value` 时恢复纯文本 | `loadDraft(sessionId)` 恢复 text/cursor/attachments/mentions/slash/prefs |
| `submit()` emit 后立即 `text=''`，无「偏好」概念 | 发送被接受后 `clearContentKeepPrefs`：清内容、留偏好 |
| `ui.ts` 的 `composer_prefill`（全局单例，技能页预填） | 保持「预填入口」语义；预填落盘必须走**当前 session 桶**（非第二草稿真源） |
| 无多标签同步、无删除清理、无旧键迁移 | storage event 同步 + 删除清理 + 一次性旧键迁移（§3/§5） |

> 用户规格原文使用 threadId / SSE / worker event-stream；**Verbot 现实是 `session_id`（D56）+ WebSocket**（`ws/client.ts` 单连接、重连全量恢复）+ LangGraph checkpointer。全文按现实映射，差异处显式标注「**规格 vs 现实**」。

---

## 2. 完整 TS 类型（客户端模型，不进 backend contracts）

> 字段名对齐 **SE-0 动作 6** 冻结键形与 **SE-7F** outbox payload；结构引用既有 `frontend/src/api/task.ts` 的 `Attachment` / `CommandMode`，不重造契约字段。

```ts
/* ---------- 基础引用（与既有契约同形） ---------- */

/** 与 api/task.ts#Attachment 同形：type/path/id 是后端契约字段；name 仅前端展示（上传接口回填） */
export interface AttachmentRef {
  type: string                 // 'file' | 'skill' | 'output' | ...
  path?: string | null
  id?: number | null
  name?: string | null
}

/** @ 引用（产出/技能）。结构与 Attachment 兼容，但语义独立于附件 */
export interface MentionRef {
  type: 'output' | 'skill'
  id: number
  path?: string | null
  name?: string | null
}

/** 斜杠命令的「未消费意图」快照；现状命令见 §2.2 */
export interface SlashCmd {
  name: string                 // 现状：plan | goal | file | workspace | clear
  args?: string
}

/** 光标区间（textarea.selectionStart/End，JS UTF-16 code unit 偏移） */
export interface DraftCursor {
  start: number
  end: number
}

/* ---------- 偏好 / 内容拆分（发送清内容、留偏好） ---------- */

export type Mode = 'plan' | 'goal'                     // 对齐 api/task.ts#CommandMode

/**
 * 用户规格的 composer 级权限偏好。**Verbot 现状没有该选择器**：
 * 现有权限是工具级审批（WS tool_permission_request + POST /tasks/{id}/permission），
 * 不是「消息级 permission」。故本字段只做客户端偏好占位，默认 'default'，不直传后端；
 * 'auto' | 'ask' 是设计建议的目标态取值，待 SE-0 G1 复核，未冻结。
 */
export type Perm = 'default' | 'auto' | 'ask'

/** 发送后清空的内容子集 */
export interface DraftContent {
  text: string
  cursor: DraftCursor
  attachments: AttachmentRef[]
  mentions: MentionRef[]
  slashCommand?: SlashCmd
}

/** 发送后保留的偏好子集（也作为新会话桶的默认偏好） */
export interface DraftPrefs {
  workspace: string            // 组件侧仍叫 workspace_path，边界映射见 §7
  model: string                // 现实映射见 §2.2：'agent:{id}'，空串=未选择
  mode: Mode
  permission: Perm
}

/** 单会话草稿：内容 + 偏好 + 冲突时钟（字段名按 SE-0 动作 6 冻结） */
export interface ComposerDraft extends DraftContent, DraftPrefs {
  updatedAt: number            // epoch ms；仅用于多标签 LWW，不发送
}

/** 分桶：key = D56 session_id（另有客户端仅有的 __pending__ 暂存桶，见 §3.3） */
export type DraftBucket = Record<string, ComposerDraft>

/** store state（组件外真源） */
export interface ComposerDraftState {
  buckets: DraftBucket
  activeSessionId: string | null
  prefs: DraftPrefs
}
```

### 2.1 默认值

```ts
export const DEFAULT_PREFS: DraftPrefs = {
  workspace: '',
  model: '',
  mode: 'plan',
  permission: 'default'
}

export const EMPTY_CONTENT: DraftContent = {
  text: '',
  cursor: { start: 0, end: 0 },
  attachments: [],
  mentions: []
  // slashCommand 缺省为 undefined（无待消费命令）
}
```

### 2.2 字段语义与「规格 vs 现实」

| 字段 | 设计语义 | Verbot 现实（源码只读核对） | 处理 |
|---|---|---|---|
| `text` | 未发送正文 | `ComposerBar.vue` `text` defineModel | 直接对应 |
| `cursor` | 选区/光标 | 现状只持久化 text；`textarea_ref` 存在但无恢复逻辑 | 新增；恢复时 `clamp` 到 `text.length` |
| `attachments` | 附件引用 | `Attachment{type,path?,id?,name?}`（`api/task.ts`）；文件经 `POST /api/v1/files/upload` **立即上传**，草稿只存引用（**不是 blob**） | 直接对应；持久化体积小 |
| `mentions` | @ 引用 | 现状 @ 候选（产出/技能）以 `Attachment{type:'output'/'skill'}` 直接塞进 `attachments`（`at_pool` + `add_attachment`） | 设计拆出独立数组；**发送时并入 attachments**（既有 `sendSessionMessage`/`TaskCreateRequest` 只认 attachments），按 `type+id/path` 去重 |
| `slashCommand` | 未消费的命令意图 | 现状 slash 是即时动作：`/plan`/`/goal` 改 `mode`，`/file`/`/workspace` 开选择器，`/clear` 清文本；不进入正文 | 字段保留；默认 undefined。`/plan`/`/goal` 的持久效果由 `mode` 承载，不重复存 |
| `workspace` | 工作区偏好 | `ComposerBar` 的 `workspace_path` defineModel；`Dashboard` 的 `composer_workspace`；会话锁定值来自 `SessionListItem.workspace_path` | 字段名按 SE-0 冻结为 `workspace`，SE-5 边界做 `workspace ↔ workspace_path` 适配 |
| `model` | 模型选择快照 | **输入条没有独立模型选择器**；实际影响回复模型的是执行 Agent（`agent_id` defineModel；`Dashboard` 的 `composer_agent_id`；会话锁定 `SessionListItem.agent_id`；模型名 `model_name` 由 Agent 详情提供） | 现实映射：`model = 'agent:' + agent_id`（空串=未选）。SE-5 边界解码回 `agent_id`。若 SE-0 G1 决定扩显式 `agent_id` 字段，则优先用显式字段替代编码 |
| `mode` | plan/goal | `CommandMode = 'plan' \| 'goal'`（`api/task.ts`）；`composer_mode` | 直接对应 |
| `permission` | 权限偏好 | **composer 级不存在**；仅工具级 `tool_permission_request` 审批 | 客户端占位，默认 `'default'`；发送不带（不伪造 backend 字段） |
| `updatedAt` | LWW 时钟 | 无 | 新增；仅客户端 |

> **规格 vs 现实（明确）**：用户规格称「模型偏好」，Verbot 的等价选择物是 **执行 Agent**；规格称「权限偏好」，Verbot 只有**工具级审批事件**。本文用 `model` 编码与 `permission` 占位承接字段名，**不新增/不改动 backend 契约**。

---

## 3. Pinia store + 持久化（伪码，非实现）

### 3.1 模块位置与所有权

- 设计文件：`frontend/src/stores/composerDraft.ts`（**本文不创建**，SE-5 实现）。
- 纯函数建议抽到 `frontend/src/utils/composerDraftCodec.ts`（SE-5 决定；纯函数零 IO 可 vitest）：`parse_draft / serialize_draft / is_empty_content / clamp_cursor / merge_pending / resolve_remote`。
- **状态在组件外**：组件只 `v-model` 父级模型 + 调用 store actions；**禁止**组件内 `ref` 再当草稿真源；**禁止**继续使用全局单例 `DRAFT_KEY`。
- 每个浏览器标签一个 store 实例（Pinia 正常行为），跨标签一致性由 storage event 同步（§5.2）。
- 测试注入：store 接受 `{ storage, now }` 端口（默认 `window.localStorage` / `Date.now`），便于隐私模式降级与纯函数单测。

### 3.2 store 形状（setup store 伪码）

```ts
// 设计示意，非实现、非实测
export const useComposerDraftStore = defineStore('composerDraft', () => {
  const buckets = ref<DraftBucket>({})
  const activeSessionId = ref<string | null>(null)
  const prefs = ref<DraftPrefs>({ ...DEFAULT_PREFS })
  /** 本标签正在编辑的 session（active-tab priority 用；不持久化） */
  const editing = ref<Set<string>>(new Set())
  const timers = new Map<string, ReturnType<typeof setTimeout>>()

  /* getters */
  const activeDraft = computed(() =>
    activeSessionId.value ? buckets.value[activeSessionId.value] ?? null : null
  )
  const hasContent = (sid: string): boolean => !is_empty_content(buckets.value[sid])
  const loadDraft = (sid: string): ComposerDraft | null => buckets.value[sid] ?? null

  /* actions（核心五个） */
  function saveDraft(sid: string, patch: Partial<ComposerDraft>, opts?: { immediate?: boolean }): void {
    const prev = buckets.value[sid] ?? empty_draft(prefs.value)
    const next = normalize_draft({ ...prev, ...patch, updatedAt: now_ms() })
    buckets.value[sid] = next
    editing.value.add(sid)
    schedule_flush(sid, opts?.immediate === true || is_structural_patch(patch))
  }

  function flushDraft(sid = activeSessionId.value): void {
    if (!sid) return
    cancel_timer(sid)
    write_bucket(sid)            // storage.set(key(sid), serialize_draft(buckets.value[sid]))
    write_prefs_envelope(prefs.value)
  }

  function clearContentKeepPrefs(sid: string): void {
    const prev = buckets.value[sid]
    if (!prev) return
    const next: ComposerDraft = {
      ...prev,
      ...EMPTY_CONTENT,
      attachments: [],
      mentions: [],
      slashCommand: undefined,
      updatedAt: now_ms()
      // workspace/model/mode/permission 原样保留
    }
    buckets.value[sid] = next
    prefs.value = pick_prefs(next)      // 最近一次发送偏好 = 新会话默认
    editing.value.delete(sid)
    flushDraft(sid)                     // 清内容必须立即落盘，不能等防抖
  }

  function deleteBucket(sid: string): void {
    cancel_timer(sid)
    delete buckets.value[sid]
    editing.value.delete(sid)
    try { storage.remove(key(sid)) } catch { warn_once('storage_unavailable') }
    if (activeSessionId.value === sid) activeSessionId.value = null
  }

  function setActiveSession(next: string | null): void {
    if (activeSessionId.value === next) return
    if (activeSessionId.value) flushDraft(activeSessionId.value)
    adopt_pending(next)                 // 见 §3.3 迁移规则
    activeSessionId.value = next
  }

  return { buckets, activeSessionId, prefs, activeDraft, hasContent, loadDraft,
           saveDraft, flushDraft, clearContentKeepPrefs, deleteBucket, setActiveSession }
})
```

> `loadDraft` 同时在 `hydrate()` 时把持久层读进 `buckets`；组件可同步取。若采用懒加载，`loadDraft` 需先 `read_bucket(sid)` 再返回（纯 IO 在 store，不在组件）。

### 3.3 键形、迁移、生命周期

| 键 / 常量 | 值 | 说明 |
|---|---|---|
| `verbot.composer.draft.{session_id}` | `JSON<ComposerDraft>` | **SE-0 动作 6 冻结键形**；`session_id` 按 D56，不是虚构 threadId |
| `verbot.composer.prefs` | `JSON<{ prefs: DraftPrefs; updatedAt: number }>` | **设计提议**（SE-0 只冻结草稿键）；跨会话最近偏好 + 新桶默认 |
| `verbot.composer.draft` | 旧全局键：`string`（纯文本） | **只读一次迁移来源**，迁移后删除；不再写 |
| `__pending__` | 暂存桶 id（客户端专用） | 新建聊天尚未分配 `session_id` 时承接草稿；**永不发送到后端 / 永不当会话 id** |

**为什么需要 `__pending__`**：现状 `Dashboard.vue` 的 `new_session_id()` 在**提交时**才生成 session_id（`crypto.randomUUID()`，注释明确「后端允许客户端先建会话」）。若用户在新聊天输入后不发送就切走/刷新，没有真实 session_id 可分桶。推荐 SE-5 在进入新聊天时就生成 client session_id（复用 `new_session_id()`）并 `setActiveSession(sid)`，则键始终是 session_id；`__pending__` 只作降级与旧键迁移的暂存桶（G1 请 SE-0 确认该保留 id 不与真实 UUID 冲突；UUID 不会以 `__` 开头）。

**旧全局键迁移（一次性，`hydrate()` 内执行）**：

```
legacy = storage.get('verbot.composer.draft')      // 现状是纯字符串
if legacy == null → 结束
target = activeSessionId ?? '__pending__'
bucket = buckets[target]
if bucket 无内容（text 空且无附件/引用/命令）:
    bucket = { ...EMPTY_CONTENT, text: legacy, cursor: {start: legacy.length, end: legacy.length},
               ...prefs, updatedAt: now() }
    storage.set(key(target), serialize(bucket))
    storage.remove('verbot.composer.draft')
else if bucket.text == legacy:
    storage.remove('verbot.composer.draft')
else:
    // 冲突：不覆盖已有草稿；旧文本移入 __pending__（若 pending 也非空则保留旧键不删并 console.warn）
    若 pending 为空 → 写入 pending 并删旧键；否则保留旧键，等待人工处理
```

**`setActiveSession` 的 pending 绑定**：若 `next` 非空、`__pending__` 有内容且 `next` 桶为空 → 整体搬入 `next` 桶并删 pending 键；若 `next` 桶非空 → 保留 pending（不静默覆盖），由调用方提示。

### 3.4 localStorage vs IndexedDB（裁决）

| 维度 | localStorage | IndexedDB |
|---|---|---|
| 数据形态 | 小 JSON 字符串（本文全部字段） | 大对象/blob |
| 读写 | 同步、简单、storage event 跨标签 | 异步、事务、无 storage event |
| Verbot 现实 | **附件已由 `POST /files/upload` 落盘，草稿只存 `Attachment{type,path,id,name}` 引用**（`ComposerBar` 头注释）；正文/偏好均为小文本 | 需要承载 blob 时才有优势 |
| 降级 | 隐私模式 `setItem` 抛 SecurityError（现状 `ComposerBar` 已 catch） | 隐私模式/配额失败更复杂 |

**裁决**：**v1 统一用 localStorage**（键见 §3.3），理由：当前附件是服务端引用不是 blob，单桶 JSON 远小于 localStorage 5MB 级配额；且 storage event 原生满足多标签同步。**IndexedDB 作为未来迁移路径**：若将来支持内联图片/base64/超大正文，仅把 `attachments` 的 blob 部分迁 IndexedDB（新增 `verbot.composer.blob.{session_id}`），草稿元数据键不变；届时多标签同步改用 `BroadcastChannel`。**不做双写**。

**降级**：storage 不可用（隐私模式/配额满）时 store 内存态照常工作，仅失去持久与跨标签；每个 store 生命周期只 `console.warn` 一次，不阻断输入（沿用现状 catch 语义）。

---

## 4. 切换时序「存旧读新」（6 步）

> 设计示意，非实测。调用方 = SE-5 在工作台接线；`session.ts` 只提供 `openSession`（本文不改）。

```
用户切会话（侧栏点选 / 路由 /chat/A→/chat/B / 新建聊天）
  ① flushDraft(old_sid)                    ← 存旧（取消防抖，同步落盘，updatedAt=now）
  ② setActiveSession(new_sid)              ← store 切 active；必要时 pending→new 桶
  ③ loadDraft(new_sid) → apply 到 composer ← 读新（text/cursor/attachments/mentions/prefs）
  ④ session.openSession(new_sid)           ← 并行拉消息/任务（清 messages/tasks 再 Promise.allSettled）
  ⑤ nextTick → textarea.setSelectionRange(clamp(cursor)) + SE-3 依 hasContent 定两态
  ⑥ 注册/沿用 storage 监听；WS 只更新 session store；此后输入走 saveDraft（防抖）
```

逐步约定：

1. **存旧**：`flushDraft(old_sid)` 必须在 `activeSessionId` 改变**之前**完成；若当前正在防抖窗口内，取消定时器并同步写，保证 `updatedAt` 是切走时刻。
2. **切 active**：`setActiveSession` 不碰 `session.ts` 的 `current_session_id`（两个 store 各自单一职责）；若 old/new 相同（同会话刷新）不重复存旧。
3. **读新**：`loadDraft(new_sid)` 无桶时返回 `null` → composer 使用 `prefs` 默认值（**不沿用旧会话正文**）；有桶时全元数据恢复，附件/引用按引用恢复（不重新上传）。
4. **与 `session.ts openSession` 协同**：现有实现（`session.ts::openSession`）在 **会话 id 变化**时清空 `messages/tasks/has_more/next_before_id`，再 `Promise.allSettled([fetchSessionMessages, fetchSessionTasks])`；**它不知道也不清理草稿桶**。草稿切换（①-③）与消息拉取（④）并行、互不等待；`openSession` 失败/404 **不删草稿**（草稿只随会话删除或用户清空而消失）。
5. **光标/两态**：`cursor` 可能因 text 变更越界 → `clamp_cursor`；SE-3 只看 `hasContent(sid)` 与 `cursor`，不直接读 localStorage。
6. **事件分流**：`storage` 事件只同步草稿桶；WS `conversation_message/task_progress` 只更新 `stores/session.ts`/`stores/task.ts`；两条通道互不写对方。

**刷新恢复**：`Dashboard.onMounted` 读路由 `route.params.session_id` → `hydrate(active=sid)` → ①③⑤（无需存旧）。若路由是 `/dashboard`（新聊天）：推荐 SE-5 预生成 `session_id` 并 `setActiveSession(sid)`；否则落 `__pending__` 桶，首次提交生成 sid 时按 §3.3 绑定。

**窗口切换**：Tauri 主窗承载 composer；`/pet` 浮窗（`PetWindow.vue`）不承载主输入草稿（边界）。浏览器多标签：同一 `session_id` 通过 storage event 同步（§5.2）。**规格 vs 现实**：用户规格的「worker 后台」在 Verbot 不存在——背景任务由后端 LangGraph + checkpointer 执行，前端重连/切回靠 `openSession` 重拉 + WS 增量（`ws/client.ts` 单连接、重连全量恢复）；草稿桶是纯客户端，不参与运行态。

---

## 5. 防抖 / 多标签 / 删除 / 发送 / 背景任务

### 5.1 防抖（写放大与丢字权衡）

| 变更类型 | 写入策略 | 原因 |
|---|---|---|
| `text` / `cursor`（高频） | **300ms trailing 防抖**，每 session 一个 timer | 现状 `watch(text)` 每键同步写；300ms 把 IO 降到 ≤~4 次/秒，同时把刷新丢字窗口压到 ≤300ms。**设计建议值，非实测**；SE-5 可按真机输入压测再调（建议范围 200–500ms） |
| `attachments` / `mentions` / `slashCommand` / `mode` / `workspace` / `model` / `permission`（结构性） | **立即写**（合并同帧多次变更） | 低频、单条丢不起（附件/意图） |
| 发送清内容 / 删除桶 / 切会话 / 页面 `hidden`/`beforeunload` | **同步 flush**，取消防抖 | 关键边界不能丢 |

`saveDraft(sid, patch, {immediate})` 是唯一写入口；组件不直接调 `localStorage`。防抖 timer 在 `flushDraft/deleteBucket/clearContentKeepPrefs` 内清理，避免孤儿定时器（对齐 PET 侧的内存泄漏纪律）。

### 5.2 多标签同步（通道裁决 + 冲突策略）

**通道**：`storage` event（localStorage 原生，`e.key` 带 session_id）。**不用 BroadcastChannel**：v1 持久层就是 localStorage，storage event 已覆盖跨标签；BroadcastChannel 留到 IndexedDB 迁移时再加，避免双通道不一致。

**同步伪码**：

```ts
function on_storage(e: StorageEvent): void {
  if (e.key === 'verbot.composer.prefs') { apply_prefs_lww(e.newValue); return }
  if (!e.key?.startsWith(DRAFT_PREFIX)) return
  const sid = e.key.slice(DRAFT_PREFIX.length)
  if (e.newValue == null) {            // 删除是权威操作（含会话删除）
    delete buckets[sid]; if (activeSessionId === sid) activeSessionId = null
    return
  }
  const remote = parse_draft(e.newValue)
  if (!remote) return
  const local = buckets[sid]
  // active-tab priority：本标签正在编辑该 session 且本地不旧 → 不被远端覆盖
  if (editing.has(sid) && local && local.updatedAt >= remote.updatedAt) return
  // 其余 LWW：远端 updatedAt 不旧则采纳（相等时以远端写入事件为准）
  if (!local || remote.updatedAt >= local.updatedAt) buckets[sid] = remote
}
```

- **冲突策略**：`updatedAt` LWW + **编辑中的标签优先**；同一毫秒相等时，未编辑方采纳远端（事件代表一次真实写入）。
- **接收方若正在看该会话**：把新桶回灌到 composer（text/cursor/attachments/prefs），避免「后台标签改了，前台看不到」。
- **时延上限**：A4 只断言「storage 事件派发后一次同步处理内更新」，不承诺真机毫秒（storage event 由浏览器调度，**未实测**）。

### 5.3 删除清理

- 会话删除成功（`session.ts::removeSession`：先 `sessionApi.deleteSession`，成功后过滤 `sessions`；若删的是当前会话再 `reset_current`）→ SE-5 在同一处调用 `composerDraft.deleteBucket(sid)`：删内存桶 + `removeItem(key)`；其他标签靠 storage event `newValue=null` 同步删除。
- 若删的是 active：`activeSessionId=null`，工作台回空态（与 `reset_current` 一致）；**不恢复已删会话的草稿**。
- 删除 API 失败（会话内有非终态任务，`removeSession` 抛错）→ **不删**草稿。
- **孤儿桶**：不做自动 sweep。`fetchSessions()` 只拉第一页（size 50），按「当前已知列表」清理会误删第 51+ 个会话草稿；仅显式删除触发清理，另可在设置页提供人工「清理无主草稿」（未来卡）。

### 5.4 发送语义：清草稿、留偏好

**目标语义（用户规格）**：消息被接受后，清 `DraftContent`（text/cursor/attachments/mentions/slashCommand），保留 `DraftPrefs`（workspace/model/mode/permission），`updatedAt` 更新并立即写。

| 阶段 | 现状（`ComposerBar.vue::submit`） | 本设计 |
|---|---|---|
| emit 时 | `emit('submit', value)` 后立刻 `text=''`，watch 随即 `removeItem` | `emit` 不改 store；父级/SE-7F 在**发送或入队被接受**后调 `clearContentKeepPrefs(sid)` |
| 失败 | text 已丢（仅 `Dashboard` 提示错误） | 内容保留，草稿不丢；outbox 失败按 SE-7F「run fail 保留 queued」 |
| 偏好 | 无概念 | 保留并回写 `prefs`（新会话默认） |
| 多标签 | 无 | 清内容也会触发 storage 同步（其他标签看到内容清空、偏好仍在） |

> 这是对现状的**行为改进**：发送失败不再丢字。SE-5 接线时若产品坚持「发送即清」可改为 emit 时清，但须明示失败回填责任；本文推荐「接受后清」。

### 5.5 背景任务跨切走（WS + 服务端持久）

- 任务执行在**后端**（LangGraph；主图 `thread_id=session_id`，worker `{session_id}:{task_id}`，D56），不依赖前端标签页存活。切走/刷新后回来：`openSession` 重拉消息/任务 + WS 增量（`ws/client.ts` 单连接，`reconnecting` 状态、重连后由上层全量恢复）。
- 草稿桶与任务运行态**正交**：切走存桶、切回读桶；任务 running 不锁草稿（发送锁是 SE-7F 的 outbox 议题），草稿 store 不感知 `task.status`。
- **规格 vs 现实**：用户规格的 SSE / worker event-stream / round-as-route 在 Verbot 不存在；本设计不虚构 worker，不引入第二条事件流。

---

## 6. 可测验收 A1–A10（未来实现卡的断言点）

> 测试方式：store 单测（fake storage 端口 + fake timers + 手动派发 `on_storage`），不 import `.vue`（PET-18 vitest 禁令）；集成项用 spy（`openSession`/WS 重连）标注「需浏览器/真壳」。以下「期望」是**设计示意，非实测**。

| # | 场景 | 断言点 |
|---|---|---|
| **A1** | 切会话存旧读新：A 输入 text+光标+2 附件+1 引用+model，切 B 再切回 A | ① 切 B 前 storage 已写入 A 桶（写调用≥1，`updatedAt`=切换时刻）；② B `loadDraft` 为 null 且 composer 用默认 prefs（不回填 A 正文）；③ 回 A 后 `loadDraft(A)` 深相等（text/cursor/attachments/mentions/prefs），cursor 未越界；④ 全程 A/B 键互不写入 |
| **A2** | 刷新恢复（含光标） | ① `saveDraft`+`flush` 后新建 store 实例、同 fake storage `hydrate` → `loadDraft(sid)` 深相等；② `clamp_cursor` 后 `selectionStart/End` 与恢复值一致；③ 无桶时为 null 且不抛错 |
| **A3** | 发送清草稿留偏好 | ① `clearContentKeepPrefs(sid)` 后 `text=''`、`cursor={0,0}`、attachments/mentions/slash 空；② workspace/model/mode/permission 与调用前逐字段相等；③ storage 桶内容同步清空且 `updatedAt` 增加；④ `prefs` 被更新为该桶偏好 |
| **A4** | 多标签同步 | ① 标签 2 派发 label 1 的 storage 事件 → 一次处理内桶值更新（无 timer）；② 标签 2 正在编辑同 session 且本地 `updatedAt` 更新 → 不采纳远端、本地保留；③ 远端 `updatedAt` 更新且本地未编辑 → 采纳；④ 删除事件 `newValue=null` → 两标签桶均消失 |
| **A5** | 删除清理 | ① `deleteBucket` 后内存无桶、storage 键不存在；② 其他标签经 storage 删除事件同步清理；③ 删的是 active → `activeSessionId=null`；④ 删除 API 失败路径（模拟 rejects）不触发 `deleteBucket`；⑤ 不自动 sweep 未在已知列表的桶（构造 known 列表缺 sid，断言桶仍在） |
| **A6** | 禁全局单例 | ① 同一时刻 A 桶 text='A'、B 桶 text='B'，两键并存；② 分别 load 得到各自值，无串桶；③ mock `getItem('verbot.composer.draft')` 断言除迁移外零读取（迁移后再无访问） |
| **A7** | 隐私模式降级 | ① storage `setItem/removeItem` 抛 SecurityError → `saveDraft` 不抛、内存可读；② 只 warn 一次（spy 计数=1）；③ 输入/清空/切换照常；④ 无持久层时多标签同步自然失效（无异常） |
| **A8** | 背景任务跨切走 | ① running 中切走：`saveDraft` 调用、桶内容不因 `openSession` 清空而变；② 切回：spy `openSession(sid)` 被调用且重拉 messages/tasks；③ WS 重连路径（`ws/client.ts` reconnect）只触发会话重拉，不调用 `deleteBucket`；④ 回 A 后草稿全元数据恢复 |
| **A9** | 旧键迁移 | ① seed `verbot.composer.draft='旧文本'`、无桶、active=A → `hydrate` 后 A 桶 text='旧文本'、cursor 在末尾、旧键被删；② 无 active → 落 `__pending__`，`setActiveSession(A)` 后搬入 A 并删 pending；③ 目标桶已有非空草稿 → 不覆盖（pending/保留旧键二选一按 §3.3），旧内容可寻回；④ 迁移只执行一次（第二次 hydrate 无副作用） |
| **A10** | 防抖 | ① fake timers：300ms 内 10 次 `saveDraft`（text）→ `storage.set` 调用 **1** 次；② 推进 300ms → 写最新值；③ 结构性变更（attachments）→ 立即写（不推进 timer 即+1）；④ `flushDraft`/`clearContentKeepPrefs`/`deleteBucket` 取消防抖且各只写一次；⑤ 切会话前必 flush 旧桶 |

---

## 7. 与 SE-3 / SE-5 / SE-7F 的接口对照

### 7.1 字段对照表

| 语义 / 字段 | **SE-2（本文 · 真源）** | SE-3 两态 | SE-5 基座 | SE-7F outbox |
|---|---|---|---|---|
| 分桶键 `session_id` | `verbot.composer.draft.{session_id}`，D56；`__pending__` 仅暂存 | 只用于 `hasContent(sid)` 查询 | 提供 `session.ts current_session_id` / 路由 sid；切换时调 ①-③ | 队列项按会话归属；payload 不含 session_id |
| `text` | `ComposerDraft.text` | 有内容→expanded；不另存 | 绑定 `composer_text` | payload `text`（必填） |
| `cursor` | `DraftCursor{start,end}` | 恢复光标；不消费值域 | 恢复/上报 `textarea.selectionStart/End` | **不在 payload**（发送不需要） |
| `attachments` | `AttachmentRef[]`（服务端引用） | 有附件→永不收敛 | 绑定 `composer_attachments`；发送合并 mentions | payload `attachments`；recall 全量恢复 |
| `mentions` | `MentionRef[]`（@产出/技能） | 有引用→expanded | 绑定 @ 菜单；发送时并入 attachments（去重） | payload `mentions`；recall 全量恢复 |
| `slashCommand` | `SlashCmd?`（未消费意图） | 可视为内容存在 | slash 菜单写入/消费 `/plan`→mode | payload `slashCommand?`；recall 恢复 |
| `workspace` | `DraftPrefs.workspace` | 不消费 | `workspace ↔ workspace_path` 适配；locked 时以会话值覆盖 | payload `workspace` |
| `model` | `DraftPrefs.model` = `agent:{id}` | 不消费 | `agent_id ↔ model` 编解码；locked 时以会话 agent 覆盖 | payload `model`（字符串原样） |
| `mode` | `'plan'\|'goal'`（= CommandMode） | 不消费 | 绑定 `composer_mode` | payload `mode` |
| `permission` | `'default'\|'auto'\|'ask'`（占位） | 不消费 | 无 UI 时恒 `'default'` | payload `permission`（后端可忽略；不伪造契约） |
| `updatedAt` | LWW 时钟 | 不消费 | 不参与 UI | **不在 payload** |
| 清空语义 | `clearContentKeepPrefs(sid)` | 发送后无内容→可收敛 | 发送被接受后调用 | 入队/发送被接受后调用；recall 用 `loadDraft` + append 合并 |
| 非空合并 | — | — | — | 非空草稿 append `\n\n`，**禁覆盖**（SE-7F 动作 1） |

### 7.2 边界铁律

1. **单一真源**：草稿只存在 `composerDraft` store（+持久层）；SE-3 不得新建草稿 ref/键，SE-7F 的队列项是**已提交快照**，不是草稿替代。
2. **SE-0 冻结优先**：键形/字段名以 SE-0 动作 6 为准；本文的 `__pending__`、`verbot.composer.prefs`、`model` 编码、`permission` 取值是**客户端设计提议**，G1 可复核；不要求改 contracts。
3. **发送形状**：现有发送契约（`sendSessionMessage` / `TaskCreateRequest`）只认 `attachments`，不认 `mentions`；SE-5 在调用前把 `mentions` 并入 `attachments`（按 `type+id/path` 去重），**不改后端契约**。
4. **SE-7F payload**：字段名与 `ComposerDraft` 对齐，去掉 `cursor/updatedAt`；recall 的全元数据恢复 = `ComposerDraft` 的 `DraftContent` + `DraftPrefs`，与本文 `loadDraft` 同语义。

---

## 8. 非实测声明与待 G1 确认项

**设计示意，非实测**：§4 时序图、§5.1 的 300ms、§5.2 的事件调度时延、§6 的期望值、§3 的所有伪码与键名（除 SE-0 已冻结的 `verbot.composer.draft.{session_id}` 与字段名）。本文没有起服务、没有跑真壳、没有浏览器自动化截图；源码现状为只读符号核对。

**交 SE-0 G1 确认（客户端设计提议，不阻塞本卡）**：

1. `__pending__` 暂存桶 id（仅客户端；建议 SE-5 预生成 session_id 以尽量不依赖它）。
2. `verbot.composer.prefs` 键与 `{prefs, updatedAt}` 信封（SE-0 只冻结草稿键）。
3. `model = 'agent:{id}'` 编码 vs 在 SE-0 扩显式 `agent_id` 字段（后者需改 payload 字段，走 additive 流程）。
4. `permission` 的取值集合（现状无 composer 级权限；默认 `'default'` 不直传）。
5. `mentions` 与 `attachments` 的发送合并规则（本文按既有契约并入，不改 backend）。

**停手核对**：未发现「Verbot 现实与规格冲突无法两全」——`model/permission` 用编码/占位承接，附件为服务端引用（localStorage 足够），无 backend 契约改动需求；未触发停手条件。