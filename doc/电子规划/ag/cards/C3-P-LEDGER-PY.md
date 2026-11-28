# C3-P Python 工具账本客户端

## 目标

提供 Python → Java 内部工具账本客户端与数据模型；本卡不改 orchestrator，供 C3-P2 接线。

## 允许修改

- 新增 `ai-python/app/core/tool_ledger.py`
- `ai-python/tests/test_tool_ledger_client.py`
- 报告 `doc/电子规划/ag/report/C3-P-报告.md`

## 禁止修改

- orchestrator/exec_tools/config/main、Java、契约、前端

## 实现

- 数据类：`ToolExecutionRecord`、`ToolAttemptRecord`、`RetryDecision`（可选）。
- 幂等键：`sha256(task_id|run_id|step_order|tool_call_id|tool|canonical_args_hash)`；复用 `app.tools.context.args_fingerprint`。
- 客户端复用 `internal_async_client` + `X-Internal-Key`；create/attempt/finish/query；2-5s 超时；只重试网络/5xx（幂等），401/403/404/409 不重试。
- **fail-soft**：所有写失败返回 False/None + WARN，不抛到工具主链路；`tool_ledger_enabled=false` 时 no-op。
- 不打印参数/命令/密钥；只记 execution_id/tool/state。
- 测试 fake transport：幂等键稳定、成功/失败/fail-soft/开关关/不重试 4xx。

## 报告

接口/错误矩阵/测试输出/未实测（真实 HTTP 由 Gate）/回滚开关。