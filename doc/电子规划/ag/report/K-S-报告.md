# K-S Java 调度器/策略/预算/DND（AA-09）报告

- 日期：2026-11-29
- 结论：**完成（第一切片）**。新增纯策略评估 `autonomy/policy/eval/**` 与只读调度器
  `autonomy/scheduler/**`：双开关（`autonomy.enabled && scheduler.enabled`）下 claim 到期
  inbox（复用 K-J2 租约/ack），按目标状态/策略开关/等级/DND/频率/预算/并发/事件过期输出
  `EXECUTE|PROPOSE|DROP|DEFER`；EXECUTE 只写 outbox 通知、PROPOSE 复用 inbox 服务生成
  `event_type=proposal`（同 goal pending 最多 1）、DROP ack dropped、DEFER 保留 pending 并推进
  `available_at`。**不直接创建任务/外部写**。Gate
  `mvn -q -Dtest='AutonomyScheduler*Test,AutonomyPolicyEval*Test,EventRegistryContractTest' test`
  **31/31 通过**（exit=0）；附加 `Autonomy*Test,EventRegistryContractTest` 回归 exit=0。
  未 commit/push；未改契约/迁移/schema、goal/inbox/outbox/policy 既有 API 语义、
  Python/前端/EventRegistry；未改 `.env`；未重启 8082。
- 真源：`doc/电子规划/ag/cards/K-S-SCHEDULER.md`；
  `doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md` §2/§6/§7；
  `doc/电子规划/ag/report/K-J1-报告.md`、`K-J2A-报告.md`、`K-J2B-报告.md`；
  `contracts/openapi/java-api.yaml` autonomy 路径/schema。

## 1. 交付

### 1.1 纯策略评估（`backend-java/.../autonomy/policy/eval/`）

| 文件 | 职责 |
|---|---|
| `AutonomyPolicyAction.java` | `EXECUTE/PROPOSE/DROP/DEFER` 四类动作 |
| `AutonomyPolicyDecision.java` | 动作 + 稳定 `reasonCode` + 中文 reason + `deferUntil` + risk |
| `AutonomyPolicyInput.java` | 事件/目标/策略/用量快照（评估不访问 DB、不读系统时钟） |
| `AutonomyPolicyEvaluator.java` | 纯函数判定；DND 默认值只来自 `verbot.autonomy.dnd.*` |

判定顺序与输出：

1. `event_type=proposal` → **DROP** `proposal_event`（防御；调度器实际在 claim 前跳过）；
2. `payload_json.expires_at` 已过 → **DROP** `event_expired`（支持 ISO local/offset/instant/epoch ms）；
3. 无 `goal_id` → DROP `no_goal`；目标不存在/非本用户 → DROP `goal_not_found`；
4. 目标非 `active`（paused/achieved/abandoned）→ DROP `goal_not_active`；目标过期 → DROP `goal_expired`；
5. 策略 `enabled=false`（pause-all 语义）→ DROP `policy_disabled`；
6. 等级 = min(目标 `autonomy_level`, 策略 `autonomy_level`)：L0 → DROP；L1 → 一律 PROPOSE；
   L2 → 低风险 EXECUTE、其余 PROPOSE；L3 → 低/中 EXECUTE、高风险 PROPOSE；
7. 频率：`dnd_json.max_per_hour/max_per_day` 达上限 → DEFER（小时窗口 +1h；日窗口次日 00:00）；
8. 预算/并发：目标预算优先、否则策略预算；`concurrency` 用尽（processing 数 ≥ 限额）→ DEFER 5min；
   `tokens/cost/minutes/tool_calls` ≤ 0 → DEFER 1h；
9. DND：默认 **22:00–08:00**，支持跨午夜；`start==end` 视为不启用；非法配置回退默认；
   `payload.urgent=true` 绕过；命中 → DEFER 到窗口结束；
10. 风险：显式 `payload.risk=low|medium|high`；**缺省/非法按 high**（fail-closed，走提案）。

DND 边界：start 含、end 不含（22:00 进 DND、08:00/17:00 放行）。

### 1.2 调度器（`backend-java/.../autonomy/scheduler/`）

| 文件 | 职责 |
|---|---|
| `service/AutonomyScheduler.java` | `@Scheduled(fixedDelay)` 轮询 + 同步 `runOnce()` |
| `service/AutonomySchedulerSummary.java` | disabled/scanned/skipped/executed/proposed/dropped/deferred/failed |
| `mapper/AutonomySchedulerMapper.java` | 用量计数（done/processing）+ DEFER 条件更新 |

- **开关**：`poll()` 与 `runOnce()` 首行判断 `autonomy.enabled && scheduler.enabled`；关闭时
  直接返回 `disabled` 摘要，**不访问任何服务/Mapper**（零副作用）。`@Scheduled` 的 bean 始终注册，
  但关闭态每轮只做一次布尔判断；间隔可用 `verbot.autonomy.scheduler.poll-interval-ms`
  （默认 30000）与 `initial-delay-ms`（默认 15000）覆盖，未改 `application.yml`。
- **claim**：`AutonomyInboxService.listInternal(status=pending, available_before=now,
  limit=claim-limit)` → 逐条 `claim`（`claimed_by=autonomy-scheduler-{uuid}`，进程内唯一；
  租约取 `inbox.lease-seconds` 并钳制 1..600）；冲突 `LEASE_HELD/NOT_CLAIMABLE` 计 skipped。
- **proposal 事件**：listing 后、claim 前跳过，保留 pending 供用户决策。
- **EXECUTE**：**不创建 task、不调 TaskService、不外写**；入队 `agent_outbox`
  （`channel=inbox`、`priority=normal`、`dedupe_key` 直接复用 inbox 行的 `dedupe_key`、
  `related_task_id`/`expires_at` 从事件 payload/目标透传），再 ack done。
- **PROPOSE**：复用 `AutonomyInboxService.createEvent`（source=scheduler，
  source_id=`inbox:{id}`，payload 含 goal_id/inbox_id/event_type/risk/reason_code/summary/
  plan_hash/task_id），同 goal pending 最多 1 由服务层事务保护；已存在 pending 提案或
  dedupe 命中 → 按幂等成功 ack done，不新建。
- **DROP**：`ack outcome=dropped`（同事务 canonical `inbox_dropped`）。
- **DEFER**：`AutonomySchedulerMapper.releaseForDefer` 条件 UPDATE
  （`status='processing' AND claimed_by=? AND lease_until>now`）→ 保留 **pending**、清租约、
  推进 `available_at`，并把 `last_error` 写成 `deferred:<reason>` 作为持久审计线索；
  比 ack failed（终态、事件丢失）更安全，重领后幂等重评。
- **异常隔离**：每条事件独立 try/catch；处理异常 → ack failed（摘要 ≤512），继续下一条；
  claim 异常/租约丢失只跳过。事件未 ack 成功时租约到期后可重领，动作幂等。
- **幂等**：proposal 由 inbox dedupe_key + 服务层唯一校验兜底；EXECUTE 通知复用 inbox
  dedupe_key；DEFER 条件更新只在租约仍有效时生效；重复 ack 同 outcome 由 K-J2 服务幂等。

### 1.3 未改动

- 未改 `AutonomyProperties`（现有键足够）、未改 inbox/outbox/policy/goal 服务与 Mapper、
  未加 canonical 事件、未改 `EventRegistry`/契约/迁移/schema。

## 2. 真实 / 模拟边界

**真实（已实测）**：MySQL `verbot_test`；真实 goal/inbox/outbox/policy 表与既有服务；
真实 claim 租约/ack/决策接口；真实 canonical 事件（`inbox_received/inbox_dropped/
inbox_deduplicated/outbox_queued`，由 K-J1/J2 服务写入；当前工作区经 K-EVENT 后落
`agent_events`，K-S 未改事件存储）；DND/频率/并发/过期/开关/
重复运行/租约恢复重跑均真库断言。

**模拟/未做（明确边界）**：

1. **EXECUTE 不执行**：首切片只生成 outbox 通知（`status=pending`，等待后续投递器），
   不创建 task、不调用 TaskService、不触发工具/mandate/模型 run，`agent_goals.current_task_id`
   不变；Outbox 真实发送由 K-A12/K-G 负责。
2. **预算只强制部分**：无 usage ledger，`tokens/cost/minutes/tool_calls` 的正数消耗无法对账，
   仅“零/负预算”直接 DEFER；`concurrency` 以该用户 `processing` inbox 行数作代理。
3. **频率默认值未生效**：契约文案“非紧急 3/h、5/day”未物化到 `dnd_json`（K-J2A §6.9）；
   仅显式配置 `max_per_hour/max_per_day` 时强制。若需默认生效需先定默认策略口径。
4. **策略作用域仅 user**：K-J2 只实现 user scope；goal/agent scope 策略行未消费。
5. **DEFER 无 canonical 事件**：canonical 无 `inbox_deferred`；审计 = 结构化日志 +
   `available_at` + `last_error='deferred:<reason>'`（该字段在 done 后按 K-J2 语义保留）。
6. **单实例时钟**：DND/过期/租约判断用 JVM `LocalDateTime.now()`；多节点时钟偏差未测。
7. **无真实 HTTP/JWT/8082/browser E2E、无全量 `mvn test`**：Gate 定向 + autonomy 回归；
   K-G 负责全量 CI 与真实链路。
8. **并发强度**：claim 单赢家沿用 K-J2 真库并发测试；本轮未做多实例/压测。

## 3. 测试与原始输出

命令（Gate）：

```bash
cd backend-java
mvn -q -Dtest='AutonomyScheduler*Test,AutonomyPolicyEval*Test,EventRegistryContractTest' test
```

原始日志（均在 `backend-java/`）：

- `mvn-test-ks-gate.log`（`-q` 原样，exit=0）
- `mvn-test-ks.log`（同命令去 `-q`，含 surefire 汇总）
- `mvn-test-ks-regression.log`（附加 `Autonomy*Test,EventRegistryContractTest`，exit=0）

> 注：Gate 日志中的 `autonomy 事件处理失败` ERROR 行来自「单条异常隔离」用例的预期异常
> （随后已 ack failed 并继续下一条），不代表测试失败；surefire 计数 0 failure/0 error。

关键输出（`mvn-test-ks.log`）：

```text
[INFO] Running com.verbot.autonomy.policy.eval.AutonomyPolicyEvalTest
[INFO] Tests run: 10, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.scheduler.service.AutonomySchedulerRealDbTest
[INFO] Tests run: 9, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.autonomy.scheduler.service.AutonomySchedulerTest
[INFO] Tests run: 10, Failures: 0, Errors: 0, Skipped: 0
[INFO] Running com.verbot.event.service.EventRegistryContractTest
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0
[INFO] Tests run: 31, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
```

覆盖矩阵：

| 用例 | 类型 | 覆盖 |
|---|---|---|
| `AutonomyPolicyEvalTest`（10） | 纯单测 | DND 默认跨午夜/普通窗口/边界、urgent 绕过、非法配置回退、start==end 关闭、L0/L1/L2/L3 与风险、等级取严、状态/归属/目标过期/事件过期、policy 暂停、频率/日频率、并发/零预算/目标预算优先、proposal 防御、deferUntil |
| `AutonomySchedulerTest`（10） | Mockito 单测 | 双开关关闭零调用、EXECUTE outbox+ack done、PROPOSE 提案字段+ack done、同 goal 提案幂等、proposal 事件跳过、paused DROP、DND DEFER 释放租约、单条异常隔离、claim 冲突跳过 |
| `AutonomySchedulerRealDbTest`（9） | 真库 `verbot_test` | EXECUTE 通知+重复运行不重复入队+租约恢复重跑幂等、PROPOSE 唯一+重跑幂等、paused/目标过期/事件过期/policy 暂停 DROP、DND DEFER（pending/清租约/available_at/last_error）、频率 DEFER、开关关闭零副作用、proposal 不 claim、坏目标不阻断后续 |
| `EventRegistryContractTest`（2） | YAML 对拍 | 66 事件逐字段一致；非关键白名单显式（未改） |

真库隔离：只连 `verbot_test`（`RealDbTestSupport` guard）；使用每次 JVM 随机的高位
`user_id`（避开其它卡/并发测试对固定 user 的清理），每用例前清理这两个 user 的
`agent_inbox/agent_outbox/agent_policies/agent_goals/agent_events` 与历史哨兵
`task_events.task_id=0` 行；不触碰基线用户/其它业务行。调度器真库用例用测试子类覆写
`dueEvents`，只领本测试随机 user 的事件（生产默认全用户 listing），避免共享库并发串扰。

## 4. 未实测 / 未决 / 交接

1. **TaskService 接入**：按卡允许范围选择“首切片只出提案/通知”；若后续接入，需保证
   `EXECUTE` 仍先过策略/预算且不改 Task 语义，并补 mandate/工具风险门控。
2. **Outbox 投递**：本卡只入队；`pending→sent/failed/dead` 由投递器（K-A12/K-G）消费。
3. **预算账本**：正数 token/费用/时长/工具次数无消耗记录；建议后续以 run/tool ledger 对账，
   本卡仅零预算与并发代理。
4. **频率默认值**：3/h、5/day 未物化；需产品/契约确认是否写入默认 `dnd_json`。
5. **DEFER 审计字段**：无 `inbox_deferred` canonical 事件，复用 `last_error` 存
   `deferred:<reason>`；如契约增加 defer 审计需另行评审。
6. **pause-all**：policy `enabled=false` 时本卡 DROP 待处理事件（急停优先，不在恢复后补跑）；
   若产品希望“暂停后恢复补跑”，需把该分支改为定时 DEFER。
7. **真实 HTTP/JWT/8082/browser E2E、全量 CI**：K-G。
8. 未 commit/push；未改 `.env`；未重启 8082。

## 5. 回滚

1. **行为回滚**：保持 `verbot.autonomy.enabled=false`（默认）或仅
   `verbot.autonomy.scheduler.enabled=false` → 轮询零副作用；用户 CRUD/收件箱/策略/Outbox
   API 按 K-J1/J2 语义保持可用。
2. **代码回滚**：删除本卡新增 `backend-java/.../autonomy/scheduler/**`、
   `autonomy/policy/eval/**` 与 3 个测试类；无契约/迁移/schema 变更，无需 DB 回滚。
3. **数据清理（人工、非必须）**：
   `DELETE FROM agent_outbox WHERE ...;`
   `DELETE FROM agent_inbox WHERE source='scheduler' OR (event_type='proposal' AND source='scheduler');`
   `agent_events` 中由本卡触发的 `inbox_*/outbox_*` 事件按 `inbox_id/outbox_id` 关联清理
   （人工确认，避免误删用户其它自治事件）。
   （K-EVENT 前的事件落 `task_events.task_id=0`，清理：
   `DELETE FROM task_events WHERE task_id=0 AND event_type LIKE 'inbox_%';`
   `DELETE FROM task_events WHERE task_id=0 AND event_type LIKE 'outbox_%';`）
   （清理前确认无用户依赖；`task:0` 流计数器可保留。）

## 6. 变更文件

- 新增 `backend-java/src/main/java/com/verbot/autonomy/policy/eval/**`（4 个类）
- 新增 `backend-java/src/main/java/com/verbot/autonomy/scheduler/**`（service 2 + mapper 1）
- 新增 `backend-java/src/test/java/com/verbot/autonomy/policy/eval/AutonomyPolicyEvalTest.java`
- 新增 `backend-java/src/test/java/com/verbot/autonomy/scheduler/service/AutonomySchedulerTest.java`
- 新增 `backend-java/src/test/java/com/verbot/autonomy/scheduler/service/AutonomySchedulerRealDbTest.java`
- 新增日志 `backend-java/mvn-test-ks-gate.log`、`mvn-test-ks.log`、`mvn-test-ks-regression.log`
- 本报告 `doc/电子规划/ag/report/K-S-报告.md`

未改：契约、迁移、schema、`autonomy/goal/**`、`autonomy/inbox/**`、`autonomy/policy/**`
（除新增 eval）、`autonomy/outbox/**`、`AutonomyProperties`、`EventRegistry`、Python/前端、
`.env`；未 commit/push；未重启 8082。