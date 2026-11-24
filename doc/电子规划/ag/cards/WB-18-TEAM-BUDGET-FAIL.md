# WB-18 · 团队预算 / 失败评测 / 假完成回归（Stage C2）

- 依据：`AG-StageC-决策包.md` C-D3/C-D5/C-D9、`AG-StageC-派发说明.md` §2。
- 前置：WB-15（团队执行）、WB-17（控制/改派）已验收；WB-13 预算/配额已合。
- 基线：master `546acda`（开工时以 master 为准）。
- 性质：**审计 + 补缺口 + 评测**；不重写团队 runner，不引入预算账本/回收机制。

## 1. 目标

1. **预算矩阵**：确认/改派时 `Σ成员预算 ≤ 父剩余`；成员 `token_budget` 真实生效；未用不回收（已签）；超预算计划/改派明确拒绝。
2. **失败矩阵**：成员预算耗尽/超时/执行失败 → 父 `partial` + 下游 `blocked`；`critical=true` 失败 → 父 `error`；失败成员绝不 `done`；未验证的写后校验（如 `shell_exec:unverified`）不得被团队汇总伪造成完成。
3. **假完成回归**：团队父/成员在存在 `verification_result failed/unverified` 或 `task_done` 缺失时不得 done；旧 supervisor/单 delegate 口径不变。
4. **评测/回归**：补单测矩阵 + 真 E2E（含 1 个失败成员）；输出原始数字与未实测项。

## 2. 先审计（只读）再补缺口

审计 WB-15/WB-17 现状并在报告列出「已生效 / 缺口 / 不修（附理由）」：
- `TeamPlanTxService` 预算校验、`tasks.token_budget` 落库、`TeamRunService` 触发既有 run、父汇总 partial/critical、下游 blocked；
- Python `team_run.py` 对成员终态/预算/超时/取消的读取与汇总；
- `TaskServiceImpl`/回调路径的 done 闸（AG-7/SE 写后校验）；`run_supervisor_task` 旧口径。
只改确认存在的缺口；不改旧 supervisor 语义、不改 Python stop/steer。

## 3. 可写白名单

- Python：`ai-python/app/services/team_run.py`、`team_plan.py`（仅预算/失败校验）、`app/core/orchestrator.py`（仅团队预算/失败收口）、`tests/**`。
- Java：`backend-java/**/task/**`（预算/失败校验 additive）、对应测试。
- 契约：`contracts/openapi/java-api.yaml`（仅 additive）。
- 报告：`doc/电子规划/ag/report/WB-18-报告.md`。
- **不改**：`database/**`、`contracts/events/**`、`contracts/ws/**`、前端（除必要测试断言）、执行器/权限/通知语义。

## 4. 验收（V-1..V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 超预算计划/改派拒绝；Σ成员≤父剩余；未用不回收 | 单测 + API |
| V-2 | 成员预算耗尽 → 成员 error、无 task_done；非 critical → 父 partial、下游 blocked | 真跑 + DB/事件 |
| V-3 | critical 成员失败 → 父 error；不伪造 done | 单测 + 真跑（可复用/新任务） |
| V-4 | 写后校验 failed/unverified → 成员不得 done，团队汇总不得宣称完成 | 单测 + 真跑（可构造工具失败） |
| V-5 | 旧 supervisor / 单 delegate / 手动任务零回归 | 全量回归 |
| V-6 | 零 schema/WS/事件类型/新状态；预算矩阵与失败矩阵原始输出 | `git diff` + 报告 |

## 5. 测试与停手

- 定向：Python team_run/team_plan 预算矩阵；Java 团队预算/失败定向；前端不改（除断言）。不跑全量（主控最后串行）。
- 真 E2E：主控在团队 flag 下跑：① 超预算拒绝；② 1 个成员预算耗尽/工具失败 → partial + blocked；③ critical → error；④ 正常团队仍 done。
- 停手：需要预算账本/回收、新表/列/事件/WS/状态、改旧 supervisor 语义、改 Python stop/steer、无法在现有 run 收口 → 停并贴证据。
- 报告：审计结论、改动、矩阵原始输出、真 E2E 证据、未实测项。