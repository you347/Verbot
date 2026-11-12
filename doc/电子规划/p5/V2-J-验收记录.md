# P5 V2-J 验收记录（2026-11-12）

> 范围：V2-J `task_runs` Java 运行态真源（V2 前半）。分支 `feat/runtime-v2-runs-java`，提交 `0502fc0`，合并 `2a3eb7d`（用户批准）。**未 push**。

## 1. 交付

| 文件 | 改动 |
|---|---|
| `task/entity/TaskRun.java` | 新增，映射 `task_runs`（run_id/task_id/attempt_no/state/started_at/ended_at/ended_reason/report_*/heartbeat_at/host） |
| `task/mapper/TaskRunMapper.java` | 新增 `BaseMapper` |
| `task/service/TaskRunService.java` | `startRun`（锁 tasks 行 + active run 拒绝 + attempt_no+1 + dispatched 事件）、`markRunning`、`markEnded`、`recordReport`、`heartbeat`、`findActiveRun`、`sweepStaleRuns` |
| `task/service/TaskRunWatchdog.java` | 每 60s（初始 45s）扫描；默认阈值 90s；不改 `tasks.status` |
| `task/service/TaskServiceImpl.java` | dispatch 先建 run → payload.runId → 先条件写 executing 再调 Python → 失败收口；execute/retry 拒绝 active run |
| `agent/client/dto/TaskExecutePayload.java` | 仅新增 `runId` |
| `callback/dto/CallbackTaskStatusRequest.java` | 仅新增 `runId` |
| `callback/dto/CallbackRunHeartbeatRequest.java` | 新增（heartbeat_at / host 可选） |
| `callback/controller/CallbackController.java` + `CallbackService(+Impl)` | 新增 `PUT /api/v1/callback/tasks/{task_id}/runs/{run_id}/heartbeat`；状态回调按 run_id 投影 running/ended |
| `src/test/**` | 新增 TaskRunServiceTest；更新受构造器影响的三个测试 |

## 2. 验收原始输出

```text
COMPILE_EXIT=0
TaskRunServiceTest: Tests run: 14, Failures: 0, Errors: 0, Skipped: 0
FULL_TEST_EXIT=0（mvn -q test 全量 230/230）

真实库手工（上一轮）：
PUT heartbeat（存在 run） -> HTTP 200
PUT heartbeat（不存在 run）-> HTTP 404
PUT status executing + run_id -> HTTP 200；run: state=running
PUT status done + run_id -> HTTP 200；run: state=ended, ended_reason=completed,
  report_status=done, report_summary=manual ok
task_events: reported, run_ended
清理后 task_runs / task_events = 0 / 0
```

## 3. 偏差与设计说明

1. **失联扫描范围扩展**：任务卡要求扫 `state='running' AND heartbeat_at < NOW()-90s`；实现额外收口「超时 `pending`」与「running 但 `heartbeat_at IS NULL`」（用 `COALESCE(heartbeat_at, started_at, created_at)` 兜底）。原因：`findActiveRun` 把 pending 视为 active，若不扫描会在 `startRun` 提交后崩溃时永久阻塞 execute/retry；NULL 心跳在首次心跳前被杀时也不会命中 SQL 比较。已在 Javadoc 标注为安全扩展。
2. **`execute`/`retry` 事务边界**：V0 基线假设的「外层事务」不成立——`TaskController` 调单参重载，单参内部自调用带 `@Transactional` 的双参重载，Spring 代理不生效。V2-J 因此使用各短事务（`startRun` 独立事务、状态更新与 HTTP 分离），HTTP 不占长事务；失败路径显式 `markEnded(error)` + 任务 error。残留：若进程在 `startRun` 提交后崩溃，会短暂留下 pending run，由 sweep 90s 后收口为 restarted。
3. **`run_started` 并发竞态**：`heartbeat` 与 `markRunning` 同时看到旧 `pending` 时，理论上可能各写一条 `run_started`；未做并发压测，事件表无唯一约束。属已知低概率重复，不影响状态真源。
4. **契约缺口（待补）**：心跳 run 不存在返回 404，但 `contracts/openapi/java-api.yaml` 当时只列 200；用户已批准由 AG-ARCH 开小分支补 404。

## 4. 未实测 / 后续

- 未启动 Python（V2-P 负责把 run_id 带回、30s 心跳）；本轮心跳/状态回调由 curl 模拟。
- 未做真实 `kill -9 Python`（需 V2-P 完成后由 V7 覆盖）。
- `run_started` 并发重复、生产事务代理下的锁行为未做压测。
