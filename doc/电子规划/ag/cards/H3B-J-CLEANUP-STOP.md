# H3B-J Java spool 清理与 stop 观测

## 目标

1. 终态 Job 的 spool 到期清理（删文件/清 `spool_ref`，不删行）；
2. Task stop 级联后最多等待 5s 观察 Job 终态，未确认写入 `stop_error`，不声称安全停止。

## 允许修改

- `backend-java/.../harness/service/HarnessJobService.java`、`HarnessJobOutputService.java`、必要时新增 `HarnessJobCleanupSweeper.java`
- `backend-java/.../harness/config/HarnessProperties.java`
- `backend-java/.../task/service/TaskServiceImpl.java`（仅 stop 级联等待/stop_error）
- `backend-java/src/main/resources/application.yml`（`verbot.harness.*`）
- `backend-java/src/test/java/com/verbot/harness/**`、TaskServiceImpl 相关测试
- 报告 `doc/电子规划/ag/report/H3B-J-报告.md`

## 禁止修改

- 契约、DB 迁移/schema、Python、前端
- 不改 Task 状态机/现有 stop 语义；不把等待失败变成新的 Task 状态

## 实现要求

### 1. spool 清理

- 配置：`verbot.harness.output.cleanup-enabled`（默认 true）、`cleanup-interval-ms`（默认 600000）。
- 仅开关开启时 `@Scheduled`；筛选终态（succeeded/failed/timed_out/cancelled/cancel_failed）且 `output_retention_until < now` 且 `spool_ref != ''`。
- 删除 `{root}/{user_id}/{task_id}/{job_id}/` 下文件（路径严格按 id 构造，拒绝越界）；删除成功后 `spool_ref=''`（保留行/事件）。
- 删除失败只记日志并保留 `spool_ref`，下轮重试；不得删非终态/未到期 Job。
- 输出 API 在 `spool_ref=''` 且终态时返回 410（现有逻辑复核）。
- 测试：临时 spool 目录，终态+到期删除；未到期/非终态不删；越界路径拒绝；410。

### 2. stop 观测

- 配置：`verbot.harness.jobs.stop-wait-seconds` 默认 5。
- `HarnessJobService.awaitRunTerminal(runId, timeout)`：轮询该 run 的非终态 Job；全部终态返回 true；超时 false。
- `TaskServiceImpl.stop`：在 `cancelByRun` 后调用；若未确认，写 `stop_error="harness_jobs_not_confirmed"`（截断到现有字段上限）并日志；**仍按现有 best-effort 收口 Task**，不新增“已安全停止”声明。
- 3B 只做观测；3C 再改为确认后收口。
- 测试：全部终态/超时/无 Job；异常不阻断 stop；`stop_error` 落库。

### 3. 回归

- 现有 `HarnessJob*`、`TaskServiceImpl` 测试；`mvn -q -Dtest='HarnessJob*Test,TaskService*Test' test`。
- 记录原始输出。

## 报告

清理策略、等待语义、测试输出、未实测（真实到期清理/真实 stop 默认关闭）、回滚。