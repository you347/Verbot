# AG-2 执行报告 · Rules/AGENTS.md + 工作区索引 + 上下文组装（Wave A）

- 卡：`doc/电子规划/ag/cards/AG-2-CONTEXT.md`
- 工作树：`C:/Users/Lenovo/Desktop/Verbot-worktrees/ag2`；分支 `feat/ag2-context`；基线 `7c12b11`（tag `ag-baseline-2026-11-22`）
- 状态：**已交付，未 commit**（工作树保留改动供主控 G-A2 审核）
- 纪律：未改 orchestrator/config/registry/contracts/database/前端/PET/SE；未新增依赖；未调 LLM/网络；未读 `.env`/密钥；未起/停服务与真壳。

## 0. 结论速览（V-1 ~ V-6）

| # | 判据 | 结果 | 证据 |
|---|---|---|---|
| V-1 | AGENTS.md 根/嵌套优先级正确 | **通过**：根 + 目标祖先链，目录越深优先级越高 | `test_agents_root_and_nearest_ancestor_priority` 等 |
| V-2 | 项目/用户/显式规则顺序与冲突策略符合 §4.1 | **通过**：显式 400 > AGENTS 300+深度 > 项目 200 > 用户 100；同层按路径排序；全部保留来源 | `test_explicit_project_user_priority_and_project_ordering`、`test_discovery_is_deterministic` |
| V-3 | 索引跳过忽略/敏感文件、不跟随符号链接、预算上限 | **通过**：忽略目录/敏感文件/`.ssh`/文件与目录链接；`max_files`/`max_file_bytes`/`max_scan_entries`；JSON 可序列化 | `test_ag_context_index.py` 11 例（链接测试在 Windows 用 junction 实测） |
| V-4 | compose 按预算截断、带 citations、空工作区不抛错 | **通过**：字符预算、逐块 citation、预算不足保留高优先级、空输入返回空 bundle | `test_ag_context_compose.py` 13 例 |
| V-5 | 零 orchestrator/config/contracts/registry 改动；diff 仅在白名单 | **通过**：`git diff --stat` 为空；`git status --short` 仅 4 项白名单（报告另计） | §8 |
| V-6 | 未实测/风险披露 | **已列明** | §9 |

定向门禁：**38 passed, 1 skipped**（唯一 skip 为 Windows 无权限创建文件符号链接，见 §9）。
全量：**1145 passed, 34 skipped**（含本卡新增 38 例，无失败）。

## 1. 交付物

| 文件 | 类型 | 说明 |
|---|---|---|
| `ai-python/app/context/__init__.py` | 新建 | 公共 API 导出与包说明 |
| `ai-python/app/context/rules.py` | 新建 | 规则发现/读取/优先级（AGENTS.md、项目、用户、显式） |
| `ai-python/app/context/index.py` | 新建 | 工作区轻量索引 + 关键词检索 + 单文件条目读取 |
| `ai-python/app/context/compose.py` | 新建 | 字符预算上下文组装 + orchestrator 一站式入口 |
| `ai-python/app/context/security.py` | 新建（内部辅助） | 敏感文件统一判定 + head 密钥启发式擦除 + 二进制探测 |
| `ai-python/tests/test_ag_context_rules.py` | 新建 | 15 例（1 skip） |
| `ai-python/tests/test_ag_context_index.py` | 新建 | 11 例 |
| `ai-python/tests/test_ag_context_compose.py` | 新建 | 13 例 |

> `security.py` 位于卡面白名单目录 `ai-python/app/context/**` 内，作为 rules/index 共用的内部策略层，避免两处敏感判定漂移；不从包外暴露非 API 符号（公共导出仍集中在 `__init__.py`）。

## 2. 模块 API

### 2.1 `app.context.rules`

```python
@dataclass(frozen=True)
class RuleSource:
    kind: str            # explicit | agents_md | project | user
    path: str            # citation 展示路径（工作区内相对 posix）
    priority: int
    text: str
    truncated: bool = False

@dataclass
class RuleBundle:
    sources: list[RuleSource]   # 已按 (-priority, kind, path) 排序
    warnings: list[str]
    text_by_priority: list[str]  # property：按优先级高→低的文本块
    is_empty: bool               # property

def discover_rules(
    workspace_root: str | Path,
    *,
    target_paths: Sequence[str | Path] = (),
    user_rules_path: str | Path | None = None,
    explicit_rules: Sequence[str | Path] = (),
    max_file_bytes: int = 64 * 1024,
) -> RuleBundle
```

行为要点：

- 只读 UTF-8（`utf-8-sig` 兼容 BOM）；二进制（NUL/高控制字符比）与非 UTF-8 文件跳过并 warning；
- 单文件字节上限（默认 64 KiB，可注入）；超限按字节截断、`truncated=True` + warning；
- 符号链接规则文件跳过；`.verbot/rules` 为链接目录时整目录跳过；
- 工作区根不存在时只 warning，不抛异常（显式/用户规则仍加载）；
- 显式规则的路径判定：`Path` 对象，或“无换行且 ≤512 字符且该路径确实是文件”→ 读文件；否则按内联文本；内联文本也受字节上限截断；
- 规则只是文本，不解析/不执行其中命令。

### 2.2 `app.context.index`

```python
@dataclass
class IndexEntry:
    path: str; size: int; mtime: float; ext: str
    headings: list[str]; head: str
    binary: bool; sensitive: bool; truncated: bool

@dataclass
class WorkspaceIndex:
    root: str; entries: list[IndexEntry]
    truncated: bool; warnings: list[str]
    lookup(path) -> IndexEntry | None
    to_dict()/from_dict()        # JSON 可序列化/还原

def build_index(
    root: str | Path, *,
    max_files: int = 2000,
    max_file_bytes: int = 256 * 1024,
    ignore: Iterable[str] | None = None,
    head_chars: int = 800,
    max_headings: int = 20,
    max_scan_entries: int = 200_000,
) -> WorkspaceIndex

def read_path_entry(root, rel_path, *, max_file_bytes=..., head_chars=..., max_headings=...) -> IndexEntry | None

def search_index(index: WorkspaceIndex | None, query: str, limit: int = 10) -> list[SearchHit]
```

- `build_index` 条目按相对路径升序（确定性）；root 不存在/非目录抛 `ValueError`；
- `search_index` 纯关键词：大小写不敏感、按非字母数字分词；score = 路径 3/词 + basename 1/词 + 标题 2/词 + head 1/词，整串命中路径 +2；按 `(-score, path)` 取 `limit`；
- `read_path_entry` 拒绝绝对路径、`..` 逃逸、链接、目录、缺失文件；敏感文件只返回元数据（`sensitive=True`, `head=""`）。

### 2.3 `app.context.compose`

```python
@dataclass(frozen=True)
class MemorySnippet:
    text: str
    source: str = ""

@dataclass
class ContextBundle:
    text: str; citations: list[str]; truncated: bool; warnings: list[str]
    is_empty: bool; to_dict()

def compose_context(
    *, rules: RuleBundle | None = None,
    index: WorkspaceIndex | None = None,
    query: str = "",
    target_paths: Sequence[str | Path] = (),
    memory_snippets: Sequence[Any] = (),
    budget_chars: int = 12000,
    max_index_hits: int = 5,
) -> ContextBundle

def collect_context(
    *, workspace_root: str | Path,
    input_text: str = "",
    target_paths: Sequence[str | Path] = (),
    user_rules_path: str | Path | None = None,
    memory_snippets: Sequence[Any] = (),
    budget_chars: int = 12000,
    max_files: int = 2000,
    max_file_bytes: int = 256 * 1024,
    ignore: Iterable[str] | None = None,
) -> ContextBundle
```

`collect_context` 是给 G-A2 的一站式入口：`discover_rules → build_index → compose_context`；
任何一步异常只降级为 warning（空工作区/工作区不存在返回空 bundle），不阻断任务。

## 3. 规则优先级与冲突策略

| 来源 | 路径（设计） | 优先级 | 排序 |
|---|---|---|---|
| 显式 @rule | 调用方 `explicit_rules`（文本或文件路径） | 400 | 同层按 path |
| AGENTS.md | `<workspace>/AGENTS.md` + 目标路径**祖先链**上的 AGENTS.md | 300 + 相对 root 的目录深度 | 越深越高；同深度按 path |
| 项目规则 | `<workspace>/.verbot/rules/*.md` | 200 | 文件名（小写优先、原名兜底）升序 |
| 用户规则 | 调用方 `user_rules_path`（目录内 `*.md` 或单文件） | 100 | 文件名升序 |

- **冲突不合并、不自动裁决**：所有来源原文保留，按优先级拼接，由调用方/LLM 看到完整来源；
- 同层确定性排序，`discover_rules` 两次调用结果逐字节一致（单测断言 `to_dict()` 相等）；
- 不自动扫描 home；只有调用方传入 `user_rules_path` 才读取；
- 目标路径在工作区外 → warning 并忽略该目标的 AGENTS 发现。

## 4. 索引忽略 / 敏感策略

### 4.1 忽略

- 目录名（大小写不敏感）：`.git`、`node_modules`、`.venv`、`venv`、`dist`、`build`、`__pycache__`、`.pytest_cache`、`data`、`output`、`.run`、`.ssh`；
- 相对路径：`.verbot/snapshots`（保留 `.verbot/rules` 等非快照内容）；
- `ignore` 参数可追加目录名或相对路径；
- 符号链接/junction 的目录与文件：一律不跟随（`os.walk(followlinks=False)` + `Path.is_symlink/is_junction` 双保险，Windows junction 也能拦截并 warning）。

### 4.2 敏感文件（只留元数据，不读内容）

`.env*`、`*.pem`、`*.key`、`*.p12`、`*.jks`、`credentials*`、`secrets*`、`*.sqlite`、`*.db`；`.ssh/` 整目录跳过。

- 条目保留 `path/size/mtime/ext`，`sensitive=True`，`head=""`、`headings=[]`；
- `.ssh` 目录不产生条目；测试断言敏感标记串不出现在索引 JSON 中；
- 非敏感文件 `head` 仍做启发式擦除（`Bearer xxx`、`api_key=…`、`sk-…`、`AKIA…`、`gh?_…`、`xox?-…`、JWT 形状），只作用于预览，不改原文件。

## 5. compose 顺序与预算算法

### 5.1 顺序（与卡一致）

1. 显式规则 → 2. AGENTS.md（按深度高→低）→ 3. 项目规则 → 4. 用户规则；
5. 目标文件 head（`target_paths`，与索引同一安全策略，去重/绝对路径规整）；
6. 索引命中（`search_index(query)`，去重目标文件，跳过敏感/二进制/空 head）；
7. 调用方注入的 `memory_snippets`（本模块不读 memory 存储）。

每块渲染为：

```
## <段落名>
来源: <citation>
<body>
<空行>
```

### 5.2 预算（字符近似，不引入 tokenizer）

```
budget = max(0, budget_chars)
for block in blocks:                       # 已按上述优先级排列
    rendered = header + body + "\n\n"
    remaining = budget - used
    if remaining <= 0: 标记 truncated，记录 omitted；continue
    if len(rendered) <= remaining: 整块进入；used += len(rendered)
    else:
        body_budget = remaining - len(header) - len("…[truncated]") - 2
        if body_budget <= 0: 整块跳过并记 omitted
        else: 写入 header + body[:body_budget] + "…[truncated]"，used = budget
```

- 预算包括标题/来源行/正文/分隔空行；
- 高优先级先进入，预算不足时优先保留高优先级内容；
- 被完全跳过或部分截断的段落写入 `warnings`（含段落名与 citation，最多列 5 条）；
- 任一块 `source_truncated`（规则/文件达到自身上限）也会使 `ContextBundle.truncated=True`；
- `warnings` 合并 rules/index/compose 三方并按首次出现去重。

## 6. G-A2 hook 规格（本卡未改 orchestrator）

### 6.1 推荐入口（已实现，可直接调用）

```python
from app.context import collect_context

bundle = collect_context(
    workspace_root=workspace_path,
    input_text=input_text,
    target_paths=target_paths,          # 计划/附件里的目标文件，可空
    user_rules_path=user_rules_path,     # settings 注入；None = 无用户规则
    memory_snippets=memory_snippets,     # 由 G-A2 决定是否注入已有 memory 检索结果
    budget_chars=settings_context_budget,  # G-A2 新增 settings，默认 12000
    max_files=settings_context_max_files,  # 建议 2000
    max_file_bytes=settings_context_max_file_bytes,  # 建议 262144
)
```

失败降级已内置：规则/索引异常只进 `bundle.warnings`，`bundle.text` 为空或仅含可用部分。

### 6.2 插入点（建议）

- **主插入点**：`ai-python/app/core/orchestrator.py` 的 `_call_llm_for_reply`（当前 2799–2838 行，`system_parts` 组装段）。
  在 `AgentConfig.system_prompt`、工作区纪律、`plan_steps` 之后、`messages.append(SystemMessage(...))` 之前追加：

```python
# 由 G-A2 实施（本卡不改文件）
from app.context import collect_context

state_input = (state or {}).get("input_text", "") if state else ""
bundle = collect_context(
    workspace_root=workspace_path,
    input_text=state_input,
    target_paths=task_target_paths,   # 可从 plan_steps/附件解析；无则 ()
    budget_chars=settings.context_budget_chars,
)
if bundle.text:
    system_parts.append("\n\n【项目规则与工作区上下文】\n" + bundle.text)
```

- **不要覆盖** `agent_config.system_prompt`：上下文是附加段，不是替代；
- 如需覆盖规划阶段，可在 `_generate_plan_steps`（2658 行 `system_prompt = _build_plan_system_prompt(...)` 之后）追加同一 bundle，属可选；
- **每任务构建一次**（或按需刷新），不要把全量索引塞进每轮 ReAct；
- 缓存/TTL/开关（如 `context_enabled`）由 G-A2 决定并在 `config.py` 增加；本卡 API 全部接受参数注入；
- 若目标路径来自计划中的工具参数，G-A2 需先解析出路径再传入 `target_paths`（当前 `plan_steps` 只含 description/tool）。

## 7. 测试覆盖矩阵（卡 §5）

| 卡要求 | 用例 |
|---|---|
| rules：根/嵌套 AGENTS 优先级 | `test_agents_root_and_nearest_ancestor_priority`、`test_two_targets_dedupe_same_agents_and_order_by_path` |
| rules：项目/用户顺序 | `test_explicit_project_user_priority_and_project_ordering` |
| rules：超限截断 | `test_rule_file_truncated_at_byte_limit`、`test_inline_explicit_rule_truncated_at_byte_limit` |
| rules：缺失/非 UTF-8 | `test_missing_user_rules_path_warns`、`test_non_utf8_binary_and_empty_files_skipped`、`test_missing_workspace_root_warns_but_explicit_still_loaded` |
| rules：不读 `.env` | `test_sensitive_rule_files_are_never_read`（`.env`/`secrets.md`/`credentials.md`） |
| rules：确定性排序 | `test_discovery_is_deterministic` |
| index：忽略目录 | `test_ignore_and_sensitive_policy`（12 类忽略路径） |
| index：敏感文件不读内容 | 同上（10 类敏感文件 + `.ssh`，JSON 中无标记串） |
| index：符号链接不跟随 | `test_links_are_not_followed`（Windows 用 junction 实测目录链接） |
| index：大小/数量上限 | `test_file_count_and_per_file_limits` |
| index：Markdown headings/head | `test_markdown_and_code_headings_and_head` |
| index：JSON 序列化 | `test_json_serializable_and_roundtrip` |
| compose：预算截断 | `test_budget_truncation_keeps_high_priority_rule`、`test_tiny_budget_returns_empty_text` |
| compose：citations | `test_priority_order_citations_and_memory_last` |
| compose：规则优先 | 同上（显式→AGENTS→项目→用户位置断言） |
| compose：memory 仅调用方注入 | `test_memory_snippets_only_from_caller` |
| compose：空工作区不抛错 | `test_empty_workspace_does_not_raise`、`test_collect_context_degrades_on_missing_workspace` |

全部用例使用 `tmp_path` 真实文件；未联网、未读真实 `.env`/密钥。

## 8. 门禁原始输出与白名单证据

### 8.1 定向 pytest（原始输出）

```
$ cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest tests/test_ag_context_rules.py tests/test_ag_context_index.py tests/test_ag_context_compose.py -q -rs
.........s.............................                                  [100%]
============================== warnings summary ===============================
..\..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated and slated for removal in Python 3.16; use inspect.iscoroutinefunction() instead
    if asyncio.iscoroutinefunction(func):

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
=========================== short test summary info ===========================
SKIPPED [1] tests\test_ag_context_rules.py:217: symlink not available: [WinError 1314] 客户端没有所需的特权。: 'C:\\Users\\Lenovo\\AppData\\Local\\Temp\\pytest-of-Lenovo\\pytest-623\\test_agents_symlink_not_follow0\\outside\\AGENTS.md' -> 'C:\\Users\\Lenovo\\AppData\\Local\\Temp\\pytest-of-Lenovo\\pytest-623\\test_agents_symlink_not_follow0\\ws\\AGENTS.md'
38 passed, 1 skipped, 13 warnings in 0.40s
```

### 8.2 全量 pytest（原始输出末段）

```
$ cd ai-python && PYTHONIOENCODING=utf-8 py -3.14 -m pytest tests -q
........................................................................ [ 97%]
...........................                                              [100%]
============================== warnings summary ===============================
（langsmith/chromadb DeprecationWarning 共 15 条，均为既有环境告警）
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
1145 passed, 34 skipped, 15 warnings in 30.64s
```

> 一次通过，未遇环境性 139；未修改任何既有测试（含 `test_wake.py`）。

### 8.3 git 证据

```
$ git status --short
?? ai-python/app/context/
?? ai-python/tests/test_ag_context_compose.py
?? ai-python/tests/test_ag_context_index.py
?? ai-python/tests/test_ag_context_rules.py

$ git diff --stat
（空：无任何已跟踪文件被修改）

$ git ls-files --others --exclude-standard
ai-python/app/context/__init__.py
ai-python/app/context/compose.py
ai-python/app/context/index.py
ai-python/app/context/rules.py
ai-python/app/context/security.py
ai-python/tests/test_ag_context_compose.py
ai-python/tests/test_ag_context_index.py
ai-python/tests/test_ag_context_rules.py
```

本报告落盘后仅新增 `doc/电子规划/ag/report/AG-2-报告.md`，仍全部在白名单内；`git diff` 对已跟踪文件仍为空。

## 9. 未实测 / 已知限制（如实）

1. **真实大型仓库性能未测**：`build_index` 默认最多 2000 条、单文件最多读 256 KiB（最坏约 512 MiB 读取量），未在真实大型仓库做耗时/内存基准。G-A2 建议每任务只构建一次并加缓存；如需更省 IO，可后续把“读满 256 KiB”改为“只读 head 所需字节”。
2. **上下文注入对模型效果未测**：本卡不调 LLM，无法证明规则/索引用量对回答质量的提升；需 G-A3 真后端评测。
3. **文件级符号链接未实测（skip）**：本机 Windows 无 `SeCreateSymbolicLinkPrivilege`（WinError 1314），`AGENTS.md` 文件符号链接用例 skip；目录链接改用 Windows junction 实测通过（`test_links_are_not_followed`），且 `read_path_entry` 对 junction 逃逸返回 `None`。
4. **非 UTF-8 规则按设计跳过**：GBK 等编码的 AGENTS.md 不会转码读取（卡要求只读 UTF-8），会 warning 跳过。
5. **显式内联规则不做密钥擦除**：调用方主动注入的 `explicit_rules` 文本按原文进入 bundle（信任边界在调用方）；文件路径仍受敏感文件拦截。
6. **标题/索引为启发式**：Markdown `#` 与代码注释前缀，不是语法树；关键词检索不做同义词/向量召回。
7. **敏感策略基于文件名/目录名**：非敏感文件名内藏的密钥只在 head 预览做启发式擦除，不保证覆盖所有形态；全文永不进入索引（只 head）。
8. **orchestrator 接线未做**（按卡要求交 G-A2）：`collect_context` 已可直接调用，但插入点/开关/缓存/`target_paths` 解析需 G-A2 实施。
9. **`.verbot` 下除 `snapshots` 外的内部目录会被索引**：当前策略符合卡面；若未来 `.verbot` 增加密钥类目录，需扩展忽略清单。

## 10. 明确未做（防止越界）

- 未修改 `orchestrator.py` / `config.py` / `registry.py` / `contracts/**` / `database/**` / 前端 / PET / SE；
- 未新增依赖、未 pip install；未新增 LLM/embedding/网络调用；
- 未读取/回显 `.env`、`DASHSCOPE_API_KEY`、`JWT_SECRET`、Kwey/DayMind token；
- 未 commit/push/stash/checkout/reset/clean；未重启/kill 服务；未起真壳；
- 未引用 `_L3归档_md/**`；未改 `test_wake.py`。