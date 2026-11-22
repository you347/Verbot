# WB-2 · Wave A 运行态收尾（沙箱镜像 + AG-5 MCP 运行时 + flags 默认）

- 来源：AG-5 仅库、运行态未接；沙箱镜像缺失导致 exec 只能失败；G-A2 的 flags 默认值仍待用户裁决。
- 依赖：G-A3 并行线先提交 orchestrator 快照根修复；W-D2/W-D4 裁决。

## 1. 目标 / 非目标

### 目标

1. **WB-2a 沙箱镜像**：构建 `sandbox-exec` 预构建镜像，验证 exec allow 路径真实执行；记录 digest 与 runner 参数（`--network=none --read-only --memory=256m --cpus=0.5 --user=1000:1000`）。
2. **WB-2b AG-5 运行时**：在 `ag_mcp_enabled=true` 时把 MCP server 工具接入 ReAct 工具目录；默认 false 行为零变化。
3. **WB-2c flags 记录**：context/permission/snapshot/mcp 默认值按 W-D2 写入文档/`.env.example` 注释；不擅自翻转产品行为。

### 非目标

- 不改 AG-5 协议/传输库（`app/mcp/client.py/http.py/stdio.py/protocol.py` 不动）；
- 不接 MCP server 配置 UI、不做 OAuth/远程市场；
- 不改 exec 沙箱参数、不改权限策略语义；
- 不新增依赖（MCP 已零依赖；镜像依赖由 Dockerfile 固定）。

## 2. WB-2a 沙箱镜像（Infra，无代码）

```powershell
docker compose -f ai-python/sandbox/docker-compose.yml build sandbox-exec
docker images --digests | findstr sandbox
```

- 验收：`code_exec` / `shell_exec` 在 allow_once 后真实执行（如 `ls -la`），任务因 exec 无探针仍 `unverified` → `error`（完成闸不被绕过）；
- 记录：镜像名/digest、构建日志尾部、allow/deny 两个 task_id、`task_steps` 输出；
- 停手：构建需外网拉基础镜像/apt 包 → 先确认网络与授权；镜像与 Dockerfile 不一致 → 停并上报。

## 3. WB-2b AG-5 运行时

### 配置

- `app/core/config.py`：新增 `ag_mcp_servers_json: str = ""`（JSON 数组；每项 `{name, transport: "stdio"|"http", command?, args?, env?, url?, allowed_tools?}`）；不落任何密钥，env 只允许引用系统环境变量名。
- `ag_mcp_enabled` 保持默认 false；无 server 配置时即使 true 也不空转（启动日志说明）。

### 运行时模块

- 新增 `app/mcp/runtime.py`：
  - `load_mcp_tools(settings) -> list[McpToolSpec]`：按配置懒连接、`list_tools`、缓存工具目录；
  - 工具名前缀命名空间（`server.tool`，复用 `namespace_tool`）；
  - `call_mcp_tool(name, args)`：超时/取消/异常归一化为 ToolResult；连接失败只 WARN，不阻断主流程；
  - 关闭钩子：任务结束/进程退出关闭所有 client（已有 API）。
- `registry.py`：flag 开启时把 MCP 工具合并进目录（**不覆盖**内置同名工具；冲突跳过并告警）。
- `orchestrator.py`：工具循环可调用 MCP 工具；MCP 工具一律按 **external** 风险处理——权限 ask；写后校验按注解：
  - `readOnlyHint=true` → 视为 read_only（跳写后校验）；
  - 否则 → 未注册写探针 → `unverified`（阻断 done，与 exec 口径一致）。
- 不新增 WS 事件/DB 列/契约字段；权限复用 `tool_permission_request` 与 AG-7 的 blocked-tool 闸。

### 测试

- 复用 `tests/test_ag_mcp_*` 与 fake stdio server；新增：
  1) flag=false → 工具目录与行为零变化；
  2) flag=true + fake server → tools/list 合并、命名空间正确、call 正常；
  3) fake server 断开 → 工具失败不崩、任务可继续/可失败收口；
  4) readOnlyHint → skipped；非只读 → unverified blocker；
  5) 同名冲突 → 内置优先且告警。

## 4. WB-2c flags 默认值

- 按 W-D2 在 `AG-WaveB-派发说明.md` §5 与 `.env.example` 注释记录；仓库默认：
  `AG_CONTEXT_ENABLED=false / AG_PERMISSION_ENABLED=false / AG_SNAPSHOT_ENABLED=false / AG_MCP_ENABLED=false`。
- 本机 `.env` 的临时开启由主控记录；本卡不写 `.env`。

## 5. 可写白名单

- `ai-python/app/core/config.py`、`app/tools/registry.py`、`app/core/orchestrator.py`（仅 MCP 接线，串行等待 G-A3 提交）
- `ai-python/app/mcp/runtime.py`（新增）
- `ai-python/tests/**`（新增 MCP 运行时测试）
- `ai-python/sandbox/**`（仅构建记录/文档，不改 runner）
- `doc/电子规划/ag/report/WB-2-报告.md`、`.env.example`（注释）
- 不改 Java/前端/契约/DB。

## 6. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 镜像构建成功，digest 记录；exec allow/deny 两路径真实执行/拒绝 | 构建日志 + task_id |
| V-2 | flag=false：`get_tool_registry` 目录与既有测试零差异 | 前后工具数/测试 |
| V-3 | flag=true + fake server：list/call/命名空间/关闭全链路 | pytest 原始输出 |
| V-4 | MCP 外部工具：ask + 非只读 unverified 阻断；readOnly 跳过 | 集成测试 |
| V-5 | flags 默认值记录，无产品行为翻转 | `.env.example` + 文档 |

## 7. 停手

- G-A3 未提交/`orchestrator.py` 有并行未提交冲突 → 停；
- 需要改 `contracts/**` / `database/**` / Java / 前端 → 停；
- 需要真实 MCP server/OAuth/密钥 → 停（fake server 足够）；
- 新增依赖或改沙箱隔离参数 → 停。