# R-Batch5 AutoAgent Phase 2 闭环报告

- 日期：2026-11-29
- 基线：`d60dce4`
- 范围：自主任务追溯、K2-LOOP、DayMind 事件源、真实 Chroma 召回、Tauri 通知实测
- 结论：**代码闭环完成；真实 Chroma、DayMind 跨服务、目标循环 E2E 通过；Windows toast 命令已真实执行，但本机系统未展示通知，点击深链仍未验证。**

## 1. 自主任务追溯可靠性

### 实现

- `AutonomyTaskLauncher` 改为先 `TaskService.create`，再绑定 `agent_goals.current_task_id`，最后 `TaskService.execute`。
- 派发失败时保留已建 `task_id`，调度器降级提案会携带该任务。
- `TaskRunService.startRun` 自动继承自主来源：
  1. 优先从目标 `current_task_id` 绑定读取 `goal_id/autonomy_level`；
  2. 目标已切换时从同任务历史 run 继承；
  3. 无并发槽排队后首次建 run、重试建 run 均不会丢追溯字段。
- 新增 `AutonomyTaskLauncherTest` 2 项；`TaskRunServiceTest` 新增 2 项，共 26 项通过。

### 边界

- 目标绑定 SQL 本身仍为 best-effort；DB 不可用时任务可创建但无法保证自主审计链完整。
- 无槽真实竞争场景由单测覆盖，未单独做并发压力 E2E。

## 2. K2-LOOP 有界目标循环

### 实现

- 新增 `agent_goals.loop_state_json` 与成对迁移。
- 新增 `GoalLoopCoordinator`，默认开关 `VERBOT_AUTONOMY_LOOP_ENABLED=false`。
- 仅 L3 目标参与自动续跑；L2、error/cancelled、缺报告、缺成功标准、陈旧 run 均转提案。
- 使用 `last_handled_run_id/auto_continuations/no_progress_count/last_evidence_hash/verdict/reason` 防止重复反射和无限任务链。
- 自动续跑只推进 `next_action_at`，由 timer 触发器在下一步创建任务，不在 task_done 当轮重复 launch。
- 达到次数上限或连续无进展时清空 `next_action_at` 并生成提案。
- 不自动宣称目标达成；完成仍由用户或后续结构化证据 evaluator 决定。

### 测试

- `GoalLoopCoordinatorTest`：8/8。
- `AutonomySchedulerTest` 增加 CONTINUE/PROPOSE 分支，15/15。
- 真实 E2E（隔离 Java/Python/MySQL）：

```text
goal=809
task1=10819303882
loop1={'reason':'bounded_continue','verdict':'continue','auto_continuations':1,...}
no_immediate_duplicate=PASS
task2=10819303883
loop2={'reason':'continuation_limit','verdict':'propose','auto_continuations':1,'no_progress_count':1,...}
LOOP_E2E_RESULT PASS=7 FAIL=0
```

## 3. DayMind 事件源

### 实现

- 新增 `KernelInboxClient`，通过内部密钥写 `/api/v1/internal/inbox/events`。
- 新增 `DayMindInboxService`：只读轮询 `/api/tasks`，过滤已完成任务，扫描到期/逾期窗口。
- 事件：`event_type=daymind_reminder_due`、`source=daymind`、`source_id=task:{id}:reminder:{reminderAt}`。
- 本地持久 `seen/last_scan_at`，入队失败不标记 seen；Java dedupe 作为第二层幂等。
- 默认关闭，需同时配置 Autonomy、Verbot user_id、goal_id 和 DayMind read Key。
- 不创建、修改、删除 DayMind 任务，不污染日历冲突和统计。

### 真实跨服务 E2E

隔离 DayMind SQLite + Verbot `verbot_test`：

```text
{'enabled': True, 'scanned': 1, 'created': 1, 'deduplicated': 0, 'skipped': 0, 'failed': 0}
{'enabled': True, 'scanned': 1, 'created': 0, 'deduplicated': 1, 'skipped': 0, 'failed': 0}
daymind_inbox_real=PASS
scheduler_status=done
outbox_count=1
```

### 修复

- E2E 暴露 `AutonomyPolicyEvaluator.parseDateTime` 对 offset 时间直接 `toLocalDateTime()`，丢失时区导致 UTC 被误判过期。
- 已改为 `atZoneSameInstant(systemDefault).toLocalDateTime()`，新增时区回归测试。

### 边界

- DayMind 没有正式事件游标/webhook，当前只可靠接入到期提醒；无损 CRUD 事件需 DayMind 后续提供 append-only ChangeLog API。
- 未做大规模任务快照性能测试。

## 4. 真实 Chroma 记忆召回

使用真实 embedding Key、隔离 Chroma 目录和 `verbot_test`：

```text
memory_write_id=3
real_recall_injection=PASS
delete_removes_recall=PASS
```

验证了私有记忆写入、语义召回、system prompt 注入、private 来源标签和硬删除后不再召回。测试产生的 callback deadletter 已清理。

## 5. Tauri 真实通知

- 启动真实 Tauri 壳与 WebView2 remote debugging。
- 从页面调用 `window.__TAURI__.core.invoke('desktop_notify', ...)`。
- 命令真实返回 `{"delivered":true,"reason":"sent"}`。
- 截屏与 Windows UI Automation 均未找到 toast，说明本机 Windows 通知展示被系统设置抑制或未注册；点击深链无法继续实测。
- 已停止桌面壳、Vite 和调试端口，临时截图已删除。

## 6. 测试与迁移

- `test-db-init.ps1`：32/32 迁移登记通过，dev 库未修改。
- Python DayMind/Memory/Proactive 相关：52/52。
- Java 定向回归：GoalLoop、Scheduler、Launcher、Trigger、TaskRunService、Policy、EventRegistry 全部通过。
- 全量 CI：**PASS，1039.2s**（30 分钟预算）；Environment/Contracts/Secrets/Python/Java/Frontend/Migrations 全部通过。
- 隔离服务、测试 Key、测试数据库和临时令牌均已恢复/清理。

## 7. 剩余边界

- 自动目标达成仍未开放，避免把模型自述当作完成证据。
- DayMind 无损 CRUD 事件源未实现。
- Windows toast 展示/点击仍受本机系统通知设置限制。
- 无槽追溯缺少真实并发压力 E2E。
