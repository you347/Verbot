# R1-D：Context Lint 与评测门禁

- 归属：`CLC-R1-升级修复`
- 依赖：R1-A/B/C 的 manifest、debt、handoff、memory sync 结构；W1 集成钩子
- 可写：`ai-python/app/context/lint.py`（新建）、`ai-python/tests/test_context_lint.py`、`scripts/gate_context_*.py`、`scripts/gate_memory_*.py`
- 禁止：`ai-python/app/core/orchestrator.py`、`app/core/memory.py`、Java 业务代码；Lint 只消费结构，不反向修改业务
- 目标：把上下文问题从“人工读日志”变成可重复诊断；先影子运行，再对少数 P0 码开启阻断。

## 1. 当前问题

| 问题 | 证据 | 后果 |
|---|---|---|
| 无 Context Lint | 全仓未找到 `CLC-*` 诊断码实现 | 预算超限、静态/动态混排、坐标丢失只能靠人眼看 |
| 无上下文评测集 | 现有测试以单元/场景为主，不度量压缩覆盖率、补账命中 | 无法证明改动没有让上下文变差 |
| 证据口径容易虚高 | 过往报告存在“HTTP 200/字段存在”即结论的表述风险 | 不能证明模型真的能取回原文、真的不再召回错误记忆 |
| 真实 Chroma/LLM 验证边界不清 | 多数记忆/恢复测试使用 fake | 单测全绿不能代表生产行为 |

## 2. 设计不变量

1. **Lint 只读**：只接收 manifest、debt、handoff、memory sync 状态，不发起网络、不写业务表。
2. **默认 shadow**：首版只记录 finding 和指标，不阻断主链路。
3. **阻断白名单**：只有明确 P0 码可在配置允许时阻断；阻断必须发生在 LLM 调用前，且错误可读。
4. **finding 不含正文**：只含 code/severity/section_id/count/短枚举。
5. **评测分层**：纯函数、真实隔离栈、真实外部服务分层报告；不把 fake 结果写成 live。
6. **未验证必须披露**：真实 LLM 行为、provider cache 命中、真实百炼 token 降幅，没有实测就写“未验证”。

## 3. 诊断码子集

首版只实现与 Verbot 现状直接相关的子集，不追求 CLC-001～016 全覆盖。

| 码 | 严重度 | 触发条件 | 首要动作 | 首版模式 |
|---|---|---|---|---|
| `CLC-002` | P1 | `debt.d >= context_debt_warn_ratio` 连续 ≥2 步 | 检查是否需要补账提示；不自动注入 | shadow |
| `CLC-003` | P2 | `memory_vector_sync` 存在 `pending/inflight` 超过 10 分钟或 `dead>0` | 检查 worker/Chroma；读时安全仍由 resolver 保证 | shadow |
| `CLC-005` | P1 | `manifest.total_chars > react_context_max_chars` 且未触发滑出/压缩 | 检查预算守卫与旁路调用 | shadow（可在 Gate 2 后 block） |
| `CLC-006` | P1 | `tool` 分区单条 `chars > tool_context_max_chars` 且无 `tool_result_events#id` | 折叠前必须入账；否则明确不可回溯 | shadow |
| `CLC-008` | P1 | 恢复任务 `handoff_missing` | 读取 latest handoff；旧任务不阻断 | shadow |
| `CLC-009` | P2 | `position=head` 的分区包含 `memory/task/history/tool` 等动态来源 | 把动态内容移到 body/tail，保护前缀缓存 | shadow |
| `CLC-010` | P1 | `open_omissions` 中 `ledger_ref=null` 且 `omitted_chars>0` | 明确不可回溯；不得声称已入账 | shadow |
| `CLC-011` | P2 | 同一 run 内 `(tool, args_hash)` 重复 ≥3 次 | 注入“已尝试过”或返回缓存/让模型收口 | shadow；可配置 block |
| `CLC-013` | P2 | 压缩输入中已含 `COMPRESSED_MARKER`，仍被再次压缩 | 改为从原文重新生成摘要 | shadow |
| `CLC-016` | P0 | `memory_vector_sync` 中删除动作 `dead` 且原记忆仍 `is_deleted=1` | 人工/自动重放删除；读时过滤仍在 | shadow；可配置 block 新召回 |

说明：

- `CLC-001/004/007/012/014/015` 暂不实现，原因是当前没有稳定的契约锚点、冲突账本、负面记忆注入、目标漂移评分器或护栏预算结构。不得为了凑齐号码而伪造检测。
- 码表与 CLC 的原始编号对齐，但**严重度和动作是 Verbot 自己的**，不是照抄。
- `CLC-016` 的阻断不是“阻断任务”，而是“阻断新的共享召回并提升告警”；读时 resolver 已保证安全，Lint 只做治理可视化。

### 3.1 数据结构

```python
@dataclass(frozen=True)
class LintFinding:
    code: str
    severity: str                 # P0/P1/P2
    message: str                  # 短描述，不含正文
    section_ids: tuple[str, ...]
    details: dict[str, int | str] # 计数/枚举/ID，不含内容

@dataclass(frozen=True)
class LintReport:
    findings: tuple[LintFinding, ...]
    mode: str                     # shadow/warn/block
    blocked: bool
```

`message/details` 禁止放入用户输入、工具结果、记忆正文、token/密钥。

### 3.2 运行模式

```text
context_lint_mode=shadow      # off/shadow/warn/block
context_lint_block_codes=CLC-005,CLC-016
context_lint_warn_ratio=0.60
```

- `off`：零调用；
- `shadow`：运行并记录 `context_lint_finding` 语义事件与指标，不改变 prompt；
- `warn`：在 manifest.warnings 中追加短码，并记录事件，仍不改变 prompt；
- `block`：仅当 finding.code 在 `context_lint_block_codes` 且 severity=P0/P1 时，在 LLM 调用前抛 `ContextLintBlocked`；错误返回给用户可读文案，不含正文。

首版默认 `shadow`。Gate 2 通过后才允许把 `CLC-005` 放入 block 列表；`CLC-016` 只能阻断“新增共享召回”，不能阻断整个任务。

## 4. 评测集

### 4.1 数据集位置

```text
ai-python/tests/fixtures/context_eval/
  scenarios.jsonl          # 场景描述：输入结构、期望 finding/返回
  memory_cases.jsonl       # pending/rejected/deleted/expired/resolve_error
  ledger_cases.jsonl       # 长文折叠/滑出/压缩/水合
  recipe_cases.jsonl       # 稳定/变化/静态前缀
  handoff_cases.jsonl      # 完整/缺证据/超限/敏感
```

夹具不含真实用户数据；正文用合成文本，工具名/路径为虚构。

### 4.2 十二个必测场景

| # | 场景 | 期望 |
|---|---|---|
| 1 | 短工具结果 | 不折叠、不入账、无水合 |
| 2 | 长工具结果 | 折叠、有 ledger_id、可水合中段 |
| 3 | 滑出 | stub 保留 ledger_id、可读取 |
| 4 | 历史压缩 | stub 保留 ledger_id、不嵌套压缩 |
| 5 | pending 共享记忆 | 不进入 prompt |
| 6 | rejected/deleted 共享记忆 | 不进入 prompt |
| 7 | 过期私有记忆 | 不进入 prompt |
| 8 | Java resolver 故障 | 共享为空、私有保留、事件标 `java_verify_error` |
| 9 | recipe 稳定 | 同输入两次 hash 相同 |
| 10 | recipe 变化 | 改一个 section，hash 改变、static_prefix 不变 |
| 11 | handoff 完整/缺失 | 完整可消费；缺失产生 `CLC-008` |
| 12 | 重复工具调用 | 第 3 次产生 `CLC-011`，不自动副作用重试 |

### 4.3 指标与阈值

| 指标 | 门槛 | 说明 |
|---|---:|---|
| `memory_visibility_violations` | 0 | pending/rejected/deleted/expired 进入 prompt 的次数 |
| `ledger_pointer_loss` | 0 | 折叠/滑出/压缩后丢失 ledger_id 的次数 |
| `hydration_content_mismatch` | 0 | 水合内容与账本切片不一致的次数 |
| `recipe_hash_stability` | 100% | 同输入同配置重复构建 |
| `static_prefix_stability` | 100% | head 未变时静态前缀 hash 不变 |
| `handoff_schema_valid` | 100% | 必填字段/大小/证据引用 |
| `handoff_sensitive_leak` | 0 | 敏感扫描命中 |
| `hard_budget_overrun` | 0 | 超过 `react_context_max_chars` 仍调用 LLM |
| `lint_false_block` | 0 | 正常场景被 block |

**不设“token 降低 X%”门槛**，除非拿到同 provider、同模型、同窗口的真实 usage 对照；在此之前只记录 `estimated_tokens`，不宣称节省。

## 5. 分层验证

### 5.1 L1 纯函数

- 构造 manifest/debt/handoff 结构，验证 lint/finding/配方 hash；
- 用 fake Java/Chroma 验证记忆可见性；
- 用 fake LLM 脚本模拟工具调用水合；
- 不启动网络/数据库，CI 必跑。

### 5.2 L2 真实隔离栈

- 真实 MySQL（随机端口/临时库）+ 真实 Java（随机端口）+ Python 测试进程；
- Chroma 可用 fake vector store 注入，验证状态与同步逻辑；
- 可选真实 Chroma：只有存在本地 Chroma 与 embedding 配置时运行，标记 `memory_live`；
- 真实 LLM：用 deterministic model stub 驱动工具调用；真实 provider 行为另列未验证。

### 5.3 L3 真实外部服务（可选/发布前）

- 真实百炼 embedding/LLM、真实 Chroma；
- 验证 `memory_recalled` 注入、`tool_result_read` 调用、handoff 恢复；
- 失败不阻塞代码合并，但发布报告必须列出未验证项。

## 6. 门禁脚本

新增：

```text
scripts/gate_memory_consistency_e2e.py
scripts/gate_context_ledger_e2e.py
scripts/gate_context_recipe_e2e.py
scripts/gate_context_lint_eval.py
```

### 6.1 `gate_memory_consistency_e2e.py`

- 启动隔离 MySQL + 测试 Java（或直接调用 service + 假 Python）；
- 创建 pending/approved/rejected/deleted/expired 记录；
- 执行真实 Python `search_global_memories` / `search_agent_memories`；
- 断言可见性违规 0、同步状态正确、删除最终传播；
- 故障注入：Java resolver 返回 503，断言共享为空且事件标记。

### 6.2 `gate_context_ledger_e2e.py`

- 构造超长工具结果，走折叠/滑出/压缩；
- 模型 stub 调用 `tool_result_read`；
- 对比账本原文与返回片段；
- 越权 task/user 返回 404；
- 断言坐标不丢、内容一致、预算上限生效。

### 6.3 `gate_context_recipe_e2e.py`

- 真实 LangGraph checkpoint；
- 构建两次上下文，断言 recipe hash/static prefix；
- 修改一个 section，断言 hash 变化；
- 生产/读取 handoff，断言幂等、越权、缺失；
- 恢复后注入 tail，不自动执行 next_action。

### 6.4 `gate_context_lint_eval.py`

- 跑 12 场景；
- 输出 finding 矩阵与指标；
- `memory_visibility_violations==0`、`ledger_pointer_loss==0`、`handoff_schema_valid==100%`；
- 任一 P0 失败退出非 0；
- P1/P2 失败按门禁配置退出，不能静默忽略。

每个脚本必须输出：

```text
GATE <name> PASS=<n> FAIL=<n> SKIP=<n> duration=<s>
FAILURES: ...
```

不得以“HTTP 200”代替业务断言；不得把 skip 计入 pass。

## 7. 发布门禁

| 阶段 | 必须通过 | 可选 |
|---|---|---|
| W0 | 契约/schema/迁移测试 | — |
| Gate 1 | L1 纯函数、Java/Python 单测、隔离 DB | — |
| Gate 2 | L2 真实隔离栈、四条 Lane 集成、无越权/无预算溢出 | 真实 Chroma |
| Gate 3 | 全量 Python/Java/Frontend/Contracts/Secrets/Migrations + 四个新 Gate + 既有 E2E smoke | 真实 LLM/百炼 |

发布前报告必须写：

- 实际命令与退出码；
- PASS/FAIL/SKIP 计数；
- 真实服务与 fake 的边界；
- 未验证项；
- 是否存在不可回滚迁移；
- 是否触碰生产数据（必须为“否”）。

## 8. 观测

事件/指标：

- `context_lint_finding`：code/severity/mode/count；
- `context_compiled`：recipe hash/static prefix/sections/chars/estimated tokens；
- `context_debt_updated`、`context_hydrated`、`context_debt_hint`；
- `handoff_written`、`handoff_missing`；
- `memory_vector_sync` 积压/死信。

告警：

- `handoff_sensitive_leak > 0`；
- `memory_visibility_violations > 0`（Gate/测试环境立即失败）；
- `hard_budget_overrun > 0`；
- `CLC-016` 删除同步 dead 持续 10 分钟。

## 9. 明确不做

- 不用 Lint 替代权限/召回安全过滤；
- 不把 Lint finding 正文写入事件；
- 不因 Lint 警告自动重试工具或自动改变计划；
- 不宣称 prompt cache 命中提升，除非有 provider 侧真实命中数据；
- 不把 12 个合成场景当作生产覆盖率证明。