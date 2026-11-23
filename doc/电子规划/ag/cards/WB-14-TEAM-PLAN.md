# WB-14 · 团队方案提议 / 预览 / 确认（Stage C1）

- 依据：`doc/电子规划/ag/AG-StageC-决策包.md`（C-D1..C-D11 已按推荐全签）、`AG-StageC-派发说明.md` §2。
- 基线：master `5175eb3`（Stage A/B + WB-2b/WB-4 + worktree E2E 收口均已在）。
- 阶段：C1 第一卡；**WB-14 验收通过才派 WB-15**。

## 1. 目标

让顶层任务能形成「负责人 + 2~4 名成员」的团队方案：leader 提议成员（角色/目标/依赖/预算/工具/隔离/critical），用户预览可编辑，确认后**一次事务**落地为 Stage B 子任务/子 run/mandate。

### 非目标（硬边界）

- 不新增表/列/任务状态/事件类型/WS；不改 `delegate/supervise/callback/events/WS` 现有形状。
- 不执行团队 runner（WB-15）；不自动执行、不跳过确认、不静默换人。
- 不做成员间通信、模板/市场、handoff、自动 merge。
- 不做真实重启/DB 迁移（本卡零 schema）。

## 2. 契约与端点（additive，形状在本卡冻结）

- Java 对外（owner-only，登录态）：
  - `POST /api/v1/tasks/{task_id}/team-plan`：请求可带 `instruction`（可选）；返回 `team_plan_v1` 草案 + 成员建议；**确认前零副作用**（不写 tasks/task_runs/mandates、不执行工具）。
  - `POST /api/v1/tasks/{task_id}/team-plan/confirm`：请求携带（可编辑后的）`team_plan_v1`；校验后一次事务创建 2~4 个子任务 + run + mandate，返回成员 `task_id/agent_run_id`；幂等（同一 plan 重放不重复建）。
- Python 内部（X-Internal-Key，additive）：
  - `POST /api/v1/internal/tasks/{task_id}/team-plan`：调用 LLM 生成方案；flag 关闭返回 `team_disabled`；不写库。
- 团队计划 JSON 版本：`team_plan_v1`，成员键至少含
  `key/role/agent_id/description/depends_on/budget/tool_allowlist/permission_mode/isolation/write_scope/critical`。
- 确认成功后把 `team_plan_v1` 快照写入父任务 `work_reports` JSON（C-D11；不改 schema），供刷新/审计。
- 开关：
  - Python `ag_team_enabled: bool = False`（config.py additive）；
  - Java `verbot.team.enabled: false`（application.yml additive）；
  - 前端入口仅 `VITE_TEAM_ENABLED === 'true'` 时显示（TaskDrawer）。
- 端点/字段最终形状必须在报告中单独列出，供 AG-ARCH 复审；与既有协议冲突即停。

## 3. 校验口径（Java confirm 权威，Python 请求侧快速拒绝）

- 成员 2~4；`agent_id` 必须属于当前用户且未删除；同 Agent 并发 ≤1（计划内同 Agent 多任务需显式串行依赖或拒绝）。
- 依赖图必须无环、引用存在；最多 4 子/父、4 并发、1/agent、600s/子、1800s/父（沿用 Stage B 限额，不抬高）。
- 预算：团队预算 = 父剩余（父 `token_budget` − 父 `llm_usage` − 已分配子预算）；Σ成员预算 ≤ 团队预算；非正预算拒绝；未用不回收（已签）。
- 权限：每成员 = 父 mandate ∩ 子 Agent 技能 ∩ 计划 allowlist；模式取 min；计划不得放大父权限；headless ask → deny。
- 隔离：`isolation=shared|worktree` 与 `write_scope` 按 Stage B 校验；worktree 需 git 仓库根（失败拒绝，不降级）。
- 口径变更（2026-11-23 用户拍板，不改本卡历史结论）：C1 团队通道只支持 `shared`；
  worktree 成员在计划确认与团队启动均拒绝 `team_isolation_unsupported`，worktree 执行延期另卡。
- 重复确认/重放：以父任务已有 team plan 快照与成员子任务为幂等依据，不重复建。

## 4. 可写白名单

- Python：`ai-python/app/services/team_plan.py`（新）、`app/routers/internal.py`（additive）、`app/schemas/internal.py`（additive）、`app/core/config.py`（仅新增 flag）、`ai-python/tests/**`。
- Java：`backend-java/**/task/**`（团队计划 controller/service/DTO）、`backend-java/src/main/resources/application.yml`（仅 `verbot.team.enabled`）、对应测试。
- 契约：`contracts/openapi/java-api.yaml`（仅 additive）。
- 前端：`frontend/src/api/task.ts`、`frontend/src/components/workbench/TaskDrawer.vue`、必要 vitest。
- 报告：`doc/电子规划/ag/report/WB-14-报告.md`。
- **不改**：`orchestrator.py`、`delegate_tool.py`、`contracts/events/**`、`contracts/ws/**`、`database/**`、其它页面/包。

## 5. 验收（V-1..V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | flag 关：入口隐藏/端点 `team_disabled`，旧 decompose/supervise 零差异 | 单测 + 前端测试 |
| V-2 | 真 LLM 生成 3 成员方案（角色/依赖/预算/工具）且确认前 DB 零新增 | 真后端 E2E（主控执行）+ DB 前后计数 |
| V-3 | 确认后一次事务建 3 子任务/run/mandate，`agent_run_id=run_id`；依赖关系正确；重放不重复 | 真库断言 + API |
| V-4 | 非法计划拒绝矩阵：成员数/他人 Agent/环/超限/超预算/越权工具/worktree 非 git | Java/Python 单测 |
| V-5 | 预览可编辑并回传确认；`VITE_TEAM_ENABLED` 隐藏逻辑 | vitest/type-check |
| V-6 | 零 schema/WS/事件类型/既有协议形状 diff | `git diff` + OpenAPI additive 清单 |

## 6. 测试与停手

- 定向：Python team_plan 测试 + 受影响套件；Java 团队计划定向；前端定向 vitest + type-check。**不跑全量**（主控最后串行）。
- 真 E2E（真 LLM、确认前后 DB 计数、3 子任务）由主控在 flag 开启后执行；Lane 不重启服务、不读 `.env`。
- 停手：需要新表/列/事件/WS/状态、改既有协议或 `orchestrator.py`、需要重启/密钥/DB 迁移、计划无法在现有 Stage B 事务路径落地 → 停并贴证据。
- 报告需含：端点/字段冻结清单、原始测试输出、`git status --short`、未实测项。