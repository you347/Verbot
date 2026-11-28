# C3-P2 orchestrator 账本/只读重试接线

## 前置

- C3-P 客户端、C3-R 策略、C3-J Java API 完成
- 开关默认关闭：`tool_exec_ledger_enabled=false`、`tool_readonly_retry_enabled=false`

## 目标

在工具 handler 调用点接线：创建执行账本、attempt、终态；可选只读瞬态重试。不改变默认同步/审批/超时/untrusted 行为。

## 允许修改

- `ai-python/app/core/orchestrator.py`（仅工具调用辅助区/`_call_tool_handler_with_snapshot` 及邻近）
- `ai-python/app/core/config.py`（仅两个开关/参数）
- `ai-python/tests/test_tool_ledger_orchestrator.py`（新增）
- 报告 `doc/电子规划/ag/report/C3-P2-报告.md`

## 禁止修改

- exec_tools、permission_policy、Java、契约、前端、DB
- 不改审批/计划/untrusted/超时顺序；不改默认返回形状

## 实现

1. 账本（开关开启）：
   - 调用前用 `task_id/run_id/step_order/tool_call_id/tool/args_fingerprint(args)` 创建 execution；
   - 每次尝试 `start_attempt`，结束 `finish_attempt`；最终 `finish_execution`（succeeded/failed/unknown）；
   - `ToolResult` 失败按 error_code/message 分类；异常按 C3-R 分类；`unknown` 不重试；
   - 账本写失败只 WARN，不改变工具结果；开关关 no-op。
2. 只读重试（开关开启且 `ToolSpec.retry_mode=transient` 且 `side_effect=none`）：
   - 仅对 `RetryableTransient` 重试，最多 `max_attempts`（默认 3），full jitter；
   - 每次前检查取消/授权/预算（现有信号）；
   - 不重试 code_exec/shell_exec/delegate/MCP 写/未知/参数/权限错误；
   - 不重新走审批/计划门禁；沿用已通过的门禁；
   - 记录 attempt；重试耗尽返回最后一次 ToolResult。
3. 兼容：无 ledger/retry 开关时行为与当前完全一致；同步路径不额外 sleep/HTTP。
4. 测试：fake ledger client + fake handler：
   - 开关关零调用；成功/失败/unknown 账本状态；fail-soft；
   - 只读 429/503/连接失败重试成功；exec 超时不重试；unknown 不重试；取消中断；
   - 审批/计划顺序回归；返回形状不变。
5. 运行 py -3.14 pytest 定向/回归；不重启 8000；不 commit/push。

## 报告

接线点、状态映射、测试输出、未实测（真实 Java 联调/Gate）、回滚开关。