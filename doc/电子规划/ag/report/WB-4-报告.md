# WB-4 · Jobs/Scheduler 增强（失败可见 + 补跑策略 + 事件接入）— 执行报告

- 卡面：`doc/电子规划/ag/cards/WB-4-JOBS.md`（W-D3 已批准、W-D5 首批范围已签）
- Worktree：`C:/Users/Lenovo/Desktop/Verbot-worktrees/wb4`（分支 `feat/wb4-jobs-close`，基线 master `e31c2d0`，开工 `git status` 干净）
- 状态：**实现 + 定向测试完成，未 commit / push / stash / reset / checkout / clean**
- 结论：`scheduled_tasks` 三列失败可见已落地（additive migration + Java/API/UI）；补跑策略固定为「跳过错过点、从 now 算下一次」并用测试钉住；run-now 与自动派发共用 `next_run_at` CAS 互斥；事件接入按 W-D3 边界**部分闭合**（成功派发复用既有 `task_events(dispatched)`；失败无 task_id 不入事件表，标注未闭合）。
- 真库 migration 应用、真库验证、daily/interval 真跑、UI 截图：**均未执行，待主控统一执行**（见 §4）。

---

## 1. 改了哪些文件

### 1.1 DB（additive，仅新 migration + rollback）

| 文件 | 变更 |
|---|---|
| `database/migrations/2026-11-23_scheduled_tasks_last_status.sql`（新） | `scheduled_tasks` 追加 `last_status varchar(16) NULL`、`last_error varchar(500) NULL`、`last_attempt_at datetime NULL`；全部可空、不回填、不加索引；3 列追加表尾（MySQL 8 可 INSTANT，不用 AFTER 引用同语句新列） |
| `database/migrations/2026-11-23_scheduled_tasks_last_status_rollback.sql`（新） | 一次性 `DROP` 三列（先 `last_attempt_at`→`last_error`→`last_status`），注明仅演练库、生产优先逻辑回滚 |

> `database/schema.sql` 的 `scheduled_tasks` 已由主控在验收时同步补三列（见 §5 第 6 条）。

### 1.2 Java（仅 `com/verbot/schedule/**` 与其测试）

| 文件 | 变更 |
|---|---|
| `.../schedule/entity/ScheduledTask.java` | 追加 `lastStatus/lastError/lastAttemptAt` 字段与 getter/setter |
| `.../schedule/dto/ScheduledTaskItem.java` | record 尾部追加 `lastStatus/lastError/lastAttemptAt`（additive，字段顺序只在末尾） |
| `.../schedule/service/ScheduleServiceImpl.java` | ① `dispatchDue` 认领后记录尝试：成功 `succeeded`+清空错误+`last_attempt_at`；失败 `failed`+错误截断≤500；② 新增 `recordFailure/finishRun/truncateError`（用 `lambdaUpdate` 才能把 `last_error` 置 NULL，`updateById` 默认忽略 null）；③ `runNow` 改为先做与自动派发同源的 `next_run_at` CAS（暂停任务也允许手动运行、不写 `last_run_at`），认领失败返回 42901 且不建任务；派发失败不抛（抛出会回滚失败记录），改为落 `failed` 并返回行内状态；④ 删除旧 `markRun`（其「到期才推进 next_run_at」语义已并入认领） |
| `.../schedule/service/ScheduledTaskRunner.java` | 未改（保持 60s fixedDelay 扫描） |
| `backend-java/src/test/java/com/verbot/schedule/service/ScheduleServiceImplTest.java` | 12 例（原 4 例改写 + 新增 8 例）：多实例 CAS 单赢家、失败可见/错误截断、跨 3 周期只派发一次、run-now 互斥/成功/未到点/失败不抛、`truncateError` 兜底 |

### 1.3 契约（schedule item additive）

| 文件 | 变更 |
|---|---|
| `contracts/openapi/java-api.yaml` | `ScheduledTaskItem` 追加 `last_status`（nullable，succeeded/failed）、`last_error`（nullable，maxLength 500）、`last_attempt_at`（nullable date-time）。仅 additive，无删除/改类型 |

### 1.4 前端（只改 Schedules.vue / api/schedule.ts + 必要 vitest）

| 文件 | 变更 |
|---|---|
| `frontend/src/api/schedule.ts` | `ScheduledTaskItem` 追加 `last_status: ScheduleLastStatus \| null`、`last_error: string \| null`、`last_attempt_at: string \| null`；新增 `export type ScheduleLastStatus = 'succeeded' \| 'failed'` |
| `frontend/src/views/Schedules.vue` | 「下次执行」列 `150→190`，行内新增失败徽标（`.sc-fail` 红点 + 「上次失败」+ 错误摘要单行省略，完整原因在 `title`）；失败时不再显示「上次 x/尚未运行」，成功/从未失败保持原文案；`run_now` 收到 `last_status=failed` 时 `ElMessage.error('派发失败：…')` 并 return（不假成功、不跳旧任务）；IA/操作列/其它页面未动 |
| `frontend/tests/wb4-schedules-failure.spec.ts`（新） | 6 例源码门禁：API 三字段可空 + 状态枚举；失败样本类型；无新端点/WS；`.vue` 仅 failed 显示徽标+错误摘要+title；run_now 失败分支在 success 前 return；操作列未增删 |

---

## 2. 验收逐条（V-1..V-6）

| # | 判据 | 状态 | 证据 |
|---|---|---|---|
| V-1 | migration 应用/回滚；API 返回新字段 | **代码完成 / 实库待主控** | migration + rollback 脚本已建；DTO/entity/`toItem` 承接三字段（`ScheduleServiceImplTest#dispatchDue_claimWins…` 断言 item/实体三字段，`capturedSqlSets` 断言 SET 含 `last_status/last_error/last_attempt_at`）。**未在 3307 执行、未回滚演练** |
| V-2 | 派发成功/失败均可见（UI 徽标 + 错误摘要） | **代码完成 / 真跑截图待主控** | 后端成功清 `last_error`、失败写 `failed`+截断原因；`Schedules.vue` 行内徽标+摘要；vitest 源码门禁 6/6 通过。**无真库数据、无浏览器截图** |
| V-3 | 停机跨 3 个周期后恢复：只推进 1 次、不并发补跑 | **单测固定 / 真跑待主控** | `dispatchDue_missedSeveralPeriods_dispatchesOnceAndSkipsToNext`：`next_run_at` 早 3 天 → 只派发 1 次、`run_count=1`、next 为未来最近 09:00（策略=跳过错过点，不 run-once 补跑，未改现实现） |
| V-4 | 多实例 CAS 不重复；坏任务不每分钟重试 | **单测固定** | `dispatchDue_twoInstances_onlyCasWinnerDispatches`（CAS 1/0 → 只 1 次 `createAndDispatch`）、`dispatchDue_claimLost_skipsDispatch`、`dispatchDue_dispatchFails_recordsFailureAndSkips`（失败仍推进 `next_run_at`，不会每分钟重试） |
| V-5 | run-now 与自动派发同任务互斥 | **单测固定 / 真跑待主控** | 现实现原本**缺失**（run-now 不认领、只读后直接派发）。现改为 `runNow` 与 `dispatchDue` 共用 `next_run_at` CAS（`claimForRunNow`，不新造锁/框架）：`runNow_autoDispatchAlreadyClaimed_isRejectedWithoutDispatch`（自动先认领 → 42901、0 次建任务）、`runNow_claimWins…`（手动先认领 → 到期点推进到未来）；run-now 在事务内持行锁到提交，自动派发的同点 CAS 必然失败 |
| V-6 | 事件接入按 W-D3 边界处理并标注未闭合项 | **部分闭合** | 见 §3。成功派发**已**经既有链路进 `task_events`（`TaskRunService.startRun` 写 `dispatched`，task_id=新任务，payload=`attempt_no`）；失败无 task_id → 按 W-D3 的 `task_events.task_id NOT NULL` 边界**不写**，只落三列 + 应用日志（`WARN 定时任务派发失败…`）。`schedule.dispatched` 独立事件类型**未新增**（理由见 §3），标注未闭合 |

---

## 3. 事件接入（W-D3 边界）核对结论

核对只读文件：`event/service/EventStore.java`、`EventRegistry.java`、`event/service/EventIngestService.java`、`task/service/TaskRunService.java`、`database/migrations/2026-11-22_agent_event_log.sql`。

1. **成功派发已在事件日志里，且无需新协议**：`ScheduleServiceImpl.dispatch` → `TaskService.createAndDispatch` → `execute` → `TaskRunService.startRun` 在**同一调用链**写 `task_events(event_type='dispatched', task_id=新任务, run_id, payload={"attempt_no":N}, actor='system')`，并经 `EventStore` 写 canonical envelope（event_id/stream/seq）。即「schedule 派发成功 → 新任务 dispatched 事件」已满足 `task_id=新任务`。
2. **未新增 `schedule.dispatched` 类型**：事件类型必须先在 `EventRegistry` + `contracts/events/canonical-events.yaml` 登记（未登记类型 ingest 一律 400，`EventRegistryContractTest` 对拍 YAML）。两者均在 WB-4 可写白名单之外（本卡只允许 `schedule/**`、契约只允许 schedule item additive），硬塞未登记类型等于私扩协议，故**不加**；也不重复写一条 `dispatched`（会与既有事件重复、且 run_id/attempt_no 只能伪造）。
3. **失败事件未闭合**：失败发生在建任务之前/之中，没有 task_id；按 W-D3 `task_events.task_id NOT NULL` 不能落表，`EventStore` 也无法伪造 scope。现只写 `scheduled_tasks.last_status/last_error/last_attempt_at` + 应用日志。后续需要「schedule stream（task_id 可空或 schedule:{id} stream）」扩展事件日志契约后另卡并入。
4. **run-now 事件**：成功同样经新任务的 `dispatched` 事件可见；失败同 §3.3。**未闭合项与 3 相同**。

---

## 4. 测试与检查（原始数字）

| 项 | 命令 | 结果 |
|---|---|---|
| Java 定向 | `mvn -o -Dtest='Schedule*Test' test`（backend-java） | `Tests run: 12, Failures: 0, Errors: 0, Skipped: 0`；BUILD SUCCESS |
| 前端定向 | `vitest run tests/wb4-schedules-failure.spec.ts` | `Test Files 1 passed (1)`，`Tests 6 passed (6)` |
| 前端类型 | `npm run type-check` | 通过（无输出错误） |
| 前端测试类型 | `npm run type-check:tests` | 通过（无输出错误） |

说明：
- Java 只跑定向 `Schedule*Test`，未跑全量；前端只跑定向 spec，未跑全量套件（按卡由主控最后串行跑全量）。
- 本 worktree 的 `frontend/node_modules` 不存在，为跑定向 vitest 临时创建了**只读 junction** 指向主检出 `frontend/node_modules`（`node_modules/` 已在 .gitignore）；未安装/升级任何依赖、未改主检出文件，测试后已移除（见 §6）。
- CRLF 警告照旧（既有文件为 CRLF；vitest 多行断言已按 LF 归一，避免行尾风格假失败）。

---

## 5. 待主控统一执行（未做、不伪造）

1. **migration 应用**：**已完成（主控 2026-11-23）**。先备份 `scheduled_tasks` 到 `.run/wb4/scheduled_tasks_backup.sql`（0 行）；对 3307 `verbot` 执行 `2026-11-23_scheduled_tasks_last_status.sql`，`information_schema` 确认三列存在（varchar(16)/varchar(500)/datetime，均 NULL 可空），基线行数仍为 0。
2. **回滚演练**：**已完成（主控 2026-11-23）**。执行 rollback 后三列计数为 0；随即重新应用并再次确认三列存在、既有 `last_run_at/last_task_id` 未受影响。
3. **真库验证**：`SHOW COLUMNS FROM scheduled_tasks LIKE 'last_%';`；创建/暂停一个 daily 任务，手工把 `next_run_at` 设为过去并让坏 Agent/坏工作区触发失败，确认 `last_status='failed'`、`last_error` 非空且≤500、`last_attempt_at` 更新、`next_run_at` 已推进（不每分钟重试）。
4. **真跑**：daily 与 interval 各一次正常派发（确认 `last_status='succeeded'`、`last_error IS NULL`、`last_task_id` 指向新任务、`task_events(dispatched)` 有对应行）。
5. **截图**：`Schedules.vue` 失败徽标 + 错误摘要（含 hover title）与「立即运行」失败 toast。
6. **schema.sql 回填**：已由主控在验收时同步：`database/schema.sql` 的 `scheduled_tasks` 定义补三列（与 migration 同口径，列尾追加）。

---

## 6. 未闭合 / 风险与边界说明

1. **schema.sql 已同步**：`database/schema.sql` 的 `scheduled_tasks` 已补三列（主控验收时回填），建库真源与 migration 一致；实库应用仍待主控执行。
2. **失败事件未进 `task_events`**：受 `task_id NOT NULL` 与事件类型 registry/契约白名单限制（§3），失败仅有行内字段 + 日志；schedule stream 事件延后。
3. **API 语义变化（run-now）**：派发失败由「HTTP 错误」改为 200 + `last_status=failed`（否则事务回滚会把失败记录一起回滚，用户看不到行内状态）；前端已改为按 `last_status` 弹错误。认领失败新增 42901（`TOO_MANY_REQUESTS`，冻结码表内）——前端按统一错误提示展示。
4. **run-now 事务内持行锁**：`runNow` 仍 `@Transactional`，认领 UPDATE 的行锁持有到提交（含 Python 下发耗时）。这是「用现有行锁互斥」的直接结果；最坏情况延迟自动扫描的同一行一个下发周期（有界）。未新造锁/调度框架。
5. **run-now vs run-now**：同一到期点两个并发手动点击也只会有一个成功（CAS）；未到点时的两次手动点击仍都派发（用户显式意图，卡只要求 run-now 与自动派发互斥）。
6. **`last_run_at` 语义**：自动派发沿用「认领即写 last_run_at」（原有行为，失败也算一次尝试）；run-now 只在成功后写。
7. **失败不增加 `run_count`**（沿用原语义，`run_count` 是成功派发次数）；失败次数可由 `last_attempt_at` 观测，不做统计看板（Wave C 非目标）。
8. 未改任务执行器/权限/通知/WS/其它页面/Python/依赖；未 commit/push；未动 3307/6380 服务。

---

## 7. 合规自查

- 改动文件全部在允许清单：`database/**`（仅新 migration+rollback）、`backend-java/**/schedule/**` 与其测试、`frontend/src/views/Schedules.vue`、`frontend/src/api/schedule.ts`、新增 `frontend/tests/wb4-schedules-failure.spec.ts`、`contracts/openapi/java-api.yaml`（仅 schedule item additive）、本报告。
- 未读/未输出任何 `.env`/密钥/Token；未执行 DB migration；未重启/杀服务；未新增依赖（无 Quartz 等）；未跑全量套件。