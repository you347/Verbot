# AG-2 · Rules/AGENTS.md + 工作区索引 + 上下文组装（Wave A · 实现）

- 依据：对标报告 §4.2.2（Qoder Repo Wiki/Memory/Rules、Codex AGENTS.md、DeepSeek compaction）；`doc/电子规划/se/G3-产品验收清单.md` P5（可追溯/上下文）。
- 定位：给 Verbot 补“上下文工程”第一层：**项目规则文件 + 工作区可读索引 + 有限预算的上下文组装**；不做代码库向量化、不调 LLM、不接 orchestrator。
- 前置：AG-0 基线；工作树干净。

## 0. 现状与缺口

- 现状：`AgentConfig.system_prompt` / `role_description` 是唯一规则入口；没有 AGENTS.md/项目 Rules；没有工作区索引；上下文主要是短期记忆 + 工具结果折叠。
- 外部最佳：
  - Codex：读取最近的 AGENTS.md（离被编辑文件最近者优先）。
  - Qoder：`.qoder/rules/`（项目）+ `~/.qoder-cn/rules/`（用户），规则优先于 AGENTS.md；@file/@folder/@rule。
  - Trae：全局/项目 Rules，Always/globs/智能/手动，@Rule 最高，导入 AGENTS.md/CLAUDE.md。
  - DeepSeek：skills/system prompt + 会话日志/压缩。
- 本卡只做 **项目/用户规则文件 + 工作区索引 + 组装**；不做 UI、不做向量、不做 compaction（Wave B/AG-6）。

## 1. 目标 / 非目标

### 目标

1. 读取规则：工作区 `AGENTS.md`（根 + 目标路径最近祖先）、项目 `.verbot/rules/*.md`（或等价固定目录）、用户规则（调用方传入路径）；定义优先级与冲突策略。
2. 建立轻量工作区索引：文件路径/大小/mtime/标题/前若干行；跳过忽略目录与敏感文件；不读取 `.env`/token。
3. 上下文组装：按 char/token 近似预算，优先规则 → 目标文件/最近索引命中 → 可选记忆片段（调用方注入）；输出结构化 bundle 与 citations。
4. 纯函数/可单测；无 LLM、无第三方依赖、无网络；不修改现有 orchestrator/registry/config。

### 非目标

- 不做 Repo Wiki/代码符号图谱/向量检索（Wave B/后续卡）。
- 不做会话摘要/compaction（AG-6 设计，Wave B 实现）。
- 不接 UI、不改 AgentConfig 字段、不改 backend 契约。
- 不读取工作区外的用户目录，除非调用方显式传入用户规则路径。

## 2. 可写白名单

| 文件 | 权限 |
|---|---|
| `ai-python/app/context/__init__.py` | 新建 |
| `ai-python/app/context/rules.py` | 新建：规则发现/解析/优先级 |
| `ai-python/app/context/index.py` | 新建：工作区索引 |
| `ai-python/app/context/compose.py` | 新建：上下文组装/预算 |
| `ai-python/tests/test_ag_context_rules.py` | 新建 |
| `ai-python/tests/test_ag_context_index.py` | 新建 |
| `ai-python/tests/test_ag_context_compose.py` | 新建 |
| `doc/电子规划/ag/report/AG-2-报告.md` | 新建 |

## 3. 禁止

- 改 `orchestrator.py`、`config.py`、`registry.py`、`contracts/**`、`database/**`、前端、PET/SE。
- 读取 `.env`、`DASHSCOPE_API_KEY`、`JWT_SECRET`、Kwey/DayMind token、SSH/credential 文件；索引必须默认跳过敏感文件/目录。
- 新增依赖（embedding/vector DB/parser 库）；新增 LLM/网络调用。
- 把工作区全文塞进上下文；必须预算截断并给 citations。
- 用 mock 数据冒充真实工作区测试；用临时目录构造真实文件。

## 4. 动作

### 4.1 规则发现（`rules.py`）

定义 `RuleSource` / `RuleBundle`：

| 来源 | 路径（设计） | 优先级 |
|---|---|---|
| 用户规则 | 调用方传入的 `user_rules_path`（例如 `~/.verbot/rules`），不由模块自动扫描 home | 最低（可被项目覆盖） |
| 项目规则 | `<workspace>/.verbot/rules/*.md` | 中 |
| AGENTS.md | `<workspace>/AGENTS.md` + 目标路径最近祖先的 AGENTS.md | 高（离目标最近者最高） |
| 显式 @rule | 调用方传入的显式 rule 文本/路径 | 最高 |

规则：
- 只读 UTF-8 文本；大小上限（建议 64KB/文件，可注入）；超限截断并标记。
- 冲突不自动“合并成一句话”；保留来源/优先级，组装时按优先级拼接；同层按文件排序（确定性）。
- 不解析/执行规则中的命令；规则只是文本。
- 返回 `RuleBundle(sources, text_by_priority, warnings)`；warnings 记录缺失/截断/二进制跳过。

### 4.2 工作区索引（`index.py`）

- `build_index(root, *, max_files=2000, max_file_bytes=256KB, ignore=None)`：
  - 使用 `Path.rglob`/`os.walk`（不跟随符号链接）；拒绝 root 外路径。
  - 忽略：`.git`、`node_modules`、`.venv`、`venv`、`dist`、`build`、`__pycache__`、`.pytest_cache`、`data`、`output`、`.run`、`.verbot/snapshots`。
  - 跳过敏感：`.env*`、`*.pem`、`*.key`、`*.p12`、`*.jks`、`credentials*`、`secrets*`、`*.sqlite`、`*.db`（索引元数据可保留路径，但不读内容）。
  - 文件条目：`path`（相对）、`size`、`mtime`、`ext`、`headings`（Markdown `#` / 简单代码注释符号）、`head`（前 N 字符，去密钥风险后）；二进制只留元数据。
  - 总量/单文件上限；超限标记 `truncated`。
- `search_index(index, query, limit)`：纯关键词/路径匹配（大小写不敏感、分词按空白/标点），返回带 score/citation 的条目；不做 embedding。
- 索引本身可序列化为 JSON（调用方决定缓存）；本卡不写磁盘缓存。

### 4.3 上下文组装（`compose.py`）

- `compose_context(*, rules: RuleBundle, index, query, target_paths=(), memory_snippets=(), budget_chars=12000)`：
  - 顺序：显式规则 → 最近 AGENTS.md → 项目规则 → 用户规则 → 目标文件 head → 索引命中 → 调用方注入的 memory snippets。
  - 预算按字符近似（不引入 tokenizer）；超预算截断并标记 `truncated`；每条带 citation（来源路径/行号或规则来源）。
  - 输出 `ContextBundle(text, citations, truncated, warnings)`；调用方把它作为 system/developer context 注入 LLM。
  - **不直接写 memory、不调 LLM、不读外部服务**。
- 安全：不在 text 中输出被跳过的敏感文件内容；citations 可含路径但不得含 token。

### 4.4 Hook 规格（交 G-A2，不在本卡改代码）

- 在 `_call_llm_for_reply`/任务执行前：用 `workspace_path` + `input_text` + 目标路径（如 plan steps 的文件）构建 `ContextBundle`；
- 注入位置：system prompt 之后的 developer/context 段；不要覆盖 Agent 原始 system_prompt；
- 预算建议从 settings 注入（G-A2 加），本卡 API 接受参数；
- 每任务构建一次/按需刷新；缓存策略由 G-A2 决定；不要把工作区全量索引塞进每轮。
- 失败降级：索引/规则失败只 WARN，不阻断任务；返回空 bundle + warning。

## 5. 测试

- rules：根/嵌套 AGENTS.md 优先级；项目/用户规则顺序；超限截断；缺失/非 UTF-8；不读 `.env`；确定性排序。
- index：忽略目录；敏感文件不读内容；符号链接不跟随；大小/数量上限；Markdown headings/head；JSON 序列化。
- compose：预算截断；citations；规则优先；memory snippets 只由调用方注入；空工作区不抛错。
- 全部用 `tmp_path` 真实文件；不联网、不读真实密钥。

## 6. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | AGENTS.md 根/嵌套优先级正确 | 单测输出 |
| V-2 | 项目/用户/显式规则顺序与冲突策略符合 §4.1 | 单测输出 |
| V-3 | 索引跳过忽略/敏感文件、不跟随符号链接、预算上限 | 单测输出 |
| V-4 | compose 按预算截断、带 citations、空工作区不抛错 | 单测输出 |
| V-5 | 零 orchestrator/config/contracts/registry 改动；diff 仅在白名单 | `git diff --stat` + `git status --short` |
| V-6 | 未实测/风险：真实大型仓库索引性能、上下文注入效果未测 | 报告披露 |

## 7. 交付物

- 新 `app/context/**` + 测试。
- `report/AG-2-报告.md`：模块 API、规则优先级表、索引忽略/敏感策略、compose 预算算法、hook 规格、原始 pytest 输出、白名单 diff、未实测项。

## 8. 停手/上报

- 需要改 orchestrator/config/registry/contracts/UI → 停，交 G-A2。
- 需要新增依赖（tree-sitter/embedding/vector DB）→ 停，先裁决。
- 发现必须读取 `.env`/密钥/工作区外文件才能实现 → 停。
- 索引/规则在真实大仓库不可控（无上限/超时）→ 停，补上限/超时再交。
- 验收不可测/章节缺失 → 补齐。