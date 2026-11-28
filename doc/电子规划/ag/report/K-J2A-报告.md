# K-J2A Java agent_inbox + agent_policies 报告（AA-08 / 政策）

- 日期：2026-11-29
- 结论：**完成（inbox + policies 部分；outbox 不在本卡范围）**。
  `agent_inbox` 内部写入去重/到期查询/claim 租约/ack、用户列表与决策、
  `agent_policies` user scope GET/PUT 全部落地；事件按 K-C 契约同事务写入。
  Gate `mvn -q -Dtest='AutonomyInbox*Test,AutonomyPolicy*Test,EventRegistryContractTest' test`
  **26/26 通过**（exit=0）。未 commit/push；未改契约/迁移/schema/goal/outbox/Python/前端/
  EventRegistry；未改 `.env`；未重启 8082。
- 真源：`doc/电子规划/ag/cards/K-J2-INBOX-OUTBOX.md`（只做 inbox/policies）；
  `doc/电子规划/ag/report/K-C-报告.md`、`K-J1-报告.md`；
  `contracts/openapi/java-api.yaml` autonomy inbox/policies 路径与 schema；
  `database/migrations/2026-11-28_autonomy_kernel.sql`。

## 1. 端点

### 1.1 用户 JWT（2 个）

| 方法 | 路径 | 行为 |
|---|---|---|
| GET | `/api/v1/autonomy/inbox` | `status`/`event_type`/`limit`/`cursor`；稳定排序 `created_at DESC, id DESC`；公共视图不含 `user_id/claimed_by/lease_until/dedupe_key`，保留 `attempts/last_error`（契约） |
| POST | `/api/v1/autonomy/inbox/{id}/decision` | `approve/reject/defer`；仅 proposal；幂等；不存在/越权 404（40401，不枚举） |

### 1.2 内部 X-Internal-Key（4 个，挂 `/api/v1/internal/**`，复用既有拦截器）

| 方法 | 路径 | 行为 |
|---|---|---|
| POST | `/api/v1/internal/inbox/events` | `dedupe_key=sha256(event_type\|source\|source_id\|user_id)`；重复返回已有行 + `deduplicated=true`；首写发 `inbox_received`，重复发 `inbox_deduplicated` |
| GET | `/api/v1/internal/inbox` | `status`（缺省 pending）/`available_before`（缺省 now）/`limit`（受 `inbox.claim-limit` 钳制）；`available_at ASC, id ASC`；内部视图含租约/去重字段 |
| POST | `/api/v1/internal/inbox/{id}/claim` | 单赢家条件 UPDATE；`available_at<=now` 且租约未生效；成功写 `claimed_by/lease_until=now+lease_seconds`（缺省 60）、`attempts+1`、`processing` |
| POST | `/api/v1/internal/inbox/{id}/ack` | `done/dropped/failed`；清租约、写 `processed_at`；同 outcome 幂等、不同 outcome 409；`dropped` 发 `inbox_dropped` |

- 开关：内部 4 端点受 `verbot.autonomy.enabled` 控制，关闭时 **503 `AUTONOMY_DISABLED`**
  （契约明文；复用 50001）。用户列表/决策/策略不受影响（与 K-J1 口径一致）。
- 路径 id/limit/cursor/status 均由字符串接收并在服务层校验 → 非法 400，避免框架转换 500。

### 1.3 用户策略（2 个）

| 方法 | 路径 | 行为 |
|---|---|---|
| GET | `/api/v1/autonomy/policies` | 返回 user scope 单对象；未配置返回默认（`id=null`、`version=0`、L2、`enabled=true`、DND 22:00–08:00、预算/工具 null） |
| PUT | `/api/v1/autonomy/policies` | 新建或整体替换 user scope 单行；`version` 可选乐观锁（0/缺省不校验，不一致 409 `AUTONOMY_VERSION_CONFLICT`） |

## 2. 状态机 / 关键语义

### 2.1 inbox 状态

```text
pending ──claim──> processing ──ack(done/dropped/failed)──> done/dropped/failed
   │                    │
   │                    └─租约过期后可被重新 claim（attempts+1）
   ├──decision(approve)──> done
   ├──decision(reject)───> dropped
   └──decision(defer)────> pending（available_at = now + 1h）
```

- `done/dropped/failed` 为终态；claim 仅 pending/processing，终态 409 `AUTONOMY_INBOX_NOT_CLAIMABLE`。
- claim 并发只有一个 UPDATE 命中（行锁 + 条件）；其余锁定读分类为
  `AUTONOMY_INBOX_LEASE_HELD`（租约未过期）或 `AUTONOMY_INBOX_NOT_CLAIMABLE`（未到期）。
- ack：终态同 outcome 幂等 200（不发事件）；终态异 outcome 409 `AUTONOMY_INBOX_ACK_CONFLICT`；
  活动态必须 `claimed_by` 匹配且 `lease_until > now`，否则 409 `AUTONOMY_INBOX_LEASE_LOST`。
- ack `dropped` 事件 `reason_code` 固定 `acked_dropped`（契约 payload 要求短码；请求无 reason 字段）。

### 2.2 决策（提案）

- 仅 `event_type=proposal`；非 proposal → 409 `AUTONOMY_INBOX_NOT_DECIDABLE`；
  仅 `pending` 可首次决策（`processing/failed` 均 409）。
- **决策标记持久化**：K-C 表结构无 decision 列，标记写入 `payload_json.decision`
  （可选 `payload_json.decision_reason`，用户可见；事件 payload 不含 reason）。
- 同一 decision 重复提交 200（不重复发 `inbox_decided`、不覆盖原 decision_reason）；
  已有不同 decision → 409 `AUTONOMY_INBOX_ALREADY_DECIDED`（defer 之后再 approve/reject 亦按契约
  字面判冲突）。
- 同事务发 `inbox_decided`（payload `inbox_id/event_type/decision`）；defer 的
  `available_at` 固定推迟 **1 小时**（契约未定义时长，见 §6）。

### 2.3 提案唯一（同 goal pending 最多 1）

- K-C 未建部分唯一索引；服务层在事务内：锁 `users` 行 → 同 dedupe 重放判定（返回已有行）
  → `COUNT(*) ... event_type='proposal' AND goal_id=? AND status='pending'`。
- 冲突返回 **409 `AUTONOMY_INBOX_PROPOSAL_PENDING`**（服务层保护；K-C 契约未列该 reason_code，
  见 §6）。`goal_id` 为空的提案不参与唯一约束。
- 决策（approve/reject）后 pending 计数归零，可提交同 goal 新提案。

### 2.4 去重

- 键：`sha256(event_type|source|source_id|user_id)` UTF-8 小写 64 hex。
- UNIQUE 兜底：INSERT 命中唯一键后改用 `SELECT ... FOR UPDATE` 锁定读返回最新已提交行
  （避免 REPEATABLE READ 快照看不到并发事务提交行）；不覆盖首写字段。
- 已进入终态的提案若以同一 dedupe_key 再次提交，返回终态已有行（deduplicated=true），
  生产者需用新 `source_id` 表达新提案（见 §6）。

### 2.5 policies

- **单行**：服务层事务内先 `SELECT id FROM users ... FOR UPDATE`，再锁定读全部 user scope 行；
  保留最小 id、删除历史重复 NULL 行（K-C 实测唯一键不判 NULL），随后整体替换。
- 默认值：`autonomy_level` 缺省 L2；`enabled` 缺省 true；`dnd_json` 缺 start/end 时用
  `verbot.autonomy.dnd.*` 补齐；未配置策略 GET 不落库。
- JSON 校验（400）：
  - `dnd_json.start/end` 必须 `HH:mm`；`max_per_hour/max_per_day` 出现时必须正整数；
  - `budget_json` 常用键 `tokens/cost/minutes/tool_calls/concurrency` 出现时必须非负数值；
  - `allowed_tools_json` 的 `tools/allow/deny` 出现时必须字符串数组；
  - 契约 `additionalProperties: true`，未知扩展键放行。
- 策略**无 canonical 事件**（`canonical-events.yaml` 只有 goal_*/inbox_*/outbox_*，无 policy_*），
  本卡不发射任何策略事件（事件同事务要求仅适用于 inbox）。

## 3. 事件（同事务，fail-closed）

| 触发 | 事件 | semantic_key | payload |
|---|---|---|---|
| 内部首写 | `inbox_received` | `inbox:{id}:received` | inbox_id/event_type/source |
| 重复写入 | `inbox_deduplicated` | `inbox:{id}:deduplicated` | inbox_id/event_type |
| ack dropped | `inbox_dropped` | `inbox:{id}:dropped` | inbox_id/event_type/reason_code |
| 决策 | `inbox_decided` | `inbox:{id}:decided:{decision}` | inbox_id/event_type/decision |

- 与 K-J1 相同，`task_events.task_id` NOT NULL 且未建 autonomy 事件表，事件写 canonical
  `task_id=0` 哨兵流（`stream_id=task:0`）；`user_id` 按行归属，actor 内部=`system`、决策=`user`。
- 事件 `event_id` 由 EventStore 按语义键幂等；重复去重写入只落首条 `inbox_deduplicated`。
- `EventRegistry` 未改动（K-J1 已登记全部 14 事件，status 仍按契约 YAML 为 planned）。

## 4. 测试与原始输出

命令（Gate）：

```bash
cd backend-java
mvn -q -Dtest='AutonomyInbox*Test,AutonomyPolicy*Test,EventRegistryContractTest' test
```

原始日志：

- `C:\Users\Lenovo\Desktop\Verbot\backend-java\mvn-test-kj2a-gate.log`（`-q` 原样，exit=0）
- `C:\Users\Lenovo\Desktop\Verbot\backend-java\mvn-test-kj2a.log`（同命令去 `-q`，含 surefire 汇总）
- `C:\Users\Lenovo\Desktop\Verbot\backend-java\mvn-test-kj2a-policy.log`（迭代期单类回归，exit=0）

关键输出（`mvn-test-kj2a.log`）：

```text
[INFO] Running com.verbot.autonomy.inbox.controller.AutonomyInboxApiContractTest
[INFO] Tests run: 5, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.inbox.service.AutonomyInboxRealDbTest
[INFO] Tests run: 9, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.policy.controller.AutonomyPolicyApiContractTest
[INFO] Tests run: 4, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.policy.service.AutonomyPolicyRealDbTest
[INFO] Tests run: 6, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.event.service.EventRegistryContractTest
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0
[INFO] Tests run: 26, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
```

覆盖矩阵：

| 用例 | 类型 | 覆盖 |
|---|---|---|
| `AutonomyInboxRealDbTest`（9） | 真库 `verbot_test` | 写入去重（deduplicated/首写不覆盖/`inbox_deduplicated` 幂等/不同 source_id 新行）、参数 400、503 开关、到期查询（available_at/排序/claim-limit 钳制/非法参数）、claim 单赢家（2 线程并发）+ attempts+1 + 租约占用 409 + 过期重领 + 终态不可领 + 404、ack 幂等/ACK_CONFLICT/LEASE_LOST/dropped 事件与 reason_code/failed last_error、提案唯一（同 goal 409、同 dedupe 重放、决策释放）、决策 approve/reject/defer 幂等与冲突、processing 不可决策、跨用户 404、列表过滤/分页/cursor、事件哨兵流与归属 |
| `AutonomyPolicyRealDbTest`（6） | 真库 `verbot_test` | 默认策略不落库、PUT 创建/整体替换/默认回填、乐观锁（99 冲突 / 1 成功 / 0 不校验 / 缺行带 version 冲突）、历史 NULL 重复行收敛为单行、DND/预算/工具 JSON 校验与扩展键、跨用户隔离 |
| `AutonomyInboxApiContractTest`（5） | 纯单测 | 公共/内部视图 snake_case 与字段边界、请求体、异常 404/400/409/503、dedupe_key/枚举 |
| `AutonomyPolicyApiContractTest`（4） | 纯单测 | 默认/已配置策略视图、PUT 请求、异常 400/409 |
| `EventRegistryContractTest`（2） | YAML 对拍 | 66 事件逐字段一致；非关键白名单显式 |

真库隔离：只连 `verbot_test`（`RealDbTestSupport` guard）；每个用例前按 `user_id∈{1,2}` 清理
`agent_inbox`/`agent_policies`，按 `task_id=0 AND event_type LIKE 'inbox_%'` 清理事件；
不触碰基线用户/其它业务行。

## 5. 变更文件

- 新增 `backend-java/src/main/java/com/verbot/autonomy/inbox/**`（entity/mapper/service/dto/controller，17 个类）
- 新增 `backend-java/src/main/java/com/verbot/autonomy/policy/**`（entity/mapper/service/dto/controller，8 个类）
- 新增 `backend-java/src/test/java/com/verbot/autonomy/inbox/**`、`.../policy/**`（4 个测试类）
- 新增日志 `backend-java/mvn-test-kj2a-gate.log`、`mvn-test-kj2a.log`、`mvn-test-kj2a-policy.log`
- 本报告 `doc/电子规划/ag/report/K-J2A-报告.md`

未改：契约、迁移、schema、`autonomy/goal/**`、`autonomy/outbox/**`、`EventRegistry`、
Python/前端、`.env`；未 commit/push；未重启 8082。

## 6. 未实测 / 未决 / 交接

1. **契约外的 reason_code**：`AUTONOMY_INBOX_PROPOSAL_PENDING`（409）用于同 goal pending 提案
   唯一保护；契约 internal create 只列 400/401/503。建议 K-G/契约维护人评估是否补入契约。
2. **决策标记存储**：K-C 表无 decision 列（禁改 schema），决策写入 `payload_json.decision/
   decision_reason`；若后续需要按决策查询/统计，需契约+迁移增列。
3. **defer 时长**：契约未定义推迟窗口，本卡固定 1 小时（常量 `DEFER_DELAY`）；K-S 如需按 DND/
   预算计算，需契约补充。
4. **时间精度**：`available_at/lease_until` 为 DATETIME(3)，判断使用 JVM `LocalDateTime.now()`；
   多节点部署需考虑时钟偏差（当前默认单实例）。
5. **内部列表游标**：契约 `InternalAutonomyInboxListData.next_cursor` 当前恒为 null（端点无 cursor
   参数），如 Python 需要分页需契约增补。
6. **真实 HTTP/JWT E2E**：控制器依赖 Sa-Token 登录上下文，本卡以服务层真库 + DTO/JSON 契约测试
   覆盖；真实 JWT→8082→MySQL、内部 X-Internal-Key 头链路由 K-G 执行（未重启 8082）。
7. **并发测试强度**：claim 并发仅 2 线程真实库；未做多节点/长租约/时钟漂移压测。
8. **outbox**：不在本卡范围（K-J2 剩余部分），`AutonomyOutbox*Test` 未实现/未跑。
9. **策略默认限流**：契约文字「非紧急 3/h、5/day；外部写必须审批」未物化为 dnd_json；
   GET 默认仅返回 `{"start","end"}`（schema 描述口径），限流/审批语义由 K-S 解释。
10. 未跑全量 `mvn test`（本次 Gate 定向；K-G 负责全量 CI）。

## 7. 回滚

1. 行为回滚：`verbot.autonomy.enabled=false`（默认）→ 内部 inbox 4 端点 503，调度/执行关闭；
   用户列表/决策/policies 按契约保持可用。
2. 代码回滚：删除本卡新增 `autonomy/inbox/**`、`autonomy/policy/**` 与 4 个测试类；
   无契约/迁移/schema 变更，无需 DB 回滚。
3. 数据清理（人工、非必须）：
   `DELETE FROM agent_inbox WHERE ...; DELETE FROM agent_policies WHERE scope_type='user' AND ...;`
   `DELETE FROM task_events WHERE task_id=0 AND event_type LIKE 'inbox_%';`
   （清理前确认无生产提案/策略依赖；`task:0` 流计数器可保留）