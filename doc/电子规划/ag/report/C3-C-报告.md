# C3-C 报告：工具账本契约与迁移

- 日期：2026-11-28
- 卡：`doc/电子规划/ag/cards/C3-C-LEDGER-CONTRACT.md`
- 结论：**契约/DB 完成**；两张表已应用到 3307 的 `verbot` 与 `verbot_test`（各执行两遍验证幂等）；
  OpenAPI/事件 YAML 可解析；未 commit/push；未改 Java/Python/前端代码。

## 1. 变更文件（仅契约/DB）

| 文件 | 变更 |
|---|---|
| `database/migrations/2026-11-28_tool_ledger.sql` | 新增：`tool_executions` / `tool_execution_attempts`（additive，`IF NOT EXISTS`，索引内联） |
| `database/migrations/2026-11-28_tool_ledger_rollback.sql` | 新增：仅删本迁移两表（人工演练） |
| `database/schema.sql` | 同步两表定义（全量重建风格：`DROP` + `CREATE`），新增 C3-C 增量小节 |
| `contracts/openapi/java-api.yaml` | 新增 tag `ledger`、5 个内部端点、10 个 schema |
| `contracts/events/canonical-events.yaml` | 新增 `tool_retry_scheduled` / `tool_execution_unknown`（producer=java） |
| `doc/电子规划/ag/report/C3-C-报告.md` | 本报告 |

未建物理外键（与 `tasks`/`task_runs`/`harness_jobs` 现有风格一致）；未改任何既有表/列/事件语义。

## 2. 表结构与索引

### `tool_executions`（20 列）

| 字段 | 类型 | 说明 |
|---|---|---|
| `execution_id` | VARCHAR(36) PK | 逻辑执行 UUID（Java 生成） |
| `idempotency_key` | CHAR(64) UNIQUE | `sha256(task_id\|run_id\|step_order\|tool_call_id\|tool\|args_hash)` |
| `task_id` | BIGINT NOT NULL | 归属任务（逻辑关联） |
| `run_id` | VARCHAR(64) NULL | 来源 run |
| `step_order` | INT NOT NULL | ReAct 步骤序号 |
| `tool_call_id` | VARCHAR(64) NOT NULL | LLM tool_calls ID |
| `tool` | VARCHAR(64) NOT NULL | 工具编码 |
| `args_hash` | CHAR(64) NOT NULL | 规范化参数 SHA-256（原文不落 Java） |
| `args_preview` | VARCHAR(512) NOT NULL DEFAULT '' | 脱敏短预览 |
| `retry_mode` | VARCHAR(16) NOT NULL DEFAULT 'never' | never/transient/idempotent（策略快照） |
| `max_attempts` | INT NOT NULL DEFAULT 1 | 策略快照（设计 §7.5 上限 3） |
| `state` | VARCHAR(16) NOT NULL DEFAULT 'pending' | pending/running/succeeded/failed/unknown/retry_wait |
| `attempt_count` | INT NOT NULL DEFAULT 0 | 已创建 attempt 数 |
| `result_ref` | VARCHAR(255) NULL | Job / tool_result_event 引用（不存正文） |
| `error_class` | VARCHAR(32) NULL | RetryableTransient/NonRetryable/OutcomeUnknown/SideEffectCommitted |
| `error_code` | VARCHAR(64) NULL | 短错误码 |
| `error_message` | VARCHAR(512) NULL | 脱敏错误摘要 |
| `created_at` / `updated_at` / `finished_at` | DATETIME(3) | 创建/最近变更/进入终态（unknown 也写） |

索引（5 组）：`PRIMARY(execution_id)`、`UNIQUE uk_tool_executions_idempotency_key(idempotency_key)`、
`idx_tool_executions_task_created(task_id, created_at)`、`idx_tool_executions_run_step(run_id, step_order)`、
`idx_tool_executions_state_updated(state, updated_at)`。

### `tool_execution_attempts`（11 列）

| 字段 | 类型 | 说明 |
|---|---|---|
| `attempt_id` | VARCHAR(36) PK | 尝试 UUID |
| `execution_id` | VARCHAR(36) NOT NULL | 所属逻辑执行（逻辑关联） |
| `attempt_no` | INT NOT NULL | 从 1 起 |
| `state` | VARCHAR(16) NOT NULL DEFAULT 'running' | running/succeeded/failed/unknown（不承载 retry_wait） |
| `worker_id` | VARCHAR(64) NULL | 执行者 |
| `fencing_token` | CHAR(64) NULL | fencing 快照 |
| `started_at` / `finished_at` | DATETIME(3) NULL | 起止时间 |
| `duration_ms` | INT NULL | 耗时（Java 以时间差落库） |
| `error_class` | VARCHAR(32) NULL | 与 execution 同口径 |
| `result_ref` | VARCHAR(255) NULL | 结果引用（不存正文） |

索引（2 组）：`PRIMARY(attempt_id)`、`UNIQUE uk_tool_execution_attempts_no(execution_id, attempt_no)`。

## 3. 内部 API（`X-Internal-Key`，tag `ledger`）

| 方法/路径 | operationId | 语义 |
|---|---|---|
| `POST /api/v1/internal/tool-executions` | `internalCreateToolExecution` | 创建（幂等键；重复返回已有行；同键异坐标 409 `TOOL_LEDGER_CONFLICT`） |
| `POST /api/v1/internal/tool-executions/{execution_id}/attempts` | `internalStartToolAttempt` | 开始 attempt（pending/retry_wait/failed→running；重复同序号幂等） |
| `PUT /api/v1/internal/tool-executions/{execution_id}/attempts/{attempt_no}` | `internalFinishToolAttempt` | attempt 终态（succeeded/failed/unknown；旧 attempt 409 `TOOL_ATTEMPT_STALE`） |
| `PUT /api/v1/internal/tool-executions/{execution_id}/finish` | `internalFinishToolExecution` | 逻辑执行终态（幂等；unknown 同事务发事件） |
| `GET /api/v1/internal/tool-executions?task_id=&state=&limit=` | `internalListToolExecutions` | 内部查询（task_id/state 过滤，limit 默认 50 上限 200） |

约定：归属由 Java 从 `tasks` 行解析；任务不存在/软删 404；开关关闭 503 `TOOL_LEDGER_DISABLED`；
409 标识覆盖 `TOOL_LEDGER_CONFLICT`/`TOOL_EXECUTION_STATE_CONFLICT`/`TOOL_ATTEMPT_STALE`/`TOOL_ATTEMPT_NOT_FOUND`；
5 个端点与字段已与 C3-P 客户端（`ai-python/app/core/tool_ledger.py`）逐项对齐（未改该文件）。
新增 schema：`ToolExecutionState`、`ToolAttemptState`、`ToolRetryMode`、`ToolExecution`、`ToolAttempt`、
`InternalToolExecutionCreateRequest`、`InternalToolAttemptStartRequest`、`InternalToolAttemptFinishRequest`、
`InternalToolExecutionFinishRequest`、`InternalToolExecutionListData`。

## 4. 事件（`contracts/events/canonical-events.yaml`）

| 事件 | producer | critical | status | semantic_key | payload_required |
|---|---|---|---|---|---|
| `tool_retry_scheduled` | java | false | implemented | `tool_execution:{execution_id}:retry_scheduled:{attempt_no}` | execution_id/tool/attempt_no/error_class/delay_ms |
| `tool_execution_unknown` | java | true | implemented | `tool_execution:{execution_id}:unknown` | execution_id/tool/error_code |

正文（参数/命令/工具结果）不入事件；`tool_execution_unknown` 每个 execution 至多一条（交人工确认，不自动重跑）。

## 5. 迁移应用（3307，verbot + verbot_test）

口令从 `scripts/dev.ps1` 读取后经 `MYSQL_PWD` 传入，未打印；未清库/未 reset。脚本经 `docker cp` 进容器执行：

```text
=== apply run1: verbot ===        run1 exit=0
=== apply run2 (idempotency): verbot ===  run2 exit=0
=== apply run1: verbot_test ===   run1 exit=0
=== apply run2 (idempotency): verbot_test ===  run2 exit=0
```

两库均登记 `schema_migrations`：`2026-11-28_tool_ledger.sql  0`（重复执行无错误、结构不变）。

校验输出（两库一致）：

```text
=== verbot columns ===
tool_execution_attempts	11
tool_executions	20
=== verbot indexes ===
tool_execution_attempts	PRIMARY	attempt_id
tool_execution_attempts	uk_tool_execution_attempts_no	execution_id,attempt_no
tool_executions	idx_tool_executions_run_step	run_id,step_order
tool_executions	idx_tool_executions_state_updated	state,updated_at
tool_executions	idx_tool_executions_task_created	task_id,created_at
tool_executions	PRIMARY	execution_id
tool_executions	uk_tool_executions_idempotency_key	idempotency_key
```

`schema.sql` 的 C3-C 建表段落与迁移逐字段一致（脚本比对：两表定义 `identical: True`）；
实际表数 39（H3A-J 小节的“36”为历史累计口径，本次按实际计数写 39）。

唯一约束实测（`verbot_test`，事务内 `INSERT IGNORE` 后 `ROLLBACK`，未留数据）：

```text
executions_rows=1
attempt_rows=1
after_rollback=0
```

## 6. 自检

| 项 | 结果 |
|---|---|
| YAML 解析（`yaml.safe_load`） | `java-api.yaml` 3.0.3：123 paths / 200 schemas，`$ref` 缺失 0；`canonical-events.yaml` 52 事件、名称唯一 |
| OpenAPI 结构 | 5 个新路径/方法齐备，均 `security: internalKey`；operationId 无重复（151 个） |
| 迁移幂等 | 两库各跑 2 遍，退出码均 0；`CREATE TABLE IF NOT EXISTS` |
| schema 同步 | `tool_executions`/`tool_execution_attempts` 定义与迁移一致 |
| 空白检查 | `git diff --check` 退出 0（仅 Git LF→CRLF 提示，无 whitespace 错误） |
| 破坏性操作 | 无 DELETE/DROP 既有表；未 commit/push；未改 Java/Python/前端 |

## 7. 未决 / 交接

1. **Java EventRegistry 尚未合并两事件**：当前 Java catalog 50 条 vs YAML 52 条，
   `EventRegistryContractTest` 在 C3-J 补齐 `tool_retry_scheduled`/`tool_execution_unknown`
   及其 `nonCriticalSetIsExplicit`（新增 `tool_retry_scheduled`）前会红。C3-J 按本契约以
   `implemented` 登记即恢复对拍。
2. **`tool_retry_scheduled` 发射点**：契约在 `POST .../attempts` 接受可选
   `error_class`/`delay_ms`（C3-P 当前不发，Java 可按上一 attempt 与时间差补齐）；
   C3-J 需确认实际触发点（建议 `attempt_no≥2` 同事务发射）并保证 payload 仅含短字段。
3. **`tool_execution_unknown` 触发**：契约要求 `PUT .../finish` 写 `unknown` 时同事务发射；
   attempt 级 unknown 不应重复发 execution 级事件（semantic_key 可去重）。
4. **`max_attempts` 上限 3**：OpenAPI 按设计 §7.5 钳制；若 C3-R 后续放宽，需先改契约。
5. **公共只读查询**未开（按卡 3C 先内部）；`result_ref` 的引用类型（Job/tool_result_event）
   由 Java 约定，契约只保证不透明字符串。
6. **无物理外键**：删除 `tool_executions` 后可能留下 attempts 孤儿行（回滚脚本按顺序删两表）；
   保留/清理策略不在本卡。