# K-J2B Java agent_outbox 报告（AA-10）

- 日期：2026-11-29
- 结论：**完成（outbox 部分）**。`agent_outbox` 内部入队去重/到期查询/mark-sent 幂等/
  mark-failed（attempts + 指数退避 + 死信）、用户历史查询全部落地；事件
  `outbox_queued/outbox_sent/outbox_failed/outbox_dead` 与业务同事务写入，payload 只含
  id/枚举/计数/短码，正文不入事件/日志。定向 Gate **15/15 通过**（exit=0），
  K-J2 合并回归 **39/39 通过**（exit=0）。未 commit/push；未改契约/迁移/schema/
  goal/inbox/policy/Python/前端/EventRegistry；未改 `.env`；未重启 8082。
- 真源：`doc/电子规划/ag/cards/K-J2-INBOX-OUTBOX.md`（只做 outbox）；
  `doc/电子规划/ag/report/K-C-报告.md`、`K-J2A-报告.md`；
  `contracts/openapi/java-api.yaml` autonomy outbox 路径与 schema；
  `database/migrations/2026-11-28_autonomy_kernel.sql`。

## 1. 端点

### 1.1 用户 JWT（1 个）

| 方法 | 路径 | 行为 |
|---|---|---|
| GET | `/api/v1/autonomy/outbox` | `status`/`limit`/`cursor`；稳定排序 `created_at DESC, id DESC`；公共视图不含 `user_id/dedupe_key`，保留 `body/attempts/last_error`（K-C 报告 + schema） |

### 1.2 内部 X-Internal-Key（4 个，挂 `/api/v1/internal/**`，复用既有拦截器）

| 方法 | 路径 | 行为 |
|---|---|---|
| POST | `/api/v1/internal/outbox/messages` | 生产者提供 `dedupe_key`（`^[0-9a-f]{64}$`，UNIQUE）；重复入队返回已有行 + `deduplicated=true`；首写同事务发 `outbox_queued`；本端点只入队不发送 |
| GET | `/api/v1/internal/outbox` | `status`（缺省 pending）/`limit`（1..100）；只返回 `next_attempt_at<=now` 且未过期（`expires_at` 为空或未来）的消息；`next_attempt_at ASC, id ASC` |
| POST | `/api/v1/internal/outbox/{id}/mark-sent` | `sent_at` 可选（缺省 now）；写 `status=sent/sent_at`、清 `next_attempt_at`；重复回写幂等 200（不重复发事件）；已 dead 409；同事务发 `outbox_sent` |
| POST | `/api/v1/internal/outbox/{id}/mark-failed` | `attempts+1`；`retryable=true` 且 `attempts < max-attempts`（默认 3）→ `failed` + 退避 + `outbox_failed`；否则 → `dead` + `outbox_dead`；已 sent/dead 409；`last_error` 只存脱敏摘要（≤512） |

- 开关：内部 4 端点受 `verbot.autonomy.enabled` 控制，关闭时 **503 `AUTONOMY_DISABLED`**
  （契约明文；复用 50001）。用户历史查询不受影响（与 K-J1/K-J2A 口径一致）。
- 路径 id/limit/cursor/status 均由字符串接收并在服务层校验 → 非法 400，避免框架转换 500。

## 2. 状态机 / 关键语义

### 2.1 投递状态

```text
pending ──mark-sent──────────────────────────────> sent
   │                                                  ▲
   ├──mark-failed(retryable, attempts<max)──> failed ─┘
   │        │ next_attempt_at = now + backoff
   │        └──mark-failed(attempts>=max 或 retryable=false)──> dead
   └──mark-failed(retryable=false)────────────────────────────> dead
```

- `pending/failed` 为活动态；`sent/dead` 为终态。`sent` 重复 mark-sent 幂等 200；
  `dead` 回写 sent 或再 mark-failed → 409 `AUTONOMY_OUTBOX_STATE_CONFLICT`；
  `sent` 回写 failed → 409 同码。
- **退避**：`30s * 2^(attempts-1)`，封顶 1h；请求 `retry_after_seconds`（0..86400）优先。
  `max-attempts` 取 `verbot.autonomy.outbox.max-attempts`（默认 3，服务层下限 1）。
- **过期不投递**：内部到期查询过滤 `expires_at <= now`；过期行保留原状态（不自动 dead），
  用户历史仍可见。canonical 无“过期”事件，未发射事件（见 §6）。
- **脱敏**：`last_error` 若包含本条 `body` 原文则替换为 `[body]`，再截断到 512；
  日志只打印 `outbox_id/user_id/channel/status/attempts`，不打印 `title/body/last_error/dedupe_key`。
- **并发**：mark-failed 为行锁 + `status IN ('pending','failed') AND attempts=expectedAttempts`
  条件 UPDATE，防并发重复自增；mark-sent 为行锁 + 活动态条件 UPDATE。

### 2.2 去重

- 键由生产者提供（64 位小写十六进制，大小写/长度非法 400），表 UNIQUE 兜底。
- INSERT 命中唯一键后改用 `SELECT ... FOR UPDATE` 锁定读返回最新已提交行（避免
  REPEATABLE READ 快照看不到并发事务提交行）；不新建、不覆盖首写字段、不发事件。
- 去重是**全表唯一**（契约 UNIQUE(dedupe_key)）：跨用户重复键返回已有行；内部生产者可信。

## 3. 事件（同事务，fail-closed）

| 触发 | 事件 | semantic_key | payload |
|---|---|---|---|
| 首次入队 | `outbox_queued` | `outbox:{id}:queued` | outbox_id/channel/status |
| mark-sent 首次成功 | `outbox_sent` | `outbox:{id}:sent` | outbox_id/channel/status |
| mark-failed 可重试 | `outbox_failed` | `outbox:{id}:failed:{attempts}` | outbox_id/attempts/error_code |
| mark-failed 进死信 | `outbox_dead` | `outbox:{id}:dead` | outbox_id/attempts/error_code |

- `error_code` 固定短码 `delivery_failed`（请求无 code 字段；契约 payload 要求 error_code）。
- 哨兵流 `task_id=0`（`stream_id=task:0`），`user_id` 按行归属，actor=`system`；
  `event_id` 由 EventStore 按语义键幂等（重复回写不重复发事件）。
- `EventRegistry` 未改动（K-J1 已登记全部 14 事件，status 仍按契约 YAML 为 planned）。

## 4. 测试与原始输出

### 4.1 定向 Gate（本卡要求）

```bash
cd backend-java
mvn -q -Dtest='AutonomyOutbox*Test,EventRegistryContractTest' test
```

原始日志：

- `C:\Users\Lenovo\Desktop\Verbot\backend-java\mvn-test-kj2b-gate.log`（`-q` 原样，exit=0）
- `C:\Users\Lenovo\Desktop\Verbot\backend-java\mvn-test-kj2b.log`（同命令去 `-q`，含 surefire 汇总）

```text
[INFO] Running com.verbot.autonomy.outbox.controller.AutonomyOutboxApiContractTest
[INFO] Tests run: 5, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.outbox.service.AutonomyOutboxRealDbTest
[INFO] Tests run: 8, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.event.service.EventRegistryContractTest
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0
[INFO] Tests run: 15, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
```

### 4.2 K-J2 合并回归（附加）

```bash
mvn -q -Dtest='AutonomyInbox*Test,AutonomyOutbox*Test,AutonomyPolicy*Test,EventRegistryContractTest' test
```

- 日志：`backend-java/mvn-test-kj2b-fullgate.log`（exit=0）
- 计数：inbox 5+9、outbox 5+8、policy 4+6、EventRegistry 2 = **39/39，0 failure/0 skip**。

### 4.3 覆盖矩阵

| 用例 | 类型 | 覆盖 |
|---|---|---|
| `AutonomyOutboxRealDbTest`（8） | 真库 `verbot_test` | 入队去重（deduplicated/首写不覆盖/不重复发事件/不同键新行）、参数 400（user/channel/priority/title/dedupe/related_task）、503 开关、到期与过期过滤/排序/limit、mark-sent 与重复幂等/dead 409/404/400、mark-failed attempts 1→failed、2→failed、3→dead、outbox_failed/outbox_dead payload、retryable=false 直接死信、retry_after 优先、正文脱敏、终态冲突、用户历史过滤/分页/跨用户 cursor 400、事件哨兵流与归属 |
| `AutonomyOutboxApiContractTest`（5） | 纯单测 | 公共视图 snake_case 与字段边界（无 user_id/dedupe_key）、内部视图含内部字段、InternalListData 仅 messages、三类请求体、异常 404/400/409/503、状态枚举 |
| `EventRegistryContractTest`（2） | YAML 对拍 | 66 事件逐字段一致；非关键白名单显式 |

真库隔离：只连 `verbot_test`（`RealDbTestSupport` guard）；每个用例前按 `user_id∈{1,2}` 清理
`agent_outbox`，按 `task_id=0 AND event_type LIKE 'outbox_%'` 清理事件；不触碰基线用户/其它业务行。

## 5. 变更文件

- 新增 `backend-java/src/main/java/com/verbot/autonomy/outbox/**`（entity/mapper/service/dto/controller，16 个类）
- 新增 `backend-java/src/test/java/com/verbot/autonomy/outbox/**`（2 个测试类）
- 新增日志 `backend-java/mvn-test-kj2b-gate.log`、`mvn-test-kj2b.log`、`mvn-test-kj2b-fullgate.log`
- 本报告 `doc/电子规划/ag/report/K-J2B-报告.md`

未改：契约、迁移、schema、`autonomy/goal/**`、`autonomy/inbox/**`、`autonomy/policy/**`、
`EventRegistry`、Python/前端、`.env`；未 commit/push；未重启 8082。

## 6. 未实测 / 未决 / 交接

1. **契约描述与 schema 不一致**：用户 outbox 路径描述写“公共视图不返回 attempts/last_error”，
   但 `AutonomyOutboxItem` schema 明确列出两字段，且 K-C 报告口径为“仅保留用户可见的
   attempts/last_error”。本卡按 schema + K-C 报告返回两字段，建议契约维护人统一文字。
2. **退避常量未在契约定义**：本卡取 30s 指数、封顶 1h，`retry_after_seconds` 优先；
   如 K-S 需要不同曲线需契约补充。
3. **error_code 值**：请求只有 `error_message`，事件 required 含 `error_code`，本卡固定
   `delivery_failed`；如需要区分渠道/错误类别需契约增补。
4. **过期行处理**：过期 pending/failed 仅从内部到期查询排除，不自动转 dead、不发事件
   （canonical 无过期事件）；是否自动死信由 K-S/契约决定。
5. **内部列表无 `due_before`/游标**：契约 `internalOutboxList` 只有 status/limit，本卡以
   服务端 `now` 判定到期；如 Python 需要批量窗口需契约增补。
6. **mark-failed 审计**：`last_error` 保留最近一次失败摘要；成功后不清空（契约未要求）。
7. **真实 HTTP/JWT E2E**：控制器依赖 Sa-Token 登录上下文与 X-Internal-Key 拦截器，
   本卡以服务层真库 + DTO/JSON 契约测试覆盖；真实 JWT→8082→MySQL、内部头链路由 K-G 执行
   （未重启 8082）。
8. **并发强度**：mark-failed 采用行锁 + attempts 条件保证不重复自增，但未做多节点/压测；
   入队去重仅用真库单线程重复 + 唯一键路径覆盖。
9. 未跑全量 `mvn test`（本次定向 Gate + K-J2 合并回归；K-G 负责全量 CI）。

## 7. 回滚

1. 行为回滚：`verbot.autonomy.enabled=false`（默认）→ 内部 4 端点 503；用户历史查询保持可用。
2. 代码回滚：删除本卡新增 `autonomy/outbox/**` 与 2 个测试类；
   无契约/迁移/schema 变更，无需 DB 回滚。
3. 数据清理（人工、非必须）：
   `DELETE FROM agent_outbox WHERE ...;`
   `DELETE FROM task_events WHERE task_id=0 AND event_type LIKE 'outbox_%';`
   （清理前确认无生产主动消息依赖；`task:0` 流计数器可保留）