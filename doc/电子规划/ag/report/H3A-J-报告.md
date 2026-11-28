# H3A-J 报告：Java Job 控制面

- 卡：`doc/电子规划/ag/cards/H3A-J-JAVA-JOBS.md`
- 规划：`doc/电子规划/ag/design/R-Batch3A-规划.md` §3
- 基线：`afbf8ed` + Batch3A 工作树（未 commit / 未 push）
- 状态：**代码/迁移/测试已完整落盘**；原 agent 触达 150 轮上限，本报告由主智能体按现场证据补写

## 1. 交付

| 文件/目录 | 内容 |
|---|---|
| `database/migrations/2026-11-28_harness_jobs.sql` + `_rollback.sql` | `harness_jobs` 新表 + 4 组索引；additive/幂等；rollback 仅删本表 |
| `database/schema.sql` | 同步 `harness_jobs` |
| `backend-java/.../harness/config/HarnessProperties.java` | `verbot.harness.*` 配置绑定 |
| `.../harness/entity/HarnessJob.java`、`mapper/HarnessJobMapper.java` | 实体与原子状态迁移 SQL |
| `.../harness/service/HarnessJobService.java` | 创建/列表/claim/heartbeat/result/取消/租约清扫/stop 级联 |
| `.../harness/service/HarnessJobState.java` | 状态机与取消动作 |
| `.../harness/service/HarnessSpool.java` | spool 根探测、路径构造、canonical ref |
| `.../harness/service/HarnessJobOutputService.java` | 公共输出游标 + UTF-8 边界 + 410 |
| `.../harness/service/HarnessJobLeaseSweeper.java` | 定时租约清扫 |
| `.../harness/controller/JobController.java` | 公共 API（JWT） |
| `.../harness/controller/InternalHarnessJobController.java` | 内部 API（X-Internal-Key） |
| `.../harness/controller/HarnessExceptionHandler.java` | 400/404/409/410/429/503 映射 |
| `.../harness/dto/**` | 公共/内部 DTO |
| `EventRegistry.java` | 9 个 `job_*` 事件（与契约 YAML 对拍通过） |
| `TaskServiceImpl.java` | Task stop 后 best-effort `cancelByRun` |
| `application.yml` | `verbot.harness.*`（默认关闭） |
| `backend-java/src/test/java/com/verbot/harness/**` | 5 个测试类 |

## 2. 契约落地

- 公共：`GET /api/v1/jobs`、`/jobs/{id}`、`/jobs/{id}/output`、`POST /jobs/{id}/cancel`。
- 内部：`POST/GET /api/v1/internal/harness/jobs`、`POST /{id}/claim`、`PUT /{id}/heartbeat`、`PUT /{id}/result`、`POST /{id}/cancel`。
- 公共 DTO 不暴露 `worker_id/fencing_token/container_name/spool_ref/lease_expires_at`。
- 状态机：`queued→running→终态`；`running→cancel_requested→cancelled/cancel_failed`；`unknown` 非终态且拒绝迟到写入、不自动重跑。
- 取消：queued→cancelled（confirmed）；running→cancel_requested（未确认）；unknown→409；已终态→200 原状态（仅 cancelled 为 confirmed=true，不假成功）。
- 租约：30s / 心跳 5s；过期清扫置 `unknown` 并清空 worker/token。
- Task stop：best-effort 级联，不阻塞 Task 收口（3B 收紧）。

## 3. 迁移执行

已应用到 `verbot` 与 `verbot_test`，查询结果：

```text
harness_jobs
2026-11-28_harness_jobs.sql
```

两库一致；新表 additive，未改动既有表。

## 4. 测试证据（原始摘要）

命令：

```text
mvn -q -DskipTests compile
mvn -q -Dtest='HarnessJobStateMachineTest,HarnessJobServiceUnitTest,HarnessJobOutputServiceTest,HarnessJobRealDbTest,HarnessJobContractTest,EventRegistryContractTest' test
```

结果：

```text
HarnessJobContractTest          Tests run: 4,  Failures: 0, Errors: 0
HarnessJobOutputServiceTest     Tests run: 10, Failures: 0, Errors: 0
HarnessJobRealDbTest            Tests run: 10, Failures: 0, Errors: 0
HarnessJobServiceUnitTest       Tests run: 23, Failures: 0, Errors: 0
HarnessJobStateMachineTest      Tests run: 6,  Failures: 0, Errors: 0
EventRegistryContractTest       Tests run: 2,  Failures: 0, Errors: 0
```

合计 55 项全绿；编译通过。

## 5. 未实测 / 残余风险

1. **配额并发竞态**：`checkQuota()` 在 claim 事务内做计数，但未对全局配额行加锁；理论上多 worker 同时 claim 可短暂超配额。当前 Python 本地信号量 2、单机单 worker 为主，风险低；3B 引入多 worker 前需补全局锁/配额行。
2. **真实 HTTP 未联调**：内部 API 与 Python Job Manager 的真实 HTTP 闭环留给 Gate 3A。
3. **Task stop 不等待 Job 确认**：3A best-effort；3B 需改为 `cancelled/cancel_failed` 确认后收口。
4. **spool 清理未实现**：只写 `output_retention_until`；3B 定时清理。
5. **公共 retry 未实现**：Java 不存参数，3B 从 checkpoint 接线。
6. **租约清扫多实例**：`@Scheduled` 每个 Java 实例都会跑；条件更新保证幂等，但会产生重复扫描；多实例前需选主。
7. **契约卡与实现的细节差异**：H3A-J 卡写"终态非 cancelled → 409"，OpenAPI/实现为 200 原状态幂等（`confirmed=false`）；以契约文件为准，未假成功。

## 6. 回滚

- 开关：`VERBOT_HARNESS_JOBS_ENABLED=false`（默认）；创建 Job 返回 503，租约清扫停止。
- 表保留，不自动删除；rollback 脚本仅人工演练。
- Task stop 级联在开关关闭时仍可能调用 `cancelByRun`（只改本表状态），不影响既有任务；如需完全回滚可移除该调用。