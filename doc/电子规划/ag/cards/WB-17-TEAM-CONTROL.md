# WB-17 · 团队控制：成员 stop / send / 显式改派（Stage C2）

- 依据：`AG-StageC-决策包.md` C-D6/C-D7/C-D9、`AG-StageC-派发说明.md` §2。
- 前置：WB-15（团队执行）、WB-16（只读面板）已验收。
- 基线：master `5102d16`（如基线已推进，以开工时 master 为准）。
- 性质：**写操作**，但仅复用既有控制通道；不做自动重试/自动改派/新队列。

## 1. 目标

在团队面板中提供最小可控能力：

1. **成员 stop**：复用 `POST /api/v1/agent-runs/{run_id}/stop`；停 1 名成员不影响兄弟/父。
2. **成员 send**：复用既有任务 input/steer 通道（`POST /api/v1/tasks/{task_id}/input`）；消息到达指定成员，不广播。
3. **显式改派**：仅用户主动操作；在同一父任务下创建新子任务/run/mandate（引用被替换 run），旧 run/任务**保留**；改派预算重新校验；不自动重试、不静默替换。
4. 全部 owner-only；失败明确 reason_code；不新增任务状态/WS/DB/新事件类型。

## 2. 端点与复用（additive，形状在报告冻结）

- 成员 stop：直接复用既有 agent-run stop（不新增语义）；UI 需传 `agent_run_id`。
- 成员 send：复用既有 task input/steer；team 只负责定位成员 `task_id`，不新增消息协议。
- 改派（新端点，additive）：`POST /api/v1/tasks/{parent_task_id}/team-reassign`
  - 请求：`{replaced_task_id, replaced_run_id, agent_id?, description?, budget?, critical?, reason?}`
  - 校验：父归属/团队快照存在/被替换成员属于该父/未处于禁止改派终态；新 agent 属当前用户；预算 ≤ 父剩余；工具/模式沿用原成员并取交集；不得扩大权限。
  - 行为：同一事务创建新子任务 + run + mandate（`origin=agent_message` 或沿用既有来源枚举；不新增枚举），**不取消/删除旧 run**；返回 `{new_task_id, new_agent_run_id, replaced_run_id}`；不自动启动执行（启动由用户/团队 re-run 走既有通道，或明确说明）。
  - 幂等：同一 `(parent, replaced_run_id, plan fingerprint?)` 重放不重复建；不同请求明确拒绝。
- 前端：`TeamPanel` 增加成员 stop/send/改派控件；只对 active 成员显示 stop/send；改派为显式弹窗；操作后刷新；无新 WS。

## 3. 可写白名单

- Java：`backend-java/**/agentrun/**`、`backend-java/**/task/**`（控制/改派 additive）、对应测试。
- 契约：`contracts/openapi/java-api.yaml`（仅 additive）。
- 前端：`frontend/src/api/agentRun.ts`、`frontend/src/api/task.ts`、`frontend/src/components/TeamPanel.vue`/`MultiAgentPanel.vue`、必要 vitest。
- 报告：`doc/电子规划/ag/report/WB-17-报告.md`。
- **不改**：Python stop/steer 语义、`orchestrator.py`、`database/**`、`contracts/events/**`、`contracts/ws/**`、其它页面。

## 4. 验收（V-1..V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 真 E2E：停 1 成员不影响兄弟/父；父 stop 级联不变 | 真跑 + 单测 |
| V-2 | send/steer 只到达指定成员，兄弟无消息 | 真跑 + DB/事件 |
| V-3 | 显式改派：同一父下新子任务/run/mandate，旧 run 保留；预算超限/越权/非本人 Agent 明确拒绝 | 真库 + 单测 |
| V-4 | UI 仅 active 成员显示 stop/send；改派显式确认；操作后刷新；无自动操作 | vitest/type-check + 真 DOM（可得时） |
| V-5 | owner-only；不存在/越权 404；重放幂等 | 单测 |
| V-6 | 零 schema/WS/事件类型/新状态；旧 stop/steer 语义不变 | `git diff` + 回归 |

## 5. 测试与停手

- 定向：Java 控制/改派定向；前端 vitest + type-check；不跑全量（主控最后串行）。
- 真 E2E：主控在团队 flag 下用真实团队任务验证 stop/send/改派；截图受限时以 DOM/API 为证。
- 停手：需要新任务状态/队列/异步运行时、改 Python stop/steer、自动重试/自动改派、新表/列/事件/WS、与其它 Lane 冲突 → 停并贴证据。
- 报告：端点/请求字段冻结、改派幂等口径、原始测试输出、`git status --short`、未实测项。