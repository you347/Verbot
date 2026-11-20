# SE-0 · 契约冻结（Gate G1 · 主控 + AG-ARCH）—— SE 系列 L1 增量真源

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P5-P10 / §4 G1 / §5 索引登记；`doc/架构决策记录.md` **D52（契约/Schema 只增闸门）** / **D56（Session 一等实体）** / §16.6.1-d（WS 12 事件冻结，`callback_failed`/`task_cancelled` 不进契约，避免第二真源）；`contracts/ws/events.md` §5.3（conversation_message.metadata 可扩展，**PET-14 先例**）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 执行者：**主控**（本会话）+ **AG-ARCH 批准**（新事件/新决策号）。子智能体不执行本卡。
- 交付物：contracts L1 冻结 diff + ADR **D58**（SE 契约冻结决策）+ 索引 §四 登记 + `doc/电子规划/se/report/SE-0-契约冻结.md`
- 相位：Wave1（SE-1/2/3/4）收口后、Wave2（SE-5）开工前。**契约先行**：SE-5/6/7 实现一律引用本卡冻结的 L1，不自行定义字段。

---

## 0. 前置事实（取证，禁止推翻）

1. **D52 只增闸门**：`contracts/**` 与 `database/schema.sql` **只允许新增**（新表/新列/新端点/新字段），**不得**改既有字段/枚举/路径语义；新增列须 NULL 或默认值；**P1 全部用例必须仍通过**。
2. **WS 12 事件冻结**（events.md §4 / §16.6.1-d）：`agent_status / task_progress / conversation_message / notification / plan_review / tts_request / asr_partial / asr_final / asr_error / agent_message / report_ready / tool_permission_request`。`callback_failed`/`task_cancelled` **明确不进契约**（避免为同一事实造第二真源）。取消语义已由 `agent_status` done+message="任务已停止" + `tasks.status='cancelled'` 覆盖（agent_status 枚举**无** cancelled）。
3. **conversation_message.metadata 是开放 Object，已有 additive 先例**：PET-14（2026-11-16）增 `mode/emotion/emotion_source` 三个**可选**字段，**事件总表/必填性/信封 `{type,timestamp,data}`/`ai-python/app/schemas/ws_events.py` 字段结构均零改动**，只在 events.md §5.3 补白名单说明（:203-208）。**这是 SE 扩展的首选通道**。
4. **task_progress 无 metadata 字段**（events.md §5.2 :157-168 字段固定：task_id/agent_id/step_order/total_steps/progress/step_description/tool_used/step_type/parent_step_id/tags）。给它加字段比 conversation_message.metadata 更侵入，**SE 优先不用 task_progress 承载新语义**。
5. **D56 Session 一等实体**：`sessions` 表 session_id VARCHAR(64) PK；主图 `thread_id=session_id`，worker `thread_id={session_id}:{task_id}`；用户消息由 **Java** 落 `conversation_logs`（task_id 先空后回填），Python 只回传 assistant；`GET /sessions/{id}/messages` 按 before_id 游标跨 task；`SessionController → /api/v1/sessions` 已存在。**草稿分桶键 = session_id**（不是虚构 threadId）。
6. **挂起/续跑基座可复用**：`orchestrator.py:503 interrupt()` + `:1496/:1529 Command(resume=)` 同 thread_id + `:1769/:1799` Redis breadcrumb `orchestrator:ctx:{task_id}`（7 天 TTL）。clarify 复用此模式，**不重造**。
7. **task_progress 无 version/eventId**；`session.ts:52` 已按 conversation_message id>0 去重；`task.ts:185 applyProgress` 已按 step_order 单调。双仓的 version/幂等/乱序映射须由本卡**定义**（Verbot 无现成 eventId/version/ROUND_SUPERSEDED）。
8. **新决策号从 D58 起**（D57 为当前最大；D24 永久作废不复用）。
9. **密钥/服务/git 铁律**同派发说明 §3（只判断有无密钥、禁重启/起真壳、子智能体禁 commit；本卡主控执行，commit 仍需用户授权）。

## 1. 可写路径（白名单）

- `contracts/ws/events.md`（仅：§5.3 补 conversation_message.metadata 的 SE 可选扩展字段白名单说明，**仿 PET-14 :203-208 体例**；事件总表/信封/必填性**不动**；如裁决需新事件则按 AG-ARCH 批准追加，见 §3 动作 1）
- `contracts/openapi/java-api.yaml`（仅：新增 `POST /api/v1/tasks/{id}/clarify`、`POST /api/v1/tasks/{id}/steer` 端点 + schema；既有端点不动）
- `contracts/openapi/python-internal.yaml`（仅：新增 `POST /tasks/{id}/clarify`、`POST /tasks/{id}/steer`；既有不动）
- `doc/架构决策记录.md`（仅：§十六 新增 **D58**（SE 契约冻结）+ §六 Redis 键补录（如需）+ §十四 修订历史留痕；历史条目原文不改）
- `database/schema.sql`（**仅当**裁决需新列时；优先 Redis 避免新列，见 §3 动作 4。如新列：NULL/默认 + 三处同改 schema.sql/java-api.yaml/entity）
- `doc/文档索引与效力等级.md`（仅：§四 追加 SE 系列登记行，份数现采）
- `doc/电子规划/se/report/SE-0-契约冻结.md`（新建）

## 2. 禁止

- 改既有 12 WS 事件的字段语义/必填性/信封；改 agent_status 枚举（无 cancelled）；改 tasks.status 既有枚举语义。
- 为「取消/作废」造第二真源新事件（§16.6.1-d 铁律）——superseded 优先**派生 + metadata**，不新增 `run_superseded` 事件，除非 AG-ARCH 认定 metadata 无法承载。
- 改 D52 只增原则；改既有端点路径/字段；新增非 NULL/无默认列。
- 自行批准新 WS 事件（需 **AG-ARCH**）；自行写死密钥；重启服务/起真壳；未经用户授权 commit/push。
- 引用 L3 编码；碰 PET 链/物理参数/capabilities.json。

## 3. 动作（冻结决策，逐条落 L1）

### 动作 1 · 新语义承载通道裁决（首选 additive metadata，最小化新事件）
**裁决原则**：能用 `conversation_message.metadata` 承载的，**不新增 WS 事件**（PET-14 先例 + D52 + 无第二真源）。逐项冻结：

| SE 语义 | 承载通道（冻结） | 是否新事件 |
|---|---|---|
| **clarify 澄清卡** | `conversation_message` role=`assistant`，`metadata.clarify = {cardId, round, slots[], questions[], resumeToken, allowOther:true, defaultIfSkipped, status:"awaiting_input", assumptionNote?}`。前端见 `metadata.clarify` 渲染 ClarifyCard | **否**（metadata 扩展） |
| **steer 插话生效** | `conversation_message` role=`user`，`metadata = {steered:true, queueId, atStep}`（用户规格原文即此）。前端见 steered 渲染「已插话·第N步」badge | **否** |
| **steer 临界区延迟** | 首选**前端派生**：steer-bridge 发出 steer 后标 pending，直到收到 steered user message 才 APPLIED；UI「将在当前步骤后生效」由前端 pending 态渲染。如需后端显式信号 → `conversation_message` role=`assistant` `metadata={steer_pending:true, queueId, reason:"critical_section"}`（additive，可选） | **否** |
| **round/card 作废 superseded** | **派生**：双仓由 task 生命周期（retrying 新 run / cancelled / mandate-revoked）+ 可选 `conversation_message.metadata.supersededBy={newTaskId,newRound}` 标记同轮卡 superseded（灰显+按钮禁+内容保留，**不删**）。**不新增 run_superseded 事件**（取消/作废已有 tasks.status + agent_status 覆盖） | **否** |
| **outbox 队列** | **纯前端** session 级 store + IndexedDB（用户规格：队列事件只 patch 不 append timeline）。队列项注入后才产生 steered user message（走上面通道）。队列本身**不进 WS 契约** | **否** |

⇒ **本卡默认不新增任何 WS 事件**，全部走 conversation_message.metadata additive 扩展 + 前端派生 + 新端点。**若 AG-ARCH 认定某语义 metadata 无法承载必须新事件**，才按 events.md 冻结流程追加（新事件需批准记录落 D58）。

### 动作 2 · events.md §5.3 metadata 白名单补白（仿 PET-14）
在 §5.3 PET-14 扩展段后追加 **SE 扩展段**（可选字段，仅特定 role/场景携带，非闲聊/非 clarify/非 steer 消息**不带**这些字段）：
- `metadata.clarify`（Object，role=assistant 且需澄清时）：子字段 cardId(String)/round(Int)/slots(Array)/questions(Array≤3)/resumeToken(String)/allowOther(Bool 恒 true)/defaultIfSkipped(Object)/status(String "awaiting_input"|"resolved"|"superseded"|"expired")/assumptionNote(String?)。
- `metadata.steered`(Bool)/`queueId`(String)/`atStep`(Int)（role=user 且插话注入时）。
- `metadata.steer_pending`(Bool)/`reason`(String)（可选，role=assistant 临界区延迟时）。
- `metadata.supersededBy`(Object {newTaskId,newRound})（可选，作废提示）。
- **明确**：事件总表/必填性/信封/ws_events.py 字段结构**零改动**（同 PET-14 体例）；questions 元素结构 `{slot, question, options[], allowOther:true, defaultIfSkipped}`。

### 动作 3 · 新端点（additive，D52 允许新端点）
- **java-api.yaml** 新增：
  - `POST /api/v1/tasks/{id}/clarify`：body `{resumeToken:String, slotPatch:Object?, otherText:String?, skip:Bool}` → 200 `{ok, cardVersion, newIntents?}`；幂等：同 resumeToken 重复→返回首次结果不重复续跑。错误码沿用既有族（40001 参数/40901 状态冲突/50001 内部）。
  - `POST /api/v1/tasks/{id}/steer`：body `{clientMessageId:String, queueId:String, version:Int, payload:Object(text/attachments/mentions/slashCommand/workspace/model/mode/permission)}` → 200 `{ok, accepted:Bool, reason?, atStep?}`；maxSteerPerRun=5 超限→`{accepted:false, reason:"建议新建任务"}`；临界区→`{accepted:true, pending:true}`。
- **python-internal.yaml** 新增对应 `POST /tasks/{id}/clarify`、`POST /tasks/{id}/steer`（Java→Python 内部转发，字段同 snake_case）。
- 既有 `/tasks/{id}/input`（waiting_input 续写）**语义不动**；clarify 是 evaluator 驱动的**新挂起类型**，与 plan 确认/tool_permission 并列，复用 interrupt/resume。

### 动作 4 · resumeToken / steer 幂等存储（优先 Redis，避免新列）
- **clarify resumeToken 幂等**：Redis `clarify:resume:{resumeToken}` SETNX + TTL（建议 7 天，对齐 breadcrumb）。同 token 第二次→命中→返回首次结果，不重复 Command(resume=)。
- **steer clientMessageId 幂等 + maxSteerPerRun**：Redis `steer:{task_id}:{clientMessageId}` SETNX；计数 `steer:count:{task_id}` INCR（上限 5，run 结束清）。
- **挂起态**：复用 breadcrumb `orchestrator:ctx:{task_id}`（D56 thread_id=session_id / worker {session_id}:{task_id}），clarify 挂起时写 breadcrumb 含 clarify 上下文，跨重启可恢复。
- ADR §六 补录上述 Redis 键（仿 D51 体例）。**默认不新增 DB 列**；若 AG-ARCH 要求审计列（如 tasks.clarify_resume_token）→ D52 NULL/默认 + schema.sql/java-api.yaml/entity 三处同改 + P1 回归。

### 动作 5 · 双仓映射契约（SE-5 实现引用，落 D58 + SE-5 卡）
- **messages 仓**：append-only，沿用 `session.ts` conversation_message id>0 去重（实时 id=0 占位→落库 id>0 替换）。任务消息只 `{role:'task', cardId, round}` 引用，**不内联任务内容**。
- **cards 仓**：`Map<cardId, {version, status, round, title, progress, steps, supersededBy, traceId}>`。
  - **card.version**：本地单调计数，每接受一次 patch +1（Verbot task_progress 无 version，由前端派生）。
  - **幂等键**：`(task_id, step_order, status)` 元组去重集（task_progress 无 eventId）；SSE→WS 重连全量恢复时重复事件不产生重复 message/不重复 +version。
  - **乱序丢弃**：patchCard 丢弃 `version<=current`；step_order 回退沿用 `task.ts:185` 单调语义。
  - **reduceEvent 纯函数**：MESSAGE_APPENDED/TASK_CREATED 触 messages；TASK_PROGRESS/STEP_DONE/FAILED/SUCCEEDED 只 patchCard；ROUND_SUPERSEDED（映射 tasks.status cancelled/retrying/mandate-revoked + metadata.supersededBy）标同轮卡 superseded（保留不删）。
  - **restoreFromSnapshot**：按仓重建，**禁止从 messages 反推任务态**。
- **buildTurnIndex(messages)**：只 role==='user' → {turnId, round, title, ts}；title 清洗 strip Markdown/code→collapse whitespace→truncate 28→empty="第 N 轮"。

### 动作 6 · 草稿分桶 schema（客户端，SE-2 设计真源，本卡只冻结键形）
- 草稿是**客户端持久化**（用户规格），**不进 backend contracts**。键 = `session_id`（D56），非全局单例。
- 本卡冻结**键形与元数据字段名**供 SE-5/7F 一致实现：`verbot.composer.draft.{session_id}` → `{text, cursor, attachments[], mentions[], slashCommand?, workspace, model, mode, permission, updatedAt}`；持久化层 localStorage（小）/IndexedDB（附件大）由 SE-2 设计裁决；多标签同步通道（storage event / BroadcastChannel）由 SE-2 设计。
- SE-2 设计文档是客户端草稿 schema 的 L2 真源；本卡只确保键形与 D56 session_id 对齐、与 SE-7F outbox payload 字段名一致。

### 动作 7 · ADR D58 + 索引登记
- ADR §十六 新增 **D58「SE 会话体验契约冻结」**：记录动作 1-6 裁决（additive metadata 首选、不新增 WS 事件、新端点 /clarify /steer、Redis 幂等键、双仓映射、草稿键形）；§六 补 Redis 键；§十四 修订历史留痕（v1.14）。**历史条目原文不改**。
- 若 AG-ARCH 批准了任何新 WS 事件 → 在 D58 记录批准 + events.md 追加（否则注明「本波零新事件」）。
- 索引 §四 追加 SE 系列登记行（派发说明 §5 模板，份数现采 `ls`）。

## 4. 验收（每条贴原始输出/diff）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 只增不改 | contracts diff 只新增（metadata 白名单段/新端点/Redis 键）；既有 12 事件字段/信封/必填性/端点路径**零改动**；贴 diff |
| V-2 | 零新事件（默认） | events.md 事件总表仍 12 条；SE 语义全走 metadata/派生/新端点；如 AG-ARCH 批准新事件则贴批准记录 |
| V-3 | metadata 扩展仿 PET-14 | §5.3 SE 扩展段体例与 PET-14 一致；ws_events.py 字段结构零改动；贴原文 |
| V-4 | 新端点 additive | java-api.yaml/python-internal.yaml 新增 /clarify /steer，既有 /input 语义不动；贴 schema |
| V-5 | 幂等存储 | Redis 键定义（clarify:resume / steer:{task}:{clientMessageId} / steer:count）落 ADR §六；默认无新 DB 列；贴原文 |
| V-6 | 双仓映射冻结 | D58 + SE-5 卡含 version/幂等键/乱序/superseded 派生/restoreFromSnapshot/buildTurnIndex 完整定义；贴原文 |
| V-7 | D52 回归 | P1 全部用例仍绿（主控跑 `mvn -q test` + pytest P1 子集）；贴原始输出计数 |
| V-8 | ADR + 索引 | D58 落 §十六 + §十四 v1.14 留痕；索引 §四 SE 登记行份数现采；贴 diff |
| V-9 | AG-ARCH 批准 | 新决策号 D58 经 AG-ARCH（如新事件则逐条批准）；批准记录落 D58 |

## 5. 上报 / 停手（主控裁决点）

- **AG-ARCH 批准点**：D58 新决策号；任何新 WS 事件（默认零）；任何新 DB 列（默认零，优先 Redis）。
- 若实测发现 conversation_message.metadata **无法承载**某 SE 语义（如 clarify 需独立时序保证）→ 主控裁决是否破例新增事件，落 AG-ARCH 批准，不自行加。
- 若 superseded 派生与既有 tasks.status/agent_status 语义冲突 → 贴冲突证据，主控裁决映射，不造第二真源。
- 若 P1 回归因 additive 变更失败 → 停，修到绿（D52 硬约束），不放行 Wave2。
- **用户裁决点**：SE-1 密钥策略（持久 env vs 本地文件）独立于本卡，但 G1 收口时一并呈报用户。
- 本卡冻结后**放行 Wave2（SE-5）**；SE-5/6/7 一律引用 D58 + contracts，不自行定义字段。