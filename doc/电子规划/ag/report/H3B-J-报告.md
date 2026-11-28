# H3B-J 报告：spool 清理 + stop 观测

- 卡：`doc/电子规划/ag/cards/H3B-J-CLEANUP-STOP.md`
- 规划：`doc/电子规划/ag/design/R-Batch3B-规划.md`（B3B-4 / B3B-5）
- 基线：`afbf8ed` + Batch3A/2.5 工作树（未 commit / 未 push）
- 状态：Java/application.yml/测试已落盘；8082 未重启，真实 HTTP/浏览器未实测
- 范围：只改卡允许的 Java、`application.yml`、测试与本报；未改契约、DB 迁移/schema、Python、前端

## 1. 交付

| 文件 | 内容 |
|---|---|
| `backend-java/.../harness/service/HarnessJobService.java` | `cleanupExpiredSpools()`、`deleteJobSpoolDir()`、`awaitRunTerminal(runId[, timeout])` |
| `backend-java/.../harness/service/HarnessJobCleanupSweeper.java`（新增） | 到期清理 `@Scheduled`，受 `cleanup-enabled` 条件装配 |
| `backend-java/.../harness/service/HarnessJobOutputService.java` | 终态 + `spool_ref=''` 统一 410（含残留文件） |
| `backend-java/.../harness/mapper/HarnessJobMapper.java` | 清理候选查询、清空 `spool_ref`、run 非终态计数 |
| `backend-java/.../harness/config/HarnessProperties.java` | `jobs.stop-wait-seconds`、`output.cleanup-enabled/cleanup-interval-ms` |
| `backend-java/.../task/service/TaskServiceImpl.java` | stop 级联后最多等 5s；未确认合并写 `stop_error`，Task 收口不变 |
| `backend-java/src/main/resources/application.yml` | 新增 3 个配置键（含 env 覆盖） |
| 测试 | `HarnessJobCleanupTest`（新增）、`HarnessJobRealDbTest`、`HarnessJobServiceUnitTest`、`HarnessJobOutputServiceTest`、`TaskStopConfirmationTest` 增补 |

## 2. spool 到期清理策略

### 2.1 候选与流程

- SQL 只选：`state IN ('succeeded','failed','timed_out','cancelled','cancel_failed')`
  且 `output_retention_until IS NOT NULL AND output_retention_until < now`
  且 `spool_ref <> ''`；按 `output_retention_until ASC` 每轮最多 200 条。
- Service 逐条**防御性复核**（终态/到期/ref 非空），再做文件删除；不把非终态或未到期
  Job 交给删除路径。
- 目录不存在视为「已清理」（幂等）：直接清空 `spool_ref`，不报错。
- 删除成功且 `clearSpoolRef` 条件更新命中后计数；只清 `spool_ref`，**不删 Job 行/事件**。
- `unknown` 不是终态，永不进入清理候选。

### 2.2 路径安全

- 目录只由 DB 行内 `user_id`（正整数）、`task_id`（正整数）、`job_id`（UUID）经
  `HarnessSpool.jobDir()` 构造，不接受任何外部路径。
- 删除前要求 `spool_ref` 与 `{user_id}/{task_id}/{job_id}` 严格等值；再校验 resolved
  绝对路径位于 spool 根之下且不等于根。
- `walkFileTree` 默认不跟随符号链接；Job 路径若为普通文件/符号链接则拒绝删除并保留
  `spool_ref`；只删除 Job 目录及其内容，不删 `user_id/task_id` 父目录。

### 2.3 失败与 410

- 删除异常/路径非法：只记日志，保留 `spool_ref`，下一轮仍命中候选自然重试；单条失败
  不影响同轮其它 Job。
- 多实例并发清理：文件删除幂等；`clearSpoolRef` 带旧值条件，只有一个实例更新成功。
- 输出 API：终态且 `spool_ref` 为空时直接 410 `OUTPUT_EXPIRED`，即使磁盘还有残留文件
  也不再可读；终态 + 保留期已过且文件缺失同样 410。

### 2.4 配置

```yaml
verbot.harness.output.cleanup-enabled: ${VERBOT_HARNESS_OUTPUT_CLEANUP_ENABLED:true}
verbot.harness.output.cleanup-interval-ms: ${VERBOT_HARNESS_OUTPUT_CLEANUP_INTERVAL_MS:600000}
```

`cleanup-enabled=false` 时不注册清理 Bean（`@ConditionalOnProperty`），Service 内也有
二次开关守卫；清理间隔同时作为首轮延迟。

## 3. stop 观测策略

- 配置：`verbot.harness.jobs.stop-wait-seconds`（默认 5，env
  `VERBOT_HARNESS_JOBS_STOP_WAIT_SECONDS`）。
- `HarnessJobService.awaitRunTerminal(runId, timeout)`：每 200ms 统计该 run 下
  `state NOT IN (5 个终态)` 的 Job 数；为 0 返回 true，超时/线程中断返回 false。
  `unknown` 计入未确认（不是终态，不能声称安全停止）。
- `TaskServiceImpl.stop`：`cancelByRun` 后调用 `awaitRunTerminal(runId)`（最多 5s）；
  false 时把 `harness_jobs_not_confirmed` 写入 `stop_error`（与 Python 错误合并后按
  255 字截断），随后仍按既有 best-effort 路径 `cancelTaskWithStop` 收口 Task。
- 不新增 Task 状态、不改变 `stop_confirmed_at` 语义（Python 确认仍独立）；Job 未确认时
  message 改为「已停止执行，后台任务未确认结束」，不声称安全停止。
- 异常安全：等待抛错按未确认处理；纯单测未注入 `harnessJobService`/无 active run 时
  视为确认，既有 stop 行为不变。

## 4. 测试证据

命令（卡命令的超集，额外包含 stop 用例类）：

```text
cd backend-java
mvn -q -Dtest='HarnessJob*Test,TaskService*Test,TaskStopConfirmationTest' test
```

原始输出：`backend-java/mvn-test-h3bj.log`（GBK 控制台日志，中文可能乱码；判定以
surefire 报告为准）。分项原始报告：`backend-java/target/surefire-reports/*.txt`。

```text
HarnessJobContractTest          Tests run: 4,  Failures: 0, Errors: 0, Skipped: 0
HarnessJobCleanupTest           Tests run: 7,  Failures: 0, Errors: 0, Skipped: 0
HarnessJobOutputServiceTest     Tests run: 11, Failures: 0, Errors: 0, Skipped: 0
HarnessJobRealDbTest            Tests run: 12, Failures: 0, Errors: 0, Skipped: 0
HarnessJobServiceUnitTest       Tests run: 25, Failures: 0, Errors: 0, Skipped: 0
HarnessJobStateMachineTest      Tests run: 6,  Failures: 0, Errors: 0, Skipped: 0
TaskStopConfirmationTest        Tests run: 9,  Failures: 0, Errors: 0, Skipped: 0
TaskServiceImplTest             Tests run: 76, Failures: 0, Errors: 0, Skipped: 0
```

合计 150 项，0 失败/0 错误/0 跳过；`mvn -q -DskipTests compile` 通过。`HarnessJobRealDbTest`
实际连接 `verbot_test` 执行（12 项、约 3.8s，未触发 assumption skip），覆盖：真实到期清理
（只清 1 条终态+到期，未到期/运行中保留）、Job 行保留与 `spool_ref` 清空、清理后输出读
410、`awaitRunTerminal` 无 Job/超时/终态/unknown 场景。

新增/关键用例：

- `HarnessJobCleanupTest`：临时 spool 下删除嵌套文件、未到期/非终态/空 ref 不删、
  非标准 ref 与非法 job_id 拒绝、目录缺失幂等清 ref、Job 路径非目录拒绝、开关关闭不查库。
- `TaskStopConfirmationTest`：等待 false → `stop_error=harness_jobs_not_confirmed`；
  等待抛错 → 同样落库且 stop 正常收口；Python 失败 + Job 未确认 → 两段错误合并；
  全部终态 → 不写 `stop_error` 且 `cancelByRun`/等待均被调用。

## 5. 未实测 / 残余风险

1. **定时触发未实跑**：未等到 10 分钟首个调度周期，也未用真实保留期（24h）跑完整
   「结果落库 → 到期 → 调度删除」链路；RealDb 用改写 `output_retention_until` 模拟到期。
2. **真实 stop 未联调**：8082 未重启，`harness.jobs.enabled` 默认 false；未做浏览器/HTTP
   stop + 后台 Job 运行中的真实 5s 等待；证据为单测/RealDb。
3. **删除失败重试**：单测用「Job 路径是普通文件」模拟拒绝；未模拟 Windows 文件占用/
   共享冲突导致的 `IOException`（代码路径会保留 `spool_ref` 并下轮重试）。
4. **多实例并发清理**：未起两个实例同时扫；逻辑依赖目录删除幂等 + 条件 UPDATE，未实测。
5. **全量回归未跑**：只跑卡指定范围；未跑全量 CI。
6. **空父目录不回收**：清理后 `user_id/task_id` 目录保留（避免误删跨 Job 共享目录）。
7. **unknown 永不清理**：按状态机定义非终态，等待与清理都按未确认处理；人工/后续对账。

## 6. 回滚

- 清理：`VERBOT_HARNESS_OUTPUT_CLEANUP_ENABLED=false`（或 yml 置 false）即不注册调度、
  Service 直接返回；已删除的 spool 文件不可恢复，Job 行/事件保留。完全回滚可删除
  `HarnessJobCleanupSweeper.java` 并还原 `HarnessJobService` 的清理方法与 Mapper 查询。
- stop 观测：还原 `TaskServiceImpl.stop` 中 await/`stop_error` 合并块与
  `awaitHarnessJobsBestEffort`，并移除 `HarnessProperties.stop-wait-seconds` / yml 键；
  仅把 `stop-wait-seconds` 设为 0 只会把等待缩到一次检查，仍可能在有非终态 Job 时写
  `stop_error`，不视为完整回滚。
- 无 DB 迁移/schema/契约变更；`harness_jobs` 数据与事件不受回滚影响。