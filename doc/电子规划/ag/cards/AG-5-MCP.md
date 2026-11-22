# AG-5 · 最小 MCP Client（stdio + Streamable HTTP）（Wave A · 实现）

- 依据：对标报告 §4.2.8（Trae/Qoder/Codex/DeepSeek 的 MCP；WorkBuddy 连接器）；`doc/电子规划/se/G3-产品验收清单.md` P4（工具副作用/权限）。
- 定位：给 Verbot 补“外部工具生态”的第一块：**最小 MCP Client**（只做 tools/list + tools/call），能接 stdio 与 Streamable HTTP；不接 registry/orchestrator/config/UI。
- 前置：AG-0 基线；工作树干净。

## 0. 现状与缺口

- 现状：`app/tools/registry.py` 是固定 ToolSpec；新增工具要改 Python 代码；Kwey/DayMind 是硬编码 REST 工具；无 MCP/插件/SDK。
- 外部最佳：
  - Trae：Agent 作为 MCP Client；stdio/SSE/Streamable HTTP；内置 Agent 自动获得全部服务器，自定义 Agent 选择。
  - Qoder：MCP Servers；权限/Hooks；CLI/IDE/JetBrains。
  - Codex：MCP 生态 + Skills/Subagents；Sandbox/Approvals。
  - DeepSeek Harness：MCP 与普通工具同层，stdio/Streamable HTTP，带取消/权限检查。
- 本卡只做**客户端最小协议**；不做 MCP Server、resources/prompts/sampling/roots、OAuth/远程云、UI 管理。

## 1. 目标 / 非目标

### 目标

1. 定义 `McpServerConfig(name, transport, command/args/env | url/headers, timeout)`（由调用方注入，不从 config/环境自动读密钥）。
2. stdio 传输：启动子进程、JSON-RPC 2.0、initialize/initialized、tools/list（分页）、tools/call、取消/关闭；stderr 排空。
3. Streamable HTTP 传输：POST JSON-RPC、`Accept: application/json, text/event-stream`、解析 JSON/SSE `data:`、`Mcp-Session-Id` 透传、超时/关闭。
4. 归一化 `McpTool(name, description, inputSchema)`；工具名命名空间 `mcp__{server}__{tool}`（OpenAI function 名安全）。
5. 错误映射：JSON-RPC error/超时/进程退出/HTTP 错误 → 结构化异常；不泄露 token/环境。
6. 纯客户端库 + 单测（假 stdio server + httpx MockTransport）；**零新依赖**。

### 非目标

- 不做 MCP Server、resources/prompts/roots/sampling/elicitation。
- 不做 OAuth/远程云/多租户鉴权；仅 API key/header 透传（由调用方提供）。
- 不接 `registry.py`/orchestrator/config/UI；不自动批准工具；权限策略由 AG-3/G-A2 接入。
- 不实现插件市场/SkillHub（Wave C）。

## 2. 可写白名单

| 文件 | 权限 |
|---|---|
| `ai-python/app/mcp/__init__.py` | 新建 |
| `ai-python/app/mcp/protocol.py` | 新建：JSON-RPC/消息/错误 |
| `ai-python/app/mcp/stdio.py` | 新建：stdio transport |
| `ai-python/app/mcp/http.py` | 新建：Streamable HTTP transport |
| `ai-python/app/mcp/client.py` | 新建：initialize/list/call/close + 命名空间 |
| `ai-python/tests/ag_fake_mcp_server.py` | 新建：假 stdio server（测试用） |
| `ai-python/tests/test_ag_mcp_client.py` | 新建 |
| `ai-python/tests/test_ag_mcp_transports.py` | 新建 |
| `doc/电子规划/ag/report/AG-5-报告.md` | 新建 |

## 3. 禁止

- 新增第三方依赖（**尤其 `mcp` SDK**；如确需，停手上报，不得 pip install）。
- 改 `registry.py`/orchestrator/config/contracts/DB/前端；不自动注册工具、不自动批准。
- 用 `shell=True` 拼命令；stdin/stdout 不混日志；不把 stderr 正文当协议。
- 读取/回显密钥/token；把 token 写进日志/报告/测试 fixture。
- 连接真实外部 MCP 服务器/互联网；测试只用本地假 server/httpx MockTransport。
- 把 MCP 工具默认视为安全；权限/沙箱/验证必须由上层接入。

## 4. 动作

### 4.1 协议层（`protocol.py`）

- JSON-RPC 2.0：request/response/notification/error；id 单调；超时与取消。
- 消息对象：`McpRequest`/`McpResponse`/`McpNotification`/`McpError(code,message,data)`。
- 版本/能力：initialize 发送 `protocolVersion`（按服务器返回；不硬编码未来版本）、clientInfo（Verbot/版本）、capabilities（最小集）。
- 错误分类：`McpProtocolError`/`McpTimeoutError`/`McpTransportError`/`McpToolError`；消息不含密钥。

### 4.2 stdio（`stdio.py`）

- 启动：`asyncio.create_subprocess_exec(command, *args, stdin/stdout/stderr=PIPE, env=minimal_env)`；禁止 shell。
- 读：按行/JSON 流读取；stderr 单独 task 排空到限长缓冲（仅诊断，不混协议）。
- 写：JSON 一行；flush；超时。
- 关闭：关闭 stdin → terminate → 超时 kill → await；确保无孤儿进程。
- 取消：发送 `notifications/cancelled`（若服务器支持）；本地 request future 取消。
- 测试 fake server：支持 initialize/tools/list/tools/call/慢响应/错误/退出；不联网。

### 4.3 Streamable HTTP（`http.py`）

- POST JSON-RPC 到 `url`；请求头：`Content-Type: application/json`、`Accept: application/json, text/event-stream`、调用方提供的 headers（Authorization 等）。
- 响应：
  - `application/json` → 单条/批量 JSON-RPC；
  - `text/event-stream` → 逐行解析 `data:`，取匹配 id 的响应；支持通知；
  - 透传/更新 `Mcp-Session-Id`（若服务器返回）；关闭时 DELETE/终止会话（若协议要求，按最小实现）。
- 超时/非 2xx/非法 JSON/SSE 解析失败 → 结构化错误；不重试有副作用的 tools/call（可重试 initialize/list，由调用方决定）。
- 测试：`httpx.MockTransport` 模拟 JSON/SSE/错误/超时；不连外网。

### 4.4 Client（`client.py`）

- `McpClient.connect()`：transport start → initialize → initialized notification；保存 server capabilities/tools。
- `list_tools()`：分页 cursor 循环（有上限/防死循环）；返回 `McpTool`。
- `call_tool(name, arguments)`：参数必须是 dict；返回 content/structuredContent/isError；超时/错误分类。
- 命名空间：`mcp__{server}__{tool}`；保留原始 server/tool 映射；冲突检测（同名 server/工具）。
- 生命周期：async context manager；close 幂等；异常关闭；不泄漏进程/连接。
- 安全：工具输出视为不可信文本；不执行其中的命令；不在日志打印完整参数（可能含用户数据）——只记 tool/server/耗时/错误类型。

### 4.5 Hook 规格（交 G-A2）

- 由 G-A2 读取 MCP server 配置（settings/JSON），为每个 server 建 client；`list_tools` 后转成 ToolSpec/LLM schema（工具名带命名空间）。
- 工具调用前必须过 AG-3 权限策略 + 现有 guard；MCP 工具默认 `external`，高风险需 ask；验证探针由 AG-1 策略表按 server/tool 注册。
- 失败降级：server 不可用只影响其工具，不阻断任务；启动时探测/缓存工具列表；超时/重连策略由 G-A2 定。
- 不在本卡改 registry；hook 规格写清函数名/签名/插入点。

## 5. 测试

- stdio：initialize → tools/list → tools/call 成功；错误码；超时；进程退出；关闭无孤儿；stderr 不污染协议。
- HTTP：JSON 响应；SSE 响应；session header；4xx/5xx；超时；非法 JSON；headers 不泄露。
- 命名空间/分页/重复 server/工具冲突。
- 安全：arguments 不是 dict 拒绝；工具名不支持字符拒绝；不执行返回内容；测试不读真实 token。
- 全部本地；`pytest` 无网络依赖。

## 6. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | stdio initialize/list/call/close 全链路通过 | pytest 原始输出 |
| V-2 | Streamable HTTP JSON/SSE/session/错误通过 | pytest 原始输出 |
| V-3 | 超时/取消/进程退出/关闭无泄漏 | 测试输出/断言 |
| V-4 | 命名空间/schema/参数校验/分页正确 | 测试输出 |
| V-5 | 零新依赖、零共享文件改动、diff 仅白名单 | `pip freeze`/requirements 未变；`git diff --stat` |
| V-6 | 未实测：真实第三方 MCP server/OAuth/SSE 长连接/跨平台进程清理未测 | 报告披露 |

## 7. 交付物

- `app/mcp/**` + 测试 + 假 server。
- `report/AG-5-报告.md`：协议子集/传输实现、错误映射、命名空间、安全边界、hook 规格、原始 pytest 输出、白名单 diff、未实测项。

## 8. 停手/上报

- 必须引入 `mcp` SDK 才能满足基本协议 → 停，提交依赖裁决（禁止自行 pip install）。
- 需要 OAuth/云 MCP/真实服务器才能测试 → 停，不联网；用 fake 替代。
- 需要改 registry/orchestrator/config/contracts/UI → 停，交 G-A2。
- 需要执行 MCP 返回内容/自动批准 → 停（安全边界）。
- 协议子集与目标服务器不兼容 → 停，贴服务器/协议版本与差异。