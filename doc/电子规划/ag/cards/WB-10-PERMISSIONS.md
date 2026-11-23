# WB-10 · 子 Agent 权限收紧与审计（Stage B）

- 类型：Java + Python 实现；**只收紧，不放宽**。
- 依赖：WB-7 读模型、WB-8 delegate（L1-C3）已完成；WB-6 D7 已签。
- 目标：把 delegate 子 run 的有效权限收敛为「父 mandate ∩ 子 Agent 技能 ∩ 派发 allowlist」，审批集中在 leader，headless `ask`→deny，审计 `permission_*` 事件；旧 supervisor/单 agent 路径不变。

## 1. 目标 / 非目标

### 目标

1. **有效工具交集**：
   - 父任务 mandate 工具集 ∩ 子 Agent 绑定技能 ∩ delegate `tool_allowlist`；
   - 子 run state 中的有效工具只能更小；任何超出 → `permission_widening` 拒绝，不创建子 run。
2. **权限模式取 min**：
   - `read_only < workspace_write < auto < danger_full_access`（复用 AG-3 枚举序）；
   - `auto` 对子 run 视为 `workspace_write`（子 run 不自动放行高风险）；父模式更严时子不得放宽。
3. **审批集中**：
   - 子 run 的 `ask` 在 leader 会话/父任务上下文请求，不在子会话弹出；
   - headless（无审批人）`ask`→`deny`，返回原因 `no_approver`；
   - 子 run 不得自我批准/绕过父拒绝。
4. **审计**：
   - `permission_requested`/`permission_decided` 事件带子 task_id/agent_id/run_id/request_id/decision/reason（引用，不存命令原文）；
   - 被拒绝的 delegate/越权有明确 reason_code。
5. **旧路径**：flag false/旧 supervisor 行为零变化；不改现有 AG-3 policy 语义，只加子 run 约束层。

### 非目标

- 不做 worktree/unique-writer（WB-11）、控制面 send/stop（WB-9）、UI（WB-12）、预算评测（WB-13）。
- 不新增 DB 表/列、WS/事件类型、契约 breaking change；不新增依赖。
- 不把子 run 变成独立审批中心；不自动批准。

## 2. 实现要点

- Java delegate 创建子任务前：
  - 读取父 mandate scope/tool codes、子 agent 绑定技能、请求 allowlist；
  - 交集为空 → 拒绝；请求集合超出父/子技能 → `permission_widening`；
  - 子 mandate 只按交集签发（不得再用子 agent 全量技能）；复用现有 `TaskMandateService` 的显式工具集签发/ensure 路径。
- Python delegate/worker：
  - 子 state 注入 `tool_allowlist`/有效工具集合；工具循环执行前再取交集（双保险）；
  - 子 run 的 `ask` 交给父任务许可请求通道；`no_approver` 直接 deny；
  - 事件 payload 只放枚举/引用。
- 模式：请求 `permission_mode` 可选；最终模式 = min(父, 子 agent, 请求)；不提供放宽入口。
- 默认 flag：`ag_subagent_delegate_enabled` 仍控制是否启用；WB-10 不改变默认 false。

## 3. 可写白名单

- Java：`backend-java/**/task/**`（TaskDelegateService/TaskMandateService/controller DTO）、对应测试。
- Python：`ai-python/app/safety/permission_policy.py`、`ai-python/app/core/orchestrator.py`（子 run 工具/审批点，WB-8 后唯一写者）、`app/tools/delegate_tool.py`、`app/schemas/**`（additive）、`app/services/java_callback.py`（如事件/许可转发）、tests/**。
- `doc/电子规划/ag/report/WB-10-报告.md`。
- **不改** database/WS/events/frontend/现有 supervisor 端点；不新增依赖。

## 4. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 父 mandate ∩ 子技能 ∩ allowlist 正确；空交集拒绝 | 单测 + 真库 |
| V-2 | 请求超出父/子 → `permission_widening`，不创建子 run | 负例 |
| V-3 | 模式取 min；auto 子 run 视为 workspace_write；子不得放宽 | 矩阵单测 |
| V-4 | 子 run `ask` 集中 leader；headless → deny(`no_approver`) | 单测 |
| V-5 | 拒绝/允许产生 `permission_*` 审计事件；无命令原文 | 测试/DB |
| V-6 | flag false/旧 supervisor 零差异；无 DB/WS/前端 diff | 回归 + git diff |

## 5. 停手

- 需要新增 DB/WS/契约 breaking change、子 agent 独立审批中心、自动批准 → 停。
- 父 mandate scope 无法解析/无法交集 → 停并贴样例。
- 需要 worktree/UI/预算 → 停（后续卡）。
- 与 WB-8/其他 Lane 的 orchestrator/Java task 文件冲突 → 停。

## 6. 交付

- 代码 + 测试 + `doc/电子规划/ag/report/WB-10-报告.md`：交集矩阵、拒绝/审批证据、原始测试、git status、白名单 diff、未实测项。**不 commit；Stage B 全部完成统一提交。**