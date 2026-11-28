# K-J1 Java agent_goals API（AA-07）报告

- 日期：2026-11-29
- 结论：**完成**。`agent_goals` 实体/Mapper/Service/Controller 与 6 个 `goal_*` 同事务事件落地；
  `EventRegistry` 补齐全部 14 个 autonomy 事件并与 YAML 对拍；`verbot.autonomy.*` 配置登记。
  Gate `mvn -q -Dtest='AutonomyGoal*Test,EventRegistryContractTest' test` **23/23 通过**。
  未 commit/push；未改契约/迁移/schema/inbox/outbox/policies/Python/前端；未改 `.env`；未重启 8082。
- 真源：`doc/电子规划/ag/cards/K-J1-GOALS.md`；
  `doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md` §2.1/§3/§4/§5；
  `contracts/openapi/java-api.yaml` autonomy 路径与 schema；
  `contracts/events/canonical-events.yaml` 14 个 autonomy 事件。

## 1. 交付

### 1.1 新增代码（`backend-java/src/main/java/com/verbot/autonomy/goal/`）

| 层 | 文件 | 职责 |
|---|---|---|
| config | `config/AutonomyProperties.java` | `verbot.autonomy.*` 绑定（enabled/scheduler/goals/inbox/outbox/dnd；默认关） |
| entity | `entity/AgentGoal.java` | `agent_goals` 行（16 列；`budget_json` 以原始 JSON 文本承载） |
| mapper | `mapper/AgentGoalMapper.java` | 归属/行锁/配额计数/keyset 分页/条件 UPDATE（version） |
| service | `service/AutonomyGoalStatus.java` | 状态机白名单 + 事件名/语义键 |
| service | `service/AutonomyGoalService.java` | CRUD、幂等、乐观锁、上限、同事务事件 |
| service | `service/AutonomyGoalException.java` | 404/400/409（reason_code） |
| dto | `dto/AutonomyGoalView.java`、`...ListData`、`...CreateRequest`、`...PatchRequest` | 公共视图/请求（不含 user_id/内部字段） |
| controller | `controller/AutonomyGoalController.java`、`controller/AutonomyExceptionHandler.java` | 4 个用户端点 + 局部 409/404 映射 |

### 1.2 端点（JWT，`/api/v1/**` 由 SaToken 统一校验）

| 方法 | 路径 | 行为 |
|---|---|---|
| GET | `/api/v1/autonomy/goals` | `status` 可选；`limit` 1..100（默认 20）；`cursor` 不透明回传；稳定排序 `created_at DESC, id DESC` |
| POST | `/api/v1/autonomy/goals` | `title` 必填；status 固定 `active`、version=1；active 上限默认 5，超限 409 `AUTONOMY_GOAL_LIMIT_EXCEEDED` |
| GET | `/api/v1/autonomy/goals/{id}` | 目标公共视图；不存在/越权统一 404（40401，不枚举） |
| PATCH | `/api/v1/autonomy/goals/{id}` | 部分更新 status/title/success_criteria/priority/autonomy_level/budget_json/expires_at；version 可选乐观锁 |

- 归属只取 JWT `user_id`（`StpUtil.getLoginIdAsLong()`）；请求体不接收 `user_id`，公共视图不输出。
- 路径 id/limit/cursor 以字符串接收并在服务层校验 → 非法值 400（避免框架类型转换 500）。
- `success_criteria/budget_json/expires_at` 支持三态：缺省=不变、显式 `null`=清空、有值=写入。
- 状态机：`active→paused|achieved|abandoned`、`paused→active|abandoned`；`achieved/abandoned` 为终态。
  相同状态重复提交幂等 200（不递增 version、不重复发事件）；非法迁移 409
  `AUTONOMY_GOAL_STATE_CONFLICT`（`paused→achieved` 按契约字面仅允许 `active→achieved`）。
- 乐观锁：PATCH 带 `version` 时先校验；所有实际变更在行锁内条件 UPDATE（`version=version+1`），
  陈旧/并发 409 `AUTONOMY_VERSION_CONFLICT`。未带 version 时服务端仍 +1。
- `verbot.autonomy.enabled=false` **只关闭调度/执行**（K-S），不阻断用户 CRUD（契约明文；测试覆盖）。

### 1.3 事件（同事务，fail-closed）

| 触发 | 事件 | payload |
|---|---|---|
| POST | `goal_created` | `goal_id/status` |
| PATCH status=active（从 paused） | `goal_resumed` | `goal_id/status` |
| PATCH status=paused | `goal_paused` | `goal_id/status` |
| PATCH status=achieved | `goal_achieved` | `goal_id/status` |
| PATCH status=abandoned | `goal_abandoned` | `goal_id/status` |
| PATCH 非状态字段变更 | `goal_updated` | `goal_id/status/version` |

- 语义键与 YAML 一致（`goal:{id}:created|paused|resumed|achieved|abandoned`、
  `goal:{id}:updated:{version}`）；写入失败随业务事务回滚。
- `EventRegistry` 新增**全部 14 个** autonomy 事件（goal 6 + inbox 4 + outbox 4，inbox/outbox 供 K-J2），
  name/producer/critical/semantic_key/payload_required/sensitivity 与 YAML 逐条对拍。
- **契约 status 仍为 `planned`**（K-J1 禁改契约）：Java 按 YAML 原样登记 `PLANNED` 以保证
  `EventRegistryContractTest` 绿；K-C 报告建议的 `implemented` 需契约维护人/K-G 先改 YAML，再同步 Java。
- `EventRegistryContractTest.nonCriticalSetIsExplicit` 白名单加入 `inbox_received`/
  `inbox_deduplicated`/`outbox_queued`/`outbox_failed`；goal_* 与 inbox_dropped/inbox_decided/
  outbox_sent/outbox_dead 维持关键。

**事件落库口径（重要，见 §5 未决 2）**：`task_events.task_id` 为 NOT NULL，K-C 未建独立
autonomy 事件表，且 K-J1 禁改 schema/EventStore；goal 级事件以哨兵 `task_id=0` 写入
canonical `task_events`（`stream_id=task:0`），`user_id/agent_id` 按目标归属写入。事件 id 仍由
`evt-<sha256(producer|event_type|semantic_key)>` 幂等；同一 goal 的 pause/resume 二次发生按
契约语义键去重（只落首条）。

### 1.4 配置（`application.yml`）

```yaml
verbot:
  autonomy:
    enabled: ${VERBOT_AUTONOMY_ENABLED:false}
    scheduler:
      enabled: ${VERBOT_AUTONOMY_SCHEDULER_ENABLED:false}
    goals:
      max-active-per-user: ${VERBOT_AUTONOMY_MAX_ACTIVE_PER_USER:5}
    inbox:
      claim-limit: ${VERBOT_AUTONOMY_INBOX_CLAIM_LIMIT:20}
      lease-seconds: ${VERBOT_AUTONOMY_INBOX_LEASE_SECONDS:60}
    outbox:
      max-attempts: ${VERBOT_AUTONOMY_OUTBOX_MAX_ATTEMPTS:3}
    dnd:
      start: "${VERBOT_AUTONOMY_DND_START:22:00}"
      end: "${VERBOT_AUTONOMY_DND_END:08:00}"
```

- 默认 `enabled=false`/`scheduler.enabled=false`；仅登记，不注册调度器（K-S）。
- YAML 实测可解析（PyYAML：`verbot.autonomy` 7 组键齐全）。

## 2. 测试与原始输出

命令（Gate）：

```bash
cd backend-java
mvn -q -Dtest='AutonomyGoal*Test,EventRegistryContractTest' test
```

原始日志：

- `C:\Users\Lenovo\Desktop\Verbot\backend-java\mvn-test-kj1-gate.log`（`-q` 原样，exit=0）
- `C:\Users\Lenovo\Desktop\Verbot\backend-java\mvn-test-kj1.log`（同命令去 `-q`，含 surefire 汇总）

关键输出（`mvn-test-kj1.log`）：

```text
[INFO] Running com.verbot.autonomy.goal.config.AutonomyGoalPropertiesTest
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.goal.controller.AutonomyGoalApiContractTest
[INFO] Tests run: 4, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.goal.service.AutonomyGoalRealDbTest
[INFO] Tests run: 9, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.goal.service.AutonomyGoalStateMachineTest
[INFO] Tests run: 6, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.event.service.EventRegistryContractTest
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0
[INFO] Results:
[INFO] Tests run: 23, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
```

覆盖矩阵：

| 用例 | 类型 | 覆盖 |
|---|---|---|
| `AutonomyGoalPropertiesTest`（2） | 纯单测 | `verbot.autonomy.*` 默认关闭/默认值/覆盖绑定 |
| `AutonomyGoalStateMachineTest`（6） | 纯单测 | parse/终态/合法迁移/非法迁移/事件名/语义键 |
| `AutonomyGoalApiContractTest`（4） | 纯单测 | 视图 snake_case 无 user_id、Create/Patch 三态、404/400/409 映射 |
| `AutonomyGoalRealDbTest`（9） | 真库 `verbot_test` | 创建+事件、状态机幂等、乐观锁、active 上限、越权 404、分页/过滤/参数 400、字段清空、事件落库口径 |
| `EventRegistryContractTest`（2） | YAML 对拍 | 66 条事件逐字段一致；非关键白名单显式 |

真库用例隔离：只连 `verbot_test`（`RealDbTestSupport` guard）；每个用例前按 `user_id∈{1,2}`
清理目标、按 `task_id=0` 清理 `goal_*` 事件与 `task:0` 计数器；不触碰基线用户/其它业务行。

## 3. 未实测 / 未做

- **inbox/outbox 联动**（K-J2）：14 个事件已登记，但 inbox/outbox 写入、决策、Outbox 投递未实现。
- **K-S 调度器/策略/DND/预算执行**：`enabled`/`scheduler.enabled` 仅登记，未注册 `@Scheduled`。
- **真实 HTTP/浏览器 E2E**：控制器依赖 Sa-Token 登录上下文，本卡以服务层真库 + DTO/JSON 契约测试
  覆盖；真实 JWT→8082→MySQL E2E 由 K-G 执行（未重启 8082）。
- `agent_id` 归属未做跨用户校验（契约无对应错误码；仅存逻辑关联 id）。
- 未跑全量 `mvn test`（本次 Gate 定向；K-G 负责全量 CI）。

## 4. 回滚

1. 行为回滚：`verbot.autonomy.enabled=false`（默认）即关闭调度/执行；用户 CRUD 保留（契约要求）。
2. 代码回滚：还原本卡新增 `autonomy/goal/**`、`EventRegistry`、`EventRegistryContractTest`、
   `application.yml` 的改动；无 schema 变更、无迁移执行。
3. 数据清理（人工、非必须）：`DELETE FROM task_events WHERE task_id=0 AND event_type LIKE 'goal_%'`、
   `DELETE FROM task_event_streams WHERE stream_id='task:0'`、`DELETE FROM agent_goals WHERE ...`。

## 5. 未决 / 交接

1. **契约 status 仍 `planned`**：与 K-C 报告 §7.1「以 implemented 登记」冲突；K-J1 禁改契约，
   故以 YAML 为准登记 `PLANNED`。K-G/契约维护人把 `canonical-events.yaml` 翻为 `implemented` 后，
   `EventRegistry` 同步改 `Status.IMPLEMENTED` 即恢复一致。
2. **goal 事件哨兵 task_id=0**：`task_events.task_id NOT NULL`、无 autonomy 事件表、EventStore 不在
   K-J1 白名单。代价：所有 goal 事件共享 `task:0` 流（串行分配 seq）、task 维度查询/导出不会自然
   带出 goal 事件。建议 K-G 裁决：扩展 EventStore 支持 `goal:{goal_id}` 流，或后续迁移加
   autonomy 事件表（均需契约/迁移/EventStore 变更，超出 K-J1）。
3. **PATCH 同时改状态+字段**：本卡只发对应状态事件（不发 goal_updated），避免一次请求双事件；
   契约未细分，若前端需要 version 事件可再定。
4. **paused→achieved**：按契约字面（只列 `active→achieved`）判 409；若产品希望允许需改契约。
5. **controller 级 MockMvc/真实 HTTP 测试**：受 Sa-Token 上下文限制未做，K-G 真 E2E 覆盖。
6. 未 commit/push；未改 `.env`；未重启 8082。

## 6. 变更文件

- 新增 `backend-java/src/main/java/com/verbot/autonomy/goal/**`（12 个类）
- 新增 `backend-java/src/test/java/com/verbot/autonomy/goal/**`（4 个测试类）
- 修改 `backend-java/src/main/java/com/verbot/event/service/EventRegistry.java`
- 修改 `backend-java/src/test/java/com/verbot/event/service/EventRegistryContractTest.java`
- 修改 `backend-java/src/main/resources/application.yml`
- 新增日志 `backend-java/mvn-test-kj1.log`、`backend-java/mvn-test-kj1-gate.log`
- 本报告 `doc/电子规划/ag/report/K-J1-报告.md`