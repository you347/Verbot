# K2-TRIGGER 事件触发与自主任务执行（AA-15 + AA-09）

## 目标

- 任务终态（done/error/cancelled）与目标 `next_action_at` 到期 → `agent_inbox`（去重）；
- `AutonomyScheduler` EXECUTE 在 `autonomy.execution.enabled=true` 时创建真实任务（复用 TaskService），否则降级 PROPOSE/Outbox；
- 自主任务可追溯（goal_id/trigger_type）、可取消；重复事件不重复建任务。

## 允许修改

- 新增 `database/migrations/2026-11-29_autonomy_task_goal.sql` + rollback、schema.sql（给 `task_runs` 加 `goal_id`/`trigger_type`/`autonomy_level`，additive）
- `backend-java/.../autonomy/trigger/**`
- `autonomy/scheduler/**`（仅 EXECUTE 分支/注入 launcher）
- 必要的 `TaskRun`/`TaskRunService` additive 读取/写入（不改状态机）
- `application.yml`（`verbot.autonomy.execution.enabled` 等）
- 测试；报告 `doc/电子规划/ag/report/K2-TRIGGER-报告.md`

## 禁止修改

- 契约/既有 API 语义、goal/inbox/outbox 核心、Python/前端、EventRegistry（K2-MEMORY 单写）

## 实现

1. `TaskCompletionTrigger`（@Scheduled，默认 30s，开关 `autonomy.enabled`）：
   - 扫描近期终态 tasks + 当前 run.goal_id；写 inbox `event_type=task_done`，dedupe=sha256(`task_done|task|task:{id}:run:{run}:{status}|user`)；
   - 无 goal_id 的任务跳过。
2. `GoalTimerTrigger`：扫描 active goals `next_action_at<=now`；写 inbox `event_type=timer`，dedupe 含 goal/next_action；不推进 next_action（由目标更新/用户/后续 Reflect 决定）。
3. `AutonomyTaskLauncher`：
   - `execution.enabled=false` → 返回不可执行（由 scheduler 降级 PROPOSE）；
   - true 且 goal 有 agent_id/agent workspace → `TaskService.createAndDispatch` 创建任务，写 `task_runs.goal_id/trigger_type='autonomy'`；把 task 关联 goal.current_task_id；返回 task_id；
   - 参数：title=goal.title、input_text=goal.objective+success_criteria、command_mode=goal、agent/workspace 从 Agent 配置。
4. Scheduler EXECUTE：调用 launcher；成功 ack done + outbox 通知；失败降级 PROPOSE（同 goal 唯一）并记录错误，不重复。
5. 测试：task_done/timer 去重；无 goal 跳过；EXECUTE 关闭降级；开启创建任务并回填 run.goal_id；重复事件不重复任务；跨用户隔离。

## Gate

`mvn -q -Dtest='Autonomy*Trigger*Test,AutonomyScheduler*Test,EventRegistryContractTest' test`；真实 E2E 由 K2-G；报告。