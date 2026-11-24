# V2-A3 · 事件补拉与重连恢复（P0）— Stage V2 Phase A

- 依据：`AG-V2-PhaseA-派发说明.md` §1/§3；`output/verbot-agent-product-research-2026-11-24.md` §5.1/§9.2。
- 基线：D1-3 合并后的 master；A1 合并后开工（待审批补拉依赖 A1 的 pending API）。
- 性质：**断线恢复实现卡**；additive 信封字段 + 前端合并逻辑，不重写全部协议、不新增事件真源。

## 1. 目标

1. **信封可判漏**：WS 信封 additive `event_id / seq / stream_id / run_id / task_id`；同一 stream 内 `seq` 单调递增，`event_id` 唯一；旧前端/旧字段保持兼容。
2. **前端去重与判缺口**：按 `event_id` 去重，按 `stream_id + seq` 发现重复/乱序/缺口；缺口只触发恢复，不丢事件、不阻塞后续分发。
3. **重连可补齐**：断线、页面可见性恢复、手动重试时，从本地 cursor 调既有 owner-only canonical event API，合并消息、步骤、计划/确认、待审批与当前 run 状态。
4. **权威数据优先**：持久数据以 Java canonical/任务详情/对话 API 为准；实时事件只补充 ephemeral 状态；恢复过程不伪造“已完成”。
5. **可见恢复状态**：用户能看到 stale/离线/最后同步时间/恢复中；恢复失败有明确提示与重试，不静默。
6. **五类断点**：消息、工具参数/结果、审批、计划确认、任务完成之间任意断线，重连后与权威快照一致，无重复执行。

## 2. 非目标

- 不做 token/SSE 流式输出（B1）；不新增 `message.chunk`。
- 不新增事件表、不改 `task_events` 语义、不做 AG-UI 全量映射（C4）。
- 不替换现有 WS 客户端/心跳/指数退避；只扩展信封与恢复流程。
- 不把前端 localStorage 当权威真源；它只存 cursor/最近同步时间，可随时丢弃。
- 不改审批业务语义（A1）；不改 4 秒轮询（可见性/stale 展示可用现有数据）。

## 3. 可写白名单

### Python

- `ai-python/app/schemas/ws_events.py`（信封 additive；`_envelope` 统一注入）
- `ai-python/app/routers/ws.py`（仅连接管理/心跳附近必要的流序列与信封发送；不改鉴权语义，A6 单独做）
- `ai-python/tests/**`

### 前端

- `frontend/src/ws/client.ts`（信封类型、去重/判缺口、恢复触发；不改退避策略）
- `frontend/src/stores/session.ts`（消息合并/去重/恢复；复用已有 `reconcile_echoed_user_messages`）
- `frontend/src/stores/task.ts`（仅暴露/调用恢复所需 action；不重写 A1 审批 Map）
- `frontend/src/stores/eventTrace.ts` 或 `frontend/src/api/events.ts`（复用 canonical cursor；如需 additive helper）
- `frontend/src/main.ts`（重连恢复注入，若现有注入点在别处则改对应文件）
- `frontend/src/components/workbench/ConversationPanel.vue` 或现有状态条组件（stale/离线/最后同步提示，最小改动）
- `frontend/tests/**`

### 契约/报告

- `contracts/ws/events.md`（信封 additive 字段、seq 语义、兼容说明）
- `doc/电子规划/ag/report/V2-A3-报告.md`

**不改**：Java 代码（复用现有 EventReadController/EventQueryService；若确需 additive 查询参数，先停并说明）、DB/schema、orchestrator、审批 service、团队/Office。

## 4. 动作

### 4.1 Python 信封

- `WsEnvelope` 增加可选字段：`event_id: str`、`seq: int`、`stream_id: str`、`run_id: str | None`、`task_id: int | None`。
- `_envelope` 统一生成：
  - `event_id`：每次发送唯一（uuid/ULID）；重发同一语义事件时是否稳定由实现说明（至少不得碰撞）。
  - `stream_id`：优先 `task:{task_id}`，其次 `session:{session_id}`，否则 `user`/`global`（从 data 中可得的字段推导）。
  - `seq`：进程内按 `stream_id` 单调递增（加锁）；明确 **进程重启后 seq 可重置**，前端不得用 seq 跨进程比较，只用它发现当前连接内的缺口。
  - `run_id/task_id`：从 data 中提取，缺失为 null；不伪造。
- 保持 `type/timestamp/data` 原样；旧消费者忽略新字段。
- 不因 seq 失败阻断发送；失败时降级为不带 seq 并记录（不得伪造连续）。

### 4.2 前端消费与判缺口

- `WsEnvelope<T>` 扩展可选字段；`dispatch` 前：
  - `event_id` 已见 → 丢弃（保留短 LRU/每流集合，避免无限增长）；
  - `stream_id + seq` 与 `last_seq` 比较：重复→丢弃；跳号→标记 gap 并触发恢复；乱序→按 seq 缓冲/或直接触发恢复，最终以权威数据为准；
  - 无新字段的旧消息照常处理，不误判。
- 每个 stream 维护 `last_seq`、`last_sync_at`、`recovering`、`error`；页面/任务切换时按 stream 隔离，不串流。
- 恢复触发：WS `onopen`/重连成功、`visibilitychange` 变为可见、用户点“重新同步”、检测到 gap。做去抖/单飞，避免风暴。

### 4.3 恢复合并

1. 读取本地 cursor（内存 + 可选 localStorage；按 task/session 键）。
2. 调 `GET /api/v1/tasks/{task_id}/events?after=...&limit=...`；需要时调 session events；用 `next_cursor` 续拉到末页或合理上限。
3. 合并：
   - 消息：以对话 API/现有加载路径为准，事件只用于审计；复用 id 去重与 echoed user 去重；
   - 步骤/工具：以任务详情/步骤与事件投影为准，不重复插入；
   - 计划确认：以任务详情/`plan_review` 当前状态为准，恢复后重新展示未确认计划（若仍 pending）；
   - 待审批：调用 A1 的 pending 查询补拉；已过期/已决定不复活；
   - run/任务完成：以任务详情状态为准，不因旧 WS 事件把终态改回 running。
4. 合并完成后更新 `last_sync_at`，清除 stale/gap 标记；失败保留旧数据并显示错误/重试，不空白清屏。
5. 不重复执行工具：恢复只读/合并，不调用 execute/confirm/permission 写接口（用户显式操作除外）。

### 4.4 可见状态

- 顶栏/会话区最小提示：`离线`（WS closed）、`重连中`、`恢复中`、`已同步 HH:mm:ss`、`同步失败（重试）`。
- 不新增全局大弹窗；不改变现有布局 IA。

## 5. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 信封含 event_id/seq/stream_id/run_id/task_id；旧字段不变；同流 seq 单调 | Python 单测 + 抓包/日志样例 |
| V-2 | 重复 event_id/seq 丢弃；跳号触发恢复且后续事件不丢 | 前端 vitest（乱序/重复/缺口） |
| V-3 | 消息断线恢复后无重复、无丢失；echoed user 去重仍生效 | 前端 vitest + 真 DOM（可得时） |
| V-4 | 审批/计划/完成断线恢复以权威状态为准；过期审批不复活；终态不回退 | 前端 vitest + A1 联调 |
| V-5 | 恢复失败可见可重试；不静默清空/不伪造完成 | 前端 vitest + 真 DOM |
| V-6 | 无新事件表/迁移；Java 零改或仅 additive；旧 WS 客户端兼容 | `git diff --stat` + 回归 |

## 6. 测试与停手

- 定向：Python `ws_events`/`ws` 单测（seq/并发/stream）；前端 ws client/session/task 恢复 vitest + type-check。
- 真 E2E（主控）：真实任务运行中强制断开 WS（或停 Python 连接）→ 重连；检查消息/步骤/审批/完成状态与 Java 权威数据一致；审批不重复执行。
- 全量由主控串行跑；不重启服务（断线测试用客户端/代理方式，需主控授权）。
- 停手：需要改 Java EventRead API/新增表、需要协议全量替换、需要 token 流、需要改 A1 审批 store 结构、需要新增依赖 → 停并贴证据。
- 报告：信封字段/seq 口径（进程内、可重置）、恢复合并顺序、失败/重试语义、原始测试输出、未实测项（跨进程 seq、极端乱序、断线时长）。