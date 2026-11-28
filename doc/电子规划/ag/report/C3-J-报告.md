# C3-J 报告：工具账本 Java API

- 日期：2026-11-28
- 卡：`doc/电子规划/ag/cards/C3-J-LEDGER-JAVA.md`
- 结论：**Java 实体/Mapper/Service/内部 Controller 完成**；按 C3-C 契约提供
  create / attempt start / attempt finish / execution finish / query 五个内部端点；
  幂等键唯一、attempt 唯一、终态不可逆、旧 attempt 不覆盖新 attempt、unknown 单事件、
  事件同事务写；`EventRegistry` 已补 2 个事件并与 YAML 对拍通过。
  未改契约/迁移/schema/Python/前端；未 commit/push；未重启 8082。

## 1. 变更文件

| 文件 | 变更 |
|---|---|
| `backend-java/src/main/java/com/verbot/tool/ledger/**` | 新增 17 个类：entity(2)/mapper(2)/service(3，含异常与状态机)/dto(7)/controller(2)/config(1) |
| `backend-java/src/main/java/com/verbot/event/service/EventRegistry.java` | 新增 `tool_retry_scheduled`（非关键）与 `tool_execution_unknown`（关键），状态 `implemented` |
| `backend-java/src/test/java/com/verbot/event/service/EventRegistryContractTest.java` | 非关键名单显式加入 `tool_retry_scheduled` |
| `backend-java/src/main/resources/application.yml` | 新增 `verbot.tool-exec-ledger.enabled`（env `TOOL_EXEC_LEDGER_ENABLED`，默认 false） |
| `backend-java/src/test/java/com/verbot/tool/ledger/**` | 新增 4 个测试类（Controller/Contract/RealDb/StateMachine） |
| `doc/电子规划/ag/report/C3-J-报告.md` | 本报告 |

未触碰 `contracts/**`、`database/**`、`ai-python/**`、`frontend/**`、既有 Harness/Task 逻辑。
`/api/v1/internal/**` 的 `X-Internal-Key` 拦截与 SaToken 放行沿用既有配置，未改安全配置。

## 2. 内部 API（契约逐项对齐）

| 方法/路径 | 语义 | 主要响应 |
|---|---|---|
| `POST /api/v1/internal/tool-executions` | 创建（幂等键）；归属从 `tasks` 行解析；同键异坐标 409 `TOOL_LEDGER_CONFLICT` | 200 `data` = ToolExecution（重复返回已有行，首写字段不覆盖） |
| `POST /api/v1/internal/tool-executions/{execution_id}/attempts` | 开始 attempt；同序号 running 幂等；非下序号/终态 409 | 200 `data` = ToolAttempt |
| `PUT /api/v1/internal/tool-executions/{execution_id}/attempts/{attempt_no}` | attempt 终态；重复同终态幂等；旧 attempt 409 `TOOL_ATTEMPT_STALE` | 200 `data` = ToolAttempt |
| `PUT /api/v1/internal/tool-executions/{execution_id}/finish` | execution 终态；同终态幂等；unknown 同事务发事件 | 200 `data` = ToolExecution |
| `GET /api/v1/internal/tool-executions?task_id=&state=&limit=` | 内部查询；`created_at ASC, execution_id ASC`；limit 默认 50、上限 200 | 200 `data.executions` |

错误口径（`data.reason_code`，message 前缀同标识便于 C3-P `_extract_error_marker`）：

- 400 `40001`：参数/枚举/非终态非法；
- 404 `40401`：`TOOL_EXECUTION_NOT_FOUND`（任务不存在/软删也统一此码，不枚举）、`TOOL_ATTEMPT_NOT_FOUND`；
- 409 `40001`：`TOOL_LEDGER_CONFLICT` / `TOOL_EXECUTION_STATE_CONFLICT` / `TOOL_ATTEMPT_STALE`；
- 503 `50001`：`TOOL_LEDGER_DISABLED`（开关关闭，5 个端点一致）。

开关 `verbot.tool-exec-ledger.enabled` 与 Python `tool_exec_ledger_enabled` /
`TOOL_EXEC_LEDGER_ENABLED` 同名同义，默认 **false**（Python 客户端 fail-soft）。

## 3. 状态机与并发口径

execution：`pending → running → succeeded/failed/unknown`；`failed → retry_wait → running`。
succeeded/unknown 不可逆；failed 在 finish 端点一旦落库也不再接受改写（同终态幂等、异终态 409），
只能通过开始新 attempt 重新 running。客户端不得直接写 `retry_wait`。

attempt：`running → succeeded/failed/unknown`（不承载 retry_wait）。
attempt failed 且策略快照仍可重试（`retry_mode != never` 且 `attempt_no < max_attempts`）时，
Java 仅把 execution 推进到非终态 `retry_wait`（不写 `finished_at`）；不代替 C3-R 做重试决策。

并发/幂等实现：

- 同一 execution 的写操作先 `SELECT ... FOR UPDATE` 行锁串行化，再条件 UPDATE；影响 0 行 → 409。
- 创建由 `UNIQUE(idempotency_key)` 兜底；duplicate-key 后用 `FOR SHARE` 读回赢家行
  （避免共享锁升级排他锁与并发插入死锁），重复返回已有行。
- attempt 唯一由 `UNIQUE(execution_id, attempt_no)` 兜底；同序号并发开始收敛到同一行。
- 旧 attempt：存在更大 `attempt_no` 或已是其它终态 → 409，且不改 execution。
- `attempt_count = max(现有值, attempts 实际行数, 客户端提示)`，不采信更小值。
- 时间为 Java 传入并截断到毫秒（与 `DATETIME(3)` 一致），避免纳秒被 MySQL 四舍五入造成幂等返回漂移。
- `max_attempts` 钳制 `1..3`；`attempt_no` 接受 `1..3`。

## 4. 隐私与事件

- 创建请求不含 `user_id/agent_id`；归属只从 `tasks` 行校验（不存在/软删 404），不信任客户端。
- 不接收完整参数/命令：只落 `args_hash`（64 hex）与脱敏 `args_preview`（≤512，默认空串）。
- `tool_retry_scheduled`（非关键）：在 attempt start 成功且 `attempt_no≥2` 时同事务发射；
  payload=`execution_id/tool/attempt_no/error_class/delay_ms`；`error_class` 缺省回填上一 attempt，
  再缺省 `RetryableTransient`；`delay_ms` 缺省按上一 attempt 结束时间差补齐（0..30000）。
  semantic_key=`tool_execution:{execution_id}:retry_scheduled:{attempt_no}`。
- `tool_execution_unknown`（关键）：仅 execution finish 写 `unknown` 时同事务发射，每 execution 至多一条；
  payload=`execution_id/tool/error_code`（缺省 `outcome_unknown`）；
  semantic_key=`tool_execution:{execution_id}:unknown`。attempt 级 unknown 不发 execution 级事件。
- 事件 payload 不含参数/命令/结果正文/`args_preview`；正文仍留在 checkpoint / tool_result_events。

## 5. 测试（真实 `verbot_test`）

命令与结果：

```text
mvn -q -Dtest='ToolLedger*Test,EventRegistryContractTest' test
EXIT=0
```

Surefire 汇总（原始报告在 `backend-java/target/surefire-reports/`）：

```text
Tests run: 6,  Failures: 0, Errors: 0, Skipped: 0 -- ToolLedgerControllerTest
Tests run: 4,  Failures: 0, Errors: 0, Skipped: 0 -- ToolLedgerContractTest
Tests run: 13, Failures: 0, Errors: 0, Skipped: 0 -- ToolLedgerRealDbTest
Tests run: 6,  Failures: 0, Errors: 0, Skipped: 0 -- ToolLedgerStateMachineTest
Tests run: 2,  Failures: 0, Errors: 0, Skipped: 0 -- EventRegistryContractTest
合计 31，0 失败 / 0 错误 / 0 skip（RealDb 未 skip）
```

原始输出：`backend-java/output/c3j-mvn-test.log`（`-q` 模式，含服务日志）；
退出码：`backend-java/output/c3j-mvn-test.exit`（0）；
汇总副本：`backend-java/output/c3j-surefire-summary.txt`（均在 gitignore 的 output/ 下）。

测试后复核 `verbot_test`：`tool_executions/tool_execution_attempts` 均为 0 行，
`c3j-*` 测试任务为 0（无残留）。

RealDb 覆盖：同键幂等（首写字段不覆盖）、4 线程并发创建单行、同键异坐标 409、
任务不存在/软删 404、跨任务隔离、attempt 同序号幂等/并发单行、非下序号 409、
attempt failed→retry_wait→attempt 2、重试事件字段/`event_id`/幂等不重复、
旧 attempt 迟到回写 409 且不覆盖、attempt 终态幂等/异终态 409、
execution 终态幂等/不可逆、unknown 单事件且幂等、attempt_count 收敛、
list 过滤/排序/limit 校验、开关 503、参数校验。

首轮实现中的 3 个问题已在最终代码修正：纳秒 vs `DATETIME(3)` 时间漂移、MySQL JSON 列
返回文本带空格导致字符串断言假失败、duplicate-key 后 `FOR UPDATE` 锁升级死锁
（改为 `FOR SHARE` 读回）。

## 6. 未实测 / 边界

1. **Python 联调未实测**：C3-P 客户端存在但 C3-P2 未接线；本次未发真实 HTTP 调用，
   仅做静态前缀/字段对拍 + standalone MockMvc。8082 未重启，未做线上 smoke。
2. **“跨用户 404”的口径**：C3-C 表与内部 API 均无 caller `user_id`（内部通道机器对机器），
   无法表达“跨用户”；已落实任务不存在/软删 404 与跨任务查询隔离。若后续开公共只读
   （C3-R/C3-C+），需按 `<current_user>` 追加归属校验。
3. **事件缺省值**：`error_class` / `error_code` 的缺省回填（`RetryableTransient` /
   `outcome_unknown`）是 Java 侧约定；C3-P 当前不发 `error_class/delay_ms`，联调时可按需调整。
4. **多实例**：并发语义依赖 MySQL 行锁/唯一键；仅单 JVM 多线程实测，未做多实例压测。

## 7. 回滚

- **运行期**：`TOOL_EXEC_LEDGER_ENABLED=false`（默认即 false）→ 5 个端点 503
  `TOOL_LEDGER_DISABLED`，不写库；新表/已落数据保留。
- **代码**：删除 `com.verbot.tool.ledger` 包及其 4 个测试类；移除 `EventRegistry` 两个事件与
  `EventRegistryContractTest` 名单中的 `tool_retry_scheduled`；移除 `application.yml`
  的 `tool-exec-ledger` 段。不影响任何既有模块（新包、无共享类改动）。
- **DB**：本卡不改表；如需彻底移除账本表，按 C3-C 的
  `database/migrations/2026-11-28_tool_ledger_rollback.sql` 人工演练（仅删两表，不在本卡执行）。