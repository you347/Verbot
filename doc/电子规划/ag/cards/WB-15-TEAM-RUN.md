# WB-15 · 团队执行与汇总（Stage C1）

- 依据：`AG-StageC-决策包.md`（C-D3/5/8/9）、`AG-StageC-派发说明.md` §2。
- 前置：WB-14 已签收（确认已创建成员子任务/run/mandate；真 E2E `10726837554`）。
- 基线：master `99a9f20`。

## 1. 执行模型（2026-11-23 用户拍板）

**只调度并触发 WB-14 已创建的成员 run，不再新建子 run。**
`run_delegate_child` 的预算/权限/隔离校验可按需抽为纯函数复用，但不得重复建任务/run/mandate。

收尾口径（2026-11-23 用户拍板）：`permission_mode` 必须贯通到团队成员执行
（策略层 min 父/成员 + 审批归父）；C1 团队通道**只支持 shared**（worktree 明确拒绝，延期另卡）。

## 2. 目标

- 顶层任务在已确认 `team_plan_v1` 后启动团队执行：`TaskScheduler` 按依赖/并发/超时调度成员；每个就绪成员触发其**既有** run；父保留汇总权。
- 成员失败 → 父 partial（结果语义，不新增 `tasks.status`），下游依赖 blocked；`critical=true` 成员失败 → 父 error。
- 成员权限：计划 `permission_mode` 经团队通道下发到成员 execute（`min(父全局, 成员模式)`，只收紧），
  审批面板/回执归父任务；`isolation` 仅 `shared`（worktree 在计划确认/团队启动均拒绝 `team_isolation_unsupported`）。
- 父 stop 级联取消全部子 run；成员独立 stop 沿用 WB-9。
- 开关：`ag_team_enabled` / `verbot.team.enabled` 默认 false；关闭时端点 `team_disabled`，旧路径零差异。

## 3. 触发与端点（additive）

- Java：`POST /api/v1/tasks/{task_id}/team-run`（owner-only）：
  - 前置：父任务有 `work_reports(status='team_plan')` 快照、成员子任务/run 存在且与计划一致、flag 开启；
  - 幂等：已 running/ended 返回当前状态，不重复启动；非法/未确认 → 明确 reason_code；
  - 启动 Python 团队 runner（内部 X-Internal-Key additive），返回 `{team_run_state, members[]}`。
- Python 内部：`POST /api/v1/internal/tasks/{task_id}/team-run`：接收父任务 + 计划 + 成员 `{task_id,run_id,depends_on,...}`，不创建新实体。
- 执行既有 run 的 additive 通道（如现有内部端点不足）：Java 增内部端点 `POST /api/v1/internal/tasks/{task_id}/runs/{run_id}/execute`，用**既有 run** 调 Python `/api/v1/tasks/execute`；不得另建 run。端点形状与调用链在报告中冻结。可选请求体 `{permission_mode, approval_task_id}`（成员权限/审批归父，additive）。
- 父状态：沿用 `executing → done/error`；partial 只体现在结果摘要/成员状态，不新增状态机。

## 4. 调度与汇总

- 复用 `TaskScheduler`：依赖拓扑、并发 ≤4、同 Agent 并发 ≤1、单成员 600s、父 1800s、每成员预算已由 WB-14 分配。
- 成员是既有子任务：按 DAG 触发、等待其终态（done/error/cancelled/timeout），读子任务结果/AgentRun。
- 父汇总：复用现有父任务报告/状态回调路径，写父 `result_summary`；列成员状态、失败原因、产物引用；不得伪造 done。
- 取消：父 stop → 现有级联取消子 run；团队 runner 观察终态退出，不重复取消。
- 事件/WS/DB：零新增；复用现有 task/tool/permission/completion 事件。

## 5. 可写白名单

- Python：`app/core/orchestrator.py`（仅团队 runner 接线，单写者）、`app/services/team_run.py`（新）、`app/routers/internal.py`/`app/schemas/**`（additive）、`tests/**`。
- Java：`backend-java/**/task/**`（团队 run 触发/既有 run 执行/状态 additive）、对应测试。
- 契约：`contracts/openapi/java-api.yaml`（仅 additive）。
- 报告：`doc/电子规划/ag/report/WB-15-报告.md`。
- **不改**：`database/**`、`contracts/events/**`、`contracts/ws/**`、前端、`delegate_tool.py`、旧 supervisor 语义。

## 6. 验收（V-1..V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | flag 关/未确认/无成员 → 明确拒绝，旧路径零差异 | 单测 |
| V-2 | 真 E2E 3 成员+1 依赖：依赖顺序、并发≤4、同 Agent 串行、预算/工具/权限模式生效（隔离仅 shared，worktree 拒绝） | 主控真跑 + DB/事件 |
| V-3 | 父最终 done；成员失败（非 critical）→ partial + 下游 blocked；critical → error；不伪造 done | 单测 + 真跑（可制造失败成员） |
| V-4 | 父 stop 级联取消所有子 run；重复 team-run 幂等 | 单测/真跑 |
| V-5 | 旧 supervisor/单 delegate/手动任务零回归 | 全量回归 |
| V-6 | 零 schema/WS/事件类型/新状态 diff | `git diff` + OpenAPI 清单 |

## 7. 测试与停手

- 定向：Python team_run/受影响套件；Java 团队 run 定向；不跑全量（主控最后串行）。真 E2E 由主控重启并执行。
- 停手：需要新表/列/事件/WS/新状态、持久队列、复制调度器、改旧 supervisor 语义、`orchestrator.py` 冲突、无法用既有 run 收口取消/预算 → 停并贴证据。
- 报告：端点/调用链冻结清单、原始测试输出、`git status --short`、未实测项、与 WB-14 子任务/run 的对应关系。