# G-A2 集成报告 · Wave A（进行中）

- 日期：2026-11-22
- 基线：`ag-baseline-2026-11-22`（commit `7c12b11`，父 `f3dfe17`）
- 角色：G-A2 集成执行者（主控）
- 状态：**AG-1/AG-2/AG-3/AG-4/AG-5/AG-6 已接入或入库；AG-5 运行时未接；G-A3 真后端/真壳未跑。**
- 纪律：本卡只改允许的共享文件；AG-0 的 baseline commit/tag 已完成；G-A2 集成改动经用户显式授权，随本次 commit 落库；未 push；未重启服务；未起真壳；未读/回显密钥。

---

## 0. 结论速览

| Lane | 状态 | 说明 |
|---|---|---|
| AG-1 VERIFY | ✅ 已接受 | `f3dfe17` 两批（file_write + Kwey/DayMind 探针 + exec 默认阻断 + 真后端正例）；本次复核定向 56 passed |
| AG-2 CONTEXT | ✅ 已接线（默认关闭） | 合并 `app/context/**` + 38/1 skip 测试；新增 `ag_context_enabled`，在 `_call_llm_for_reply` 的 system_parts 追加 Rules/AGENTS.md + 工作区索引；注入测试通过 |
| AG-3 PERMISSION | ✅ 已接线（默认关闭） | 复制 `permission_policy.py` + 159 例测试；orchestrator 在工具循环前调用策略；deny/ask/allow 只收紧，不替代现有 guard |
| AG-4 WORKSPACE | ✅ 已接线（默认关闭） | 复制 `app/workspace/**` + 42/1 skip；`file_write` 前/后快照；失败只 WARN，不阻断 |
| AG-5 MCP | ◐ 库已入库，运行时未接 | `app/mcp/**` + 43 例测试已复制；无 MCP server 配置/UI/真实 server，`ag_mcp_enabled` 预留为 false；未在 orchestrator 接 schema/调用 |
| AG-6 EVENTLOG | ✅ 设计入库/批准 | 设计 890 行 + 报告已复制；存储选型（Java `task_events` canonical）已按用户批准记录；未改 contracts/DB |

**新增 feature flag（默认 false，用户同意）**：

```
AG_PERMISSION_ENABLED=false
AG_PERMISSION_MODE=workspace_write
AG_SNAPSHOT_ENABLED=false
AG_SNAPSHOT_ROOT=
AG_MCP_ENABLED=false
AG_CONTEXT_ENABLED=false
AG_CONTEXT_BUDGET_CHARS=12000
AG_CONTEXT_MAX_FILES=2000
AG_CONTEXT_MAX_FILE_BYTES=262144
AG_CONTEXT_USER_RULES_PATH=
```

---

## 1. 主要 diff

### 1.1 AG-3 权限策略接线

- `ai-python/app/core/config.py`：新增 `ag_permission_enabled`（默认 false）、`ag_permission_mode`（默认 `workspace_write`）。
- `ai-python/app/core/orchestrator.py`：
  - `_ag_permission_enabled()` / `_policy_path_for_tool()` / `_evaluate_permission_policy()`（约 `:2218-2285`）：
    - 仅 flag 开启时构造 `PermissionPolicy`；
    - workspace roots 取 `sandbox_guard.default_allowed_roots(workspace_path)`；
    - 仅 file_* / shell cwd 提取文件系统路径；symlink/junction 探测；
    - 策略异常 fail-closed（DENY）。
  - 工具循环在 `registry.assert_invokable` 之后、现有高风险 panel 之前调用策略：
    - DENY → 回灌 `[权限策略拒绝：reason]`，handler 不执行；
    - ASK → 走现有 `_request_tool_permission`（`reason` 用策略原文），不被 `_task_permission_grants` 静默满足；
    - ALLOW → 继续现有高风险 panel + `sandbox_guard`（策略不放宽 guard）。
  - `_request_tool_permission` 新增可选 `risk/reason` 覆盖参数（默认行为不变）。
- 测试：`tests/test_orchestrator.py` 新增 2 例（read_only 拒绝 file_write、workspace_write 工作区外 ask 走面板）。

### 1.2 AG-4 文件快照接线

- `config.py`：`ag_snapshot_enabled`（默认 false）、`ag_snapshot_root`（空=默认 `<output>/.verbot/snapshots`）。
- `orchestrator.py`：
  - `_call_tool_handler_with_snapshot()`（约 `:2287`）：
    - 仅 flag 开启且 `file_write` 且有 task_id 时快照；
    - `SnapshotManager` 以 `sandbox_output_path` 为 workspace root，before/after + manifest；
    - 快照开始/结束失败只 WARN，不阻断工具；
    - handler 异常时 `finish_checkpoint(status="partial")` 后重新抛出。
  - 工具循环的两处 handler 调用改走该 wrapper（steer 临界区语义不变）。
- 测试：`tests/test_orchestrator.py` 新增 1 例（flag 开启 → `manifest.json` 落盘）。

### 1.3 AG-5 / AG-6 入库

- AG-5：`ai-python/app/mcp/**`（JSON-RPC 2.0 / stdio / Streamable HTTP / namespace）与 43 例测试、报告、假 server 已复制。**运行时未接**：没有 server 配置、UI、真实 MCP server E2E；feature flag 预留 false。
- AG-6：`design/AG-6-事件日志与投影.md`（890 行）+ 报告已复制；存储选型已批准；未改 contracts/DB/WS/前端。
- `.env.example`：追加 AG flags 默认 false；无 token/密钥。

### 1.4 AG-2 上下文接线

- 来源：worktree `C:/Users/Lenovo/Desktop/Verbot-worktrees/ag2`，分支 `feat/ag2-context`，基线 `7c12b11`；交付报告 `report/AG-2-报告.md`。
- 合并：`ai-python/app/context/**`（rules/index/compose/security）+ 3 份测试；复制报告。
- `config.py`：新增 `ag_context_enabled`（默认 false）、`ag_context_budget_chars=12000`、`ag_context_max_files=2000`、`ag_context_max_file_bytes=262144`、`ag_context_user_rules_path=""`。
- `orchestrator.py`：在 `_call_llm_for_reply` 的 `system_parts` 组装段（已确认计划之后、SystemMessage 之前）调用 `collect_context`；规则/索引失败只 WARN，空 bundle 不注入；不覆盖 Agent system_prompt。
- 测试：`tests/test_orchestrator.py` 新增 1 例（AGENTS.md 的 `RULE-ALPHA` 进入 system prompt）；AG-2 自身 38 passed / 1 skipped（Windows 文件符号链接权限）。

---

## 2. 测试原始输出

### 2.1 AG 模块 + 接线定向

```text
$ py -3.14 -m pytest tests/test_verify.py tests/test_verify_policies.py tests/test_verify_integration.py \
    tests/test_ag_permission_policy.py tests/test_ag_workspace_snapshots.py tests/test_ag_workspace_diff.py \
    tests/test_ag_mcp_client.py tests/test_ag_mcp_transports.py tests/test_orchestrator.py \
    tests/test_tool_permission.py tests/test_sandbox_guard.py tests/test_sandbox_security.py -q
363 passed, 14 skipped, 14 warnings in 8.36s
```

（AG-2 合入前为 `324 passed, 13 skipped`；合入后 AG-2 38/1 + Context 注入 1，合计 363/14。）

`test_orchestrator.py` 单独：

```text
20 passed, 14 warnings in 3.43s
```

AG-2 + orchestrator 定向：

```text
$ py -3.14 -m pytest tests/test_orchestrator.py tests/test_ag_context_rules.py tests/test_ag_context_index.py tests/test_ag_context_compose.py -q
58 passed, 1 skipped, 14 warnings in 3.86s
```

### 2.2 全量后端

```text
$ py -3.14 -m pytest -q --deselect tests/test_ws_auth.py::test_endpoint_rejects_when_jwt_secret_missing
1403 passed, 35 skipped, 1 deselected, 21 warnings in 40.30s
```

最终全量无失败（此前一轮曾命中已知 wake 时序 flake，单跑 `1 passed`；按纪律披露、不修）。

已知环境 139：全量不加 deselect 时在 `test_ws_auth` 最后一条后、`effects.py` claim 线程收尾触发 Windows access violation；该用例单独跑 `1 passed`。见 `AG-0-报告.md`。

### 2.3 前端

```text
$ D:/Nodejs/npm.cmd --prefix frontend run test:run
Test Files 23 passed (23)
Tests 414 passed (414)

$ D:/Nodejs/npm.cmd --prefix frontend run type-check
EXIT=0
```

---

## 3. 未集成 / 未实测 / 风险

1. **AG-2 已接入但未实测**：Rules/索引注入对回答质量的影响未测（本卡不调 LLM）；真实大仓库索引性能未基准；`ag_context_enabled` 默认 false，G-A3 开启验证。
2. **AG-5 运行时未接**：MCP 库已入库、测试绿，但没有 server 配置/UI/权限接线/真实 server E2E；`ag_mcp_enabled` 只是预留 flag，当前不改变工具集。
3. **AG-3/AG-4 默认关闭**：只做了模块 + 接线 + 单测；`AG_PERMISSION_ENABLED=false` / `AG_SNAPSHOT_ENABLED=false`，G-A3 真后端/真壳未验证；开启前需确认 UI 提示/磁盘策略。
4. **AG-6 仅设计**：Java `task_events` L1 DDL/契约未实现；需 SE-0/AG-ARCH 流程；G-A2 未改 contracts/DB。
5. **G-A3 未跑**：真后端/真壳 E2E、权限模式真实交互、快照回滚真实任务、MCP 真实 server 均未实测。
6. **全量 flake**：已知 139（test_ws_auth/effects 收尾）与 wake 时序 flake；不在本卡修复。
7. **AG-3 DENY 的 step/ledger**：策略拒绝当前只回灌 ToolMessage + trace，不额外写 task_step（避免扩大共享文件改动）；G-A3 若要求审计步骤，需补。
8. **AG-3 策略路径**：symlink/junction 只检查目标路径本身，父目录 symlink 仍可能漏检；最终写操作仍靠 `sandbox_guard`；G-A3 应做真机路径测试。
9. **AG-4 快照粒度**：当前每个 `file_write` 一个 checkpoint（turn=step），不是 Qoder 式按用户消息链式回滚；保留/GC/大小策略待 G-A3/后续卡。
10. **提交**：AG-0 的 `7c12b11` + tag 已按授权提交；G-A2 集成改动已获用户显式授权，随本次 commit 落库（不 push）。

---

## 4. 待主控/用户确认

1. 是否把 AG-3/AG-4 在 G-A3 真后端验证后默认开启？当前 false。
2. AG-5 运行时是否需要本轮接（需要 server 配置/UI/真实 server），还是留 Wave B。
3. AG-6 存储选型已批准，但 L1 DDL/接口需另立 SE-0/AG-ARCH 变更；是否现在起草。
4. AG-2 已合并并接线（默认 false）；是否在 G-A3 开启上下文注入，验证回答质量/索引性能。
5. G-A2 集成改动已获授权并随本次 commit 落库；后续 G-A3/AG-5 再单独提交。

---

## 5. 结论

**AG-1/AG-2/AG-3/AG-4 已在默认关闭的 feature flag 后完成接线，AG-5 客户端库/AG-6 设计已入库；模块与集成测试全绿。G-A2 的代码集成已完成，但 G-A3 真后端/真壳与 AG-5 运行时仍未跑，不能宣称 Wave A 产品级验收通过；集成改动已获授权随本次 commit 落库。**