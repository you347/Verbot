# WB-8 · delegate + manager-as-tools + 结果协议（执行报告）

- Worktree：`C:/Users/Lenovo/Desktop/Verbot-worktrees/wb7`（与 WB-7/10/11/12/13 同树；**全部未提交**）
- 分支：`feat/wb7-agentrun-readmodel`；基线 `823573d`
- 状态：代码/单测/真库/真 E2E 已完成；按用户要求 Stage B 全部完成后再统一提交。
- L1-C3：`POST /api/v1/internal/tasks/{task_id}/delegate`（X-Internal-Key）；D2/D3/D4/D7/D8 按 WB-6 已签口径。

## 1. 实现

### Java

- `InternalTaskDelegateController` + `TaskDelegateService` + `TaskWriteTxService.prepareDelegate`：
  - 父任务/Agent/嵌套/children/预算/工具交集校验；拒绝返回 `accepted=false + reason_code`；
  - 复用 `tasks/task_runs/task_mandates` 事务创建 child task/run/mandate；`agent_run_id=run_id`；
  - 子 mandate 只按交集工具签发；父 Mandate 交集 + 子 Agent 技能 + allowlist（WB-10 加固）；
  - 响应含 agent_config（无密钥；复用 SupervisorTaskPayload 形态）、budget、mandate 引用、isolation/write_scope 回显。
- 不改旧 `POST /tasks/{id}/supervise` 用户端点语义；无 DB/WS 新表/列。

### Python

- `delegate` 工具（flag `ag_subagent_delegate_enabled` 默认 false）：
  - 父任务上下文由 `delegate_context` 注入；子任务/隔离上下文拒绝再派发（depth）；
  - 调 Java internal 端点（X-Internal-Key，不直写 DB）→ `run_delegate_child` 同步执行单子任务；
  - D3：子 state 空历史、上下文/通知/记忆/TTS 副作用隔离；D4：摘要 ≤2KB + artifacts/diff/checkpoint/usage/error/evidence；
  - WB-10：有效工具二次交集、min 模式、headless ask→deny、审批集中父任务；WB-11：isolation/write_scope；WB-13：子预算。
- `_select_enabled_skill_specs`：delegate 不在 Agent 技能表；flag 开启时只给顶层父任务追加，子 run strict 不追加。
- 旧 supervisor/单 Agent 路径零变化；无新依赖。

## 2. 测试

- Python 定向（delegate + 既有回归）：`15 passed`（WB-8 工具/flag/上下文/拒绝/结果）；WB-8 完整定向含 WB-10/11/13 回归见各卡。
- Java 定向（delegate）：`InternalTaskDelegateControllerTest` 4、`TaskDelegateRealDbTest` 5（真库 0 skip）、`TaskDelegateTxRollbackTest` 1，全部通过。
- 全量：Python `1609 passed / 14 skipped`（WB-13 报告时点）；Java `572 run / 0 fail / 0 error / 1 skip`；前端见 WB-12。
- 真后端 E2E（Stage B 服务重启后）：
  - 父任务 `10714171624`，child `10714171625`；parent `done`；
  - `/tasks/{parent}/agent-runs` 返回 2 runs：父 `4eeec01b…`、子 `806182fb…`；
  - `delegate` 工具被真实调用（`tool_call_started` tool=delegate），27 条事件；child summary 157 字；
  - 证据：`.run/g-b2/delegate-evidence.json`。

## 3. 未实测 / 限制

- delegate async / send / wait 后台控制面未做（WB-9 只读 + stop；send 复用现有 input/steer，wait 客户端轮询）。
- worktree 真实 LLM E2E 未跑；WorktreeManager/UniqueWriter 用真实临时 git repo 单测覆盖（WB-11）；delegate 默认 shared。
- 父预算分配不回收、父总 1800s 仅准入检查（WB-13 报告披露）。
- HTTP 层 stop 真库写路径未在主控执行（已完成任务避免写业务表）；既有 stop 71 例回归。
- 未 commit；无密钥/Token 输出。