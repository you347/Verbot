# WB-3b 报告 · AG-6 事件日志 Java canonical 实现

> 卡面：`doc/电子规划/ag/cards/WB-3-EVENTLOG-IMPL.md`（WB-3b）
> 决策：`doc/电子规划/ag/report/WB-3a-决策包.md` D1-D9（2026-11-22 已签字，按建议）
> 设计：`doc/电子规划/ag/design/AG-6-事件日志与投影.md` §3.4/§4/§9/§10
> 工作区：`Verbot-worktrees/wb3b`，分支 `feat/wb3b-eventlog`，基线 `8d94715`
> 日期：2026-11-22
> 状态：**代码/契约/迁移已交付；主控已于 2026-11-22 21:49 在 3307 应用 additive 迁移并校验（§2.4），21:51 重启 Java 并完成真后端 E2E（§7.5）；realDb 63 条仍主动跳过；已由主控合并提交 `043d1ef`**。

---

## 0. 结论摘要

1. **DDL/迁移（优先级 1，已交付并由主控应用）**：`task_events` additive 9 列 + `task_event_streams` + 两个唯一键；`database/schema.sql` 同步（表数量 32→33）；Python 契约测试已同步。**实库证据见 §2.4**。
2. **契约与事件内核（优先级 2，已实现）**：`contracts/events/canonical-events.yaml`（41 个事件类型）；Java `event/**`（`EventRegistry`/`EventStore`/`EventIngestService`/`EventExportService`）；`POST /api/v1/callback/events`（DTO/Controller/契约）；event_id 幂等、stream_seq 行锁单调、16KB/256KB/64 条上限、关键事件单批单事务、best_effort 显式且只允许非关键。
3. **业务事件同事务（优先级 3，已实现）**：`TaskRunService`/`TaskMandateService`/`TaskDispatchLimiter`/`CallbackServiceImpl` 全部改经 `EventStore` 写 canonical envelope，**既有 event_type 字符串与扫描器 SQL 零改动**；`TaskDispatchQueueScanner` 文件未触碰。
4. **D6（已实现仓库默认）**：`application.yml` `write-user-message` 默认 `true`；普通 user 消息由 Java 写并同事务写 `message_user_submitted`（引用 `message_id`）；steer 双写边界为静态核对（详见 §5）。
5. **D7（Java 侧能力已交付）**：`POST /api/v1/callback/clarify/messages` + `ClarifyLogService` 把 clarify 卡/答案落 `conversation_logs`（card→assistant+`metadata.clarify`；answer→user+`metadata.clarify_resume`），返回 `message_id` 供 WB-3d 事件引用；**Python emit 未接（WB-3d）**。
6. **测试**：Java 单测全绿（296 run / 0 fail / 63 skipped=realDb）；Python 契约 14 passed；**真后端 E2E 已补**（task 10714171308：11 条 canonical 事件、D6 user/assistant、回调幂等/超限；§7.5）。**realDb 63 条仍未跑**。

---

## 1. 文件清单（全部在白名单内）

### 1.1 新增

| 文件 | 说明 |
|---|---|
| `database/migrations/2026-11-22_agent_event_log.sql` | additive 迁移（9 列 + 计数器表 + 2 唯一键） |
| `database/migrations/2026-11-22_agent_event_log_rollback.sql` | 仅演练库物理回滚（生产逻辑回滚优先） |
| `contracts/events/canonical-events.yaml` | 事件 registry（name/producer/critical/status/semantic_key/payload_required/sensitivity） |
| `backend-java/src/main/java/com/verbot/event/service/EventRegistry.java` | 常量目录 + 关键级别（与 YAML 对拍） |
| `backend-java/src/main/java/com/verbot/event/service/EventStore.java` | envelope 写入、tasks 反查归属、stream_seq 行锁、event_id 幂等、逻辑回滚开关 |
| `backend-java/src/main/java/com/verbot/event/service/EventIngestService.java` | 批量校验/事务/幂等/上限/fail-closed/best_effort |
| `backend-java/src/main/java/com/verbot/event/service/EventExportService.java` | D3 离线 JSONL 导出器骨架（task/session） |
| `backend-java/src/main/java/com/verbot/event/controller/EventCallbackController.java` | `POST /api/v1/callback/events` |
| `backend-java/src/main/java/com/verbot/event/dto/CallbackEventItem.java` | 单事件 DTO |
| `backend-java/src/main/java/com/verbot/event/dto/CallbackEventBatchRequest.java` | 批量请求 DTO |
| `backend-java/src/main/java/com/verbot/event/dto/CallbackEventBatchResponse.java` | 批量响应 DTO |
| `backend-java/src/main/java/com/verbot/callback/service/ClarifyLogService.java` | D7 clarify 卡/答案 → conversation_logs |
| `backend-java/src/main/java/com/verbot/callback/controller/ClarifyCallbackController.java` | `POST /api/v1/callback/clarify/messages` |
| `backend-java/src/main/java/com/verbot/callback/dto/CallbackClarifyMessageRequest.java` | D7 请求 DTO |
| `backend-java/src/main/java/com/verbot/callback/dto/CallbackClarifyMessageResponse.java` | D7 响应 DTO（message_id/role/duplicate） |
| `backend-java/src/test/java/com/verbot/event/service/EventRegistryContractTest.java` | YAML↔Java 对拍、非关键集合 |
| `backend-java/src/test/java/com/verbot/event/service/EventStoreTest.java` | event_id/seq/幂等/逻辑回滚 |
| `backend-java/src/test/java/com/verbot/event/service/EventIngestServiceTest.java` | 批次校验/16KB/64 条/critical 回滚/best_effort |
| `backend-java/src/test/java/com/verbot/event/service/EventExportServiceTest.java` | JSONL 格式/导出 |
| `backend-java/src/test/java/com/verbot/callback/service/ClarifyLogServiceTest.java` | D7 card/answer/幂等/校验 |

### 1.2 修改

| 文件 | 改动 |
|---|---|
| `database/schema.sql` | `task_events` +9 列 +2 唯一键、`event_type` 注释纠偏；新增 `task_event_streams`；增量合计注释（共 33 张表） |
| `contracts/openapi/java-api.yaml` | 新增 `POST /api/v1/callback/events`、`POST /api/v1/callback/clarify/messages` 及 schema；ws/events.md、python-internal.yaml 零改动 |
| `backend-java/src/main/resources/application.yml` | `session.write-user-message` 默认 true；新增 `eventlog.write.envelope` 逻辑回滚开关 |
| `backend-java/src/main/java/com/verbot/task/service/TaskRunService.java` | `writeEvent` → `EventStore`；`recordReport` 增加 requestId 重载；event_type 不变 |
| `backend-java/src/main/java/com/verbot/task/service/TaskMandateService.java` | `writeEvent` → `EventStore`；created 用稳定 semantic_key，mandate_* 不生成 event_id |
| `backend-java/src/main/java/com/verbot/task/service/TaskDispatchLimiter.java` | `slot_reclaimed` → `EventStore`，与 DELETE 同事务 |
| `backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java` | report_rejected/plan_requested/task_step_*/message_*/artifact_created/notification_sent/cost_summarized/tool_result_recorded/reported 同事务落库 |
| `backend-java/src/main/java/com/verbot/session/service/SessionMessageServiceImpl.java` | user 消息写入后同事务写 `message_user_submitted`（引用 message_id/长度/哈希） |
| `ai-python/tests/test_session_contract.py` | 表数量 32→33，新增 `task_event_streams` 断言 |
| 既有 Java 测试（10 个文件） | 适配新构造参数；`TaskRunServiceTest`/`TaskMandateServiceTest` 的事件断言改为 `EventStore`；`SessionMessageServiceImplTest` 增加 D6 事件断言 |

**未触碰**：`contracts/ws/events.md`、`ai-python/app/**`、前端、SE-5/6/7 逻辑、权限/通知语义、`TaskDispatchQueueScanner`、共享 MySQL。

---

## 2. DDL / 迁移（脚本已交付；主控已应用）

### 2.1 内容（`database/migrations/2026-11-22_agent_event_log.sql`）

1. `task_events` ADD COLUMN（全部可空/有默认，旧 5 列 INSERT 仍工作）：
   `event_id VARCHAR(64)`、`stream_id VARCHAR(96)`、`stream_seq BIGINT`、`session_id VARCHAR(64)`、`user_id BIGINT UNSIGNED`、`agent_id BIGINT UNSIGNED`、`correlation_id VARCHAR(64)`、`schema_version SMALLINT NOT NULL DEFAULT 0`、`occurred_at DATETIME(3)`。
2. `CREATE TABLE IF NOT EXISTS task_event_streams (stream_id PK, next_seq, updated_at)`。
3. `ADD UNIQUE KEY uk_task_events_event_id (event_id)`、`ADD UNIQUE KEY uk_task_events_stream_seq (stream_id, stream_seq)`。
4. **不做**：`MODIFY event_type`（保持 VARCHAR(32)）、新列 NOT NULL 化、历史回填/UPDATE/DELETE、分区、触发器、物理外键、删除既有索引；`idx_task_events_task` 原样保留。
5. 可选索引 `idx_task_events_session` / `idx_task_events_task_type_id` **未创建**（脚本内注释保留，等 EXPLAIN/压测证据）。

### 2.2 应用步骤（主控执行）

1. 演练库备份：`mysqldump … verbot task_events > backup_task_events.sql`；记录基线：
   `SELECT COUNT(*) FROM task_events;`、`SHOW INDEX FROM task_events;`、对 `TaskDispatchQueueScanner.SCAN_SQL` 跑 `EXPLAIN`。
2. 执行 `2026-11-22_agent_event_log.sql`（**勿重复执行**：MySQL 8 不支持 `ADD COLUMN IF NOT EXISTS`，重复会报 1060/1061，属预期保护）。
3. 校验：新列/唯一键存在；`SELECT COUNT(*) FROM task_events WHERE event_id IS NOT NULL;` 应为 0；`task_event_streams` 为空表；扫描器 `EXPLAIN` 与基线一致。
4. 部署 Java（或先以 `VERBOT_EVENTLOG_WRITE_ENVELOPE=false` 跑旧写行为，再切 true）。
5. **顺序硬约束**：迁移先于新代码；否则 `EventStore` 的 envelope INSERT 会因缺列失败（关键事件 fail-closed 会让业务回滚）。

### 2.4 主控执行记录（2026-11-22 21:49）

- 备份：`mysqldump --single-transaction verbot task_events` → `.run/backup/task_events_before_wb3b.sql`（本机 gitignored，24KB）。
- 迁移前：`task_events` **184 行**；索引 `PRIMARY`、`idx_task_events_task(task_id, created_at)`。
- 执行：`docker exec -i verbot-mysql mysql -uroot -pverbot123 verbot < 2026-11-22_agent_event_log.sql`，退出码 0（仅 password 命令行 warning）。
- 迁移后：行数仍 **184**；`schema_version=0` 的 legacy 行 **184**；`task_event_streams` **0 行**；旧索引保留；新增 `uk_task_events_event_id(event_id)`、`uk_task_events_stream_seq(stream_id, stream_seq)`；9 个新列存在（`event_id ... occurred_at`）。
- 未做：Java 重启、realDb、HTTP/真后端事件验收、`EXPLAIN` 前后对比。相应验收仍按 §8 未实测处理。

### 2.3 回滚

- **逻辑回滚（生产首选）**：`VERBOT_EVENTLOG_WRITE_ENVELOPE=false` → `EventStore.append` 回到旧 5 列 INSERT，扫描器/旧读路径完全不变；`/api/v1/callback/events` 返回 50001 拒绝。或回退 Java 版本；保留新增列/表。
- **物理回滚（仅演练库）**：`2026-11-22_agent_event_log_rollback.sql`；执行前必须确认 `SELECT COUNT(*) FROM task_events WHERE schema_version >= 1` 与 `task_event_streams` 均为 0。
- **D6 回滚**：`VERBOT_SESSION_WRITE_USER_MESSAGE=false`，已写行保留。
- **D7 回滚**：停用 clarify 回调调用（WB-3d 侧开关）；已写行保留。

---

## 3. 契约与事件内核

### 3.1 Registry（D9）

- `contracts/events/canonical-events.yaml`：41 个类型（11 个 legacy + 9 个 Java 新业务事件 + 21 个 Python planned），字段：`producer/critical/status/semantic_key/payload_required/sensitivity`。
- `EventRegistry` 常量复刻；`EventRegistryContractTest` 解析 YAML 逐条对拍（name/producer/critical/status/semantic_key/payload_required/sensitivity），运行时不在线解析 YAML。
- 关键事件集合（critical=true）= 除 `session_opened`/`notification_sent`/`cost_summarized`/`message_ws_only` 之外全部；未登记类型 `isCritical=true`（fail-closed）。

### 3.2 `POST /api/v1/callback/events`

请求：`{mode: critical|best_effort, events:[{event_id?, semantic_key?, event_type, schema_version?, task_id, run_id?, correlation_id?, actor?, occurred_at?, payload?}]}`；响应：`{mode, accepted, duplicates, rejected, events:[{event_id,event_type,stream_id,stream_seq,status,error?}]}`。

实现口径：

| 项 | 行为 |
|---|---|
| event_id | 有则用；无则 `evt-<sha256(producer|event_type|semantic_key) 前 32hex>`；格式 `^evt-[0-9a-f]{32}$`；批内重复直接 400 |
| stream_id | Java 按 task 反查 tasks 推导：`session:{session_id}`，无会话退化 `task:{task_id}`；**不接受回调自报** session/user/agent |
| stream_seq | `task_event_streams` `SELECT … FOR UPDATE` 分配；首行竞态 INSERT+重读；允许不连续（重复事件会占号不落行） |
| 幂等 | `(event_id)` 唯一键；冲突捕获后读回已有 `(stream_id,seq)`，返回 `duplicate`，**不回滚事务**；payload 差异只记日志、保留首条（未做 `system_logs` 告警） |
| 上限 | 单批 ≤64 条；单事件 payload ≤16384 字节；整批 ≤262144 字节；超限 400，不截断 |
| schema_version | 仅接受 1（缺省=1）；未知主版本 400 |
| critical（缺省） | 单批单事务、全有或全无；校验/写入失败 → 4xx/5xx 整批回滚 |
| best_effort | 显式开启；逐事件独立事务；只允许非关键类型（含关键直接 400）；200 + accepted/duplicates/rejected |
| 归属 | task 不存在 → 400；user_id/agent_id/session_id 由 tasks 反查写入 |
| 失败隔离 | 事件失败只影响回调（Effect 重试），不改 Python 工具循环（Java 侧实现边界） |

### 3.3 业务事件同事务

- `TaskRunService`：`dispatched/run_started/run_ended` 按 run 生成稳定 event_id；`reported` 按 `callback:task_status:{request_id}`（`recordReport` 新增 requestId 重载）；`queued` 可重复发生，不生成 event_id（保留每次排队一行，扫描器语义不变）。
- `TaskMandateService`：`created` 用 `task:{id}:created`；`mandate_revoked/reissued/revoked_converged` 不生成 event_id（可重复发生），envelope/seq 照写。
- `TaskDispatchLimiter`：`slot_reclaimed` 与 `DELETE task_slots` 同一 `TransactionTemplate` 事务。
- `CallbackServiceImpl`：`report_rejected`、`plan_requested`、`task_step_started/finished`、`message_user_submitted/assistant_committed`、`artifact_created`、`notification_sent`、`cost_summarized`、`tool_result_recorded`、`reported`（终态/无 run）均与业务写同事务。
- **扫描器**：SQL/索引/event_type 字符串零改动；`TaskDispatchQueueScanner.java` 未修改。

### 3.4 D3 导出器骨架

`EventExportService.exportTask(taskId, Writer)` / `exportSession(sessionId, Writer)`：只导 `schema_version>=1 AND stream_seq IS NOT NULL` 的 canonical 行，JSONL 字段 `task_id/session_id/stream_id/seq/type/schema_version/event_id/actor/run_id/correlation_id/occurred_at/created_at/payload`；无 HTTP 端点、无 CLI 入口，未接 `product_eval`（WB-3c/P8）。

---

## 4. D6 · 用户消息落库

- `application.yml`：`verbot.session.write-user-message: ${VERBOT_SESSION_WRITE_USER_MESSAGE:true}`（仓库默认 true，注释更新）。
- `SessionMessageServiceImpl`：开关 true 时写 `conversation_logs`（既有逻辑）并同事务写 `message_user_submitted`：
  - `message_id`、`content_chars`、`content_sha256`、`content_origin=conversation_log`、`input_type`、`command_mode`；
  - `message_count +1` 只在真写消息行时（既有口径）。
  - 开关 false（回滚）：仍写事件，`message_id=null`、`content_origin=task_input_text`、无 event_id。
- **双写边界（静态核对）**：
  - 普通 user：Java `SessionMessageServiceImpl.send` 单写；Python 只回传 assistant（`orchestrator.py:823-827` 既有注释）。
  - steer user：走 `TaskSteerService`（只转发 `/steer`，不写 `conversation_logs`）；Python 回传 `role=user + metadata.steered` 由 `CallbackServiceImpl.callbackConversation` 单写，并写 `message_user_submitted`（`content_origin=callback_steered`）。
  - 两条路径互不重叠，未发现双写；**未做真后端运行时复现**（见 §7）。
- **已知边界**：`replyInput` 遇 Python 404 降级新开任务时，user 消息的 `task_id` 会被改到新任务，而 `message_user_submitted` 事件仍挂在原任务上（事件不可改）。属罕见降级路径，WB-3c 投影对账时可能表现为 `message_id` 跨任务引用，建议届时标记 `evidence_gap`。

---

## 5. D7 · clarify Q&A 落库（Java 侧）

- 端点：`POST /api/v1/callback/clarify/messages`（X-Internal-Key）；服务 `ClarifyLogService`。
- 映射：`kind=card` → assistant + `metadata.clarify{card_id,round}`；`kind=answer` → user + `metadata.clarify_resume{card_id,decision_kind,resume_token_hash,slot_keys,assumption_note}`；`metadata.callback_request_id` 用于重复回查。
- 幂等：`request_id` 走 `callback_dedup(op=clarify_message)`；重复返回首次 `message_id`（`duplicate=true`）。`callback_dedup.request_id` 为 CHAR(36)，故 **request_id ≤36 字符**（更长直接 400）。
- 响应：`{message_id, session_id, role, duplicate}`；**canonical 事件（clarify_requested/clarify_resumed）由 Python 在 WB-3d 上报**，只引用该 `message_id`，Java 不重复发。
- 落库会 `message_count+1`；`conversation_logs` 行数变化对 SE-6F 前端“WS 卡 + 持久化消息”去重的影响**未验证**（SE-0 前置门禁未关闭）→ 不得声称 P2/P5 已闭合。
- **Python emit 未接**：`ai-python/app/**` 未改；WB-3d 需在 `clarify.py:_emit` 与 resume 路径调用本端点并上报事件。

---

## 6. 契约同步

- `test_session_contract.py`：表数量 32→33，必需表新增 `task_event_streams`；其余断言未动。
- `contracts/ws/events.md`、`ai-python/app/schemas/ws_events.py`：**零改动**。
- `contracts/openapi/python-internal.yaml`：**零改动**（D3-A）。
- `contracts/openapi/java-api.yaml`：新增 2 个 callback 端点 + 6 个 schema；YAML 已用 `yaml.safe_load` 解析通过（paths=86）。

---

## 7. 测试（原始输出摘要）

环境：`JAVA_HOME=D:\JDK21`、`D:/apache-maven-3.9.16/bin/mvn.cmd`；**所有 Java 测试均设 `MYSQL_PORT=1`**，使 realDb 测试在 `@BeforeAll` 连接失败后 `assumeTrue` 跳过——**未连接 3307、未写共享库**。

### 7.1 编译

```
mvn -q -DskipTests compile        → 成功（无输出）
mvn -q -DskipTests test-compile   → 成功（无输出）
```

### 7.2 Java 单测（最终一轮）

```
mvn -Dtest='EventStoreTest,EventIngestServiceTest,EventRegistryContractTest,EventExportServiceTest,
ClarifyLogServiceTest,CallbackServiceImplTest,CallbackToolLedgerTest,SessionMessageServiceImplTest,
TaskRunServiceTest,TaskMandateServiceTest,TaskDispatchLimiterTest,TaskDeleteRunTest,
TaskRevokeConvergenceTest,TaskSuperviseSlotTest,TaskSuperviseSupersedeTest,TaskSuperviseTxProxyTest,
TaskQuotaConcurrencyTest,TaskMandateBackfillRunnerTest,TaskMandateBackfillRunnerRealDbTest,
CallbackStatusGuardTest,ToolResultLedgerRealDbTest,TaskServiceImplTest,TaskClarifyServiceTest,
TaskSteerServiceTest,TaskWatchdogTest,TaskStageServiceTest' test
```

结果：`Tests run: 296, Failures: 0, Errors: 0, Skipped: 63` — `BUILD SUCCESS`。

末次代码微调（去除未用参数）后复跑受影响集合：

```
mvn -Dtest='SessionMessageServiceImplTest,EventStoreTest,EventIngestServiceTest,
EventRegistryContractTest,EventExportServiceTest,ClarifyLogServiceTest' test
→ Tests run: 47, Failures: 0, Errors: 0, Skipped: 0 — BUILD SUCCESS
```

关键类：

```
EventStoreTest                 Tests run: 7,  Failures: 0, Errors: 0, Skipped: 0
EventIngestServiceTest         Tests run: 11, Failures: 0, Errors: 0, Skipped: 0
EventRegistryContractTest      Tests run: 2,  Failures: 0, Errors: 0, Skipped: 0
EventExportServiceTest         Tests run: 2,  Failures: 0, Errors: 0, Skipped: 0
ClarifyLogServiceTest          Tests run: 5,  Failures: 0, Errors: 0, Skipped: 0
SessionMessageServiceImplTest  Tests run: 20, Failures: 0, Errors: 0, Skipped: 0
CallbackServiceImplTest        Tests run: 34, Failures: 0, Errors: 0, Skipped: 0
TaskRunServiceTest             Tests run: 24, Failures: 0, Errors: 0, Skipped: 11  （11=realDb）
TaskMandateServiceTest         Tests run: 10, Failures: 0, Errors: 0, Skipped: 2   （2=realDb）
```

跳过明细（realDb，主动跳过）：`TaskDispatchLimiterTest 12`、`TaskDeleteRunTest 3`、`TaskRevokeConvergenceTest 4`、`TaskSuperviseSlotTest 5`、`TaskSuperviseSupersedeTest 3`、`TaskSuperviseTxProxyTest 1`、`TaskQuotaConcurrencyTest 1`、`TaskMandateBackfillRunnerRealDbTest 1`、`CallbackStatusGuardTest 7`、`ToolResultLedgerRealDbTest 13`、`TaskRunServiceTest 11`、`TaskMandateServiceTest 2`。

### 7.3 Python 契约

```
cd ai-python && py -3.14 -m pytest tests/test_session_contract.py -q
14 passed, 13 warnings in 3.06s
```

### 7.4 契约文件静态校验

```
contracts/events/canonical-events.yaml OK dict 41
contracts/openapi/java-api.yaml OK dict 86
application.yml: session.write-user-message=${VERBOT_SESSION_WRITE_USER_MESSAGE:true}
                 eventlog.write.envelope=${VERBOT_EVENTLOG_WRITE_ENVELOPE:true}
```

---

### 7.5 真后端 E2E（2026-11-22 21:51 重启 Java 后）

- 重启：`mvn spring-boot:run -q --server.port=8082`，21:51:13 `Started VerbotApplication`；端口 8082 监听；启动日志无 ERROR。
- 任务：`10714171308`（agent=1，goal，workspace=demo-workspace）→ **done**，1 个 file_search 步；`token_used` 由回调查询，另见任务详情。
- 事件：该任务 `task_events` **11 条**，`stream_seq` 1..11，全部 `schema_version=1`、`event_id` 非空；类型依次为
  `created / message_user_submitted / dispatched / cost_summarized / task_step_finished / cost_summarized / message_assistant_committed / run_ended / reported / notification_sent` + 合成回调 `permission_requested`。
- 流：`session:341e758a-…` 分配器 `next_seq=13`，落库最大 seq=11——**单调非连续**（重复/回滚分配会留空洞），不是失败；未追查每个空洞来源。
- D6：`conversation_logs` 该任务仅 **user 1 条 + assistant 1 条**，user 正文与输入一致（`metadata.source`），无重复 user；`notifications` 有 `task_done`（任务 done，符合预期）。
- 回调端点（Python 回调客户端，`X-Internal-Key` 不落日志）：
  - 使用 **snake_case**（`event_id/event_type/task_id/schema_version/occurred_at`）→ HTTP 200，`accepted=1`，seq=11；
  - 同 event_id 重发 → HTTP 200，`accepted=0, duplicates=1`，同 seq=11，无新行；
  - 17,052 字节 payload → HTTP 400「事件 payload 超过 16384 字节」。
  - **契约坑（给 WB-3d）**：camelCase（`eventType/taskId`）会被全局 snake_case 策略拒绝为 400「不能为空」；Python 发送必须 snake_case。
- 旧数据：迁移前 184 条 legacy 行保持 `schema_version=0`；迁移后总行 205（184 legacy + 307 的 10 + 308 的 11），legacy 未回填。
- 说明：首次 E2E 脚本因继承坏 `NO_PROXY`（`[::1]`）在回调阶段失败，任务 `10714171307` 已真实完成并产生 10 条事件；修正环境后以 `10714171308` 重新取证。未重启 Python（WB-3d 未接，Python 不发语义事件）。

## 8. 未实施 / 未实测（不得当已通过）

1. **迁移已应用但未做性能实测**：主控已在 3307 应用（§2.4），行数/列/索引已校验；online DDL 锁耗时、扫描器 `EXPLAIN` 基线未测。
2. **V-2/V-4 已补真后端证据**：task 10714171308 的 11 条事件可按 `stream_seq` 查询（§7.5）；读端点/回放 API 仍属 WB-3c。
3. **realDb 未跑**：63 条集成测试主动跳过（`MYSQL_PORT=1`）；事件行写入/scan 语义/消息计数均未在真实 MySQL 复现。
4. **HTTP 部分实测**：`/callback/events` 已真请求（接受/重复/超限，§7.5）；`/callback/clarify/messages` 未实测。
5. **扫描器性能未实测**：新事件量对 `TaskDispatchQueueScanner` 的延迟、写放大、可选复合索引收益均未测；`idx_task_events_task_type_id` 未创建。
6. **D6 部分实测**：普通 user 路径真后端已验证（task 10714171308：user+assistant 各 1，无重复；§7.5）；steer 双写仍仅静态核对/单测。
7. **D7 未闭合**：Python emit（WB-3d）未接；SE-6F 前端去重门禁未确认；`request_id` 36 字符限制需 WB-3d 生成 UUID；降级新开任务的 `message_id/task_id` 跨引用边界未处理。
8. **D3 仅骨架**：导出器未接 CLI/运维入口、未与 `product_eval` 联调、JSONL 未做真实数据回放。
9. **读端点未实现**：`GET /sessions/{id}/events`、`GET /tasks/{id}/events` 属 WB-3c，未在 java-api.yaml 新增。
10. **Python 语义事件未实现**：permission/clarify/steer/verification/checkpoint/error 等仍为 `planned`，本卡只登记契约并让 ingest 接受。
11. **`event_id` 内容冲突未告警**：重复 event_id 保留首条并日志；未写 `system_logs`/`event_conflict` 指标。
12. **非关键 Java 事件仍与业务同事务**：`notification_sent`/`cost_summarized` 未做“提交后 best-effort”，属比 D5 更严的保守实现；若事件库故障会连带业务写入失败（同一 DB，风险低），需主控确认是否接受。
13. **逻辑回滚开关未实测**：`envelope=false` 只写旧 5 列有单测，但未在真库验证扫描器/旧读路径。

---

## 9. 风险与停手核对

| 项 | 状态 |
|---|---|
| 未改既有列/索引语义 | 是（只 ADD COLUMN/KEY；`idx_task_events_task` 原样） |
| 未改 `queued/dispatched` 字符串、未双写别名 | 是 |
| 扫描器 SQL/索引/文件 | 零改动 |
| 未回填/未分区/未删除 | 是 |
| 未连 3307 / 未 DDL / 未 DML | 是 |
| 未重启/kill 服务、未起真壳、未 Docker | 是 |
| 未读取/回显密钥 | 是（测试中 `MYSQL_PASSWORD` 为既有测试默认值，未在本报告/日志回显） |
| 未改 `ai-python/app/**`、前端、WS、SE-5/6/7 | 是 |
| git commit/push/stash/checkout/reset/clean/stage | **未执行** |

---

## 10. 交接建议（主控）

1. 先在演练库备份并执行迁移 → 校验 → 再部署 Java；部署前可设 `VERBOT_EVENTLOG_WRITE_ENVELOPE=false` 灰度。
2. 事件量上来后补 `EXPLAIN` 基线；若扫描延迟抬头，再评估 `idx_task_events_task_type_id`（单独立项）。
3. WB-3d 接入 `POST /api/v1/callback/events` 与 `POST /api/v1/callback/clarify/messages` 前，先确认 SE-6F 去重与 `request_id ≤36`。
4. WB-3c 实现读端点时默认过滤 `schema_version>=1 AND stream_seq IS NOT NULL`（legacy 行不进 canonical 分页）。