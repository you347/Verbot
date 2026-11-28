# C3-R 报告：只读工具重试策略（纯函数）

> 卡：`doc/电子规划/ag/cards/C3-R-RETRY-POLICY.md`
> 设计：`doc/电子规划/ag/design/Agent-Harness-执行面设计.md` §7.3/§7.4/§7.5、`R-Batch3C-规划.md` §2（C2）
> 基线：`afbf8ed` + Batch3A/3B/2.5 工作树（未 commit / 未 push；未改 `.env`、未重启服务）。

## 1. 结论

| 问题 | 结论 |
|---|---|
| 分类/策略/退避是否可独立测试？ | **是。** 新增模块只依赖标准库，不导入 orchestrator/registry/config；98 例定向单测全绿。 |
| 只读工具默认是否最多 3 次？ | **是。** `file_read`/`file_search`/`web_scrape`/`web_search` 等默认 `transient`、`max_attempts=3`（总 attempt，含首次）。 |
| exec/delegate/MCP/写/未知是否不重试？ | **是。** 默认 `never` + `side_effect=unknown`；MCP（`mcp__*`）与未登记工具一律 `never`。 |
| unknown 是否会重试？ | **否。** `OutcomeUnknown` 直接拒绝；超时/连接中断未显式标记「未执行」即归入 unknown。 |
| 是否已接入执行循环？ | **否（本卡边界）。** 仅纯函数与单测；接线、真实 429/503 重试验证由 C3-P2 完成。 |

## 2. 改动清单

| 文件 | 改动 |
|---|---|
| `ai-python/app/tools/retry_policy.py` | 新增：分类枚举/策略规格/默认工具策略/`Retry-After` 解析/full jitter/门禁回调/`plan_retry` |
| `ai-python/tests/test_tool_retry_policy.py` | 新增：98 例参数化单测（分类、默认、上限、退避区间、Retry-After、取消/授权/预算） |
| `doc/电子规划/ag/report/C3-R-报告.md` | 本报告 |

未修改 `orchestrator.py` / `exec_tools.py` / `registry.py` / `config.py` / `main.py` / Java / 契约 / 前端。

## 3. 分类表（`classify_error` / `classify_http_status`）

| 输入 | 分类 | 说明 |
|---|---|---|
| HTTP 408/425/429/500/502/503/504 | `RetryableTransient` | 请求未被处理或网关瞬态 |
| HTTP 2xx | `SideEffectCommitted` | 已成功，账本可复用同一分类 |
| 其余 3xx/4xx/5xx（含 400/401/403/404/409/422/501/505） | `NonRetryable` | 参数/权限/路径/用户拒绝 |
| `ConnectionRefusedError`、`ConnectionError`（非 reset/abort）、`socket.gaierror`、`ConnectError`、`ConnectTimeout`、ECONNREFUSED 等 errno | `RetryableTransient` | 连接未建立 = 明确未执行 |
| `CancelledError` 或 `cancelled=True` | `NonRetryable` | 取消永不重试 |
| 超时且 `executed=False` | `RetryableTransient` | 明确未执行超时 |
| 超时且 `executed` 非 False | `OutcomeUnknown` | 可能已到达，绝不自动重试 |
| `executed=True` 的其它异常 | `OutcomeUnknown` | 可能已产生副作用 |
| `ConnectionResetError`/`ConnectionAbortedError`/`BrokenPipeError`/`ReadTimeout`/`ReadError` 等 | `OutcomeUnknown` | 连接已建立后中断 |
| `ValueError`/`TypeError`/`PermissionError`/`FileNotFoundError` 等 | `NonRetryable` | 立即失败回灌模型 |
| 未知异常 | `OutcomeUnknown` | 安全默认 |
| `side_effect_committed=True` | `SideEffectCommitted` | 已提交 |

`Retry-After`：支持秒数（含小数）与 HTTP-date；HTTP-date 的 `now` 可注入，单测不依赖真实时钟。

## 4. 默认策略（`default_retry_spec`）

| 工具 | retry_mode | side_effect | max_attempts | 备注 |
|---|---|---|---|---|
| `file_read` / `file_search` / `office_read` / `system_monitor` / `web_search` / `web_scrape` / `kwey_search` / `kwey_read` / `daymind_query_schedule` / `daymind_due_reminders` | `transient` | `none` | 3 | 只读，可重试 |
| `code_exec` / `shell_exec` | `never` | `unknown` | 3 | `supports_background=True`；不自动重试 |
| `delegate` | `never` | `unknown` | 3 | 不自动重试 |
| `mcp__*` | `never` | `unknown` | 3 | 无法从名字判断读写，安全默认全 never |
| `file_write` / `office_*_write` / `kwey_*` 写 / `daymind_*` 写 | `never` | `unknown` | 3 | 仅显式 `idempotent` 覆盖才允许 |
| 未登记工具 | `never` | `unknown` | 3 | unknown 不重试 |

公共默认：`base_delay_ms=1000`、`max_delay_ms=30000`、`output_limit_bytes=1 MiB`；`ToolRetrySpec` 在构造时校验枚举、整数上下限与 `base<=max`。

## 5. 退避与门控（`plan_retry`）

- 仅当分类为 `RetryableTransient`、`retry_mode` 允许、`side_effect` 安全、`attempt < max_attempts` 才可能重试。
- full jitter：`uniform(0, min(max_delay_ms, base_delay_ms * 2^(attempt-1)))`；`rng` 可注入。
- `Retry-After` 优先于 jitter，并按 `max_delay_ms` 封顶（负数/过期按 0）。
- 门禁 `RetryGates`：`is_cancelled`（True=取消）、`is_authorized` / `has_budget`（False=拒绝）；回调抛异常 → `gate_error:*`，fail-closed。
- 门禁只在「本可重试」时调用；attempt 已耗尽不会触发回调。
- `RetryDecision` 输出 `should_retry / reason / next_attempt / delay_ms / delay_source`，不 sleep、不执行工具。

## 6. 测试与原始输出

命令（在 `ai-python/` 下）：

```text
py -3.14 -m pytest tests/test_tool_retry_policy.py -q
```

原始输出：

```text
........................................................................ [ 73%]
..........................                                               [100%]
============================== warnings summary ===============================
..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
98 passed, 13 warnings in 1.26s
```

覆盖点：分类（429/503/5xx/4xx/2xx/超时/连接/取消/未知异常）、`Retry-After`（数字/HTTP-date/非法值）、只读默认可重试、exec/delegate/MCP/写/未知默认不可重试、attempt 上限、full jitter 边界与封顶、门禁六种路径、显式幂等覆盖。警告来自既有 `langsmith`，与本模块无关。

## 7. 未实测 / 交接

- **未接线**：`orchestrator` / `exec_tools` 未调用 `plan_retry`；真实工具遇到 429/503 时的重试、sleep 与 `steer.critical_section` 外移由 C3-P2 实现。
- **未验证账本联动**：`error_class` 写入 `tool_executions` 由 C3-P / C3-P2 接线后实测。
- **未做真实网络/沙箱实验**：本卡只做纯函数级验证；Gate 3C 的真实 E2E 另行执行。
- 未改默认开关/配置；当前代码路径未引用本模块，对既有行为零影响。

## 8. 回滚

删除本次新增的 `ai-python/app/tools/retry_policy.py` 与 `ai-python/tests/test_tool_retry_policy.py` 即可完全回滚（无迁移、无配置、无副作用）。