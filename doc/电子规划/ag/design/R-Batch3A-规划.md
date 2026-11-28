# R-Batch3A 规划：Harness Phase 1 前半（Job 控制面地基）

- 日期：2026-11-28
- 基线：master `afbf8ed`（Batch1/2 已提交并推送）
- 输入：`doc/电子规划/ag/design/Agent-Harness-执行面设计.md` §4-§16、`doc/audit_2026-11-27/10-remediation-upgrade-plan.md` §11、`doc/autoagent.md` Phase 0
- 定位：只做 Harness Phase 1 的**可运行垂直切片**；不是 Phase 1 全量，不包含工具账本/重试/自动恢复/前端 Job UI
- 纪律：不 commit/push；DB 迁移 additive + 先备份；共享热文件单写者；每卡报告落 `doc/电子规划/ag/report/`

## 1. 范围

### 1.1 本批交付

| 编号 | 交付 | 验收 |
|---|---|---|
| 3A-C | 契约冻结：`harness_jobs`、公共/内部 API、canonical events、WS、配置键 | 契约测试通过，Java/Python 按同一契约实现 |
| 3A-J | Java Job 控制面：表/实体/服务/API、claim/fencing/租约/配额、取消状态机、输出游标、事件投影、租约清扫 | RealDb 单赢家、旧 token 写入拒绝、取消不假成功 |
| 3A-P1 | Python 流式 Docker runner + 共享 spool + UTF-8 游标工具 | 100MB 输出时 RSS 有界、配额/截断、kill 生效 |
| 3A-P2 | Python Job Manager + `code_exec/shell_exec` `background=true` + WS 提示 | 后台提交立即返回 job_id；心跳/取消/结果闭环 |
| 3A-G | 测试与 Gate：契约、单元、真实后台命令/增量输出/取消/重启 unknown | Gate 3A A-E PASS，原始输出入报告 |

### 1.2 明确不做（留给 3B/后续）

- `tool_executions` / `tool_execution_attempts` 账本与自动重试（H2）。
- 公共 `POST /jobs/{id}/retry`（缺少可重放参数真源；3B 从 checkpoint 接线）。
- 自动恢复、Effect resume、`task_run_recoveries`（H3）。
- 前端 JobStore / JobOutput / 侧栏后台任务（3B）；本批仅冻结 WS 契约。
- 共享 spool 的定时清理任务（3A 只写 `output_retention_until`；3B 清理）。
- 跨 worker 对账/孤儿容器自动清理（3B；3A 用 Java 租约清扫 + `unknown` 兜底）。
- 工具结果缓存 / prompt cache（H4）。

## 2. 架构裁定（3A 生效）

| 编号 | 裁定 | 理由 |
|---|---|---|
| A1 | spool 根为仓库 `.run/harness-spool`，Java/Python 指向同一目录 | 单机本地部署，等价共享卷；路径不可由模型指定 |
| A2 | 公共输出 API 由 Java 直接读 spool 文件，按 `user_id/task_id/job_id` 构造路径 | 与设计"共享 spool"一致；Java 不暴露宿主路径；避免多一跳 |
| A3 | WS 仍由 Python 唯一发出；Java 只写 canonical event | 现有 D3 硬约束；Job Manager 在 Python 进程内，能实时发 |
| A4 | 后台开关关闭时，`background=true` 返回明确失败，不静默改同步 | 设计 §16.3 的"回退同步"会让 900s 命令落 120s 超时，模型无法理解；显式失败让模型改同步重试 |
| A5 | Task stop 级联：Java 将该 run 的非终态 Job 置 `cancel_requested`，不阻塞 Task 收口 | 3A 保持现有 best-effort stop 语义；3B 再做"确认后才收口" |
| A6 | 租约清扫只做 `running/cancel_requested` 过期 → `unknown`，清空 worker/token，不自动重跑 | 旧 worker 迟到写入必须被拒；unknown 交人工/3B 对账 |
| A7 | 后台参数不落 Java，只存 `args_hash + args_preview` | 避免命令/密钥复制进业务表；因此 3A 不提供 retry |
| A8 | 后台超时 900s，硬上限 3600s；同步路径保持 120s | 设计 §4.3；须真实 `docker kill` 后才报 `timed_out` |
| A9 | Java 从 `tasks` 行解析 `user_id/agent_id`，不信任 Python 传入的归属 | 防越权/伪造；任务不存在或软删则拒绝创建 |
| A10 | 3A 不新增前端代码 | 避免与 Batch2.5 前端验证抢文件；WS 契约先冻结 |

## 3. 契约

### 3.1 表 `harness_jobs`

```sql
job_id                 VARCHAR(36) PRIMARY KEY
idempotency_key        CHAR(64) NOT NULL UNIQUE
task_id                BIGINT NOT NULL
run_id                 VARCHAR(64) NULL
agent_id               BIGINT NULL
user_id                BIGINT NOT NULL
tool                   VARCHAR(64) NOT NULL
args_hash              CHAR(64) NOT NULL
args_preview           VARCHAR(512) NOT NULL DEFAULT ''
state                  VARCHAR(24) NOT NULL
attempt_no             INT NOT NULL DEFAULT 0
timeout_seconds        INT NOT NULL DEFAULT 900
container_name         VARCHAR(128) NULL
worker_id              VARCHAR(64) NULL
fencing_token          CHAR(64) NULL
lease_expires_at       DATETIME(3) NULL
exit_code              INT NULL
timed_out              TINYINT(1) NOT NULL DEFAULT 0
cancelled              TINYINT(1) NOT NULL DEFAULT 0
truncated              TINYINT(1) NOT NULL DEFAULT 0
stdout_bytes           BIGINT NOT NULL DEFAULT 0
stderr_bytes           BIGINT NOT NULL DEFAULT 0
spool_ref              VARCHAR(255) NOT NULL DEFAULT ''
error_code             VARCHAR(64) NULL
error_message          VARCHAR(512) NULL
cancel_requested_at    DATETIME(3) NULL
created_at             DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
started_at             DATETIME(3) NULL
finished_at            DATETIME(3) NULL
output_retention_until DATETIME(3) NULL
```

索引：`(task_id, created_at)`、`(state, lease_expires_at)`、`(user_id, state)`、`UNIQUE(idempotency_key)`。

状态：`queued/running/cancel_requested/succeeded/failed/timed_out/cancelled/cancel_failed/unknown`。终态：`succeeded/failed/timed_out/cancelled/cancel_failed`；`unknown` 非终态但禁止自动重跑。

### 3.2 API

公共（用户 JWT；不存在/越权/软删统一 404）：

```text
GET  /api/v1/jobs?task_id=&state=&limit=&cursor=
GET  /api/v1/jobs/{job_id}
GET  /api/v1/jobs/{job_id}/output?stream=stdout|stderr&cursor=0&max_bytes=65536
POST /api/v1/jobs/{job_id}/cancel
```

内部（`X-Internal-Key`）：

```text
POST /api/v1/internal/harness/jobs                 创建（幂等）
GET  /api/v1/internal/harness/jobs?state=&limit=   列表
POST /api/v1/internal/harness/jobs/{job_id}/claim
PUT  /api/v1/internal/harness/jobs/{job_id}/heartbeat
PUT  /api/v1/internal/harness/jobs/{job_id}/result
POST /api/v1/internal/harness/jobs/{job_id}/cancel
```

创建请求：`task_id, run_id, tool, idempotency_key, args_hash, args_preview, timeout_seconds`。
创建响应：`job_id, state, user_id, task_id, run_id, timeout_seconds`；幂等键重复返回已有 Job。
claim 请求：`worker_id`；响应含 `fencing_token, lease_expires_at` 与执行所需字段。
heartbeat 请求：`worker_id, fencing_token, container_name?, stdout_bytes?, stderr_bytes?`；响应 `state, lease_expires_at`。
result 请求：`worker_id, fencing_token, state, exit_code, timed_out, cancelled, truncated, stdout_bytes, stderr_bytes, error_code?, error_message?, spool_ref`。
内部 cancel 请求：`worker_id, fencing_token, confirmed, error_message?`；`confirmed=true → cancelled`，否则 `cancel_failed`。

取消语义：

- `queued` + 用户取消 → 直接 `cancelled`（无容器）。
- `running` + 用户取消 → `cancel_requested`；Python 看到后 kill，再报 `cancelled/cancel_failed`。
- `unknown` + 用户取消 → 409 `JOB_UNKNOWN`，不做假确认。
- 公共响应 `{job_id, state, confirmed}`；只有 `cancelled` 才 `confirmed=true`。

输出游标：

```json
{"job_id":"...","stream":"stdout","chunk":"...","next_cursor":1234,"eof":false,"truncated":false,"total_bytes":12345}
```

- cursor 为字节偏移；Java 不切断 UTF-8 多字节字符（回退到边界）。
- `eof=true` 仅当 Job 终态且 `cursor >= total_bytes`。
- 文件不存在：非终态返回空 chunk；终态且已清理返回 410 `OUTPUT_EXPIRED`。

### 3.3 Canonical events（producer=java）

`job_queued/job_started/job_succeeded/job_failed/job_timed_out/job_cancel_requested/job_cancelled/job_cancel_failed/job_unknown`。
payload 只含 `job_id, state, tool, exit_code?, error_code?`；正文不入事件。
`job_unknown` 的 semantic_key 为 null（可重复发生）；其余为 `job:{job_id}:{state}`。

### 3.4 WS（producer=python）

```text
job_status            {job_id, task_id, state, exit_code?, error_code?, stdout_bytes, stderr_bytes}
job_output_available  {job_id, stream, offset, length, seq, final}
task_status          预留（3A 不发；3B 接线）
```

`job_output_available` 只是提示，HTTP cursor 才是恢复真源。

### 3.5 配置

Java（`application.yml`，前缀 `verbot`）：

```yaml
verbot.harness.jobs.enabled: false
verbot.harness.jobs.lease-seconds: 30
verbot.harness.jobs.heartbeat-seconds: 5
verbot.harness.jobs.default-timeout-seconds: 900
verbot.harness.jobs.max-timeout-seconds: 3600
verbot.harness.jobs.max-concurrent: 8
verbot.harness.jobs.max-concurrent-per-user: 2
verbot.harness.jobs.max-concurrent-per-run: 2
verbot.harness.jobs.max-queued-per-user: 20
verbot.harness.output.spool-dir: ../.run/harness-spool
verbot.harness.output.max-bytes-per-stream: 10485760
verbot.harness.output.max-bytes-per-job: 20971520
verbot.harness.output.max-api-bytes: 65536
verbot.harness.output.retention-hours: 24
```

Python（无 env 前缀，字段名即 env 名）：

```text
HARNESS_JOBS_ENABLED=false
HARNESS_SPOOL_DIR=../.run/harness-spool
HARNESS_JOB_MAX_CONCURRENT=2
HARNESS_HEARTBEAT_SECONDS=5
HARNESS_OUTPUT_MAX_BYTES_PER_STREAM=10485760
HARNESS_OUTPUT_MAX_BYTES_PER_JOB=20971520
HARNESS_OUTPUT_MAX_API_BYTES=65536
HARNESS_OUTPUT_RETENTION_HOURS=24
HARNESS_BACKGROUND_DEFAULT_TIMEOUT_SECONDS=900
HARNESS_BACKGROUND_MAX_TIMEOUT_SECONDS=3600
```

### 3.6 幂等键

```text
sha256(user_id | task_id | run_id | tool_call_id | tool | canonical_args_hash)
```

`canonical_args_hash` 用 `json.dumps(sorted, ensure_ascii=False, separators=(",",":"))`。
`tool_call_id` 由 orchestrator 在调用 handler 前放入 contextvar；缺失时后台提交失败 `background_context_missing`。

### 3.7 spool 布局

```text
{spool_root}/{user_id}/{task_id}/{job_id}/stdout.log
{spool_root}/{user_id}/{task_id}/{job_id}/stderr.log
{spool_root}/{user_id}/{task_id}/{job_id}/meta.json
```

Java 只按数字 id + UUID 构造路径；不信任 `spool_ref` 作为任意路径。spool 不可写时后台提交 fail-closed。

## 4. 泳道与卡

```text
Wave 0（并行）：
  H3A-C 契约（contracts/**，单写者）
  H3A-J Java（database/** + backend-java/**，单写者）
  H3A-P1 Python runner/spool（sandbox/runner.py + app/jobs/spool.py，单写者）
  B25-02 R-12 resume mandate（orchestrator.py，先行单写者）
  B25-03 权限 enforce 覆盖（safety/permission_policy.py）

Wave 1（H3A-P1 + B25-02 完成后）：
  H3A-P2 Job Manager + background 工具（config/main/exec_tools/registry/orchestrator 小改）

Wave 2：
  H3A-G 契约/单元/Gate E2E
  B25-01 真 E2E（R-09/10/11/13/14）
  B25-04 前端真实交互（权限弹窗/证据卡）

尾：
  全量 CI、Gate 3A/2.5、验收总结与审查文件
```

## 5. Gate 3A

- A 契约：`EventRegistryContractTest`、OpenAPI 内部契约测试、Python WS 枚举测试通过。
- B Java：单赢家 claim、租约过期 unknown、旧 fencing 写入 403/409、queued/running 取消语义、UUID 游标边界、跨用户 404。
- C Python：stream reader 配额/截断、spool 不可用 fail-closed、UTF-8 游标、background 开关关闭显式失败、同步路径回归。
- D 真实 E2E：后台命令提交 → 增量输出 → 成功；长命令取消 → 5s 内 `cancelled` 且容器消失；kill 失败 → `cancel_failed`；Python 重启 → 30s 内 Java 置 `unknown`。
- E CI：`scripts/ci.ps1 -Fast` + 受影响全量套件；迁移同时应用到 3307 与 `verbot_test`。

## 6. 风险与回滚

| 风险 | 缓解 |
|---|---|
| spool 路径 Java/Python 不一致 | 启动日志打印 resolved 路径；E2E 校验；不可用 fail-closed |
| 后台命令绕过审批 | 仍走工具门禁/审批后才进 handler；Java 只创建 Job，不执行 |
| 租约误判 | 心跳 5s / 租约 30s；unknown 不自动重跑 |
| 取消假成功 | 只有 kill 确认后才 `cancelled`；否则 `cancel_failed` |
| Task stop 遗留 Job | 3A 级联置 `cancel_requested`；3B 收紧为确认后收口 |
| 旧 worker 迟到写入 | fencing 条件更新 + 过期清空 token |
| 输出磁盘打满 | 单流/单 Job 配额 + `truncated`；3B 定时清理 |
| 与 Batch2.5 抢文件 | 热文件单写者 + 波次顺序；B25-02 先行，H3A-P2 后接 |

回滚：Java/Python 开关置 false；新表保留；后台请求显式失败；同步路径不受影响。