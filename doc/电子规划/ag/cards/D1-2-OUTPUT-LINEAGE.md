# D1-2 · 产物 lineage（outputs ↔ task/run/step/tool）— Stage D

- 依据：`AG-StageD-派发说明.md` §2、D1 决策；前置 D1-1 已合入（office 工具链）。
- 基线：master `cedbd21`（开工以 master 为准）。
- 性质：**additive lineage**；不改既有 outputs 字段语义/下载/快照逻辑；模板 lineage 延后（见 §2 非目标）。

## 1. 目标

让每个产出（`file_write` / `office_docx_write` / `office_xlsx_write`）都能回查来源：

- `outputs` additive：`run_id CHAR(36) NULL`、`step_order INT NULL`、`source_tool VARCHAR(64) NULL`；
  `task_id`/`agent_id` 已有；run 必须属于该 task（服务端校验，不伪造）。
- Python 回调：`_report_output` 支持 run_id/step_order/source_tool；`file_write` 与 office 写工具成功后都上报；
  best-effort 失败不阻断任务（沿用现状）。
- Java callback：接收并落库三字段；`artifact_created` 事件 payload additive 引用；同事务写入。
- API/UI：Outputs 列表/详情返回 lineage（task/run 短码/step/tool/agent）；不重排 IA，不做大屏。
- 目标验收：真任务生成 office 文件后，`outputs` 行带 `run_id=task_runs.run_id`、step_order、source_tool；
  Outputs 页面可见并可回查 Task/AgentRun。

## 2. 非目标 / 边界

- **模板 lineage 延后**：当前任务不记录“使用哪个团队模板”（WB-19 只复用 plan，无 task→template 关联）；
  需要新表/链路另卡，本卡不伪造 `template_id`。
- 不改 outputs 下载/快照/云同步；不改 file_write 语义；不改团队/AgentRun 读模型。
- 不新增 WS/事件类型/任务状态；不新增依赖。

## 3. DB（additive，主控备份后应用）

- `database/migrations/2026-11-25_output_lineage.sql` + rollback：
  ```sql
  ALTER TABLE outputs
    ADD COLUMN run_id CHAR(36) DEFAULT NULL,
    ADD COLUMN step_order INT DEFAULT NULL,
    ADD COLUMN source_tool VARCHAR(64) DEFAULT NULL;
  ```
- `database/schema.sql` 同步；不建外键；旧行三列 NULL（未知来源，不伪造）。

## 4. 可写白名单

- `database/migrations/2026-11-25_output_lineage.sql`、`_rollback.sql`、`database/schema.sql`（additive）。
- Java：`backend-java/**/output/**`、`callback/**`（output 回调 additive）、`task/**`（仅 lineage 校验如需）、对应测试。
- Python：`ai-python/app/core/orchestrator.py`（仅 output 上报调用/传参）、`app/services/java_callback.py`、`app/schemas/callback.py`、`tests/**`。
- 契约：`contracts/openapi/java-api.yaml`（仅 additive）。
- 前端：`frontend/src/api/resource.ts`（OutputItem/Detail additive）、`frontend/src/views/Outputs.vue`、必要 vitest。
- 报告：`doc/电子规划/ag/report/D1-2-报告.md`。
- **不改**：团队 runner/AgentRun 读模型/events/ws/delegate/权限语义/其它页面。

## 5. 验收（V-1..V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | migration up/down；schema 同步；旧行 NULL | 主控真库 |
| V-2 | 回调落库三字段；run 属 task 校验（非法 400）；事件 payload additive | Java 单测/真库 |
| V-3 | file_write 与 office 写成功均上报；失败不阻断任务 | Python 单测 |
| V-4 | Outputs API/UI 显示 task/run 短码/step/tool/agent；旧行显示「—」 | API + vitest + 真 DOM（可得时） |
| V-5 | 真 E2E：office 任务生成文件 → outputs 行 run_id=task_runs.run_id | 真库/API |
| V-6 | 零既有字段语义/下载/快照 diff；零新 WS/事件类型 | `git diff` |

## 6. 测试与停手

- 定向：Python callback/orchestrator；Java callback/output；前端 vitest+type-check；不跑全量（主控最后串行）。
- 真库迁移/真 E2E 由主控执行；Lane 不执行迁移、不重启服务。
- 停手：需要模板关联/新表/新事件/WS/依赖、改 outputs 下载/快照、与其它 Lane 冲突 → 停并贴证据。
- 报告：字段/端点冻结、run 归属校验、原始测试、git status、未实测项。