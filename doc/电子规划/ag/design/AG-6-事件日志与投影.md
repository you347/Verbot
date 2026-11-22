# AG-6 设计 · 事件日志与投影（append-only evidence + projections）

> 状态：**设计基线 v1（纯设计）**。本文不写代码、不改 CSS、不改 `contracts/**`、不改 `database/**`、不改 WS/前端；所有 DDL/接口均为**待 AG-ARCH 批准的 L1 提议**，不是已实施事实。
> 卡面：`doc/电子规划/ag/cards/AG-6-EVENTLOG.md`；派发：`doc/电子规划/ag/AG-派发说明.md` §0/§3/§5/§10。
> 依据：对标报告 `doc/电子规划/agent-systems-deep-dive-2026-11-22.md` §4.2.6/§4.2.7；`doc/电子规划/se/G3-产品验收清单.md`；`doc/电子规划/se/design/SE-写后校验与产品评测.md`；SE-5/6B/6F/7B/7F 报告；ADR **D58**（§16.8）/ **D56** / **D51**；`contracts/ws/events.md`；`database/schema.sql`。
> 开工基线现采：本文写作 worktree 从 `4879f5a` 创建；派发占位符 `<WORKTREE>/<BRANCH>/<AG_BASELINE>` 在本会话未填充，AG-0 尚未落地（主工作树仍有未提交的 verify/eval 与 orchestrator 改动）。本文只读引用主工作树中尚未纳入基线的 `G3-产品验收清单.md` / `SE-写后校验与产品评测.md`；未触碰主工作树。
> 数据纪律：文中所有指标门槛、容量估算、时序示例均为**设计建议/示意，未实测**；真后端/真壳/评测数据由 G3 采集，禁止把示意当实测。

---

## 0. 结论摘要（TL;DR）

1. **唯一存储结论**：以 **Java MySQL 的 `task_events`（只追加）升级为唯一 canonical 事件日志**；`tool_result_events` 继续承载工具结果正文账本；Python 的 `checkpoints.sqlite` / `effects.sqlite` 只做**执行 checkpoint 与传输 outbox**，**不做第二份事件日志**。
2. **唯一写者**：业务表与事件日志均由 **Java 独占写**。Python 的语义事件（权限、clarify、steer、verification、checkpoint、工具调用开始等）经**既有 `java_callback` + Effect 队列**上报；Java 在回调事务内落事件。Java 自身产生的事件（任务/消息/步骤/工具结果/产出/run/成本）在**业务写入同一事务**内落事件。
3. **不造第二状态机/第二真源**：`tasks/task_runs/task_steps/conversation_logs/tool_result_events/outputs/llm_usage` 仍是**当前状态真源**；事件日志是**历史/证据真源**；投影是只读、可重建、**不回写**；恢复以业务表 + LangGraph checkpoint 为权威，事件日志只做**对账/审计/评测**。
4. **零 WS 契约变更**：不新增/不改 12 个 WS 事件，不改 `ws_events.py` 字段，不改 `metadata.clarify/steered` 语义，不改 SE-5 双仓、SE-6/7 的 Redis 幂等键与端点语义。
5. **L1 提议（待批，未实施）**：`task_events` 增列（`event_id/stream_id/stream_seq/session_id/user_id/agent_id/correlation_id/schema_version/occurred_at`）、新增 `task_event_streams` 计数器、`POST /api/v1/callback/events` 批量上报、只读查询 `GET /api/v1/sessions/{id}/events` / `GET /api/v1/tasks/{id}/events`、迁移脚本。需 AG-ARCH 在 G-A1 批准后由 G-A2 实施。
6. **必须先裁决的 7 件事**：是否复用 `task_events`（vs 新表）、`task_id NOT NULL` 的会话事件边界、评估器放 Java 还是 Python、保留/分区策略、事件写失败 fail-open/closed、用户消息未落库的补法、clarify Q&A 未落库的补法。见 §10。

---

## 1. 现状与问题

### 1.1 现有状态载体（现采，2026-11-22）

| 载体 | 写者 | 持有什么 | 恢复/查询 | 关键缺口 |
|---|---|---|---|---|
| `tasks` / `task_runs` / `task_steps` | Java | 任务当前状态、run 实例/心跳/ended_reason、步骤当前态（同一 `(task_id, step_order)` 可原地更新） | MySQL；`GET /tasks/{id}` 详情含步骤 | 只有当前态，无“某步曾经失败/重试/被覆盖”的历史；步骤无 run_id |
| `task_events` | Java | 已存在的只追加审计事件：`created/dispatched/queued/run_started/reported/run_ended/report_rejected/mandate_revoked/mandate_reissued/revoked_converged/slot_reclaimed` | MySQL；`TaskDispatchQueueScanner` 以 `queued/dispatched` 为排队真源 | 无 `event_id`、无 stream/seq、无 `session_id`、无 `correlation_id`、无 schema 版本；事件语义仅覆盖 run 生命周期；保留策略未定 |
| `tool_result_events` | Java（经 Python 回调） | 每次工具执行的**折叠前完整正文**、摘要、字符数、sha256、截断标记、run_id/step_order/tool_call_id | MySQL；按唯一键可回查 | 只覆盖“真正执行过”的工具；权限拒绝/参数校验失败不入账；正文与事件混在一起会过重 |
| `conversation_logs` | Java（回调） + 受开关控制的发送路径 | 已落库的消息（assistant 最终消息、steered user 消息等） | `GET /sessions/{id}/messages`（before_id 游标，id 倒序取、升序返回） | `write-user-message=false`（`application.yml:187`）时普通 user 消息不落库；中间 assistant/工具消息不落；无 request_id/run_id 列 |
| `outputs` / `notifications` / `llm_usage` | Java | 产出文件元数据、通知、LLM/通信/缓存用量（含 `is_estimated`） | MySQL + REST | 无统一事件关联；通知无 session_id；成本以 `llm_usage` 为真源 |
| LangGraph `checkpoints.sqlite` | Python | 按 `thread_id` 的图 checkpoint（interrupt/resume 依赖） | 本地 SQLite，`_get_durable_checkpointer` | 进程内 `_running_tasks` 与 checkpoint 可能短暂不一致；checkpoint 不是审计格式 |
| Redis | Python | `agent:status:*`、`task:progress:*`、短期记忆、`orchestrator:ctx:{task_id}`（7d）、`clarify:*`（7d）、`steer:*`（7d）、`steer:count:*` | Java 直读 agent status；Python 读面包屑/幂等键 | 非持久审计；进程崩溃丢进程态 steer 缓冲/权限 future；过期即失 |
| WS 12 事件 | Python | 实时增量（agent_status/task_progress/conversation_message/notification/plan_review/tts/asr/agent_message/report_ready/tool_permission_request） | 断线后 `GET /agents/status` 全量 + REST 拉取 | **WS 不是日志**；clarify 卡、plan_review、permission_request/decision 等只在 WS/内存，刷新即丢 |
| SE-5 双仓 | 前端 | messages 仓（append-only、id>0 去重）+ cards 仓（local version、幂等元组、乱序丢弃、superseded 派生） | Pinia/内存；刷新按 REST 重建 | 不是服务端审计；cards 仓无 messages 输入（D58 结构约束） |
| Effect 队列 `effects.sqlite` | Python | 回调/notify 的本地 outbox（WAL、lease、dead、replay） | 本地 SQLite；`/health` 暴露 pending/dead | 是**传输队列**，不是事件真源；`notify` 重启不补发 |
| 进程态 | Python | `_running_tasks`、steer 缓冲、`_pending_permissions` future | 无持久化 | 重启即丢；需要事件对账才知道“发过什么/回过什么” |

### 1.2 断链与缺口（设计要解决的真实问题）

1. **状态分散**：Java `tasks/task_runs`、Python checkpoint、Redis、WS、SE-5 前端双仓各自持有一部分状态；没有一个可回放的历史序列，跨重启/跨实例只能靠“当前态 + 面包屑 + 心跳”拼。
2. **WS-only 语义丢失**：
   - clarify 卡与 Q&A：`clarify.py:_emit` 只调用 `_emit_conversation_message`（WS），未调用 Java callback；SE-6B 报告写的“log 层 Q&A 完整原文 → conversation_logs”在现采代码路径上**并未闭合**（`_emit` 的 docstring 假设 Java 会落 WS 消息，但 Java 不消费 WS）。
   - `tool_permission_request` / 权限决定：`orchestrator._request_tool_permission` 只在进程内 future 等待，`resolve_tool_permission` 只 set_result；**没有落库**。
   - `plan_review`：计划步骤已由 `report_task_plan` 落 `tasks.plan_steps`，但 plan_review 的下发/确认时刻没有统一事件。
3. **用户消息可能不落库**：`application.yml:187` 默认 `write-user-message=false`；`SessionMessageServiceImpl` 在开关为 false 时不插入 user 消息行（后续 Python 只回调 assistant 最终消息）。这会让 P5 审计/时间线在“刷新后”缺 user 原文；SE-5 已用 `GET tasks/{id}.input_text` 扇出归并做前端兜底，但这不是统一日志。
4. **重放幂等不完整**：
   - `java_callback._request` 每次逻辑回调生成**随机 UUID request_id**；persist 节点因崩溃重跑会生成新的 request_id，assistant 消息可能重复落库（事件日志不能把“事件唯一”误当成“业务行唯一”）。
   - `_report_task_step` 不带 request_id，Java 侧对 `task_steps` 是按 `(task_id, step_order)` 应用层 upsert；重复/迟到步骤会覆盖，历史不可见。
   - `task_events` 现有行没有幂等键，无法安全重放。
5. **审计/评测无数据面**：G3 P1-P8 需要完成率、步数、返工、介入、假完成、token、clarify/steer 序列；现状只能从多张表 + 前端状态拼，且部分语义只存在于 WS/内存，无法稳定复算。
6. **恢复歧义**：进程在“工具已执行、结果未回传/未入 checkpoint”之间崩溃时，重启后既不能确定副作用是否发生，也没有证据决定是否重试；现有 checkpoint 只保存图状态，不保存“副作用发生过”的外部事实。

### 1.3 设计边界（与 D58/SE-5/6/7 的关系）

- D58 冻结的是 **SE 会话体验**的“零新 WS 事件/零新 DB 列”；AG-6 若要新增事件列/表，属于**新的 L1 变更**，必须走 AG-ARCH，**不能**把它说成 D58 的自动延伸。
- 本文不改 `contracts/ws/events.md`、`ws_events.py`、`tasks.status` 枚举、SE-5 双仓、clarify/steer Redis 键、`orchestrator._task_thread_id`；只在**追加**方向上设计。
- 事件日志**不是**任务状态机：它不定义新的任务状态、不驱动任务推进、不替代 `tasks/task_runs`；它只记录“发生过什么”并提供只读投影。

---

## 2. 事件分类与 schema

### 2.1 设计原则

1. **证据而非状态**：事件记录事实（谁在何时做了什么/看到了什么），不定义状态迁移；状态迁移仍由 `tasks.status` / LangGraph 图决定。
2. **引用而非正文**：消息正文、工具结果正文、产出文件正文分别留在 `conversation_logs`、`tool_result_events`、`outputs`；事件只存 `*_id`、长度、摘要、哈希。只有在“没有别的持久载体”时才允许受限副本（见 §2.5）。
3. **一个 canonical 日志**：不新建第二张“事件表”与 `task_events` 并行；`tool_result_events` 是正文账本，不是第二日志。
4. **snake_case**：事件类型与 payload 字段一律 snake_case（与 R11/Java Jackson 全局策略一致）；Java 类内部 camelCase 只在代码层。
5. **只追加**：不 UPDATE/DELETE（保留期归档/匿名化除外）；纠正用新事件，不改旧事件。
6. **schema_version**：payload 结构随版本演进；消费者忽略未知字段，遇到未知主版本拒绝而不是猜。

### 2.2 Canonical envelope（DB 列 ↔ JSON 字段）

事件在存储层的列（`task_events` 增列提议，详见 §4.4）：

| 字段 | DB 列/类型 | 必填 | 说明 |
|---|---|---|---|
| `event_id` | `VARCHAR(64)` | 是 | 幂等键；`evt-` + sha256 前 32 hex；同一次逻辑事件重试必须恒等 |
| `seq` | `stream_seq BIGINT` | 是 | Java 在 ingest 时分配；**每个 stream 严格递增**；不要求连续 |
| `stream_id` | `VARCHAR(96)` | 是 | `session:{session_id}` / `task:{task_id}`；见 §3.1 |
| `type` | `event_type VARCHAR(48)` | 是 | 事件类型，见 §2.3；现有 `VARCHAR(32)` 建议加宽 |
| `actor` | `actor VARCHAR(32)` | 是 | `user` / `agent` / `python` / `java` / `system` / `scheduler` / `watchdog` |
| `timestamp` | `occurred_at DATETIME(3)` + `created_at` | 是 | `occurred_at` 为产生方时间（展示/延迟）；`created_at` 为 ingest 时间；排序一律用 `seq` |
| `payload` | `payload JSON` | 是 | 类型专属字段；≤16KB；禁止密钥；见 §2.4/§2.5 |
| `schema_version` | `SMALLINT` | 是 | 新事件从 1 起；回填旧数据为 0 |
| `correlation_id` | `VARCHAR(64)` | 否 | 逻辑操作关联：run_id / request_id / card_id / client_message_id；跨事件串联 |
| `task_id` | 现有 `task_id BIGINT` | 是 | 保持现有 NOT NULL；所有 canonical 事件必须 task-scoped（见 §10 决策） |
| `run_id` | 现有 `run_id CHAR(36)` | 否 | run 生命周期/工具/验证/使用量事件必填；Java 可从回调体或 `tasks.current_run_id` 取 |
| `session_id` | 新增 `VARCHAR(64)` | 否 | 会话流主键；legacy task 为空 |
| `user_id` / `agent_id` | 新增 `BIGINT UNSIGNED` | 否 | ACL/归属；Java 从 tasks 反查并校验，不采信回调自报 |
| `id` | 现有 `BIGINT AUTO_INCREMENT` | 是 | 全局插入序（仅供运维/排查；**不是** per-stream 序） |
| `created_at` | 现有 `DATETIME` | 是 | ingest 时间；保留现有语义 |

API 暴露时使用 `seq` 作为字段名（映射 `stream_seq`），避免把 DB 列名泄漏到契约。

**设计示意（未实测）**：

```json
{
  "event_id": "evt-3f0c9a7d2b6e4c1a8f5d0e7b9c2a4f61",
  "stream_id": "session:3bf293d1-167b-469d-8ce0-04ae35889cb5",
  "seq": 42,
  "type": "verification_result",
  "schema_version": 1,
  "actor": "python",
  "occurred_at": "2026-11-22T10:30:05.123+08:00",
  "correlation_id": "run-7b1e...",
  "task_id": 42,
  "run_id": "7b1e...",
  "session_id": "3bf293d1-167b-469d-8ce0-04ae35889cb5",
  "user_id": 1,
  "agent_id": 3,
  "payload": {
    "step_order": 3,
    "tool": "file_write",
    "tool_call_id": "call_abc",
    "mode": "write",
    "probe_label": "read_back",
    "status": "verified",
    "reason_code": "readback_ok",
    "evidence": {
      "path_digest": "sha256:...",
      "expected_size": 1234,
      "actual_size": 1234,
      "sha256_prefix": "9f2c..."
    },
    "duration_ms": 12
  }
}
```

### 2.3 事件分类与生产者

**生产者分工**（关键设计）：凡是**已有业务表写入**的事件，由 Java 在**同一事务**内产生，带业务行 id；凡是没有业务行的语义事件，由 Python 经 callback 产生。这样避免 Python/Java 各写一半、也避免“事件比业务行早/晚”的不一致。

| 分类 | 事件类型 | 生产者 | payload 必填字段（摘要） | 业务引用/真源 |
|---|---|---|---|---|
| **session** | `session_opened` | Java | `session_id, agent_id, workspace_digest, first_task_id` | `sessions` |
| **task** | `task_created` | Java | `task_id, session_id, agent_id, command_mode, input_type, origin, idempotency_key_hash, round` | `tasks` |
| | `task_dispatched` | Java | `task_id, run_id, attempt_no` | `task_runs` |
| | `task_queued` | Java | `task_id, reason`（`no_slot`/`retry`） | `task_events` 既有 `queued` |
| | `task_status_changed` | Java | `task_id, run_id, to_status, report_status, budget_exceeded, summary_code` | `tasks`（`request_id` 同时用于 callback_dedup 与 event_id） |
| | `task_retried` | Java | `task_id, retry_count, from_status` | `tasks` |
| | `task_cancelled` | Java | `task_id, run_id, reason_code` | `tasks` |
| | `task_soft_deleted` | Java | `task_id, reason_code` | `tasks.is_deleted` |
| | `task_step_started` | Java | `task_id, run_id, step_order, total_steps, description_chars, tool, step_type, parent_step_id, tags_digest` | `task_steps` |
| | `task_step_finished` | Java | `task_id, run_id, step_order, status, duration_ms, output_chars, output_sha256` | `task_steps` |
| | `plan_requested` | Java | `task_id, plan_hash, step_count` | `tasks.plan_steps` |
| | `plan_confirmed` | Java | `task_id, plan_hash, confirmed_by` | `/confirm` |
| | `mandate_revoked` / `mandate_reissued` / `revoked_converged` / `report_rejected` / `slot_reclaimed` | Java | 沿用现有 payload 语义 + 新增 envelope | `task_events` 既有行 |
| **message** | `message_user_submitted` | Java | `message_id?（未落库时 null）, session_id, task_id, content_chars, content_sha256, content_origin, input_type, round` | `conversation_logs` 或 `tasks.input_text` |
| | `message_assistant_committed` | Java | `message_id, session_id, task_id, run_id, content_chars, content_sha256, metadata_keys` | `conversation_logs` |
| | `message_ws_only` | Python | `message_kind`（`clarify_card`/`plan_review`）, `task_id, content_chars, content_sha256, metadata_schema` | WS；无业务行（说明见 §2.5） |
| | `notification_sent` | Java | `notification_id, notification_type, task_id, title_chars` | `notifications` |
| **tool_call** | `tool_call_started` | Python | `task_id, run_id, step_order, tool, tool_call_id, args_digest, args_chars, arg_keys, risk` | 无业务行（执行前） |
| | `tool_call_blocked` | Python | `task_id, run_id, step_order, tool, tool_call_id, reason_code`（`permission_denied`/`timeout`/`invalid_args`） | 无业务行 |
| **tool_result** | `tool_result_recorded` | Java | `task_id, run_id, step_order, tool, tool_call_id, status, message_chars, content_chars, content_sha256, ledger_id, ledger_truncated, source_truncated, duration_ms` | `tool_result_events` |
| **permission** | `permission_requested` | Python | `task_id, run_id, request_id, tool, risk, args_digest, expires_in, reason_code` | 无业务行 |
| | `permission_decided` | Python | `task_id, request_id, decision`（`allow_once`/`allow_task`/`deny`）, `decided_by`（`user`/`system`）, `latency_ms` | 无业务行 |
| **clarify** | `clarify_requested` | Python | `task_id, run_id, card_id, round, slots, questions_count, questions`（受限副本，见 §2.5）, `allow_other, default_if_skipped_keys, resume_token_hash, criteria_digest` | 无业务行（WS-only 卡） |
| | `clarify_resumed` | Python | `task_id, card_id, resume_token_hash, decision_kind`（`answer`/`skip`/`other`）, `answers`（受限副本）, `assumption_note?`, `slot_keys, new_intents_count, card_version` | 无业务行 |
| | `clarify_degraded` | Python | `task_id, card_id, round, reason_code`（`round_limit`） | 无业务行 |
| **steer** | `steer_submitted` | Python | `task_id, run_id, client_message_id, queue_id, version, text_chars, text_sha256, accepted, pending, reason_code, at_step` | 无业务行（受理结果） |
| | `steer_applied` | Python | `task_id, run_id, queue_id, client_message_id, at_step, latency_ms` | 无业务行；对应 user 消息由 Java 落库并带 `steered` metadata |
| | `steer_dropped` | Python | `task_id, run_id, queue_id, reason_code`（`run_end`） | 无业务行 |
| | `steer_rejected` | Python | `task_id, client_message_id, reason_code`（`max_steer`/`not_running`） | 无业务行 |
| **verification** | `verification_result` | Python | `task_id, run_id, step_order, tool, tool_call_id, mode, probe_label, status`（`verified`/`failed`/`unverified`/`skipped`）, `reason_code, evidence, duration_ms` | 无业务行（当前只在内存） |
| | `completion_decided` | Python | `task_id, run_id, completed, blockers_count, blocker_tools, summary_code` | `verify.decide_completion` 结果 |
| **artifact** | `artifact_created` | Java | `task_id, output_id, file_name, file_type, file_size, path_digest` | `outputs` |
| **run** | `run_started` / `run_ended`（状态报告见 `task_status_changed`） | Java | `task_id, run_id, attempt_no, status/ended_reason, duration_ms` | `task_runs` |
| | `run_restarted` | Java（watchdog） | `task_id, run_id, from_state, reason_code`（`heartbeat_timeout`） | `task_runs` |
| | `run_recovered` | Python | `task_id, run_id, divergences, resumed_from_checkpoint` | 恢复对账（见 §6） |
| **checkpoint** | `checkpoint_saved` | Python | `task_id, run_id, thread_id, checkpoint_id?, node, interrupted` | `checkpoints.sqlite` |
| | `checkpoint_resumed` | Python | `task_id, run_id, thread_id, checkpoint_id?, resume_kind`（`plan`/`clarify`/`permission`） | 同上 |
| **error** | `error_raised` | Python | `task_id, run_id, phase, error_code, error_class, message_chars, message_sha256, retryable` | 无业务行（摘要）；Java 侧错误走既有 `report_rejected`/`run_restarted` |
| **usage** | `cost_summarized` | Java | `task_id, run_id, input_tokens, output_tokens, llm_calls, is_estimated, duration_ms` | `llm_usage`（明细成本真源） |

> 说明：
> - `task_events` 现有的 `created/dispatched/queued/run_started/reported/run_ended/report_rejected/mandate_revoked/mandate_reissued/revoked_converged/slot_reclaimed` **保留原 event_type 字符串**，只加 envelope 列；不要重命名，避免破坏 `TaskDispatchQueueScanner` 的 `event_type='queued'/'dispatched'` 查询。
> - **与现有 event_type 的重叠映射**：本文目录中的 `task_created/task_dispatched/task_queued/task_status_changed` 是**语义名**，实现时分别映射到 legacy 字符串 `created/dispatched/queued/reported`，**不得双写两套名称**；`run_started/run_ended/report_rejected/mandate_*/revoked_converged/slot_reclaimed` 直接沿用原名。新语义（`session_opened`、`message_*`、`tool_*`、`permission_*`、`clarify_*`、`steer_*`、`verification_*`、`completion_decided`、`artifact_created`、`checkpoint_*`、`error_raised`、`cost_summarized`、`run_restarted`、`run_recovered`、`task_step_*`、`plan_*`、`notification_sent`、`task_retried`、`task_cancelled`、`task_soft_deleted`）才使用新字符串。`reported` 一条事件同时承载“状态报告/状态变化”，不要再发 `task_status_changed` 造成双计数。
> - `message_ws_only` 只记录**语义性** WS-only 消息（clarify 卡、plan_review 摘要），不记录流式 token/每个中间 assistant 气泡；后者由 `conversation_message` 实时消费，不进入审计日志。
> - `cost_summarized` 是可选聚合事件；成本明细仍以 `llm_usage` 为准，避免每个 LLM 调用都双写。

### 2.4 payload 规则

1. **必填键**：每类事件在 canonical registry 中有 JSON Schema；`payload` 校验失败 → Java 拒绝并返回 `40001`（不落半条）。
2. **大小上限**：单事件 payload ≤16KB（UTF-8）；批量 ≤256KB；超限拒绝，不静默截断。正文/大结果走 `tool_result_events` / `outputs`。
3. **禁止字段**（任何 payload 都不允许）：API Key、JWT、`X-Internal-Key`、密码、Cookie、完整 `.env` 值、完整命令行、完整消息正文（除 §2.5 的受限副本）、完整文件绝对路径、完整堆栈。
4. **建议字段**：`*_chars`（长度）、`*_sha256`（哈希）、`*_digest`（规范化摘要）、`*_id`（业务行 id）、`reason_code`（稳定枚举，非自由文本）、`latency_ms` / `duration_ms`。
5. **自由文本**：`reason`/`message` 只允许**短摘要**（≤200 字，经脱敏）；完整错误/正文用引用。
6. **未知字段**：ingest 保留但不投影；消费者按 `schema_version` 读取已知键。

### 2.5 敏感度分级与 ACL

| 级别 | 内容 | 存放规则 | 示例 |
|---|---|---|---|
| `public` | id、枚举、计数、耗时、哈希 | 可进事件 payload / OTel | `task_id`、`step_order`、`status`、`duration_ms` |
| `conversation` | 用户/助手正文、clarify 问题/答案、steer 文本 | **优先引用** `conversation_logs` / `tasks.input_text`；只有在没有别的持久载体时才允许**受限副本**（≤2KB，`sensitivity=conversation`，ACL 继承 task 所有者，不进 OTel） | clarify Q&A、follow-up user 文本 |
| `secret` | Key、Token、密码、内部密钥 | **永不进事件日志**；上游已在 `java_callback` / `sandbox_guard` 做过滤，事件层再做一次正则/键名拒绝 | `sk-*`、`Bearer *`、`api_key`、`password` |

澄清 Q&A 的现状：`clarify.py:_emit` 只发 WS，未调用 Java callback（现采）；因此 `conversation_logs` 里没有澄清卡/Q&A。本文的取舍是：**`clarify_requested/resumed/degraded` 的 payload 允许携带受限的问题/答案副本**（`sensitivity=conversation`），用于 P2/P5 审计；同时建议 G-A2 把澄清卡作为一条可持久化的 assistant 消息处理（见 §10 决策 D7），届时事件改为引用 `message_id`。

**副本上限**：`sensitivity=conversation` 的受限副本 ≤2KB；超过上限时**不截断冒充完整正文**——只存 `*_chars` / `*_sha256` / `content_complete=false`，由 P5 标 `evidence_incomplete`，不得当作可还原证据。

### 2.6 schema_version 与兼容

- `schema_version=0`：回填的 legacy 事件（来自 `task_events`/`conversation_logs`/`task_steps`/`tool_result_events`/`outputs`/`llm_usage`）。
- `schema_version=1`：本文定义的 canonical 事件。
- 新增可选字段 → 不升主版本；删除/改语义/改必填 → 升主版本，消费者拒绝未知主版本并告警。
- 事件类型 registry 建议放在 `contracts/events/`（新 L1 契约文件，待 AG-ARCH 批准）；在批准前，本文 §2.3 是 L2 设计源，不得被实现卡私自扩展。

---

## 3. 顺序与幂等

### 3.1 Stream 模型

| stream_id | 何时使用 | 排序含义 |
|---|---|---|
| `session:{session_id}` | 有会话的任务/消息/工具/clarify/steer/run（绝大多数） | 同一会话内所有事件的总序；任务卡按 `task_id` 过滤 |
| `task:{task_id}` | `session_id` 为空（legacy/独立任务） | 该任务内总序 |
| `system`（不使用） | 运维健康事件走 `system_logs`，不进 canonical 事件日志 | canonical 事件必须 task-scoped |

- **一个事件只进一个 stream**；需要跨任务/跨会话关联时用 `correlation_id`，不复制事件。
- `stream_id` 由 **Java** 根据 `task_id`/`session_id` 推导并校验，**不采信 Python 自报**；`session_id` 必须属于该 `task_id` 的 `tasks.session_id`。
- 任务卡/抽屉投影按 `task_id` 过滤同一 stream；会话时间线按 stream 全量。

### 3.2 per-stream seq 分配

**结论：Java 在 ingest 事务内分配；不依赖任何客户端时间/随机数。**

- 新增计数器表（L1 提议）：
  ```sql
  CREATE TABLE task_event_streams (
    stream_id   VARCHAR(96) NOT NULL,
    next_seq    BIGINT      NOT NULL DEFAULT 0,
    updated_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (stream_id)
  );
  ```
- 分配算法（Java，单事务）：
  1. `SELECT next_seq FROM task_event_streams WHERE stream_id=? FOR UPDATE`；不存在则 `INSERT ... (stream_id, 1)` 并取 1。
  2. `next_seq += 1`；写入事件 `stream_seq=next_seq`。
  3. 同一事务提交。
- **为什么用行锁计数器而不是 `MAX(seq)+1`**：`MAX` 在 RR 隔离下会产生间隙锁/死锁；计数器行锁把同一 stream 的写入串行化，且保证“先拿到较小 seq 的事务先提交”，读者不会看到 seq=6 已提交而 seq=5 尚未提交的“漏行”窗口。
- **为什么不用全局 `id` 当 seq**：全局 id 是跨 stream 的，虽然 per-stream 子序列也单调，但无法保证“同一 stream 的 commit 顺序 = seq 顺序”；计数器行锁可以。
- **首次创建竞态**：`task_event_streams` 无行时，两个并发 append 可能同时尝试插入；用 `INSERT ... ON DUPLICATE KEY UPDATE` 或捕获重复键后重试 `SELECT ... FOR UPDATE`，不能把“首次插入失败”当事件失败。
- 跨会话并行：不同 `stream_id` 行锁互不阻塞；同一会话按用户操作天然串行，吞吐足够。

### 3.3 event_id 与幂等键

- 格式：`evt-` + `sha256(producer|event_type|semantic_key)` 前 32 hex（36 字符）。`stream_id` 不参与哈希，避免生产方/Java 对 stream 推导不一致导致重复；`semantic_key` 本身已含全局唯一 id（task_id/run_id/request_id 等）。
- `producer` 取 `java` / `python`（与 §2.3 生产者分工一致）；同一事件类型只允许一个生产者，避免同一语义出现两个 event_id。
- `semantic_key` 必须**跨重试/重放稳定**；不得包含随机数、当前时间、payload 的未规范化序列化。
- 约定：

| 事件 | semantic_key | 说明 |
|---|---|---|
| `task_created`（legacy `created`） | `task:{task_id}:created` | 一任务一次 |
| `task_dispatched`（legacy `dispatched`） | `task:{task_id}:run:{run_id}:dispatched` | run 唯一 |
| `task_queued`（legacy `queued`） | `task:{task_id}:queued:{attempt_no}:{reason}` | 每次尝试/原因一次 |
| `task_status_changed`（legacy `reported`） | `callback:task_status:{request_id}` | 同一次回调重试只记一次；新的 request_id 是新的报告（历史保留） |
| `task_retried` | `task:{task_id}:retried:{retry_count}` | 每次重试一次 |
| `task_cancelled` | `task:{task_id}:run:{run_id}:cancelled` | 一次 |
| `task_soft_deleted` | `task:{task_id}:soft_deleted` | 一次 |
| `task_step_started/finished` | `task:{task_id}:run:{run_id}:step:{step_order}:{status}` | 同 run 同一步同状态只记一次；`run_id` 由 Java 从回调/`tasks.current_run_id` 取 |
| `message_user_submitted` | `message:user:{task_id}:{message_id}`；未落库时 `message:user:{task_id}:{input_event_id}` | 有行 id 用行 id；未落库时 Java 每次受理生成内部 `input_event_id`，同一受理重试复用 |
| `message_assistant_committed` | `callback:conversations:{request_id}` | **前提**：G-A2 把 conversation callback 的 request_id 改为确定性（G-A2 前置，非 D1-D9） |
| `message_ws_only` | `message:ws:{task_id}:{message_kind}:{content_sha256}` | 只记语义性 WS-only 消息 |
| `notification_sent` | `notification:{notification_id}` | 通知行唯一 |
| `tool_result_recorded` | `tool_result:{task_id}:{run_id}:{step_order}:{tool_call_id}` | 与 `tool_result_events` 唯一键一致 |
| `tool_call_blocked` | `tool_call:{task_id}:{run_id}:{step_order}:{tool_call_id}:blocked` | 一次工具调用一次 |
| `permission_requested` | `permission:{task_id}:{request_id}:requested` | request_id 由 Python 生成 |
| `permission_decided` | `permission:{task_id}:{request_id}:decided` | 一次请求一次决定 |
| `clarify_requested` | `clarify:{task_id}:{card_id}:requested` | card_id 确定性 |
| `clarify_resumed` | `clarify:{task_id}:{card_id}:resumed:{resume_token_hash}:{decision_hash}` | 同 token 同决定重复提交只记一次 |
| `clarify_degraded` | `clarify:{task_id}:{card_id}:degraded` | 一轮一次 |
| `steer_submitted` | `steer:{task_id}:{client_message_id}:submitted` | client_message_id 是现有幂等键 |
| `steer_applied` | `steer:{task_id}:{queue_id}:applied:{at_step}` | queue_id + 实际步 |
| `steer_dropped/rejected` | `steer:{task_id}:{queue_id}:dropped` / `steer:{task_id}:{client_message_id}:rejected:{reason_code}` | 一次终态一次 |
| `verification_result` | `verify:{task_id}:{run_id}:{step_order}:{tool_call_id}:{mode}` | 一次工具执行一次 |
| `completion_decided` | `completion:{task_id}:{run_id}` | 一次 run 一次 |
| `artifact_created` | `artifact:{output_id}` | output 唯一 |
| `run_started/ended` | `task:{task_id}:run:{run_id}:started/ended` | run 唯一 |
| `run_restarted` | `task:{task_id}:run:{run_id}:restarted` | watchdog 一次 |
| `run_recovered` | `task:{task_id}:run:{run_id}:recovered:{recovery_id}` | 一次恢复一次（recovery_id 由恢复流程生成） |
| `plan_requested/confirmed` | `plan:{task_id}:{plan_hash}:requested/confirmed` | plan 内容哈希 |
| `session_opened` | `session:{session_id}:opened` | 会话一次 |
| `cost_summarized` | `task:{task_id}:run:{run_id}:cost_summarized` | 一次 run 一次（可选） |
| `checkpoint_saved/resumed` | `checkpoint:{thread_id}:{checkpoint_id}:{kind}`；无 checkpoint_id 时 `checkpoint:{thread_id}:{node}:{seq_hint}` | 见 §10 D8 |
| `error_raised` | `error:{task_id}:{run_id}:{phase}:{error_class}:{message_sha256}` | 同错同消息一次 |
| `report_rejected` | `task:{task_id}:report_rejected:{run_id}:{reason}:{requested_status}:{current_status}` | 同一次拒绝只记一次；状态变化后的再次拒绝是新事件 |
| `mandate_* / revoked_converged / slot_reclaimed` | 使用既有业务主键（mandate_id / instance_id / run_id）组合 | 不得用随机数/当前时间 |

> 未列出的 legacy 事件一律用“既有业务主键 + 稳定状态组合”作为 `semantic_key`；禁止随机数/时间戳。

- **哈希输入**：计算 `event_id` 时使用**实际落库的 event_type 字符串**（例如 legacy 映射后的 `created`/`reported`），不是本文表中的语义名；`semantic_key` 必须按 UTF-8 规范化；`stream_id` 不参与哈希（见上）。
- **冲突策略**：`event_id` 已存在 → 视为重复，返回已存在的 `(stream_id, seq)`，不重复写；若同一 event_id 的 payload 与已存不同，记 `event_conflict` 告警并保留首条（生产方不得在重试时改变 payload）。**同事务关键事件**遇到重复键时，`EventLogService` 必须捕获 `DuplicateKeyException`、读回已有行并按成功处理，**不得因此回滚业务事务**；只有内容冲突才告警。
- **业务行幂等 ≠ 事件幂等**：即使事件幂等，底层业务写入仍必须有自己的幂等键（`callback_dedup` / `tool_result_events` 唯一键 / SE-6/7 Redis 键）。事件日志**不会**替业务表去重。

### 3.4 乱序、重复、迟到

- **ingest 端**：Effect 队列重放/网络重试可能让事件晚到；Java 按到达顺序分配 seq，所以**迟到事件获得更大的 seq**。这是有意的：`seq` 表示“进入权威日志的顺序”，不是“墙上时钟顺序”。
- **消费端**：
  1. 先按 `event_id` 去重（持久化 `seen` 或投影快照里的 id 集合）。
  2. 再按 `seq` 单调应用；`seq <= last_applied_seq` 的事件丢弃（幂等）。
  3. 再按业务单调规则：任务卡 `step_order` 回退丢弃、终态后非终态迟到丢弃、clarify 终态后 `awaiting_input` 迟到只补 assumption（与 SE-6F 一致）、steer `version` 回退丢弃（与 SE-7F 一致）。
- **投影重建**：从 0 或快照 `through_seq` 顺序 replay，不依赖 WS 到达顺序；重复事件因 `event_id`/`seq` 被吸收。
- **缺口**：允许 seq 不连续（不同 stream 的 id 交错、重复事件未占用 seq、事务回滚）。消费者不得假设连续。
- **批量上报**：`POST /callback/events` 按数组顺序逐事件处理；每个事件独立事务/独立 seq；允许部分成功（响应列出 `accepted/duplicates/rejected`）；重试整个批次安全（`event_id` 去重）。批次不提供跨事件原子性，生产方不得依赖“整批成功”。

### 3.5 跨进程并发

| 场景 | 机制 |
|---|---|
| Java 多实例同时写同一 session | `task_event_streams` 行锁串行化；`(stream_id, stream_seq)` 唯一键兜底 |
| Python 多协程/多 Effect worker 发同一事件 | `event_id` 唯一键 + Effect 队列同 key 重试复用同一 body；Java 只落一次 |
| Python 多进程 | 不承诺事件写跨进程顺序；以 Java ingest 顺序为准；steer 缓冲仍是进程态（D51），不因事件日志改变 |
| Java 与 Python 同时产生同一语义事件 | 生产者分工表（§2.3）避免重复：业务行事件只由 Java 发；无行业务事件只由 Python 发 |

### 3.6 时钟与顺序

- `occurred_at`：产生方时间，允许偏差/乱序；只用于展示、延迟计算、时钟偏差告警，**不用于排序**。
- `created_at`：Java ingest 时间（DB 时钟）；与 `seq` 同源（同一事务），可作粗粒度时间索引。
- 排序唯一依据：`(stream_id, seq)`。
- 跨机器：Java/MySQL 时钟为准；Python 侧 `occurred_at` 带 offset，Java 归一化到 DB 时区存储；不做“客户端时间越大越新”的判断。
- 已知偏差：`task_runs` 心跳/看门狗已采用服务端 `NOW()`（P5/R4），事件日志沿用同一原则。

---

## 4. 存储选型

### 4.1 候选比较

| 维度 | A. Java MySQL 事件表（升级 `task_events`） | B. Python SQLite 事件库 | C. 双写（Java + SQLite） |
|---|---|---|---|
| 一致性 | 与业务写入同事务；Java 唯一写者；强一致 | 与 Java 业务写入跨进程，需 outbox/对账；最终一致 | 两套真源，冲突/重复/漂移；最难一致 |
| 恢复 | MySQL 备份/PITR；多实例可读；重启不丢 | 单机文件；备份/迁移另做；多实例不可见 | 两套恢复语义；恢复顺序复杂 |
| 部署 | 无新服务；沿用 MySQL/迁移脚本 | 无新服务，但每台 Python 主机一份；容器/多机难 | 两套部署 + 同步 |
| 查询 | SQL/索引/聚合；Java REST 可查 | 仅 Python 本地；Java/前端不可查 | 查询要合并两源 |
| 迁移 | `schema.sql` + `migrations/` + dev.ps1 | 无 schema 治理；版本漂移 | 两套 schema + 双迁移 |
| 成本 | 写放大/索引/存储；可分区/归档 | 本地写快、存储便宜；但运维/审计成本高 | 双倍存储 + 同步复杂度 |
| 边界 | 符合“业务表只有 Java 能写”；Python 经 callback | 违反业务写边界（Python 直写审计真源） | 违反单写者原则 |
| 结论 | **选定** | 放弃（仅保留 checkpoint/传输） | 放弃（仅允许迁移期影子读） |

### 4.2 唯一结论

**选定 A：Java MySQL 的 `task_events` 升级为 canonical 事件日志；不新建第二张事件表；`tool_result_events` 作为正文账本；Python 的 SQLite 只保留 `checkpoints.sqlite`（执行状态）与 `effects.sqlite`（传输 outbox）。**

理由：

1. **单写者/单真源**：与现有“业务表只有 Java 能写”一致；避免 `agent_events` + `task_events` 两张日志并行造成第二真源。
2. **现有基础**：`task_events` 已是只追加审计表，且 `TaskDispatchQueueScanner` 已把它当 `queued/dispatched` 的排队真源；升级它是顺延，不是另起炉灶。
3. **事务一致性**：Java 可在任务状态/步骤/消息/工具结果/产出的同一事务内写事件；崩溃时两者一起回滚，不会出现“业务成功但事件缺失”或反之。
4. **恢复/查询/备份**：MySQL 的备份、PITR、SQL 聚合、跨实例读取都是现成的；G3 评测与审计可直接查。
5. **不破坏现有 WS/Java**：只加列/加索引/加计数器表/加回调端点；不改 12 WS 事件、不改任务状态枚举、不改 SE-5/6/7 的 Redis 键与端点。

### 4.3 放弃理由（明确）

- **B. Python SQLite**：作为 canonical 会形成“Java 业务库 + Python 审计库”两套真源；Java/前端不可查，备份/保留/ACL 另做，多实例不可见；且与现有 `effects.sqlite` 的传输职责混淆。**只保留**：`checkpoints.sqlite` 存 LangGraph checkpoint，`effects.sqlite` 存待发送回调；二者都不是事件真源。
- **C. 双写**：两套日志的写入时序/失败语义不同，任何一边失败都会产生“哪边是真的”的问题；对账/修复成本高于收益。**只允许**迁移期的**只读影子比对**（从事件日志重建投影，与业务表比对），不允许双 canonical。
- **新表 `agent_events`**：如果 AG-ARCH 认为 `task_events` 语义不适合扩展，可改为新表；但本文不推荐——那会立刻产生“两张只追加日志 + 桥接”的第二真源风险。若必须新表，必须把 `task_events` 定义为**派生的 legacy 投影**并停止新语义写入，且走同样的 L1 审批。

### 4.4 L1 DDL 提议（未实施）

> 以下是**设计提议**，不是已执行迁移；不得在本卡落地。实施由 G-A2 在 AG-ARCH 批准后写 `database/migrations/2026-11-__agent_event_log.sql` 并同步 `schema.sql`。

```sql
-- 1) task_events 增列（全部可空/有默认，向后兼容；现有 INSERT 不写新列也能工作）
ALTER TABLE task_events
  ADD COLUMN event_id       VARCHAR(64)  NULL COMMENT '幂等键 evt-<sha256前32hex>',
  ADD COLUMN stream_id      VARCHAR(96)  NULL COMMENT 'session:{id} / task:{id}',
  ADD COLUMN stream_seq     BIGINT       NULL COMMENT 'Java ingest 分配的 per-stream 序',
  ADD COLUMN session_id     VARCHAR(64)  NULL COMMENT '会话流；legacy 为空',
  ADD COLUMN user_id        BIGINT UNSIGNED NULL COMMENT '归属用户（Java 反查，不采信回调自报）',
  ADD COLUMN agent_id       BIGINT UNSIGNED NULL COMMENT '执行 Agent',
  ADD COLUMN correlation_id VARCHAR(64)  NULL COMMENT 'run_id/request_id/card_id/client_message_id',
  ADD COLUMN schema_version SMALLINT     NOT NULL DEFAULT 0 COMMENT '0=legacy/旧 INSERT，1=canonical v1（EventLogService 显式写）',
  ADD COLUMN occurred_at    DATETIME(3)  NULL COMMENT '产生方时间；排序仍用 stream_seq';

ALTER TABLE task_events
  MODIFY COLUMN event_type VARCHAR(48) NOT NULL COMMENT '事件类型（原 32 加宽）';

-- 2) per-stream 计数器（不是日志；只做 seq 分配）
CREATE TABLE task_event_streams (
  stream_id  VARCHAR(96) NOT NULL,
  next_seq   BIGINT      NOT NULL DEFAULT 0,
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (stream_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='事件流序号分配器';

-- 3) 索引（回填完成后再加唯一约束，见 §9 迁移顺序）
-- ALTER TABLE task_events ADD UNIQUE KEY uk_task_events_event_id (event_id);
-- ALTER TABLE task_events ADD UNIQUE KEY uk_task_events_stream_seq (stream_id, stream_seq);
-- ALTER TABLE task_events ADD KEY idx_task_events_session (session_id, stream_seq);
-- ALTER TABLE task_events ADD KEY idx_task_events_run (run_id, stream_seq);
-- ALTER TABLE task_events ADD KEY idx_task_events_corr (correlation_id);
```

约束：

- `task_id` 保持 NOT NULL；canonical 事件必须 task-scoped。session 管理（改名/删除）与 eval manifest 不进本表（见 §10 D2）。
- `event_id/stream_id/stream_seq` 在回填后设为 NOT NULL；在代码全部走 `EventLogService` 后再加唯一键，避免旧 INSERT 失败。
- `tool_result_events` 不动；事件通过 `ledger_id` 引用。
- 迁移使用 `ALGORITHM=INPLACE, LOCK=NONE`（MySQL 8 支持时）；否则安排维护窗口。

### 4.5 契约影响与三处同改

| 处 | 变更 | 说明 |
|---|---|---|
| `database/schema.sql` + `database/migrations/...` | 上述 ALTER/CREATE + 回填 | L1；AG-ARCH 批准 |
| `contracts/openapi/java-api.yaml` | 新增 `POST /api/v1/callback/events`（批量 append，X-Internal-Key）；新增只读 `GET /api/v1/sessions/{session_id}/events`、`GET /api/v1/tasks/{task_id}/events`（用户 JWT，owner-only） | L1；字段 snake_case；错误码复用现有族 |
| `contracts/openapi/python-internal.yaml` | **默认零改动** | 事件方向是 Python→Java callback，不是 Java→Python；模板要求的“三处同改”在本设计中的第三处实际是 Python callback schema（见下行）。若 AG-ARCH 要求 Python 评测器直接回读事件，可新增 `GET /api/v1/internal/events/export`（python-internal），**本设计不把它作为默认路径**；此偏离需 G-A1 明确批准 |
| `ai-python/app/schemas/callback.py` + `app/services/java_callback.py` | 新增事件上报 DTO/方法 | 非 L1；与 java-api 同步 |
| ADR | 建议新增决策（编号由 SE-0/AG-ARCH 分配，暂称 D59“实时事件日志与投影”） | 记录单写者/表选择/保留/失败语义 |

**AG-ARCH 批准路径**：

1. G-A1 评审本文 §4.4/§4.5/§10 决策清单；
2. 批准 DDL 与 callback/read 契约；
3. 分配 ADR 决策号并同步 `contracts/**`；
4. G-A2 实施迁移 + Java `EventLogService` + Python producer；
5. G-A3 真后端验证 + G3 评测。

### 4.6 为什么不是 `tool_result_events` / 不是新表

- `tool_result_events` 是**正文账本**：一行一次工具执行、`MEDIUMTEXT content`、唯一键 `(task_id, run_id, step_order, tool_call_id)`；把它当事件日志会让“证据”和“正文”耦合，且无法承载消息/权限/clarify/run 等事件。保留为正文引用目标。
- 新表 `agent_events`：会造成两张日志；除非把 `task_events` 冻结为 legacy 投影，否则违反“不造第二真源”。本文选择升级 `task_events`，把“第二张表”的风险降到最低。

---

## 5. 投影

### 5.1 投影原则

1. **只读**：投影输出不写回 `tasks/task_steps/conversation_logs/...`，也不改 WS；需要“修正”只能追加新事件。
2. **可重建**：从 `seq=0` 或某个快照 `through_seq` 重放全部事件即可得到同一结果；不依赖 WS 到达顺序/进程内状态。
3. **幂等**：重复事件按 `event_id` 丢弃；低 `seq` 事件丢弃；业务单调规则见 §5.3。
4. **版本化**：投影带 `projection_version`；事件 `schema_version` 变化时重建。
5. **当前态真源不变**：`tasks/task_runs/task_steps/...` 是当前态权威；投影与它们不一致时，**业务表赢**，事件日志只记录差异供排查。
6. **不新增实时通道**：投影不通过 WS 推送；需要时走 REST 拉取（读端点），由消费者决定。

### 5.2 投影目录

| 投影 | 输入事件 | 输出 | 主要消费者 | 重建方式 |
|---|---|---|---|---|
| `task_timeline`（会话时间线） | 同一 `stream_id` 的 `message_*`、`task_*`、`task_step_*`、`clarify_*`、`steer_*`、`plan_*` | 按 task/round 分组的消息、任务卡、步骤、clarify/steer 标记 | 审计抽屉、冷重建、SE-5 对账 | 按 seq replay，按 task_id 分组 |
| `task_audit`（单任务审计） | `task_id` 过滤的全部事件 + 引用解析 | 事件列表 + 业务行引用（message_id/step_order/ledger_id/output_id/notification_id） | 审计、P5、排障 | 按 seq replay；引用实时查业务表 |
| `run_recovery`（运行恢复对账） | `run_id` 过滤的 run/tool/checkpoint/permission/steer/verification 事件 | 最后一个 checkpoint、未闭合工具调用、pending 权限/steer、verification 结论 | Python 重启/续跑前的**建议**输入 | 按 seq replay + 与 checkpoint 对账 |
| `eval_case`（评测用例） | task 级事件 + `llm_usage` 汇总 | `EvalCaseResult`（completed/steps/rework/interventions/fake_completion/tokens） | G3 P1-P8 / P8 回归 | 按 task 聚合；见 §7 |
| `cost_rollup`（成本） | `cost_summarized` + `llm_usage` | tokens/llm_calls/is_estimated | P6、成本看板 | 优先查 `llm_usage`；事件做时间线 |
| `queue_state`（插话队列） | `steer_*` | queue_id 的状态（submitted/pending/applied/dropped/rejected） | 审计、P3、恢复对账 | 按 queue_id + seq replay；与 SE-7F 前端状态机对齐 |

### 5.3 重建算法与单调规则

```text
rebuild(stream_id, upto_seq):
  start = snapshot(stream_id, projection_version) or empty
  last = start.last_seq or 0
  for e in events(stream_id, after=last, upto=upto_seq order by seq):
    if e.event_id in start.seen: continue
    if e.seq <= last: continue
    state = apply(state, e)
    state.last_seq = e.seq
    state.seen.add(e.event_id)
  return state
```

`apply` 的单调/终态规则（与 SE-5/6/7 一致，不另建状态机）：

- **任务卡**：`task_step_started` 的 `step_order` 回退丢弃；终态后非终态事件丢弃；`version` 用 `seq`（投影内部），**不等于** SE-5 的本地 `card.version`；投影不与前端版本混用。
- **消息**：按 `message_id` 去重追加；无 `message_id` 的 `message_ws_only` 只进审计，不产生持久消息；`message_user_submitted` 若 `content_origin=event_payload` 标记 `content_complete=false`。
- **clarify**：`clarify_requested` 建卡；`clarify_resumed` 置 `resolved`；`clarify_degraded` 置 `degraded`；终态后迟到的 `awaiting_input` 只补 `assumption_note`，不回退（对齐 SE-6F）。
- **steer**：`steer_submitted` 建项；`steer_applied` 置 injected + `at_step`；`steer_dropped` 置 dropped；`steer_rejected` 不改队列项（前端已回退 queued，事件只记录拒绝）；`version` 回退丢弃（对齐 SE-7F）。
- **run**：`run_ended` 终态后迟到 `reported` 丢弃；`run_restarted` 是终态 `ended_reason=restarted` 的补充。
- **verification**：按 `(run_id, step_order, tool_call_id, mode)` 取最后一条；`completion_decided` 是汇总结论，不因单条后到的 `verified` 覆盖已发生的 `failed`（保留全部事件，结论以 `completion_decided` 为准）。
- **superseded**：由 `task_status_changed` 到 `cancelled/retrying` 或 `mandate_revoked` 派生；不新增 `run_superseded` 事件（D58 铁律）。

### 5.4 与 SE-5 双仓/WS 的映射

| SE-5/WS 对象 | 当前真源 | 事件映射 | 关系/约束 |
|---|---|---|---|
| messages 仓 | `conversation_logs`（id>0）+ WS `conversation_message`（id=0 临时） | `message_user_submitted` / `message_assistant_committed`；WS-only 语义卡用 `message_ws_only` | **不替换** messages 仓；事件投影只做审计/重建；实时流仍走 WS |
| cards 仓 | `tasks` + WS `task_progress`；本地 `version`、幂等元组 `(task_id, step_order, status)`、`seen` | `task_created` / `task_status_changed` / `task_step_started/finished` | 投影的 `seq` 与前端 `version` 不混用；若未来用投影冷启动，需通过 `reduceEvent`/`patchCard` 重新走 SE-5 的幂等/乱序规则 |
| `restoreFromSnapshot` | 只吃 `{cards, seen}`，无 messages 入参（D58） | 不含 messages | 投影**不得**成为 `restoreFromSnapshot` 的输入；两者互不替代 |
| `buildTurnIndex` | 只 `role==='user'`；title strip/collapse/truncate 28/empty | `message_user_submitted` + `round` | 投影可复算轮次；标题规则仍由前端纯函数负责，事件不复制业务规则 |
| clarify（`metadata.clarify`） | WS assistant 消息 metadata；Redis `clarify:*`；前端 `clarify` store | `clarify_requested/resumed/degraded` | 字段对齐：`cardId/round/slots/questions(≤3)/allowOther/defaultIfSkipped/status/assumptionNote`；事件里 `resumeToken` 只存 hash |
| steer（`metadata.steered/queueId/atStep`） | WS user 消息 metadata；Redis `steer:*`；前端 `messageQueue` | `steer_submitted/applied/dropped/rejected` | 对齐 `client_message_id/queue_id/version`、`at_step`、max 5、pending、run 结束 dropped；不新增 WS 事件 |
| plan_review | WS `plan_review` + `tasks.plan_steps` | `plan_requested/confirmed` | 不改变 plan_review 契约 |
| tool_permission | WS `tool_permission_request` + 进程内 future | `permission_requested/decided` | 事件补齐当前未落库的许可审计 |
| agent_status / notification / task_progress | WS + Redis/业务表 | `run_*` / `notification_sent` / `task_step_*` | 不改变 WS 语义；事件是历史副本 |

**结论**：事件日志与 SE-5 双仓是**两条并行读模型**：SE-5 继续服务实时 UI（WS/REST），事件日志服务审计/评测/恢复对账。任何“用事件日志替换 SE-5 实时源”的改动都必须另立卡并由 G-A2 评估，不在本设计自动发生。

### 5.5 缓存、失效与一致性检查

- 投影缓存键：`(projection_kind, stream_id/task_id, last_seq, projection_version)`；事件 append 后旧缓存自然失效（新 seq），不需要主动 invalidate 广播。
- 快照可选：`task_event_snapshots`（stream_id, through_seq, projection_kind, payload）是 Wave B 性能优化，不是本 L1 必需；没有快照时按 SQL 分页 replay。
- 一致性检查（G3/运维脚本，不阻塞任务）：
  1. `message_*` 的 `message_id` 必须能在 `conversation_logs` 找到（未落库的 user 消息例外，标记 `content_origin`）。
  2. `tool_result_recorded.ledger_id` 必须能在 `tool_result_events` 找到；找不到 → `ledger_missing`。
  3. 每个 `task_status_changed(done)` 必须有 `completion_decided`（write 类任务）；否则 `evidence_gap`。
  4. 每个写类工具的 `tool_call_started` 必须有 `verification_result`（或 `tool_call_blocked`）；否则 `unverified`。
  5. 每个终态任务必须有 `run_ended`；否则 `run_gap`。
  6. 每个 `clarify_requested` 若无 resumed/degraded 且任务终态 → `clarify_orphan`。
  7. 每个 `steer_submitted` 若无 applied/dropped 且 run 已结束 → `steer_orphan`（应补 dropped；缺事件则 gap）。
- 对账结果写 `system_logs` / 报告，不写回业务表；修复靠重发/补事件，不 UPDATE 历史。

---

## 6. 恢复

### 6.1 权威顺序（必须遵守）

1. **业务表当前态**（`tasks/task_runs/task_steps/...`）是任务状态的权威。
2. **LangGraph checkpoint**（按 `thread_id`）是图执行状态的权威。
3. **Redis 面包屑**（`orchestrator:ctx:{task_id}`，7d）提供跨进程恢复所需的 user/agent/session/run/workspace/input。
4. **事件日志**是“发生过什么”的证据；只用于**对账/审计/评测**，不直接改状态。
5. **Effect 队列**是回调/通知的传输 outbox；负责重试，不是状态真源。

### 6.2 场景矩阵

| 场景 | 权威状态 | 事件日志用途 | 允许动作 | 禁止动作 |
|---|---|---|---|---|
| Python 进程在工具执行中崩溃 | checkpoint 最后一步 + `tool_result_events`/事件 | 找 `tool_call_started` 无 `tool_result_recorded` 的工具 | 标记 `interrupted/unknown`；要求用户重试或走 unverified；只对只读/幂等工具允许自动补跑 | 自动重跑有副作用的写工具 |
| Python 在“工具结果已回传、checkpoint 未更新”崩溃 | `tool_result_events` + 事件 | 找 `tool_result_recorded` 晚于最后 checkpoint | 把结果作为“已发生副作用”的证据；只读/幂等结果可注入上下文；写类结果要求用户确认/走 verification | 把事件当状态机直接改 checkpoint 并继续 |
| plan 挂起 | checkpoint interrupt + `_running_tasks`/面包屑 | `plan_requested` | 用 `Command(resume)` 续跑（现有 `/input` 路径） | 用事件重放替代 `Command(resume)` |
| clarify 挂起 | checkpoint interrupt + Redis `clarify:ctx`（7d） | `clarify_requested/resumed/degraded` | 用 `resume_token` 校验后续跑；Redis 丢失时从 interrupt payload 重建卡（只读） | 重新发一张新卡冒充原卡；跳过 token 校验 |
| permission 等待 | 进程内 future（无持久） | `permission_requested` 无 `decided` | 重启后标记 expired/denied；让用户重试工具调用 | 自动 allow；自动重发同一高风险工具 |
| steer 缓冲未注入 | 进程态 `_runs`（丢失） | `steer_submitted` 无 `applied/dropped` | 重启后标记 dropped；通知前端降级（与 SE-7B `end_run` 语义一致） | 自动重发/自动注入 |
| WS 断线 | Redis agent status + REST | 可选 `after_seq` 补拉（后续卡） | 先走现有 `GET /agents/status` + sessions/messages/tasks 全量恢复 | 用事件流替代现有全量恢复/改成新 WS |
| Java 重启 | MySQL 业务表/事件表 | 事件已持久；`task_event_streams` 计数持久 | 继续接收回调；watchdog 按心跳收口 | 清空/重建 `task_event_streams` |
| MySQL 不可用 | 业务表不可写 | 事件也不可写 | 回调走 Effect 队列重试；任务执行可继续但“证据延迟” | 假装事件已落库；用 SQLite 另存一份冒充真源 |
| Effect 队列 dead | 本地 dead 行 | 事件缺失/迟到 | 人工/自动重放；G3 标记 `evidence_incomplete` | 用 mock 事件补齐评测 |
| 重复回调 | 业务幂等键 | `event_id`/`callback_dedup` | 吸收重复，返回已存在结果 | 重复插业务行/重复计费 |
| clarify 挂起期间会话输入 | `submit_user_input` 的 clarify 守卫（已接） | `clarify_resumed` | 当“其他补充”续跑（现有路径） | 新建第二套澄清状态 |

### 6.3 恢复流程（建议实现顺序）

```text
on_startup_or_attach(task_id):
  1. 校验 mandate/task 归属与 run（Java/本地 ctx；失败则 403/404）
  2. ctx = _running_tasks.get(task_id) or _restore_ctx_breadcrumb(task_id)
  3. checkpoint = graph.get_state(_task_thread_id(...))
  4. events = event_log.read(task_id, after=last_checkpoint_event_seq or run_started_seq)
  5. divergences = reconcile(checkpoint, events, tool_result_events)
  6. if checkpoint.interrupt:
       plan → 等待 /input（现有）
       clarify → 读 clarify:ctx；丢失则从 interrupt payload 重建卡；等待 /clarify 或会话输入守卫
       permission → 标记 expired/denied；等待用户重试
  7. pending steal/steer → 标记 dropped（不自动重发）
  8. 发 run_recovered（divergences, resumed_from_checkpoint）
  9. 只在 checkpoint 有效中断且 mandate 有效时 Command(resume)
```

- `reconcile` 只产出**建议**，不直接改 checkpoint。
- 自动动作仅限：只读/幂等工具的安全补跑；其余一律用户显式动作（与 G3 P7“不假装完成”一致）。
- `run_recovered` 事件用于审计；不进 WS，不改任务状态。

### 6.4 与现有机制的兼容

| 现有机制 | 本设计是否改动 | 说明 |
|---|---|---|
| `Command(resume)` / LangGraph interrupt | **不改** | 恢复仍以 checkpoint 的 interrupt 为准；事件只提供对账 |
| `_restore_ctx_breadcrumb` | **不改** | 事件不影响面包屑格式；clarify 仍用 `clarify:ctx` 兄弟键 |
| Effect 队列 `effects.sqlite` | **不改** | 事件上报复用同一回调 outbox；`notify` 重启仍按现有策略 dropped |
| WS 全量恢复 `GET /agents/status` | **不改** | 可选事件 `after_seq` 补拉是后续加法，不替代全量 |
| SE-5 `restoreFromSnapshot` | **不改** | 只吃 cards 快照；事件投影不是其输入 |
| SE-7B `end_run` / dropped | **不改** | 事件 `steer_dropped` 与 `end_run` 语义一致；不自动重发 |
| SE-6B clarify Redis 幂等 | **不改** | 事件只记录 `resume_token_hash`；幂等仍由 Redis SETNX 决定 |
| Java watchdog 90s | **不改** | `run_restarted` 事件由 watchdog 现有路径补发；不改变收口逻辑 |

---

## 7. 评测证据（G3 P1-P8）

### 7.1 原则

1. **live 与 contract 分离**：contract 夹具（固定事件序列驱动纯函数）只能证明“规则正确”，不能当 live 指标；live 数据必须来自真后端/真壳。
2. **基线先行**：所有门槛在 G3 首轮采集基线后冻结；本文只给建议值，不写“已达标”。
3. **可复算**：每个指标从事件 + 业务表按固定公式复算；公式版本化；不手工改数。
4. **缺失即标记**：事件缺失/回填不完整/成本为估算值时，用例标记 `evidence_incomplete` / `is_estimated`，不静默计入通过。
5. **不造数**：不得用 mock/fixture 生成 P1-P8 的 live 指标；不得把 `contract` 结果写进 live 报告。

### 7.2 P1-P8 映射

> 表中 `task_status_changed` 即 legacy `reported`（唯一事件，见 §2.3 映射），不得双计数；`task_step_*` 是新事件。所有门槛为建议值，未实测。

| 指标 | 事件/数据源 | 计算口径（设计） | `EvalCaseResult` 字段 | 假阳性防护 |
|---|---|---|---|---|
| **P1 完成率** | `task_status_changed(done)` + `completion_decided` + `verification_result` + `tool_call_started` | `completed = 任务终态 done 且 completion_decided.completed=true 且同一 run 无 failed/unverified 验证；write 类工具调用必须有 verification_result` | `completed` | 只看模型自述/工具 200 判完成 → 必须被 verification 拦截 |
| **P2 澄清闭环** | `clarify_requested/resumed/degraded` + 后续任务终态 | 5 条契约项：questions≤3、allow_other=true、同 resume_token 幂等、skip→默认+assumption、澄清后能到终态 | `completed` + `interventions` | 重复卡/重复续跑按 `event_id` 去重；未答完不算 |
| **P3 插话闭环** | `steer_submitted/applied/dropped/rejected` + `at_step` | 边界生效（有 `at_step`、非 token 中途）、pending→applied 延迟、max 5/第 6 拒绝、`client_message_id` 幂等、返工记录 | `interventions` + `rework` | 无 `applied` 的 submitted 不计生效；超限不计入 |
| **P4 假完成** | `verification_result` + `completion_decided` + `task_status_changed` + 写工具调用 | `fake = completion_decided.completed=true 且同 run 有 failed/unverified；或任务 done 且有写工具调用但无 verification_result` | `fake_completion` | `fake_completion_count` 必须为 0；估算/缺失不算通过 |
| **P5 审计可追溯** | `task_audit` + 业务表引用 | 任选 3 条任务，仅凭事件 + 业务表还原：消息 id/步骤/工具/clarify/steer/superseded；引用解析率 100% | 不直接进 `EvalCaseResult` | 引用缺失 → `evidence_gap`，不算可追溯 |
| **P6 成本/步长** | `llm_usage` + `cost_summarized` + `budget_exceeded` + `task_step_*` + `steer_rejected` | tokens 求和（`is_estimated` 标注）、max step_order、预算耗尽停止、第 6 条拒绝、模型分级从 `llm_usage.model_name`/调用记录复算 | `tokens` + `steps` | 估算值不得当实测；缺 usage 标 `tokens=null` |
| **P7 失败可交付** | `task_status_changed(error)` + `error_raised` + `verification_result` + `notification_sent` + agent_status/PET | 失败步骤/原因/建议可定位；**无** `task_done` 成功通知；无成功情绪（PET fail）；重试显式 | 不直接进 `EvalCaseResult` | 后端事件证明“没发成功通知”；UI 文案由 G3 真壳取证 |
| **P8 评测回归** | 每个 case 的 `eval_case` 投影 + manifest（模型/提示词/工具版本） | 每次换模型/提示词/工具/编排跑全量；与基线对比；下降必须解释/处置 | 全部字段 | contract 结果不得混入 live；门槛基线后冻结 |

### 7.3 `EvalCaseResult` 映射（与 `product_eval.py` 对齐）

| 字段 | 来源 | 说明 |
|---|---|---|
| `case_id` | 任务 id（真实用例）或评测 harness 的 case id（种子集） | 种子集需要 `eval_case_id` 与 task 的映射；建议 harness 在任务创建时写入 `task_events.payload.eval_case_id` 或维护外部映射；不要在 `tasks` 加列 |
| `completed` | P1 公式 | 必须经过 verification；read-only 任务可无 verification |
| `steps` | `task_step_started/finished` 的 distinct `step_order` 最大值/计数 | 与 `task_steps` 对账；重试/重复步按 distinct 计 |
| `rework` | `task_retried` + 同 `step_order` 在 error 后再次 started 的次数 + `steer_applied` 导致 replan 的次数 | 公式版本化；不把普通重试与插话返工混淆 |
| `interventions` | `clarify_resumed`（用户答/跳过）+ `steer_applied` + `permission_decided`（用户决定）+ `plan_confirmed`（用户确认） | 系统超时/自动 allow 不算用户介入 |
| `fake_completion` | P4 公式 | 只有 `completed=true` 的用例才允许 `fake_completion=true`（`product_eval` 的不变式） |
| `tokens` | `llm_usage` 按 task 汇总；无数据=NULL | 有 `is_estimated=1` 时在报告标注；不得当实测 |

### 7.4 假完成/未验证/干预/返工的判定

- **假完成**：`completion_decided.completed=true` 且存在 `verification_result.status in (failed, unverified)`；或任务 `done` 且有写类 `tool_call_started` 但无对应 `verification_result`；或工具自报成功但 `tool_result_recorded`/ledger 缺失且无 verification。
- **未验证**：`unverified` / 探针缺失 / 探针异常 / `evidence_incomplete`；不得计入 completed。
- **干预**：用户主动的 clarify 回答/跳过、steer 生效、permission 决定、plan 确认；自动超时/自动 allow 不计。
- **返工**：任务重试、同一 `step_order` 在失败后重跑、steer 导致的 replan；不是所有插话都算返工（仅导致计划/步骤重做的算）。

### 7.5 P8 评测集与基线

- 用例来源：G3 种子集（30-50 条真实目标场景）+ SE-写后校验设计的 12 类种子；禁止纯合成语料充数。
- 每个 case 记录：`eval_run_id`、`case_id`、`task_id`、模型/提示词/工具版本哈希、开始/结束时间、`EvalCaseResult`、证据完整度。
- 基线对比：首轮只记录，不设“达标”；后续门槛冻结后，任何下降必须解释/修复，不静默放过。
- 评测 harness 位置：建议 Java 侧导出 JSONL / Python 侧只读 MySQL 的离线脚本，调用 `product_eval.compute_metrics` + `evaluate_gate`；**不在任务运行时调用 `product_eval`，不新增 LLM**。具体归属见 §10 D3。

### 7.6 数据保留/脱敏

- 事件 payload 只存 `*_chars/*_sha256/*_id/reason_code`；正文引用业务表。
- `sensitivity=conversation` 的 clarify/steer 副本 ≤2KB，ACL 继承 task 所有者；不进 OTel 导出。
- 保留建议（未实测）：canonical 事件 180 天；`task_events` 中 `queued/dispatched` 等**运营事件**不得早于任务终态删除（扫描器依赖）；`tool_result_events` 正文按现有策略；`conversation_logs` 按业务保留。
- 删除/匿名化：用户删除任务/会话时，事件保留统计字段、正文引用随业务表删除/软删；不保留可复原的密钥/令牌。

---

## 8. 可观测（OTel 映射，Wave C 设计）

### 8.1 映射表

| OTel 概念 | 映射 | 说明 |
|---|---|---|
| `trace_id` | 由 `run_id` 派生（去连字符的 32 hex；或 sha256(run_id) 前 32） | 一个 run 一个 trace |
| `span_id` | 由 `event_id` 派生（16 hex） | 事件级 span/span event |
| root span | `agent.task.run` | 属性：task_id/agent_id/session_id/run_id（高基数不放 metric label） |
| child spans | `agent.plan`、`agent.clarify`、`agent.steer`、`agent.llm.call`、`agent.tool.execute`、`agent.verify`、`agent.persist`、`agent.notify` | 与图节点/工具调用对齐 |
| span events | `permission_requested/decided`、`verification_result`、`error_raised`、`clarify_*`、`steer_*` | 事件作为 span event，不另造 trace |
| logs | 每个 canonical 事件一条 OTel log：`event_id/stream_id/seq/type/schema_version` | 只导出摘要；正文不导出 |
| metrics（ counters） | `agent.tasks.completed`、`agent.tasks.failed`、`agent.verification.failed`、`agent.verification.unverified`、`agent.steer.rejected`、`agent.clarify.degraded` | 低基数标签：agent_id/model/status |
| metrics（histograms） | `agent.tool.duration_ms`、`agent.llm.tokens`、`agent.steer.apply_latency_ms` | 分位数；不按 task_id 打标签 |
| GenAI semconv | `gen_ai.system`、`gen_ai.request.model`、`gen_ai.usage.input_tokens`、`gen_ai.usage.output_tokens` | 若采用；当前无 OTel 依赖，仅映射设计 |

### 8.2 采样/隐私/失败隔离

- **DB 事件日志不采样**（canonical）；OTel 导出可采样：错误/评测 100%，正常任务建议 10%（未实测）。
- 不导出正文/参数/路径/密钥；只导出 id、枚举、计数、哈希前缀、耗时。
- OTel 导出失败不影响任务/事件写入；OTel 是**派生出口**，不是真源；Wave C 才引入 SDK/collector，当前零依赖。
- 关联：OTel `trace_id`/`span_id` 可从事件表回填；两套 id 不互相替代。

---

## 9. 迁移与回滚

### 9.1 原则

- **只增不改**：新增列可空/有默认；旧 INSERT 不写新列也能工作；不删列、不改任务状态枚举、不改 WS。
- **影子写 → 双读校验 → 切换 → 回滚**：任何一步都可独立关闭。
- **不阻塞任务**：事件写失败不得让工具循环崩溃；但业务回调的失败语义保持现有（Java 不可用 → Effect 重试）。
- **可回滚**：回滚只关读消费者/停新事件写入，不 drop 列/表；业务表零改动。

### 9.2 阶段

| 阶段 | 写 | 读 | 出口条件 | 回滚 |
|---|---|---|---|---|
| P0 批准 | 无 | 无 | AG-ARCH 批准 DDL/契约/决策 | 不实施 |
| P1 加列 | 旧代码不写新列 | 无 | 迁移成功、旧测试绿、`task_events` 现有查询不变 | 保留可空列；代码忽略 |
| P2 回填 legacy | 迁移脚本按表回填 legacy 事件（schema_version=0）；初始化 `task_event_streams.next_seq=max(stream_seq)+1` | 无 | 回填覆盖率/引用解析率报告；回填后计数器高水位正确 | 删除回填行（仅新增行，可安全删除） |
| P3 影子写 | Java `EventLogService` 在 `REQUIRES_NEW` 中写新 envelope（失败只告警）；旧 `task_events` 行照常 | 无 | 新事件数/业务行数对账；重复 event_id=0；seq 不与回填碰撞 | 关 `eventlog.write.shadow` |
| P4 Java 生产者完整 | 业务写入同一事务写关键事件；非关键事件 best-effort | 无 | 关键事件缺失=0（抽样/对账） | 回到 P3 影子 |
| P5 Python 生产者 | `java_callback.report_event` 经 Effect 队列上报；事件 event_id 确定性 | 无 | 回调事件可重放、重复吸收；Effect dead 可观测 | 关 `eventlog.write.python` |
| P6 约束/索引 | 所有新写入都有 event_id/stream/seq | 无 | `NULL` 计数=0；唯一键创建成功 | 保留可空列/索引可 drop |
| P7 双读校验 | 继续写 | 离线投影 vs 业务表：messages/steps/tool results/status 对账 | 差异清单解释完毕；P5 抽样 3/3 | 关 `eventlog.read.shadow` |
| P8 切换消费者 | 继续写 | eval/audit/recovery 先读事件；UI 仍走 WS/SE-5 | G3 指标可复算；无第二真源 | 关 `eventlog.read.*`，回业务表 |
| P9 可选 UI catch-up | 继续写 | 可选 `after_seq` 补拉 | 真壳验证；不替代 WS | 关端点/开关 |
| P10 保留/归档 | 继续写 | 归档/分区 | 运营事件保留规则验证；扫描器不受影响 | 停止归档任务 |

> 本卡只做设计；以上阶段是 G-A2/G-A3 的实施建议，未执行。
> 影子期（P3）的 `REQUIRES_NEW` 事件可能与业务事务回滚不一致（业务回滚、影子事件已提交）；影子只用于对账/演练，**不作为权威**。P4 才把关键事件并入业务事务，消除该窗口。

### 9.3 回填规则

| 来源 | 回填事件 | event_id | stream/seq | schema_version | 标记 |
|---|---|---|---|---|---|
| `task_events` 现有行 | 保留原 `event_type` | `evt-legacy-{id}` | `session:{tasks.session_id}` 或 `task:{task_id}`；**回填排序分配 seq**（见下） | 0 | `payload.backfill=true` |
| `conversation_logs` | `message_user_submitted` / `message_assistant_committed` | `evt-legacy-conv-{id}` | session/task；**回填排序分配 seq** | 0 | `content_origin=conversation_log` |
| `task_steps` | `task_step_started` + `task_step_finished` | `evt-legacy-step-{id}-{status}` | session/task；**回填排序分配 seq** | 0 | 只有当前态，历史重试不可回填（标记 `partial=true`） |
| `tool_result_events` | `tool_result_recorded` | `evt-legacy-tre-{id}` | session/task；**回填排序分配 seq** | 0 | `ledger_id=id` |
| `outputs` | `artifact_created` | `evt-legacy-out-{id}` | session/task；**回填排序分配 seq** | 0 | `output_id=id` |
| `llm_usage` | `cost_summarized`（按 task 聚合） | `evt-legacy-usage-{task_id}` | session/task；**回填排序分配 seq** | 0 | `is_estimated` 保留 |
| `notifications` | `notification_sent` | `evt-legacy-notif-{id}` | session/task；**回填排序分配 seq** | 0 | `notification_id=id` |

**回填 seq 规则（必须）**：不得直接把不同源表的 `id` 当 `stream_seq`（同一 stream 下 `task_events.id=10` 与 `conversation_logs.id=10` 会撞唯一键）。回填脚本按 `(occurred_at, source_priority, source_id)` 排序后，对每个 stream 从 1 开始分配连续 `stream_seq`；全部回填完成后写 `task_event_streams.next_seq = max(stream_seq)+1`。`occurred_at` 对无时间列的表取 `created_at`；`source_priority` 固定（如 task_events < conversation_logs < task_steps < tool_result_events < outputs < notifications < llm_usage），只用于同毫秒稳定性，不改变业务时间。

`conversation_logs` 只回填 `role in (user, assistant)`；`tool`/`system` 行不回填（它们不是消息时间线的一部分，且可能含工具正文）。

- 回填在**维护窗口/低峰**执行；每张源表按 `id` 顺序读取，跨表再按 `(occurred_at, source_priority, source_id)` 排序分配 seq；每表记录 `backfill_batch` 与失败清单。
- **顺序硬约束**：回填必须在影子写/新生产者之前完成（P2 在 P3 之前），否则新事件已占用的 `stream_seq` 可能与回填分配的 `stream_seq` 冲突；若必须后回填，则先把 `task_event_streams.next_seq` 统一抬到 `max(已分配 seq, task_events.id)+1` 再启用新写入。
- **在途任务**：只回填已终态任务；未终态任务从 P3/P4 起写新事件，标记 `coverage=partial`；P5/P8 评测排除 `partial`（或单列披露）。
- 回填后初始化 `task_event_streams.next_seq = max(stream_seq)+1`（每个 stream）；没有 legacy 行的 stream 从 1 起。计数器高水位必须在任何新事件写入前落库。
- **增量回填**：P2 回填后到 P4 旧 writer 完全替换前，旧代码可能继续写入 NULL 列的行；P6 加 NOT NULL 前必须再跑一次增量回填（只补 `event_id IS NULL` 的行）并校验 `NULL` 计数=0，否则约束会失败。
- 回填行不参与 P4 假完成判定（缺少 verification 历史）；评测必须标记 `backfill`，不得把回填数据当 live 证据。

### 9.4 回滚矩阵

| 触发 | 回滚动作 | 数据影响 | 业务影响 |
|---|---|---|---|
| DDL 失败/锁表超时 | 不执行后续；保留已加可空列 | 无 | 无 |
| 影子写导致回调慢 | 关 `eventlog.write.shadow`；恢复旧路径 | 事件缺失 | 无（事件非运行时依赖） |
| 关键事件同事务导致业务失败 | 关 `eventlog.write.critical`；回到影子/best-effort；Effect 重试补齐 | 可能有缺口 | 业务恢复 |
| 回填错误 | 删除回填行（仅 `schema_version=0` 且 `payload.backfill=true`） | 事件缺失 | 无 |
| 投影与业务表不一致 | 关读消费者；保留事件写入；修投影规则后重放 | 无 | UI 不受影响（仍走 SE-5） |
| Python 生产者 bug | 关 `eventlog.write.python`；Effect 队列排空/暂停 | 事件缺失 | 任务继续 |
| 保留任务误删运营事件 | 暂停归档任务；从备份恢复 | 影响排队扫描 | 可能影响派发；必须优先回滚 |

### 9.5 兼容性验证（G-A2/G-A3 必须做）

1. `contracts/ws/events.md` / `ws_events.py` diff 为空；12 事件字段不变。
2. `tasks.status` 枚举与状态迁移测试不变；SE-5/6/7 前端测试全绿。
3. `TaskDispatchQueueScanner` 的 `queued/dispatched` 查询仍工作；`task_events` 加列后执行计划不回退（EXPLAIN）。
4. `GET /sessions/{id}/messages` 排序/游标不变；`before_id` 不受新列影响。
5. `callback_dedup` 仍按 `(op, request_id)` 去重；事件 `event_id` 不替代它。
6. Effect 队列重放：同一事件重复投递只落一行；dead 行可重放。
7. P1 回归：现有 mvn/pytest/vitest 全绿（G-A2 执行，非本卡）。

---

## 10. 风险与待裁决

### 10.1 必须由 SE-0/AG-ARCH/主控裁决（D1-D9）

| # | 决策 | 选项 | 本文建议 | 影响 |
|---|---|---|---|---|
| D1 | 事件日志表 | 升级 `task_events` vs 新 `agent_events` | **升级 `task_events`**（单日志、事务一致、无反桥接） | L1 DDL/迁移 |
| D2 | `task_id NOT NULL` 边界 | 保持 NOT NULL（只记任务域） vs 改 NULL（记 session/eval/system） | **保持 NOT NULL**；session 管理/eval/system 不进本表 | 事件覆盖范围 |
| D3 | 评测 harness 归属 | Java 导出 vs Python 只读 MySQL vs 内部读端点 | **Java 导出 JSONL 给 Python `product_eval`**；不新增 Python 直读业务库路径 | G3 P8 实现位置 |
| D4 | 保留/分区 | 180 天/按月分区/归档表 | 180 天 + 按月分区（未实测）；运营事件不早删 | 存储/扫描器 |
| D5 | 事件写失败语义 | fail-open vs fail-closed（关键事件） | **关键事件同事务 fail-closed；非关键 best-effort** | 任务可用性/证据完整性 |
| D6 | 用户消息未落库 | 打开 `write-user-message=true` vs 事件 payload 存全文 vs 保持现状+前端兜底 | **优先打开开关/补一条业务写入**；事件只存引用/受限副本 | P5 可追溯、SE-5 一致性 |
| D7 | clarify Q&A 未落库 | 事件 payload 受限副本 vs 补一条 conversation_logs（推荐） | **G-A2 补一条可持久化 assistant 消息**；事件引用 `message_id`；过渡期受限副本 | P2/P5、前端去重 |
| D8 | checkpoint 事件粒度/id | 每个 super-step vs 仅 interrupt/resume；checkpoint_id 是否可得 | **仅 interrupt/resume + run 起止**；checkpoint_id 不可得则不写，用 thread_id+node+seq_hint；实现时核对 | 事件量/恢复 |
| D9 | 事件类型 registry 放哪 | 新 `contracts/events/` vs 只在设计文档 vs java-api schema | **新 L1 契约文件**（待批准）；批准前本文为 L2 源 | 契约治理 |

### 10.2 跨栈所有权与第二真源风险

- 事件日志由 Java 独占写；Python 不得直连 MySQL；`agent_memories/memory_vectors` 的现有 Python 直写例外不扩展到事件表。
- 投影只读；任何“投影写回 tasks/WS”的实现都视为第二真源，必须停手。
- `tool_result_events` 是正文账本，不升级为第二事件日志；`task_events` 是唯一 canonical。
- Redis 幂等键（clarify/steer）与事件 `event_id` 是两层幂等：前者防重复续跑/插话，后者防重复记录；不能互相替代。

### 10.3 事件膨胀/性能

- 估算（**未实测**）：每任务约 50-200 条事件（步骤 2 条/步、工具结果 1、消息 1-3、run 4-6、权限/澄清/插话按需）；1000 任务/天 → 5-20 万行/天；180 天 → 千万级。需要按月分区/归档；`task_events` 现有索引需评估写放大。
- **运营/审计同表的耦合风险**：`task_events` 同时是 `queued/dispatched` 排队真源与审计日志；高写入/归档/慢查询可能影响 `TaskDispatchQueueScanner`。缓解：运营事件不早删、按 `event_type` 分离索引/查询、监控扫描器延迟；若不可接受，退路是按 D1 改新表并把 `task_events` 降为 legacy 投影。
- 热点：同一 session 的 seq 行锁串行化；单用户单会话可接受；高并发多会话按 stream 分散。
- 大 payload 拒绝（16KB）；正文走账本；避免 JSON 索引过度。
- 回填可能锁表；用 online DDL/维护窗口。

### 10.4 隐私/安全

- 事件 payload 最小化；`sensitivity=conversation` 受限副本 ACL 继承 task 所有者；不进 OTel/日志。
- 读端点 owner-only；`user_id/agent_id` 由 Java 反查，不采信回调；跨用户枚举用 404。
- 保留/删除策略需与用户数据删除一致；事件引用随业务删除失效，不做可复原备份。
- 现有 `task_events.payload` 老数据可能含 PII；回填/读取按同一 ACL；不要导出到公共看板。

### 10.5 写入失败/降级

- 关键事件同事务 fail-closed：事件表坏 → 业务回调失败 → Effect 重试；不会“业务成功、证据丢失”。
- 非关键事件 best-effort：失败 WARN + 计数；投影标记 `evidence_gap`；G3 不把缺证据的 case 判通过。
- Python-only 事件经 Effect：Java 长时间不可用 → 事件在 outbox 等待；dead → 告警；不自动伪造。
- 事件写失败**不得**改变任务执行语义；只有评测/审计受影响。

### 10.6 恢复歧义与评测有效性

- 工具副作用“可能发生”时，恢复不得自动重跑写类工具；标记 unknown/unverified，要求用户重试。
- checkpoint 与事件日志不一致时，以 checkpoint/业务表为准；事件只对账。
- 回填/在途/缺失事件的任务在 P1/P4 中标记 `evidence_incomplete`，不计入通过；不得用估算补。
- `llm_usage.is_estimated=1` 的 tokens 不作为实测；P6 报告单列。
- P8 的 contract 夹具与 live 数据严格分离；门槛首轮基线后冻结。

### 10.7 与现有 SE/PET 的冲突检查

| 对象 | 结论 | 证据 |
|---|---|---|
| `contracts/ws/events.md` 12 事件 | 零改动 | 本文只读；无 diff |
| `ws_events.py` 字段 | 零改动 | 本文只读 |
| `tasks.status` 枚举 | 零改动 | 事件不改状态 |
| SE-5 `sessionCards` 双仓 | 零改动；投影并行只读 | 本文 §5.4 |
| SE-6B/6F clarify 字段/Redis | 零改动；事件映射同名语义 | §2.3/§5.4 |
| SE-7B/7F steer 字段/outbox | 零改动；事件映射同名语义 | §2.3/§5.4 |
| PET 链 | 零改动 | 不涉及 |
| L3 归档 | 未引用 | 全文无 L3 归档路径/内容引用 |

---

## 11. V-1 ~ V-6 验收对照

| # | 判据 | 本文对应 | 状态 |
|---|---|---|---|
| V-1 | 事件分类/schema 完整，含幂等/顺序/correlation | §2（分类/envelope/payload）、§3（stream/seq/event_id/时钟） | 设计完整；待 AG-ARCH 评审 |
| V-2 | 存储选型唯一结论 + 放弃理由 + 契约影响 | §4（矩阵/结论/放弃/DDL/三处同改） | 设计完整；L1 待批 |
| V-3 | 投影/恢复/评测映射可执行、可回放、可重建 | §5（投影/重建/SE-5 映射）、§6（恢复）、§7（P1-P8） | 设计完整；未实现/未实测 |
| V-4 | 迁移/回滚不破坏 WS/Java/SE-5/6/7 | §9（阶段/回填/回滚/兼容验证）、§10.7 | 设计完整；G-A2/G-A3 待验证 |
| V-5 | 零代码/CSS/契约改动；diff 只在白名单 | 报告 §零代码证据 + `git status/diff` | 本卡执行 |
| V-6 | 未实测/待 AG-ARCH 决策项显式列出 | §10 D1-D9、§12、报告 §未实测 | 已列 |

---

## 12. 来源、未实测与停手声明

### 12.1 来源（只读）

- 卡与派发：`doc/电子规划/ag/AG-派发说明.md`、`cards/AG-6-EVENTLOG.md`。
- SE：`report/SE-5-报告.md`、`SE-6B-报告.md`、`SE-6F-报告.md`、`SE-7B-报告.md`、`SE-7F-报告.md`、`SE-G3-集成报告.md`；`G3-产品验收清单.md`；`design/SE-写后校验与产品评测.md`。
- 契约/ADR：`contracts/ws/events.md`、`database/schema.sql`、`doc/架构决策记录.md` D58/D56/D51。
- 代码现采：`ai-python/app/core/{orchestrator,clarify,steer,verify,verify_policies,product_eval,effects}.py`、`ai-python/app/services/java_callback.py`、`backend-java/.../{TaskRunService,CallbackServiceImpl,SessionMessageServiceImpl,TaskService}.java`、`frontend/src/stores/{sessionCards,messageQueue,clarify}.ts`。
- 对标：`doc/电子规划/agent-systems-deep-dive-2026-11-22.md` §4.2.6/§4.2.7。

### 12.2 未实测声明

- 本文没有运行任何服务/真壳/真后端；没有产生 P1-P8 指标；没有执行迁移、回填、投影重建、OTel 导出。
- 事件容量、行锁吞吐、回填耗时、分区收益均为**估算/设计建议**，未实测。
- 现有代码行为（`write-user-message=false`、clarify 只发 WS、permission 不落库、conversation request_id 随机）来自静态阅读，未做运行时复现；如与运行时不符，以真后端 G3 取证为准。
- 本文不声称 SE-5/6/7 的 G3 指标已通过；不声称 D58 允许新增列；AG-6 的 L1 变更需单独批准。

### 12.3 停手声明

- 未改 `contracts/**`、`database/**`、WS、前端、orchestrator、clarify/steer/verify 代码。
- 未新增依赖、未新增 LLM 调用、未读取/回显密钥、未重启服务、未起真壳、未 commit。
- 未引用 L3 归档内容；未修改 `test_wake.py` flake。

---

## 附录 A · 设计示意：一次写操作的全链路事件（未实测）

> 仅用于说明事件顺序与引用关系，不是实际运行日志。

```text
session:sess-1 stream
seq=1  task_created            actor=java    payload={task_id:42, round:1, ...}
seq=2  message_user_submitted  actor=java    payload={message_id:null, content_origin:event_payload, ...}
seq=3  task_dispatched         actor=java    payload={run_id:run-1, attempt_no:1}
seq=4  run_started             actor=java    payload={run_id:run-1}
seq=5  plan_requested          actor=java    payload={plan_hash:..., step_count:3}
seq=6  plan_confirmed          actor=java    payload={plan_hash:..., confirmed_by:user}
seq=7  task_step_started       actor=java    payload={step_order:1, tool:file_read, ...}
seq=8  task_step_finished      actor=java    payload={step_order:1, status:done, ...}
seq=9  tool_call_started       actor=python  payload={step_order:2, tool:file_write, tool_call_id:call_1, args_digest:...}
seq=10 permission_requested    actor=python  payload={request_id:req_1, tool:file_write, risk:write}
seq=11 permission_decided      actor=python  payload={request_id:req_1, decision:allow_once, decided_by:user}
seq=12 tool_result_recorded    actor=java    payload={step_order:2, tool:file_write, ledger_id:901, content_sha256:...}
seq=13 verification_result     actor=python  payload={step_order:2, tool:file_write, status:verified, evidence:{...}}
seq=14 task_step_finished      actor=java    payload={step_order:2, status:done, ...}
seq=15 completion_decided      actor=python  payload={completed:true, blockers_count:0}
seq=16 task_status_changed     actor=java    payload={to_status:done, run_id:run-1}
seq=17 notification_sent       actor=java    payload={notification_type:task_done}
seq=18 run_ended               actor=java    payload={ended_reason:completed}
```

对账：seq=9 的 `tool_call_started` 必须有 seq=12 或 `tool_call_blocked`；seq=13 必须存在（写类）；seq=15 与 seq=16 的完成口径必须一致；seq=17 在 `completed=false` 时不得出现。

## 附录 B · 设计示意：clarify / steer 事件与 SE 字段对齐（未实测）

```text
clarify_requested  payload: card_id=clarify-42-1, round=1, slots=[output_format],
                   questions_count=1, questions=[{slot,question,options,allow_other,default_if_skipped}],
                   allow_other=true, default_if_skipped_keys=[output_format],
                   resume_token_hash=..., criteria_digest=...
clarify_resumed    payload: card_id=clarify-42-1, decision_kind=answer, slot_keys=[output_format],
                   answers={output_format: Markdown}, assumption_note=null,
                   new_intents_count=0, card_version=1
steer_submitted    payload: client_message_id=c-7, queue_id=q-7, version=1,
                   text_chars=12, text_sha256=..., accepted=true, pending=false
steer_applied      payload: queue_id=q-7, client_message_id=c-7, at_step=4, latency_ms=...
```

对齐点：

- `card_id/round/slots/questions_count/allow_other/default_if_skipped_keys` ↔ `metadata.clarify`（`D58`，`questions≤3`，`allowOther` 恒 true）。
- `resume_token_hash` 只存哈希；原 token 仍在 WS/Redis，避免日志泄漏可重放令牌。
- `client_message_id/queue_id/version` ↔ SE-7F outbox；`at_step` ↔ `metadata.steered` 的 `atStep`；`accepted/pending/reason` ↔ `/steer` 响应。
- 不新增 `run_superseded` 事件；superseded 由 `task_status_changed`/`mandate_revoked` 派生（D58）。