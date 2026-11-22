# AG Wave A · 新智能体接管提示词（可直接投递）

> 使用方式：主控先执行 `cards/AG-0-BASELINE.md`，得到基线 commit/tag 和每个 Lane 的 worktree。然后把对应 Lane 的整段 prompt 投给一个智能体。
> 每个 prompt 已包含任务、白名单、禁止、验收、停手；卡片是详细任务书，prompt 是投递入口。**不要把多个 Lane 投给同一个共享工作树**。

## 投递前主控必须填写的变量

- `AG_BASELINE`：AG-0 的 commit/tag（例如 `ag-baseline-2026-11-22`）。
- `WORKTREE`：该 Lane 的独立 worktree 绝对路径。
- `BRANCH`：该 Lane 的分支名（`feat/ag1-verify` … `feat/ag6-eventlog`）。
- 若使用其他智能体平台：把“仓库/工作树/分支”替换成实际路径；其余纪律不变。

## 公共纪律（每个 Lane 都必须遵守）

- 开工先 `git status --short`；HEAD 必须等于 `AG_BASELINE`；工作树有非本 Lane 改动 → 停手上报。
- 只改本卡白名单；共享文件（`orchestrator.py` 除 AG-1 外、`config.py`、`registry.py`、`contracts/**`、`database/**`、`Dashboard.vue`、`ComposerBar.vue`、`session.ts`、PET/SE 链）零改动。
- 不 commit/push/stash/checkout/reset/clean；不重启/kill 8000/8082/5175/3307/6380；不起真壳；不读取/回显密钥/token；不引用 L3；不新增依赖/LLM；不修 `test_wake.py`。
- 需要共享文件/契约/依赖/服务 → 停手，交主控 G-A2。
- 测试：Python `py -3.14 -m pytest ...`（本机 venv 可能无 pytest）；前端 `D:/Nodejs/npm.cmd`。原始输出写报告。
- 交付：`doc/电子规划/ag/report/AG-x-报告.md`；含原始输出、文件清单、`git status --short`、未实测项。**不 commit**。

---

## AG-1 · 写后校验接线与完成门禁

```
你是 AG-1（VERIFY）执行智能体。仓库：<WORKTREE>；分支：<BRANCH>；基线：<AG_BASELINE>。
先读：doc/电子规划/ag/AG-派发说明.md §0/§3/§5/§10；cards/AG-1-VERIFY.md；doc/电子规划/se/design/SE-写后校验与产品评测.md §3；ai-python/app/core/verify.py；orchestrator.py 的 _call_llm_for_reply / execute_node / persist_node / notify_node。

任务：把写后校验接入任务完成，禁止假完成。
- 白名单：ai-python/app/core/verify.py、verify_policies.py(新)、verify_probes.py(新)、orchestrator.py（仅 verify hook/state/收口守卫）、tests/test_verify*.py、report/AG-1-报告.md。
- 禁止改 contracts/DB/WS/任务状态/registry/config/前端；不改工具 schema。
- 必须实现：策略表（file_write/Kwey 写/DayMind 写；exec 见卡 §6 停手）、只读探针、ReAct 工具结果后校验、收口 decide_completion、失败走既有 error + 无 task_done/无 success。
- 关键停手：exec 无通用探针的完成口径未裁决、写工具缺探针、需要新状态/契约 → 停，贴策略表与影响面。
- 验收：原 verify 10 例全绿；负例（工具谎报成功+探针失败/缺失）被拦；探针成功正常 done；无写工具不误伤；零契约/共享文件 diff。
- 只在自己的 worktree 工作；不 commit。报告贴原始 pytest 输出与白名单 diff。
```

---

## AG-2 · Rules/AGENTS.md + 工作区索引 + 上下文组装

```
你是 AG-2（CONTEXT）执行智能体。仓库：<WORKTREE>；分支：<BRANCH>；基线：<AG_BASELINE>。
先读：doc/电子规划/ag/AG-派发说明.md §0/§3/§5/§10；cards/AG-2-CONTEXT.md；现有 ComposerBar/AgentConfig/memory 的只读符号。

任务：新建 app/context/**，实现规则发现、工作区轻量索引、预算化上下文组装。
- 白名单：ai-python/app/context/**、tests/test_ag_context*.py、report/AG-2-报告.md。
- 禁止改 orchestrator/config/registry/contracts/DB/前端；不读 .env/密钥/工作区外文件；不新增依赖；不调 LLM/embedding/网络。
- 必须：AGENTS.md 根/嵌套优先级、项目/用户规则、忽略目录+敏感文件、标题/head 索引、char 预算+citations、空工作区不抛错。
- 交 G-A2 的 hook 规格：在 LLM 调用前如何构建/注入/缓存、失败降级。
- 验收：规则优先级/索引安全/compose 截断/citations 单测；零共享文件 diff。
- 只在自己的 worktree 工作；不 commit。报告贴原始 pytest 输出与白名单 diff。
```

---

## AG-3 · 权限模式 + allow/ask/deny + 受保护路径

```
你是 AG-3（PERMISSION）执行智能体。仓库：<WORKTREE>；分支：<BRANCH>；基线：<AG_BASELINE>。
先读：doc/电子规划/ag/AG-派发说明.md §0/§3/§5/§10；cards/AG-3-PERMISSION.md；sandbox_guard.py/tool_permission_request 只读。

任务：新建 app/safety/permission_policy.py，做纯策略决策（模式/规则/受保护路径/危险形态/fail-closed）。
- 白名单：ai-python/app/safety/permission_policy.py、tests/test_ag_permission_policy.py、report/AG-3-报告.md。
- 禁止改 sandbox_guard/orchestrator/config/contracts/DB/UI；不允许放宽现有 guard；不读密钥；不新增依赖。
- 必须：4 模式（read_only/workspace_write/auto/danger_full_access）、allow/ask/deny、评估顺序 deny>protected>ask>allow>mode>deny、UNC/ADS/symlink/.. 拒绝、非法规则报错。
- 交 G-A2 适配规格：policy → 现有面板/guard 的调用顺序；策略只能收紧。
- 验收：模式×工具×路径矩阵、fail-closed、策略不放宽高风险、零共享文件 diff。
- 只在自己的 worktree 工作；不 commit。报告贴原始 pytest 输出与白名单 diff。
```

---

## AG-4 · 工作区文件快照 / Diff / Revert

```
你是 AG-4（WORKSPACE）执行智能体。仓库：<WORKTREE>；分支：<BRANCH>；基线：<AG_BASELINE>。
先读：doc/电子规划/ag/AG-派发说明.md §0/§3/§5/§10；cards/AG-4-WORKSPACE.md；file_tools.py/Outputs diff 只读。

任务：新建 app/workspace/**，实现文件级 checkpoint/快照、unified diff、安全 revert。
- 白名单：ai-python/app/workspace/**、tests/test_ag_workspace*.py、report/AG-4-报告.md。
- 禁止改 orchestrator/file_tools/config/contracts/DB/UI；不动真实用户工作区；不新增依赖；不用 Git 命令做快照。
- 必须：before/after hash、内容寻址 blob、manifest 原子写、文本/二进制 diff、冲突默认拒绝+force、工作区外/symlink/敏感/大小上限拒绝。
- 交 G-A2 hook/API 规格：写工具前后如何 capture、checkpoint 列表/diff/revert 接口（不定义契约）。
- 验收：新增/修改/删除恢复、冲突、安全边界、diff、原子性；零共享文件 diff。
- 只在自己的 worktree 工作；不 commit。报告贴原始 pytest 输出与白名单 diff。
```

---

## AG-5 · 最小 MCP Client（stdio + Streamable HTTP）

```
你是 AG-5（MCP）执行智能体。仓库：<WORKTREE>；分支：<BRANCH>；基线：<AG_BASELINE>。
先读：doc/电子规划/ag/AG-派发说明.md §0/§3/§5/§10；cards/AG-5-MCP.md；现有 ToolSpec/httpx 用法只读。

任务：新建 app/mcp/**，实现最小 MCP Client：stdio + Streamable HTTP，只做 tools/list + tools/call。
- 白名单：ai-python/app/mcp/**、tests/ag_fake_mcp_server.py、tests/test_ag_mcp*.py、report/AG-5-报告.md。
- 禁止新增第三方依赖（尤其 mcp SDK）、改 registry/orchestrator/config/contracts/UI；不连真实外部服务器/互联网；不自动批准工具。
- 必须：JSON-RPC 2.0、initialize/initialized、tools/list 分页、tools/call、取消/超时/关闭、stdio 无孤儿、HTTP JSON/SSE/session、命名空间 mcp__server__tool。
- 停手：必须 mcp SDK/OAuth/真实服务器才能实现 → 停，提交依赖裁决，不 pip install。
- 验收：假 stdio server + httpx MockTransport 全链路；错误/超时/关闭；零新依赖/零共享文件 diff。
- 只在自己的 worktree 工作；不 commit。报告贴原始 pytest 输出与白名单 diff。
```

---

## AG-6 · 事件日志 / 投影 / 评测证据（纯设计）

```
你是 AG-6（EVENTLOG）执行智能体。仓库：<WORKTREE>；分支：<BRANCH>；基线：<AG_BASELINE>。
先读：doc/电子规划/ag/AG-派发说明.md §0/§3/§5/§10；cards/AG-6-EVENTLOG.md；SE-5/6/7 报告、SE-写后校验与产品评测、G3 清单。

任务：只产设计 doc/电子规划/ag/design/AG-6-事件日志与投影.md；零代码/CSS/契约改动。
- 白名单：design/AG-6-事件日志与投影.md、report/AG-6-报告.md。
- 必含：现状/问题、事件分类 schema、顺序/幂等、存储选型（唯一结论+放弃理由）、投影、恢复、评测证据 P1-P8、OTel 映射、迁移/回滚、风险/待裁决。
- 禁止：写代码/CSS、改 contracts/DB/WS/前端、造第二状态机/第二真源、引用 L3、把示意当实测。
- 验收：六章完整、与 SE-5/6/7 双仓/任务卡/clarify/steer 对齐、迁移不破坏现有 WS/Java、零代码 diff。
- 只在自己的 worktree 工作；不 commit。报告贴章节完整性/零代码证据/待裁决项。
```

---

## G-A2 · 集成提示词（主控专用，不投给子智能体）

```
你是 G-A2 集成执行者（主控）。仓库：主检出；基线：<AG_BASELINE>；输入：AG-1..AG-6 报告与 diff。
先读：doc/电子规划/ag/AG-派发说明.md §4/§5；各卡报告；se/SE-派发说明 §3 全局约束。
任务：只由主控修改共享文件，把 Wave A 模块接入：
- AG-1：orchestrator 的 verify hook/收口守卫（已在 AG-1 分支验证；复核后集成）。
- AG-2/3/4/5：按报告 hook 规格接 orchestrator/config/registry/UI（只加 import + 调用，不重写模块）。
- 必要时改 contracts/database：必须先走 SE-0/AG-ARCH，不自行加字段/事件/表。
- 跑 pytest/vitest/type-check；G-A3 真后端/真壳 E2E；G3 P1-P8。
- 只 commit 经过用户显式授权；不 push；不重启服务/不起真壳（真壳由主控 G-A3 另跑）。
交付：集成 diff、测试原始输出、G-A3 证据、回归/未实测清单。
```

---

## 投递检查清单（主控）

- [ ] AG-0 基线已 commit/tag，工作树干净。
- [ ] 每个 Lane 一个 worktree/分支，HEAD = AG_BASELINE。
- [ ] 只把对应 Lane 的 prompt 投给对应智能体，不交叉。
- [ ] 告知子智能体：共享文件零改动、不 commit、不重启服务、不读密钥、不新增依赖。
- [ ] 收报告后先做 G-A1 接口评审，再进 G-A2；不要在报告未审时直接合并。
- [ ] Wave A 通过 G-A3 后，再起草 Wave B 卡（子 Agent/Jobs/Worktree/Office/远程/评测）。