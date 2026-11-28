# C3-J Java 工具账本 API

## 目标

按 C3-C 契约实现 Java 账本表/服务/内部 API；不做重试决策。

## 允许修改

- `backend-java/.../tool/ledger/**`（新包）
- 必要时 `backend-java/src/test/java/com/verbot/tool/ledger/**`
- 报告 `doc/电子规划/ag/report/C3-J-报告.md`

## 禁止修改

- 契约/DB 迁移/schema（C3-C 单写者）
- Task/Harness 既有逻辑（除必要的 Spring 配置/路由注册）
- Python/前端

## 实现

- 实体/Mapper/Service/Controller；创建用 `idempotency_key` 唯一，重复返回已有行。
- 归属从 `tasks` 行解析 user/agent；任务不存在/软删 404。
- attempt 开始/结束条件更新；execution finish 终态幂等；旧 attempt 不得覆盖新 attempt。
- 状态机：pending→running→succeeded/failed/unknown；failed→retry_wait→running。
- 只存 `args_hash/preview`，不存完整参数/命令。
- 事件按 C3-C；同事务写。
- 测试：RealDb 同键幂等、并发创建单行、attempt 唯一、终态不可逆、跨用户 404、事件对拍。

## 报告

API/状态机/测试原始输出/未实测（Python 接线）/回滚。