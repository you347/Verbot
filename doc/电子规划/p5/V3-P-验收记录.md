# P5 V3-P 验收记录（2026-11-12）

> 范围：V3-P Python 执行前 Mandate 校验 + Java 撤销推送 + Python 安全点收尾（V3 后半）。分支 `feat/runtime-v3-mandate-p`，提交 `61e1c1d`，合并 `1aaef61`（用户批准）。**未 push**。

## 1. 交付

| 层 | 文件 | 改动 |
|---|---|---|
| Java | `agent/client/PythonInternalClient.java` + `HttpPythonInternalClient.java` | 新增 `notifyMandateRevoked(task_id, reason)`，调 `POST /api/v1/tasks/{id}/mandate/revoked` |
| Java | 新 `agent/client/dto/MandateRevokedPayload.java` | `reason` 可空 |
| Java | `task/service/TaskServiceImpl.java` | revoke 事务提交后 best-effort 推送；失败只 WARN，不回滚撤销；幂等重撤仍通知 |
| Python | `app/schemas/internal.py` | `TaskMandate`（mandate_id/scope/policy_version）、`MandateRevokedRequest`；`TaskExecuteRequest.mandate` |
| Python | `app/core/orchestrator.py` | `_validate_mandate`（执行前 403 + error 回调）；`_revoked_mandates` + `notify_mandate_revoked` + `_assert_mandate_active`；`execute_node`/ReAct 每轮/高风险工具前/`submit_user_input`/resume 安全点；ctx 释放清理标记 |
| Python | `app/routers/internal.py` | `POST /api/v1/tasks/{task_id}/mandate/revoked`（200，未运行 no-op） |
| 测试 | `tests/test_mandate_enforcement.py`（13 用例） | 校验/标记/路由/安全点 |
| 测试修正 | `tests/test_health.py`、`tests/test_run_lifecycle.py` | 补 `run_id` 与合法 `mandate`，修复 V2-P 遗留失败 |

## 2. 验收原始输出

```text
Python 全量：856 passed, 27 skipped
Java 全量：245/245，COMPILE_EXIT=0
Python 内部端点真实 HTTP：
POST /api/v1/tasks/990299/mandate/revoked {"reason":"v3p smoke"} → 200
{"code":200,"message":"成功","data":{"task_id":990299,"notified":true}}（无运行任务 no-op）
```

## 3. 关键口径

- 执行前校验：mandate 非空、`mandate_id>0`、`policy_version` 非空、`scope.workspace_path == payload.workspace_path`、`allowed_tools` 为 list[str] 且不含 `"*"`；失败先 best-effort 回调 `task_status(error)`，再 403。
- 撤销推送：Java 在 `TaskMandateService.revoke` 的 REQUIRED 事务提交后调用；通知失败只 WARN，撤销仍生效。
- 安全点：`execute_node` 入口、ReAct 每轮 LLM/每次工具调用前、高风险工具许可前、`submit_user_input`/resume 前；命中 `MandateRevokedError` → `_handle_task_error`（error 回调带 run_id），停止继续推进。
- 等待用户输入时撤销：不 resume，直接 error 收尾并释放 ctx/心跳。
- 撤销标记仅对 `_running_tasks` 中任务置位（未运行 no-op），ctx 释放路径清理。

## 4. 未实测/风险

1. **Java→Python 真实撤销推送未实测**：Java 8082 未启动，完整链路需登录态与真实任务/授权；V7 必须补 e2e。
2. **通知 best-effort**：Python 不可达时撤销仍生效，但运行中 run 不会收到标记；只能保证不能再 execute/retry，当前 run 可能在下一个安全点前继续（不硬停，符合 T0-3b）。
3. **契约 nullable 差异**：`mandate` 子字段契约 nullable，Python 模型强类型；Java 始终下发非空值，未触发 422。
4. 顺带修复 `test_health.py` 的 V2-P 遗留失败（缺 run_id/mandate），已在 V2-P 验收记录外补注。
