# AG Stage B 派发说明 · AgentRun → delegate → 隔离/UI

> 定位：跨卡编排文档，**非 L1 契约、非 L2 真源**。契约真源仍是 `contracts/**` + ADR + `database/schema.sql`。
> 依据：`ag/design/AgentRun-与子智能体.md`、`ag/report/WB-6-决策包.md`（D1-D10 已签 2026-11-23）、`G-B2-报告.md`。
> 前置已完成：WB-3c/3d/5/6/7A 已合入 master；G-B2 真后端 E2E 通过；worker state 已带 run_id（`88ffd62`）。

## 0. 签字与目标

WB-6 D1-D10 已按建议全签。Stage B 按 WB-6 §4 拆 7 卡，**先做 WB-7 读模型/事件归属**；delegate/worktree/UI 依次推进。

| 卡 | 内容 | 关键约束 | 依赖 |
|---|---|---|---|
| **WB-7** | AgentRun 读模型 + 事件归属（只读） | 不建表/不改 DB/不加 WS；agent_run_id=run_id；父归属读侧派生 | WB-6 签字、G-B2、WB-3c/3d |
| **WB-8** | delegate + manager-as-tools + 结果协议 | Java internal delegate 端点（L1-C3 批准）；Python `delegate` 工具；不自动改父上下文 | WB-7 |
| **WB-9** | 控制面 list/read/wait/send/stop | 只读先做；send/stop 复用现有 input/steer/stop；不新增 WS | WB-7（只读）、WB-8（send/stop） |
| **WB-10** | 权限收紧 + 审计 | 父 mandate ∩ 子工具 ∩ allowlist；只收紧；headless ask→deny | WB-7/8 |
| **WB-11** | worktree / unique-writer / 合并评审清理 | 只写类子 run；冲突拒绝；不自动合并 | WB-8/10 |
| **WB-12** | 子 Agent UI 投影 | 复用 WB-5；列表/状态/子 trace；无 raw CoT | WB-5/7 |
| **WB-13** | 子预算/配额与评测回归 | 子预算 ≤父剩余；假完成/取消/超时用例 | WB-8..11 |

> WB-8 任务书已起草：`cards/WB-8-DELEGATE.md`。L1-C3 internal delegate 端点按 D2 已签口径（`POST /api/v1/internal/tasks/{task_id}/delegate`，X-Internal-Key）；AG-ARCH 如要求改 shape，停手。

## 1. 本轮只派 WB-7

- **原因**：WB-7 是只读投影，不引入 delegate/权限/工作区风险；它给 WB-8/9/12 提供稳定的 `agent_run_id/parent_*` 读模型。
- **工作区**：`wb7`（`feat/wb7-agentrun-readmodel`），基线为签字文档提交后的 master。
- **唯一写者**：Java `agentrun/**`（新读模型）、`event/**` 读侧、`task/**` 读 DTO；`contracts/openapi/java-api.yaml` 仅 additive；测试与报告。
- **禁止**：database/WS/Python/frontend/orchestrator/registry；不启动 delegate/worktree。

## 2. WB-7 卡要点

- 新增只读 `AgentRun` 读模型：由 `tasks + task_runs + agent_configs` 派生，不建表。
  - `agent_run_id = task_runs.run_id`
  - `task_id / parent_task_id / parent_agent_id / agent_id / agent_name`
  - `status / run_state / attempt_no / started_at / ended_at / ended_reason / workspace_path / summary`
- 新增只读端点（OpenAPI additive，owner-only）：
  - `GET /api/v1/tasks/{task_id}/agent-runs`：返回该任务自身 run + 直接子任务 runs（父子对账）。
- 事件读侧 additive：`EventItem` 增加 `agent_run_id`（=run_id）、`parent_task_id`、`parent_agent_id`；由读查询 join `tasks` 派生，**不改写事件 payload**。
- 不新增 WS/事件类型；不改变现有 `/tasks`、`/tasks/{id}` 语义。
- 测试：父/子/legacy（run_id NULL）/越权/空子任务/事件归属；真实 DB 用 E2E task `10714171343`（children `10714171344/45`）对账。
- 停手：需要新表/列、WS、Python/frontend、delegate；父归属必须在写入侧落 payload 才能实现（本卡先读侧）。

## 3. 后续卡的前置与串行

- **WB-8**：需要 L1-C3 internal delegate 端点批准；不得与任何改 `orchestrator.py` 的 Lane 并行；结果协议按 D4；JWT/内部 key 不输出。
- **WB-10**：只收紧；不改现有 AG-3 决策语义；父子 Mandate 交集。
- **WB-11**：worktree 在 Git 工作区外；不自动合并；冲突默认拒绝。
- **WB-12**：只读 UI；复用 WB-5 事件投影；不新增 WS。
- **WB-13**：预算/配额/评测，最后做。

## 4. 门禁

- 每卡：原始 pytest/Maven/vitest 输出、文件清单、`git status --short`、白名单 diff、未实测项。
- WB-7：读模型父子/run/agent 对账 100%；事件归属字段正确；零 DB/WS/Python/frontend diff；真实 DB/E2E 任务证据。
- 不 commit/push 由主控统一；不重启服务由主控按需。