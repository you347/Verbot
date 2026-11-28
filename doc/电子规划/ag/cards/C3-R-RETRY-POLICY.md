# C3-R 只读工具重试策略（纯函数）

## 目标

先实现可测试的重试分类/策略，不改 orchestrator；C3-P2 再接执行循环。

## 允许修改

- 新增 `ai-python/app/tools/retry_policy.py`
- `ai-python/tests/test_tool_retry_policy.py`
- 报告 `doc/电子规划/ag/report/C3-R-报告.md`

## 禁止修改

- orchestrator/exec_tools/config/main、Java、契约、前端

## 策略

- 分类：`RetryableTransient`（429/503/连接失败/明确未执行超时）、`NonRetryable`、`OutcomeUnknown`、`SideEffectCommitted`。
- ToolSpec 字段：`retry_mode`(never/transient/idempotent)、`max_attempts`(默认 3)、`base_delay_ms`(1000)、`max_delay_ms`(30000)、`side_effect`(none/idempotent/unknown)、`supports_background`、`output_limit_bytes`。
- 默认：只读 file_read/file_search/静态 web_scrape/搜索 = transient；code_exec/shell_exec/delegate/MCP 写 = never；file_write = never（除显式幂等）。
- 退避 full jitter；遵守 Retry-After；每次前检查取消/授权/预算（以回调注入，不依赖 orchestrator）。
- 纯函数 + 单元测试：分类、上限、退避范围、unknown 不重试、只读可重试、exec 不重试。

## 报告

分类表/策略/测试输出/未实测（接线由 C3-P2）/回滚。