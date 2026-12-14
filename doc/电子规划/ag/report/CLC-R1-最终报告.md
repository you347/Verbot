# CLC-R1 升级修复最终报告（主控）

- 日期：2026-12-02
- 基线：`eb119d3`（P2-02 DayMind ChangeLog 接收与去重，默认关闭）
- 工作树：`C:\Users\Lenovo\Desktop\Verbot\.worktrees\integration`（分支 `clc-r1/integration`）
- 性质：主控验收报告。所有结论来自实际命令与隔离栈证据；未 commit、未 push、未触碰生产数据。
- 说明：本报告区分「CLC-R1 产品改动」与「主控批准的基线/测试夹具修复」，后者不计入 CLC-R1 产品补丁。

## 1. 总结论

| 门禁 | 结论 | 关键证据 |
|---|---|---|
| W0-A 契约/迁移冻结 | PASS | PyYAML/字段断言；隔离 MySQL 18/18；只改 schema/迁移/两份契约 |
| W0-B Handoff 契约冻结 | PASS | 隔离 MySQL 13/13；`task_handoffs` 表/唯一键/索引/回滚；`deploy/version.json` head 无需 bump |
| Gate 1（四 Lane） | PASS | 四 Lane 定向 Java/Python 全绿；冻结哈希一致；`check_contracts` FAIL=0 |
| Gate 2（W1 集成） | PASS | 真实隔离 MySQL+Redis+Java+Python 30/30；记忆可见性违规 0；越权 404；Handoff 幂等 |
| Gate 3（全量收口） | **PASS** | 四个新 Gate 全绿；Java/Frontend/Python 全量、W8、Job retry、WS、R-10 全绿 |

## 2. 工作树与文件所有权

- 所有 Lane 均在独立 worktree/分支：`w0a`（契约）、`r1a`（记忆）、`r1b1`（账本）、`r1c1`（配方）、`r1d1`（Lint）、`w0b`（Handoff 契约）、`h1-handoff`（Handoff Java）、`integration`（W1/最终）。
- `integration` 树冻结文件与 W0-B 哈希逐项一致：`database/schema.sql`、两份契约、4 个 `2026-12-02_*` 迁移。
- 同一路径未出现双写：Lane 路径互斥；W1 未修改任何 Lane 核心模块（主控哈希比对通过）。
- 最终树改动：81 个路径（含报告/设计副本/补丁）；产品改动均在 CLC-R1 授权路径。
- `deploy/version.json` 未改：迁移文件名排序 head 仍为 `2026-12-02_task_run_recoveries_policy`（`memory_vector_sync`/`task_handoffs` 均排在其前），`gate_w8_migrations_e2e.py` 的 manifest 对账通过。

## 3. 阶段证据

### 3.1 W0-A 契约与迁移冻结

- 新增 `memory_vector_sync`（11 列、唯一键、due 索引）；`memory_vectors.source_version INT NOT NULL DEFAULT 0`；迁移与 rollback 成对。
- `java-api.yaml`：`POST /api/v1/callback/memories/global/resolve`、`GET /api/v1/callback/tasks/{task_id}/tool-results/{result_id}`。
- `python-internal.yaml`：`POST /api/v1/memories/global/vector-sync`。
- 独立验收：schema.sql 全新建库 46 表；迁移 up/重复 1060/rollback；18/18 PASS。
- 契约先行期间 `check_contracts` 唯一预期 FAIL（vector-sync 路由未落地）；R1-A 落地后 Gate 1 FAIL=0。
- Gate 1 发现 reindex 响应契约缺口，已回 W0-A additive 追加：`enqueued/upsert/delete`，旧 `total/indexed/skipped` deprecated 保留；R1-A 已实现并测试通过。

### 3.2 Gate 1（四 Lane）

| Lane | 证据 |
|---|---|
| R1-A | Java 定向 59 tests / 0 fail；Python 记忆 159 passed；`check_contracts` FAIL=0 |
| R1-B1 | Java 18 tests / 0 fail；Python 22 passed |
| R1-C1 | Python 49 passed（recipe/handoff） |
| R1-D1 | Python 41 passed（lint）；四个 Gate 骨架可运行 |
| 附加 | R1-A reindex Controller 2 tests / 0 fail；隔离 MySQL 迁移/rollback 通过 |

### 3.3 W0-B Handoff 契约

- `task_handoffs` 9 列、PK、`uk_task_handoffs_hash`、`idx_task_handoffs_latest`、InnoDB/utf8mb4。
- POST/GET 契约含 user/task 归属 404、payload ≤16KB、敏感拒绝、canonical hash、幂等 duplicate、latest run_id 过滤。
- 独立验收：schema 47 表；迁移 up/重复/rollback 13/13 PASS；W0-A 对象保留。

### 3.4 Gate 2（W1 集成 + H1 Handoff）

真实隔离栈（随机端口/临时库/临时目录）30/30 PASS，覆盖：

- resolver 只返回 approved 活跃，正文/version 来自 MySQL；pending/rejected/deleted/expired 全部不返回；跨用户隔离；33 ID → 400。
- Python `search_global_memories` 真实 HTTP：`memory_visibility_violations=0`、`authority=java`；停 Java 后共享为空、`java_verify_error`（fail-closed）。
- 账本 GET：8000/4013 分片、offset/next_offset/total_chars/sha256 正确；跨 user/task 404；Python `read_tool_result` 与模型 `tool_result_read` 成功。
- Handoff：POST 200、重复 `duplicate=true`、latest 一致、跨用户 404、超限/敏感 400；Python `read_latest_handoff` 消费成功。
- recipe：同输入 hash 稳定、内容变化 hash 变、head 不变 static_prefix 稳定。
- 受影响回归：Python 235 passed；Java 15 类定向 exit 0；`check_contracts` FAIL=0；`check_migrations` FAIL=0。

### 3.5 W2 收口

- 四个 Gate 升级为真实门禁并实测：
  - `gate_memory_consistency_e2e.py --mode live`：PASS=19 FAIL=0 SKIP=1
  - `gate_context_ledger_e2e.py --mode live`：PASS=22 FAIL=0 SKIP=0
  - `gate_context_recipe_e2e.py --mode live`：PASS=25 FAIL=0 SKIP=0
  - `gate_context_lint_eval.py`：PASS=32 FAIL=0 SKIP=6
- SKIP 均有明确原因：memory 删除同步传播需真实 Chroma/worker；lint 场景 5–8 的真实召回由 memory live 门禁覆盖。
- Gate 3 首轮全量发现权限策略缺口：`tool_result_read` 已加入 `_TOOL_REQUIRED_PARAMS`，但未登记 `DEFAULT_TOOL_CAPABILITIES`；已由 W1 补一行 `"tool_result_read": Capability.READ`。`test_ag_permission_policy.py` 197 passed，`missing_tool_capabilities(_TOOL_REQUIRED_PARAMS)==[]`。
- 首轮全量在 48% 处被主控误判为挂起而停止；实际是 `test_stop_agent_cancels_all_running_tasks` 单跑约 53s（主树约 55s），不是回归。修复后已重新启动全量。

## 4. 关键指标

| 指标 | 结果 | 证据 |
|---|---:|---|
| `memory_visibility_violations` | 0 | memory live + Gate 2 |
| `ledger_pointer_loss` | 0 | ledger live + lint |
| `hydration_content_mismatch` | 0 | ledger live（3 段拼回 18064 字符逐字一致） |
| `recipe_hash_stability` | 稳定 | recipe live（同输入两次一致） |
| `static_prefix_stability` | 稳定 | recipe live（body 变化、head 不变） |
| `handoff_schema_valid` | 4/4（100%） | recipe live + H1 测试 |
| `hard_budget_overrun` | 未发现 | W1 集成测试 + ledger live |
| `lint_false_block` | 0 | lint eval |
| handoff 幂等 | duplicate=true / 单行 | Gate 2 + recipe live + H1 真实 MySQL |

## 5. Gate 3 全量

### 5.1 全量测试

| 套件 | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| Java 全量 | `mvn -B -q test` | 0 | **1424 tests / 0 fail / 0 error / 210 skipped**（skip 为真实 DB/Chroma 等既有 Assumption） |
| Frontend 全量 | `npm run test:run` | 0 | **829 passed / 1 skipped**；首轮 1 例 `pet-idle-emit` 为 worktree CRLF 假失败，按 LF 重新检出后 9/9 通过 |
| Python 全量 | `py -3.14 -m pytest -q`（隔离 Redis） | 0 | **2952 passed / 0 failed / 0 error / 16 skipped**（17:01） |

### 5.2 Python 全量

- 首轮（修复前，46:04）：**2950 passed / 2 failed / 16 skipped**。
- 首轮失败 1：`test_ag_permission_policy.py::TestToolCapabilityCoverage::test_orchestrator_param_table_all_classified`，`tool_result_read` 未登记权限能力；W1 已补 `Capability.READ`，197 passed。
- 首轮失败 2：`test_session_contract.py::test_schema_has_expected_tables_and_sessions`，仍断言 45 张表；CLC-R1 新增 `memory_vector_sync`/`task_handoffs` 后应为 47，已同步断言与表清单。
- 首轮另有一个约 53s 的慢测试被误判为挂起，单跑通过；另有 `test_sandbox_guard.py::TestRateLimit::test_61st_call_returns_429` 受墙钟分钟窗口/Redis 回退影响，按相邻用例同样方式注入固定 `now=1000.0` 做确定性修复（不改断言），单独补丁。
- 修复后（带隔离 Redis，17:01，exit 0）：**2952 passed / 0 failed / 0 error / 16 skipped**。

### 5.3 静态门禁

| 项 | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| Contracts | `py -3.14 scripts/check_contracts.py` | 0 | FAIL=0 WARN=10 |
| Migrations（静态） | `scripts/check_migrations.ps1` | 0 | FAIL=0 WARN=15（legacy 历史债务） |
| Migrations（真实隔离栈） | `py -3.14 scripts/gate_w8_migrations_e2e.py` | 0 | **PASS=15 FAIL=0**（含 schema/up/down/drift/旧 schema 增量/upgrade dry-run） |
| diff 空白/冲突 | `git diff --check` + 精确冲突标记 grep | 0 / 无命中 | 仅 CRLF 提示，无空白错误/冲突标记 |
| Secrets | 手工正则扫描 86 个变更文件 | 0 hits | gitleaks 不可用，官方扫描标 SKIP；手工扫描覆盖私钥/AWS/OpenAI/GitHub/Slack/Bearer |

### 5.4 既有 smoke

| Smoke | 命令 | 退出码 | 结果 |
|---|---|---:|---|
| Job retry | `py -3.14 scripts/gate_job_retry_e2e.py --skip-build`（带 PYTHONPATH） | 0 | **PASS=20 FAIL=0**；隔离 MySQL/Redis/Java；本地 JWT 被 Sa-Token 拒后按脚本回退隔离验证码登录 |
| WS reconnect | `py -3.14 scripts/gate_ws_reconnect_e2e.py` | 0 | **PASS=25 FAIL=0**；真实 Java+FastAPI+WS ticket/reconnect/catch-up |
| R-10 team long | `py -3.14 scripts/gate_r10_team_long_e2e.py` | 0 | **PASS=26 FAIL=0**；真实墙钟 133.4s；父/子任务终态、串行、通知、清理 |

## 6. fake / 真实服务边界

- 真实：隔离 MySQL 8.0、真实 Redis、真实 Java 进程、真实 FastAPI/WS、真实 Python→Java HTTP、真实 W8 迁移与升级 dry-run。
- Fake：Chroma/embedding（`vector_store.query_similar` 注入合成候选）；LLM（R-10 使用受控 OpenAI stub；W1 单测 fake）。
- 未使用真实 Chroma/百炼 LLM/API Key；未声明 token/cache 降幅。
- 所有数据库均为 Docker 随机端口/临时库；未连接宿主 3307/6380/8000/8082；未读写生产 `.env`/密钥。

## 7. 未验证项与已知边界

1. 真实 Chroma/embedding：删除最终传播、worker 重试/死信、真实语义召回质量未验证；memory live 门禁该项 SKIP。
2. 真实 LLM：模型行为、真实 provider cache 命中、token 降幅未验证；只有受控 stub。
3. 语义事件：`context_compiled/context_debt_updated/context_hydrated/context_debt_hint` 未登记到 canonical-events/PYTHON_EVENT_SPECS；W1 只写 state + 结构化日志，未伪造事件。需后续 W0 追加或接入既有事件类型。
4. Handoff：并发幂等只做单测模拟 `DuplicateKeyException`，未做多线程压测；MySQL JSON 列会规范化键顺序，完整性由 `handoff_hash` 锚定。
5. `tool_result_read` 每 run 预算为进程内计数；多 worker 不共享（W1 外层可再计数）。
6. manifest `stale` 判定、跨 worker 预算共享、provider 侧缓存命中未验证。
7. 真实部署/恢复演练不在本卡范围；未触碰生产数据。

## 8. 基线/测试夹具修复（独立于 CLC-R1 产品补丁）

1. **P2-01 基线 Bean 缺失**：`GoalAchievedService` 依赖 `GoalAchievedEvaluator`，但后者无 `@Bean`，完整 Spring 上下文无法启动。主控经用户批准新增 `GoalAchievedConfig`（仅补无状态 Bean），单独补丁 `P2-01-baseline-bean-fix.patch`。
2. **W8 old-schema 夹具缺陷**：`gate_w8_migrations_e2e.py` 把含硬编码 `USE verbot;` 的 schema.sql 应用到 `old_db`，表实际建到 `verbot`，新增 memory 迁移因 `old_db` 缺 `memory_vectors` 失败。修正夹具为在 old_db 执行前移除 `USE verbot`，单独补丁 `W8-gate-harness-fix.patch`；W8 复跑 15/0。
3. **P1 rate-limit 测试时间 flake**：`test_sandbox_guard.py::TestRateLimit::test_61st_call_returns_429` 使用真实墙钟且 Redis 故障回退 5s 冷却，60 次调用可能跨分钟窗口导致计数清零；按相邻 `test_custom_limit`/`test_window_rollover_resets` 同样方式注入固定 `now=1000.0`，断言不变。单独补丁 `P1-test-rate-limit-flake-fix.patch`。

## 9. 补丁与合流

- 产品补丁：`doc/电子规划/ag/report/CLC-R1-product.patch`（729,396 bytes；contracts + schema/迁移 + Python/Java + 四个 Gate 脚本 + 权限分类一行 + schema 契约测试 47 表）。
- 基线修复补丁：`P2-01-baseline-bean-fix.patch`。
- 测试夹具修复补丁：`W8-gate-harness-fix.patch`。
- P1 rate-limit 测试 flake 修复：`P1-test-rate-limit-flake-fix.patch`。
- 四份补丁已统一 LF，并在干净 `eb119d3` worktree 上 `git apply --check` 全部通过；此前三份实际应用后 Python 新模块导入与 `check_contracts` FAIL=0。
- 工作树本身未 commit/push。
- Lane 报告：`CLC-R1-W0A/W0B/A/B1/C1/D1/W1/H1-报告.md` 均在 `doc/电子规划/ag/report/`。

## 10. 生产数据与提交

- 是否触碰生产数据：**否**。所有 DB/Redis/Java/Python 均为隔离临时资源；临时容器/目录已清理。
- 是否 commit：**否**。
- 是否 push：**否**。
- 主树未被 CLC-R1 修改；改动保留在 `integration` worktree 与补丁中。

## 11. 最终判定

- Gate 3 结论：**PASS**。Python 全量 2952 passed / 0 failed / 0 error / 16 skipped；其余门禁全绿。
- 建议：由用户决定是否授权按补丁分批评审/提交；基线修复、W8 夹具修复、rate-limit 测试 flake 修复应分别提交，不与 CLC-R1 产品改动混在同一 commit。
