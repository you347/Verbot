# CLC-R1-C1 上下文配方与交接契约（纯模块）执行报告

- Lane：R1-C1（分支 `clc-r1/c1-recipe`，基线 `eb119d3`，worktree `.worktrees/r1c1`）
- 依据：`doc/电子规划/ag/design/CLC-R1-升级修复/00-总控与协作矩阵.md`、`03-上下文配方与交接契约.md` §3/§4/§5
- 范围：只新增纯模块与单测；**不接 orchestrator/config/recovery/compose，不写数据库、不调 Java**
- 日期：2026-12-02

## 1. 结论

| 交付 | 状态 | 证据 |
|---|---|---|
| `ContextSection`/`ContextManifest`/`build_manifest` | 完成 | 18 项 recipe 单测全绿 |
| recipe hash 严格按 03 §3.3 | 完成 | 独立公式复算 + golden hash 断言 |
| 空分区/顺序/内容/静态前缀/32KB/无正文 | 完成 | 见 §5 覆盖矩阵 |
| `HandoffContract`/`HandoffItem`/`HandoffRefutation` + 序列化/校验 | 完成 | 31 项 handoff 单测全绿 |
| 16KB 上限 / done 证据 / 敏感扫描 / hash 幂等 | 完成 | 见 §5 覆盖矩阵 |
| Java 持久化 / DB / recovery / orchestrator 接线 | **未实现（明确不做）** | 见 §6 未验证项 |

## 2. 修改文件

新增（均在可写路径内）：

- `ai-python/app/context/recipe.py`
- `ai-python/app/context/handoff.py`
- `ai-python/tests/test_context_recipe.py`
- `ai-python/tests/test_context_handoff.py`
- `doc/电子规划/ag/report/CLC-R1-C1-报告.md`（本文件）

未修改：`orchestrator.py`、`config.py`、`recovery.py`、`compose.py`、`contracts/**`、`database/**`、记忆/账本 Lane 文件、`app/context/__init__.py`（未导出新模块，避免触碰非本 Lane 文件；集成层可直接 `from app.context.recipe import ...`）。

`git status --short` 中 `contracts/**`、`database/**` 的改动/未跟踪项来自 W0-A 注入，非本 Lane 产生；本 Lane 只新增上述 4 个代码/测试文件。

## 3. 与 03 文档字段对照

### 3.1 `ContextSection`（03 §3.1）

| 03 字段 | 实现 | 说明 |
|---|---|---|
| `section_id: str` | 同名 | 非空；manifest 内要求唯一（重复直接 `ValueError`） |
| `position: str` | 同名 | 限定 `head/body/tail` |
| `source_kind: str` | 同名 | 不限定枚举，由调用方按 03 列表传值 |
| `source_ref: str` | 同名 | 只放引用，不放正文 |
| `trust: str` | 同名 | 复用 `compose.TRUST_LEVELS` 四值，避免二套枚举漂移 |
| `sha256: str` | 同名 | `sha256(utf8(content))`，64 位小写；manifest 构建时校验格式 |
| `chars: int` | 同名 | `len(content)` |
| `est_tokens: int` | 同名 | `ceil(chars/4)`（整数算法，明确 estimated） |
| `included: bool` | 同名 | `False` 进入 `omitted` |
| `omission_reason: str \| None` | 同名 | 空内容 → `"empty"`；预算裁剪由调用方传 `"budget"` 等 |

无正文：`to_dict()` 只输出上述元数据，正文仅在 `build_section` 内参与 hash 后丢弃。

### 3.2 `ContextManifest`（03 §3.1）

`version / recipe_hash / static_prefix_hash / model / sections / omitted / total_chars / total_est_tokens / warnings` 与 03 逐一对应。新增仅方法 `to_dict()/to_json()/size_bytes()`，不新增数据字段。

### 3.3 Handoff（03 §4.1）

| 03 字段 | 实现 | 说明 |
|---|---|---|
| `contract_version: int` | 同名 | 固定 `1`；非 1 拒绝 |
| `task_id: int` | 同名 | 正整数 |
| `run_id/session_id: str` | 同名 | 纯模块侧仅做 ≤128 字符有界保护（DB 侧长度由 W0-B/Java 决定） |
| `stage: str` | 同名 | 限定 `planning/executing/waiting_input/done/failed/stopped` |
| `goal: str` | 同名 | ≤1000 |
| `acceptance/hard_constraints: list[str]` | 同名 | 各 ≤10 条、每条 ≤300 |
| `done/undone: list[HandoffItem]` | 同名 | 各 ≤20 条；`summary` ≤300；`done` 必须有证据 |
| `refuted: list[HandoffRefutation]` | 同名 | ≤10 条；`claim/reason` 各 ≤300 |
| `debt: HandoffDebt` | 同名（显式 dataclass） | 03 仅列 `ratio/open_omissions/recipe_hash` 注释，本实现落为冻结结构并校验：`ratio∈[0,1]`、`open_omissions≥0`、`recipe_hash` 为空或 64 位小写 sha256 |
| `next_action: str` | 同名 | ≤1000；仅建议，不自动执行 |
| `source_refs: list[str]` | 同名 | 只放 `tool_result_events#id / task_step:id / output:id` 类引用；每条非空且 ≤1000（本 Lane 附加的有界保护） |
| `created_at: str` | 同名 | 必填；`datetime.fromisoformat` 可解析（兼容 `Z`） |

`HandoffItem`：`key/summary/evidence_ref` 与 03 一致；`evidence_ref` 为 `None`/空/纯空白视为缺失。
`HandoffRefutation`：`claim/reason/evidence_ref` 与 03 一致。

附加方法/函数（非数据字段）：`to_dict/to_canonical_json/size_bytes`、`normalize_contract`、`validate_contract`、`sensitive_findings`、`prepare_contract`、`handoff_hash`、`serialize_contract`、`parse_contract`。`HandoffContract` 使用 `kw_only=True`，避免 15 个字段的位置参数误用。

`parse_contract` 拒绝未知字段，防止把原始 trace 以扩展字段形式塞进 payload。

## 4. Hash 规范实现与样例

### 4.1 实现

- `section_hash = sha256(utf8(content))`。
- `recipe_hash = sha256(utf8("clc-recipe-v1\n" + json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))))`。
- `payload.sections` 只含 included 分区（按传入顺序）：`{"id", "position", "sha256"}`。
- `payload.total_chars` = included 分区 `chars` 求和；`total_est_tokens` 亦为逐项求和（对应 §5.1“与 sections 求和一致”）。
- `payload.config` 固定四键：`context_recipe_version/tool_context_max_chars/react_context_max_chars/memory_recall_max_chars`；缺省值镜像 `config.py` 当前默认（1/4000/60000/1500），但模块**不读** `config.py`，集成层应显式传入。
- `run_id/created_at/latency` 不进入 manifest，也不参与 hash。
- `static_prefix_hash`：对 included 分区中从首个分区开始、连续 `position=="head"` 的前缀，用同一 payload 结构计算；`total_chars` 取该前缀求和。

### 4.2 样例（与 golden 断言一致）

输入分区（model=`gpt-test`，config 为默认四键）：

| section_id | position | chars | sha256 |
|---|---|---:|---|
| `policy.agent` | head | 15 | `e212b5bfdb3efbaeffd23c11bb25c27b3d31ce0ed1033b5bd9a2ba298057b4cf` |
| `policy.workspace` | head | 33 | `22ca009bf4d90eebcc783ec06961e2f1261898aafbf25ee75979b6b32120799d` |
| `memory.long_term` | body | 16 | `73d421efa460669f10aabbac37718448bd3a43eba446259f87fa92fbd301fff4` |
| `task.current` | tail | 16 | `8d4ebed5e728975247973b811cf06dd43fdd6f9fc34f3d6e0d8ce269b340b78f` |

```text
recipe_hash        = 522e48ece5b91c9b4d63a7a814c262fa33dff68559b626b5d16280f1931d947f
static_prefix_hash = e33c3bb3ad599a6c2bd77124d4de53528a92f9c09a2c56102119ee52dda5a482
total_chars = 80  total_est_tokens = 21  manifest_size = 1337 bytes
```

Handoff golden：上述 `_contract()` 样例（task_id=1001、waiting_input、1 done/1 undone/1 refuted、debt 全字段）序列化 822 bytes，
`handoff_hash = 53a1bbf8b848795d68f220fa7e31507d7555e2602746de3ffed4e11b2ede2f3b`。

### 4.3 发现并处理的规范歧义（上报项）

1. **`static_prefix_hash` 的“做同样计算”未明确 `total_chars` 取值**：本实现取“head 前缀自身的 chars 求和”，`sections` 仅前缀；已在测试 `test_static_prefix_is_only_head_sections` 固化。若主控要求改为“全量 total_chars”，只需改一处并更新 golden。
2. **`recipe_hash` 的 `total_chars` 是否含 omitted 未明说**：按 §2 不变量 2（omitted 不参与）取 included 求和；测试 `test_omitted_section_does_not_affect_recipe_hash` 固化。
3. **空 section 的判定粒度**：按 §3.3“空 section”取 `content.strip()==""`（与 `compose` 跳过纯空白块一致），而非 `content==""`。
4. **32KB 超限的降级形态未定义**：实现为 `sections=[]、omitted=[]`，保留 `recipe_hash/static_prefix_hash/total_chars/total_est_tokens`，并在 `warnings` 写入含 `section_count/omitted_count` 的聚合说明，不产生半截明细；测试断言降级前后 hash 与聚合值一致。
5. **`HandoffDebt` 只有注释没有结构**：按注释落为 `ratio/open_omissions/recipe_hash` 三字段冻结 dataclass。
6. **`handoff_hash` 是否排除 `created_at`**：按 §4.3 字面 `sha256(canonical contract)` 全字段参与；因此生产侧重试必须复用同一 `created_at` 才能命中幂等，否则会被视为新契约。已在报告中标注，供 W0-B/W2 决定是否改为排除易变字段。

## 5. 测试证据

环境：Windows PowerShell 5；`C:\Users\Lenovo\Desktop\Verbot\.venv\Scripts\python.exe` **未安装 pytest**（`No module named pytest`，退出码 1），改用 `py -3.14 -m pytest`（pytest 9.2.0）。

实际命令（cwd=`ai-python`）：

```powershell
py -3.14 -m pytest tests/test_context_recipe.py tests/test_context_handoff.py -q
# 49 passed, 13 warnings in 1.57s    EXIT=0

py -3.14 -m pytest tests/test_context_recipe.py -q --no-header
# 18 passed, 13 warnings in 0.94s    EXIT=0

py -3.14 -m pytest tests/test_context_handoff.py -q --no-header
# 31 passed, 13 warnings in 0.92s    EXIT=0

py -3.14 -m pytest tests/test_ag_context_compose.py tests/test_context_trust.py -q
# 24 passed, 13 warnings in 0.98s    EXIT=0（既有 context 回归）
```

统计：PASS=73（新增 49 + 回归 24），FAIL=0，SKIP=0。13 条 warning 均为 langsmith 对 Python 3.14 `asyncio.iscoroutinefunction` 的 DeprecationWarning，与本改动无关。

### 5.1 Recipe 覆盖（18 项）

| 用例 | 断言 |
|---|---|
| 空分区 | 不进入 `sections`、进入 `omitted`、`omission_reason="empty"` |
| 顺序稳定 | 同输入两次构建 `recipe_hash/static_prefix_hash/to_json` 全等 |
| 内容变化 | 改 body 内容 → `recipe_hash` 必变 |
| 顺序变化 | 交换分区顺序 → `recipe_hash` 必变 |
| 动态值隔离 | manifest 键集合固定，序列化无 `run_id/created_at/latency/timestamp` |
| 静态前缀 | head 不变、body 变化 → `static_prefix_hash` 不变而 `recipe_hash` 变；前缀只含 head |
| 无正文 | 4 个正文 marker 均不出现在 manifest JSON；section 键集合固定 |
| 预算 | `total_chars/total_est_tokens` 与 sections 逐项求和一致 |
| config 参与 hash | 改 `memory_recall_max_chars` → hash 变 |
| omitted 不参与 hash | 追加 omitted 分区 → hash/`total_chars` 不变 |
| 03 §3.3 公式 | 独立复算 `recipe_hash`/`static_prefix_hash` 全等 |
| golden | 固定样例 hash 字面断言（防实现漂移） |
| 参数校验 | 非法 position/trust/空 id/重复 id/空 model 拒绝 |
| 防御性空分区 | `included=True` 但 `chars=0` → 转 omitted + warning |
| 32KB 上限 | 800 分区超限后 `size_bytes≤32768`、明细置空、hash/聚合值不变、warning 含 `section_count=800` |
| 版本 | `version=CONTEXT_RECIPE_VERSION=1` |

### 5.2 Handoff 覆盖（31 项）

| 用例 | 断言 |
|---|---|
| 结构 | 15 字段齐全；canonical JSON 排序/紧凑；≤16KB |
| hash 定义 | `sha256(canonical json)` 复算一致 + golden 字面断言 |
| done 证据 | 无证据/空白证据降级到 `undone`，有证据保留；`validate_contract` 对未归一化契约明确拒绝 |
| 降级溢出 | 20 条 undone + 无证据 done → 明确拒绝（不静默丢弃） |
| 敏感信息 | Bearer / `api_key` / JWT / `password=` 四类命中即拒绝；异常只回字段名，断言不含密钥片段 |
| 正常契约 | 无敏感命中 |
| hash 幂等 | 同 payload 两次 `prepare` hash 相同；`prepare(prepared)` 不变；改 goal 后 hash 变 |
| 16KB 上限 | 合法字段级上限但总量超 16KB → 拒绝并报字节数 |
| 字段上限 | contract_version/task_id/stage/goal/next_action/acceptance/hard_constraints/done/undone/refuted/created_at/debt 14 类非法输入全部拒绝 |
| 空 debt | `HandoffDebt()` 允许（ratio=0、recipe_hash=""） |
| 往返/未知字段 | serialize→parse 相等且 hash 相同；`raw_trace` 未知字段拒绝；缺 `stage` 拒绝 |

## 6. 未验证项与边界

以下均**未验证**，不得视为已完成：

1. Java `POST/GET /tasks/{id}/handoffs`、`task_handoffs` 表、`(task_id, run_id, handoff_hash)` 唯一键幂等、user/task 越权 404、latest 排序：W0-B 未冻结且本 Lane 不写 DB/Java，全部未实现、未验证。
2. 真实 LangGraph checkpoint 上“plan interrupt 写 waiting_input → 恢复读取注入 → 终态写 done → 重放幂等”的 E2E（§5.3）：未验证，归 W1/W2。
3. `handoff.latest` 作为 system prompt tail 的注入、`handoff_missing`/CLC-008 lint：未实现，归 W2/R1-D。
4. orchestrator 把 `system_parts` 映射为 `ContextSection`、把 manifest 写入 state、`context_compiled` payload：未实现（W1 唯一写者）。
5. manifest 的 `stale=true` 判定（代码/配置版本漂移）：03 提及但纯模块未实现，需要集成层比对持久化版本。
6. 敏感扫描为**启发式**（复用 `compose.security.scrub_secrets`：Bearer/赋值式/常见厂商 token/JWT），不承诺覆盖任意高熵字符串、分片编码或二进制；命中拒绝，未命中不等于安全。
7. 未做 Unicode 规范化：按 §3.3 直接对原字符串编码，同一内容不同规范化形式会产生不同 hash（已知行为）。
8. 未跑全量 pytest/Java/Frontend/迁移；仅跑新增用例与两个既有 context 回归文件。
9. `HandoffContract` 的 `run_id/session_id ≤128`、`source_refs` 单条 ≤1000、`evidence_ref ≤512` 是本 Lane 为“有界”加的保护，03 §4.1 未逐项规定；若 W0-B/Java 列长度不同需回写 03 后调整。
10. 未生成 `scripts/gate_context_*.py` 门禁脚本（归 R1-D）。

## 7. 上报条件核对

| 上报条件 | 结论 |
|---|---|
| 03 文档 hash 规范存在歧义 | **是**（见 §4.3 第 1/2/4/6 条），已按最保守解释实现并用测试固化，请主控确认 |
| Handoff 需要保存原始 trace | **否**；当前结构只含摘要/引用，16KB 内可满足 §4.1，不需要原始 trace |
| 需要新增 canonical event | **否**；未新增事件，`context_compiled` payload 仅建议复用现有语义事件（归 W1） |
| 与现有 `compose.ContextSource` 字段冲突 | **否**；`ContextSection` 是独立结构，字段与 `ContextSource` 无同名冲突；`trust` 直接复用 `TRUST_LEVELS` 防漂移 |

## 8. 合规自查

- 未 commit / 未 push / 未 `git add` / 未 merge/rebase。
- 未修改禁止文件与 W0-A 注入文件；未读写 `.env`/密钥/生产数据。
- 未为通过测试放宽断言、跳过用例或伪造 PASS；FAIL/SKIP 均为 0 且有命令与退出码。
- 结论仅覆盖纯模块与单测；Java/DB/集成/E2E 均列未验证。
