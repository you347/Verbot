# K-J1 Java agent_goals API（AA-07）

## 前置

- K-C 完成并应用迁移（4 表）。

## 目标

实现 `agent_goals` 实体/Mapper/Service/用户 API；目标跨 run 持久，pause/resume/abandon 幂等。

## 允许修改

- `backend-java/.../autonomy/goal/**`
- 必要的 `EventRegistry`（goal_* 事件）
- `backend-java/src/test/java/com/verbot/autonomy/goal/**`
- 报告 `doc/电子规划/ag/report/K-J1-报告.md`

## 禁止修改

- 契约/迁移/schema（K-C）、inbox/outbox/policies（K-J2）、Python/前端。

## 实现

- 实体 `agent_goals`；状态 active/paused/achieved/abandoned；version 乐观锁。
- 用户 API：`GET/POST /api/v1/autonomy/goals`、`GET/PATCH /{id}`；PATCH 支持 status/priority/title/success_criteria/budget/expires_at。
- 归属只从 JWT user_id；越权/不存在 404；active 目标上限（配置，默认 5）。
- 事件同事务：goal_created/goal_updated/goal_paused/goal_resumed/goal_achieved/goal_abandoned。
- 开关 `verbot.autonomy.enabled` 默认 false：控制调度/执行，不阻止用户 CRUD（在报告说明）。
- 测试：CRUD/状态机/乐观锁/上限/越权/事件对拍。

## Gate

`mvn -q -Dtest='AutonomyGoal*Test,EventRegistryContractTest' test`；报告原始输出/未实测（inbox 联动）/回滚。