# K2-TRIGGER 事件触发与自主任务执行报告

- 日期：2026-11-29
- 结论：**第一切片完成**。任务终态和目标定时事件可进入 Inbox；Scheduler 在开关开启时复用 `TaskService.createAndDispatch` 创建真实任务，失败降级提案。
- 真源：`doc/电子规划/ag/cards/K2-TRIGGER.md`、`doc/电子规划/ag/design/R-Batch5-AA-Phase2-规划.md`。

## 1. 交付

### 1.1 触发器

- `GoalTimerTrigger`：扫描 active、未过期且 `next_action_at<=now` 的目标，写 `event_type=timer`。
- `TaskCompletionTrigger`：扫描近期终态任务及当前 run，仅处理已关联 `goal_id` 的自主任务，写 `event_type=task_done`。
- 两类事件均按 `event_type|source|source_id|user_id` 去重，单条写入失败隔离，不中断整轮扫描。

### 1.2 调度执行

- `AutonomyTaskLauncher` 复用 `TaskService.createAndDispatch`，不新建执行器、不直连 Python。
- 创建前校验目标 active、Agent 归属、未删除和 workspace 非空。
- 目标已有非终态 `current_task_id` 时复用任务，避免重复创建。
- 创建后回填 `task_runs.goal_id/trigger_type='autonomy'/autonomy_level` 和 `agent_goals.current_task_id`。
- `execution.enabled=false` 时只发 Outbox 通知；开启后成功建任务，失败降级同目标唯一提案。

### 1.3 数据迁移

- 新增 `database/migrations/2026-11-29_autonomy_task_goal.sql` 与 rollback。
- `task_runs` additive 增加 `goal_id/trigger_type/autonomy_level` 和 `idx_task_runs_goal`。
- 已在隔离库 `verbot_test` 应用，31/31 迁移登记通过；未改 dev 库 `verbot`。

## 2. 真实 E2E 证据

隔离环境：Java :8082 + Python :8000 + MySQL `verbot_test`，Autonomy/Scheduler/Execution 临时开启，测试用户与 Agent 均为测试夹具。

```text
[PASS] login http=200
[PASS] goal-create http=200
[PASS] timer-created-task goal=736 task=10819303831
[PASS] run-trace {'goal_id': 736, 'trigger_type': 'autonomy', 'autonomy_level': 'L2', 'state': 'pending', 'ended_reason': None}
[PASS] task-cancel http=200
[PASS] no-duplicate-task tasks=1
[PASS] timer-dedupe timer_events=1
[PASS] task-done-trigger task_done_events=1
[PASS] task-done-proposal pending_proposals=1
PHASE2 RESULT PASS=9 FAIL=0
```

E2E 同时验证：

- timer 事件只创建一条 Inbox 记录和一个任务。
- 自主 run 的 `goal_id/trigger_type/autonomy_level` 正确回填。
- 任务可取消。
- 任务终态产生一条 `task_done`。
- `task_done` 生成待审批提案，不自动形成无限任务链。

## 3. 测试证据

- `AutonomyGoalTimerTriggerTest`：7/7。
- `AutonomyTaskCompletionTriggerTest`：9/9。
- `AutonomySchedulerTest`：15/15。
- `AutonomySchedulerRealDbTest`：9/9。
- `Autonomy*Test,EventRegistryContractTest` 全量回归：114/114 通过。
- 定向命令：`mvn -q -f backend-java/pom.xml -Dtest='Autonomy*Trigger*Test,AutonomyScheduler*Test,EventRegistryContractTest' test`，exit 0。

## 4. E2E 暴露并修复的问题

1. **旧测试报告误报 NPE**：源码已有空值保护，重编译后 7/7、9/9 通过。
2. **timer 缺风险字段**：原payload 未标风险，被策略按 high 降级提案；补 `risk=low`。
3. **task_done 自动建任务会形成循环**：原 `risk=low` 会在任务结束后继续自动建任务；改为 `risk=medium`，L2 下走提案，等待 K2-LOOP 再开放自动续跑。
4. **测试 Key 无法解密**：隔离 E2E 使用固定测试密钥和有效 AES-GCM 密文；结束后已恢复测试库原夹具。

## 5. 未闭环与限制

- DayMind 到期提醒已接入；当前真实事件源包括 task_done、timer、daymind_reminder_due。
- K2-LOOP 已实现 L3 有界续跑、`next_action_at` 推进、次数/无进展停止；自动目标达成仍未开放。
- `AutonomyTaskLauncher` 已改为先绑定目标再派发，`startRun` 自动继承来源；DB 不可用时追溯仍无法保证。
- 无并发槽追溯由单测覆盖，未做真实并发压力 E2E。
- Autonomy、Scheduler、Execution、Loop 默认均为 false。
