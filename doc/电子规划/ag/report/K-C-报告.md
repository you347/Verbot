# K-C Autonomy Kernel 契约与迁移 报告

- 日期：2026-11-28
- 结论：**契约/DB 完成**；四表已应用到 3307 的 `verbot` 与 `verbot_test`（各两遍幂等，输出见 §5）；
  未 commit/push；未改 Java/Python 业务与前端；未清库、未打印口令。
- 真源：`doc/电子规划/ag/cards/K-C-AUTONOMY-CONTRACT.md`；
  `doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md` §2-§5；`doc/autoagent.md` §4.2/§5.1/§6。

## 1. 表 / 索引（additive，4 张；不建 agent_proposals）

| 表 | 列数 | 主键 / 唯一键 | 二级索引 |
|---|---|---|---|
| `agent_goals` | 16 | `PRIMARY(id)` | `(user_id, status)`、`(status, next_action_at)` |
| `agent_inbox` | 17 | `PRIMARY(id)`、`UNIQUE uk_agent_inbox_dedupe_key(dedupe_key)` | `(status, available_at)`、`(user_id, event_type)`、`(goal_id)` |
| `agent_policies` | 12 | `PRIMARY(id)`、`UNIQUE uk_agent_policies_scope(user_id, scope_type, scope_id)` | —（唯一键覆盖 user_id 前缀） |
| `agent_outbox` | 16 | `PRIMARY(id)`、`UNIQUE uk_agent_outbox_dedupe_key(dedupe_key)` | `(status, next_attempt_at)`、`(user_id, created_at)` |

- 状态枚举：goals `active/paused/achieved/abandoned`；inbox `pending/processing/done/dropped/failed`；
  outbox `pending/sent/failed/dead`；channel `daymind/ws/tauri/inbox`；priority `high/normal/low`。
- `agent_goals.version`、`agent_policies.version` 供 Java 乐观锁；`dedupe_key CHAR(64)` 唯一。
- `agent_inbox.source_id NOT NULL DEFAULT ''`，避免 NULL 参与去重键拼接造成漂移。
- **不建物理外键**；不建 `agent_proposals`（提案用 `agent_inbox.event_type='proposal'`）；
  同 goal pending 提案最多 1 条由服务层事务保证，不在 DB 建部分唯一索引。
- `schema.sql` 新增 K-C 增量段落，四表定义与迁移脚本逐字段一致（脚本归一化比对：4/4 `identical=True`），
  实际表数 43（39 + 4）。

## 2. API（`contracts/openapi/java-api.yaml`）

新增 tag `autonomy`；**17 个路径 / 20 个 operation**（123→140 paths，151→171 operations），
operationId 无重复，`$ref` 缺失 0，schema 200→233。

用户 JWT（12 ops）：

| 方法 | 路径 | operationId |
|---|---|---|
| GET/POST | `/api/v1/autonomy/goals` | `autonomyGoalList` / `autonomyGoalCreate` |
| GET/PATCH | `/api/v1/autonomy/goals/{id}` | `autonomyGoalGet` / `autonomyGoalPatch` |
| GET | `/api/v1/autonomy/inbox` | `autonomyInboxList` |
| POST | `/api/v1/autonomy/inbox/{id}/decision` | `autonomyInboxDecide` |
| GET | `/api/v1/autonomy/outbox` | `autonomyOutboxList` |
| GET/PUT | `/api/v1/autonomy/policies` | `autonomyPolicyGet` / `autonomyPolicyPut` |
| GET | `/api/v1/autonomy/overview` | `autonomyOverview` |
| POST | `/api/v1/autonomy/pause-all` | `autonomyPauseAll` |
| POST | `/api/v1/autonomy/resume-all` | `autonomyResumeAll` |

内部 X-Internal-Key（8 ops）：

| 方法 | 路径 | operationId |
|---|---|---|
| POST | `/api/v1/internal/inbox/events` | `internalInboxEventCreate` |
| GET | `/api/v1/internal/inbox` | `internalInboxList` |
| POST | `/api/v1/internal/inbox/{id}/claim` | `internalInboxClaim` |
| POST | `/api/v1/internal/inbox/{id}/ack` | `internalInboxAck` |
| POST | `/api/v1/internal/outbox/messages` | `internalOutboxCreate` |
| GET | `/api/v1/internal/outbox` | `internalOutboxList` |
| POST | `/api/v1/internal/outbox/{id}/mark-sent` | `internalOutboxMarkSent` |
| POST | `/api/v1/internal/outbox/{id}/mark-failed` | `internalOutboxMarkFailed` |

约定已写入契约：不存在/越权统一 404（40401，不枚举）；提案决策幂等（defer 保持 pending）；
pause/resume 幂等且只影响自主能力、不停止用户任务；内部 inbox 写入按
`sha256(event_type|source|source_id|user_id)` 幂等，claim 单赢家 + 60s 租约，ack 终态幂等；
outbox 入队按生产者 `dedupe_key` 幂等，mark-failed 重试/退避/死信。
**公共 DTO 不暴露** `claimed_by/lease_until/dedupe_key`；`AutonomyInboxItem`/`AutonomyOutboxItem`
仅保留用户可见的 `attempts/last_error`（供 Autonomy Center 显示失败原因）。
`AutonomyOverview` 含 `pending_proposals`、`autonomy_paused`、`failed_outbox`、`dead_outbox`。

## 3. 事件（`contracts/events/canonical-events.yaml`）

新增 14 个，producer=java，status=planned（由 K-J1/K-J2 实现后改 implemented）；
事件总数 52→66，名称唯一、均 ≤32 字符。payload 只含 id/枚举/计数/短码，正文不入事件。

| 事件 | critical | semantic_key | payload_required |
|---|---|---|---|
| `goal_created` | true | `goal:{goal_id}:created` | goal_id/status |
| `goal_updated` | true | `goal:{goal_id}:updated:{version}` | goal_id/status/version |
| `goal_paused` | true | `goal:{goal_id}:paused` | goal_id/status |
| `goal_resumed` | true | `goal:{goal_id}:resumed` | goal_id/status |
| `goal_achieved` | true | `goal:{goal_id}:achieved` | goal_id/status |
| `goal_abandoned` | true | `goal:{goal_id}:abandoned` | goal_id/status |
| `inbox_received` | false | `inbox:{inbox_id}:received` | inbox_id/event_type/source |
| `inbox_deduplicated` | false | `inbox:{inbox_id}:deduplicated` | inbox_id/event_type |
| `inbox_dropped` | true | `inbox:{inbox_id}:dropped` | inbox_id/event_type/reason_code |
| `inbox_decided` | true | `inbox:{inbox_id}:decided:{decision}` | inbox_id/event_type/decision |
| `outbox_queued` | false | `outbox:{outbox_id}:queued` | outbox_id/channel/status |
| `outbox_sent` | true | `outbox:{outbox_id}:sent` | outbox_id/channel/status |
| `outbox_failed` | false | `outbox:{outbox_id}:failed:{attempts}` | outbox_id/attempts/error_code |
| `outbox_dead` | true | `outbox:{outbox_id}:dead` | outbox_id/attempts/error_code |

## 4. 配置（契约口径，未改配置文件）

规划 §5 的键已冻结，供 K-J1/J2/K-S 落 `application*.yml` 与 Python 环境变量：
`verbot.autonomy.enabled=false`、`scheduler.enabled=false`、`goals.max-active-per-user=5`、
`inbox.claim-limit=20`、`inbox.lease-seconds=60`、`outbox.max-attempts=3`、
`dnd.start=22:00`、`dnd.end=08:00`；Python `AUTONOMY_ENABLED=false`、
`AUTONOMY_SCHEDULER_ENABLED=false`、`AUTONOMY_POLL_SECONDS=30`。
本卡允许修改清单不含配置文件，故未落盘。

## 5. 迁移应用（3307，verbot + verbot_test）

口令从 `scripts/dev.ps1` 读取后经 `MYSQL_PWD` 传入，未打印；未清库/未 reset。脚本经
`docker cp` 进容器执行：

```text
=== apply run1: verbot exit=0 ===
=== apply run2: verbot exit=0 ===
=== apply run1: verbot_test exit=0 ===
=== apply run2: verbot_test exit=0 ===
```

两库均登记 `schema_migrations`：`2026-11-28_autonomy_kernel.sql  0`。结构校验（两库一致）：

```text
agent_goals     16 columns
agent_inbox     17 columns
agent_policies  12 columns
agent_outbox    16 columns

agent_goals     PRIMARY(id); idx_agent_goals_user_status(user_id,status);
                idx_agent_goals_status_next(status,next_action_at)
agent_inbox     PRIMARY(id); uk_agent_inbox_dedupe_key(dedupe_key);
                idx_agent_inbox_status_available(status,available_at);
                idx_agent_inbox_user_event_type(user_id,event_type); idx_agent_inbox_goal(goal_id)
agent_policies  PRIMARY(id); uk_agent_policies_scope(user_id,scope_type,scope_id)
agent_outbox    PRIMARY(id); uk_agent_outbox_dedupe_key(dedupe_key);
                idx_agent_outbox_status_next(status,next_attempt_at);
                idx_agent_outbox_user_created(user_id,created_at)
agent_proposals count = 0（两库）
base tables (excluding schema_migrations) = 43（两库）
```

唯一键行为实测（`verbot_test`，事务内，结束 `ROLLBACK`，未留数据）：

```text
inbox_rows=1                 # 同 dedupe_key 第二次 INSERT IGNORE 未新增
policy_null_scope_rows=2     # scope_id=NULL 的两条 user scope 行均插入（MySQL 唯一索引不判 NULL）
after_rollback=0
```

回滚脚本 `2026-11-28_autonomy_kernel_rollback.sql` 已写但**未执行**（人工演练；先备份）。

## 6. 自检

| 项 | 结果 |
|---|---|
| YAML 解析（`yaml.safe_load`） | 两份均 OK；openapi 3.0.3 140 paths / 233 schemas / 171 ops；events 66 条、名称唯一 |
| OpenAPI 结构 | 20 个新 operationId 无重复；全文件 `$ref` 缺失 0；内部 8 端点均显式 `security: internalKey` |
| schema 同步 | 4/4 表定义与迁移逐字段一致；表数 43 |
| Python 契约测试 | `py -3.14 -m pytest ai-python/tests/test_session_contract.py -q` → **14 passed**（期望表数 39→43、新增四表名） |
| 迁移幂等 | 两库各 2 遍，退出码均 0；`CREATE TABLE IF NOT EXISTS`；结构/索引不变 |
| 空白检查 | `git diff --check` 退出 0（仅 Git LF→CRLF 提示） |
| 变更性质 | OpenAPI/events/schema 均为纯新增（`git diff` 删除行 0）；无 DROP/ DELETE 既有表；未 commit/push |
| Java 对拍 | `mvn -q -Dtest=EventRegistryContractTest test` → **预期红**：`expected: <52> but was: <66>`（见 §7） |

## 7. 未决 / 交接

1. **Java EventRegistry 尚未合并 14 事件**（K-C 禁止改 Java；K-J1 允许改 goal_*、K-J2 允许改
   inbox_*/outbox_*）。当前 Java catalog 52 条 vs YAML 66 条，`EventRegistryContractTest
   .registryMatchesYaml` 会红；两卡按本契约以 `implemented` 登记并同步
   `nonCriticalSetIsExplicit`（新增 `inbox_received`/`inbox_deduplicated`/`outbox_queued`/
   `outbox_failed`）后恢复对拍。
2. **user scope 策略单行无 DB 唯一保证**：`uk_agent_policies_scope` 含可空 `scope_id`，
   MySQL 不判 NULL；实测两条 NULL 行可共存。K-J2 必须在事务内保证 user scope 单行
   （或后续另立 functional index，需再走契约变更）。
3. **K-F 草案与本契约的差异**（`frontend/src/api/autonomy.ts` 为工作区未跟踪文件，本卡未改）：
   - `listPolicies()` 期望数组/`items` 信封，而本契约 GET `/autonomy/policies` 返回**单个
     user-scope 对象**（PUT 同为单对象）；K-F 需按契约改为单对象读取。
   - `AutonomyPolicy.id` 可为 null（未配置时返回默认策略）、`AutonomyLevel` 已含 L0；
     overview 字段已对齐 `pending_proposals`/`autonomy_paused`（另含 `failed_outbox`/`dead_outbox`）。
   - inbox/outbox 公共 DTO 已补 `source_id`/`attempts`/`last_error`/`next_attempt_at`，K-F 现用字段可用。
4. **内部 API  fencing**：规划未要求 inbox claim 令牌；本契约以 `claimed_by + lease_until`
   判定租约，ack 非持有者 409 `AUTONOMY_INBOX_LEASE_LOST`。如需 fencing token 需 K-J2 契约增补。
5. **回滚未演练**；生产回滚首选 `verbot.autonomy.enabled=false` 保留数据。
6. 未做真实 E2E/浏览器验证（K-G）；未改 Java/Python 业务与前端；未 commit/push。

## 8. 变更文件

- `C:\Users\Lenovo\Desktop\Verbot\database\migrations\2026-11-28_autonomy_kernel.sql`（新增）
- `C:\Users\Lenovo\Desktop\Verbot\database\migrations\2026-11-28_autonomy_kernel_rollback.sql`（新增）
- `C:\Users\Lenovo\Desktop\Verbot\database\schema.sql`（K-C 增量段落 + 表数注释）
- `C:\Users\Lenovo\Desktop\Verbot\contracts\openapi\java-api.yaml`（tag/paths/components/33 schemas）
- `C:\Users\Lenovo\Desktop\Verbot\contracts\events\canonical-events.yaml`（14 事件）
- `C:\Users\Lenovo\Desktop\Verbot\ai-python\tests\test_session_contract.py`（表数 39→43、四表名）
- `C:\Users\Lenovo\Desktop\Verbot\doc\电子规划\ag\report\K-C-报告.md`（本报告）