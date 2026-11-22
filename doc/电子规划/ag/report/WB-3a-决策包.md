# WB-3a 决策包 · AG-6 事件日志实现（签字版）

> 状态：**决策建议，待签字；未实施**。本文件只写决策与迁移边界，不改任何代码、契约、数据库、WS、前端；文中所有 DDL/接口/测试结论均为**提议或静态核对**，不是已执行事实。
> 版本：v1.0（WB-3a）。
> 卡面：`doc/电子规划/ag/cards/WB-3-EVENTLOG-IMPL.md`（WB-3a 决策包）。
> 设计真源：`doc/电子规划/ag/design/AG-6-事件日志与投影.md`（v1，§10.1 D1-D9、§9 兼容性、附录 A/B）。
> 派发：`doc/电子规划/ag/AG-WaveB-派发说明.md` §5（W-D3 已裁决，2026-11-22）。
> 基线：主工作区 HEAD `a6c3b60`；日期 2026-11-22。
> 证据方法：只读 `database/schema.sql`、`contracts/**`、`backend-java/**`、`ai-python/**` 的静态检索；**未连接任何数据库、未执行迁移、未运行 Java/Python 测试、未重启服务、未起真壳、未读取密钥**。卡面“`task_events` 181 行”为卡面记录，本次未连库复核。

---

## 0. 结论摘要

1. **决策条数：D1-D9 共 9 条**。其中 D1（升级 `task_events`）与 D2（保持 `task_id NOT NULL`）已由 W-D3 覆盖方向；D3/D5/D6/D7 的**方向**已被 W-D3 批准，但导出方式、批次原子性、双写边界、clarify 落库位置仍需在本包细化签字；D4/D8/D9 尚未被 W-D3 明确覆盖，需本包裁决。
2. **7 个必须裁决项：D3-D9**（D3 导出方式、D4 保留策略、D5 fail 语义、D6 用户消息、D7 clarify Q&A、D8 checkpoint 粒度、D9 registry 位置）。建议选项见 §3。
3. **`task_events` 仍是运营排队真源**：生产侧唯一读取点是 `TaskDispatchQueueScanner.SCAN_SQL`，以 `event_type='queued'` 与其后是否已有 `event_type='dispatched'` 判断补位；写入点集中在 `TaskRunService`、`TaskMandateService`、`TaskDispatchLimiter`、`CallbackServiceImpl`（详见 §1.2）。
4. **additive 列/新表对扫描器无语义影响，但有未实测的性能风险**：现有扫描器只按 `task_id/event_type/id` 过滤，不读新列；新增 canonical 事件会让每个任务的 `task_events` 行数上升，扫描器的 `MAX(id)` 子查询与 `NOT EXISTS` 会扫描更多行。建议保留现有 `idx_task_events_task`，并评估是否追加 `(task_id, event_type, id)` 复合索引（见 §1.3）。
5. **发现一处必须由本包裁决的契约冲突**：WB-3 卡写“单批事务”，AG-6 §3.4 写“每事件独立事务、允许部分成功”。本包建议：回调批量默认**单批单事务、全有或全无**；`best_effort` 仅作为显式模式且只允许非关键事件（见 D5）。
6. **发现三处 WB-3b 白名单缺口**：要完成“业务事件与业务写入同事务”，必须触碰 `backend-java/**/task/service/**`、`backend-java/**/session/service/**` 与 `backend-java/src/main/resources/application.yml`；卡面白名单目前只写 `callback/**` 与 `event/**`。此外 `ai-python/tests/test_session_contract.py` 断言 `schema.sql` 恰好 32 张表，新增 `task_event_streams` 后必须同步为 33。以上均需主控在 WB-3b 前扩权，详见 §4。
7. **本包不把任何设计建议写成已实施**：没有创建表、没有加列、没有改回调、没有改 Python、没有改前端、没有 commit。

---

## 1. `task_events` 现状核对（运营排队真源）

### 1.1 表事实（只读 `database/schema.sql:889-901`）

| 项 | 现状 | 与 AG-6 的关系 |
|---|---|---|
| 表 | `task_events`，InnoDB，utf8mb4 | 拟升级为 canonical 事件日志（D1） |
| 主键 | `id BIGINT UNSIGNED AUTO_INCREMENT` | 全局插入序；扫描器用它判断“其后” |
| `task_id` | `BIGINT UNSIGNED NOT NULL`，无物理外键 | D2 建议保持 NOT NULL |
| `run_id` | `CHAR(36) DEFAULT NULL` | 无 run 的事件（queued/mandate/slot）为 NULL |
| `event_type` | `VARCHAR(32) NOT NULL` | 现有注释列举不全；实际写入类型见 §1.2 |
| `payload` | `JSON DEFAULT NULL` | 旧 INSERT 允许 NULL |
| `actor` | `VARCHAR(32) NOT NULL` | 实际使用 `system` / `python` / `user` |
| `created_at` | `DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP` | ingest 时间；秒级 |
| 索引 | 仅 `KEY idx_task_events_task (task_id, created_at)` | 扫描器依赖它按 task_id 收敛 |
| 写入方式 | 生产代码全部 `INSERT`，无 `UPDATE`/`DELETE` | 只追加；测试清理会 DELETE |

**静态核对发现**：`schema.sql:895` 的 `event_type` 注释写作 `created/dispatched/run_started/reported/run_ended/mandate_revoked/resumed/report_rejected/slot_reclaimed`，但生产代码实际写入还包含 `queued`、`mandate_reissued`、`revoked_converged`，且没有 Java 写入 `resumed`。该注释是**滞后注释**，不是行为真源；WB-3b 可更新注释，但不得借此改变任何既有类型字符串。

### 1.2 生产读写点清单（按符号名检索）

#### 写入点

| Java 类 / 方法 | 写入的事件类型 | SQL 形状 | 事务上下文 |
|---|---|---|---|
| `TaskRunService.writeEvent(...)`（`TaskRunService.java:424-430`） | `dispatched`、`run_started`、`reported`、`run_ended`、`queued` | `INSERT INTO task_events (task_id, run_id, event_type, payload, actor) VALUES (?,?,?,?,?)` | 下列方法均为 `@Transactional`：`startRun`（117-118）、`markRunning`（140-142）、`markEnded`（170-172）、`recordQueued`（184-190）、`recordReport`（193-211）、`heartbeat`（230-250）、`sweepStaleRuns`（326-367） |
| `TaskMandateService.writeEvent(...)`（`TaskMandateService.java:358-364`） | `created`、`mandate_revoked`、`mandate_reissued`、`revoked_converged` | `INSERT INTO task_events (task_id, run_id, event_type, payload, actor) VALUES (?, NULL, ?, ?, 'user')` | `issue`（110-113）、`revoke`（220-245）、`reissue`（257-277）为 `@Transactional`；`revoked_converged` 由 `TaskWriteTxService.convergeRevokedTask`（`TaskWriteTxService.java:384-407`，`REQUIRES_NEW`）调用 |
| `TaskDispatchLimiter.reclaimExpiredSlots()`（`TaskDispatchLimiter.java:270-306`） | `slot_reclaimed` | `INSERT ... VALUES (?, NULL, 'slot_reclaimed', ?, 'system')` | 与 `DELETE FROM task_slots` 同在 `TransactionTemplate` 内 |
| `CallbackServiceImpl.rejectTaskStatusCallback(...)`（`CallbackServiceImpl.java:496-507`） | `report_rejected` | `INSERT ... VALUES (?, ?, 'report_rejected', ?, 'system')` | `CallbackServiceImpl` 类级 `@Transactional`（第 97 行），与回调处理同事务；`run_id` 超过 36 字符时落 NULL |

#### 读取点

| Java 类 / 查询 | 条件 | 用途 |
|---|---|---|
| `TaskDispatchQueueScanner.SCAN_SQL`（`TaskDispatchQueueScanner.java:35-46`） | `tasks t JOIN task_events q ON q.task_id=t.id AND q.event_type='queued'`；`t.is_deleted=0`；`t.status IN ('created','error')`；`q.id = (SELECT MAX(q2.id) FROM task_events q2 WHERE q2.task_id=t.id AND q2.event_type='queued')`；`NOT EXISTS (SELECT 1 FROM task_events d WHERE d.task_id=t.id AND d.event_type='dispatched' AND d.id>q.id)`；`ORDER BY q.id ASC LIMIT 20` | 每 5 秒找“最新 queued 之后没有 dispatched”的 created/error 任务，调用 `dispatchQueuedTask` 补位 |
| 测试代码（非生产） | 按 `task_id` / `run_id` / `event_type` 计数与取 payload，例如 `TaskRunServiceTest`、`TaskDispatchLimiterTest`、`CallbackStatusGuardTest`、`TaskMandateServiceTest`、`TaskDeleteRunTest`、`TaskRevokeConvergenceTest`、`TaskSupervise*Test`、`ToolResultLedgerRealDbTest`、`TaskMandateBackfillRunnerRealDbTest` | 断言事件条数/内容；WB-3b 新增事件后可能破坏 `COUNT(*)` 型断言，需随实现同步核对 |

**结论**：生产代码中 `task_events` 没有第二个读取者，也没有 UPDATE/DELETE；扫描器是唯一运营消费者。其余出现 `task_events` 字样的生产类（`TaskServiceImpl`、`TaskWriteTxService`、`TaskController`、`TaskRunWatchdog`）均为注释或经上述服务间接写入，没有独立的 `task_events` SQL。

### 1.3 additive 列 / 新表对 `TaskDispatchQueueScanner` 的影响评估

#### 语义影响：无（在遵守边界的前提下）

1. 扫描器只引用 `task_id`、`event_type`、`id` 三列；新增 `event_id/stream_id/stream_seq/session_id/user_id/agent_id/correlation_id/schema_version/occurred_at` 不进入其 WHERE/JOIN/ORDER，语义不变。
2. 现有全部 INSERT 都显式列出 5 列，新增列必须可空或有默认值；`schema_version SMALLINT NOT NULL DEFAULT 0` 满足旧 INSERT。
3. 新表 `task_event_streams` 与 `task_events` 无外键、无触发器；扫描器不读它，查询计划不涉及它。
4. 不得把既有 `queued`/`dispatched` 重命名，也不得额外双写 `task_queued`/`task_dispatched` 别名；否则扫描器只认 `queued`/`dispatched`，会出现“双计数但只有一个被扫描”的漂移。

#### 性能影响：未实测，存在真实风险

1. 现有扫描器用 `idx_task_events_task (task_id, created_at)` 收敛到单任务，但 `event_type` 不在索引中；`MAX(q2.id)` 与 `NOT EXISTS` 会对该任务的 `task_events` 行做过滤。canonical 事件上线后，单任务事件量预计从个位数升到 50-200 条（AG-6 §10.3 估算，未实测），扫描器每个候选任务的子查询扫描行数会同步上升。
2. `LIMIT 20` 限制了每轮候选数，但每个候选的 `MAX(id)` 子查询仍可能扫描该任务全部事件；若队列中同时有大量 created/error 任务，扫描延迟可能上升。
3. **建议缓解（待 EXPLAIN/压测确认）**：新增 `KEY idx_task_events_task_type_id (task_id, event_type, id)`，专供扫描器的 `queued`/`dispatched` 过滤与 `MAX(id)`；保留既有 `idx_task_events_task` 不动。若实测收益不足，可只保留既有索引并监控扫描延迟。
4. 新增 `uk(event_id)`、`uk(stream_id, stream_seq)` 及其他二级索引会增加每次事件 INSERT 的写放大；建议 WB-3b 只建必要索引（`uk_event_id`、`uk_stream_seq`，必要时 `idx_session`），`idx_run`/`idx_corr` 延后到有查询证据。
5. 若 `recordQueued`/`startRun`/`markEnded` 在业务事务内同步写事件并锁 `task_event_streams` 行，锁持有时间会延长到业务事务提交；同一 session 的事件写入会被串行化。扫描器本身不写事件，但看到 `queued` 的时间可能略晚。必须保证事务内不做 HTTP/长耗时操作（现有代码已遵守），并对扫描延迟加监控。

### 1.4 “不改既有列/索引语义”的迁移边界

#### 允许（WB-3b）

1. `ALTER TABLE task_events ADD COLUMN`：`event_id VARCHAR(64) NULL`、`stream_id VARCHAR(96) NULL`、`stream_seq BIGINT NULL`、`session_id VARCHAR(64) NULL`、`user_id BIGINT UNSIGNED NULL`、`agent_id BIGINT UNSIGNED NULL`、`correlation_id VARCHAR(64) NULL`、`occurred_at DATETIME(3) NULL`、`schema_version SMALLINT NOT NULL DEFAULT 0`。
2. `CREATE TABLE task_event_streams`（`stream_id` 主键、`next_seq`、`updated_at`），不建外键、不建触发器。
3. 仅在新列上建索引/唯一键：`uk_task_events_event_id(event_id)`、`uk_task_events_stream_seq(stream_id, stream_seq)`；可选 `idx_task_events_session(session_id, stream_seq)`、`idx_task_events_task_type_id(task_id, event_type, id)`。
4. 更新 `schema.sql` 注释、表清单与表数量说明；同步迁移脚本。
5. 新增 Java `event/**` 包、回调 DTO、测试。

#### 禁止（WB-3b，除非另立 L1）

1. 修改 `task_id` 的可空性/默认值/类型；修改 `run_id`、`payload`、`actor`、`created_at`、`id` 的任何语义。
2. 重命名、删除、替换既有 `event_type` 字符串；把 `queued`/`dispatched` 改名为新语义名；双写两套名称。
3. 修改 `event_type` 的宽度/字符集/排序规则。**建议 WB-3b 保留 `VARCHAR(32)`**：现有与提案事件类型最长 27 字符（`message_assistant_committed`，静态计数），32 足够；`MODIFY` 可能触发表重建，收益不足。若未来出现 >32 的类型，另立迁移。**该条与 AG-6 §4.4 的 `MODIFY VARCHAR(48)` 有偏离，需 AG-ARCH 在本包确认。**
4. DROP/REPLACE `idx_task_events_task`，或改变其列顺序。
5. 给 `task_events` 增加物理外键（会改变删除/插入行为与锁）。
6. 回填、UPDATE、DELETE 既有 `task_events` 行。**WB-3b 不做历史回填**；legacy 行保持 `event_id/stream_id/stream_seq` 为 NULL，canonical 流从新事件开始。读端点默认只返回 `schema_version>=1` 且 `stream_seq` 非空的事件；legacy 行不进入 canonical 分页（旧任务审计若需要，另立回填/legacy 读接口）。
7. 把扫描器的 `id` 比较改成 `stream_seq`/`occurred_at`。
8. 建触发器、建分区表、改 `created_at` 精度。
9. 把 `task_events` 设置为 `NOT NULL` 的 `event_id/stream_id/stream_seq`（旧 writer 仍在时会导致 INSERT 失败；应在全部 writer 迁移后再单独迁移）。

#### 回滚方式

- **逻辑回滚优先**：关闭 `eventlog.write.*` 与读端点，保留新增列/表；旧代码路径继续工作（旧 INSERT 不写新列）。
- **物理回滚**：仅在迁移演练库、且确认没有 canonical 新数据时执行 `DROP TABLE task_event_streams`、`ALTER TABLE task_events DROP COLUMN ...`、`DROP INDEX ...`；生产不做破坏性回滚。
- 迁移前必须备份；迁移脚本必须可重复执行（`ADD COLUMN IF NOT EXISTS` 在 MySQL 8 不支持时用 information_schema 判存，或由部署脚本保证一次执行）。

### 1.5 `task_event_streams` 对现有系统的影响

| 维度 | 评估 |
|---|---|
| 扫描器 | 不读该表；无影响 |
| `task_events` 写入 | 每个事件在事务内 `SELECT ... FOR UPDATE` 计数器行；同一 stream 串行化，不同 stream 并行 |
| 事务/锁 | 计数器行锁持有到业务事务提交；禁止在事务内跨 HTTP/长耗时操作（现状已满足） |
| 首次创建竞态 | 用 `INSERT ... ON DUPLICATE KEY UPDATE` 或捕获重复键后重试 `SELECT ... FOR UPDATE`；不能把首次插入失败当事件失败 |
| 多实例 | 行锁 + `(stream_id, stream_seq)` 唯一键兜底；不同 session 互不阻塞 |
| 回滚 | 表可独立 DROP；不影响 `task_events` 旧数据 |
| 未实测 | 行锁吞吐、批量大小、死锁概率均未实测；建议批量单 stream、按 stream_id 排序分配 |

---

## 2. D1-D9 逐条决策

> 状态说明：`W-D3 覆盖` = 派发说明 §5.1 已批准方向，但本包仍需记录细化；`待签` = 需要本包签字后才能进入 WB-3b；`部分待签` = 方向已批、实现细节待签。

| # | 决策建议 | 理由 | 影响面 | 回滚方式 | 批准人 | 是否阻塞 WB-3b | 状态 |
|---|---|---|---|---|---|---|---|
| **D1** | **升级 `task_events`，不新建 `agent_events`** | 单写者/单日志；与业务写入同事务；扫描器已依赖；避免“两张只追加日志 + 桥接”的第二真源 | `database/**`、Java 全部事件写入、读端点、扫描器 | 保留 additive 列，关闭新写入/读端点，旧路径继续；不 drop 列 | AG-ARCH（主控联签） | 否 | W-D3 覆盖 |
| **D2** | **保持 `task_id NOT NULL`**；canonical 事件必须 task-scoped；session 管理/eval manifest/system 健康不进本表 | 不改列可空性；扫描器/ACL/归属都按 task；避免全表迁移与索引重审 | 事件覆盖范围；`session_opened` 只能绑定首个 task；evaluation case 用 `task_events.payload.eval_case_id` 或外部映射 | 不适用；若未来要 NULL，另立迁移并重审扫描器 | AG-ARCH | 否 | W-D3 覆盖 |
| **D3** | **Java 侧导出 JSONL 给 `product_eval`**：优先离线导出器（文件），不新增 Python 直读 MySQL；内部导出端点仅作备选 | 读路径留在 Java；Python 不持业务库凭据；导出文件可复算/归档；`python-internal.yaml` 默认零改动 | WB-3c/P8；评测脚本；运维导出命令 | 删除导出器/开关；无 schema 影响 | AG-ARCH + SE-0 | 否（阻塞 WB-3c/P8） | 部分待签（方式待定） |
| **D4** | **180 天为在线保留口径；WB-3b 不做自动删除、不做物理分区**；运营事件（`queued`/`dispatched`/`run_*`）永不自动删除；归档另立卡 | 扫描器依赖运营事件；append-only 审计；MySQL 分区要求唯一键包含分区列，现有 PK/uk 会被迫重建；当前无容量实测 | 存储/容量/运维；不影响 WB-3b 代码 | 不启用清理任务即可；已删除数据只能从备份恢复 | AG-ARCH + 主控 | 否（若要求首版清理/分区则阻塞） | 待签 |
| **D5** | **关键事件同事务 fail-closed；非关键 best-effort**；回调批次默认单批单事务、显式 `best_effort` 才允许部分成功 | 业务成功不能没有证据；避免 Effect 重试把“部分成功”当成功；解决卡面与 AG-6 §3.4 的“单批事务 vs 独立事务”冲突 | 回调契约、Effect 重试、批次大小、错误码、锁持有时间 | 关闭 `eventlog.write.critical` 回到 best-effort；或停用端点；无 schema 影响 | SE-0 + AG-ARCH | **是**（回调错误语义与批次原子性必须先冻结） | 部分待签（细化待签） |
| **D6** | **WB-3b 将 `verbot.session.write-user-message` 置 true**；Java 写普通 user 消息，Python 只回传 assistant + steered user；事件只存 `message_id`/长度/哈希 | P5 可追溯；SE-5 刷新后不丢 user 原文；事件不必承载正文；W-D3 已批准方向 | `conversation_logs`、`message_count`、SE-5、steer 双写边界、`application.yml` | 置回 false；已写行保留；无 schema 影响 | 主控（产品行为）+ AG-ARCH | **是**（`message_user_submitted` 引用闭合；DDL 可先行） | 部分待签（双写核对待签） |
| **D7** | **按 W-D3 补 `conversation_logs`**：clarify 卡=assistant 消息，答案=user 消息，事件引用 `message_id`；若 SE-0 无法确认前端去重，降级为事件 ≤2KB 受限副本 | P2/P5 审计；避免事件成为正文库；但 SE-6F 目前只从 WS 渲染卡，落库后可能出现重复 | `conversation_logs`、`message_count`、SE-6F 前端、事件 payload | 关闭 Python clarify 回调开关；已写行保留；降级为事件副本 | SE-0（SE-6F 语义）+ AG-ARCH + 主控 | 否（阻塞 WB-3d / V-5 / P2/P5 完整验收） | 部分待签（落库位置/降级待签） |
| **D8** | **只记 interrupt/resume + run 起止**；不按 super-step 记；`checkpoint_id` 可得则写，不可得写 NULL，用 `thread_id+node+seq_hint` | checkpoint 是执行状态不是审计流；每 super-step 会放大事件量；恢复权威仍是 checkpoint | WB-3d 事件量、恢复对账、审计 | 关闭 Python checkpoint producer；事件保留 | AG-ARCH | 否（阻塞 WB-3d） | 待签 |
| **D9** | **新增 `contracts/events/canonical-events.yaml`（L1）**；Java `EventRegistry` 常量与之对拍；运行时不在线解析 YAML | 防止各实现卡私自扩展事件类型/payload；机器可读可测；避免把事件塞进 java-api schema | `contracts/events/**`、Java 校验、WB-3d | 删除 registry 文件；设计文档仍可作 L2 源；无运行时依赖 | AG-ARCH | **是**（endpoint payload 契约冻结；DDL 可先行） | 待签 |

### 2.1 对 D1-D9 的补充说明

- **D1 与 D2 是一组**：升级 `task_events` 的前提是“canonical 事件必须 task-scoped”；若未来要做 session-only 事件（改名/删除/eval manifest），应进 `system_logs` 或另立表，不在本卡改 `task_id`。
- **D5 的“关键事件”不是“所有事件”**：Java 业务事务内的事件天然 fail-closed；Python-only 事件要区分“证据关键”与“运行关键”。本包建议“证据关键”也走 fail-closed ingest（Java 5xx → Effect 重试），但**不得阻塞 Python 工具循环**；事件丢失只在 Effect dead-letter 后发生，并由 G3 标记 `evidence_incomplete`。
- **D6 与 D7 都会改变 `conversation_logs` 的行数与 `message_count`**：必须与 SE-5/SE-6F 的消费者一起验收；任何前端去重都属于 WB-3 之外的改动，不能在本卡偷偷改前端。
- **D9 的 registry 是契约，不是运行时依赖**：WB-3b 的 Java `EventRegistry` 用常量/枚举实现；测试读取 YAML 对拍即可，避免启动时解析失败。

---

## 3. 七项必须裁决（D3-D9）

> 以下 7 项是本包要求签字的最小集合。每项给出选项、建议与不裁决的后果。未签字前，WB-3b 不得改 `contracts/**`、`database/**`、`backend-java/**`。

### J1（对应 D3）· 评测导出方式

| 选项 | 内容 | 优点 | 风险/代价 | 结论 |
|---|---|---|---|---|
| **A** | Java 离线导出器（`EventExportService` + 可执行入口/管理命令），按 task/session/seq 过滤输出 JSONL 文件；`product_eval` 读文件 | 不新增运行时端点；不把 DB 凭据交给 Python；文件可复算/归档；`python-internal.yaml` 零改动 | 需要运维/评测脚本调用 Java；导出时需只读快照/分页 | **建议** |
| B | Java 内部只读端点 `GET /api/v1/internal/events/export`（X-Internal-Key，`java-api.yaml` L1） | G3 自动化可直接 HTTP 拉取；仍由 Java 读库 | 新增内部攻击面与契约；需要分页/流式；`python-internal.yaml` 仍不需要改 | 备选；仅当 G3 明确需要自动拉取 |
| C | Python 只读 MySQL | 实现最短 | 违反“Python 不直读业务库”；凭据/权限/多实例问题；拒绝 | **拒绝** |

**建议**：A 优先；WB-3c 先交付导出器与 JSONL 格式（`task_id/session_id/seq/type/schema_version/occurred_at/payload`），P8 的 `product_eval` 只读文件。若 G3 要求定时/增量拉取，再单独立项 B。批准人：AG-ARCH + SE-0。

### J2（对应 D4）· 保留/分区策略

| 选项 | 内容 | 优点 | 风险/代价 | 结论 |
|---|---|---|---|---|
| A | 180 天在线 + 自动删除任务（运营事件豁免） | 控制存储 | 删除审计证据；清理任务误删 `queued`/`dispatched` 会破坏扫描器；需要复杂 guard | 暂不 |
| **B** | 180 天为策略口径；**WB-3b 不实现自动删除/分区**；运营事件永不自动删除；归档另立卡 | 零迁移风险；不碰扫描器依赖；先积累容量证据 | 存储会增长；需要后续归档卡 | **建议** |
| C | 按月分区 + 180 天 | 查询/归档方便 | MySQL 分区表要求**所有唯一键包含分区列**；现有 `PRIMARY KEY(id)`、`uk_event_id`、`uk_stream_seq` 必须重建；扫描器/迁移风险高 | 拒绝（本波） |

**建议**：B。若 AG-ARCH 要求首版清理，必须先定义“只删任务终态且 `event_type NOT IN ('queued','dispatched')`”的 guard，并单独批准；分区必须另立 L1（重建主键/唯一键，不能在本卡做）。批准人：AG-ARCH + 主控。

### J3（对应 D5）· 事件写失败语义

| 选项 | 内容 | 优点 | 风险/代价 | 结论 |
|---|---|---|---|---|
| **A** | 回调批次默认 `mode=critical`：**单批单事务、全有或全无**；任一事件校验/写入失败 → 4xx/5xx，Effect 重试整批；`mode=best_effort` 显式开启，逐事件独立事务，200 + `accepted/duplicates/rejected`，且只允许非关键类型 | 与 WB-3 卡“单批事务”一致；关键证据不丢；重试语义简单 | 一个坏事件会拖住整批；批次需限大小/单 stream | **建议** |
| B | 按 AG-6 §3.4：每事件独立事务、允许部分成功 | 单条失败不拖累整批 | 与卡面“单批事务”冲突；Effect 把 200 当成功，被拒绝的关键事件可能静默丢失；生产者需解析响应并二次重试 | 不采用（除非同时改 Effect 语义） |
| C | 全部 best-effort | 任务可用性最高 | 关键证据可丢；P1/P4/P5 不可信 | 拒绝 |

**建议**：A，并冻结以下细节：

1. **关键事件集合（建议）**：`task_created`、`task_status_changed`（legacy `reported`）、`task_retried`、`task_cancelled`、`task_soft_deleted`、`plan_requested/confirmed`、`task_step_started/finished`、`message_user_submitted`、`message_assistant_committed`、`tool_call_started`、`tool_call_blocked`、`tool_result_recorded`、`artifact_created`、`permission_requested/decided`、`clarify_requested/resumed/degraded`、`steer_submitted/applied/dropped/rejected`、`verification_result`、`completion_decided`、`run_started/ended/restarted/recovered`、`checkpoint_saved/resumed`、`error_raised`、`report_rejected`、`mandate_*`/`revoked_converged`、`queued`/`dispatched`。
   > 以上为语义名；实际落库 `event_type` 必须按 AG-6 §2.3 映射到 legacy 字符串（`task_created→created`、`task_dispatched→dispatched`、`task_queued→queued`、`task_status_changed→reported`），不得双写两套名称。
2. **非关键事件（建议）**：`session_opened`、`notification_sent`、`cost_summarized`、`message_ws_only`。非关键事件失败只 WARN + 计数，投影标 `evidence_gap`，不得判 G3 通过。
3. **同事务规则**：Java 侧关键事件与业务写入同事务；事件异常 → 业务回滚 → 回调失败 → Effect 重试。非关键 Java 事件可在业务提交后 best-effort，但必须记录失败计数。
4. **批次约束**：单批单 `stream_id`、≤64 条、单条 payload ≤16KB、整批 ≤256KB；超过拒绝，不静默截断；未知 `schema_version` 主版本拒绝。
5. **重复 event_id**：同 `event_type/task_id/stream_id` 视为重复，返回已存在 `seq`；若语义字段冲突，返回 4xx 并保留首条；不得因重复键回滚业务事务。
6. **fail-closed 不改变任务执行语义**：Python 事件上报经 Effect 队列；Java 5xx 只让事件重试，不阻断工具循环；dead-letter 后告警并标 `evidence_incomplete`。

批准人：SE-0 + AG-ARCH。**阻塞 WB-3b**。

### J4（对应 D6）· 用户消息落库

| 选项 | 内容 | 优点 | 风险/代价 | 结论 |
|---|---|---|---|---|
| **A** | WB-3b 将 `verbot.session.write-user-message` 置 true；Java 写普通 user 消息；Python 保持只回传 assistant + steered user；事件只存 `message_id`/长度/哈希 | 与 W-D3 一致；P5/SE-5 刷新可追溯；事件不存正文 | 改变 `message_count`；若 Python 仍回传普通 user 会双写；需更新 `application.yml` 注释 | **建议** |
| B | 事件 payload 存 user 全文 | 不依赖 `conversation_logs` | 违反事件≤16KB/正文引用原则；PII 风险；拒绝 | 拒绝 |
| C | 保持 false + 前端 `tasks.input_text` 兜底 | 零行为变化 | P5 无法从统一日志还原；事件被迫承载正文；拒绝 | 拒绝 |

**建议**：A。静态核对：`ai-python/app/core/orchestrator.py:823-827` 明确“Python 只回传 assistant，user 由 Java 写”；`orchestrator.py:2890-2902` 只因 steer 回传 `role=user`；当前 `application.yml:187` 默认 false，导致普通 user 消息实际未落库。WB-3b 置 true 后需验证：

- 普通 `/sessions/{id}/messages` 路径：Java 写 user，Python 不回传 user → 单写；
- steer 路径：Java 不写该 user 消息，Python 回传 `role=user` + `metadata.steered` → 单写；
- `message_count` 只 +1（`SessionMessageServiceImpl` 写时 +1；回调 `touchSessionAfterMessage` 写时 +1）。

回滚：置 false；已写行保留；无 schema 变化。若主控不允许改 `application.yml`，可用环境变量 `VERBOT_SESSION_WRITE_USER_MESSAGE=true` 作为验收配置，但仓库默认仍为 false；此时 D6 的“仓库默认开启”未完成，须在报告中标注。批准人：主控（产品行为）+ AG-ARCH。**阻塞** `message_user_submitted` 的 `message_id` 引用；DDL 可先行。

### J5（对应 D7）· clarify Q&A 落库

| 选项 | 内容 | 优点 | 风险/代价 | 结论 |
|---|---|---|---|---|
| **A** | 按 W-D3 补 `conversation_logs`：clarify 卡写 assistant 消息（`metadata.clarify`），答案写 user 消息（`metadata.clarify_resume`）；事件只引用 `message_id` + 短摘要/哈希；WB-3d 在 `clarify.py` 回调时触发 | P2/P5 完整；事件不存正文；与消息时间线一致 | SE-6F 目前只从 WS 渲染卡，落库后可能重复；需要前端去重评估；`message_count` 变化 | **建议（附降级）** |
| B | 事件 payload 存 ≤2KB 受限副本（`sensitivity=conversation`），不写 `conversation_logs` | 不改前端；审计可用 | 与 W-D3 “补 conversation_logs”不一致；事件承载会话正文；超 2KB 只能标 `content_complete=false` | 降级方案 |
| C | 不落库，仅 WS | 零改动 | P2/P5 无法回放；拒绝 | 拒绝 |

**建议**：A。实现边界：

- WB-3b 只提供 Java 能力（复用 `POST /api/v1/callback/conversations`，用确定性 `request_id`：`clarify:{task_id}:{card_id}:card` / `...:answer:{resume_token_hash}:{decision_hash}`），不在 Java 里猜 clarify 语义；
- WB-3d 在 `clarify.py:_emit` 与 resume 路径上报；事件 `clarify_requested/resumed/degraded` 只存 `message_id`、`content_chars`、`content_sha256`、`slot_keys`、`decision_kind` 等；
- **前置门禁**：SE-0 必须确认 SE-6F 对“持久化 clarify 消息 + WS 卡”有去重/幂等策略；若无法在本波确认，降级 B，并把 D7 标为“部分完成”，不得声称 P2/P5 已闭合。批准人：SE-0 + AG-ARCH + 主控。不阻塞 WB-3b 的 schema；阻塞 WB-3d/V-5/P2/P5 完整验收。

### J6（对应 D8）· checkpoint 事件粒度

| 选项 | 内容 | 优点 | 风险/代价 | 结论 |
|---|---|---|---|---|
| **A** | 只记 `checkpoint_saved`（interrupt 挂起时）与 `checkpoint_resumed`（resume 时），加 run 起止；`checkpoint_id` 可得则写，否则 NULL + `thread_id/node/seq_hint` | 事件量小；与恢复流程对齐；不改变 checkpoint 权威 | 无法逐步回放所有 super-step | **建议** |
| B | 每个 super-step 都记 | 粒度最细 | 事件量爆炸；与“证据而非状态”原则冲突 | 拒绝 |
| C | 不记 checkpoint 事件 | 零成本 | 恢复对账缺少证据；P7/恢复审计缺口 | 拒绝 |

**建议**：A。`checkpoint_id` 的可得性尚未核对（AG-6 已标未验证）；WB-3d 实现时先验证 LangGraph API，不可得就不写该字段，**不得伪造**。批准人：AG-ARCH。不阻塞 WB-3b；阻塞 WB-3d。

### J7（对应 D9）· 事件类型 registry 位置

| 选项 | 内容 | 优点 | 风险/代价 | 结论 |
|---|---|---|---|---|
| **A** | 新增 `contracts/events/canonical-events.yaml`（L1）：event type、producer、schema_version、必填 payload 键、sensitivity；Java `EventRegistry` 常量与 YAML 对拍测试 | 单一契约源；防止实现卡私自扩展；机器可测 | 需要 AG-ARCH 批准新契约目录；测试需解析 YAML | **建议** |
| B | 只在设计文档 `AG-6-事件日志与投影.md` 维护 | 零新增文件 | 文档不是契约；实现卡各自扩展，必然漂移 | 拒绝 |
| C | 塞进 `java-api.yaml` 的 schema | 复用现有契约 | 事件 registry 与 HTTP schema 混合；Python 生产者也要读；职责不清 | 拒绝 |

**建议**：A。WB-3b 只登记**本次实现的事件类型**；未实现的 Python 语义事件可先留空/标 `planned`，由 WB-3d 补齐。运行时 Java 不解析 YAML（避免启动依赖），用常量/枚举 + 测试对拍。批准人：AG-ARCH。**阻塞** WB-3b 的 endpoint payload 契约冻结；DDL 可先行。

---

## 4. WB-3b 将触碰的 L1 文件清单与验收前门禁

### 4.1 `database/**`（L1）

| 文件 | 动作 | 说明 |
|---|---|---|
| `database/migrations/2026-11-22_agent_event_log.sql`（名称待主控确认） | 新增 | `task_events` additive 列；`task_event_streams`；新索引；不 backfill、不 partition、不改 `event_type` |
| `database/schema.sql` | 修改 | 同步 `task_events` 列、`task_event_streams`、表清单/表数量注释（32→33）、`event_type` 注释纠偏 |
| `database/migrations/2026-11-22_agent_event_log_rollback.sql` | 可选新增 | 仅在演练库使用；生产逻辑回滚不 drop 列 |

### 4.2 `contracts/**`（L1）

| 文件 | 动作 | 说明 |
|---|---|---|
| `contracts/openapi/java-api.yaml` | 修改 | 新增 `POST /api/v1/callback/events`（X-Internal-Key）；新增 `GET /api/v1/sessions/{session_id}/events`、`GET /api/v1/tasks/{task_id}/events`（用户 JWT，owner-only，游标分页）；对应 schema |
| `contracts/events/canonical-events.yaml` | 新增（D9 批准后） | 事件 registry；仅登记已实现类型；机器可读 |
| `contracts/openapi/python-internal.yaml` | **零改动** | 默认 D3-A；若选 D3-B 内部导出端点，仍优先放 `java-api.yaml` 的 internal 段，不改 `python-internal.yaml` |
| `contracts/ws/events.md` | **零改动** | 硬门禁：12 个 WS 事件、字段、语义不变（V-6） |

### 4.3 `backend-java/**`（Java）

#### 新建 `event` 包（建议）

- `backend-java/src/main/java/com/verbot/event/controller/EventController.java`（只读投影：session/task 事件）
- `backend-java/src/main/java/com/verbot/event/controller/EventCallbackController.java`（或并入现有 `CallbackController`）
- `backend-java/src/main/java/com/verbot/event/service/EventLogService.java`（append、幂等、seq、payload 校验）
- `backend-java/src/main/java/com/verbot/event/service/EventSeqAllocator.java`（`task_event_streams` 行锁分配）
- `backend-java/src/main/java/com/verbot/event/service/EventRegistry.java`（事件类型/必填键/关键级别）
- `backend-java/src/main/java/com/verbot/event/service/EventPayloadValidator.java`（≤16KB、禁止字段、schema_version）
- `backend-java/src/main/java/com/verbot/event/dto/CallbackEventRequest.java`
- `backend-java/src/main/java/com/verbot/event/dto/CallbackEventBatchRequest.java`
- `backend-java/src/main/java/com/verbot/event/dto/CallbackEventBatchResponse.java`
- `backend-java/src/main/java/com/verbot/event/dto/EventPageResponse.java`
- `backend-java/src/test/java/com/verbot/event/**`（服务、控制器、幂等、seq、16KB、fail-closed）

#### 必须修改的既有 Java 文件（**大部分在卡面白名单之外，需主控扩权**）

| 文件 | 动作 | 原因 |
|---|---|---|
| `backend-java/src/main/java/com/verbot/callback/controller/CallbackController.java` | 修改/新增映射 | `POST /api/v1/callback/events`；或由 `EventCallbackController` 承担 |
| `backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java` | 修改 | `report_rejected`、`task_status`（经 TaskRunService）、`task_step_*`、`conversation`、`tool_result_recorded`、`artifact_created`、`notification_sent`、`plan_requested`、`cost_summarized` 的同事务事件 |
| `backend-java/src/main/java/com/verbot/callback/dto/CallbackEventRequest.java` | 新增 | 回调事件 DTO（也可放 `event/dto`） |
| `backend-java/src/main/java/com/verbot/task/service/TaskRunService.java` | 修改 | `dispatched/queued/run_started/reported/run_ended` 的 envelope 与 seq |
| `backend-java/src/main/java/com/verbot/task/service/TaskMandateService.java` | 修改 | `created/mandate_revoked/mandate_reissued/revoked_converged` 的 envelope |
| `backend-java/src/main/java/com/verbot/task/service/TaskDispatchLimiter.java` | 修改 | `slot_reclaimed` 的 envelope |
| `backend-java/src/main/java/com/verbot/task/service/TaskServiceImpl.java` | 修改 | `task_created/task_cancelled/task_soft_deleted/plan_confirmed` 等业务事件（按最终目录） |
| `backend-java/src/main/java/com/verbot/task/service/TaskWriteTxService.java` | 修改 | `revoked_converged`、状态推进/派发事务内事件 |
| `backend-java/src/main/java/com/verbot/task/service/TaskWatchdog.java` | 可选修改 | 看门狗直接置 `tasks.status='error'`，若不接 `task_status_changed` 会产生 P7 证据缺口；建议纳入最小白名单 |
| `backend-java/src/main/java/com/verbot/session/service/SessionMessageServiceImpl.java` | 修改 | D6：写入 user 消息同事务写 `message_user_submitted` |
| `backend-java/src/main/resources/application.yml` | 修改 | `write-user-message` 默认/注释；`eventlog.write.*` 开关；**当前不在卡面白名单** |

> 说明：`InternalKeyConfig` 已覆盖 `/api/v1/callback/**`，`SaTokenConfig` 已覆盖 `/api/v1/**`（回调除外），新增端点不需要改这两个配置；但读端点必须在 controller/service 内做 owner 校验（`user_id` 从登录态取，不采信 query 参数）。

### 4.4 测试与契约文件

| 文件 | 动作 | 说明 |
|---|---|---|
| `backend-java/src/test/java/com/verbot/task/service/TaskDispatchLimiterTest.java` | 可能修改 | 其中 `SCAN_SQL` 断言（442/453 行）必须继续绿；不得为了新事件弱化 |
| `backend-java/src/test/java/com/verbot/task/service/TaskRunServiceTest.java` | 可能修改 | 事件条数/`run_ended`/`run_started` 断言 |
| `backend-java/src/test/java/com/verbot/callback/service/CallbackStatusGuardTest.java` | 可能修改 | `report_rejected` 计数/payload |
| `backend-java/src/test/java/com/verbot/task/service/TaskMandateServiceTest.java` | 可能修改 | `created/mandate_revoked` 计数 |
| `backend-java/src/test/java/com/verbot/task/service/TaskDeleteRunTest.java` | 可能修改 | 删除路径事件断言 |
| `backend-java/src/test/java/com/verbot/task/service/TaskRevokeConvergenceTest.java` | 可能修改 | `revoked_converged`/`run_ended` |
| `backend-java/src/test/java/com/verbot/task/service/TaskSupervise*Test.java` | 可能修改 | 子任务/并发事件 |
| `backend-java/src/test/java/com/verbot/callback/service/ToolResultLedgerRealDbTest.java` | 可能修改 | 工具结果事件引用 |
| `backend-java/src/test/java/com/verbot/task/service/TaskMandateBackfillRunnerRealDbTest.java` | 可能修改 | 补发路径不写 `created` 事件的既有语义 |
| `ai-python/tests/test_session_contract.py` | **必须修改（跨卡）** | 第 51 行断言 `schema.sql` 恰好 32 张表；新增 `task_event_streams` 后必须改为 33 并加入表名，否则 Python 契约测试红 |
| `ai-python/tests/test_java_callback.py` | WB-3d 修改 | 新事件上报方法的契约测试；WB-3b 不触碰 |
| `ai-python/app/services/java_callback.py`、`ai-python/app/schemas/callback.py` | WB-3d 修改 | 事件上报 DTO/方法；WB-3b 不改 Python |
| `doc/电子规划/ag/design/AG-6-事件日志与投影.md` | 可修改 | 仅状态/决策记录；不得改设计结论冒充已实施 |
| `doc/电子规划/ag/report/WB-3-报告.md` | 后续新增 | WB-3 实施报告 |

### 4.5 验收前门禁（WB-3b 开工前 / 合并前）

**开工前（签字门禁）**

- [ ] D3-D9 七项签字；D1/D2 的 W-D3 覆盖在本包确认。
- [ ] 主控批准 WB-3b 白名单扩展：`task/service/**`、`session/service/**`、`application.yml`、`ai-python/tests/test_session_contract.py` 的最小触碰点（逐文件列明，禁止顺手改其他逻辑）。
- [ ] 确认并行线文件（`ai-python/app/core/orchestrator.py`、`ai-python/tests/conftest.py`、`ai-python/tests/test_orchestrator.py`、`doc/电子规划/ag/report/G-A3-报告.md`）未被 WB-3b 触碰；若冲突，停。

**迁移门禁**

- [ ] 3307 演练库备份完成；迁移脚本先 dry-run/`EXPLAIN`，记录 `task_events` 当前行数/索引/执行计划基线（卡面 181 行需实库复核）。
- [ ] `ALTER TABLE` 使用 online DDL（`ALGORITHM=INPLACE, LOCK=NONE` 可行时）；记录锁等待/耗时；不可行则安排维护窗口，不得直接上生产。
- [ ] `task_event_streams` 空表初始化；若未来回填，必须在任何新写入前把 `next_seq` 抬到高水位；WB-3b 默认不回填。
- [ ] `schema.sql` 表数量与 `test_session_contract.py` 的 32→33 同步；表清单注释同步。
- [ ] 迁移回滚演练：逻辑回滚（停写、保留列）与物理回滚（演练库 drop 新表/新列）各一次。

**扫描器兼容门禁**

- [ ] `TaskDispatchQueueScanner.SCAN_SQL` 文本不变（除非单独批准）；`TaskDispatchLimiterTest` 中 `SCAN_SQL` 两条断言绿。
- [ ] 迁移前后对 `SCAN_SQL` 做 `EXPLAIN`，确认仍走 `task_events` 的 task_id 索引，未出现全表扫描/临时表退化。
- [ ] 构造“queued 后无 dispatched”“queued 后有 dispatched”“同任务多条 queued 只取最新”三种数据，验证补位语义不变。
- [ ] 监控新增事件写入后扫描延迟；若加 `idx_task_events_task_type_id`，记录写放大与收益。

**事件语义门禁**

- [ ] 重复 `event_id` 幂等：同事件重投只落一行，返回已存在 `seq`；冲突语义返回 4xx 且保留首条。
- [ ] `stream_seq` 单调：同 stream 并发写入不重复/不回退；不同 stream 互不阻塞；首次创建竞态可重试。
- [ ] 16KB 单事件拒绝、256KB 批次拒绝、未知 `schema_version` 主版本拒绝、禁止字段拒绝。
- [ ] 关键事件 fail-closed：事件写失败 → 业务事务回滚 / 回调 5xx / Effect 重试；非关键 best-effort 有计数与 `evidence_gap`。
- [ ] 批量单批单事务（D5-A）与 `best_effort` 部分成功（仅非关键）各有测试。
- [ ] `contracts/ws/events.md`、`ai-python/app/schemas/ws_events.py` diff 为空；12 个 WS 事件未变。
- [ ] `contracts/openapi/python-internal.yaml` diff 为空（D3-A）。
- [ ] 现有 Java 测试全绿；Python 契约测试全绿；不新增依赖、不新增服务。
- [ ] 不连接生产库、不读取密钥、不重启服务、不起真壳；迁移只在 3307 演练库。
- [ ] V-4 证据必须来自 WB-3b 上线后**新创建**的任务；legacy 任务没有 canonical `stream_seq`，不得用历史任务冒充“顺序可回放”。

---

## 5. 签字区

> 签字表示同意本包的**建议与迁移边界**，不代表代码已实施。未签字项不得进入 WB-3b。

| 决策 | 建议摘要 | 批准人 | 签字 | 日期 | 状态 |
|---|---|---|---|---|---|
| D1 | 升级 `task_events`，不建新日志表 | AG-ARCH（主控联签） | 主控（用户授权） | 2026-11-22 | 已签（按建议） |
| D2 | 保持 `task_id NOT NULL`，事件 task-scoped | AG-ARCH | 主控（用户授权） | 2026-11-22 | 已签（按建议） |
| D3 | Java 导出 JSONL；A 离线导出优先 | AG-ARCH + SE-0 | 主控（用户授权） | 2026-11-22 | 已签（按建议） |
| D4 | 180 天口径；WB-3b 不删除/不分区；运营事件不删 | AG-ARCH + 主控 | 主控（用户授权） | 2026-11-22 | 已签（按建议） |
| D5 | 关键 fail-closed；批次默认单批单事务；best-effort 显式 | SE-0 + AG-ARCH | 主控（用户授权） | 2026-11-22 | 已签（按建议） |
| D6 | `write-user-message=true`，Java 写普通 user；事件只引用 | 主控 + AG-ARCH | 主控（用户授权） | 2026-11-22 | 已签（按建议） |
| D7 | clarify Q&A 补 `conversation_logs`；事件引用；前端去重前置 | SE-0 + AG-ARCH + 主控 | 主控（用户授权） | 2026-11-22 | 已签（按建议） |
| D8 | checkpoint 仅 interrupt/resume + run 起止 | AG-ARCH | 主控（用户授权） | 2026-11-22 | 已签（按建议） |
| D9 | 新增 `contracts/events/canonical-events.yaml` | AG-ARCH | 主控（用户授权） | 2026-11-22 | 已签（按建议） |

**主控确认（WB-3b 白名单扩展）**：已批准（2026-11-22）——`backend-java/**/task/service/**`、`backend-java/**/session/service/**`、`application.yml`、`ai-python/tests/test_session_contract.py` 表数量 32→33。

**并行线隔离确认**：____________________  日期：__________

---

## 6. 未验证 / 未实测

> 以下项不得在 WB-3b/WB-3 报告中写成“已通过”。

1. **未连接数据库**：`task_events` 当前行数（卡面 181）、索引统计、数据分布、payload 是否含 PII，均未实库复核。
2. **未执行迁移**：additive 列、`task_event_streams`、索引、online DDL 锁/耗时均未实测；`EXPLAIN` 未跑。
3. **未跑扫描器**：新增事件量对 `TaskDispatchQueueScanner` 的延迟影响、`idx_task_events_task_type_id` 的收益、写放大均未实测。
4. **未跑 Java/Python 测试**：本包只做静态阅读；`mvn test`、`pytest`、契约测试均未执行。
5. **未验证 `write-user-message=true` 的双写**：普通 user / steer user 两条路径的运行时行为未复现；静态阅读显示 Python 只回传 assistant + steered user，但以真后端为准。
6. **未验证 clarify 落库后的前端行为**：SE-6F 对“持久化 assistant clarify 消息 + WS clarify 卡”的去重/幂等未做前端实测；可能重复渲染。
7. **未验证 `checkpoint_id` 可得性**：LangGraph API 是否返回稳定 `checkpoint_id` 未核对；不可得时只能写 NULL + thread/node/seq_hint。
8. **未实测 MySQL 分区限制**：本包关于“分区键必须包含在所有唯一键中”的结论来自 MySQL 规则，未在目标 8.x 实例上验证；因此建议 WB-3b 不做分区。
9. **未实测批量上报**：16KB/256KB 限制、单批事务锁时间、Effect 重试整批、dead-letter 行为均未跑。
10. **未实测事件量/容量**：AG-6 §10.3 的 50-200 条/任务、5-20 万行/天、180 天千万级均为估算，未实测。
11. **未验证 `event_type` 32 长度**：本包静态统计现有/提案类型最长 27 字符（`message_assistant_committed`）；未来新增类型未核对。
12. **未验证 `schema.sql` 表数量契约测试**：只读发现 `ai-python/tests/test_session_contract.py:51` 断言 32；实际改后是否还有其他契约测试断言表数量，未全仓运行确认。
13. **未验证 D3 导出器可行性**：Java 离线导出入口、JSONL 格式、`product_eval` 读取方式未实现/未联调。
14. **未验证 D7 的 request_id 确定性**：`clarify:{task_id}:{card_id}:...` 的长度/字符集与 `callback_dedup.request_id CHAR(36)` 的兼容性未实测；需在 WB-3d 校验。
15. **未验证 `task_events` 旧注释修正的影响**：只影响文档/注释，不影响运行；但若有人用注释生成 schema 文档，需同步。

---

## 7. 停手项

出现以下任一情况，WB-3a/WB-3b 必须停手并上报主控：

1. **未签字**：D3-D9 未完成签字，或 D1/D2 的 W-D3 覆盖未被本包确认 → 不得改 `contracts/**`、`database/**`、`backend-java/**`。
2. **白名单未扩**：需要修改 `task/service/**`、`session/service/**`、`application.yml`、`ai-python/tests/test_session_contract.py` 但主控未批准 → 停，贴文件与最小 diff 需求。
3. **扫描器语义/性能被改变**：迁移需要改 `queued`/`dispatched` 字符串、改 `idx_task_events_task`、把 `id` 比较改成 `stream_seq`、或 `EXPLAIN` 显示退化且无法缓解 → 停。
4. **需要改既有列**：需要把 `task_id` 改 NULL、改 `event_type` 宽度/类型、改 `created_at`、drop/rename 既有列或索引 → 停，另立 L1。
5. **需要历史回填**：WB-3b 默认不回填；若必须回填（P2 历史审计），需单独批准，且必须在任何新写入前初始化 `task_event_streams` 高水位 → 未批准则停。
6. **需要分区/自动删除**：D4 未批准清理/分区，或分区要求重建主键/唯一键 → 停。
7. **需要改前端/WS/SE-5/6/7**：clarify 去重、steer 展示、消息时间线等若必须改前端或 `contracts/ws/events.md` → 停；WB-3 不改前端与 WS。
8. **需要新依赖/新服务/新 LLM 调用**：事件 registry 解析、导出、投影若需要新库/新服务 → 停，先报依赖评审。
9. **需要真实 DB/生产库/密钥**：需要连接生产库、读取/回显 token/Key、重启/kill 服务、起真壳、Docker → 停。
10. **payload 超限/敏感原文**：单事件 >16KB、需要存完整消息/命令/堆栈/密钥 → 停，改引用或受限副本。
11. **并行线冲突**：`ai-python/app/core/orchestrator.py`、`ai-python/tests/conftest.py`、`ai-python/tests/test_orchestrator.py`、`doc/电子规划/ag/report/G-A3-报告.md` 有未提交改动且与 WB-3b 冲突 → 停，贴冲突点，不触碰。
12. **git 操作**：需要 commit/push/stash/checkout/reset/clean 或 stage → 停；统一由主控提交。
13. **把设计写成已实施**：任何报告/签字页把“建议 DDL/接口/事件”写成“已上线/已通过” → 停，纠正措辞。

---

## 附录 A · 建议 DDL 草图（未执行）

> 仅用于评审；最终以 AG-ARCH 批准的 migration 为准。**不包含** `MODIFY event_type`、不包含分区、不包含历史回填。

```sql
-- 1) task_events additive 列（全部可空；schema_version 有默认）
ALTER TABLE task_events
  ADD COLUMN event_id       VARCHAR(64)  NULL COMMENT '幂等键 evt-<sha256前32hex>',
  ADD COLUMN stream_id      VARCHAR(96)  NULL COMMENT 'session:{id} / task:{id}',
  ADD COLUMN stream_seq     BIGINT       NULL COMMENT 'Java ingest 分配的 per-stream 序',
  ADD COLUMN session_id     VARCHAR(64)  NULL COMMENT '会话流；legacy 为空',
  ADD COLUMN user_id        BIGINT UNSIGNED NULL COMMENT '归属用户（Java 反查，不采信回调自报）',
  ADD COLUMN agent_id       BIGINT UNSIGNED NULL COMMENT '执行 Agent',
  ADD COLUMN correlation_id VARCHAR(64)  NULL COMMENT 'run_id/request_id/card_id/client_message_id',
  ADD COLUMN schema_version SMALLINT     NOT NULL DEFAULT 0 COMMENT '0=legacy/旧 INSERT，1=canonical v1',
  ADD COLUMN occurred_at    DATETIME(3)  NULL COMMENT '产生方时间；排序仍用 stream_seq';

-- 2) per-stream 计数器（不是日志；只做 seq 分配）
CREATE TABLE IF NOT EXISTS task_event_streams (
  stream_id  VARCHAR(96) NOT NULL,
  next_seq   BIGINT      NOT NULL DEFAULT 0,
  updated_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
  PRIMARY KEY (stream_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci COMMENT='事件流序号分配器';

-- 3) 索引：新列全为 NULL 的 legacy 行不冲突；NOT NULL 延后到全部 writer 迁移后
-- ALTER TABLE task_events ADD UNIQUE KEY uk_task_events_event_id (event_id);
-- ALTER TABLE task_events ADD UNIQUE KEY uk_task_events_stream_seq (stream_id, stream_seq);
-- 可选（需 EXPLAIN/压测证据）：
-- ALTER TABLE task_events ADD KEY idx_task_events_session (session_id, stream_seq);
-- ALTER TABLE task_events ADD KEY idx_task_events_task_type_id (task_id, event_type, id);
```

**明确不做**：`MODIFY COLUMN event_type VARCHAR(48)`（建议延后）；`NOT NULL` 化 `event_id/stream_id/stream_seq`（延后）；`PARTITION BY`（另立 L1）；回填/UPDATE/DELETE 旧行（另立 L1）。

## 附录 B · 证据索引（文件:行）

| 证据 | 位置 |
|---|---|
| `task_events` 表定义 | `database/schema.sql:889-901` |
| `task_runs` 表定义 | `database/schema.sql:865-887` |
| `conversation_logs` 表定义 | `database/schema.sql:290-308` |
| `tool_result_events` 表定义 | `database/schema.sql:955-1004` |
| 扫描器 SQL | `backend-java/src/main/java/com/verbot/task/service/TaskDispatchQueueScanner.java:35-46` |
| `TaskRunService` 事件写入与事务 | `backend-java/src/main/java/com/verbot/task/service/TaskRunService.java:55-63, 117-118, 141-142, 171-172, 184-190, 208-209, 248-249, 364-366, 424-430` |
| `TaskMandateService` 事件写入 | `backend-java/src/main/java/com/verbot/task/service/TaskMandateService.java:62-66, 110-113, 220-245, 257-277, 358-364` |
| `revoked_converged` | `backend-java/src/main/java/com/verbot/task/service/TaskWriteTxService.java:57, 384-407` |
| `slot_reclaimed` | `backend-java/src/main/java/com/verbot/task/service/TaskDispatchLimiter.java:270-306` |
| `report_rejected` | `backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java:97, 134, 496-507` |
| `conversation_logs` 回调写入 | `backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java:588-615` |
| `write-user-message` 默认值 | `backend-java/src/main/resources/application.yml:187` |
| `SessionMessageServiceImpl` 开关 | `backend-java/src/main/java/com/verbot/session/service/SessionMessageServiceImpl.java:48, 61-63, 164-167` |
| Python 只回传 assistant | `ai-python/app/core/orchestrator.py:823-827` |
| steer user 回调 | `ai-python/app/core/orchestrator.py:2890-2902` |
| 表数量契约测试 | `ai-python/tests/test_session_contract.py:48-63`（第 51 行断言 32） |
| 扫描器 SQL 测试 | `backend-java/src/test/java/com/verbot/task/service/TaskDispatchLimiterTest.java:442, 453` |
| 回调通道/鉴权 | `backend-java/src/main/java/com/verbot/common/config/InternalKeyConfig.java:32`、`SaTokenConfig.java:41-52` |
| WB-3 卡（批次/白名单/验收） | `doc/电子规划/ag/cards/WB-3-EVENTLOG-IMPL.md:16, 30, 46-53, 57-64` |
| W-D3 裁决 | `doc/电子规划/ag/AG-WaveB-派发说明.md:74, 81-84` |
| AG-6 设计（D1-D9/迁移/附录） | `doc/电子规划/ag/design/AG-6-事件日志与投影.md:366-407, 662-734, 739-751, 843-891` |