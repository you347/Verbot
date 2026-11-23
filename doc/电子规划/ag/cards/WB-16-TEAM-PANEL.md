# WB-16 · 团队只读面板（Stage C2）

- 依据：`AG-StageC-决策包.md` C-D10（UI 范围）、`AG-StageC-派发说明.md` §2。
- 前置：WB-15 已验收（团队执行/汇总；真 E2E `10748654838`）。
- 基线：master `a508f10`。
- 性质：**只读展示**；不做 stop/send/改派（WB-17）。

## 1. 目标

按父任务展示团队成员与运行态，让用户看到「谁在做什么、跑到哪、预算多少、结果/失败原因」：

- 成员角色、`agent_run_id` 短码、`run_state`、`attempt`、预算/已用（可得时）、摘要、失败原因；
- 依赖顺序与 blocked/partial/critical 结果语义；
- 数据来自现有 AgentRun 读模型 + 子任务 + 计划快照；读模型/接口不可用或非团队任务 → **回退旧 MultiAgentPanel**，不阻塞聊天；
- 不新增 WS、不显示 raw CoT、不做写操作。

## 2. 数据与端点（additive，形状在报告冻结）

- 优先复用：
  - `GET /api/v1/tasks/{task_id}/agent-runs`（WB-7）：父子 run、agent_name、状态、attempt、摘要；
  - 子任务状态/预算来自既有任务读模型（如 `GET /tasks/{id}` / 列表）。
- 若角色/预算/依赖/关键性不在现有读模型：
  - 新增 **只读** `GET /api/v1/tasks/{task_id}/team-plan`（owner-only）：读父任务 `work_reports(status='team_plan')` 快照，返回 `team_plan_v1`（无快照 → 404/空，不伪造）；
  - 不修改 `agent-runs` 现有字段语义；如扩展仅 additive。
- 前端入口：`VITE_TEAM_ENABLED === 'true'` 且存在团队快照时展示；否则保留旧面板。
- 禁止：新 WS、写端点、DB/schema/事件类型、raw CoT/正文。

## 3. 可写白名单

- Java：`backend-java/**/agentrun/**`、`backend-java/**/task/**`（只读 additive controller/service/DTO）、对应测试。
- 契约：`contracts/openapi/java-api.yaml`（仅 additive）。
- 前端：`frontend/src/api/agentRun.ts`、`frontend/src/api/task.ts`（如需）、`frontend/src/components/MultiAgentPanel.vue` 或新增 `TeamPanel.vue`、必要 vitest。
- 报告：`doc/电子规划/ag/report/WB-16-报告.md`。
- **不改**：`database/**`、`contracts/events/**`、`contracts/ws/**`、执行器/权限/通知、其它页面。

## 4. 验收（V-1..V-5）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 真团队任务（WB-14/15 产物）显示 3 成员：角色/短码/状态/attempt/预算/摘要；依赖与 blocked/partial/critical 可见 | 真 DOM（主控）；无任务时旧面板回退 |
| V-2 | 父子归属正确（`parent_task_id`/`agent_run_id`），不伪造 run/状态/预算 | API 响应 + DOM |
| V-3 | 接口 404/不可用/非团队任务 → 回退旧 MultiAgentPanel，不阻塞聊天 | vitest + 真 DOM（可得时） |
| V-4 | 只读：无 stop/send/改派按钮；无新 WS；轮询/刷新复用现有机制 | 源码 + type-check |
| V-5 | 零 schema/WS/事件/既有端点语义 diff | `git diff` + OpenAPI additive 清单 |

## 5. 测试与停手

- 定向：前端 vitest + `npm run type-check`/`type-check:tests`；Java 只读端点定向（如有）。
- 真 E2E：主控在团队 flag 开启后用已有团队任务/新建 3 成员任务验证 DOM；截图受 in-app browser 限制时以 DOM 证据为准。
- 停手：需要写操作、新 WS/DB、raw CoT、视觉大重构、改既有 agent-runs 语义、与其它 Lane 冲突 → 停并贴证据。
- 报告：端点/字段冻结、组件行为、原始测试输出、`git status --short`、未实测项。