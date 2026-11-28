# C3-C 工具账本契约与迁移

## 目标

冻结 `tool_executions`/`tool_execution_attempts` 表、内部 API、事件；只做 additive。

## 允许修改

- `database/migrations/2026-11-28_tool_ledger.sql` + `_rollback.sql`
- `database/schema.sql`
- `contracts/openapi/java-api.yaml`（internal tool execution API）
- `contracts/events/canonical-events.yaml`（`tool_retry_scheduled`/`tool_execution_unknown`）
- 报告 `doc/电子规划/ag/report/C3-C-报告.md`

## 禁止修改

- Java/Python/前端代码；不改既有表/事件语义。

## 表（依据 Harness 设计 §11.2/11.3）

`tool_executions`：`execution_id`(UUID PK)、`idempotency_key`(UNIQUE)、`task_id`、`run_id`、`step_order`、`tool_call_id`、`tool`、`args_hash`、`args_preview`、`retry_mode`、`max_attempts`、`state`(pending/running/succeeded/failed/unknown/retry_wait)、`attempt_count`、`result_ref`、`error_class`、`error_code`、`error_message`、`created_at/updated_at/finished_at`。
索引：`UNIQUE(idempotency_key)`、`(task_id,created_at)`、`(run_id,step_order)`、`(state,updated_at)`。

`tool_execution_attempts`：`attempt_id`(PK)、`execution_id`、`attempt_no`、`state`、`worker_id`、`fencing_token`、`started_at`、`finished_at`、`duration_ms`、`error_class`、`result_ref`；`UNIQUE(execution_id,attempt_no)`。

## API（internalKey）

```text
POST /api/v1/internal/tool-executions                创建（幂等键）
POST /api/v1/internal/tool-executions/{id}/attempts  开始 attempt
PUT  /api/v1/internal/tool-executions/{id}/attempts/{attempt_no}
PUT  /api/v1/internal/tool-executions/{id}/finish
GET  /api/v1/internal/tool-executions?task_id=&state=
```

公共只读查询可后续加；3C 先内部。

## 事件

- `tool_retry_scheduled`（producer=java，critical=false，payload：execution_id/tool/attempt_no/error_class/delay_ms）
- `tool_execution_unknown`（producer=java，critical=true，payload：execution_id/tool/error_code）

semantic_key 稳定；正文不进事件。

## 自检

YAML/OpenAPI 解析；迁移幂等；schema 同步；`git diff --check`。

## 报告

字段/索引/API/事件清单、迁移校验、未决点。