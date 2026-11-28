# B25-02 R-12 resume 实时 mandate 复核

## 目标

补上 R-12P 明确残留：resume/continue 进入副作用执行前，必须向 Java 实时复核 mandate；失败 fail-closed。

## 允许修改

- `ai-python/app/core/orchestrator.py`（仅 resume/continue 安全点与必要辅助）
- `ai-python/tests/test_mandate_enforcement.py`、`ai-python/tests/test_run_lifecycle.py`（补用例）

## 禁止修改

- `java_callback.py`（`get_task_mandate` 已具备）、`permission_policy.py`、`config.py`、`main.py`
- 不改审批/计划决策语义；不改 Effect/resume 队列
- 不做 3A Job 相关改动（本卡先行，完成后释放 orchestrator）

## 实现要求

1. 先读 `_validate_mandate`（约 `orchestrator.py:591-700`）与 `_resume_task_graph`（约 `:2869`）：
   - 确认无 mandate 的任务、审批恢复、clarify 恢复、`/input` 恢复各自路径。
   - `_validate_mandate(..., use_cache=False)` 的现有语义与异常类型。
2. 在所有"恢复后即将执行工具/副作用"的安全点调用实时复核：
   - `_resume_task_graph` 安全点（当前仅 `_assert_mandate_active`）；
   - `/input`、`/clarify`、`/continue` 等续跑入口（约 `:3021/:3465/:3508/:3676/:3746`，以实际为准）。
   - 只对需要 mandate 的任务复核；无 mandate 任务保持原行为。
3. 失败处理：
   - Java 不可用/超时/5xx/响应非法 → **不执行工具**，走现有任务错误收口，错误码可读；
   - revoked/伪造/参数越界 → `MandateRevokedError` 或现有 403 路径；
   - 不得吞异常继续执行。
4. 缓存：恢复点必须 `use_cache=False`；正常循环内保留现有 10s 缓存。
5. 日志：只记 task_id/run_id/结果类别，不打印 mandate 内容或密钥。

## 测试

- fake Java client：
  - 有效 mandate → 恢复后继续；
  - revoked → 不执行工具并错误收口；
  - 超时/5xx/非法 JSON → fail-closed；
  - 无 mandate 任务 → 原行为；
  - 缓存：循环内命中，恢复点强制重查。
- 回归：`test_run_lifecycle.py`、`test_health.py`、`test_mandate_enforcement.py`、R-02 计划契约相关用例。
- 原始 pytest 输出入报告。

## 报告

`doc/电子规划/ag/report/B25-02-报告.md`：接线点（文件:行）、失败矩阵、测试输出、未实测（真实 Java HTTP 留给 Gate）、回滚方式。