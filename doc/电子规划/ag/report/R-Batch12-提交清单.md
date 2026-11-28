# R-Batch1+2 提交清单与审查指引（2026-11-28）

> 目的：给用户回来审查/提交用。**本文件不执行 commit/push**。
> 基线：master `79575f4` + 工作树（Batch1 + Batch2 + 审计/文档）。共 245 项变更（含未跟踪）。
> 门禁：Batch1 CI 485.6s PASS；Batch2 CI 493.1s PASS；Gate B2 A–E PASS。

## 0. 先看这三条（避免误提交）

1. **禁止 `git add -A` / `git add .`**。
2. **有并行工作混在工作树**：
   - `ai-python/app/services/proactive.py`、`ai-python/tests/test_proactive.py`（未跟踪）；
   - `ai-python/app/core/config.py` 中的 `proactive_*` 字段（约 19 行插入）。
   这两项不属 Batch1/2。要么单独提交该功能（连同 config hunks），要么用 `git add -p config.py` 只暂存本清单 §2 的字段。
3. **用户/他 Agent 文件**：`doc/autoagent.md`、`doc/agent_audit_prompts.md`、`demo-workspace/**`、`database/backup/**`、`ai-python/.env`、`.run/**`、`backend-java/.run/**` 均不得进入代码提交。

## 1. 提交前核对（命令只读）

```powershell
git status --short
git diff --check                    # CI 已验证：0 空白错误
py -3.14 scripts/check_contracts.py # FAIL=0 WARN=8
powershell -File scripts/ci.ps1 -Fast  # 预期 PASS（493s 级）
```

服务现状：Python 8000（P4）、Java 8082、Vite 5175 均在线；3307 已迁移并备份。

## 2. 可提交文件分组（按层）

### A. Batch1 代码/契约/迁移（W0/W1/W2/H0）

**Python**
- `ai-python/app/core/orchestrator.py`（R-01/02/03/07 + strict/notify 修复）
- `ai-python/app/core/effects.py`、`state.py`、`config.py`（**仅** `redis_password`/`tool_timeout_seconds`/`ag_permission_*`；`ag_permission_enabled=True`）
- `ai-python/app/tools/{context.py,base.py,registry.py,file_tools.py,office_tools.py}`
- `ai-python/app/safety/{permission_policy.py,rate_limit.py}`
- `ai-python/app/services/java_callback.py`
- `ai-python/app/routers/internal.py`、`app/schemas/{callback.py,internal.py,ws_events.py}`
- `ai-python/app/main.py`（PROJECT_PHASE）
- `ai-python/tests/**`（R-01/02/03/07、F2、hash、跨语言等新增/适配）
- `ai-python/pytest.ini`、`tests/conftest.py`（CI 隔离；可放 B 组）

**Java**
- `backend-java/src/main/java/com/verbot/task/**`（TaskStep/Task/TaskService/stop/plan/进度/详情）
- `backend-java/src/main/java/com/verbot/callback/**`（usage/step/plan/plan-progress/notifications）
- `backend-java/src/main/java/com/verbot/output/**`（task_id 过滤）
- `backend-java/src/main/java/com/verbot/event/**`（如 R-07 涉及）
- `backend-java/src/main/resources/application*.yml`（Redis 密码）
- `backend-java/src/test/java/**`（R-01/02/03/07 新增测试）

**契约/数据**
- `contracts/openapi/java-api.yaml`、`python-internal.yaml`、`contracts/ws/events.md`（R-02 计划/hash、R-03 reason_code）
- `database/schema.sql`
- `database/migrations/2026-11-27_harness_phase0*.sql`、`2026-11-27_plan_contract*.sql`、`2026-11-27_tool_permission_reason*.sql`

**前端**
- `frontend/src/components/PlanReviewDialog.vue`、`components/workbench/TaskDrawer.vue`、`stores/task.ts`、`api/task.ts`、`ws/client.ts`（计划决策/对账/plan_updated）
- 对应 `frontend/tests/**`（R-02）

**文档**
- `README.md`、`ai-python/README.md`、`backend-java/README.md`、`frontend/src/views/Help.vue`（R-05）
- `doc/文档索引与效力等级.md`（登记）

### B. Batch2 代码/契约/迁移（R-08~R-14）

**Python**
- `ai-python/app/core/orchestrator.py`（R-08 信任边界、R-10 心跳/checkpoint/幂等、R-11 接线、R-12 mandate 复核）
- `ai-python/app/core/memory.py`（R-09 脱敏/pending）
- `ai-python/app/core/verify.py`、`verify_policies.py`、`verify_probes.py`（R-11）
- `ai-python/app/core/state.py`（R-10 TTL）
- `ai-python/app/core/logging_config.py`（新，R-14）
- `ai-python/app/safety/permission_policy.py`（R-12 后缀 ask）
- `ai-python/app/services/{team_run.py,java_callback.py}`（R-10/R-12）
- `ai-python/app/schemas/internal.py`（parent_task_id/review_status 等）
- `ai-python/tests/**`（R-08~R-14 新增/适配；`test_memory_governance.py` 的假 key 已改为运行时拼接）
- `ai-python/app/main.py`（R-13 health gaps、R-14 logging）

**Java**
- `backend-java/src/main/java/com/verbot/{task,agent,memory,callback}/**`（R-09 记忆审核、R-10 看门狗/状态、R-12 mandate 查询）
- `backend-java/src/main/resources/{application.yml,logback-spring.xml}`
- 对应 Java 测试

**契约/数据**
- `contracts/openapi/java-api.yaml`（memory 审核/mandate 端点）
- `contracts/openapi/python-internal.yaml`（parent_task_id）
- `database/migrations/2026-11-28_memory_review*.sql`、`2026-11-28_tool_bindings*.sql`
- `database/seed.sql`

**前端**
- `frontend/src/views/Memory.vue`、`src/api/resource.ts`、`src/stores/memory.ts`、`components/workbench/**`、`src/api/task.ts`（R-09F/R-11F）
- `frontend/tests/**`（R-09F/R-11F）

**可观测**
- `.run/logs/*` 与 `backend-java/.run/logs/*` 均 gitignored，不提交。

### C. CI/测试基础设施（R-06 + 隔离）

- `scripts/ci.ps1`
- `scripts/check_contracts.py`、`scripts/check_migrations.ps1`
- `.gitleaks.toml`、`.workflow/ci.yml`
- `ai-python/pytest.ini`
- `ai-python/tests/conftest.py`（effect lifespan 隔离）
- 16 个 TestClient 文件仅 marker/无断言改动（如 `test_effect_queue.py`、`test_ws_auth.py` 等）

### D. 文档（审计/方案/卡/报告）

- `doc/audit_2026-11-27/**`（基线、A1~A6、抽查、总报告、修复方案 v1.1）
- `doc/电子规划/ag/design/R-Batch2-规划.md`
- `doc/电子规划/ag/cards/R-01~R-15`、`R-Batch1-派发说明.md`、`R-Batch2-派发说明.md`
- `doc/电子规划/ag/report/R-*`（Batch1/2 各卡报告、E2E、验收总结、本清单）
- `doc/电子规划/ag/design/Agent-Harness-执行面设计.md`（若尚未跟踪）
- `doc/agent_audit_prompts.md`（用户提供审计提示词；是否提交由用户定）
- **不提交**：`doc/autoagent.md`（他 Agent 维护，等用户裁决）

## 3. 推荐提交顺序（4 笔，均不 push）

1. `feat(ag): Batch1 工具/计划/安全/Harness Phase0`
   - §2A（代码/契约/迁移/前端/测试）+ 必要 README
2. `feat(ag): Batch2 信任边界/记忆/团队/验证/绑定/可观测`
   - §2B + 两个 2026-11-28 迁移/seed
   - `config.py` 只暂存非 proactive hunks
3. `test(ag): CI 门禁与 TestClient/effect 原生 flake 隔离`
   - §2C
4. `docs(ag): 审计报告 + v1.1 方案 + Batch1/2 卡与验收`
   - §2D

> 若用户决定一并提交 proactive 功能：先单独 commit `proactive.py + test_proactive.py + config.py 的 proactive hunks`，再做上述 4 笔；否则不要暂存 proactive hunks。

## 4. 明确排除清单

| 文件/目录 | 原因 |
|---|---|
| `ai-python/.env` | 本地密钥（gitignore） |
| `database/backup/pre-r-batch1-2026-11-27.sql`、`pre-r-batch2-2026-11-28.sql` | 数据备份（gitignore） |
| `.run/**`、`backend-java/.run/**` | 运行日志/临时证据（gitignore） |
| `demo-workspace/**` | 既有未跟踪产出 |
| `doc/autoagent.md` | 他 Agent 维护，未裁决 |
| `ai-python/app/services/proactive.py`、`tests/test_proactive.py` + `config.py` proactive hunks | 并行工作，非 Batch1/2 |
| `frontend/src/auto-imports.d.ts` | 若被 dev server 再生成且无实质 diff，不提交（当前 diff 为空） |

## 5. 证据与复审入口

- Batch1：`doc/电子规划/ag/report/R-Batch1-验收总结.md`
- Batch2：`doc/电子规划/ag/report/R-Batch2-验收总结.md`
- Gate B2：`doc/电子规划/ag/report/R-GateB2-报告.md`
- 全量审计：`doc/audit_2026-11-27/99-final-audit-report.md`
- 修复方案：`doc/audit_2026-11-27/10-remediation-upgrade-plan.md`
- CI 最新：`scripts/ci.ps1 -Fast` → PASS 493.1s（Batch2）