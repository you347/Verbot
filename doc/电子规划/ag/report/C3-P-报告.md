# C3-P 报告：Python 工具账本客户端

- 日期：2026-11-28
- 卡：`doc/电子规划/ag/cards/C3-P-LEDGER-PY.md`
- 基线：`afbf8ed` + Batch3A/3B/2.5 工作树（未 commit）
- 结论：客户端/数据模型/错误矩阵已完成；开关默认 false；未接 orchestrator（C3-P2）。

## 1. 交付物与改动边界

| 文件 | 内容 |
|---|---|
| `ai-python/app/core/tool_ledger.py` | 数据类、幂等键、内部 API 客户端、fail-soft、开关、单例 |
| `ai-python/tests/test_tool_ledger_client.py` | 22 个 fake transport 单测 |
| `doc/电子规划/ag/report/C3-P-报告.md` | 本报告 |

本卡只新增上述文件；未改 orchestrator/exec_tools/config/main/Java/契约/前端，
未 commit/push、未碰 `.env`、未重启 8000。

## 2. 客户端接口

统一前缀：`/api/v1/internal/tool-executions`，复用
`app.core.http.internal_async_client`（`trust_env=False`）+ `X-Internal-Key`。

| 方法 | HTTP | 路径 | 请求体/参数 | 返回 |
|---|---|---|---|---|
| `create_execution` | POST | `/api/v1/internal/tool-executions` | `task_id`、`run_id`、`step_order`、`tool_call_id`、`tool`、`idempotency_key`、`args_hash`、`args_preview`、`retry_mode`、`max_attempts` | `ToolExecutionRecord \| None` |
| `start_attempt` | POST | `/{execution_id}/attempts` | `attempt_no`，可选 `worker_id`/`fencing_token` | `ToolAttemptRecord \| None` |
| `finish_attempt` | PUT | `/{execution_id}/attempts/{attempt_no}` | `state`（succeeded/failed/unknown），可选 `duration_ms`/`error_class`/`result_ref` | `ToolAttemptRecord \| None` |
| `finish_execution` | PUT | `/{execution_id}/finish` | `state`（succeeded/failed/unknown），可选 `attempt_count`/`result_ref`/`error_class`/`error_code`/`error_message` | `ToolExecutionRecord \| None` |
| `query_executions` | GET | `/api/v1/internal/tool-executions?task_id=&state=` | 可选 `task_id`/`state` | `list[ToolExecutionRecord] \| None` |

另有 `aclose()`、`get_tool_ledger_client()`、`close_tool_ledger_client()`、
`reset_tool_ledger_client()`（进程内单例，便于 C3-P2 接线与测试隔离）。

请求体只含 hash 与脱敏 preview；`error_code` 截 64、`error_message` 截 512、
`result_ref` 截 256、`args_preview` 截 512。

### 响应口径（待 C3-C 冻结确认）

- 兼容 `ApiResponse.data` 信封（取 `data`；无 `data` 时按响应体本身解析）；
- execution/attempt 支持直接对象或 `{"execution": ...}` / `{"attempt": ...}` 包装；
- 查询支持 `data` 为数组或 `{"executions"|"items"|"records": [...]}`；
- 字段用 snake_case；仅 `execution_id` 强必填，其余缺省/从请求回填；
- 2xx 非法结构按不可重试失败（fail-soft），不猜。

## 3. 数据类

`ToolExecutionRecord`（冻结）：`execution_id`、`idempotency_key`、`task_id`、
`run_id`、`step_order`、`tool_call_id`、`tool`、`args_hash`、`args_preview`、
`retry_mode`、`max_attempts`、`state`、`attempt_count`、`result_ref`、
`error_class`/`error_code`/`error_message`、`created_at`/`updated_at`/`finished_at`。

`ToolAttemptRecord`（冻结）：`attempt_id`、`execution_id`、`attempt_no`、`state`、
`worker_id`、`fencing_token`、`started_at`/`finished_at`、`duration_ms`、
`error_class`、`result_ref`。

`RetryDecision` 未实现：重试策略归 C3-R，本卡只提供账本客户端与 HTTP 重试，
避免与 C3-R 双写策略。

## 4. 幂等键

```text
sha256(task_id | run_id | step_order | tool_call_id | tool | args_hash)
```

- 与设计 §7.1 逐字段一致，**不含 user_id**（归属由 Java 从 `tasks` 行解析，不采信客户端）；
- `args_hash` 为稳定排序后的完整 SHA-256（64 位小写 hex；Gate 发现原 16 位熔断指纹与 Java 契约不符，已修复）；
- `run_id` 的 `None` 与空串等价；
- `args_preview` 由 `safe_args_for_log` 生成（键名/类型/长度/hash8），原始值不出进程；
- 同参重复 create 复用同一键，由 Java `UNIQUE(idempotency_key)` 收敛为一行。

## 5. 开关与配置

- 开关名：`tool_exec_ledger_enabled`；系统环境变量 `TOOL_EXEC_LEDGER_ENABLED`；
- **默认 false**：`Settings` 尚无该字段时 `getattr` 取不到，环境变量也未设 → false；
- 优先级：`Settings.tool_exec_ledger_enabled`（C3-P2 加入后）> 系统环境变量 > false；
- 关闭时所有方法 no-op（仅 debug 日志），不建连、不读内部密钥。

**重要区分**：`config.py` 现有 `tool_ledger_enabled=True` 是 P6/A1 的工具**结果原文**
归档开关，与本卡的工具**执行账本**不是同一功能。若复用会把 C3 账本默认开启，
违反本卡「默认 false」约束，因此使用独立字段名。按本卡「不改 config」的约束，
本次未把字段加入 `Settings`；C3-P2 应补 `tool_exec_ledger_enabled: bool = False`
（之后 `.env`/系统环境变量的 pydantic 读取即可生效）。

## 6. 错误矩阵

| 场景 | 重试 | 结果 | 日志 |
|---|---|---|---|
| 2xx 合法 | 否 | 记录/列表 | — |
| 2xx 非 JSON/缺 `execution_id` | 否 | `None` | WARN（fail-soft） |
| 网络异常（连接/超时等） | 是（默认共 2 次尝试） | 耗尽 `None` | WARN 重试/耗尽 |
| 500/502/503/504 | 是（默认共 2 次） | 成功返回；耗尽 `None` | WARN |
| 503 + `TOOL_LEDGER_DISABLED` | 否 | `None` | WARN（永久拒绝） |
| 400/401/403/404/409/429/其它 4xx | **否（只打一次）** | `None` | WARN（不重试） |
| 开关关闭 | 否 | `None` | debug no-op |
| 本地非法（缺 args/hash、空 tool、非法终态、非法 execution_id） | 否 | `None`，不发请求 | WARN |
| `CancelledError` | 不吞 | 原样上抛 | — |

超时：默认 3.0s，构造时钳制到契约 2-5s；默认退避 0.2s/0.6s，最坏约 6.2s。
4xx 不重试尤其覆盖 401/403/404/409（旧状态/fencing 重试只会掩盖问题）。

## 7. fail-soft 与隐私

- 所有写失败返回 `None` + WARN，绝不把异常抛到工具主链路；查询同样 fail-soft；
- `CancelledError` 不被 `except Exception` 吞掉，stop/取消仍可打断；
- 日志只含 `op/execution_id/tool/state/http/error_code/attempt/delay`，
  不打印参数、命令、请求体、响应正文、内部密钥；
- 本地校验失败只记异常类型，不记异常消息（避免第三方消息夹带正文）。

## 8. 测试（原始输出）

命令：

```text
cd ai-python
py -3.14 -m pytest tests/test_tool_ledger_client.py -v
```

原始输出：

```text
============================= test session starts =============================
platform win32 -- Python 3.14.7, pytest-9.2.0, pluggy-1.7.0 -- C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\python.exe
cachedir: .pytest_cache
rootdir: C:\Users\Lenovo\Desktop\Verbot\ai-python
configfile: pytest.ini
plugins: anyio-4.16.0, langsmith-0.14.17
collecting ... collected 22 items

tests/test_tool_ledger_client.py::test_canonical_hash_and_idempotency_key_are_stable PASSED [  4%]
tests/test_tool_ledger_client.py::test_create_success_sends_contract_body PASSED [  9%]
tests/test_tool_ledger_client.py::test_create_duplicate_returns_same_record PASSED [ 13%]
tests/test_tool_ledger_client.py::test_create_requires_args_or_hash_fail_soft PASSED [ 18%]
tests/test_tool_ledger_client.py::test_create_malformed_response_fail_soft PASSED [ 22%]
tests/test_tool_ledger_client.py::test_4xx_not_retried[401] PASSED       [ 27%]
tests/test_tool_ledger_client.py::test_4xx_not_retried[403] PASSED       [ 31%]
tests/test_tool_ledger_client.py::test_4xx_not_retried[404] PASSED       [ 36%]
tests/test_tool_ledger_client.py::test_4xx_not_retried[409] PASSED       [ 40%]
tests/test_tool_ledger_client.py::test_4xx_not_retried[429] PASSED       [ 45%]
tests/test_tool_ledger_client.py::test_5xx_retried_then_success PASSED   [ 50%]
tests/test_tool_ledger_client.py::test_network_error_retried_then_fail_soft PASSED [ 54%]
tests/test_tool_ledger_client.py::test_permanent_marker_not_retried_even_on_503 PASSED [ 59%]
tests/test_tool_ledger_client.py::test_switch_defaults_false PASSED      [ 63%]
tests/test_tool_ledger_client.py::test_switch_off_is_noop PASSED         [ 68%]
tests/test_tool_ledger_client.py::test_switch_off_default_client_is_noop PASSED [ 72%]
tests/test_tool_ledger_client.py::test_attempt_and_finish_paths PASSED   [ 77%]
tests/test_tool_ledger_client.py::test_finish_rejects_invalid_state_without_request PASSED [ 81%]
tests/test_tool_ledger_client.py::test_query_success_and_failure PASSED  [ 86%]
tests/test_tool_ledger_client.py::test_query_invalid_state_no_request PASSED [ 90%]
tests/test_tool_ledger_client.py::test_logs_do_not_leak_args_or_internal_key PASSED [ 95%]
tests/test_tool_ledger_client.py::test_timeout_is_clamped_to_contract_range PASSED [100%]

============================== warnings summary ===============================
..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
======================= 22 passed, 13 warnings in 1.15s =======================
```

说明：13 个 warning 来自第三方 `langsmith` 在 Python 3.14 的
`asyncio.iscoroutinefunction` DeprecationWarning，与本卡代码无关。

## 9. 未实测 / 依赖

- **真实 HTTP 未测**：工作树无 C3-J Java 实现、`contracts/openapi/java-api.yaml`
  也尚无 `tool-executions` 路径，未对 8082 发真实请求；本次只验证 fake transport。
- **响应字段/包装以 C3-C 冻结为准**：当前为对 `data` + snake_case 的兼容解析；
  若契约改为其它包装或字段名，只需调整 `_parse_execution` / `_parse_attempt` /
  `_parse_execution_list`，方法签名不受影响。
- **attempt 重复开始的 Java 语义未测**：若 C3-J 对已存在的
  `(execution_id, attempt_no)` 返回 409 而非已有行，客户端按「409 不重试」返回
  None（fail-soft）；建议 C3-J 对重复开始做幂等返回。
- **鉴权/跨用户 404/事件对拍**：属 C3-J/3C-Gate 的真实集成范围，本次未测。
- **orchestrator 接线**（开始/成功/失败/unknown/重试）属 C3-P2，本次未改。

## 10. 回滚

- 开关默认 false，且当前无任何调用方（未接 orchestrator）→ 代码存在也不产生副作用；
- 回滚只需删除 `app/core/tool_ledger.py` 与对应测试；
- 无 DB/Java/契约/前端改动，不需要迁移回滚；
- 需启用时由 C3-P2 增加 `tool_exec_ledger_enabled` 配置（默认 false）再灰度。

## 11. 未决点

1. C3-C/C3-J 需确认：create/attempt/finish 的响应是否统一返回完整快照
   （当前允许 `{}` 由请求字段回填，但 create 必须有 `execution_id`）。
2. C3-J 重复 attempt 的幂等策略（返回已有行 vs 409）。
3. C3-P2 是否将开关提升为 `Settings` 字段（建议，默认 false）。
4. 账本通道是否需要 429 重试：本卡按「只重试网络/5xx」实现为**不重试**，
   由 C3-R/3C-Gate 复核。
## 10. Gate 修复（2026-11-28）

- 原实现误用 16 位 `args_fingerprint` 作为 `args_hash`，C3-J Java 契约要求 64 位，真实联调返回 400。
- 已改为完整 SHA-256；`test_tool_ledger_client` 22 passed；真实 Java create/attempt/finish/query 联调 PASS（execution_id 幂等一致）。
