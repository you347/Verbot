# R-01 · 工具执行内核（签名 / 异常 / 超时 / 日志）

- 依据：`doc/audit_2026-11-27/99-final-audit-report.md` TOP1/TOP2；A2-01/A2-02/A2-17/A3-01/A3-02/A6b-02/A6b-05/A4-07；`10-remediation-upgrade-plan.md` v1.1 W0；Harness 设计 Phase 0.7。
- 基线：master `79575f4`；Batch 1；**Python 热文件 Lane P 的第二个写者（R-07 之后）**。
- 角色：Python 执行层工程师（唯一写 `orchestrator.py` execute 区段的人）。
- 依赖：R-07 Python 已合并（thread_id/usage 基础）；R-02/R-03 尚未开写 Python。

## 1. 目标

让工具执行满足三条铁律：
1. **签名不漂移**：registry 里任何 handler 被调用都不得因注入 `workspace_path/agent_id` 抛 `TypeError`；
2. **失败不杀任务**：工具业务异常、超时、门禁拒绝都以 `ToolResult(ok=False)` 回灌模型，任务继续/可解释收口；只有取消/撤权上抛；
3. **执行有上下界**：每个工具独立超时；同步 Office/文件 IO 不阻塞事件循环；日志不落正文/命令原文。

### 非目标（硬边界）

- 不做后台 Job/spool/JobStore（Harness Phase 1，R-07 之后的 H1）。
- 不改工具 schema 对外的自然语言描述（只补 required/类型）；不改 `contracts/**`、Java、前端、DB。
- 不改权限策略语义、计划确认、thread_id、usage 字段（分别归 R-03/R-02/R-07）。
- 不把 handler 全部改成 `**kwargs`；不修改测试去掩盖签名差异。

## 2. 现状与根因（证据）

- `orchestrator.py:2901-2912`：无条件 `injected={"workspace_path": workspace_path or None}`，`handler(**tool_args, **injected)`。
- `web_tools.py:162-168` / `:195-200`、`system_tools.py:36`、`daymind_tools.py:147-152,207-216,311,421`：签名无 `workspace_path`、无 `**kwargs`。
- `seed.sql:276-280`：demo Agent 已绑定 `system_monitor/web_search/web_scrape` → 真实任务可触发。
- `orchestrator.py:4528`：只捕获 `PathNotAllowedError`；`:2914-2924` 其余异常 re-raise → `_handle_task_error` 整任务 error。
- `office_tools.py:289/343/395`：async 函数内直接调用同步 `write_docx/read_xlsx`。
- `orchestrator.py:4573-4576`：`args=%s` 打印完整入参。
- `registry.py:497-509`：`_TOOL_REQUIRED_PARAMS` 未覆盖 `daymind_*`/`system_monitor`。
- 已知假阳性：`tests/test_orchestrator.py:87-92` 的 `_SpyHandler(**kwargs)` 会吞掉签名差异。

## 3. 改动设计

### 3.1 注入按签名过滤

在 `_call_tool_handler_with_snapshot` 内：

```python
import inspect
sig = inspect.signature(handler)
accepts_var_kw = any(p.kind is inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
injected = {"workspace_path": workspace_path, "agent_id": agent_id}
if not accepts_var_kw:
    injected = {k: v for k, v in injected.items() if k in sig.parameters}
result = await handler(**tool_args, **injected)
```

- 保留 `delegate` 的 `agent_id` 特例（`:2908-2911`）与 MCP `**kwargs` 兼容。
- 新增 `CONTEXT_FREE_TOOLS` 白名单（`web_search/web_scrape/system_monitor/daymind_*`），契约测试要求：
  - 白名单内工具：签名无上下文参数是**允许**的；
  - 白名单外工具：必须显式接收 `workspace_path`+`agent_id` 或 `**kwargs`，否则测试失败。

### 3.2 异常矩阵（软失败）

```python
try:
    result = await asyncio.wait_for(handler(...), timeout=tool_timeout(name))
except asyncio.CancelledError:
    raise
except MandateRevokedError:
    raise
except PathNotAllowedError as exc:
    result = ToolResult(tool=name, ok=False, message=f"路径被拒绝：{exc}；请使用工作区内绝对路径")
except ApiError as exc:
    result = ToolResult(tool=name, ok=False, message=f"{exc.code}: {exc.message}")
except (ToolBlockedError, FileTypeBlockedError) as exc:
    result = ToolResult(tool=name, ok=False, message=f"安全门禁拒绝：{exc}")
except Exception as exc:
    logger.exception("工具执行异常（软失败）：tool=%s", name)
    result = ToolResult(tool=name, ok=False, error_code="tool_error",
                        message=f"工具执行失败：{type(exc).__name__}")
```

- 软失败后：写 trace/step（status=error）、回灌 `ToolMessage`、`continue`；不得进入 `_handle_task_error`。
- 同一 `tool+args_hash` 连续失败 3 次 → 退出 ReAct 循环，输出"工具不可用"汇总。
- 写/外部工具软失败 → 用 `verification_for_blocked_tool(name, reason)` 记 failed，完成闸不得 done。
- `_tool_result_to_content`：`ok=False` 时保留 `error_code` 与结构化 `data` 摘要（Harness Phase 0.7），不只 message。

### 3.3 超时与线程卸载

- 新增配置（`config.py`）：`tool_timeout_seconds: str = ""`（JSON 覆盖），解析为 dict；默认：read 30、write 60、web 30、office 60、mcp 60、exec 走沙箱 120；0=不启用。
- `asyncio.wait_for` 只包 handler 协程；`CancelledError` 原样上抛。
- `office_tools.py` / `file_tools.py` 的同步 IO 改为 `await asyncio.to_thread(...)`；不改签名与返回结构。

### 3.4 日志脱敏

- `_safe_args_for_log(name, args)`：只输出 `{key: {type, len|hash8}}`；`file_write.content`、`shell_exec.command`、URL 查询串不落 INFO。
- 把 `main.py` 的 `_WsCredentialRedactionFilter` 同时挂到 root logger（或复用同一 filter 类）；`orchestrator.py:4573` 改用它。
- 审计原文仍走 `tool_result_events` 账本（已有），不在日志复制。

### 3.5 R-07P 尾项（并入本卡，R-07P 已把载荷字段就绪）

R-07P 已完成 `report_usage` 的 run_id/cache 解析，但生产调用点与 Pydantic 模型未接：
- `orchestrator._report_llm_usage_from_message`（唯一生产调用点）调用 `report_usage` 时补 `run_id=ctx.run_id` 与 `usage_metadata=message.usage_metadata`（四行内）；缺 run_id 时 WARN，不伪造。
- `app/schemas/callback.py` 的 `CallbackUsageRequest` 增 additive 字段：`run_id`、`cached_input_tokens`、`cache_creation_input_tokens`、`cache_report_status`（reported/not_reported/unsupported）、`tool_cache_hits`；保持 `extra="ignore"` 兼容旧上游。
- 测试：usage_metadata 有 cache 读数 → 载荷 reported；无读数 → not_reported 且字段 null（不写 0）；run_id 透传。
- 验收对应 R-07 V-5；完成后 R-07 卡才算全绿。

### 3.6 参数 schema 补齐

- `_TOOL_REQUIRED_PARAMS` 补：`system_monitor` 无必填；`daymind_query_schedule` 无必填；`daymind_create_task:[title,date,time_key]`；`daymind_update_task:[task_id]`；`daymind_delete_task:[task_id]`；`daymind_create_habit:[name]`；`daymind_check_habit:[habit]`；`daymind_due_reminders` 无必填。
- 参数类型补：`days/window_minutes` integer；`checked` boolean；`priority/repeat_rule` string（默认）。

## 4. 可写白名单

- `ai-python/app/core/orchestrator.py`（仅 2844-2936、4528-4572、4573-4576 与所需 imports；**不碰** 1387-1408/2195-2266/2978-2984）。
- `ai-python/app/tools/base.py`、`registry.py`、`office_tools.py`、`file_tools.py`。
- `ai-python/app/core/config.py`（仅新增 `tool_timeout_seconds`；不改任何默认开关）。
- `ai-python/app/schemas/callback.py`（仅 `CallbackUsageRequest` additive 字段，R-07P 尾项）。
- 新增 `ai-python/app/tools/context.py`（可选；若不新增则内联 helper）。
- `ai-python/tests/test_tool_kernel.py`、`tests/test_tool_contract.py`，以及受影响测试的最小 fixture 修正。
- 报告：`doc/电子规划/ag/report/R-01-报告.md`。
- **不改**：`contracts/**`、`backend-java/**`、`frontend/**`、`database/**`、`app/safety/**`、`app/core/prompts/**`、其它 Python 模块、worktrees。

## 5. 已知陷阱

1. `_SpyHandler(**kwargs)` 会掩盖签名差异；契约测试必须用 `inspect.signature` + registry 真实 handler。
2. 不要用 `except Exception` 包住 `CancelledError`/`MandateRevokedError`/`KeyboardInterrupt`；取消必须能打断任务。
3. `PathNotAllowedError` 的专用文案是给模型自纠用的，不要并入通用错误。
4. `delegate` 的 `agent_id` 含义与通用注入不同（目标子 Agent），过滤时不得覆盖。
5. MCP handler 可能接受 `**kwargs` 但不接受 `workspace_path`；按 `VAR_KEYWORD` 放行是安全的最小假设，但仍要测一个 MCP fake。
6. `verify_tool_result_async` 只应在有真实副作用声明时调用；软失败不要生成"verified"。
7. `asyncio.to_thread` 会让同步异常跨线程抛回；保持异常矩阵在外层。
8. 超时测试不要真 sleep 30s；用 0.01s 覆盖配置。
9. `orchestrator.py` 只改指定区段；不要重排 imports 之外的格式，避免与 R-02/R-03/R-07 冲突。
10. 日志脱敏不要删掉现有 `tool_result_events` 入账逻辑（CLC 负债偿还）。

## 6. 验收（V-1..V-7）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | registry 全部 handler 通过签名契约测试；10 个 context-free 工具不再 TypeError | `pytest tests/test_tool_contract.py -q` |
| V-2 | fake handler 抛 `ApiError/RuntimeError/TimeoutError/ToolBlockedError`：任务不 error，trace 有失败，模型收到文本 | `pytest tests/test_tool_kernel.py -q` |
| V-3 | 同工具连续失败 3 次退出循环且有汇总 | 上述测试 |
| V-4 | 每工具超时生效；Office 大文件执行期间 WS 心跳正常 | 集成测试/计时日志 |
| V-5 | file_write 正文/命令不出现在 INFO 日志；root filter 脱敏 ticket/token | `grep` + 日志断言 |
| V-6 | `_TOOL_REQUIRED_PARAMS` 覆盖 daymind/system；模型漏参时返回可读错误而非崩溃 | schema 快照测试 |
| V-7 | 受影响既有套件（orchestrator/tools）全绿 | `pytest tests/test_orchestrator.py tests/test_tool_*.py` |

## 7. 测试与停手

- 定向跑：`tests/test_tool_contract.py tests/test_tool_kernel.py tests/test_orchestrator.py tests/test_ag_permission_policy.py`；不跑全量、不启停服务。
- 可真任务复跑 R-01 的 3 类冒烟（由主控执行）：简单 file_write、office docx、错误输入（读缺失文件）。
- **停手**：需要改 `contracts/**`/Java/DB；需要改 handler 签名本身而不是注入过滤；需要调整权限/计划/thread_id；发现第二个写者在改 `orchestrator.py`；测试必须真 LLM 才能通过。
- 报告含：改动行段、契约测试输出、3 类冒烟结果、未实测项、回滚方式（`TOOL_SOFT_FAIL=0` 或 revert）。