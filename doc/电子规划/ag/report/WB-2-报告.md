# WB-2b 报告 · AG-5 MCP 运行时接入

- 卡：`ag/cards/WB-2-RUNTIME-CLOSE.md` §3/§6/§7；分支 `feat/wb2b-mcp-runtime`，基线 `master e31c2d0`（worktree `Verbot-worktrees/wb2b`）。
- 范围：`ag_mcp_enabled=true` 时把 MCP server 工具并入 ReAct 工具目录并接入写后校验/完成闸；默认 `false` 行为零变化。未改协议/传输库、Java/前端/契约/DB、exec 沙箱参数。
- 状态：**通过**（定向 86 passed；无产品行为翻转；未接真实 MCP server/OAuth/配置 UI）。

## 1. 交付

| 文件 | 变更 |
|---|---|
| `ai-python/app/mcp/runtime.py` | 新增（约 700 行）：配置解析（env 仅允许引用系统变量名，不落密钥）、懒连接/目录缓存、`load_mcp_tools` / `call_mcp_tool` / `close_mcp_clients` / `reset_mcp_runtime`、`register_verification_modes` / `unregister_verification_modes`、`cached_tool_specs`、`to_registry_spec`、`merge` 前命名空间 `mcp__server__tool`。 |
| `ai-python/app/core/config.py` | 新增 `ag_mcp_servers_json: str = ""`；`ag_mcp_enabled` 保持默认 `False`。 |
| `ai-python/app/tools/registry.py` | 新增 `merge_external_tools`（不覆盖内置，冲突跳过并 WARN，幂等重放）；`_builtin_tools` 在 flag 开启时合并已加载 MCP 工具。 |
| `ai-python/app/core/orchestrator.py` | 懒加载并合并目录；`_select_enabled_skill_specs(include_mcp=...)` 追加 MCP 工具（allowlist 只收紧）；每次调用再过 `tool_codes` ∩ `registry.assert_invokable`；MCP 一律 external/ask；`_mcp_tool_capabilities` 登记 `Capability.EXTERNAL`；任务结束 finally 关闭 client（不删目录）。 |
| `ai-python/tests/ag_fake_mcp_server.py` | 新增 `FAKE_MCP_ANNOTATIONS=1` 开关（只读：echo/debug_state/env_keys），默认出参零变化。 |
| `ai-python/tests/test_ag_mcp_runtime.py` | **新增**：7 个用例覆盖卡内五类验收。 |
| `doc/电子规划/ag/report/WB-2-报告.md` | 本报告（不覆盖 `WB-2a-报告.md`）。 |

### 运行时公开 API（核对结论）

- `load_mcp_tools(settings)`：flag 关 → `[]`（不连接、不改目录）；flag 开但无 server → WARN 一次并返回 `[]`；连接失败只 WARN，不阻断任务；按配置指纹变化重载目录。
- `call_mcp_tool(name, args)`：未连接/命名非法/传输错误/`isError`/超时 → `ToolResult(ok=False)`；`CancelledError` 原样上抛并关闭对应 client。
- `close_mcp_clients()`：幂等，只断开连接、**保留工具目录**；`register_verification_modes` 把只读工具记 `read_only`、其余记 `external`，`reset_mcp_runtime` 注销 `mcp__*` 分类。

## 2. 验收证据（原始 pytest 输出）

命令（全部在 `ai-python/`）：

```powershell
$env:PYTHONIOENCODING='utf-8'
py -3.14 -m pytest -q tests/test_ag_mcp_runtime.py tests/test_ag_mcp_client.py `
  tests/test_ag_mcp_transports.py tests/test_orchestrator.py tests/test_delegate_tool.py
```

```text
........................................................................ [ 83%]
..............                                                           [100%]
86 passed, 13 warnings in 4.18s
```

（仅 langsmith 的既有 `asyncio.iscoroutinefunction` DeprecationWarning，13 条。）

### V-2 flag=false：目录与行为零变化

```text
tests/test_ag_mcp_runtime.py::test_flag_off_catalog_and_selection_unchanged PASSED [ 14%]
tests/test_ag_mcp_runtime.py::test_flag_on_without_servers_does_not_idle PASSED [ 28%]
```

断言：`load_mcp_tools` 返回空、`cached_tool_specs()==[]`、无连接、`_builtin_tools()` 清单逐字不变、registry 无 `mcp__*`、`TOOL_MODES` 无 MCP 分类；flag=true 但无配置不空转。

### V-3 flag=true + fake stdio server：list/call/命名空间/关闭

```text
tests/test_ag_mcp_runtime.py::test_flag_on_lists_calls_namespaces_and_close_keeps_catalog PASSED [ 42%]
tests/test_ag_mcp_runtime.py::test_server_disconnect_fails_closed_and_task_can_continue PASSED [ 57%]
```

断言：9 个工具全部以 `mcp__fake__*` 命名合并（LLM schema 透传原生 `inputSchema.required/properties`）；`tool.handler(a=2,b=3)` 经 registry 真实调用返回 `5`；`close_mcp_clients` 后连接为空但目录/注册保留，再次调用快速失败，重连后恢复；`crash` 工具使 server 进程退出 → 调用返回 `ok=False` 不抛异常，后续调用快速失败，重连可继续。

### V-4 MCP external：ask + 非只读 unverified 阻断；readOnly 跳过

```text
tests/test_ag_mcp_runtime.py::test_read_only_hint_skips_verification_and_non_readonly_blocks PASSED [ 71%]
tests/test_ag_mcp_runtime.py::test_orchestrator_selects_mcp_only_when_included_and_treats_external PASSED [ 85%]
tests/test_ag_mcp_runtime.py::test_conflicting_mcp_tool_skipped_builtin_wins PASSED [100%]
```

断言：

- `readOnlyHint=true` → `TOOL_MODES=read_only`，`verify_tool_result_async` 返回 `None`（跳过写后校验）；被拒绝时 `verification_for_blocked_tool` 返回 `None`。
- 非只读/未声明 → `TOOL_MODES=external`，成功调用也返回 `unverified` 且 `blocks_completion=True`，`decide_completion(...).completed is False`；被拒绝/跳过 → `failed` 阻断（与 AG-1/AG-7 完成闸同口径）。
- `unregister_verification_modes()` 后 `TOOL_MODES` 不残留 `mcp__*`。
- 接线：`include_mcp=False` 不追加；`include_mcp=True` 追加全部 MCP 工具；allowlist/strict 空集只收紧（delegate 子 run fail-closed）；`_tool_risk` 恒为 `external`；`_mcp_tool_capabilities` 全量登记 `Capability.EXTERNAL` → 策略 default `Effect.ASK`，`read_only` 模式仍 `DENY`，flag 关闭时为空。
- 冲突：同名已登记工具时 `merge_external_tools` 跳过 MCP spec 并 WARN「内置优先」，内置 spec 保位；flag 开启的 `_builtin_tools` 路径同样不重复内置工具。

### V-5 flags 默认值：无产品行为翻转

- `ag_mcp_enabled` 仓库默认仍为 `False`（`app/core/config.py`），本卡不翻转、不写 `.env`；flag=false 的目录/选择零差异见 V-2。
- `.env.example` 注释与 `AG-WaveB-派发说明.md` §5 的四开关默认记录属 **WB-2c**，本卡未改；本报告不代替 WB-2c 的 V-5 证据。

## 3. 核对结论与缺陷

- 未发现需要修改实现的行为缺陷；`runtime.py` / orchestrator / registry 在全部定向用例下行为符合卡内约束，**未做实现改动**（保持 Stage B 行为不变）。
- 测试侧唯一修正是「每个 async scenario 结束显式 `close_mcp_clients()`」，避免 Windows proactor 在 `asyncio.run` 关循环后回收未关闭管道产生 `PytestUnraisableExceptionWarning`；加 `-W error::pytest.PytestUnraisableExceptionWarning` 复跑仍 7 passed，无实现缺陷含义。
- 关键接线均以「单测 + 代码核对」双证据：MCP 工具进入 `_select_enabled_skill_specs(include_mcp=True)`、每次调用前 `tool_codes` ∩ `registry.assert_invokable`（`orchestrator.py:3623-3645`）、MCP 一律 ask（`orchestrator.py:3819-3822` 的 `or _is_mcp_tool(name)`）、任务结束 finally 关闭 client 且不删目录（`orchestrator.py:816-824`）。

## 4. 限制与未闭合

- 仅使用 `tests/ag_fake_mcp_server.py` 的 **stdio** fake server；未接真实 MCP server，未验证真实网络/权限/限流环境。HTTP 传输库由既有 `test_ag_mcp_transports.py` 覆盖，运行时不额外测 HTTP。
- 未做 OAuth/远程市场、MCP server 配置 UI（卡内非目标）；无 WS 事件/DB 列/契约字段新增。
- 配置按进程静态读取；若同进程热改配置，目录会按指纹重置，但 registry 单例中上一版 MCP spec 不会主动移除（仅影响同进程热改场景，不在本卡范围）。
- 按指令未跑全量套件；定向范围为 runtime + AG-5 client/transports + orchestrator + delegate。

## 5. 与 WB-2a / WB-2c 的关系

- **WB-2a**（沙箱镜像 + exec 真执行）独立交付，见 `WB-2a-报告.md`；本卡不改 exec 路径与隔离参数，MCP 非只读沿用与 exec 相同的 `unverified` 阻断口径。
- **WB-2c**（flags 默认值记录）负责 `.env.example` 与派发说明的默认值文档；本卡只保证 `ag_mcp_enabled` 默认 `false` 且关闭时零差异，不翻转任何产品开关。
- 三张卡合并构成完整「Wave A 运行态收尾」：2a 让 exec 可真实执行、2b 让 MCP 工具可安全接入、2c 固定默认值与文档口径。