# WB-9 · 子 Agent 控制面（read/stop，send 复用）执行报告

- Worktree：`C:/Users/Lenovo/Desktop/Verbot-worktrees/wb7`
- 分支：`feat/wb7-agentrun-readmodel`
- 基线：`823573d`（WB-6 全签 + Stage B 计划与 WB-7 卡）
- 开工 `git status --short`：worktree 已含 WB-7/8/10/11 未提交改动（ai-python、event、task 的 delegate/run 相关、OpenAPI、WB-7/10/11 报告）；全部原样保留。执行中 WB-12 又新增了 `frontend/src/components/MultiAgentPanel.vue` 修改与 `frontend/src/api/agentRun.ts`、`frontend/tests/wb12-*`，**WB-9 未触碰任何前端文件**。
- 口径：只读 + stop；不新增 WS/DB/状态/异步队列；send 复用既有 input/steer；wait 客户端轮询 run detail。
- **未 commit / 未 push / 未 stash / 未 checkout / 未 reset / 未 clean；未重启服务；未新增依赖；未改 Python/前端/DB/WS；未改主检出。**

## 1. 结论

按卡完成 WB-9：

- 新增 `GET /api/v1/agent-runs/{agent_run_id}`（owner-only，只读）：run_id 反查 `task_runs → tasks`，复用 WB-7 `AgentRunItem`；非法 run_id 400（40001），不存在/越权/软删统一 404（40401，不枚举）；
- 新增 `POST /api/v1/agent-runs/{agent_run_id}/stop`（owner-only）：run_id 反查 task 后调用**既有** `TaskService.stop(task_id)`，返回 `{agent_run_id, task_id, status}`；终态/竞态/404 全部沿用现有 stop 语义，不新增状态、不写新表、不新增 WS；
- send/wait **不新增端点**：send 复用 `POST /api/v1/tasks/{task_id}/input`（waiting_input 续写）或 `/steer`（运行中插话）；wait 由客户端轮询 run detail，已在 OpenAPI 与类注释写明；
- OpenAPI 纯 additive：2 个 path（`agentRunDetail` / `agentRunStop`）+ 1 个 schema（`AgentRunStopData`），既有 task/stop/input 语义零改动；
- 测试：定向 103 run / 0 fail / 1 skip；全量 561 run / 0 fail / 0 error / 1 skip；真库 4/4（E2E run `0c832891-f5c9-4a0c-9a2b-ce895426e3ee` → task `10714171343`）；既有 stop 回归 `TaskServiceImplTest` 71/71 全绿。

## 2. 端点与 API 语义（additive）

### 2.1 `GET /api/v1/agent-runs/{agent_run_id}`

- 鉴权：`SaTokenConfig` 对 `/api/v1/**` 统一要求用户 JWT（未登录 401/40101）；归属在 service SQL 内完成（`t.user_id = ? AND t.is_deleted = 0`）。
- 反查：`task_runs.run_id`（唯一键）`JOIN tasks`，列别名与 WB-7 列表查询完全一致，复用 `AgentRunItem`（14 字段：`agent_run_id/task_id/parent_task_id/parent_agent_id/agent_id/agent_name/status/run_state/attempt_no/started_at/ended_at/ended_reason/workspace_path/summary`）。
- 参数校验：`agent_run_id` 必须为 UUID（36 位 canonical，大小写均可），否则 **400/40001 且不查库**（避免任意路径段当键查询）。
- 归属：不存在 / 非本人 / 任务已软删 → **404/40401**（SQL 空行统一处理，不枚举）。
- 只读：`SELECT` only，不写回业务表。

### 2.2 `POST /api/v1/agent-runs/{agent_run_id}/stop`

- 先按 2.1 同一只读路径反查（含 owner/软删/格式校验），得到 `AgentRunItem`；
- 调用**既有** `TaskService.stop(task_id)`（=`POST /api/v1/tasks/{task_id}/stop` 的同一实现）：
  - Python 停止 best-effort（404 视为已无上下文）；
  - active run 收口为 `cancelled`、并发槽归还、条件更新防竞态（`TaskWriteTxService.cancelTask`）；
  - 任务已终态（done/cancelled/error）→ 400/40001「任务已结束，无需停止」；
  - 不存在/越权/软删 → 404/40401；
- 响应 `data = {agent_run_id, task_id, status}`，`status` 透传既有 stop 结果（`cancelled`）；**不新增状态、不新增 WS、不新增异步队列**。
- 子任务 run 反查到的是子任务 `task_id`，只停该子任务，不误停父任务（单测覆盖）。

### 2.3 send / wait（不新增端点）

| 能力 | 复用方式 | 说明 |
|---|---|---|
| send（waiting_input 续写） | `POST /api/v1/tasks/{task_id}/input` | 既有用户输入回复语义，零改动 |
| send（运行中插话） | `POST /api/v1/tasks/{task_id}/steer` | 既有幂等/上限/步骤边界注入，零改动 |
| wait | 客户端轮询 `GET /api/v1/agent-runs/{agent_run_id}`（或任务详情） | 不新增服务端阻塞/长轮询端点 |

以上口径已写入 `AgentRunController` 类注释、`AgentRunControlService` 类注释与 OpenAPI 两个 path 的 `description`。

## 3. 实现清单（白名单）

新增（生产，`backend-java/src/main/java/com/verbot/agentrun/**`）：

- `dto/AgentRunStopData.java`：`{agent_run_id, task_id, status}`（`@JsonPropertyOrder`，全局 snake_case）
- `service/AgentRunControlService.java`：run_id → task → 既有 `TaskService.stop`
- 修改 `controller/AgentRunController.java`：新增 2 端点（GET detail / POST stop）
- 修改 `service/AgentRunQueryService.java`：新增 `getAgentRun`（run_id 反查，owner SQL）+ UUID 校验 `parseRunId`

新增/修改（测试，`backend-java/src/test/java/com/verbot/agentrun/**`）：

- `controller/AgentRunControllerTest.java`（4，更新构造器 + 新路由/透传）
- `service/AgentRunControlServiceTest.java`（7，新增）
- `service/AgentRunControlRealDbTest.java`（4，新增，真库只读）
- `service/AgentRunQueryServiceTest.java`（14，+4 detail 用例）

契约（additive）：

- `contracts/openapi/java-api.yaml`：`/api/v1/agent-runs/{agent_run_id}`（GET）、`/api/v1/agent-runs/{agent_run_id}/stop`（POST）、`AgentRunStopData` schema；既有 path/schema 未改。

**未修改**：`database/**`、`contracts/ws/**`、`contracts/events/**`、`ai-python/**`、`frontend/**`、`pom.xml`、`TaskServiceImpl`/stop/input 语义。

## 4. 测试与原始输出

### 4.1 定向 Maven（含真库与既有 stop 回归）

命令（worktree `backend-java`）：

```
JAVA_HOME=D:/JDK21 D:/apache-maven-3.9.16/bin/mvn.cmd test \
  -Dtest='AgentRunControlRealDbTest,AgentRunQueryServiceRealDbTest,TaskServiceImplTest,AgentRunQueryServiceTest,AgentRunControlServiceTest,AgentRunControllerTest'
```

原始摘录（`backend-java/target/wb9-mvn-targeted.txt`）：

```
[INFO] Tests run: 4, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.agentrun.controller.AgentRunControllerTest
WB-9 detail: run=0c832891-f5c9-4a0c-9a2b-ce895426e3ee -> task=10714171343 owner=1
WB-9 404: foreign_user=2 deleted_run=f2110df0-aad5-497e-ac5c-e604d593929b
[INFO] Tests run: 4, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.agentrun.service.AgentRunControlRealDbTest
[INFO] Tests run: 7, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.agentrun.service.AgentRunControlServiceTest
[INFO] Tests run: 14, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.agentrun.service.AgentRunQueryServiceTest
[INFO] Tests run: 71, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.task.service.TaskServiceImplTest
[INFO] Tests run: 103, Failures: 0, Errors: 0, Skipped: 1
[INFO] BUILD SUCCESS
```

> 1 skip 为 WB-7 既有真库 assumption（dev 库无「自身与子任务都无 run」legacy 任务），非 WB-9 用例。

### 4.2 覆盖矩阵

| 用例 | 覆盖 |
|---|---|
| `AgentRunQueryServiceTest#detailByRunId_mapsOwnedRun` | run_id 反查 SQL（JOIN tasks/parent/agent_configs、owner+is_deleted、LIMIT 1）、AgentRunItem 映射 |
| `#detailByRunId_missingOrForeign_404` | 空行统一 40401（不枚举）、SQL 含 owner 过滤 |
| `#detailByRunId_invalidFormat_400` | 非 UUID/空/超长/无连字符/路径穿越 → 40001 且不查库 |
| `#detailByRunId_notLoggedIn_401` | 未登录 40101 且不查库 |
| `AgentRunControlServiceTest#stop_running_passesThroughExistingStop` | 运行中：调用 `TaskService.stop(taskId)`，透传 `cancelled`（不新增状态） |
| `#stop_childRun_stopsChildTaskOnly` | 子任务 run 只停子任务，不误停父任务 |
| `#stop_terminal_propagates40001` | 终态：既有 stop 的 40001 原样透传，不吞不改写 |
| `#stop_missingOrForeign_404_noStop` | 不存在/越权/软删 → 40401，且不调用 stop |
| `#stop_invalidRunId_400` | 非法 run_id → 40001，不查库、不调 stop |
| `#stop_notLoggedIn_401` | 未登录 40101 |
| `#jsonShape_snakeCase` | `agent_run_id/task_id/status` 顺序与命名 |
| `AgentRunControlRealDbTest#realDb_detailByRunId_matchesDb` | 真库 E2E run `0c832891-…` → task `10714171343`，字段逐项与 DB 一致；tasks/task_runs COUNT 不变 |
| `#realDb_stopReversesRunToTask` | 真库 run → task 反查后传参正确（stop 用 mock 隔离写，COUNT 不变） |
| `#realDb_ownershipAndSoftDelete_404` | 真库跨 user 2、不存在 UUID、软删任务 run（`f2110df0-…`）均 404 且不调 stop |
| `#realDb_invalidRunId_400` | 真库环境非法 run_id 400 且不调 stop |
| `TaskServiceImplTest`（71，既有） | `stop_closesActiveRun` / `stop_completedRejected` / `stop_raceToTerminalRejected` 等既有 stop 语义回归 |

### 4.3 真实 DB 环境

- MySQL dev 3307（容器 `verbot-mysql`，healthy），库 `verbot`。
- E2E 对账任务：`10714171343`（owner=1，status=done，run `0c832891-f5c9-4a0c-9a2b-ce895426e3ee`，state=ended/attempt=1）。
- 越权用户：`2`；软删任务 run：`f2110df0-aad5-497e-ac5c-e604d593929b`。
- 只读纪律：WB-9 真库用例只执行 `SELECT`；stop 写语义用 mock `TaskService` 隔离，并断言 `tasks/task_runs` COUNT 前后相等。

### 4.4 全量 Maven

```
JAVA_HOME=D:/JDK21 D:/apache-maven-3.9.16/bin/mvn.cmd test
...
[INFO] Tests run: 561, Failures: 0, Errors: 0, Skipped: 1
[INFO] BUILD SUCCESS
```

原始日志（target 内，不入库）：`backend-java/target/wb9-mvn-targeted.txt`、`backend-java/target/wb9-mvn-full.txt`。

## 5. OpenAPI（仅 additive）

- 新 path `GET /api/v1/agent-runs/{agent_run_id}`（`operationId: agentRunDetail`，tag `task`）：200 `data: AgentRunItem`，400/401/404 与事件/列表读端口径一致；description 写明 send 复用 input/steer、wait 客户端轮询。
- 新 path `POST /api/v1/agent-runs/{agent_run_id}/stop`（`operationId: agentRunStop`，tag `task`）：200 `data: AgentRunStopData`；400 同时覆盖「非法 run_id」与「任务已终态」，404/401 同口径；description 明确复用既有 `TaskService.stop`、不新增状态/WS。
- 新 schema `AgentRunStopData`：required `agent_run_id/task_id/status`。
- PyYAML 校验：`paths=93`、`schemas=145`，新 path/schema 均在位；既有 WB-7 `AgentRunListData/AgentRunItem` 与 task stop/input 契约未动。

## 6. 白名单与 git 状态（交付时）

本卡写入集合：

- `backend-java/src/main/java/com/verbot/agentrun/**`（controller/service/dto）
- `backend-java/src/test/java/com/verbot/agentrun/**`
- `contracts/openapi/java-api.yaml`（additive）
- `doc/电子规划/ag/report/WB-9-报告.md`

`git status --short`（节选；其余为开工前已存在的 WB-7/8/10/11 改动与执行中出现的 WB-12 前端改动，均未触碰）：

```
 M contracts/openapi/java-api.yaml
?? backend-java/src/main/java/com/verbot/agentrun/
?? backend-java/src/test/java/com/verbot/agentrun/
?? doc/电子规划/ag/report/WB-9-报告.md
（其余 M/?? 为 WB-7/8/10/11 既有与 WB-12 并发改动，本卡未修改）
```

`backend-java/src/main/java/com/verbot/task/**` 的 `M TaskMandateService/TaskWriteTxService` 与 `?? InternalTaskDelegateController/TaskDelegateService/...` 均为 WB-8 既有未提交改动；WB-9 **未改 task/** 生产代码**（只调用既有 `TaskService.stop`）。

## 7. 未实测项与说明（如实披露）

1. **HTTP 层未实测**：按纪律不重启 Java 服务、不调用生产端口；端点由 controller 路由/透传单测 + 生产 service + 真库覆盖。响应包装为既有 `ApiResponse`（HTTP 400/401/404 由 `GlobalExceptionHandler` 按冻结码映射）。
2. **真实 stop 写路径未在真库上执行**：E2E 任务已是 `done`（终态），直接调真实 stop 只会得到既有 400；为避免写业务表与中断真实任务，真库 stop 用例以 mock `TaskService` 验证「run → task 反查 + 传参」，真实写语义（active run 收口 `cancelled`、Python best-effort、并发槽归还、终态/竞态拒绝）由既有 `TaskServiceImplTest#stop_*`（71 用例全绿）与全量回归证明，未新增/未改写 stop 实现。
3. **终端 400 的 HTTP 形状未实测**：由「既有 stop 抛 `BusinessException(40001)` + 全局处理器映射 400」保证；控制面单测断言异常码与消息透传。
4. **run_id 大小写**：格式校验接受大小写 UUID；生产 run_id 均由 `UUID.randomUUID().toString()` 生成（真库 65/65 行均为小写 UUID），MySQL 侧 `utf8mb4_unicode_ci` 比较不区分大小写。
5. **全量 1 skip**：WB-7 既有真库 assumption（dev 库无 legacy 无 run 任务），与本卡无关。
6. **并发写者**：执行期间 WB-12 在共享 worktree 新增前端文件；WB-9 未触碰 `frontend/**`，也未 revert/覆盖任何既有改动。

## 8. 验收对照

| # | 判据 | 结果 | 证据 |
|---|---|---|---|
| V-1 | run_id owner-only detail 正确；越权/缺失 404；非法 400 | 通过 | §4.1/4.2：单测 4 条 detail + 真库 `realDb_detailByRunId_matchesDb` / `realDb_ownershipAndSoftDelete_404` / `realDb_invalidRunId_400` |
| V-2 | stop 复用现有 stop；运行中可停、终态幂等/一致；不产生新状态 | 通过 | `AgentRunControlServiceTest` 6 条 stop 用例 + `TaskServiceImplTest` 71/71；响应仅 `cancelled`，无新增状态/WS |
| V-3 | send/wait 文档说明复用现有 input/steer/轮询，无新端点 | 通过 | §2.3；`AgentRunController`/`AgentRunControlService` 注释 + OpenAPI 两个 path description；OpenAPI paths 只新增 read/stop |
| V-4 | 无 DB/WS/Python/frontend 改动；OpenAPI additive | 通过 | §3/§6；git status 仅 agentrun/**、OpenAPI、本报告（其余为既有/并发改动） |
| V-5 | 既有 stop/input 语义不回归 | 通过 | 全量 561 run / 0 fail；`TaskServiceImplTest` 71/71；`TaskController` stop/input 路由与实现未改 |