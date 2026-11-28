# K-S Kernel 调度器/策略/预算/DND（AA-09）

## 前置

- K-J1 goals、K-J2A inbox/policies、K-J2B outbox 完成；`verbot.autonomy.*` 默认关闭。

## 目标

按事件驱动短 run：claim due inbox → 策略/预算/DND/目标状态校验 → 低风险自动/高风险提案 → 写 outbox/审计；越界事件不创建任务。

## 允许修改

- 新增 `backend-java/.../autonomy/scheduler/**`、`autonomy/policy/eval/**`
- 必要的 `AutonomyProperties`/测试
- 报告 `doc/电子规划/ag/report/K-S-报告.md`

## 禁止修改

- 契约/迁移/schema、goal/inbox/outbox 既有 API 语义、Python/前端

## 实现（第一切片）

1. `@Scheduled` 仅当 `autonomy.enabled && scheduler.enabled`；claim 到期 pending inbox（复用 inbox service，租约）。
2. 策略判定纯函数：goal active、policy enabled、autonomy_level、DND 时段、预算、冷却/频率；返回 `EXECUTE|PROPOSE|DROP|DEFER` 及原因。
3. 事件处理：
   - `proposal` 事件不重复创建提案；同 goal pending 最多 1；
   - 允许执行的低风险事件：**创建提案**（不直接执行外部写）；是否创建任务由 `TaskService` 注入，若接入成本高则首切片只生成提案/通知并明确标注；
   - 越界/过期/DND → `dropped/deferred` + 审计。
4. 所有迁移/决策幂等；单条失败不拖垮循环；开关关闭零副作用。
5. 测试：DND/预算/优先级/同一 goal 提案唯一/越界不创建任务/开关关零调用/异常隔离。

## Gate

`mvn -q -Dtest='AutonomyScheduler*Test,AutonomyPolicyEval*Test' test`；报告原始输出/真实/模拟边界/回滚。