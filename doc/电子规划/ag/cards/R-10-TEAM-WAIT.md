# R-10 · 团队 / 等待 / 状态治理（W5）

- 依据：A2-05/A2-14/A2-15/A2-16/A6b-04；方案 v1.1 W5。
- 泳道：R-10P（orchestrator/team_run/state）、R-10J（Java watchdog/契约）。
- 依赖：R-08 先合并（orchestrator 热文件）。

## 目标
1. WB-15 team runner 父任务启动 run 心跳（`register_team_supervisor`），与旧 supervisor 一致；父预算 1800s 与看门狗口径对齐（心跳 30s，失联按心跳判）。
2. `waiting_input` 加入看门狗/TTL：plan 确认/clarify 默认 24h（可配），超时 cancelled + 通知；终态删除 checkpoint 与 Redis 面包屑。
3. `agent:status` Hash 加 TTL（90s）+ 心跳续期；Java 读取按 updated_at 回落 idle，避免永久“执行中”。
4. `TaskExecuteRequest` 增加可选 `parent_task_id`（契约 additive），delegate/团队校验 depth≤2/leader/tool allowlist；不伪造父 ID。
5. Effect resume 至少做 decision_hash 去重（Redis SETNX 10min），自动重放仍留 H3。

## 可写
`ai-python/app/core/orchestrator.py`（仅 register_team_supervisor/heartbeat、终态清理、agent status 写入、mandate 子校验相关）、`app/services/team_run.py`、`app/core/state.py`、`app/schemas/internal.py`、`ai-python/tests/**`；`backend-java/.../task/**` watchdog/契约/DTO 与测试；`contracts/openapi/java-api.yaml`、`python-internal.yaml`；报告 `R-10P/J-报告.md`。
**不改**：工具内核/R-08 untrusted/权限策略/记忆/前端。

## 陷阱
- 父任务心跳不能与旧 supervisor 重复启动/双停；幂等。
- waiting_input 超时不能误杀正常用户思考（默认 24h）。
- Java 看门狗勿用 15min 任务扫描杀长团队；按 run 心跳。
- TTL 不能让正在执行 Agent 瞬间变 idle（心跳 30s < TTL 90s）。
- parent_task_id 仅 additive；旧请求 null 行为不变。
- checkpoint 清理只在终态，挂起期间不能删。

## 验收
- 团队任务 20min 不误杀；waiting_input 超时 cancelled+通知；终态 checkpoint/面包屑清空；Agent 状态 TTL；子任务伪造 parent 被拒；单测/定向 Java 测试；报告。