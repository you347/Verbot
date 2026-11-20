# SE-2 执行报告 · sessionId 分桶草稿状态模型（Wave1 · 纯设计）

- 卡：`doc/电子规划/se/cards/SE-2-DRAFT-MODEL.md`
- 交付物：`doc/电子规划/se/design/SE-2-草稿状态模型.md`（新建，唯一设计交付）+ 本报告（新建）
- 状态：**纯设计完成；零源码改动（本卡自身）；未 commit**。真壳/浏览器未起（按纪律）。
- 声明：设计文档中的时序、时延、伪码、期望值均为「设计示意，非实测」；源码现状为只读符号核对。

---

## 0. 前置阅读与取证（按卡要求的顺序）

| # | 文档 / 符号 | 读到的关键事实 |
|---|---|---|
| 1 | `doc/电子规划/se/SE-派发说明.md` §0 / §3 / §6 | P2 现状=全局单例纯文本；P9 改造进 Vue3+TS+Pinia；§3 密钥/服务/git/禁 mock/不 import .vue；§6 停手条件 |
| 2 | `doc/电子规划/se/cards/SE-2-DRAFT-MODEL.md` | 七章结构、白名单、A1-A10、禁虚构 SSE/worker；草稿键=session_id |
| 3 | `doc/架构决策记录.md` **D56**（:579-589） | `sessions.session_id VARCHAR(64)` PK；一个 Session 绑定 user/agent/workspace 不可变；主图 `thread_id = session_id`；worker `{session_id}:{task_id}`；用户消息 Java 落 conversation_logs；`GET /sessions/{id}/messages` 游标跨 task |
| 4 | `frontend/src/components/workbench/ComposerBar.vue` `DRAFT_KEY` / `watch(text)` / `onMounted` / `submit` / `defineModel` | `DRAFT_KEY='verbot.composer.draft'`（:635）；watch 每键写/空串删（:637-645）；onMounted 仅 `!text` 恢复（:647-657）；submit emit 后 `text=''`（:467-474）；defineModel agent_id/workspace_path/mode/text/attachments（:88-94） |
| 5 | `frontend/src/stores/session.ts` `openSession` / `messages` / `removeSession` / `reset_current` | openSession：会话变化时清 `messages/tasks/has_more/next_before_id` 再 `Promise.allSettled([fetchSessionMessages, fetchSessionTasks])`（:174-183）；messages 单一持有（:78）；removeSession 先 API 成功再过滤/可能 reset（:163-167） |
| 6 | `frontend/src/stores/ui.ts` `composer_prefill` | 全局预填 ref（:40，:183），由技能页写入、工作台消费后清空 |
| 7 | `frontend/src/ws/client.ts` | `WsEventType` 联合（:26-34）；`ConversationMessageEventData` session_id/role/metadata（:101-109）；单连接 + reconnectTimer/heartbeat（class WsClient :163 起）——**WS 非 SSE** |
| 8 | 辅助只读 | `frontend/src/api/task.ts` Attachment(:21-30)/CommandMode(:18)/TaskCreateRequest(:33-47)；`frontend/src/api/session.ts` SessionListItem(:24-43)；`Dashboard.vue` `chat_session_id`(:78)/composer 绑定(:81-87)/`open_session_route`(:780-809)/`start_new_task`(:812-827)/`handle_submit`(:874-948)/`new_session_id`(:858-863)/prefill 消费(:664-667,:819-820)；`ComposerBar.vue` 附件上传头注释(:12-13)/@ 池(:258-361)/slash 菜单(:264-306) |

关键现状结论（支撑设计）：

1. **草稿全局单例纯文本**，无 cursor/附件/偏好/多标签同步；发送即清 text（失败也丢）。
2. **附件不是 blob**：文件经 `POST /api/v1/files/upload` 立即上传，`Attachment{type,path,id,name}` 只是服务端引用 → localStorage 足够承载草稿。
3. **@ 引用现状并入 attachments**（`at_pool` + `add_attachment`，type=output/skill），没有独立 mentions；发送契约只认 attachments。
4. **输入条的「模型」实际是执行 Agent**（`agent_id`）；没有 composer 级 permission 选择，权限只有工具级 `tool_permission_request`。
5. **slash 命令是即时动作**（plan/goal 改 mode；file/workspace 开选择器；clear 清文本），不进入正文。
6. **新聊天 session_id 在提交时才生成**（`Dashboard.new_session_id()` 注释：后端允许客户端先建会话），因此新聊天未提交的草稿需要暂存桶或提前生成 sid。
7. **背景任务**由后端 LangGraph + checkpointer 执行，前端靠 `openSession` 重拉 + WS 增量恢复；无 worker/SSE。

---

## 1. 工作树证据（零源码改动 · 本卡自身）

### 1.1 开工快照（本卡第一条命令）

```
$ git status --short
?? doc/电子规划/se/
```

（开工时只有 SE 文档目录未跟踪；无任何源码修改。）

### 1.2 本卡产物（仅两个 md）

```
$ ls -l doc/电子规划/se/design/SE-2-草稿状态模型.md doc/电子规划/se/report/SE-2-报告.md
-rw-r--r-- ... doc/电子规划/se/design/SE-2-草稿状态模型.md
-rw-r--r-- ... doc/电子规划/se/report/SE-2-报告.md
```

### 1.3 收尾工作树（含并行 Lane SE-1 的改动，非本卡）

```
$ git status --short
 M .gitignore
 M backend-java/src/main/java/com/verbot/agent/service/AgentServiceImpl.java
 M backend-java/src/main/java/com/verbot/common/config/CryptoConfig.java
 M backend-java/src/main/java/com/verbot/common/util/AesUtils.java
 M scripts/verify-runtime.ps1
?? backend-java/src/test/java/com/verbot/common/
?? doc/电子规划/se/
?? scripts/provision-api-key-secret.ps1
```

**归属说明**：`AesUtils.java / CryptoConfig.java / AgentServiceImpl.java / verify-runtime.ps1` 与 `AesUtilsTest.java / provision-api-key-secret.ps1` 正是 **SE-1 卡的白名单文件**，在 Wave1 并行期间出现（本卡开工快照中不存在），**本卡未触碰**；`.gitignore` 亦非本卡改动。本卡只新建了 `doc/电子规划/se/design/SE-2-草稿状态模型.md` 与本报告。`git diff --stat` 的五处 tracked 修改全部落在 SE-1 范围，**本卡零源码 diff**。

`doc/电子规划/se` 未跟踪文件清单（含主控卡面与本卡两项）：

```
doc/电子规划/se/SE-Wave1-新智能体接管提示词.md
doc/电子规划/se/SE-派发说明.md
doc/电子规划/se/cards/SE-0-CONTRACT.md
doc/电子规划/se/cards/SE-1-APIKEY.md
doc/电子规划/se/cards/SE-2-DRAFT-MODEL.md
doc/电子规划/se/cards/SE-3-COMPOSER-2STATE.md
doc/电子规划/se/cards/SE-4-MINIMAP.md
doc/电子规划/se/cards/SE-5-TIMELINE.md
doc/电子规划/se/cards/SE-6B-CLARIFY-BE.md
doc/电子规划/se/cards/SE-6F-CLARIFY-FE.md
doc/电子规划/se/cards/SE-7B-STEER-BE.md
doc/电子规划/se/cards/SE-7F-OUTBOX-FE.md
doc/电子规划/se/design/SE-2-草稿状态模型.md          ← 本卡
doc/电子规划/se/report/SE-2-报告.md                  ← 本卡（本文件）
```

---

## 2. 验收（V-1 ~ V-9，逐条贴设计章节原文）

> 原文均摘自 `doc/电子规划/se/design/SE-2-草稿状态模型.md`（下称「设计文档」）。

### V-1 零源码改动

**判据**：`git status` 只多 design/SE-2-*.md + report/SE-2-报告.md；贴快照。

**证据**：§1.1 开工快照只有 `?? doc/电子规划/se/`；§1.2 本卡只新建两个 md；§1.3 收尾时新增的 tracked 源码修改全部属 SE-1 白名单（本卡开工时不存在，未触碰）。设计文档声明原文：

> 本卡**零源码改动**；实现由 SE-5（基座接线）/ SE-7F（outbox 全元数据 payload 对齐）消费。
>
> 文中所有时序图、伪码、时延/大小为**设计示意，非实测**；源码现状是只读核对（按符号名），不是真壳/浏览器实测。

### V-2 TS 类型完整

**判据**：章节 2 含 ComposerDraft/DraftBucket/DraftPrefs/DraftContent/AttachmentRef 等完整类型。

**设计文档 §2 原文（核心类型）**：

```ts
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

export type Mode = 'plan' | 'goal'                     // 对齐 api/task.ts#CommandMode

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

字段语义表（§2.2）逐项落到 `text/cursor/attachments/mentions/slashCommand/workspace/model/mode/permission/updatedAt`，并标注「规格 vs 现实」（model=agent 编码、permission 占位、mentions 发送合并）。

### V-3 store + 持久化伪码 + 键形 + 迁移

**判据**：章节 3 含 saveDraft/loadDraft/clearContentKeepPrefs/deleteBucket/setActiveSession + 持久层裁决 + 键形 + 旧键迁移。

**设计文档 §3.2 原文（核心 actions 伪码）**：

```ts
const buckets = ref<DraftBucket>({})
const activeSessionId = ref<string | null>(null)
const prefs = ref<DraftPrefs>({ ...DEFAULT_PREFS })
/** 本标签正在编辑的 session（active-tab priority 用；不持久化） */
const editing = ref<Set<string>>(new Set())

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
  const prev = buckets.value[sid]; if (!prev) return
  const next: ComposerDraft = { ...prev, ...EMPTY_CONTENT, attachments: [], mentions: [],
    slashCommand: undefined, updatedAt: now_ms() }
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

const loadDraft = (sid: string): ComposerDraft | null => buckets.value[sid] ?? null
```

**§3.3 键形/迁移原文**：

> | `verbot.composer.draft.{session_id}` | `JSON<ComposerDraft>` | **SE-0 动作 6 冻结键形**；`session_id` 按 D56，不是虚构 threadId |
> | `verbot.composer.prefs` | `JSON<{ prefs: DraftPrefs; updatedAt: number }>` | **设计提议**（SE-0 只冻结草稿键）；跨会话最近偏好 + 新桶默认 |
> | `verbot.composer.draft` | 旧全局键：`string`（纯文本） | **只读一次迁移来源**，迁移后删除；不再写 |
> | `__pending__` | 暂存桶 id（客户端专用） | 新建聊天尚未分配 `session_id` 时承接草稿；**永不发送到后端 / 永不当会话 id** |

旧键迁移原文：

> ```
> legacy = storage.get('verbot.composer.draft')      // 现状是纯字符串
> if legacy == null → 结束
> target = activeSessionId ?? '__pending__'
> bucket = buckets[target]
> if bucket 无内容（text 空且无附件/引用/命令）:
>     bucket = { ...EMPTY_CONTENT, text: legacy, cursor: {start: legacy.length, end: legacy.length},
>                ...prefs, updatedAt: now() }
>     storage.set(key(target), serialize(bucket))
>     storage.remove('verbot.composer.draft')
> else if bucket.text == legacy:
>     storage.remove('verbot.composer.draft')
> else:
>     // 冲突：不覆盖已有草稿；旧文本移入 __pending__（若 pending 也非空则保留旧键不删并 console.warn）
>     若 pending 为空 → 写入 pending 并删旧键；否则保留旧键，等待人工处理
> ```

**§3.4 持久层裁决原文**：

> **裁决**：**v1 统一用 localStorage**（键见 §3.3），理由：当前附件是服务端引用不是 blob，单桶 JSON 远小于 localStorage 5MB 级配额；且 storage event 原生满足多标签同步。**IndexedDB 作为未来迁移路径**：若将来支持内联图片/base64/超大正文，仅把 `attachments` 的 blob 部分迁 IndexedDB……**不做双写**。
>
> **降级**：storage 不可用（隐私模式/配额满）时 store 内存态照常工作，仅失去持久与跨标签；每个 store 生命周期只 `console.warn` 一次，不阻断输入（沿用现状 catch 语义）。

**「状态在组件外」原文**：

> **状态在组件外**：组件只 `v-model` 父级模型 + 调用 store actions；**禁止**组件内 `ref` 再当草稿真源；**禁止**继续使用全局单例 `DRAFT_KEY`。

### V-4 存旧读新时序 + openSession 协同

**判据**：章节 4 含切换 6 步时序 + 与 openSession 协同 + 刷新/窗口恢复。

**设计文档 §4 原文（6 步）**：

> ```
> 用户切会话（侧栏点选 / 路由 /chat/A→/chat/B / 新建聊天）
>   ① flushDraft(old_sid)                    ← 存旧（取消防抖，同步落盘，updatedAt=now）
>   ② setActiveSession(new_sid)              ← store 切 active；必要时 pending→new 桶
>   ③ loadDraft(new_sid) → apply 到 composer ← 读新（text/cursor/attachments/mentions/prefs）
>   ④ session.openSession(new_sid)           ← 并行拉消息/任务（清 messages/tasks 再 Promise.allSettled）
>   ⑤ nextTick → textarea.setSelectionRange(clamp(cursor)) + SE-3 依 hasContent 定两态
>   ⑥ 注册/沿用 storage 监听；WS 只更新 session store；此后输入走 saveDraft（防抖）
> ```

**与 openSession 协同原文**：

> 现有实现（`session.ts::openSession`）在 **会话 id 变化**时清空 `messages/tasks/has_more/next_before_id`，再 `Promise.allSettled([fetchSessionMessages, fetchSessionTasks])`；**它不知道也不清理草稿桶**。草稿切换（①-③）与消息拉取（④）并行、互不等待；`openSession` 失败/404 **不删草稿**（草稿只随会话删除或用户清空而消失）。

**刷新/窗口恢复原文**：

> **刷新恢复**：`Dashboard.onMounted` 读路由 `route.params.session_id` → `hydrate(active=sid)` → ①③⑤（无需存旧）。若路由是 `/dashboard`（新聊天）：推荐 SE-5 预生成 `session_id` 并 `setActiveSession(sid)`；否则落 `__pending__` 桶，首次提交生成 sid 时按 §3.3 绑定。
>
> **窗口切换**：Tauri 主窗承载 composer；`/pet` 浮窗（`PetWindow.vue`）不承载主输入草稿（边界）。浏览器多标签：同一 `session_id` 通过 storage event 同步（§5.2）。**规格 vs 现实**：用户规格的「worker 后台」在 Verbot 不存在——背景任务由后端 LangGraph + checkpointer 执行，前端重连/切回靠 `openSession` 重拉 + WS 增量（`ws/client.ts` 单连接、重连全量恢复）；草稿桶是纯客户端，不参与运行态。

### V-5 防抖 / 多标签 / 删除 / 发送

**判据**：章节 5 四项全覆盖 + 权衡。

**§5.1 防抖原文（节选）**：

> | `text` / `cursor`（高频） | **300ms trailing 防抖**，每 session 一个 timer | 现状 `watch(text)` 每键同步写；300ms 把 IO 降到 ≤~4 次/秒，同时把刷新丢字窗口压到 ≤300ms。**设计建议值，非实测**；SE-5 可按真机输入压测再调（建议范围 200–500ms） |
> | `attachments` / `mentions` / `slashCommand` / `mode` / `workspace` / `model` / `permission`（结构性） | **立即写**（合并同帧多次变更） | 低频、单条丢不起（附件/意图） |
> | 发送清内容 / 删除桶 / 切会话 / 页面 `hidden`/`beforeunload` | **同步 flush**，取消防抖 | 关键边界不能丢 |

**§5.2 多标签原文（通道 + 冲突）**：

> **通道**：`storage` event（localStorage 原生，`e.key` 带 session_id）。**不用 BroadcastChannel**：v1 持久层就是 localStorage，storage event 已覆盖跨标签；BroadcastChannel 留到 IndexedDB 迁移时再加，避免双通道不一致。
>
> - **冲突策略**：`updatedAt` LWW + **编辑中的标签优先**；同一毫秒相等时，未编辑方采纳远端（事件代表一次真实写入）。

**§5.3 删除清理原文（节选）**：

> 会话删除成功（`session.ts::removeSession`：先 `sessionApi.deleteSession`，成功后过滤 `sessions`；若删的是当前会话再 `reset_current`）→ SE-5 在同一处调用 `composerDraft.deleteBucket(sid)`：删内存桶 + `removeItem(key)`；其他标签靠 storage event `newValue=null` 同步删除。
>
> **孤儿桶**：不做自动 sweep。`fetchSessions()` 只拉第一页（size 50），按「当前已知列表」清理会误删第 51+ 个会话草稿；仅显式删除触发清理……

**§5.4 发送原文（现状 vs 目标）**：

> | 阶段 | 现状（`ComposerBar.vue::submit`） | 本设计 |
> | emit 时 | `emit('submit', value)` 后立刻 `text=''`，watch 随即 `removeItem` | `emit` 不改 store；父级/SE-7F 在**发送或入队被接受**后调 `clearContentKeepPrefs(sid)` |
> | 失败 | text 已丢（仅 `Dashboard` 提示错误） | 内容保留，草稿不丢；outbox 失败按 SE-7F「run fail 保留 queued」 |
> | 偏好 | 无概念 | 保留并回写 `prefs`（新会话默认） |
> | 多标签 | 无 | 清内容也会触发 storage 同步（其他标签看到内容清空、偏好仍在） |

**§5.5 背景任务原文（节选）**：

> 任务执行在**后端**（LangGraph；主图 `thread_id=session_id`，worker `{session_id}:{task_id}`，D56），不依赖前端标签页存活。切走/刷新后回来：`openSession` 重拉消息/任务 + WS 增量（`ws/client.ts` 单连接，`reconnecting` 状态、重连后由上层全量恢复）。
>
> **规格 vs 现实**：用户规格的 SSE / worker event-stream / round-as-route 在 Verbot 不存在；本设计不虚构 worker，不引入第二条事件流。

### V-6 可测验收 A1–A10

**判据**：章节 6 逐项可测（给断言点，非「通过」空话）。

**设计文档 §6 原文（全表）**：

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

### V-7 grounded（真实符号，无虚构现状）

**判据**：全文引用 Verbot 真实符号；差异处标「规格 vs 现实」；无虚构 SSE/worker 当现状。

**设计文档 §1.2 原文（现状映射表节选）**：

> | `ComposerBar.vue` 的 `DRAFT_KEY = 'verbot.composer.draft'`：**全局单例、纯文本** | `verbot.composer.draft.{session_id}`：**按 D56 session_id 分桶、含全元数据** |
> | `watch(text)` 每次按键同步写 / 空串 `removeItem`（同文件 `草稿持久化` 段） | store 防抖写（300ms）+ 结构变更即时写 + 卸载/切会话 flush |
> | `onMounted` 仅 `!text.value` 时恢复纯文本 | `loadDraft(sessionId)` 恢复 text/cursor/attachments/mentions/slash/prefs |
> | `submit()` emit 后立即 `text=''`，无「偏好」概念 | 发送被接受后 `clearContentKeepPrefs`：清内容、留偏好 |
> | `ui.ts` 的 `composer_prefill`（全局单例，技能页预填） | 保持「预填入口」语义；预填落盘必须走**当前 session 桶**（非第二草稿真源） |

**设计文档 §1.2 末原文**：

> 用户规格原文使用 threadId / SSE / worker event-stream；**Verbot 现实是 `session_id`（D56）+ WebSocket**（`ws/client.ts` 单连接、重连全量恢复）+ LangGraph checkpointer。全文按现实映射，差异处显式标注「**规格 vs 现实**」。

**§2.2 现实差异原文（节选）**：

> **规格 vs 现实（明确）**：用户规格称「模型偏好」，Verbot 的等价选择物是 **执行 Agent**；规格称「权限偏好」，Verbot 只有**工具级审批事件**。本文用 `model` 编码与 `permission` 占位承接字段名，**不新增/不改动 backend 契约**。

真实符号引用清单见本报告 §0（DRAFT_KEY/watch/onMounted/submit/defineModel、openSession/messages/removeSession/reset_current、composer_prefill、WsEventType/ConversationMessageEventData/class WsClient、D56、Attachment/CommandMode/TaskCreateRequest、SessionListItem、Dashboard 绑定）。

### V-8 与 SE-3 / SE-5 / SE-7F 字段对照

**判据**：章节 7 字段对照表。

**设计文档 §7.1 原文（全表）**：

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

**§7.2 边界铁律原文（节选）**：

> 1. **单一真源**：草稿只存在 `composerDraft` store（+持久层）；SE-3 不得新建草稿 ref/键，SE-7F 的队列项是**已提交快照**，不是草稿替代。
> 2. **SE-0 冻结优先**：键形/字段名以 SE-0 动作 6 为准；本文的 `__pending__`、`verbot.composer.prefs`、`model` 编码、`permission` 取值是**客户端设计提议**，G1 可复核；不要求改 contracts。
> 3. **发送形状**：现有发送契约（`sendSessionMessage` / `TaskCreateRequest`）只认 `attachments`，不认 `mentions`；SE-5 在调用前把 `mentions` 并入 `attachments`（按 `type+id/path` 去重），**不改后端契约**。

### V-9 非实测标注

**判据**：任何示意/数据标「设计示意，非实测」；无密钥值。

**设计文档 §8 原文（节选）**：

> **设计示意，非实测**：§4 时序图、§5.1 的 300ms、§5.2 的事件调度时延、§6 的期望值、§3 的所有伪码与键名（除 SE-0 已冻结的 `verbot.composer.draft.{session_id}` 与字段名）。本文没有起服务、没有跑真壳、没有浏览器自动化截图；源码现状为只读符号核对。

另：设计文档与报告均未读取/回显任何密钥值；未重启服务；未起真壳；未引用归档编码。

---

## 3. 设计裁决与需 G1 复核的客户端提议

1. **持久层 = localStorage（v1）**：因附件已在 `POST /files/upload` 落盘，草稿只存引用，非 blob；IndexedDB 仅作未来大对象迁移路径（§3.4）。
2. **`__pending__` 暂存桶**：现状新聊天在提交时才生成 session_id（`Dashboard.new_session_id`）；推荐 SE-5 提前生成 session_id，`__pending__` 仅作降级/迁移。属客户端 id，不进 contracts。
3. **`verbot.composer.prefs` 键**：SE-0 只冻结草稿键；prefs 信封（含 `updatedAt`）为本文提议。
4. **`model = 'agent:{id}'`**：以执行 Agent 桥接「模型偏好」字段；若 SE-0 G1 想扩显式 `agent_id`，走 additive 流程再改。
5. **`permission` 占位**：现状无 composer 级权限；默认 `'default'`，不直传后端。
6. **mentions 发送合并**：`mentions` 是草稿语义分组，发送时并入 `attachments`（既有契约只认 attachments），不新增 backend 字段。

以上均不改变 backend 契约，未触发停手条件。

---

## 4. 停手核对

- 白名单越界：**未触发**（只新建 design/report 两个 md）。
- 需改 SE-0 冻结契约 / backend 契约：**未触发**（草稿纯客户端；键形引用 SE-0，未重定义 backend 字段）。
- 需碰共享文件（Dashboard/ComposerBar/orchestrator/sessionCards）：**未触发**（只读）。
- 需新增依赖/LLM/改 12 WS 事件：**未触发**。
- 需读取密钥/重启服务/起真壳：**未触发**。
- 前提被推翻：**未发现无法两全的冲突**；`model/permission/mentions` 的「规格 vs 现实」已用编码/占位/发送合并承接，并列入 G1 复核。

## 5. 文件清单与收尾

```
新增（本卡）：
  doc/电子规划/se/design/SE-2-草稿状态模型.md
  doc/电子规划/se/report/SE-2-报告.md

未触碰（只读）：ComposerBar.vue / session.ts / ui.ts / ws/client.ts / Dashboard.vue / api/** / contracts/** / database/** / PET 链
并行 Lane 产物（非本卡）：SE-1 的 AesUtils/CryptoConfig/AgentServiceImpl/verify-runtime.ps1/AesUtilsTest.java/provision-api-key-secret.ps1；.gitignore 修改
```

未执行 `git commit/push/stash/checkout/reset/clean`；未重启/kill 服务；未起真壳；未 mock。开工 `git status --short` 快照见 §1.1。