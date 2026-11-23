# WB-7 · AgentRun 读模型 + 事件归属（Stage B 第一卡）

- 类型：Java 只读实现；**不建表、不改 DB/WS/Python/前端**。
- 依赖：WB-6 D1-D10 已签（2026-11-23）；G-B2 已合入；WB-3c/3d 事件读端点已可用；worker state run_id 已修（`88ffd62`）。
- 目标：把 `tasks.parent_task_id + task_runs.run_id + agent_configs` 投影成稳定的 AgentRun 读模型，并让事件读侧带父子归属；为 WB-8 delegate / WB-9 控制面 / WB-12 UI 提供唯一读口径。

## 1. 目标 / 非目标

### 目标

1. 新增 Java 只读 `AgentRunView`（派生，不建表）：
   - `agent_run_id` = `task_runs.run_id`（D1）；
   - `task_id`、`parent_task_id`、`parent_agent_id`、`agent_id`、`agent_name`；
   - `status`（tasks.status）、`run_state`（pending/running/ended）、`attempt_no`；
   - `started_at`、`ended_at`、`ended_reason`、`workspace_path`、`summary`。
2. 新增只读端点（OpenAPI additive，owner-only）：
   - `GET /api/v1/tasks/{task_id}/agent-runs`：返回该任务自身的 run + 直接子任务 runs（按 task_id/run 开始时间稳定排序）。
   - 空子任务返回自身 run；任务不存在/越权/软删统一 404（不枚举）。
3. 事件读侧 additive（**不改写事件 payload**）：
   - `EventItem` 增加 `agent_run_id`（=`run_id`）、`parent_task_id`、`parent_agent_id`；
   - 由查询 join `tasks`（self + parent）派生；legacy/无 run 保持 null；
   - 不新增事件类型/WS/列。
4. 父子对账：同一父任务的 child tasks 与 task_runs 一一映射；`parent_agent_id` 取父任务 agent；无父/无 run 的 legacy 行不伪造。
5. 不改变现有 `/tasks`、`/tasks/{id}`、事件端点已有字段/语义。

### 非目标

- 不做 delegate/spawn、权限交集、worktree、控制面 send/stop、UI。
- 不新增 DB 表/列、不写事件 payload、不新增 WS。
- 不改 Python `orchestrator`/`agent_tasks`/`TaskScheduler`。

## 2. 数据来源与边界

- `tasks`：`id/parent_task_id/agent_id/session_id/workspace_path/status/result_summary/created_at/updated_at`。
- `task_runs`：`run_id/task_id/attempt_no/state/started_at/ended_at/ended_reason/heartbeat_at`（D1：运行态唯一真源）。
- `agent_configs`：`id/name`（只读；不返回 system_prompt/api_key）。
- 事件读：`task_events` 已有 `run_id/task_id`；parent 派生用 `tasks.parent_task_id`/父任务 `agent_id`。
- 事件 payload 不动；WB-6 D5 的“payload 可选键”在本卡用**读侧派生**落地，避免回溯改写写侧/registry。

## 3. API 语义（additive）

```http
GET /api/v1/tasks/{task_id}/agent-runs
Authorization: Bearer <JWT>
→ 200 {
  "runs": [
    {
      "agent_run_id": "0410bb4b-...",
      "task_id": 10714171340,
      "parent_task_id": null,
      "parent_agent_id": null,
      "agent_id": 1,
      "agent_name": "百炼助手",
      "status": "done",
      "run_state": "ended",
      "attempt_no": 1,
      "started_at": "...",
      "ended_at": "...",
      "ended_reason": "completed",
      "workspace_path": "...",
      "summary": "..."
    },
    { "agent_run_id": "...", "task_id": 10714171341, "parent_task_id": 10714171340, "parent_agent_id": 1, ... }
  ]
}
```

- 排序：父/自身在前，子任务按 task_id 升序；run 空（legacy）不返回 run 对象但可附 task？**统一只返回有 run_id 的行**，legacy 在报告注明；如需“任务无 run”的占位，另卡。
- 越权/不存在/软删 → 404；空 children → 只返回自身 run。
- 事件读响应字段 additive：`agent_run_id`、`parent_task_id`、`parent_agent_id`；不删除/重命名既有字段。
- OpenAPI 仅新增 path/schema/字段；不改既有 schema required。

## 4. 可写白名单

- `backend-java/src/main/java/com/verbot/agentrun/**`（新读模型/查询服务/DTO/Controller）
- `backend-java/src/main/java/com/verbot/event/**`（仅 EventItem / EventQueryService / 相关查询 join）
- `backend-java/src/main/java/com/verbot/task/**`（仅读取/复用 DTO、Mapper；不改写语义）
- `backend-java/src/test/java/**`（新增/必要回归）
- `contracts/openapi/java-api.yaml`（**仅 additive**）
- `doc/电子规划/ag/report/WB-7-报告.md`
- **不改** `database/**`、`contracts/ws/**`、`contracts/events/**`、`ai-python/**`、`frontend/**`、orchestrator/registry/config；不新增依赖。

## 5. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 父任务 endpoint 返回自身 run + 直接子任务 runs，`agent_run_id=run_id` | 真 DB/E2E task `10714171343` + children `10714171344/45` |
| V-2 | `parent_task_id`/`parent_agent_id`/`agent_name` 正确；无父为 null | 单测 + 真实数据 |
| V-3 | 事件读侧 child 事件带 `parent_task_id/parent_agent_id/agent_run_id`；父事件 parent 为 null；legacy null 不伪造 | 单测 + API |
| V-4 | 越权/不存在/软删 404；空 children 只返回自身 run；排序稳定 | 单测 |
| V-5 | 零 DB/WS/Python/frontend diff；OpenAPI 纯 additive | `git status` + diff |
| V-6 | 既有 `/tasks`、`/tasks/{id}`、事件端点字段/语义不回归 | 回归测试 |

## 6. 停手

- 需要新表/列、事件 payload 写侧变更、WS、Python/frontend → 停。
- 需要 delegate/权限/worktree/UI → 停（后续卡）。
- 父归属无法在读侧 join 得到（例如事件 task_id 无 tasks 行）→ 停，贴数据样例；不伪造父。
- 与 WB-3c/3d 已有事件端点字段冲突/回归 → 停。

## 7. 交付

- 代码 + 测试 + `doc/电子规划/ag/report/WB-7-报告.md`：API 示例、父子对账、真实 DB/E2E task 证据、原始测试输出、文件清单、`git status --short`、白名单 diff、未实测项。**不 commit**。