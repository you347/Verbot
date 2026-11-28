# AA Kernel 契约冻结提案（AA-07~AA-12）

- 日期：2026-11-28
- 状态：**提案，未实现**；等待审查后再拆卡/落库
- 输入：`doc/autoagent.md` §7.3 Phase 1、`Agent-Harness-执行面设计.md`、Batch3A/3B 已交付的 Job 控制面
- 定位：在 3A/3B 的耐久执行底座上，建立持久目标、事件收件箱、策略/预算/DND、Outbox 与 Autonomy Center

## 1. 前置已具备

| 能力 | 来源 | Kernel 用法 |
|---|---|---|
| 后台 Job 控制面 | 3A | 目标触发的长任务使用 `harness_jobs`，不新建执行器 |
| spool/输出/取消/租约 | 3A | 自主任务的输出与取消复用 |
| Job UI/JobStore | 3B | Autonomy Center 打开任务/Job 复用 |
| 容器对账/spool 清理 | 3B | 自主任务失败后的资源收敛 |
| 审批/计划/mandate | Batch1/2 | 提案与外部写审批复用 |

## 2. 控制面模型（提案）

### 2.1 `agent_goals`

```text
goal_id, user_id, agent_id, title, objective, success_criteria,
status(active|paused|achieved|abandoned), priority(0-100),
deadline_at, budget_json, policy_id,
created_at, updated_at, last_evaluated_at, next_eval_at, version
```

- 目标跨 run 持久；每次推进必须绑定 evidence（任务/Job/记忆/外部引用）。
- `success_criteria` 必须是可验证文本/结构化条件；无证据不得置 achieved。
- 同一用户同 agent 的 active 目标数量上限（默认 5）。

### 2.2 `agent_inbox`

```text
event_id, user_id, agent_id, goal_id?, source_type(timer|task_done|daymind|user_signal|file|manual),
source_ref, dedup_key(unique), payload_json(短), status(pending|processing|done|dropped),
attempts, available_at, created_at, processed_at, error_code
```

- `dedup_key = sha256(source_type|source_ref|occurred_at_bucket)`；同源重复事件只处理一次。
- payload 只存引用/长度/枚举；正文走原系统。
- 过载丢弃/合并必须审计；不允许静默丢。

### 2.3 `agent_policies`

```text
policy_id, user_id, scope(global|goal), dnd_start, dnd_end, timezone,
max_runs_per_hour, max_runs_per_day, max_notifications_per_hour/day,
allowed_tools, require_approval_tools, budget_json, enabled
```

默认只读 + 低风险可逆；外部写必须审批；DND 默认 22:00–08:00。

### 2.4 `agent_proposals`

```text
proposal_id, goal_id, task_id?, plan_hash, risk(low|medium|high),
summary, status(pending|approved|rejected|deferred|expired),
created_at, decided_at, decided_by
```

- 同一用户同一目标 pending 提案最多 1 条（DB 部分唯一索引/事务）。
- 提案必须展示目标、风险、将要执行的工具/写入、预算与成功标准。

### 2.5 `agent_outbox`

```text
message_id, user_id, goal_id?, task_id?, channel(daymind|ws|tauri|inbox),
dedup_key, payload_json(短), status(pending|sent|failed|dead),
attempts, next_attempt_at, sent_at, error_code
```

- 合并/限频/DND 在入队时判定；DayMind 失败回退 WS/站内。
- 非紧急 ≤3 次/小时、≤5 次/日；合并率目标 ≥95%。
- 死信可见、可重放；绝不重复发送。

## 3. API（提案）

用户 JWT：

```text
GET/POST      /api/v1/goals
GET/PUT       /api/v1/goals/{goal_id}
POST          /api/v1/goals/{goal_id}/pause|resume|abandon
GET           /api/v1/proposals?status=
POST          /api/v1/proposals/{id}/approve|reject|defer
GET           /api/v1/autonomy/policies
PUT           /api/v1/autonomy/policies/{id}
GET           /api/v1/autonomy/overview
POST          /api/v1/autonomy/pause-all|resume-all
```

内部（X-Internal-Key）：

```text
POST /api/v1/internal/inbox/events
GET  /api/v1/internal/inbox?status=&available_before=
POST /api/v1/internal/inbox/{id}/ack
POST /api/v1/internal/outbox/messages
GET  /api/v1/internal/outbox?status=
```

## 4. 事件（提案）

`goal_created/goal_updated/goal_paused/goal_resumed/goal_achieved/goal_abandoned`、
`inbox_received/inbox_deduplicated/inbox_dropped`、
`proposal_created/proposal_approved/proposal_rejected/proposal_deferred`、
`outbox_queued/outbox_sent/outbox_failed/outbox_dead`。

payload 只存 id/枚举/长度/哈希；不存正文或敏感内容。

## 5. 分卡（AA-07~AA-12）

| 卡 | 交付 | 依赖 | 验收 |
|---|---|---|---|
| AA-07 | goals 表/实体/API/状态机 | 契约冻结 | 目标跨 run 持久；无证据不得 achieved |
| AA-08 | inbox 表/去重/内部 API | AA-07 | 重复事件只处理一次；过载可观测 |
| AA-09 | 调度器/策略/预算/DND | AA-08 | 越界事件不创建任务；DND 违规 0 |
| AA-10 | outbox/合并/回退/死信 | AA-09 | 去重、合并、回退、死信可重放 |
| AA-11 | Autonomy Center 骨架 | AA-07–10 | 目标/提案/预算/暂停全部可操作 |
| AA-12 | proactive 适配 Outbox | AA-10 | 旧提醒迁移不重复发送 |

## 6. 决策点（需审查）

1. **首发范围**：只做 AA-07/08（目标+收件箱，只读事件）还是一次做 AA-07~11？
2. **触发源**：首发只接 timer + task_done，还是同时接 DayMind/file？
3. **审批模型**：外部写全部逐次审批，还是低风险白名单 + 预算内自动（L3 灰度）？
4. **通知默认**：DND 22:00–08:00、非紧急 3/h、5/day 是否采纳？
5. **与 H2 账本顺序**：Kernel 提案可能触发外部写，建议 H2 账本/重试先于 AA-09/10 的外部写放量。

## 7. 明确不做（本提案）

- 不新建第二套执行器/消息队列；Job 仍走 3A。
- 不让 Kernel 直接持有工具权限；仍走权限/审批/mandate。
- 不在缺少 H2 账本时放量外部写。
- 不默认开启 L3。