# CLC-R1 / W1 集成执行报告

- 日期：2026-12-02
- 分支 / worktree：`clc-r1/integration` @ `C:\Users\Lenovo\Desktop\Verbot\.worktrees\integration`
- 基线：`eb119d3` + W0-A/W0-B 冻结文件 + R1-A / R1-B1 / R1-C1 / R1-D1 代码与测试
- 角色：W1 Integration（本波次唯一修改 orchestrator / config / registry 的智能体）
- 纪律：**未** commit / push / git add / merge / rebase；未修改 `contracts/**`、`database/**`、Java、各 Lane 核心模块语义、其他 Lane 测试；未触碰 `.env`/密钥/生产数据。

## 1. 结论速览

| 验收项 | 结果 | 证据 |
|---|---|---|
| 接入前后 prompt golden 文本一致（recipe 只记录不重排） | 通过 | `test_prompt_text_is_identical_with_recipe_on_and_off`：开关 on/off 的 SystemMessage 文本逐字相等 |
| manifests/recipe hash 写入 state/ctx，稳定可复现 | 通过 | `test_recipe_hash_is_stable_for_same_state`；`context_manifest` 写 state + ctx 属性 + 结构化日志 |
| 折叠 / 滑出 / 压缩均保留账本坐标并可 `tool_result_read` 取回 | 通过（离线 + fake Java） | `test_fold_footnote_points_to_tool_result_read`、`test_evict_stub_keeps_coordinate_and_points_to_tool_result_read`、`test_compression_stub_keeps_coordinate_and_is_idempotent`、`test_hydration_repays_debt_in_execute` |
| 无 pending/rejected/deleted/expired 记忆进入 prompt | 由 R1-A 保证；W1 只补齐来源枚举 | `memory_recalled.source` 现可为 `java` / `java_verify_error`（仅枚举，不含正文） |
| 负债 L/R 计量、clamp、滞回提示；默认 shadow 不注入原文 | 通过 | `test_debt_accumulates_on_omission_and_repays_on_hydration`、`test_debt_hint_hysteresis`、`test_fold_in_execute_creates_debt_and_manifest` |
| shadow lint 不改变行为；block 仅白名单码、且在 LLM 前 | 通过 | `test_lint_shadow_records_without_blocking`、`test_lint_block_only_for_whitelisted_codes` |
| handoff 恢复可消费、只作背景、不自动执行 next_action | 通过（fake client / 单元） | `test_read_latest_handoff_parses_payload`、`test_handoff_injected_as_tail_system_message`、`test_handoff_renders_as_background_only` |
| 定向 Python 全绿 / 受影响 Java 全绿 | 通过 | 见 §4 |

## 2. 修改文件

### 2.1 代码（全部在可写路径内）

| 文件 | 改动 |
|---|---|
| `ai-python/app/core/config.py` | 新增 CLC feature flags（ledger hydration / debt / recipe / handoff / lint）与配置校验（比例 [0,1]、正整数、repay ≤ warn） |
| `ai-python/app/core/orchestrator.py` | 注入 `task_id/run_id/user_id`（白名单工具）；注册/选择 `tool_result_read` + 包装层 run 预算；折叠/滑出脚注与 stub；负债 L/R、滞回提示；ContextManifest 构建并写 state/ctx；LLM 前 Context Lint；handoff tail 注入；`memory_recalled.source` 接入 R1-A 标记；`execute_node` 回写元数据 |
| `ai-python/app/tools/registry.py` | 开关开启时注册 `tool_result_read`（原生 schema，含 required/类型/上限；不含任务上下文）；新增签名适配 handler（满足 R-01 工具契约） |
| `ai-python/app/context/compression.py` | `_build_stub`（工具分支）保留最多 3 个 `tool_result_events#id` 并指引 `tool_result_read`；无坐标时明说「未入账、不可回溯」；`CompressionStats.omissions` 供负债计量（`to_event_payload` 仍固定 4 键） |
| `ai-python/app/core/recovery.py` | 最小 Handoff 消费接线：`read_latest_handoff()`（只读 GET、404/故障按缺失、不伪造）；`_rehang_direct` 在重绑 run_id 的同一次 `aupdate_state` 写入 `handoff_contract/context_resumed/handoff_missing`（默认开关关闭时不触达） |
| `ai-python/tests/test_tool_context_fold.py` | 仅更新 2 行“旧脚注文案”断言为新的 CLC 口径（无账本坐标 → 明说不可回溯）；未放宽其他断言 |
| `ai-python/tests/test_clc_r1_integration.py`（新增） | 23 项 W1 集成验收测试 |

### 2.2 新增 feature flags（默认值）

```text
context_ledger_hydration_enabled=true
context_ledger_max_reads_per_run=8          # 包装层权威预算（工具内另有兜底）

context_debt_enabled=true
context_debt_warn_ratio=0.60
context_debt_repay_ratio=0.25
context_debt_hint_min_steps=3
context_debt_hint_cooldown_steps=3
context_debt_max_refs_per_hint=3
context_debt_max_omissions=32
context_debt_hint_mode=shadow               # 新增：off/shadow/inject；默认只记录不改 prompt

context_recipe_enabled=true
context_manifest_max_bytes=32768
context_handoff_enabled=false               # 首版默认关闭（与 03 §6 一致）
context_handoff_max_bytes=16384

context_lint_mode=shadow
context_lint_block_codes=CLC-005,CLC-016
context_lint_warn_ratio=0.60
```

关闭时的行为：
- hydration 关闭：不注册 `tool_result_read`，脚注回到“重新调用工具”，但**坐标仍保留**（安全修复不回退）；
- debt 关闭：不计量、不提示；
- recipe 关闭：不构建 manifest，prompt 不受影响；
- handoff 关闭：不读 latest、不注入 tail；
- lint `off`：零检测。

## 3. 接入设计与关键实现

### 3.1 注入参数（02 §4.3）

- 只对 `_TASK_CONTEXT_INJECTED_TOOLS = {"tool_result_read"}` 注入 `task_id/run_id/user_id`。
- **刻意不全局注入**：`daymind_update_task/daymind_delete_task` 的模型参数本身叫 `task_id`（DayMind 业务 id），全局注入会把模型参数覆盖成 Verbot 任务 id。测试 `test_injected_context_reaches_whitelisted_handler_only` 固化两条路径。
- 模型参数 schema（`tool_result_read`）只有 `ledger_id/offset/max_chars`，`required=["ledger_id"]`，无任务上下文（`test_tool_schema_does_not_expose_task_context`）。

### 3.2 读取预算与信任边界

- 包装层 `_consume_hydration_read_budget(task_id, run_id)` 为权威计数（默认 8/run）；超限直接返回失败 `ToolResult`，**不触达 handler / Java**（`test_wrapper_budget_stops_before_handler`）。
- 工具内部 `MAX_READS_PER_RUN` 保留为兜底；两层阈值默认一致（8）。
- `tool_result_read` 的 handler 已按来源工具加 UNTRUSTED 边界（`external/workspace`）；orchestrator **不再二次包裹**、**不再折叠/入账该结果**，避免外层 `workspace` 覆盖内层 `external`，也避免“取回后立刻又压缩”的嵌套负债。

### 3.3 折叠 / 滑出 / 压缩 stub

- 折叠（有坐标）：`原文已入账 tool_result_events#N；如需被省略的中段，可调用 tool_result_read(ledger_id=N, offset=..., max_chars=...)`。
- 折叠（无坐标）：`原文未入账，当前不可回溯；只能重新调用 <tool>(...)，且结果可能已漂移`。
- 滑出（有坐标）：`tool_result_events#N 可用 tool_result_read(ledger_id=N) 按片段读取`；无坐标：`原文未入账，当前不可回溯`。
- 历史压缩：工具 stub 提取最多 3 个 `tool_result_events#id` 并指引 `tool_result_read`；无坐标写「原文未入账，不可回溯」；不保留正文，带 `COMPRESSED_MARKER` 的行二次压缩跳过。
- 顺序未变：单条折叠 → 总量滑出 → 历史压缩 → 预算守卫；任一步都不覆盖上一步坐标。

### 3.4 ContextManifest（03 §3.5）

- `system_parts` 仍按原代码路径逐段拼接（**文本零改动**），同时用 `_add_part()` 记录每个 part 的 `section_id/position/source_kind/trust`。
- `build_manifest` 使用真实 `tool_context_max_chars / react_context_max_chars / memory_recall_max_chars` 与 `context_manifest_max_bytes`。
- 写入：`state["context_manifest"]`、`ctx.context_manifest`（若任务在 `_running_tasks`）与结构化日志（recipe_hash / static_prefix_hash / 分区数 / 总字符 / 估算 token）。
- `history.tool` 分区的 `source_ref` 写入实际出现的 `tool_result_events#id`（最多 8 个），使 CLC-006 只在“真的没有坐标”时触发，避免聚合分区误报。

### 3.5 ContextDebt（CLC-DEBT-V1，02 §6）

- `open_omissions` 最多 32 条，超出淘汰最旧并累计 `omission_dropped`；只存计数/枚举/账本 id。
- `L = omitted_chars / react_context_max_chars`，`R = hydrated_chars / budget`，`d = clamp(d + L - R, 0, 1)`；`estimated` 口径，未冒充 provider token。
- 折叠用 `omission_sink` 回填 omitted/retained；滑出用 `debt_sink`；压缩用 `CompressionStats.omissions`；水合只在 `tool_result_read` 成功后按 `returned_chars` 抵扣。
- 滞回：`d ≤ repay_ratio` 才重置 `last_hint_step`；`d ≥ warn_ratio` 且 `step ≥ min_steps` 且距上次提示 ≥ cooldown 才触发；提示只列最多 3 个 `tool_result_read(ledger_id=...)`，**不注入原文**。
- `context_debt_hint_mode=shadow`（默认）只记录日志、更新提示节奏，**不修改 prompt**；`inject` 才追加一条独立 SystemMessage（并作为 `context.debt_hint` 分区记录）。设计 02 §8 的“第三阶段先只记录”由此落地。
- 补账提示窗口内跳过**非必要**历史压缩（硬水位滑出仍执行），对应 02 §6.3。

### 3.6 Context Lint（04 §3.2）

- 每轮 `ainvoke` 之前运行：`LintConfig.from_settings` + `lint_context(...)` + `raise_if_blocked(report)`。
- 默认 `shadow`：findings 只写 `state["context_lint"]`（mode/codes/blocked）与结构化 WARN 日志，不改 prompt。
- `block` 模式仅当 `finding.code ∈ context_lint_block_codes` 且 severity ∈ {P0,P1} 才抛 `ContextLintBlocked`；`warn` 只暴露短码。
- `CLC-008` 依赖 `context_resumed` + `handoff_contract`；`CLC-011` 依赖本 run 的 `(tool, args_hash)` 记录（只存指纹）。
- 未向 Lint 提供 `memory_sync` / `compression` 结构（orchestrator 无进程内可信来源），因此 CLC-003/CLC-013/CLC-016 在 W1 链路不会触发；见 §7。

### 3.7 Handoff 消费（03 §4.4）

- `recovery.read_latest_handoff()`：GET `/api/v1/callback/tasks/{task_id}/handoffs/latest?user_id=`，复用 `X-Internal-Key`；404/非 2xx/网络/非法 JSON → `None`（不伪造）。
- `_rehang_direct` 在原有 `aupdate_state(config, {"run_id": target})` 中**合并**写入 `context_resumed/handoff_missing/handoff_contract`，不新增状态机节点、不 resume。
- `_call_llm_for_reply` 仅在 `context_handoff_enabled=true` 时把 `handoff_contract` 渲染为 tail SystemMessage；`next_action` 明确标注“仅建议，系统不会自动执行”，代码不据此发起任何工具调用。
- handoff 不复制进短期记忆；payload 只含引用/摘要/短枚举（≤16KB，由 R1-C1 校验）。

## 4. 命令、退出码与通过计数

### 4.1 Python（cwd = `ai-python`，解释器 `py -3.14`）

| 命令 | 退出码 | 结果 |
|---|---:|---|
| `py -3.14 -m py_compile app/core/orchestrator.py app/core/config.py app/core/recovery.py app/tools/registry.py app/context/compression.py` | 0 | 编译通过 |
| `py -3.14 -m pytest tests/test_clc_r1_integration.py tests/test_context_ledger.py tests/test_context_recipe.py tests/test_context_handoff.py tests/test_context_lint.py tests/test_context_compression.py tests/test_tool_context_fold.py tests/test_tool_result_ledger.py tests/test_untrusted_boundary.py tests/test_memory_recall_injection.py -q` | 0 | **222 passed**，0 failed，0 skipped |
| `py -3.14 -m pytest tests/test_orchestrator.py tests/test_recovery.py tests/test_config.py tests/test_tool_contract.py -q` | 0 | **76 passed** |
| `py -3.14 -m pytest tests/test_p1_acceptance.py tests/test_delegate_tool.py tests/test_ag_mcp_runtime.py tests/test_tool_binding.py tests/test_health.py tests/test_tools_system.py tests/test_office_tools.py -q` | 0 | **143 passed / 3 skipped**（既有 Assumption skip） |
| `py -3.14 -m pytest tests/test_orchestrator.py tests/test_tool_ledger_orchestrator.py tests/test_tool_ledger_client.py tests/test_tool_context_fold.py -q`（接线后首轮回归） | 0 | **89 passed** |
| `py -3.14 -m pytest tests/test_recovery_real_checkpoint.py -q` | 0 | **18 passed**（与 `test_recovery.py` 合计） |

新增测试 23 项（`tests/test_clc_r1_integration.py`），逐项对应 §1 验收表。

### 4.2 门禁脚本（cwd = worktree 根）

| 命令 | 退出码 | PASS / FAIL / SKIP |
|---|---:|---|
| `py -3.14 scripts/gate_context_ledger_e2e.py --mode offline` | 0 | 7 / 0 / 1（`live-isolated-stack` SKIP：offline） |
| `py -3.14 scripts/gate_context_recipe_e2e.py --mode offline` | 0 | 8 / 0 / 3 |
| `py -3.14 scripts/gate_context_lint_eval.py` | 0 | 21 / 0 / 16 |
| `py -3.14 scripts/gate_memory_consistency_e2e.py --mode offline` | 0 | 6 / 0 / 2 |
| `py -3.14 scripts/check_contracts.py` | 0 | **FAIL=0 WARN=10**（W0-A/R1-A 的 vector-sync 路由缺失 FAIL 已随 R1-A 消失） |
| `.\scripts\check_migrations.ps1` | 0 | **FAIL=0 WARN=15**（全部为 2026-11-22 之前 legacy 债务） |

### 4.3 Java（cwd = `backend-java`，只运行、不修改）

```powershell
mvn -B -q "-Dtest=CallbackToolResultReadTest,CallbackToolResultReadControllerTest,GlobalMemoryResolveControllerTest,MemoryServiceImplReindexTest,MemoryServiceImplLifecycleSyncTest" test
```

- 退出码：**0**
- Surefire 汇总：**32 tests / 0 failures / 0 errors / 0 skipped**
  - CallbackToolResultReadControllerTest 7、CallbackToolResultReadTest 11、GlobalMemoryResolveControllerTest 4、MemoryServiceImplLifecycleSyncTest 7、MemoryServiceImplReindexTest 3

## 5. 与各 Lane 的接口对照

| Lane / 来源 | 提供的接口 | W1 使用方式 | 一致性 |
|---|---|---|---|
| W0-A / W0-B（契约/迁移） | `GET /callback/tasks/{id}/tool-results/{id}`、`POST/GET .../handoffs[/latest]`、`task_handoffs`、`memory_vector_sync` | 只调用契约路径；未改 contracts/schema/migrations | 一致 |
| R1-A | `app.core.memory.get_last_shared_recall_source()` | `_recall_memories_for_task` 读取后写入 `memory_recalled.source`（仅允许 `chroma/java/java_verify_error`）；旧 fake 无该函数时保持 `chroma` | 一致；只传枚举 |
| R1-B1 | `app.context.ledger.parse_ledger_refs/read_tool_result/LedgerSlice/ToolLedgerInvalidRequest/ToolLedgerUnavailable`；`app.tools.ledger_tools.TOOL_*/tool_result_read/MAX_READS_PER_RUN/wrap_ledger_content` | 注册工具、包装层预算、折叠/滑出/压缩坐标、水合 R 计量 | 一致；未改 Lane 代码 |
| R1-C1 | `recipe.ContextSection/ContextManifest/build_manifest`（另用模块导出的 `build_section`）；`handoff.parse_contract/HandoffContract` | manifest 记录；handoff 渲染与消费 | 一致；`prepare_contract/handoff_hash` 未用（生产写入属 H1/W2，见 §7） |
| R1-D1 | `lint.LintConfig/LintReport/lint_context/raise_if_blocked/ContextLintBlocked` | LLM 前只读诊断、shadow/block 接线 | **命名不一致**：任务描述写 `evaluate`，实际导出为 `lint_context`（见 §6） |
| 任务描述 vs 实现 | `compression._tool_stub` | 实际函数为 `_build_stub`（已按 02 §5.3 改造） | **命名不一致**（见 §6） |

## 6. 上报项（按任务“上报条件”核查）

1. **Lane 接口与文档/任务描述不一致（非阻塞）**
   - `app.context.lint` 导出的是 `lint_context(...)`，不是任务描述里的 `evaluate`；W1 按实际导出接线。
   - `compression` 的工具 stub 函数是 `_build_stub`，不是任务描述里的 `_tool_stub`；已改造 `_build_stub`。
2. **新增 canonical 事件未登记（阻塞“事件证据”，不阻塞行为）**
   - 03 §3.4 / 02 §6.4 / 04 §8 要求 `context_compiled`、`context_debt_updated`、`context_hydrated`、`context_debt_hint`。
   - 这些类型不在 `app/services/semantic_events.py::PYTHON_EVENT_SPECS`，也不在 `contracts/events/canonical-events.yaml`；而 03 §3.4 又明确“不新增 canonical event 类型”。W1 **没有**私改契约或 `semantic_events.py`，因此本轮只写 `state/ctx` 与结构化日志，**不伪造事件 PASS**。需主控决策：允许回 W0 追加这 4 个事件类型，或接受首版“日志 + state 元数据”。
3. **Handoff 生产侧与 Java 持久化未实现（H1 并行）**
   - Python 只实现“恢复前读取 latest”的消费；`POST /handoffs` 的生产时机（plan interrupt 前 / 终态）与 Java `task_handoffs` 落库属 H1/W2。
   - 真实 Java E2E **未验证**；本轮用 fake client 验证了 URL/参数/解析/缺失语义。未伪造 PASS。
4. **门禁脚本文案滞后（R1-D 文件，未修改）**
   - `gate_context_lint_eval.py` 对 recipe/handoff/budget 三项是**硬编码 SKIP**（理由仍写“R1-C1 缺失/W1 未接线”），与当前代码状态不符。
   - `gate_memory_consistency_e2e.py` 只在 `CallbackController.java` 里找 `memories/global/resolve`；R1-A 实际实现位于 `memory` 包（`GlobalMemoryResolveController`），因此报 SKIP。
   - 未修改，属 R1-D Lane 资产；建议合流后刷新。
5. **未改变任务状态机**：Handoff 消费只做 `aupdate_state` 合并写入，不 resume、不加节点、不改路由。

## 7. 未验证项（明确披露）

1. **真实 Java HTTP E2E**：`tool_result_read` → Java GET → 内容一致性、越权 404、预算上限，未在真实 Java 进程 + 隔离 MySQL 上跑；仅有 Java 单测（32 项）与 Python fake。
2. **真实 LangGraph checkpoint 的 handoff 恢复闭环**：rehang → 注入 tail → 用户确认 → execute 读到 handoff；未验证（H1 未合入）。
3. **Lint 的 CLC-003 / CLC-013 / CLC-016**：orchestrator 未提供 `memory_sync` / `compression` 结构，W1 链路不会触发；需 W2/后续接入真实同步箱状态。
4. **Provider prompt cache 命中 / token 降幅**：未实测，不作任何宣称；manifest 的 `est_tokens` 为 `ceil(chars/4)` 估算。
5. **真实 Chroma / embedding / 百炼 LLM**：未调用；`memory_recalled.source=java` 的真实链路依赖 R1-A Java resolver 运行时。
6. **manifest `stale=true`（代码/配置漂移）**：03 提及但本轮未实现持久化版本比对。
7. **handoff 生产（写路径）与幂等**：归 H1/W2，未验证。
8. **跨 worker 预算**：包装层预算为进程内计数；多 worker 下每个 worker 各有一份（与 R1-B1 报告一致），未做分布式共享。
9. **`_run_context_lint` 异常路径**：`except Exception` 中延迟导入 `ContextLintBlocked`；若该模块本身不可导入会向上抛（fail-closed 而非静默），未单测此极端路径。

## 8. PASS / FAIL / SKIP 汇总

| 类别 | PASS | FAIL | SKIP |
|---|---:|---:|---:|
| 新增 W1 集成测试 | 23 | 0 | 0 |
| CLC 相关 Python 批次（含新增） | 222 | 0 | 0 |
| orchestrator/recovery/config/contract | 76 | 0 | 0 |
| 工具注册/健康/绑定/Office 批次 | 143 | 0 | 3（既有 Assumption） |
| Java 定向 | 32 | 0 | 0 |
| 四个 Gate（offline） | 42 | 0 | 22 |
| contracts / migrations 静态检查 | FAIL=0（WARN=10 / 15） | 0 | — |

## 9. 关键文件清单

- `ai-python/app/core/orchestrator.py`
- `ai-python/app/core/config.py`
- `ai-python/app/tools/registry.py`
- `ai-python/app/context/compression.py`
- `ai-python/app/core/recovery.py`
- `ai-python/tests/test_clc_r1_integration.py`（新增）
- `ai-python/tests/test_tool_context_fold.py`（仅 2 行文案断言更新）

## 10. 合规自查

- 未 commit / push / git add / merge / rebase。
- 未修改 `contracts/**`、`database/**`、`backend-java/**`、`app/core/memory.py`、`app/routers/internal.py`、`app/context/{ledger,recipe,handoff,lint}.py`、`app/tools/ledger_tools.py`。
- 未把工具正文 / prompt 正文写入 canonical events、state manifest、debt 或日志；manifest/debt/lint 只含元数据、计数、hash 与引用。
- 未自动把账本原文重新注入；补账必须由模型显式调用 `tool_result_read`。
- 未缓存跨任务账本内容；`tool_result_read` 结果不二次入账/折叠。
- 未为通过测试放宽断言；`test_tool_context_fold.py` 的两行更新是**产品文案变更**（无坐标必须说“不可回溯”），不是弱化安全断言。

## 11. Gate 3 修复：tool_result_read 能力分类

### 11.1 失败与根因

Gate 3 失败：

```text
tests/test_ag_permission_policy.py::TestToolCapabilityCoverage::test_orchestrator_param_table_all_classified
AssertionError: missing_tool_capabilities(_TOOL_REQUIRED_PARAMS) == [] 实际 ['tool_result_read']
```

根因：W1 注册 `tool_result_read` 并写入 `orchestrator._TOOL_REQUIRED_PARAMS`，但未在
`app/safety/permission_policy.py::DEFAULT_TOOL_CAPABILITIES` 登记能力分类，导致权限策略把它当
“未分类工具” fail-closed 拒绝。

### 11.2 修复（主控批准的一次性最小范围）

`ai-python/app/safety/permission_policy.py`，仅新增一行：

```python
# CLC-R1：账本只读补账工具（只读、任务绑定、有界片段；与 file_read 同口径）
"tool_result_read": Capability.READ,
```

未改其他工具分类、未改策略逻辑、未改产品逻辑/契约/schema/其他 Lane 文件。

### 11.3 命令、退出码与结果

| 命令（cwd = `ai-python`） | 退出码 | 结果 |
|---|---:|---|
| `py -3.14 -m pytest tests/test_ag_permission_policy.py::TestToolCapabilityCoverage -q` | 0 | **9 passed**，0 failed，0 skipped |
| `py -3.14 -m pytest tests/test_ag_permission_policy.py -q` | 0 | **197 passed**，0 failed，0 skipped |
| `py -3.14 -c "..."` 直接断言 | 0 | `missing = []`；`ASSERT_OK missing_tool_capabilities(_TOOL_REQUIRED_PARAMS) == []` |

断言输出原文：

```text
missing = []
ASSERT_OK missing_tool_capabilities(_TOOL_REQUIRED_PARAMS) == []
```

说明：直接断言时另有一条既有告警“写后校验策略缺口：… ['code_exec', 'shell_exec']”，
与本修复无关（写工具未声明交付物时默认 unverified，属既有策略行为），未做改动。

