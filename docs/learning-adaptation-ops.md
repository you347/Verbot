# 学习与适应（LA-1 / LA-2 / LA-3 / LA-13 / LA-14 / LA-15）运维手册

> 依据：`docs/06-learning-adaptation-design.md`、`doc/架构决策记录.md` v1.17（D59-D73）。
> 原则：所有新能力默认关闭或 shadow；回滚只需恢复开关，不删除表/数据/事件；事件与日志只放枚举、ID、计数，禁止记忆正文与密钥。

## 1. 开关总表（默认值与回滚）

| 能力 | 开关（Python env / Java env） | 默认 | 关闭/回滚效果 |
|---|---|---|---|
| 学习反馈与效用写回 | `LEARNING_FEEDBACK_ENABLED` | `false` | 终态信号不采集、不写效用/反馈账本/事件；显式评价返回 `disabled=true` |
| 效用重排 | `MEMORY_UTILITY_RERANK_MODE` | `shadow` | `off` 关闭对比；`shadow` 只记录对比、注入基线；`enforce` 真重排（可被自动降级覆盖为 shadow） |
| 重排灰度 | `MEMORY_UTILITY_ROLLOUT_PERCENT` | `100` | 按 `sha256(task_id)%100` 稳定分桶；设 `0` 等于只跑 baseline |
| FTS 词面路 | `MEMORY_FTS_ENABLED` | `false` | 关闭后混合检索直接退回纯向量基线 |
| 混合检索模式 | `MEMORY_HYBRID_MODE` | `shadow` | `off` / `shadow`（仅对比）/ `enforce`（RRF 真生效） |
| 终态 Reflect | `REFLECTION_ENABLED` | `false` | 零 LLM 调用、零事件 |
| Reflect 上限 | `REFLECTION_MAX_LESSONS` / `REFLECTION_DAILY_CAP` | `3` / `200` | 每任务私有 lesson 上限 / 每用户每日 Reflect 次数上限 |
| 技能草案 | `SKILL_DRAFT_ENABLED` | `false` | Reflect 不产出草案；已有草案审核流仍可用 |
| 指标采集预留 | `EVAL_METRICS_ENABLED` | `false` | 预留开关；Java 指标端点与 `scripts/eval_product.py` 独立可用（ADR D66） |
| 显式评价（LA-11 / D1） | 复用 `LEARNING_FEEDBACK_ENABLED` | `false` | 关闭时 `POST /api/v1/tasks/{id}/feedback` 返回 `disabled=true`，不写 Redis 映射/不回写 |
| Reflect 提案（LA-14） | `REFLECTION_AUTONOMY_PROPOSALS_ENABLED` + Java `VERBOT_LEARNING_REFLECT_AUTONOMY_PROPOSALS_ENABLED`（并需 `VERBOT_AUTONOMY_ENABLED=true`） | `false` | 关闭时 `next_actions` 仅记录丢弃；`agent_policies` 暂停或 L0 不生成提案 |
| 自动降级作业（LA-15） | Java `VERBOT_LEARNING_AUTO_DEGRADE_ENABLED` | `false` | 关闭时零 DB/HTTP 调用；开启后仅在 Python 处于 enforce 时评估 |
| 效用衰减作业（LA-15） | Java `VERBOT_LEARNING_DECAY_ENABLED` | `false` | 关闭时零 DB/HTTP 调用 |
| `memory_relations` 可选图谱（LA-13） | Python `MEMORY_RELATIONS_ENABLED` + Java `MEMORY_RELATIONS_ENABLED`（另 `MEMORY_RELATIONS_ROUTE_WEIGHT=0.5`、`MEMORY_RELATIONS_TOP_K=20`） | `false` | 关闭时 Reflect 不回调关系、召回不调用 expand（零调用零变化）；已写关系保留，重开即用 |
| ag_context 多根 / 容器关联文件夹挂载 | 复用 `ag_context_enabled` / 多文件夹配置；无新开关 | 随既有开关 | 多根只读收集；关联文件夹容器内 `/workspace_ro/1..8:ro`，主工作区 `/workspace:ro` 与旧行为不变 |

> Python 配置同步见 `ai-python/.env.example` 与 `docs/capability-status.md`；Java 配置在 `backend-java/src/main/resources/application.yml` 的 `verbot.learning.*`。

## 2. 推荐启用顺序（影子先行）

1. **保持默认**：全部 off/shadow，`VERBOT_DEMO_BASELINE` 不扩。验证回归与业务无变化。
2. **LA-1 影子期**：`LEARNING_FEEDBACK_ENABLED=true`，`MEMORY_UTILITY_RERANK_MODE=shadow`；观察 `GET /api/v1/learning/metrics?window=7d` 与 `scripts/eval_product.py`，确认 `memory_feedback` 账本只递增、事件无正文。
3. **LA-2 检索影子期**：`MEMORY_FTS_ENABLED=true`，`MEMORY_HYBRID_MODE=shadow`；关注结构化日志中的 `degraded`（`fts_unavailable`/`vector_unavailable`）与 `order_changed`。
4. **门禁通过后逐项 enforce**：先 `MEMORY_UTILITY_RERANK_MODE=enforce` 或 `MEMORY_HYBRID_MODE=enforce`，同时开启 `VERBOT_LEARNING_AUTO_DEGRADE_ENABLED=true` 作为保护。
5. **Reflect / 技能草案**：`REFLECTION_ENABLED=true` → `SKILL_DRAFT_ENABLED=true`；人工在 `Skills.vue` 审核草案。
6. **LA-14 提案**：确认 `VERBOT_AUTONOMY_ENABLED=true` 与用户 `agent_policies` 已配置后，再开双开关；提案必须用户审批。
7. **衰减作业**：按需开启 `VERBOT_LEARNING_DECAY_ENABLED=true`（默认每日，`updated_at` 为基线）。

## 3. 显式「有用 / 没用」评价（LA-11 / D1）

- 前端：已完成（`done`）且未作废的任务卡显示「本次结果对你有帮助吗？有用 / 没用」；提交为一次性（先到先得）。
- Java：`POST /api/v1/tasks/{task_id}/feedback`，body `{"useful": true|false}`；校验 JWT/任务归属/终态后转发 Python 内部端点 `/api/v1/tasks/{task_id}/feedback`。
- Python：读取 Redis `task:recall:{task_id}`（仅 `memory_type` + `memory_id`，TTL 7 天，召回时写入）；
  `explicit_positive`（+0.12）/ `explicit_negative`（-0.25）经 §5 反馈通道应用（私有直写 `agent_memories`，共享回调 Java）；
  Redis `task:feedback:{task_id}` 作为同任务幂等标记（TTL 7 天）；事件 `memory_feedback_applied` 只含枚举/计数。
- 响应语义：`applied` 本次实际应用条数；`duplicate=true` 已评价过；`disabled=true` 开关关闭；`no_recall=true` 无召回映射（Redis 缺失/过期或任务未召回记忆）。
- 隐私/回滚：Redis 只存 ID 与计数；回滚关 `LEARNING_FEEDBACK_ENABLED=false` 即零写入；如需清理可等待 TTL 或按前缀 `task:recall:*` / `task:feedback:*` 删除。

## 4. LA-14 Reflect next_actions → Autonomy Inbox 提案

- 触发：Reflect 产出 `next_actions`（建议格式 `[{"title":"≤80字","description":"≤200字"}]`，最多取 3 条）且
  Python `REFLECTION_AUTONOMY_PROPOSALS_ENABLED=true`；回调 Java `POST /api/v1/callback/learning/autonomy-proposals`。
- Java 约束：同时要求 `verbot.learning.reflect-autonomy-proposals-enabled=true` 与 `verbot.autonomy.enabled=true`；
  校验任务/用户/Agent 归属；读取 `agent_policies`，策略暂停（`enabled=false`）或自主等级 `L0` 直接跳过；
  生成 `agent_inbox(event_type=proposal, source=reflect, goal_id=NULL)`，`payload.risk=high`（必须用户审批），
  `payload.expires_at = now + timeout-hours`（默认 24h，配置 `VERBOT_LEARNING_REFLECT_PROPOSAL_TIMEOUT_HOURS`）。
- 幂等：`source_id = reflect:{task_id}:{run_id|no-run}:{index}`，重复回调不重复建行。
- 审批超时按拒绝：定时清理（`VERBOT_LEARNING_PROPOSAL_EXPIRY_SCAN_MS`，默认 10 分钟）把过期 pending 提案置
  `dropped`（`decision=reject`、`reason=approval_timeout`）；用户对已过期提案决策也会二次校验并返回
  `409 AUTONOMY_INBOX_EXPIRED`。审批/拒绝在 Autonomy Center 操作。

## 5. LA-15 自动降级（§6.6）

- 触发条件（`VERBOT_LEARNING_AUTO_DEGRADE_ENABLED=true` 且 Python 运行时为 enforce，在 Redis 无已有覆盖时评估）：
  1. `rework_rate`：最近 3 个连续自然日（每日样本 ≥ `MIN_DAILY_SAMPLES` 默认 5）单调上升且整体升幅
     `r3 - r1 > REWORK_RISE_THRESHOLD`（默认 `0.02`，即 2 个百分点）；
  2. `memory_contradiction_rate = contradiction / total`：最近 `FEEDBACK_WINDOW_DAYS`（默认 7）天全系统反馈，
     样本 ≥ `MIN_FEEDBACK_SAMPLES`（默认 20）且比率 > `CONTRADICTION_THRESHOLD`（默认 `0.4`）。
- 动作：写 Redis `learning:runtime:override = {"utility_rerank_mode":"shadow","hybrid_mode":"shadow","reason":...,"degraded_at":...,"metrics":{...}}`；
  Python 下次召回刷新覆盖，`enforce` 立即按 `shadow` 行为（仍注入基线并记录对比）；写 `system_logs`
  （module=learning，只含原因与数值）；向活跃用户写 `notifications`（type=`system_update`，只含指标数值）。
- 幂等：覆盖已存在时不重复评估/通知；恢复后需人工清除覆盖。
- 查看/人工恢复（`X-Internal-Key`，勿把密钥写入日志/仓库）：

```bash
# 查看当前降级覆盖
curl -s -H "X-Internal-Key: $VERBOT_INTERNAL_CALLBACK_KEY" \
  http://127.0.0.1:8082/api/v1/callback/learning/runtime

# 确认指标恢复后清除覆盖（Python 下次召回刷新后恢复配置的 enforce）
curl -s -X POST -H "X-Internal-Key: $VERBOT_INTERNAL_CALLBACK_KEY" \
  http://127.0.0.1:8082/api/v1/callback/learning/runtime/reset
```

- 回滚演练：把 `MEMORY_UTILITY_RERANK_MODE`/`MEMORY_HYBRID_MODE` 置回 `shadow` 或 `off`；或保留 enforce 仅调用 reset；
  `tests/test_learning_rollback_switches.py` 与 Java `LearningAutoDegradeServiceTest` 覆盖各开关关闭/跳过路径。

## 6. LA-15 效用衰减作业

- 公式：`u'' = 0.5 + (u' - 0.5) × 0.5^(Δdays / 90)`，`u'` 先夹紧 `[0.05,0.95]`（与 `learning_rules.apply_decay` 一致）。
- 基线：以 `updated_at` 为上次结算时间；距上次更新 ≥ `DECAY_MIN_DAYS`（默认 1 天）才衰减；更新时写
  `utility_score`、`version+1`、`updated_at=now`，避免重复衰减；不改正文/计数/置信度。
- 分工：共享 `global_memories` 由 Java 作业直写（乐观锁 `version`）；私有 `agent_memories` 由 Java 作业调用 Python
  内部端点 `POST /api/v1/internal/learning/decay`（`min_days/max_rows`），保持「Python 直写私有表」写权边界。
- 开关与周期：`VERBOT_LEARNING_DECAY_ENABLED`（默认 false）、`VERBOT_LEARNING_DECAY_SCAN_MS`（默认 86400000）、
  `VERBOT_LEARNING_DECAY_BATCH_SIZE`（默认 1000）。失败 fail-soft 记日志；共享/私有任一侧失败不影响另一侧。
- 手工触发私有侧（需回调通道内部密钥，body 可省略）：

```bash
curl -s -X POST -H "X-Internal-Key: $VERBOT_INTERNAL_CALLBACK_KEY" \
  -H "Content-Type: application/json" -d '{"min_days":1.0,"max_rows":1000}' \
  http://127.0.0.1:8000/api/v1/internal/learning/decay
```

## 7. 长期指标看板数据

- `GET /api/v1/learning/metrics?window=7d`：用户侧 JWT，8 类聚合指标（窗口最大 90 天）。
- `GET /api/v1/learning/metrics/trends?days=30`：用户侧 JWT，返回最近 `days`（1..90，默认 30）自然日的每日点：
  `total_tasks / completed_tasks / completion_rate / rework_rate / intervention_rate / feedback_total /
  memory_recall_useful_rate / memory_contradiction_rate`（空日补 0），并回显 `degraded / degrade_reason / degraded_at`。
- 离线采集与门禁：`python scripts/eval_product.py --dry-run` / `--window 7d --output ...`（真实 MySQL）。

## 8. 故障处理与降级语义

| 现象 | 原因 | 处理 |
|---|---|---|
| 日志 `degraded=fts_unavailable` | MySQL FULLTEXT 索引缺失/不可用 | 混合层只用向量路并显式标记；恢复索引后自动恢复，无需重启（关闭 `MEMORY_FTS_ENABLED` 可回滚） |
| 日志 `degraded=vector_unavailable` | Chroma/嵌入不可用 | 混合层只用 FTS 路并标记；两路皆失败才抛错（不静默返回空） |
| 自动降级后行为回到基线 | Redis 覆盖 `learning:runtime:override` 生效 | 按第 5 节查因、评估指标后调用 reset；必要时把 Python 模式 env 改回 shadow |
| 显式评价 `no_recall=true` | 任务未召回记忆或 Redis 映射过期（7 天） | 正常业务结果；不报错、不影响任务 |
| 显式评价 `disabled=true` | `LEARNING_FEEDBACK_ENABLED=false` | 开启开关后新任务生效；已有任务无映射仍返回 no_recall |
| Reflect 提案未生成 | 开关未开/`autonomy.enabled=false`/策略暂停/L0 | 查看 `Reflection next_actions ...` 日志与 `agent_policies`；提案超时会自动按拒绝处理 |
| 衰减作业跳过 | 开关关闭 / 未满 `min_days` / 乐观锁冲突 | 确认开关与环境变量；重跑下一周期或手工触发 |
| 日志/诊断 `relation_degraded=relations_unavailable` | 关系表缺失、Java 不可用或 expand 失败 | 仅第 3 路降级，向量/FTS 主结果不受影响；检查迁移 `2026-12-22_memory_relations` 与 Java `/memory-relations/expand`；必要时关闭 `MEMORY_RELATIONS_ENABLED` 回滚 |
| 关联文件夹在容器内不可见 | 路径不在多文件夹白名单 / 超过 8 个 / 目录不存在 | 检查项目 folders 与 `extra_workspace_paths`；容器内只读挂载点为 `/workspace_ro/1..8`，主文件夹仍 `/workspace` |

## 9. `memory_relations` 可选图谱（LA-13，默认 off）

- 表：`memory_relations`（迁移 `2026-12-22_memory_relations.sql`，回滚同名 `_rollback.sql`）；写权仅 Java，Python 不直连。
- 产出：Reflect 提示词 v3 顶层可选 `relations`（最多 10 条；`source_memory_type` 对应已召回记忆且 `source_memory_id` 必须在本次召回集合；`confidence∈[0,1]`；命中敏感信息整条拒绝）。
- 写入：Python → `POST /api/v1/callback/learning/memory-relations`（X-Internal-Key）；Java 校验任务/用户/Agent 归属与来源记忆可见性（私有属该 Agent 且未删；共享属该用户、未删且 approved），唯一键幂等；返回 `{applied, skipped, disabled, reason}`。
- 召回第 3 路：仅当 `MEMORY_RELATIONS_ENABLED=true` 且混合检索开启（`MEMORY_FTS_ENABLED=true`、`MEMORY_HYBRID_MODE!=off`）时，Python 把向量/FTS 命中 ID 作为种子调用 `POST /api/v1/callback/learning/memory-relations/expand`（1 跳：种子关系实体词 → 目标记忆表 `LOCATE(entity, content) > 0` 匹配，按实体权重评分，排除种子自身，最多 20/50 条），再以权重 `0.5` 参与 RRF 第 3 路。失败仅降级该路并记录 `relation_degraded=relations_unavailable`。
- 边界：不做多跳推理、不引入图数据库、不扩大数据范围（只返回当前用户/Agent 可见且未删除记忆；共享仅 approved）。
- 验证：`ai-python/tests/test_hybrid_search.py`、`tests/test_reflect.py`、Java `LearningMemoryRelationServiceTest`；真实路径见第 10 节烟测。

## 10. 真实模型端到端烟测（qwen3.8-flash）

- 脚本：`scripts/smoke_learning_e2e.py`（不打印密钥/密码/记忆正文，仅输出 ID、计数与事件枚举）。
- 前置：
  1. Docker `verbot-mysql` / `verbot-redis` 运行中（不要关闭容器）；
  2. 已应用迁移至 `2026-12-22_memory_relations`（`scripts/db_migrate.py up && verify`）；
  3. Java 默认 profile 为 `prod`（D78），本地烟测显式 `SPRING_PROFILES_ACTIVE=dev`；启动参数：`LEARNING_FEEDBACK_ENABLED=true`、`MEMORY_RELATIONS_ENABLED=true` 及 DB/Redis env；建议同时配置 `VERBOT_INTERNAL_KEY_TASK` / `VERBOT_INTERNAL_KEY_CALLBACK` 两把域密钥验证入站分域；
  4. 启动 Python(8000)：`BAILIAN_MODEL=qwen3.8-flash`、`BAILIAN_MODEL_REASONING=qwen3.8-flash`（真实烟测统一 qwen3.8-flash）、`REFLECTION_ENABLED=true`、`SKILL_DRAFT_ENABLED=true`、`LEARNING_FEEDBACK_ENABLED=true`、`MEMORY_RELATIONS_ENABLED=true`、`MEMORY_FTS_ENABLED=true`、`MEMORY_HYBRID_MODE=shadow`、`MEMORY_RECALL_ENABLED=true`，并传入与 Java 相同的 `VERBOT_INTERNAL_KEY_TASK/CALLBACK`（未配置时回退 `INTERNAL_KEY`）。
- 运行（口令/密钥经参数或环境变量传入，不落仓；注入验证码需 `JWT_SECRET` 或 `VERBOT_VERIFICATION_CODE_SECRET` 与 Java 一致）：

```powershell
# 未拆分域密钥时（回退主钥）
py -3.14 scripts/smoke_learning_e2e.py --mysql-password <MYSQL_PASSWORD> --timeout 300
# 已拆分域密钥时（可选参数，缺省读同名环境变量）
py -3.14 scripts/smoke_learning_e2e.py --mysql-password <MYSQL_PASSWORD> `
  --internal-task-key <TASK_KEY> --internal-callback-key <CALLBACK_KEY> --timeout 300
```

- 覆盖并通过（2026-12-21 实测，`SMOKE PASS`）：
  服务健康 → 记忆种子（经运行中 Python 服务内部通信写回接口入库并建真实向量索引，烟测进程不直接打开 Chroma，避免跨进程共用持久化目录导致服务端检索偶发 `InternalError`）→ 手机验证码登录（HMAC 摘要 + 下发 HttpOnly Cookie `verbot_access`）→ 安全断言（JWT 含有效 `exp`、`/api/v1/internal/auth/introspect` `active=true`、`/api/v1/voice-ticket` scope=`voice_stream` 且 TTL≤60、Cookie-only profile 200、无 CSRF 刷新 403/40301、带 `X-Verbot-CSRF: 1` 刷新 200 且 Set-Cookie 轮换含 HttpOnly/SameSite=Strict）→ 真实 plan 任务（含 clarify skip 续跑）→ 终态 Reflect 事件 → 显式评价有用且重复 `duplicate=true` → metrics/trends → Python runtime-state（回调域密钥）→ relations 回调写入（回调域密钥）+ DB 行 + expand 1 跳命中 → skill_draft 回调创建 + 审批生成技能 → 项目多文件夹 `folders=2` → 登出后回查 `active=false`（吊销即时生效）。
  说明：真实模型可能选择调用 `ask_user` 工具，脚本自动走 `POST /api/v1/tasks/{id}/clarify`（`skip=true`，最多 3 轮）续跑；Reflect 因模型输出证据不合法可能记 `skipped_reason=no_evidence`，事件仍证明 Reflect 链路已执行。

## 9. 验证命令

```bash
# Python 定向（学习适应 + 回滚矩阵）
cd ai-python && py -3.14 -m pytest -q tests/test_learning_rules.py tests/test_learning_feedback.py \
  tests/test_hybrid_search.py tests/test_reflect.py tests/test_explicit_feedback_and_ops.py \
  tests/test_learning_rollback_switches.py tests/test_prompt_regression.py

# Java 定向
cd backend-java && mvn -q "-Dtest=LearningTaskFeedbackControllerTest,LearningAutonomyProposalServiceTest,LearningAutoDegradeServiceTest,LearningDecayJobTest,LearningTrendsServiceTest,AutonomyInboxExpiryTest,LearningFeedbackCallbackTest,LearningMetricsServiceTest,ProjectFoldersTest,SkillDraftServiceTest" test

# 前端
cd frontend && npm run type-check && npx vitest run tests/la11-task-feedback.spec.ts tests/la13-project-form-dialog.spec.ts

# 契约/迁移门禁
py -3.14 scripts/check_contracts.py
py -3.14 scripts/check_migrations.py
```
