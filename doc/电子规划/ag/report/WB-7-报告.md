# WB-7 · AgentRun 读模型 + 事件归属（Stage B 第一卡）执行报告

- Worktree：`C:/Users/Lenovo/Desktop/Verbot-worktrees/wb7`
- 分支：`feat/wb7-agentrun-readmodel`
- 基线：`823573d`（WB-6 全签 + Stage B 计划与 WB-7 卡）；开工 `git status --short` 干净
- 依据：`doc/电子规划/ag/cards/WB-7-AGENTRUN-READMODEL.md`、`AG-StageB-派发说明.md`、`ag/design/AgentRun-与子智能体.md` §D1/D5
- 口径：D1 读模型优先（`agent_run_id = task_runs.run_id`，不建表/不加列）；D5 父归属读侧派生（不改事件 payload/写侧、不改 registry/WS）
- **未 commit / 未 push / 未 stash / 未 checkout / 未 reset / 未 clean；未重启服务；未新增依赖**

## 1. 结论

按卡完成 Java 只读 AgentRun 读模型与事件归属 additive：

- 新增 `GET /api/v1/tasks/{task_id}/agent-runs`（owner-only）：返回任务自身 run + 直接子任务 runs，`agent_run_id = task_runs.run_id`，父子/Agent 全部读侧 join 派生，只返回有 `run_id` 的行；
- `EventItem` additive 增加 `agent_run_id`（= `run_id`）、`parent_task_id`、`parent_agent_id`，由 `EventQueryService` join `tasks`（self + parent）派生；legacy/无父保持 null，不伪造；事件 payload/写侧零改动；
- 既有 `/tasks`、`/tasks/{id}`、`/tasks/{id}/events`、`/sessions/{id}/events` 字段与语义不变；OpenAPI 纯 additive；
- 真库（MySQL dev 3307，只读）以 G-B2 E2E task `10714171343` + children `10714171344/345`（user 1）对账：3 个 run 的 `run_id/parent_task_id/parent_agent_id/agent_name` 与 DB 反查 100% 一致；子任务事件归属正确、父任务 parent 为 null、无 run 事件不伪造；
- Maven 全量回归 `532 tests, 0 failures, 0 errors, 1 skipped`（skip 为「真库无 legacy 无 run 任务」的 assumption，见 §9）；定向 50 用例全绿。

## 2. 端点与 API 语义（additive）

### 2.1 `GET /api/v1/tasks/{task_id}/agent-runs`

- 鉴权：`SaTokenConfig` 对 `/api/v1/**` 统一要求用户 JWT（未登录 401/40101）；归属在服务层校验（`tasks.user_id` + 未软删）。
- 越权 / 不存在 / 软删：统一 `40401`（HTTP 404，不枚举）；`task_id` 非数字/非正数：`40001`（HTTP 400，与 WB-3c 事件读端口径一致，避免 Spring 绑定 500）。
- 返回：该任务**自身** run + **直接子任务**（`tasks.parent_task_id = task_id`）runs；只含有 `run_id` 的行（`JOIN task_runs` + `r.run_id IS NOT NULL`）。
- 排序：自身在前 → 子任务 `task_id` 升序 → 同任务 `attempt_no, id` 升序（稳定）。
- 空子任务：只返回自身 run；自身与子任务都无 run：`runs: []`（200，不伪造占位）。
- 隐藏字段：`agent_configs` 只取 `name`；**不返回** `system_prompt`/`api_key` 等敏感列。

### 2.2 真实数据响应示例（E2E task 10714171343）

以下 JSON 由生产代码（`AgentRunQueryService`）+ 本卡 DTO，在真实 dev 库上直接序列化（Jackson SNAKE_CASE；`AgentRunItem` 类级 `ALWAYS` 按卡面显式输出 `parent_*: null`）：

```json
{
  "runs": [
    {
      "agent_run_id": "0c832891-f5c9-4a0c-9a2b-ce895426e3ee",
      "task_id": 10714171343,
      "parent_task_id": null,
      "parent_agent_id": null,
      "agent_id": 1,
      "agent_name": "百炼助手",
      "status": "done",
      "run_state": "ended",
      "attempt_no": 1,
      "started_at": null,
      "ended_at": "2026-11-23T18:27:20",
      "ended_reason": "completed",
      "workspace_path": "C:\\Users\\Lenovo\\Desktop\\Verbot\\demo-workspace",
      "summary": "两个子任务均已完成：任务 10714171344 确认工作区存在 README.md 并给出路径、大小与修改时间；任务 10714171345 读取并总结了该 README.md 的内容，……"
    },
    {
      "agent_run_id": "1a455e3a-8e32-4c44-9a9a-95c03eec230a",
      "task_id": 10714171344,
      "parent_task_id": 10714171343,
      "parent_agent_id": 1,
      "agent_id": 1,
      "agent_name": "百炼助手",
      "status": "done",
      "run_state": "ended",
      "attempt_no": 1,
      "started_at": "2026-11-23T18:27:06",
      "ended_at": "2026-11-23T18:27:09",
      "ended_reason": "completed",
      "workspace_path": "C:\\Users\\Lenovo\\Desktop\\Verbot\\demo-workspace",
      "summary": "✅ 工作区中存在 README.md 文件：……"
    },
    {
      "agent_run_id": "0fa610a1-5ace-4e0e-b096-e1a9835f5894",
      "task_id": 10714171345,
      "parent_task_id": 10714171343,
      "parent_agent_id": 1,
      "agent_id": 1,
      "agent_name": "百炼助手",
      "status": "done",
      "run_state": "ended",
      "attempt_no": 1,
      "started_at": "2026-11-23T18:27:11",
      "ended_at": "2026-11-23T18:27:15",
      "ended_reason": "completed",
      "workspace_path": "C:\\Users\\Lenovo\\Desktop\\Verbot\\demo-workspace",
      "summary": "README.md 总结：demo-workspace 是 P1 演示 Agent「百炼助手」的沙箱白名单工作区，……"
    }
  ]
}
```

> HTTP 层未实测（纪律：不重启服务）；上面是同一 service + DB + DTO 序列化产物，完整文件在 `backend-java/target/wb7-agentrun-example.json`（target 不入库）。外网响应体由 `ApiResponse` 包装为 `{"code":200,"message":"成功","data":{...}}`。

### 2.3 字段映射（读模型 → 数据源）

| 字段 | 来源 | 说明 |
|---|---|---|
| `agent_run_id` | `task_runs.run_id` | D1：不建 `agent_runs` 表 |
| `task_id` | `tasks.id` | |
| `parent_task_id` | `tasks.parent_task_id` | 顶层 null |
| `parent_agent_id` | 父任务行 `tasks.agent_id`（LEFT JOIN tasks p） | 无父/父行缺失 null，不伪造 |
| `agent_id` | `tasks.agent_id` | |
| `agent_name` | `agent_configs.name`（LEFT JOIN，只读一列） | Agent 行缺失 null；不返回 system_prompt/api_key |
| `status` | `tasks.status` | created/planning/executing/waiting_input/done/error/retrying/cancelled |
| `run_state` | `task_runs.state` | pending/running/ended |
| `attempt_no` | `task_runs.attempt_no` | 从 1 开始；重试多 attempt 逐行返回 |
| `started_at` / `ended_at` / `ended_reason` | `task_runs.*` | 可空 |
| `workspace_path` | `tasks.workspace_path` | |
| `summary` | `tasks.result_summary` | 可空 |

SQL（参数化；`:task_id` 出现 3 次，`:user_id` 为当前登录用户，子任务同样做归属兜底）：

```sql
SELECT t.id AS task_id, t.parent_task_id, p.agent_id AS parent_agent_id,
       t.agent_id, a.name AS agent_name, t.status, t.workspace_path,
       t.result_summary AS summary, r.run_id, r.state AS run_state,
       r.attempt_no, r.started_at, r.ended_at, r.ended_reason
  FROM tasks t
  JOIN task_runs r ON r.task_id = t.id
  LEFT JOIN tasks p ON p.id = t.parent_task_id
  LEFT JOIN agent_configs a ON a.id = t.agent_id
 WHERE (t.id = ? OR t.parent_task_id = ?)
   AND t.user_id = ? AND t.is_deleted = 0 AND r.run_id IS NOT NULL
 ORDER BY CASE WHEN t.id = ? THEN 0 ELSE 1 END, t.id ASC, r.attempt_no ASC, r.id ASC
```

## 3. 事件读侧（additive，不改 payload/写侧）

- `EventItem` 新增：`agent_run_id`（读侧 = `run_id`）、`parent_task_id`、`parent_agent_id`；既有字段不删/不改名/不改语义（字段顺序在 `run_id`、`agent_id` 后就近插入）。
- `EventQueryService`：两条查询改为 `FROM task_events te LEFT JOIN tasks t ON t.id = te.task_id LEFT JOIN tasks p ON p.id = t.parent_task_id`；`parent_task_id` 取 `t.parent_task_id`，`parent_agent_id` 取 `p.agent_id`。join 后 task_events 列全部 `te.` 限定（`session_id`/`id` 与 tasks 同名列会歧义）；排序改用 `CanonicalEventSql.orderBy("te")`，语义与导出常量 `ORDER_BY` 完全一致。
- legacy/无父：两列 null，**不伪造**；任务行缺失（事件 task_id 无 tasks 行）同样 null；事件 payload 与 `task_events` 写侧零改动。
- null 输出策略：`EventItem` 未加类级 `ALWAYS`（保持既有端点全局 `non_null` 行为，null 键省略）；`AgentRunItem` 按卡面示例显式输出 null。两者均不改变既有字段的形状。

真实子任务事件示例（task 10714171344，service 直读真库序列化，节选）：

```json
{
  "events": [
    {
      "event_id": "evt-e5f733e104702dcde44db5ae3b901362",
      "stream_id": "session:341e758a-1d1f-4bb2-9ee6-8f005b8c485f",
      "seq": 34,
      "type": "created",
      "actor": "user",
      "task_id": 10714171344,
      "session_id": "341e758a-1d1f-4bb2-9ee6-8f005b8c485f",
      "agent_id": 1,
      "parent_task_id": 10714171343,
      "parent_agent_id": 1,
      "occurred_at": "2026-11-23T18:27:05.989",
      "payload": { "mandate_id": 1004 }
    },
    {
      "event_id": "evt-d40fe5a5532d68a8b178f6f70e720559",
      "stream_id": "session:341e758a-1d1f-4bb2-9ee6-8f005b8c485f",
      "seq": 35,
      "type": "dispatched",
      "actor": "system",
      "task_id": 10714171344,
      "session_id": "341e758a-1d1f-4bb2-9ee6-8f005b8c485f",
      "run_id": "1a455e3a-8e32-4c44-9a9a-95c03eec230a",
      "agent_run_id": "1a455e3a-8e32-4c44-9a9a-95c03eec230a",
      "agent_id": 1,
      "parent_task_id": 10714171343,
      "parent_agent_id": 1,
      "occurred_at": "2026-11-23T18:27:06",
      "payload": { "attempt_no": 1 }
    }
  ],
  "next_cursor": "c2Vzc2lvbjozNDFlNzU4YS0xZDFmLTRiYjItOWVlNi04ZjAwNWI4YzQ4NWY6Mzk"
}
```

- `created` 无 run：`run_id/agent_run_id` 省略（null，不伪造）；`parent_*` 仍由任务行派生；
- `dispatched/run_started/reported/run_ended`：`agent_run_id = run_id`；
- 父任务 10714171343 的事件：`parent_task_id/parent_agent_id = null`（顶层不伪造）；
- 完整示例在 `backend-java/target/wb7-events-example.json`。

## 4. 父子对账（真实 DB / E2E 任务）

来源：dev 库 `tasks/task_runs/agent_configs/task_events` 只读查询 + 本卡服务输出（owner=1）。

| task_id | parent_task_id | parent_agent_id | agent_id | agent_name | run_id（agent_run_id） | attempt | run_state | ended_reason | started_at | ended_at | status | 事件数（无 run 数） |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 10714171343（父） | null | null | 1 | 百炼助手 | `0c832891-f5c9-4a0c-9a2b-ce895426e3ee` | 1 | ended | completed | null | 2026-11-23 18:27:20 | done | 4（1） |
| 10714171344（子 A） | 10714171343 | 1 | 1 | 百炼助手 | `1a455e3a-8e32-4c44-9a9a-95c03eec230a` | 1 | ended | completed | 2026-11-23 18:27:06 | 2026-11-23 18:27:09 | done | 13（6） |
| 10714171345（子 B） | 10714171343 | 1 | 1 | 百炼助手 | `0fa610a1-5ace-4e0e-b096-e1a9835f5894` | 1 | ended | completed | 2026-11-23 18:27:11 | 2026-11-23 18:27:15 | done | 14（6） |

- 读模型行集合/顺序（测试输出原文）：
  `[10714171343#0c832891-f5c9-4a0c-9a2b-ce895426e3ee#1, 10714171344#1a455e3a-8e32-4c44-9a9a-95c03eec230a#1, 10714171345#0fa610a1-5ace-4e0e-b096-e1a9835f5894#1]`
- 每行 `run_id/attempt/state/ended_reason/started/ended/status/agent_id/agent_name/workspace_path/result_summary` 与 DB 逐字段 assertEquals；
- 归属：自身在前，子任务按 task_id 升序；父任务 parent 全 null；子任务 parent 均指向父任务与父 agent=1；
- 事件归属：子任务 13/14 条事件全部 `parent_task_id=10714171343`、`parent_agent_id=1`；带 run 的事件 `agent_run_id=run_id`；`created` 等无 run 事件不伪造。

只读纪律证据：用例内对 `tasks/task_runs/agent_configs/task_events` 前后 COUNT 断言相等（运行期间 72 / 65 / 2 / 311，无写入）。

## 5. 测试

### 5.1 新增/更新用例

| 文件 | 覆盖 |
|---|---|
| `agentrun/service/AgentRunQueryServiceTest`（10） | SQL 形状（join、只含有 run 行、稳定排序）、父子映射、顶层 null、空 children 只返回自身、legacy 空数组、越权/不存在/软删 404、非法 id 400、未登录 401、多 attempt 排序、JSON snake_case + 显式 null |
| `agentrun/controller/AgentRunControllerTest`（2） | 路由注册（additive）、参数透传 |
| `agentrun/service/AgentRunQueryServiceRealDbTest`（3，1 skip） | E2E 343/344/345 读模型与 DB 逐字段对账、只读 COUNT 不变、跨用户/不存在/软删 404、legacy 无 run 任务空数组（dev 库无此类行 → skip） |
| `event/service/EventAttributionRealDbTest`（1） | E2E 子任务事件 parent/agent_run_id 派生、父任务 parent null、无 run 不伪造（真库只读） |
| `event/service/EventQueryServiceTest`（21，+2） | 新增 child 事件归属派生、顶层/legacy null 不伪造；join/排序 SQL 断言更新；JSON 字段顺序 additive |

### 5.2 回归

- 全量 Maven：`532 tests, 0 failures, 0 errors, 1 skipped`，BUILD SUCCESS；
- 既有 WB-3c 事件真库套件（`EventQueryServiceRealDbTest` 8 用例）与 `EventReadControllerTest`（5）全绿，证明事件端点既有字段/语义无回归；
- `/tasks`、`/tasks/{id}` 相关既有用例全部通过（未改 `task/**` 生产代码）。

## 6. 原始 Maven 输出（摘录）

定向：

```
mvn test -Dtest='AgentRunQueryServiceTest,AgentRunControllerTest,EventQueryServiceTest,EventReadControllerTest,AgentRunQueryServiceRealDbTest,EventAttributionRealDbTest,EventQueryServiceRealDbTest'
...
[INFO] Tests run: 2,  Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.agentrun.controller.AgentRunControllerTest
[WARNING] Tests run: 3, Failures: 0, Errors: 0, Skipped: 1 -- in com.verbot.agentrun.service.AgentRunQueryServiceRealDbTest
[INFO] Tests run: 10, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.agentrun.service.AgentRunQueryServiceTest
[INFO] Tests run: 5,  Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.event.controller.EventReadControllerTest
[INFO] Tests run: 1,  Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.event.service.EventAttributionRealDbTest
[INFO] Tests run: 8,  Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.event.service.EventQueryServiceRealDbTest
[INFO] Tests run: 21, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.event.service.EventQueryServiceTest
[INFO] Tests run: 50, Failures: 0, Errors: 0, Skipped: 1
WB-7 E2E readmodel: task=10714171343 owner=1 runs=3 order=[10714171343#0c832891-f5c9-4a0c-9a2b-ce895426e3ee#1, 10714171344#1a455e3a-8e32-4c44-9a9a-95c03eec230a#1, 10714171345#0fa610a1-5ace-4e0e-b096-e1a9835f5894#1]
WB-7 E2E events: task=10714171344 count=13
WB-7 E2E events: task=10714171345 count=14
[INFO] BUILD SUCCESS
```

全量：

```
mvn test
...
[INFO] Tests run: 532, Failures: 0, Errors: 0, Skipped: 1
[INFO] BUILD SUCCESS
```

原始日志（target 内，不入库）：`backend-java/target/wb7-mvn-targeted.txt`、`backend-java/target/wb7-mvn-full.txt`。

## 7. 文件清单与白名单

新增（生产）：

- `backend-java/src/main/java/com/verbot/agentrun/controller/AgentRunController.java`
- `backend-java/src/main/java/com/verbot/agentrun/service/AgentRunQueryService.java`
- `backend-java/src/main/java/com/verbot/agentrun/dto/AgentRunItem.java`
- `backend-java/src/main/java/com/verbot/agentrun/dto/AgentRunListData.java`

新增（测试）：

- `backend-java/src/test/java/com/verbot/agentrun/controller/AgentRunControllerTest.java`
- `backend-java/src/test/java/com/verbot/agentrun/service/AgentRunQueryServiceTest.java`
- `backend-java/src/test/java/com/verbot/agentrun/service/AgentRunQueryServiceRealDbTest.java`
- `backend-java/src/test/java/com/verbot/event/service/EventAttributionRealDbTest.java`

修改：

- `backend-java/src/main/java/com/verbot/event/dto/EventItem.java`（additive 3 字段）
- `backend-java/src/main/java/com/verbot/event/service/EventQueryService.java`（join tasks 派生 + 别名限定）
- `backend-java/src/main/java/com/verbot/event/service/CanonicalEventSql.java`（additive `orderBy(alias)`，导出 `ORDER_BY` 不动）
- `backend-java/src/test/java/com/verbot/event/service/EventQueryServiceTest.java`（SQL 断言与字段顺序同步 + 2 新用例）
- `contracts/openapi/java-api.yaml`（仅 additive：1 个 path、`AgentRunListData`/`AgentRunItem` 2 个 schema、`EventItem` 3 个可选属性）
- 本报告

`git status --short`（交付时）：

```
 M backend-java/src/main/java/com/verbot/event/dto/EventItem.java
 M backend-java/src/main/java/com/verbot/event/service/CanonicalEventSql.java
 M backend-java/src/main/java/com/verbot/event/service/EventQueryService.java
 M backend-java/src/test/java/com/verbot/event/service/EventQueryServiceTest.java
 M contracts/openapi/java-api.yaml
?? backend-java/src/main/java/com/verbot/agentrun/
?? backend-java/src/test/java/com/verbot/agentrun/
?? backend-java/src/test/java/com/verbot/event/service/EventAttributionRealDbTest.java
?? doc/电子规划/ag/report/WB-7-报告.md
```

白名单核对：全部命中卡 §4（`agentrun/**` 新、`event/**` 读 DTO/查询、对应测试、OpenAPI additive、报告）；**零** `database/**`、`contracts/ws/**`、`contracts/events/**`、`ai-python/**`、`frontend/**`、orchestrator/registry/config、`pom.xml` diff。契约 YAML 用 PyYAML 解析通过（paths=90，schemas=141，新 path/schema 均在位）。

## 8. OpenAPI（仅 additive）

- 新 path：`/api/v1/tasks/{task_id}/agent-runs`（`operationId: taskAgentRuns`，tag `task`），200 引用 `AgentRunListData`，400/401/404 与事件端点同口径；
- 新 schema：`AgentRunListData`（`runs[]`）、`AgentRunItem`（14 字段，`run_state` 枚举 pending/running/ended；`parent_*` nullable 并显式说明读侧派生）；
- `EventItem` 仅新增 `agent_run_id`/`parent_task_id`/`parent_agent_id` 可选属性，既有属性/required 未动；
- 既有 `/tasks`、`/tasks/{id}`、`/tasks/{id}/events`、`/sessions/{id}/events` 的 path/参数/响应未改。

## 9. 未实测项与说明（如实披露）

1. **HTTP 层未实测**：按纪律不重启服务、不调用生产端口；端点由「生产 service + 真库 + DTO 序列化」与 controller 路由单测覆盖。响应包装为既有 `ApiResponse`。
2. **真库 legacy 无 run 任务 skip**：dev 库 72 个任务全部有 `task_runs` 行（`is_deleted=0` 中无 run 任务为 0 行），`realDb_legacyTaskWithoutRun_emptyList` 按 Assumption 跳过；该行为由单测 `legacyWithoutRun_returnsEmpty`（SQL 排除 + 空数组）覆盖，报告记「真库未实测」。
3. **真库多 attempt（重试）未出现**：E2E 三任务均 attempt=1；多 attempt 排序由单测 `ordering_attemptsAscending` 覆盖，SQL 以 `attempt_no, id` 升序稳定。
4. **`task_runs.run_id IS NULL` 行**：当前 schema `run_id CHAR(36) NOT NULL`，该守卫为防御性（卡面要求「只返回有 run_id 的行」）；真库无此类行可测，单测断言 SQL 守卫在。
5. **事件 `EventItem` null 键省略**：沿用全局 `non_null`（既有行为）；仅 `AgentRunItem` 为满足卡面示例加类级 `ALWAYS`。若后续要求事件也显式输出 null，需单独裁决（会改变既有 JSON 形状）。
6. **导出 JSONL 未扩展**：卡面仅要求 `EventItem` 读侧 additive；`EventExportService` 与 `CanonicalEventSql.ORDER_BY` 未改，导出/API 既有字段对拍测试仍绿。

## 10. 验收对照

| # | 判据 | 结果 | 证据 |
|---|---|---|---|
| V-1 | 父任务 endpoint 返回自身 run + 直接子任务 runs，`agent_run_id=run_id` | 通过 | §4 真库 E2E 3 行；`realDb_e2eTask_agentRunProjection` |
| V-2 | `parent_task_id/parent_agent_id/agent_name` 正确；无父 null | 通过 | §4 表 + `rootRun_parentFieldsNull`/`childRun_derivesParentTaskAndAgent` |
| V-3 | 事件 child 带归属；父事件 parent null；legacy null 不伪造 | 通过 | §3 示例 + `EventAttributionRealDbTest` + `childEvent_derivesParentAttributionFromTaskJoin` |
| V-4 | 越权/不存在/软删 404；空 children 只返回自身；排序稳定 | 通过 | 单测 + 真库 `realDb_ownership_404` |
| V-5 | 零 DB/WS/Python/frontend diff；OpenAPI 纯 additive | 通过 | §7 git status/diff；PyYAML 校验 |
| V-6 | 既有 `/tasks`、`/tasks/{id}`、事件端点字段/语义不回归 | 通过 | 全量 532 用例 + WB-3c 真库套件 |