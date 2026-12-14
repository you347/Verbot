# CLC-R1-D1 执行报告：Context Lint / 12 场景夹具 / 四门禁骨架（影子运行）

- 日期：2026-12-02
- Worktree：`C:\Users\Lenovo\Desktop\Verbot\.worktrees\r1d1`
- 分支：`clc-r1/g1-eval`（基线 `eb119d3`）
- 依据：`doc/电子规划/ag/design/CLC-R1-升级修复/00-总控与协作矩阵.md`、`04-Context-Lint与评测门禁.md`、`01～03` 数据结构
- 性质：本 Lane 只做**只读 Lint + 夹具 + 门禁骨架**；不接 orchestrator、不改产品核心代码、不伪造 live 结论

## 1. 交付文件

| 路径 | 说明 |
|---|---|
| `ai-python/app/context/lint.py` | 只读 Lint 引擎；10 个诊断码；默认 shadow；finding 不含正文 |
| `ai-python/tests/test_context_lint.py` | 41 条纯函数测试（码边界、模式、只读、无正文、12 场景、畸形输入） |
| `ai-python/tests/fixtures/context_eval/scenarios.jsonl` | 12 个必测场景 |
| `ai-python/tests/fixtures/context_eval/memory_cases.jsonl` | pending/rejected/deleted/expired/approved/resolve_error |
| `ai-python/tests/fixtures/context_eval/ledger_cases.jsonl` | 短结果/长文折叠/滑出/压缩/分片水合 |
| `ai-python/tests/fixtures/context_eval/recipe_cases.jsonl` | 稳定/变化/静态前缀变化 |
| `ai-python/tests/fixtures/context_eval/handoff_cases.jsonl` | 完整/缺失/超限/敏感 |
| `scripts/gate_memory_consistency_e2e.py` | 记忆一致性门禁骨架（隔离 MySQL+Java 或 SKIP） |
| `scripts/gate_context_ledger_e2e.py` | 账本水合门禁骨架（隔离 MySQL+Java 或 SKIP） |
| `scripts/gate_context_recipe_e2e.py` | 配方/Handoff 门禁骨架（L2 checkpoint 未接 → SKIP） |
| `scripts/gate_context_lint_eval.py` | 12 场景离线评测门禁（纯函数，可独立运行） |

未修改：`ai-python/app/core/**`、`app/context/recipe.py|handoff.py|ledger.py`、`app/core/memory.py`、`backend-java/**`、`contracts/**`、`database/**`、其他 Lane 测试。

## 2. Lint 实现要点

- **只读**：所有入参用 Mapping / 属性访问的 duck typing；不 import `ledger/recipe/handoff/memory`，不发起网络、不写表。
- **不读正文**：单测用一个「访问 `content` 属性即抛异常」的 section 对象证明 **Lint 从不读取分区正文**；finding 只含 `code/severity/message/section_ids/details`，details 仅 int/str 短值。
- **默认 shadow**：`LintConfig.mode="shadow"`；`off` 零检测；`warn` 只暴露 `warning_codes`；`block` 仅对 `block_codes ∩ severity∈{P0,P1}` 生效，`raise_if_blocked()` 抛 `ContextLintBlocked`（文案无正文，由 W1 在 LLM 调用前接线）。
- **首版 10 码**：`CLC-002/003/005/006/008/009/010/011/013/016`；`CLC-001/004/007/012/014/015` 在 `DEFERRED_CODES` 明确不实现，不凑编号。
- **确定性**：findings 按 `(severity P0→P2, code)` 稳定排序，同输入重复运行结果一致。

## 3. 12 场景矩阵（`gate_context_lint_eval.py` 实测）

| # | 场景 | Lint 期望 | 结果 | 行为验证 |
|---|---|---|---|---|
| 1 | 短工具结果 | 无 finding | PASS | SKIP：需 `app.context.ledger`（R1-B1 并行） |
| 2 | 长工具结果（有 ledger_id） | 无 CLC-006 | PASS | SKIP：同上 |
| 3 | 滑出保留坐标 | 无 CLC-010 | PASS | SKIP：同上 |
| 4 | 历史压缩保留坐标 | 无 CLC-013/010 | PASS | SKIP：同上 |
| 5 | pending 共享记忆 | 无 finding | PASS | SKIP：需隔离 MySQL+Java resolver |
| 6 | rejected/deleted 共享记忆 | 无 finding | PASS | SKIP：同上 |
| 7 | 过期私有记忆 | 无 finding | PASS | SKIP：需隔离 MySQL + 真实过期过滤 |
| 8 | Java resolver 故障 | 无 finding | PASS | SKIP：需 503 故障注入与事件断言 |
| 9 | recipe 稳定 | 无 finding | PASS | SKIP：`app.context.recipe` 缺失（R1-C1） |
| 10 | recipe 变化 | 无 finding | PASS | SKIP：同上 |
| 11 | handoff 完整/缺失 | `CLC-008` | PASS | SKIP：完整消费需 `app.context.handoff` |
| 12 | 重复工具调用 | `CLC-011` | PASS | PASS（纯函数；不自动副作用重试由实现约束保证） |

指标（仅离线可计算项）：
- `lint_false_block = 0`（PASS）
- `ledger_pointer_loss = 0`（**仅 lint 元数据口径 CLC-010**，真实水合 SKIP）
- `handoff_schema_valid = 4/4`（**fixture-spec**，不是产品实现验证）
- `memory_visibility_violations / hydration_content_mismatch / recipe_hash_stability / hard_budget_overrun / handoff_sensitive_leak` = **SKIP**（原因见输出）

## 4. 实际命令与退出码

统一使用 `py -3.14`（仓库 `.venv` 未安装 pytest；`py -3.14` 已具备 pytest/httpx/pymysql）。

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `py -3.14 -m pytest tests/test_context_lint.py -q` | 0 | **41 passed**，0 failed，0 skipped |
| `py -3.14 -m py_compile scripts/gate_memory_consistency_e2e.py scripts/gate_context_ledger_e2e.py scripts/gate_context_recipe_e2e.py scripts/gate_context_lint_eval.py` | 0 | 四个脚本语法通过 |
| `py -3.14 scripts/gate_context_lint_eval.py` | 0 | `PASS=21 FAIL=0 SKIP=16` |
| `py -3.14 scripts/gate_memory_consistency_e2e.py --mode offline` | 0 | `PASS=5 FAIL=0 SKIP=3` |
| `py -3.14 scripts/gate_context_ledger_e2e.py --mode offline` | 0 | `PASS=2 FAIL=0 SKIP=4` |
| `py -3.14 scripts/gate_context_recipe_e2e.py --mode offline` | 0 | `PASS=4 FAIL=0 SKIP=4` |
| 四个脚本 `--help` | 0 | 均正常输出 usage |
| 故障注入：`gate_context_lint_eval.py --fixtures <空临时目录>` | **1** | `PASS=0 FAIL=1 SKIP=0`，`FAILURES: fixtures-present` |

说明：`SKIP` 均未计入 `PASS`；脚本最后一行固定为
`GATE <name> PASS=n FAIL=n SKIP=n duration=<s>`，随后 `FAILURES: ...`。

## 5. SKIP 原因（逐项）

- 场景 1～4：折叠/入账/滑出/压缩 stub 与 `tool_result_read` 水合需要 `app.context.ledger` / `ledger_tools.py`；这两个模块由 R1-B1 并行提供，本 worktree 不存在。
- 场景 5～8：记忆可见性、resolve 503 fail-closed、过期私有过滤需要隔离 MySQL + Java resolver + 真实 Python 召回；R1-A 的 Java/Python 实现尚未合入本 worktree（契约已冻结）。
- 场景 9～10：`app.context.recipe` 由 R1-C1 并行提供，本 worktree 缺失。
- `gate_memory_consistency_e2e.py`：契约与迁移 PASS；Java resolver、Python `vector-sync` 端点 SKIP；`--mode offline` 显式跳过隔离栈；`--mode auto` 因无现成 jar 跳过 live（不自动 `mvn package`，Java 启动成本需主控决定）。
- `gate_context_ledger_e2e.py`：账本 GET 契约 PASS；Java GET、`ledger.py`、`ledger_tools.py` 缺失 → SKIP。
- `gate_context_recipe_e2e.py`：夹具/分层诚实性 PASS；W0-B handoff 契约、`recipe.py`、`handoff.py` 缺失 → SKIP；真实 LangGraph checkpoint 未接 → SKIP。
- `gate_context_lint_eval.py`：5 个需要真实栈或产品实现的指标 SKIP（见第 3 节）。

## 6. 已验证 / 未验证边界

**已验证（L1 纯函数 + 静态核对）**
- 10 个诊断码的触发/不触发与严重度、模式语义（off/shadow/warn/block）、P2 永不阻断、未列码不阻断。
- Lint 不读取正文；finding 序列化不含哨兵正文；畸形输入不抛异常。
- 12 个场景夹具齐全且 lint 期望全部通过；L2 场景均写明 SKIP 原因，未标成 pure。
- 四个门禁脚本可 `--help`、可离线运行、SKIP 不冒充 PASS、FAIL 退出非 0。
- 契约/迁移存在性静态核对（resolver、vector-sync、ledger GET、memory_vector_sync）。

**未验证（明确披露）**
- 真实 Java resolver / 账本 GET / handoff 端点的行为与越权 404。
- 真实 MySQL 下的记忆可见性、删除传播、过期过滤、resolver 503 fail-closed。
- 真实 Chroma / embedding / LLM 的召回、水合内容一致性、token 用量。
- `recipe_hash` / `static_prefix_hash` 实际稳定性（模块由 R1-C1 提供）。
- orchestrator 的预算守卫与 `hard_budget_overrun` 实测（W1 接线）。
- provider prompt cache 命中与 token 降幅：**不作任何宣称**。

**边界声明**
- 12 个合成场景只证明诊断逻辑与夹具契约，不代表生产覆盖率。
- 夹具 handoff 校验标记为 `fixture-spec`，不是产品 `handoff.py` 实现验证。
- `ledger_pointer_loss` 在离线门禁中只按 lint 元数据（CLC-010）计算。

## 7. 硬边界与安全

- 未触碰生产数据；未连接宿主 3307/6380/8000/8082；隔离脚本使用随机端口/临时库/随机口令。
- 未新增或修改数据库迁移；无不可回滚迁移。
- 未 commit / push / add / merge / rebase。
- 未修改 `app/core/**`、`memory.py`、`ledger.py`、`recipe.py`、`handoff.py`、`backend-java/**`、`contracts/**`、`database/**`。
- `git status` 中 `contracts/*`、`database/schema.sql`、迁移与设计文档的修改/未跟踪为 W0-A 注入的预期状态，本 Lane 未改动。

## 8. 阻塞点 / 需主控决策

1. **R1-B1 / R1-C1 模块尚未进入本 worktree**：ledger/recipe/handoff 行为用例只能 SKIP；合流后需补跑 `gate_context_lint_eval.py` 与对应 E2E。
2. **R1-A Java/Python 实现未合入**：记忆一致性 E2E 业务断言未实现，当前只有契约/迁移静态核对。
3. **真实 Java 启动成本**：门禁骨架不自动 `mvn package`；live 运行需主控提供现成 jar 或确认构建成本。
4. **W1 未接线**：`block` 模式尚未在 orchestrator LLM 调用前生效；`ContextLintBlocked` 已就绪，待 Integration Lane 接入。
5. **W0-B handoff 契约缺失**：`gate_context_recipe_e2e.py` 的 handoff 契约检查 SKIP，需回 W0 追加（本 Lane 不私改 contracts）。
