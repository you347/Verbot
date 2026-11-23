# WB-12 · 子 Agent UI 投影（AgentRun 读模型接入）

- 类型：前端 additive；复用 WB-5 事件 Trace 与现有 MultiAgentPanel。
- 依赖：WB-7 `GET /tasks/{id}/agent-runs`；WB-5 事件投影；D9 已签。
- 目标：MultiAgentPanel 从任务轮询升级为「AgentRun 读模型 + 事件下钻」；显示 agent_run_id/run_state/attempt/agent_name/父子，不新增 WS，不显示 raw CoT。

## 1. 目标

1. 新增 `frontend/src/api/agentRun.ts`（或 task.ts additive）：按 WB-7 OpenAPI 调 `GET /api/v1/tasks/{task_id}/agent-runs`，类型含 agent_run_id/task_id/parent_task_id/parent_agent_id/agent_id/agent_name/status/run_state/attempt_no/started_at/ended_at/ended_reason/workspace_path/summary。
2. MultiAgentPanel：
   - 父任务分组仍按 `parent_task_id`；每行补 `agent_run_id`（短码）、run_state、attempt、agent_name；
   - 点击 worker「查看 Trace」继续用 WB-5 事件投影；AgentRun 读模型仅作身份/状态；
   - 读模型不可用/404 时回退现有任务轮询/状态，显示降级提示；不阻塞聊天。
3. 续拉：任务状态/WS 重连只触发 refresh；不新增 WS。
4. 真实性：所有字段来自 API/事件，缺失显示「—」，不造 run_id/状态；不默认 raw CoT。
5. 零后端/契约/DB/WS 改动。

## 2. 可写白名单

- `frontend/src/api/agentRun.ts` 或 `frontend/src/api/task.ts`（新函数/类型）
- `frontend/src/components/MultiAgentPanel.vue`（及必要时 WB-5 组件）
- `frontend/tests/wb12-*.spec.ts`
- `doc/电子规划/ag/report/WB-12-报告.md`
- 不改 backend/contracts/Python/DB/WS/Composer/ConversationPanel/session.ts；不新增依赖。

## 3. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 真实 AgentRun 表显示 run_id/run_state/attempt/agent_name；父子正确 | 真后端 + 截图/DOM |
| V-2 | 读模型失败/404 回退旧轮询并提示，不阻塞聊天 | 故障注入/单测 |
| V-3 | 事件 Trace 下钻不回归；不造数据/raw CoT | 源码门禁/测试 |
| V-4 | type-check + vitest 通过；零后端/契约/WS diff | 原始输出/git diff |

## 4. 停手

需要新 WS/后端字段/契约、raw CoT、视觉大重构、写操作（send/stop）→ 停。
无法用真实 AgentRun 数据验证、只能 mock → 报告未实测。

## 5. 交付

代码+测试+报告；**不 commit；Stage B 全部完成统一提交。**