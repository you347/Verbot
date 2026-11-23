# WB-9 · 子 Agent 控制面（只读 + stop，send 复用）

- 类型：Java 只读/控制 additive；不新增 WS/DB。
- 依赖：WB-7 AgentRun 读模型；WB-8 delegate；WB-6 D9 已签。
- 目标：给主控/UI 提供按 `agent_run_id` 的 read/stop；wait 为客户端轮询，send 复用现有 task input/steer；不新增异步后台控制面。

## 1. 目标

1. `GET /api/v1/agent-runs/{agent_run_id}`（owner-only）：
   - run_id 反查 task_runs→tasks；返回 AgentRunItem（复用 WB-7 DTO：agent_run_id/task_id/parent_task_id/parent_agent_id/agent_id/agent_name/status/run_state/attempt/times/workspace/summary）；
   - 不存在/越权/软删 404；run_id 格式非法 400；只读。
2. `POST /api/v1/agent-runs/{agent_run_id}/stop`（owner-only）：
   - 反查 task；调用现有 `TaskService.stop(task_id)` / 现有 stop 语义；返回 `{agent_run_id, task_id, status}`；
   - 已终态/不存在/越权按现有 stop 语义（幂等或 404），不新增状态；取消级联沿用现有 stop_task。
3. `send`：不新增字段/端点；文档说明复用 `POST /api/v1/tasks/{task_id}/input` 或 `/steer`（按现有语义）。
4. `wait`：不新增服务端阻塞；客户端按 run detail/状态轮询。
5. OpenAPI additive；无 DB/WS/Python/前端；不改现有 task/supervisor 语义。

## 2. 可写白名单

- `backend-java/src/main/java/com/verbot/agentrun/**`（controller/service/DTO additive）
- `backend-java/src/main/java/com/verbot/task/**`（仅调用现有 stop/findOwnedTask；不改语义）
- `backend-java/src/test/java/**`、`contracts/openapi/java-api.yaml`（additive）
- `doc/电子规划/ag/report/WB-9-报告.md`
- 不改 database/WS/events/Python/frontend；不新增依赖。

## 3. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | run_id owner-only detail 正确；越权/缺失 404；非法 400 | 单测 + 真库 |
| V-2 | stop 复用现有 stop；运行中可停、终态幂等/一致；不产生新状态 | 真库/服务测试 |
| V-3 | send/wait 文档说明复用现有 input/steer/轮询，无新端点 | 文档 |
| V-4 | 无 DB/WS/Python/frontend 改动；OpenAPI additive | git diff |
| V-5 | 既有 stop/input 语义不回归 | 回归测试 |

## 4. 停手

- 需要新 WS/DB/状态/异步队列；需要改 Python stop；需要 UI；与 WB-7/8/10/11 冲突 → 停。
- 无法从 run_id 安全反查 owner → 停。

## 5. 交付

代码+测试+WB-9 报告，含原始 Maven、真库、git status/白名单 diff。**不 commit；Stage B 全部完成统一提交。**