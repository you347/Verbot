# WB-4 · Jobs/Scheduler 增强（失败可见 + 补跑策略 + 事件接入）

- 现状（现采）：`scheduled_tasks` + `ScheduleController`（list/create/update/delete/run-now）+ `ScheduledTaskRunner`（60s 扫描、CAS 认领）+ `Schedules.vue`（启停/立即运行/编辑）已存在；kind 支持 daily/weekly/interval；**派发失败只写日志并跳过本次**，用户不可见。
- 依赖：W-D3（事件日志 L1 批准）后的事件接入；WB-3b/c 完成；W-D5 范围裁决。

## 1. 目标 / 非目标

### 目标（首批）

1. **失败可见**：`scheduled_tasks` additive 记录最近一次派发结果（`last_status` / `last_error` / `last_attempt_at`），API 与 `Schedules.vue` 展示；
2. **补跑策略明确**：服务停机错过的到期点，采用**合并为一次**（run once）或**跳过**，写成显式策略 + 测试；当前 `computeNext(task, now)` 行为需核对并固定；
3. **事件接入**：派发成功/失败/手动 run-now 进入事件日志；若 WB-3 的 `task_id NOT NULL` 边界不允许 schedule 事件，则先落到 `scheduled_tasks` 字段 + 应用日志，事件接入延后并标注；
4. **回归**：多实例 CAS 不重复派发；坏任务不每分钟重试；`run-now` 与自动派发互斥（同任务同时只跑一条）。

### 非目标

- 不做 cron/月度/复杂表达式；
- 不做自动重试风暴（失败可见 + 手动 run-now 已够首批）；
- 不做 Jobs 看板/统计分析（Wave C）；
- 不改任务执行器/权限/通知语义。

## 2. 方案要点

- **DB（additive，需 W-D3 批准）**：`scheduled_tasks` 增 `last_status varchar(16) NULL`、`last_error varchar(500) NULL`、`last_attempt_at datetime NULL`；migration 可回滚；表数量契约不变。
- **派发**：`dispatchDue` 在 claim 后记录尝试；成功写 `last_status=succeeded` + `last_task_id`；失败写 `failed` + 截断错误（≤500），不改变既有“跳到下一次”的节奏。
- **补跑**：固定策略=**跳过错过点，从 now 计算下一次**（与现实现一致）；若产品要 run-once 补跑，另卡。测试覆盖停机跨多个周期只推进一次。
- **API/UI**：`ScheduledTaskItem` additive 返回 last_status/last_error/last_attempt_at；`Schedules.vue` 行内显示失败徽标与错误摘要；不重排 IA。
- **事件**：成功派发事件 `schedule.dispatched`（task_id=新任务）可进 `task_events`；失败无 task_id，按 WB-3 D2 边界**不入 task_events**，先留字段/日志，待事件日志扩展 schedule stream 再并入（明确标注未闭合）。
- **并发**：保持 CAS 认领；`run-now` 与自动派发同任务互斥（以任务非终态或行锁策略实现，需核对现有实现，禁止新造锁）。

## 3. 可写白名单

- `database/**`（仅上述 3 列 migration + schema）
- `backend-java/**/schedule/**`、对应测试
- `frontend/src/views/Schedules.vue`、`frontend/src/api/schedule.ts`、必要 vitest
- `contracts/openapi/java-api.yaml`（schedule item additive 字段，需批准）
- `doc/电子规划/ag/report/WB-4-报告.md`
- 不改任务执行器/权限/通知/WS；不改其它页面。

## 4. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | migration 应用/回滚；API 返回新字段 | 实库 + 单测 |
| V-2 | 派发成功/失败均可见（UI 徽标 + 错误摘要） | 任务/截图/接口 |
| V-3 | 停机跨 3 个周期后恢复：只推进 1 次、不并发补跑 | 单测/真跑记录 |
| V-4 | 多实例 CAS 不重复；坏任务不每分钟重试 | 现有测试 + 新增 |
| V-5 | run-now 与自动派发同任务互斥 | 测试/真跑 |
| V-6 | 事件接入按 W-D3 边界处理并标注未闭合项 | 报告 |

## 5. 停手

- W-D3 未批准 → 不做 DB/契约改动（本卡暂停）；
- 需要改任务执行器/通知/权限/WS → 停；
- 需要新调度依赖（Quartz 等）→ 停；
- 与 WB-3 Java 文件冲突 → 停，贴冲突点。