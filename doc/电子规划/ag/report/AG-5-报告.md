# AG-5 报告 · 最小 MCP Client（stdio + Streamable HTTP）

> 卡：`doc/电子规划/ag/cards/AG-5-MCP.md`
> 日期：2026-11-22
> 基线：master `4879f5a`（见 §10 基线偏差说明）
> Worktree：`C:/Users/Lenovo/Desktop/Verbot-worktrees/ag5`，分支 `feat/ag5-mcp`（未 commit）

---

## 0. 结论与验收映射

已实现一个零新依赖的最小 MCP 客户端库 `app/mcp/**`：JSON-RPC 2.0、initialize/initialized、
tools/list 分页、tools/call、超时/取消/关闭、stdio（无孤儿）与 Streamable HTTP（JSON/SSE/session）。
未接 registry/orchestrator/config/UI，不自动批准、不执行工具返回内容。

| # | 判据 | 结果 | 证据 |
|---|---|---|---|
| V-1 | stdio initialize/list/call/close 全链路 | 通过 | `test_stdio_full_flow_pagination_and_no_orphan`，§7 原始输出 |
| V-2 | Streamable HTTP JSON/SSE/session/错误 | 通过 | `test_http_json_flow_*` / `test_http_sse_*` / `test_http_batch_*` / `test_http_error_*` |
| V-3 | 超时/取消/进程退出/关闭无泄漏 | 通过 | `test_stdio_timeout_*`、`test_stdio_caller_cancellation_*`、`test_stdio_process_exit_*`、`test_stdio_close_*`；psutil 断言 + 进程计数 0 |
| V-4 | 命名空间/schema/参数校验/分页 | 通过 | `test_namespace_helpers`、`test_tool_catalog_conflicts`、`test_stdio_rejects_*`、HTTP 游标循环/重复工具用例 |
| V-5 | 零新依赖、零共享文件改动、diff 仅白名单 | 通过 | §8：`git diff --stat` 为空；requirements/environment.yml 无 diff |
| V-6 | 未实测项披露 | 已披露 | §9 |

**43 passed / 0 failed / 0 skipped**（连续三次合跑：2.52s、2.46s、2.38s）。

---

## 1. 交付物与 API

| 文件 | 内容 |
|---|---|
| `ai-python/app/mcp/__init__.py` | 包出口与包级说明 |
| `ai-python/app/mcp/protocol.py` | JSON-RPC 2.0 消息模型、错误对象、异常分类、行帧编解码、请求 id |
| `ai-python/app/mcp/stdio.py` | stdio 传输：子进程、逐行 JSON、stderr 排空、超时/取消/关闭 |
| `ai-python/app/mcp/http.py` | Streamable HTTP 传输：POST、JSON/SSE、`Mcp-Session-Id`、DELETE 关闭 |
| `ai-python/app/mcp/client.py` | `McpClient`（initialize/list/call/close）、`McpServerConfig`、`McpTool`、`McpToolCatalog`、命名空间 |
| `ai-python/tests/ag_fake_mcp_server.py` | 假 stdio server（标准库；分页/慢响应/错误/崩溃/取消/环境探测） |
| `ai-python/tests/test_ag_mcp_client.py` | 24 个用例：stdio 全链路、错误、超时、取消、退出、关闭、env、命名空间、配置 |
| `ai-python/tests/test_ag_mcp_transports.py` | 19 个用例：HTTP JSON/SSE/batch/session/header/4xx-5xx/超时 + JSON-RPC 帧单元测试 |

公开 API（签名以源码为准）：

```python
McpServerConfig(name, transport="stdio", command=None, args=(), env=None, cwd=None,
                url=None, headers=None, timeout=30.0, close_timeout=3.0,
                max_tool_pages=50, stderr_limit=8192)

McpClient(config, *, transport=None)
  await client.connect(preload_tools=True) -> McpClient
  await client.list_tools() -> list[McpTool]
  await client.call_tool(name, arguments=None) -> McpCallResult
  await client.close()          # 幂等；支持 async with

McpTool(server, name, description, input_schema)
  .namespaced_name -> "mcp__{server}__{tool}"
  .to_llm_schema() -> OpenAI function schema

McpCallResult(tool, content, structured_content, is_error, raw)

McpToolCatalog()
  .register_server(server, tools)  # 重复 server / 命名冲突 → McpValidationError
  .get(namespaced_name) / in / len() / iter()

namespace_tool(server, tool) / split_namespaced_tool(name)
```

---

## 2. 协议子集与错误映射

协议子集（与卡一致，未扩到 resources/prompts/roots/sampling/elicitation）：

- JSON-RPC 2.0：request / response / notification / error；id 单调递增（整数）。
- initialize：发送 `protocolVersion`（默认 `2025-06-18`）、`capabilities: {}`、`clientInfo={"name":"verbot-mcp-client","version":"0.1.0"}`；
  **采用服务器返回的 protocolVersion**（假 server 回退 `2024-11-05`，客户端记录并使用该值，见 V-1 用例）。
- `notifications/initialized`：initialize 成功后的通知。
- `tools/list`：`cursor` 分页循环；`nextCursor` 空/缺失结束；重复游标或超过 `max_tool_pages` 报协议错误。
- `tools/call`：`{"name","arguments"}`；arguments 必须是对象；返回
  `content[] / structuredContent / isError`，工具级 `isError=true` 作为**结果**返回而非异常。
- 取消：调用方取消 asyncio task / 请求超时 → 发送 `notifications/cancelled`（stdio），并清理本地 future。
- 关闭：stdio 关 stdin → terminate → 超时 kill → wait；HTTP 有 session 时尽力 DELETE。

错误分类：

| 场景 | 异常 |
|---|---|
| 非法 JSON / 非法 JSON-RPC 结构 / 服务器 error 响应（initialize、tools/list 等） | `McpProtocolError`（携带 `rpc_error: McpError`） |
| `tools/call` 收到 JSON-RPC error | `McpToolError`（携带 `rpc_error`，含工具名） |
| 请求超时（stdio wait_for / HTTP asyncio.timeout / httpx.TimeoutException） | `McpTimeoutError` |
| 子进程启动失败 / 进程退出 / 管道断开 / HTTP 非 2xx | `McpTransportError`（HTTP 带 `status_code`） |
| 参数不是 dict / 工具名非法 / 配置非法 / 命名空间冲突 | `McpValidationError`（同时是 `ValueError`） |

所有异常 `str()` 只含方法名、错误码、状态码；**不含**请求头、响应正文、环境变量：
HTTP 非 2xx 只记录状态码，不保留响应正文（避免服务器回显 token 造成二次泄露）。

---

## 3. 传输实现

### stdio（`stdio.py`）

- `asyncio.create_subprocess_exec(command, *args, ...)`，禁止 shell；stdin/stdout/stderr=PIPE。
- stdout 按行读取（上限 4 MiB），JSON-RPC 逐行解析；**stderr 独立 task 排空**到限长缓冲
  （`stderr_limit`，默认 8 KiB），仅诊断，不混协议。
- 子进程环境 = 白名单（PATH/SYSTEMROOT/COMSPEC/TEMP/APPDATA/HOME 等）+ 调用方显式 `env`；
  **不继承**父进程任意环境变量（测试：父进程 `AG5_PARENT_SECRET` 不出现在子进程）。
- 超时：写超时 + 响应 `wait_for` 超时；超时/任务取消均发 `notifications/cancelled`。
- 进程退出：reader EOF → 取 returncode → 以 `McpTransportError` 失败所有 pending；后续请求立即报传输错误。
- 关闭：`_fail_pending` → 关 stdin → terminate → 超时 kill → wait → 取消 reader/stderr task；幂等。
- 容错：stdout 上非协议行（服务器误打印日志）计入 `stdout_diagnostics` 并跳过，不破坏后续帧。

### Streamable HTTP（`http.py`）

- POST JSON-RPC 到单一 URL；请求头：
  `Content-Type: application/json`、`Accept: application/json, text/event-stream`、
  调用方 headers（Authorization 等）、会话建立后的 `Mcp-Session-Id`、协商后的 `MCP-Protocol-Version`。
- 响应 `application/json`：单条或批量数组，按 id 取匹配响应；
  `text/event-stream`：逐行解析 `data:`（多行按 `\n` 合并），忽略注释/通知，取匹配 id 的响应。
- `Mcp-Session-Id`：从响应头捕获；校验可见 ASCII（0x21–0x7E）；中途变化报协议错误。
- 202（通知）：视为已接收；请求收到 202 → 协议错误。
- 关闭：有 session 时 DELETE（带 session 头），超时/4xx/5xx 静默忽略；自有 httpx client 关闭，
  注入的 `http_client` 所有权归调用方。
- 超时：`asyncio.timeout` 包住整个交换 + `httpx.TimeoutException` 映射；不自动重试（尤其 tools/call）。

---

## 4. 命名空间与冲突

- 规则：`mcp__{server}__{tool}`，server/tool 均匹配 `^[A-Za-z0-9_-]{1,64}$`；
  生成名总长度 ≤ 64（OpenAI function 名限制）；非法字符/超长 → `McpValidationError`。
- `McpClient.call_tool` 同时接受原始工具名和带命名空间名；命名空间 server 与当前 client 不一致 → 拒绝。
- `tools/list` 内重复工具名 → `McpProtocolError`；游标循环/超页数 → `McpProtocolError`。
- `McpToolCatalog` 跨 server 索引：重复 server、同 server 重复工具、命名空间冲突 → `McpValidationError`。

---

## 5. 安全边界

- **不自动批准、不自动执行**：客户端只返回工具结果；返回的 content 是数据，不 eval/不执行。
- **不接权限层**：MCP 工具默认应视为 external；权限/审批必须由 AG-3 与 G-A2 接入（本卡不实现）。
- **不泄露密钥**：错误消息/日志不含 headers、env、响应正文；stderr 缓冲仅内存诊断，不进入异常文本。
- **最小环境**：stdio 子进程不继承父进程任意环境变量。
- **不联网测试**：仅本地假 server + `httpx.MockTransport`；未连接任何真实 MCP server/互联网。
- **不改共享文件**：registry/orchestrator/config/contracts/DB/UI 均未改动；不做自动注册。

---

## 6. Hook 规格（交 G-A2，本卡不改共享文件）

接线位置（只读定位，来自基线源码）：

- 工具 schema 生成：`app/core/orchestrator.py::_build_tool_schemas(specs)`（约 L3177）。
- ReAct 工具分发：`app/core/orchestrator.py::_call_llm_for_reply`（约 L2716）内的
  `name not in tool_codes` 白名单、`registry.assert_invokable(name)`、`handler(**call_args, ...)` 段（约 L2890–2975）。

建议步骤：

1. **配置**：主控从 settings/JSON 构造 `McpServerConfig`（不得自动读 `.env` 密钥；headers/env 由调用方注入），
   每个 server 一个 `McpClient`。建议服务 lifespan 或任务开始时连接；单 server 失败隔离（捕获 `McpClientError`，
   只禁用该 server 的工具，不阻断任务）。
2. **工具注册**：`client.connect(preload_tools=True)` 后，遍历 `client.tools`，
   `tool.to_llm_schema()` 追加到 LLM 工具 schema；同时把 `McpTool` 放入 `McpToolCatalog`（或等价映射）
   以便按 `mcp__server__tool` 反查。
3. **调用插入点**（`_call_llm_for_reply` 工具循环）：
   - `tool_codes` 白名单需纳入 MCP 命名空间工具名；
   - 内置工具仍走 `registry.assert_invokable`；MCP 名称走 `client.call_tool(name, raw_args)`；
   - **不要**把内置的 `call_args = {k: v for k, v in raw_args if k in spec.parameters}` 裁剪套到 MCP
     （MCP 参数由 `inputSchema`/server 校验）；
   - 结果映射：`ToolResult(tool=name, ok=not call_result.is_error, message=...,
     data={"content": list(call_result.content), "structuredContent": call_result.structured_content})`；
     MCP 文本/结构化内容视为不可信，交给上层展示/验证，不执行。
4. **权限**：MCP 工具调用前必须过 AG-3 权限策略 + 现有 guard；默认 `external`/高风险 ask；
   本客户端不做任何批准判断。
5. **验证/快照**：AG-1 可按 `(server, tool)` 注册验证探针；AG-4 不假设 MCP 工具会写本地工作区。
6. **生命周期**：任务结束/服务关闭 `await client.close()`；HTTP 会尽力 DELETE 会话，stdio 会终止子进程。
7. **可观测**：日志只记 server/tool/耗时/错误类型；不打印完整 arguments、headers 或 env。
8. **失败语义**：`McpTimeoutError`/`McpTransportError` 作为工具失败回灌模型；`tools/call` 不自动重试；
   server 不可用只影响其工具。

---

## 7. 测试与原始输出

环境：Windows 10.0.26100 / Python 3.14.7 / pytest 9.2.0 / httpx 0.28.1 / psutil 7.2.2。
运行目录：`ai-python`；命令前缀 `PYTHONIOENCODING=utf-8 py -3.14 -m pytest`。

### 7.1 分文件

```
$ py -3.14 -m pytest tests/test_ag_mcp_client.py -q 2>&1 | tail -8
........................                                                 [100%]
============================== warnings summary ===============================
..\..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
24 passed, 13 warnings in 2.17s
```

```
$ py -3.14 -m pytest tests/test_ag_mcp_transports.py -q 2>&1 | tail -8
...................                                                      [100%]
============================== warnings summary ===============================
..\..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
19 passed, 13 warnings in 0.52s
```

### 7.2 合跑（最终代码）

```
$ py -3.14 -m pytest tests/test_ag_mcp_client.py tests/test_ag_mcp_transports.py -q 2>&1 | tail -3
43 passed, 13 warnings in 2.33s
```
此前同一套用例的连续三次合跑分别为 `43 passed`（2.52s / 2.46s / 2.38s）。

> 13 条 warning 来自 site-packages 的 `langsmith` 弃用提示（经既有 conftest/import 链触发），
> 与 AG-5 代码无关；0 skipped。

### 7.3 无孤儿进程

- 用例内断言：`await client.close()` 后 `process.returncode is not None` 且 `not psutil.pid_exists(pid)`。
- 测试结束后进程计数：

```
PS> Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
      Where-Object { $_.CommandLine -like '*ag_fake_mcp_server*' } | Measure-Object | Select -Expand Count
0
```

---

## 8. 白名单 diff / 零新依赖 / 零共享文件

```
$ git status --short --untracked-files=all
?? ai-python/app/mcp/__init__.py
?? ai-python/app/mcp/client.py
?? ai-python/app/mcp/http.py
?? ai-python/app/mcp/protocol.py
?? ai-python/app/mcp/stdio.py
?? ai-python/tests/ag_fake_mcp_server.py
?? ai-python/tests/test_ag_mcp_client.py
?? ai-python/tests/test_ag_mcp_transports.py
?? doc/电子规划/ag/report/AG-5-报告.md

$ git diff --stat
（空）

$ git diff -- ai-python/requirements.txt ai-python/environment.yml | wc -l
0
```

- 未执行 `pip install`；未新增 `mcp` SDK 或任何第三方包（运行时仅标准库 + 既有 `httpx`；
  测试用既有 `pytest`/`psutil`）。
- 未修改 registry/orchestrator/config/contracts/database/前端；未 commit。

---

## 9. 未实测项与已知限制（V-6）

未实测（无真实基础设施，按卡要求不联网）：

1. **真实第三方 MCP server**（npm/uvx/各语言实现）未接入；只用本地假 server 与 MockTransport。
2. **OAuth / 远程鉴权** 未实现；仅支持调用方静态 headers（如 Authorization）。
3. **SSE 长连接 / 同会话多请求复用** 未测；HTTP 实现是一请求一 POST、读到匹配 id 即结束，
   不支持 GET 监听通道、断线续传或会话恢复。
4. **跨平台进程清理**：仅在 Windows 10 实测 terminate/kill；POSIX 信号语义未测。
5. **服务器发起请求**（sampling/roots/elicitation）按最小子集忽略；resources/prompts 未实现。
6. **通知**：服务器通知只计数并忽略，不处理 `tools/list_changed`。
7. **客户端→服务器批量请求**未实现；仅解析批量响应。
8. **与 registry/orchestrator/权限层集成**未做（属 G-A2），工具实际调用链未验证。
9. 真实服务器的 **stdout 噪声/编码差异**未测；当前容忍非 JSON 行，可能把协议错误延迟到超时暴露。

已知限制/行为：

- `close()` 在假 server 上观察到 returncode=1（Windows terminate），但无孤儿；非“优雅退出码”保证。
- `connect()` 在 initialize/list 失败时会关闭传输并将 client 标记 closed；spawn 失败（start 抛错）
  不标记 closed，需调用方 `close()`（测试覆盖两条路径）。
- 默认请求 `2025-06-18`；服务器回退版本被采纳（假 server 返回 `2024-11-05` 已断言）。
- HTTP 非 2xx 不保留响应正文；stdio 错误不含 stderr 正文，诊断需读 `transport.stderr_tail`（仅内存）。
- 有副作用的 `tools/call` 不自动重试（由调用方决定）。

---

## 10. 环境说明与基线偏差

- 派发提示中的 `<WORKTREE>/<BRANCH>/<AG_BASELINE>` 占位符未替换；主工作树 `C:/Users/Lenovo/Desktop/Verbot`
  含有其他泳道未提交改动（verify/eval 等），且无 AG-0 报告/基线 tag。
- 为遵守“只在自己的 worktree 工作、不碰他人改动”，本 Lane 新建
  `C:/Users/Lenovo/Desktop/Verbot-worktrees/ag5`（分支 `feat/ag5-mcp`），从检出时的 master HEAD
  **4879f5a** 创建（派发说明 §0 记录的 6622065 已前进；此后其他泳道/主控仍在 master 提交，
  本 worktree 保持 4879f5a 不变）。主工作树未做任何修改。
- 未 push、未 commit；报告与代码均为 worktree 内未跟踪文件，交主控 G-A1 评审后统一处理。