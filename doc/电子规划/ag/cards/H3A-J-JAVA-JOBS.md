# H3A-J Java Job 控制面

## 目标

按 `R-Batch3A-规划.md` §3 实现 `harness_jobs` 的 Java 控制面：持久化、claim/fencing/租约/配额、取消状态机、输出游标、事件投影、租约清扫、Task stop 级联。

## 允许修改

- `database/migrations/2026-11-28_harness_jobs.sql`、`..._rollback.sql`
- `database/schema.sql`
- `backend-java/src/main/java/com/verbot/harness/**`
- `backend-java/src/main/resources/application.yml`（只加 `verbot.harness.*`）
- `backend-java/src/test/java/com/verbot/harness/**`
- 必要的小改：`TaskServiceImpl`（仅 stop 级联调用）、`EventRegistry`（仅加事件常量）

## 禁止修改

- `contracts/**`（H3A-C 单写者）
- `ai-python/**`、`frontend/**`
- 不改 `tasks/task_runs` 现有字段语义；不删列、不改类型

## 实现要求

### 1. 迁移

按 §3.1 建表；additive + `IF NOT EXISTS` 幂等；utf8mb4/InnoDB；索引四组；不建外键（跟现有风格）。
同步 `database/schema.sql`。rollback 只删本表，仅人工演练。
迁移需应用到 3307 与 `verbot_test`，记录命令与输出；不得清库。

### 2. 分层

`com.verbot.harness` 下按 `controller/service/entity/mapper/dto` 分层：
- 实体 `@TableName("harness_jobs")`，主键 `job_id`（String，`@TableId(type=INPUT)`）。
- Mapper 用 MyBatis-Plus；复杂 claim/条件更新用 XML 或 `@Update`，确保原子。
- Service 所有状态迁移 `@Transactional`，事件与业务同事务。

### 3. 公共 API（用户 JWT）

- `GET /api/v1/jobs?task_id=&state=&limit=&cursor=`：只查当前用户；`cursor` 不透明（最后一条 `job_id`），按 `created_at DESC, job_id DESC`；limit 1..100 默认 20。
- `GET /api/v1/jobs/{job_id}`：不存在/越权/任务软删统一 404。
- `GET /api/v1/jobs/{job_id}/output`：见 §5。
- `POST /api/v1/jobs/{job_id}/cancel`：见 §4。
- 公共 DTO 不出现 `worker_id/fencing_token/container_name/spool_ref/lease_expires_at`。
- 无 `retry` 端点（3B）。

### 4. 内部 API（X-Internal-Key）

- 创建：校验任务存在且未软删；`user_id/agent_id` 从 `tasks` 行解析；`timeout_seconds` 钳制 `[1, max-timeout]`；按 `idempotency_key` 幂等（重复返回已有 Job，不重复写事件）。
- 列表：`state/limit`，供 Python 轮询 queued。
- claim：事务 + `SELECT ... FOR UPDATE`；同一 worker 重复 claim 返回已有 token；非 queued → 409；配额超限 → 429（全局/单用户/单 run running；单用户 queued）。
- heartbeat：校验 worker+token+租约；更新租约、`container_name`、字节数；返回当前 state。
- result：校验 token；终态幂等；非终态 → 允许转 `succeeded/failed/timed_out/cancelled/cancel_failed/unknown`；写 `finished_at/output_retention_until`。
- 内部 cancel：`confirmed=true → cancelled`；否则 `cancel_failed`；必须 token。
- 所有内部写操作带 fencing；旧 token 写入 409 `STALE_FENCING_TOKEN`。

取消语义：
- queued 用户取消 → 直接 `cancelled`，confirmed=true。
- running 用户取消 → `cancel_requested`，confirmed=false。
- unknown 用户取消 → 409 `JOB_UNKNOWN`。
- 终态重复取消 → 仅 `cancelled` 返回 confirmed=true；其他 409。

租约清扫：`@Scheduled` 每 15s（仅开关开启），`running/cancel_requested` 且租约过期 → `unknown`，清空 `worker_id/fencing_token/lease_expires_at`，写 `job_unknown` 事件；不自动重跑。

Task stop 级联：`TaskServiceImpl.stop` 在现有 Python stop 调用后，调用 `cancelByRun(runId)`；queued→cancelled、running/cancel_requested→cancel_requested。3A 不阻塞 Task 收口（报告写明 3B 收紧）。

### 5. 输出游标

- 根目录从配置解析（`verbot.harness.output.spool-dir`），启动时打印 resolved 路径；不可读/不可写时后台能力 fail-closed（创建 Job 返回 503）。
- 路径只由 `user_id/task_id/job_id/stream` 构造；UUID 与数字校验；禁止 `..`。
- `cursor>=0`，`max_bytes` 1..65536 默认 65536；按字节偏移读；结束偏移回退到 UTF-8 字符边界（最多回退 3 字节）。
- `eof=true` 仅当 Job 终态且 `cursor>=total_bytes`。
- 文件缺失：非终态返回空 chunk；终态且 `output_retention_until` 已过或 `spool_ref` 空 → 410 `OUTPUT_EXPIRED`。
- `total_bytes` 用文件实际长度；返回 `truncated` 取 Job 标志。

### 6. 事件

在 `EventRegistry` 增加 §3.3 的 9 个事件（producer=java；critical/语义键按契约）。用 `EventStore.appendBusinessEvent` 在同事务写；payload 仅 `job_id,state,tool,exit_code,error_code`。

### 7. 配置与测试

- `application.yml` 增加 §3.5 的 `verbot.harness.*`；提供 `@ConfigurationProperties`。
- 测试：
  - 状态机/取消/配额单元测试；
  - RealDb：并发 claim 单赢家、重复 claim 同 worker、旧 token 拒绝、租约过期 unknown、跨用户 404；
  - 输出游标：中文/emoji 边界、max_bytes 上限、410、空 chunk；
  - 事件：`EventRegistryContractTest` 通过；内部 API 契约测试按现有 `MandateInternalContractTest` 模式。
- 运行：`mvn -q -Dtest='Harness*' test`，再跑受影响全量；记录原始输出。
- Java 编译/启动日志不得打印 spool 绝对路径到用户可见响应；日志可打印。

## 报告

`doc/电子规划/ag/report/H3A-J-报告.md`：表/端点/状态机、迁移输出、测试原始输出、未实测、回滚方式。