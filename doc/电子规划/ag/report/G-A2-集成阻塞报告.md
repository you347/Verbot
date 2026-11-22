# G-A2 集成阻塞报告 · Wave A

- 日期：2026-11-22
- 角色：G-A2 集成执行者（主控）
- 结论：**集成未开始。按 AG 派发说明 §4/§5/§10 的前置条件，当前不能安全修改共享文件。**
- 本报告只做就绪审计与解封计划；**未改任何共享源码、未 commit、未重启服务、未起真壳。**

---

## 0. 阻塞摘要（3 个硬前置 + 1 个语义不一致）

| # | 阻塞 | 证据 | 影响 |
|---|---|---|---|
| B1 | **AG-0 基线未执行** | 无 `ag-baseline-*` tag；主工作树 HEAD `cc29a55`，AG-3/5/6 worktree 基线 `4879f5a`；G-A2 prompt 的 `<AG_BASELINE>` 未填 | 无统一基线，无法判断“零回归”/无法安全合并 |
| B2 | **AG-2 完全缺失** | 无 `app/context/**`、无 `report/AG-2-报告.md`、无 AG-2 worktree/分支 | Wave A 的 Rules/AGENTS.md/工作区索引无法接入；G-A2 不能宣称全量集成 |
| B3 | **AG-1 第二批未提交且未进报告** | 工作树 M `orchestrator.py`/`verify.py`/`verify_policies.py`/tests + `verify_probes.py`（未跟踪）；`report/AG-1-报告.md` 仍是“第一批 file_write” | 集成基线含未审代码；报告与代码覆盖不一致（Kwey/DayMind/exec 已在代码中） |
| S1 | **exec 口径报告与代码不一致** | 报告 §4 说“exec 未裁决/未注册”；代码 `verify_policies.py` 已把 exec 兜底 `unverified`，报告 §0 未更新 | 完成门禁语义需主控确认后才可与其他 hook 组合 |

> 说明：AG-1 的 commit `cc29a55` 已包含第一批 + AG 规划文档；`git show --stat` 可见。AG-1 第二批仍在工作树未提交。AG-4 模块/报告也已未跟踪落在主工作树；AG-3/5/6 在各自 worktree 未跟踪。它们都通过了本卡就绪测试（见 §2），但**不是同一基线**。

---

## 1. 输入就绪表（现采）

| Lane | 报告 | 模块/设计 | 位置/基线 | 状态 |
|---|---|---|---|---|
| AG-1 VERIFY | ✅ `report/AG-1-报告.md`（第一批） | ✅ `verify.py`/`verify_policies.py`/`verify_probes.py` + tests | 主工作树；HEAD `cc29a55` + 未提交第二批 | **部分**：代码覆盖 > 报告 |
| AG-2 CONTEXT | ❌ 无 | ❌ 无 `app/context/**` | 无 worktree/分支 | **缺失** |
| AG-3 PERMISSION | ✅ `report/AG-3-报告.md` | ✅ `app/safety/permission_policy.py` + tests | worktree `Verbot-worktrees/a3`，分支 `fix/ag3-permission-policy`，基线 `4879f5a` | **未提交、旧基线** |
| AG-4 WORKSPACE | ✅ `report/AG-4-报告.md` | ✅ `app/workspace/**` + tests | 主工作树，未跟踪 | **未提交** |
| AG-5 MCP | ✅ `report/AG-5-报告.md` | ✅ `app/mcp/**` + tests | worktree `Verbot-worktrees/ag5`，分支 `feat/ag5-mcp`，基线 `4879f5a` | **未提交、旧基线** |
| AG-6 EVENTLOG | ✅ `report/AG-6-报告.md` | ✅ `design/AG-6-事件日志与投影.md`（890 行） | worktree `Verbot-worktrees/ag6`，分支 `feat/ag6-eventlog`，基线 `4879f5a` | **设计完成、未提交** |

`git worktree list`（现采）：

```
C:/Users/Lenovo/Desktop/Verbot                cc29a55 [master]
C:/Users/Lenovo/Desktop/Verbot-worktrees/a1   63ba023 [fix/p6a1-tool-result-ledger]
C:/Users/Lenovo/Desktop/Verbot-worktrees/a3   4879f5a [fix/ag3-permission-policy]
C:/Users/Lenovo/Desktop/Verbot-worktrees/ag5  4879f5a [feat/ag5-mcp]
C:/Users/Lenovo/Desktop/Verbot-worktrees/ag6  4879f5a [feat/ag6-eventlog]
```

`git tag | grep ag`：无输出（没有 AG baseline tag）。

---

## 2. 就绪测试（仅验证模块本身；非集成、非真后端）

| Lane | 命令（各自 worktree/主工作树） | 原始结果 |
|---|---|---|
| AG-1 | `py -3.14 -m pytest tests/test_verify.py tests/test_verify_policies.py tests/test_verify_integration.py -q` | `33 passed, 13 warnings in 0.45s` |
| AG-4 | `py -3.14 -m pytest tests/test_ag_workspace_snapshots.py tests/test_ag_workspace_diff.py -q` | `42 passed, 1 skipped, 13 warnings in 1.37s` |
| AG-3 | `py -3.14 -m pytest tests/test_ag_permission_policy.py -q`（a3） | `159 passed, 13 warnings in 0.51s` |
| AG-5 | `py -3.14 -m pytest tests/test_ag_mcp_client.py tests/test_ag_mcp_transports.py -q`（ag5） | `43 passed, 13 warnings in 2.38s` |
| AG-6 | 无测试（纯设计）；设计 890 行、报告 V-1~V-6 | 设计完成；未实测 |

**结论**：模块质量就绪，但“模块绿”不等于“集成绿”。G-A2 仍未做：AG-2、共享文件接线、配置、真实入口、G-A3 E2E。

---

## 3. 为什么现在不能直接改共享文件

1. **基线不一致**：AG-3/5/6 基于 `4879f5a`，主工作树 `cc29a55`；直接复制/合并会把旧基线的行为带进当前 master，无法用同一基线判定回归。
2. **AG-1 第二批未审**：`orchestrator.py`/`verify.py`/`verify_policies.py` 有未提交改动，且新增 `verify_probes.py`；在这些改动上再叠加 AG-3/AG-4 hooks，冲突/语义叠加不可控。
3. **AG-2 缺失**：G-A2 的“上下文 hook”无输入；即使接完 AG-3/4/5，Wave A 仍不完整。
4. **G-A2 本身要求“复核后集成”**：AG-1 报告与代码不一致（exec/Kwey/DayMind），必须先让 AG-1 owner 更新报告/提交，主控复核。
5. **AG-5 无运行时配置/服务器**：MCP 接线需要 settings/生命周期/工具 schema/UI；当前没有任何 MCP server 配置，强行接线只能得到不可测的死路。

---

## 4. 解封计划（按顺序）

### Step 1 · AG-0 基线冻结（主控）

- 确认 AG-1 第二批（`verify_probes.py`、Kwey/DayMind/exec unverified、tests）是最终版本；
- 统一 AG-4 模块/报告、AG-3/5/6 worktree 产物的归属；
- 跑基线测试（AG-1/3/4/5 + 既有相关回归），commit/tag `ag-baseline-2026-11-22`（需用户显式授权 commit）；
- 删除/重建 AG-3/5/6 worktree 到新基线（或 cherry-pick 其未跟踪产物）。

### Step 2 · 补齐 AG-2 或显式降级

- 若保留 Wave A 全量：派发 AG-2（`cards/AG-2-CONTEXT.md`），产 `app/context/**` + 报告；
- 若本轮不做 Context：主控在 `AG-派发说明` 中明确“AG-2 降级到 Wave B”，G-A2 不再宣称 Wave A 全量。

### Step 3 · AG-1 报告与代码对齐

- 更新 `AG-1-报告.md`：把第二批（Kwey/DayMind/exec unverified）写入交付/验收/未实测；
- 明确 exec 口径（代码已是 unverified；报告需写“用户裁决”与影响）；
- 主控复核 `verification_blockers` 收口语义（persist error/notify 不 task_done/PET fail）后再接其他 hook。

### Step 4 · G-A2 正式集成（基线统一后）

按以下顺序，**只由主控改共享文件**：

1. **AG-1**：复核已有 hook；无新增改动则接受。
2. **AG-3**：复制 `permission_policy.py` + 测试；在 `orchestrator` 工具循环按 AG-3 报告 §8 接线（policy deny/ask/allow + 现有 guard 双重校验）；建议 `ag_permission_enabled` 默认 false，G-A3 真机验证后开启。
3. **AG-4**：复制 `app/workspace/**` + 测试；在 `file_write`（及明确的本地写工具）前后 capture/finish；建议 `ag_snapshot_enabled` 默认 false，避免磁盘副作用突增；hook 失败不影响主任务。
4. **AG-5**：先接 `McpTool` → schema/调用桥（`app/mcp` 已提供），配置默认空；无 server 时不改变现有工具集；server 失败隔离；MCP 工具默认 external → 走 AG-3 ask；无真实 server 时不得宣称 E2E。
5. **AG-2**：若已补齐，按 hook 规格在 LLM 调用前注入 ContextBundle；默认失败降级。
6. **AG-6**：设计接受；其存储选型（Java `task_events` canonical）需要 SE-0/AG-ARCH 批准，G-A2 不改 contracts/DB。

### Step 5 · 验证

- pytest 全量、相关 vitest、`vue-tsc`；
- G-A3 真后端/真壳 E2E（主控，不在本卡）；
- G3 P1-P8；假完成=0；回归/未实测清单；
- 用户显式授权后才 commit/push。

---

## 5. 本卡实际改动

- 新增：`doc/电子规划/ag/report/G-A2-集成阻塞报告.md`（本文件）。
- **未改** `orchestrator.py`/`config.py`/`registry.py`/`contracts/**`/`database/**`/前端/PET/SE 链。
- 未 commit/push/stash/checkout/reset/clean；未重启服务；未起真壳；未读/回显密钥。
- 工作树中已存在的 `orchestrator.py`/`verify*` 改动属 AG-1 第二批（不是本卡改的）；`app/workspace/**` 属 AG-4；AG-3/5/6 在各自 worktree。

---

## 6. 需要主控/用户裁决

1. **commit 授权**：AG-0 需要 commit/tag；未授权前 G-A2 无法形成基线。
2. **AG-2 去留**：补齐（派发 AG-2）还是显式降级到 Wave B？
3. **AG-1 exec 口径**：确认“exec 无探针 = unverified、不自动完成”为最终产品语义；如是，更新报告并在 G-A3 验证对真实 shell 任务的影响。
4. **feature flag 默认值**：AG-3 `ag_permission_enabled`、AG-4 `ag_snapshot_enabled`、AG-5 `mcp_enabled` 是否默认 false（建议 false，G-A3 验证后开）。
5. **AG-6 存储选型**：Java `task_events` canonical + Python 只读投影，是否报 SE-0/AG-ARCH 批准。

---

## 7. 一句话

**模块全部就绪，但 G-A2 的“可集成基线”还不存在：AG-0 未冻结、AG-2 缺失、AG-1 第二批未审、AG-3/5/6 在旧基。先按 §4 解封，G-A2 才能安全改共享文件；本卡此刻停手，不把半成品接进主线。**