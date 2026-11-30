# H3-02-INT 报告：真实 ports + 执行层 + Python checkpoint/rehang

- 日期：2026-12-02
- 子智能体：H3-02 集成（Wave C 接线）
- 代码基线：`f713cf0`（未提交、未推送）
- 依据：`doc/电子规划/ag/design/Agent-Harness-执行面设计.md` §8.2/§8.3；
  `doc/后续任务安排-2026-11-29.md` §7；`doc/wavec/H3-01-报告.md`、`doc/wavec/H3-02-报告.md`

## 1. 改动文件

新增：

- `database/migrations/2026-12-02_task_run_recoveries_policy.sql`
- `database/migrations/2026-12-02_task_run_recoveries_policy_rollback.sql`
- `backend-java/src/main/java/com/verbot/harness/recovery/adapters/RecoveryCheckpointView.java`
- `backend-java/src/main/java/com/verbot/harness/recovery/adapters/RecoveryPythonClient.java`
- `backend-java/src/main/java/com/verbot/harness/recovery/adapters/HttpRecoveryPythonClient.java`
- `backend-java/src/main/java/com/verbot/harness/recovery/adapters/JdbcRecoveryEligibilityPorts.java`
- `backend-java/src/main/java/com/verbot/harness/recovery/execution/RecoveryExecutionService.java`
- `backend-java/src/main/java/com/verbot/harness/recovery/execution/RecoveryExecutionResult.java`
- `backend-java/src/main/java/com/verbot/harness/recovery/execution/RecoveryExecutionException.java`
- `backend-java/src/main/java/com/verbot/harness/recovery/execution/RecoveryEligibilityConfig.java`
- `backend-java/src/test/java/com/verbot/harness/recovery/adapters/JdbcRecoveryEligibilityPortsRealDbTest.java`
- `backend-java/src/test/java/com/verbot/harness/recovery/execution/RecoveryExecutionServiceTest.java`
- `ai-python/app/core/recovery.py`
- `ai-python/tests/test_recovery.py`
- `doc/wavec/H3-02-INT-报告.md`（本文件）

修改：

- `database/schema.sql`（`task_run_recoveries` 增加 `policy` 与 `idx_task_run_recoveries_policy_source`）
- `backend-java/.../recovery/entity/TaskRunRecovery.java`（policy 字段）
- `backend-java/.../recovery/service/TaskRunRecoveryService.java`（policy 白名单 + 5 参兼容重载）
- `backend-java/src/test/.../TaskRunRecoveryServiceTest.java`（policy 用例）
- `backend-java/src/test/.../TaskRunRecoveryRealDbTest.java`（policy 列检查/断言）
- `ai-python/app/routers/internal.py`（GET checkpoint / POST rehang）
- `ai-python/app/schemas/internal.py`（`RecoveryCheckpointData` / `RecoveryRehangRequest`）

未修改：`ai-python/app/main.py`、frontend、deploy、W6、EventRegistry/contracts、Controller；
未提交、未推送、未回滚/清理工作树中其它 Lane 或未跟踪文件。

## 2. H3-01 policy 字段

- 迁移 `2026-12-02_task_run_recoveries_policy.sql`：
  `policy VARCHAR(32) NOT NULL DEFAULT 'waiting_input_rehang'`，并加
  `idx_task_run_recoveries_policy_source (policy, source_run_id)`；既有行按默认值回填。
  回滚脚本先删索引再删列。
- `TaskRunRecovery.policy` 映射新列；`TaskRunRecoveryService`：
  - `POLICY_WAITING_INPUT_REHANG = "waiting_input_rehang"`，唯一白名单；
  - 保留 5 参 `create(...)` 兼容既有调用，内部委托默认策略；
  - 新增 6 参 `create(..., policy)`；非法/空策略 → `RECOVERY_BAD_REQUEST`；
  - dedup 命中时额外校验 policy，不一致 → `RECOVERY_DEDUP_CONFLICT`；
  - `dedup_key` 口径不变（`task_id|source_run_id|reason`）。

## 3. 真实 Java ports

`JdbcRecoveryEligibilityPorts`（`@Component`，`JdbcTemplate` + `RecoveryPythonClient`）只读：

| 端口 | SQL（真实口径） |
|---|---|
| `loadTask` | `SELECT id,status,user_id,agent_id,is_deleted,updated_at FROM tasks WHERE id=?`；软删返回 `deleted=true`，不存在 `null` |
| `listRuns` | `SELECT run_id,state,ended_reason,ended_at FROM task_runs WHERE task_id=? AND state IN ('pending','running','ended') ORDER BY id` |
| `loadMandate` | `SELECT revoked_at FROM task_mandates WHERE task_id=? LIMIT 1`；`active = revoked_at IS NULL`，未签发 `null` |
| `loadCheckpoint` | `SELECT task_id FROM task_runs WHERE run_id=? LIMIT 1`，再调 `GET /api/v1/internal/tasks/{task_id}/recovery/checkpoint?source_run_id=...`（`X-Internal-Key`）；**不直读 Python SQLite** |
| `loadHistory` | `SELECT (SELECT COUNT(*) FROM task_run_recoveries WHERE source_run_id=? AND policy=?) AS same_source_cnt, (SELECT COUNT(*) FROM task_run_recoveries WHERE task_id=? AND reason=? AND policy=?) AS same_reason_cnt`；只统计 `policy=waiting_input_rehang` 的自动恢复 |

- checkpoint 404 → 返回 `null`（判定器 fail-closed）；其它非 2xx/连接失败显式抛
  `BusinessException`，不伪造空快照。
- HTTP 客户端固定 HTTP/1.1、5s 连接 / 15s 读取；日志只记 task_id/状态码，不打印请求体、
  checkpoint 正文或密钥。
- `loadHistory` 查询成功但无行时返回 `(false, 0)`；只有查询失败/不可判定才由上层 fail-closed。

## 4. Java 执行层顺序与补偿

`RecoveryExecutionService.execute(taskId, sourceRunId)`（**不加 `@Transactional`**）：

1. `TaskMapper.selectById` 校验任务存在且未软删；
2. `RecoveryEligibilityService.evaluate(taskId, sourceRunId, "waiting_input",
   "waiting_input_rehang")`；拒绝 → `RECOVERY_NOT_ELIGIBLE`，不写任何 run/记录；
3. `TaskRunService.startRun(task)` 创建新 attempt（pending）；
4. H3-01 `create(taskId, userId, sourceRunId, targetRunId, "waiting_input",
   "waiting_input_rehang")`；
   - `created=false`（并发/幂等命中）→ 不接管既有恢复，target 收口 `superseded`，
     抛 `RECOVERY_ALREADY_EXISTS`；
5. `claim(recoveryId, worker, null)` → `dispatching`；
6. 调 Python `POST /api/v1/internal/tasks/{task_id}/recovery/rehang`
   （source/target/recovery/policy）；
7. `TaskRunService.markRunning(targetRunId, now)`；
8. recovery `running` → `succeeded`；
9. 返回 `RecoveryExecutionResult(recoveryId, sourceRunId, targetRunId, policy, decision)`。

失败补偿（显式，非长事务）：

- 资格拒绝：无补偿对象；startRun 失败：无恢复记录/新 run 需补偿；
- create/claim/dispatch/rehang/markRunning/transition 任一失败：
  - recovery → `failed`（`last_error` = 异常类型 + 单行消息，≤200 字，不含正文/密钥；
    补偿自身失败只 WARN）；
  - target run → `markEnded(..., "error", "error", safe)`；
  - 抛出 `RecoveryExecutionException`（reasonCode + 安全文案），**不会出现 succeeded 但未重挂**。
- 评估器通过 `RecoveryEligibilityConfig` 以 `@Bean` 接到真实 ports；评估器本身仍是纯 POJO。

本卡**不新增 Controller / canonical 事件**（`run_recovery_requested` / `run_recovered`、
人工触发入口留给主控/H3-03）。

## 5. Python checkpoint / rehang 语义

新增 `ai-python/app/core/recovery.py`：

### 5.1 `checkpoint_view(task_id, source_run_id)`

- 复用 `orchestrator._get_task_graph()` 的共享编译图与 durable checkpointer，`aget_state`
  读取 `task:{task_id}`（面包屑存在时优先 `legacy_thread_id`）；**只读、无副作用**；
- 只返回短字段：`state / interrupts / boundary / unknown_tool /
  unfinished_non_idempotent_write`（+ task/source 回显），不含消息/工具参数/正文；
- 判定：
  - 唯一 plan/clarify 中断且活跃节点属于 `await_confirmation` / `clarify` →
    `state=waiting_input`、`boundary=waiting_input`、两个 flag=false；
  - 0 中断且图无 next → `state=done`、`boundary=clean`；
  - 0 中断仍有 next、2+ 中断、或非 plan/clarify 单中断 → `dirty/unknown` 且两个 flag=true
    （无法枚举工具账本时 fail-closed）；
  - 无 checkpoint → HTTP 404（Java 端 `null` → `CHECKPOINT_DIRTY` 拒绝）。

### 5.2 `rehang(task_id, source_run_id, target_run_id, recovery_id, policy)`

- 仅 `policy=waiting_input_rehang`；source=target、空 id → 400；
- 恢复面包屑 ctx（进程内优先），把 `ctx.run_id` 置 target、写回面包屑、启动心跳；
- 读 checkpoint 唯一 interrupt；0/2+ 中断 → 409；不支持的挂起类型 → 409；
- **plan**：`_emit_plan_review` 重发计划（plan_steps/hash/version）+
  `_park_for_plan_confirmation`（置 waiting_input、Java 状态回调、通知、写回计划快照）；
- **clarify**：绕过 `_emit_card_once` 去重，直接 `_emit_conversation_message` 重发
  `metadata.clarify` 卡，置 `ctx.waiting_clarify=True`、`_mark_waiting_input`
  （Agent 状态 + Java `waiting_input` 回调，best-effort）；
- **不调用 `Command(resume)`、不执行工具、不猜用户决策**；失败显式抛 `ApiError`；
- 返回短结果 `{task_id, source_run_id, target_run_id, recovery_id, policy, kind,
  status:"waiting_input"}`。

### 5.3 内部路由

- `GET /api/v1/internal/tasks/{task_id}/recovery/checkpoint?source_run_id=...`
- `POST /api/v1/internal/tasks/{task_id}/recovery/rehang`
- 都挂在既有 `router` 上，沿用 `require_internal_key`（`X-Internal-Key`）；
  Java `SaTokenConfig` 已放行 `/api/v1/internal/**`，无需改安全配置。

## 6. 测试命令与真实结果

### Java

```bash
cd backend-java
mvn -o -q -Dtest='RecoveryEligibilityServiceTest,TaskRunRecoveryServiceTest,RecoveryExecutionServiceTest,JdbcRecoveryEligibilityPortsRealDbTest,TaskRunRecoveryRealDbTest,RecoveryStateTest' test
```

结果（exit 0，Surefire 汇总）：

- `RecoveryEligibilityServiceTest`：19 passed
- `TaskRunRecoveryServiceTest`：22 passed（含 policy 白名单/默认/冲突）
- `RecoveryExecutionServiceTest`：7 passed（成功、Python 失败、create 冲突、create 幂等命中、
  startRun 失败、资格拒绝、claim 失败）
- `JdbcRecoveryEligibilityPortsRealDbTest`：5 passed（真实 `verbot_test`）
- `TaskRunRecoveryRealDbTest`：9 passed（真实 `verbot_test`，含 policy）
- `RecoveryStateTest`：4 passed

合计 **66 passed / 0 failed / 0 skipped**。

真实库说明：已手工把 `2026-12-02_task_run_recoveries_policy.sql` 的 `ALTER` 应用到
`127.0.0.1:3307/verbot_test`（只测试库；未触碰 dev 库 `verbot`），RealDb 测试因此实跑而非 skip。

### Python

```bash
cd ai-python
py -3.14 -m pytest tests/test_recovery.py -q
# 14 passed

py -3.14 -m pytest tests/test_recovery.py tests/test_internal_key_alias.py -q
# 18 passed
```

`test_recovery.py` 覆盖：plan/clarify checkpoint、0/2 中断、unsupported/dirty、
无 checkpoint 404、非法 task/policy、source=target、无面包屑 409、plan 重挂
（run_id 切换/面包屑/心跳/plan_review/park）、clarify 重挂（绕过去重重发卡 + waiting_input）。

## 7. 未验证项与 fail-closed 说明

- **真实 checkpoint E2E**：主控新增 `tests/test_recovery_real_checkpoint.py`，
  用真实 LangGraph + MemorySaver 产生 interrupt，验证 `checkpoint_view` 与 plan `rehang`
  （2/2 通过）；仍未做 Java↔Python 全栈「真实任务挂起 → execute → 用户回复续跑」。
- **未接 Controller / canonical 事件**：没有 `run_recovery_requested` / `run_recovered`
  事件与人工触发 API；本卡只提供可注入的 `RecoveryExecutionService`。
- checkpoint 的 `unknown_tool` / `unfinished_non_idempotent_write` 在当前图状态中没有
  独立工具账本快照：本实现只在「plan/clarify 等待节点」断言 false，其余边界一律 true
  （fail-closed），不伪造干净结果。若未来需要在 executing 干净边界恢复，必须由主控补
  tool-ledger 查询端口。
- clarify 重挂后 `clarify:ctx` 里的 `run_id` 仍是 source；用户回复续跑实际使用面包屑
  ctx（已切 target）与 target run 心跳，功能链路成立，但该审计字段未改写。
- checkpoint 读取依赖共享图单例与 durable checkpointer 的实际 `aget_state` 行为；
  单测使用 fake graph，未用真实 SQLite checkpoint 验证。
- 主控已对 dev `verbot` 与 `verbot_test` 应用 `2026-12-01_task_run_recoveries.sql`
  与 `2026-12-02_task_run_recoveries_policy.sql`；全量 Java **1270/0/0/3** 通过。

## 8. 必须由主控完成的 E2E / 接线

1. 对 dev/test 库应用 policy 迁移，确认 H3-01 既有行默认值；
2. 把 `RecoveryExecutionService.execute(taskId, sourceRunId)` 接到实际触发点
   （watchdog / 人工恢复入口 / H3-03），并补 Controller 鉴权与边界；
3. 补 canonical 事件 `run_recovery_requested` / `run_recovered` 与前端可见状态；
4. 全栈 E2E：真实 plan 挂起 + 真实 clarify 挂起各一条，验证 target run 心跳/状态回调、
   用户回复后 `Command(resume)` 正常续跑、失败补偿（Python 停机/断网）不留下假 succeeded；
5. 确认 Python 重启后面包屑 + durable checkpoint 组合下 `checkpoint_view/rehang` 的
   `aget_state` 真实可用。