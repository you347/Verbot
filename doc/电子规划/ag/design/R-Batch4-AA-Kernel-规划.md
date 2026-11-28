# R-Batch4 规划：AutoAgent Kernel AA-07~AA-12

- 日期：2026-11-28
- 基线：`f58082c`（3A/3B/2.5/3C 已提交；未推送）
- 真源：`doc/autoagent.md` §4.2/§5.1/§6/§7.3；本规划覆盖早先 `AA-Kernel-契约冻结提案.md` 的字段草案
- 定位：在 3A/3B/3C 的耐久执行、Job UI、工具账本之上，建立持久目标、事件收件箱、策略/预算/DND、Outbox 与 Autonomy Center
- 纪律：先契约后并行；单写者；新能力默认关闭；不 commit/push

## 1. 范围与分期

| 期 | 卡 | 交付 | 依赖 |
|---|---|---|---|
| K1 | K-C | 4 张表 + 事件/API/配置契约 + additive 迁移 | 无 |
| K1 | K-J1 | `agent_goals` 实体/API（AA-07） | K-C |
| K1 | K-J2 | `agent_inbox`/`agent_policies`/`agent_outbox` API（AA-08/10） | K-J1 |
| K1 | K-F | Autonomy Center 骨架（AA-11） | K-C（契约） |
| K2 | K-S | 调度器/策略/预算/DND（AA-09） | K-J1/J2 |
| K2 | K-A12 | proactive 适配 Outbox（AA-12） | K-J2 |
| K3 | K-G | Gate：契约/单测/真实 E2E/CI | K1/K2 |

> 提案使用 `agent_proposals` 独立表；按 autoagent §5.1/§6，本规划**不建独立提案表**，提案使用 `agent_inbox.event_type='proposal'`，决策走 `/autonomy/inbox/{id}/decision`。

## 2. 数据模型（K-C 冻结）

### 2.1 `agent_goals`

```text
id BIGINT PK, user_id, agent_id NULL, title VARCHAR(255), objective TEXT,
success_criteria TEXT, status VARCHAR(16) (active|paused|achieved|abandoned),
priority INT DEFAULT 50, autonomy_level VARCHAR(16) DEFAULT 'L2',
budget_json JSON, next_action_at DATETIME(3), expires_at DATETIME(3),
current_task_id BIGINT NULL, version INT DEFAULT 1,
created_at/updated_at DATETIME(3)
索引 (user_id,status)、 (status,next_action_at)
```

### 2.2 `agent_inbox`

```text
id BIGINT PK, user_id, goal_id NULL, event_type VARCHAR(64),
source VARCHAR(64), source_id VARCHAR(128), payload_json JSON,
dedupe_key CHAR(64) UNIQUE, status VARCHAR(16)
(pending|processing|done|dropped|failed),
available_at DATETIME(3), claimed_by VARCHAR(64) NULL,
lease_until DATETIME(3) NULL, attempts INT DEFAULT 0, last_error VARCHAR(512),
created_at/updated_at/processed_at DATETIME(3)
索引 (status,available_at)、 (user_id,event_type)、 (goal_id)
```

- `dedupe_key = sha256(event_type|source|source_id|user_id)`；重复写入返回已有行。
- 提案：`event_type='proposal'`，payload 含 goal_id/task_id/plan_hash/risk/summary；同一 goal pending 提案最多 1 条（服务层事务校验）。

### 2.3 `agent_policies`

```text
id BIGINT PK, user_id, scope_type VARCHAR(16) (user|goal|agent),
scope_id BIGINT NULL, autonomy_level VARCHAR(16) DEFAULT 'L2',
allowed_tools_json JSON, budget_json JSON, dnd_json JSON,
enabled TINYINT DEFAULT 1, version INT DEFAULT 1, created_at/updated_at
唯一 (user_id, scope_type, scope_id)
```

默认：DND 22:00–08:00；非紧急 3/h、5/day；外部写必须审批。

### 2.4 `agent_outbox`

```text
id BIGINT PK, user_id, channel VARCHAR(16) (daymind|ws|tauri|inbox),
priority VARCHAR(8) (high|normal|low), title VARCHAR(255), body TEXT,
dedupe_key CHAR(64) UNIQUE, status VARCHAR(12) (pending|sent|failed|dead),
next_attempt_at DATETIME(3), expires_at DATETIME(3),
related_task_id BIGINT NULL, attempts INT DEFAULT 0, last_error VARCHAR(512),
sent_at/created_at/updated_at DATETIME(3)
索引 (status,next_attempt_at)、 (user_id,created_at)
```

## 3. API（K-C 冻结）

用户 JWT：

```text
GET/POST   /api/v1/autonomy/goals
GET/PATCH  /api/v1/autonomy/goals/{id}        # status/pause/resume/abandon
GET        /api/v1/autonomy/inbox?status=&event_type=
POST       /api/v1/autonomy/inbox/{id}/decision  # approve|reject|defer
GET        /api/v1/autonomy/outbox?status=
GET/PUT    /api/v1/autonomy/policies           # user scope
GET        /api/v1/autonomy/overview
POST       /api/v1/autonomy/pause-all | resume-all
```

内部（X-Internal-Key）：

```text
POST /api/v1/internal/inbox/events
GET  /api/v1/internal/inbox?status=&available_before=
POST /api/v1/internal/inbox/{id}/claim
POST /api/v1/internal/inbox/{id}/ack
POST /api/v1/internal/outbox/messages
GET  /api/v1/internal/outbox?status=
POST /api/v1/internal/outbox/{id}/mark-sent|mark-failed
```

约定：不存在/越权统一 404；提案决策幂等；`pause-all` 只影响自主能力，不停止用户任务。

## 4. 事件（K-C）

`goal_created/goal_updated/goal_paused/goal_resumed/goal_achieved/goal_abandoned`、
`inbox_received/inbox_deduplicated/inbox_dropped/inbox_decided`、
`outbox_queued/outbox_sent/outbox_failed/outbox_dead`。
payload 只存 id/枚举/长度/哈希；正文不入 event。

## 5. 配置

```yaml
verbot.autonomy.enabled: false
verbot.autonomy.scheduler.enabled: false
verbot.autonomy.goals.max-active-per-user: 5
verbot.autonomy.inbox.claim-limit: 20
verbot.autonomy.inbox.lease-seconds: 60
verbot.autonomy.outbox.max-attempts: 3
verbot.autonomy.dnd.start: "22:00"
verbot.autonomy.dnd.end: "08:00"
```

Python：`AUTONOMY_ENABLED=false`、`AUTONOMY_SCHEDULER_ENABLED=false`、`AUTONOMY_POLL_SECONDS=30`。

## 6. 卡与泳道

```text
Wave 0：
  K-C  契约/迁移/schema/events/config（唯一 DB/契约写者）
  K-F  Autonomy Center 骨架（只读契约 + 前端）
Wave 1：
  K-J1 goals 实体/API（K-C 后）
Wave 2：
  K-J2 inbox/policies/outbox API（K-J1 后）
Wave 3：
  K-S 调度器/策略/DND（Java @Scheduled；默认关）
  K-A12 proactive → Outbox（Python；默认旁路开关）
Wave 4：
  K-G Gate（契约/单测/真实 E2E/CI）
```

## 7. Gate

- 目标跨 run 持久；pause/resume/abandon 幂等；越权 404。
- 同 dedupe 事件只落一行；提案同 goal pending 最多 1；决策幂等。
- Outbox 去重/合并/限频/DND/回退/死信；不重复发送。
- 调度器默认关闭；越界事件不创建任务；pause-all 生效。
- Autonomy Center 可查看目标/提案/预算/停止全部；真实浏览器证据。
- 全量 CI。

## 8. 明确不做

- L3 自动外部写放量；先只读/低风险可逆。
- 独立提案表；使用 inbox proposal。
- 24 小时模型空转；事件驱动短 run。
- 第二套 Job/消息队列；复用 3A Job。