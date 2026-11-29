# K2-G Phase 2 Gate 报告

- 日期：2026-11-29
- 范围：AA-13/15/16/17，即 K2-TRIGGER、K2-MEMORY、K2-TAURI
- 基线：`d117278`
- 当前判定：**A-E Gate 全部通过。**

## A. 契约与 Java

- `Autonomy*Test,EventRegistryContractTest`：114/114 通过。
- Trigger 定向：GoalTimer 7/7、TaskCompletion 9/9、Scheduler 15/15、Scheduler RealDb 9/9。
- 新迁移 `2026-11-29_autonomy_task_goal.sql` 与 rollback 成对存在。
- `verbot_test` 迁移登记 31/31 通过；dev 库 `verbot` 未修改。
- `task_runs` additive 字段和索引已通过真实 E2E 回填验证。

## B. Python 记忆

- `tests/test_memory_recall_injection.py tests/test_orchestrator.py`：42/42 通过。
- 覆盖开关关闭零调用、命中注入、空命中、单/双侧异常降级、预算截断、来源标签、跨来源去重、事件 payload、规划/执行提示词注入。
- `memory_recalled` 在 Python 白名单和 Java EventRegistry 对拍通过。
- 真实 Chroma + embedding Key E2E 未执行，边界已披露。

## C. Tauri 与前端

- `cargo check`：通过。
- `cargo test`：5/5 通过。
- `npm run type-check`：通过。
- `npm run type-check:tests`：通过。
- `npm run build`：通过。
- `tests/k2-tauri-desktop.spec.ts`：33/33 通过。
- 真实 Windows toast/点击深链未执行，当前为 Rust 编译 + 前端模拟证据。

## D. 真实 E2E

隔离环境：Java :8082、Python :8000、MySQL `verbot_test`，Autonomy/Scheduler/Execution 临时开启。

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

E2E 修复并验证：

- timer 事件显式 `risk=low`，否则被策略按 high 降级。
- task_done 显式 `risk=medium`，避免 L2 下自动形成无限任务链。
- 隔离测试 Key 使用有效 AES-GCM 密文和固定测试密钥，结束后夹具已恢复。
- 测试服务已停止，8082/8000 端口已释放。

## E. 全量 CI

- 命令：`powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/ci.ps1 -Fast -TimeoutMinutes 30`
- 结果：**PASS，总耗时 521.5s**。
- Environment、Contracts、Secrets、Python、Java、Frontend、Migrations 全部 PASS。
- 首次 15 分钟预算运行因本地支撑服务未启动导致 Python 阶段等待并超时；Python 测试本身通过。启动 dev Java/Python 支撑服务后，以 30 分钟预算重跑，全部门禁通过。

## 开关与回滚

- `VERBOT_AUTONOMY_ENABLED=false`
- `VERBOT_AUTONOMY_SCHEDULER_ENABLED=false`
- `VERBOT_AUTONOMY_EXECUTION_ENABLED=false`
- `MEMORY_RECALL_ENABLED=false`
- `desktop.notifications.enabled=false`

回滚只需关闭上述开关；数据库列和日志保留，不回填历史数据。

## 未闭环

- K2-LOOP 尚未实现，task_done 当前走提案，不自动续跑。
- DayMind 事件源尚未接入。
- 记忆真实向量检索和删除后索引失效未做在线 E2E。
- Tauri 真实系统通知和 Action Center 点击未验证。
- 自主任务追溯回填在无槽/派发失败竞争场景仍为 best-effort。
