# AG（Agent 能力底座）派发说明 · Wave A

> 定位：跨卡编排文档，**非 L1 契约、非 L2 真源**。契约真源仍是 `contracts/**` + ADR + `database/schema.sql`。
> 依据：`doc/电子规划/agent-systems-deep-dive-2026-11-22.md`（五产品对标）、`doc/电子规划/se/G3-产品验收清单.md`、`doc/电子规划/se/design/SE-写后校验与产品评测.md`、SE-5/6/7 已落地实现。
> 目标：把 Verbot 从「有任务闭环的个人助手」推进到「**可信、可扩展、可验证的任务完成平台**」，对标 WorkBuddy / Trae / Qoder / Codex / DeepSeek Harness 的共性内核，而不是克隆某个产品外观。

---

## 0. 当前基线（2026-11-22 现采）

> **主控同步（2026-11-22 晚）**：AG-1 两批已合入 `f3dfe17`（file_write/Kwey/DayMind 探针 + exec 默认阻断 + 真后端正例）；AG-4 模块/报告在主工作树未跟踪（勿动，待 G-A2）；AG-3/5/6 在各自 worktree（基线 `4879f5a`，未提交）；AG-2 已交付并接入。AG-0 基线 tag 以 `f3dfe17` + 本次同步文档为准。exec 口径已批准为「无探针=unverified，不自动完成」；AG-3/4/5 feature flag 默认 false（用户同意）；AG-6 存储选型（Java `task_events` canonical）已批准。
>
> 旧基线记录（保留历史，不再作为开工依据）：HEAD `6622065`。
- **已合入 master**：
  - SE-5 会话时间线/任务卡/抽屉/轮次导航（`sessionCards.ts` / `TaskCard.vue` / `TaskDrawer.vue` / `useTurnNav.ts`）。
  - SE-6B/6F clarify（`app/core/clarify.py` + `clarify_evaluator.py` + `ClarifyCard.vue` + `clarify.ts`）。
  - SE-7B/7F steer/outbox（`app/core/steer.py` + `messageQueue.ts` + `QueueBar.vue` + `api/steer.ts`）。
  - 任务图 8 节点（含 clarify）、ReAct 工具循环、plan_review、四象限记忆、20 个工具、多 Agent supervisor、工具权限、Docker 沙箱、Effect 队列租约、run 心跳、语音/桌宠。
- **工作树未跟踪（必须在 AG-0 冻结）**：
  - `ai-python/app/core/verify.py` / `product_eval.py` + 对应测试（SE-VERIFY-EVAL 纯核心）。
  - `doc/电子规划/se/G3-产品验收清单.md` / `design/SE-写后校验与产品评测.md` / `report/SE-VERIFY-EVAL-报告.md`。
  - SE-3 两态设计、SE-4 Minimap 设计等 Wave1 文档。
- **仅设计/未实现**：SE-3 两态、SE-4 Minimap；目标态 deep-think/web/model/quota；文件快照/回滚；MCP；Rules/AGENTS.md；事件日志/评测集。
- **工作树可能还有其他泳道的临时产物**（PET/SE/其他）；AG-0 必须先清点，禁止把别人的未完成改动当成基线。

> **结论**：Wave A 不应直接在当前脏工作树上并行开工。先执行 `AG-0-BASELINE.md`（主控），冻结一个可复现的基线 commit/tag，再为每个 Lane 创建独立 worktree。

---

## 1. 为什么是这 6 张卡

对标报告的 P0 不是“再加一个聊天功能”，而是补四层底座：

| 底座 | 外部对标 | AG Wave A 卡 |
|---|---|---|
| **可信完成** | Qoder 执行后验证、Codex computer/browser 验证、DeepSeek 审批/证据 | `AG-1-VERIFY` |
| **上下文工程** | Qoder Repo Wiki/Memory/Rules、Codex AGENTS.md、DeepSeek compaction | `AG-2-CONTEXT` |
| **权限策略** | Qoder 五模式/allow-ask-deny、Codex sandbox/approvals、DeepSeek presets | `AG-3-PERMISSION` |
| **执行环境** | Qoder Checkpoint/Revert、Trae DiffView、Codex sandbox | `AG-4-WORKSPACE` |
| **扩展生态** | 五家全部有 MCP/Skills/Plugins | `AG-5-MCP` |
| **会话证据/评测** | DeepSeek append-only log/OTel、G3 P1-P8 | `AG-6-EVENTLOG`（纯设计） |

Wave A 只做**内核模块 + 单测 + hook 规格**，不直接做 UI/契约/大集成；集成由主控在 G-A2 统一完成。这样 6 条泳道可以并行且互不改共享文件。

---

## 2. Wave A 范围（In / Out）

### In

- 新增纯核心/服务模块：写后校验接线、上下文/Rules、权限策略、文件快照/Diff/Revert、MCP Client、事件日志/评测设计。
- 每个实现卡：模块 API + 单测 + hook 规格 + 报告。
- 尽量零新依赖、零 LLM、零 mock 外部服务；需要真实 IO 的用临时目录/本地假服务。

### Out（Wave B/C 或主控 G-A2）

- 不接 `Dashboard.vue` / `ComposerBar.vue` / `session.ts` / `config.py` / `contracts/**` / `database/**` / `registry.py`（由主控 G-A2 集成）。
- 不做子 Agent/Agent Teams、Jobs/定时、Worktree、浏览器/电脑操作、Office 交付、远程/CLI/API（Wave B）。
- 不做 SkillHub、云 Worker、OTel 全量、多模型路由（Wave C）。
- 不改 PET 链、不改 SE-3/4 设计结论、不改既有 12 WS 事件语义。

---

## 3. 文件所有权矩阵（Wave A）

| Lane | 独占可写（新建/修改） | 共享文件 | 绝对禁止 |
|---|---|---|---|
| **AG-0**（主控） | 基线 commit/tag、worktree 创建、`doc/电子规划/ag/**` 索引 | 无 | 把未完成的其他泳道改动混入基线 |
| **AG-1 VERIFY** | `ai-python/app/core/verify.py`（收编）、`verify_policies.py`（新）、`verify_probes.py`（新）、`orchestrator.py`（**仅** verify hook）、`tests/test_verify*.py`、`report/AG-1-报告.md` | `orchestrator.py` 本波唯一 owner | 改 WS/DB 契约、加任务状态、改工具 schema |
| **AG-2 CONTEXT** | `ai-python/app/context/**`（新包）、`tests/test_ag_context*.py`、`report/AG-2-报告.md` | 无 | 改 orchestrator/config/contracts/registry；读 `.env`/密钥 |
| **AG-3 PERMISSION** | `ai-python/app/safety/permission_policy.py`（新）、`tests/test_ag_permission*.py`、`report/AG-3-报告.md` | 无 | 改 `sandbox_guard.py`/orchestrator/contracts；放开现有 guard |
| **AG-4 WORKSPACE** | `ai-python/app/workspace/**`（新包）、`tests/test_ag_workspace*.py`、`report/AG-4-报告.md` | 无 | 改 file_tools/orchestrator/DB；动用户真实工作区 |
| **AG-5 MCP** | `ai-python/app/mcp/**`（新包）、`tests/test_ag_mcp*.py`、`report/AG-5-报告.md` | 无 | 改 registry/orchestrator/config；新增第三方依赖；起真实 MCP 服务器 |
| **AG-6 EVENTLOG** | `doc/电子规划/ag/design/AG-6-事件日志与投影.md`（新）、`report/AG-6-报告.md` | 无 | 写任何代码/CSS；改 contracts/DB |
| **G-A2 主控** | `orchestrator.py`（其余 hook）、`config.py`、`registry.py`、`contracts/**`、`Dashboard.vue`、`ComposerBar.vue`、`session.ts` 等 | 全部共享文件 | 在 Wave A 子智能体阶段改这些文件 |

**铁律**：

- `orchestrator.py` 在本波只由 AG-1 改；其他 Lane 需要 hook 时只交**函数名/插入点/签名**，不改文件。
- 所有新模块的配置项（MCP server 列表、context 预算、permission 模式、snapshot 根）由调用方注入或 G-A2 统一加 settings；Lane 不改 `config.py`。
- 任何 Lane 需要 `registry.py`/`contracts`/`database` 变更 → 停手，交 G-A2/AG-ARCH。

---

## 4. 门禁与依赖

```
AG-0 基线冻结（主控）
   │
   ├─ AG-1 VERIFY ─────────────┐
   ├─ AG-2 CONTEXT ────────────┤
   ├─ AG-3 PERMISSION ─────────┤
   ├─ AG-4 WORKSPACE ──────────┤
   ├─ AG-5 MCP ────────────────┤
   └─ AG-6 EVENTLOG（设计）─────┘
                                ▼
                     G-A1 接口评审（主控 + AG-ARCH）
                                ▼
                     G-A2 集成（主控改共享文件）
                                ▼
                     G-A3 真后端/真壳 E2E + G3 P1-P8
                                ▼
                     Wave B（子 Agent/Jobs/Worktree/Office/远程）
```

### G-A0 · 基线冻结（主控）

- 按 `AG-0-BASELINE.md` 执行：清点工作树、决定 verify/eval/SE 文档的归属、跑基线测试、commit/tag、创建 worktree。
- 出口：基线 commit/tag 记录在 `AG-0` 报告；所有 Lane worktree 从该 commit 创建；工作树干净。

### G-A1 · 接口评审

- 每个实现卡交 `report/AG-x-报告.md`，含模块 API、错误语义、hook 规格、测试输出、未实测项。
- 主控/AG-ARCH 确认：新模块接口、权限语义、MCP 安全边界、snapshot 存储边界、verify 完成口径。
- 出口：接口冻结，允许 G-A2 接线。

### G-A2 · 集成（主控）

- 只由主控修改共享文件：`orchestrator.py`（verify/context/permission/snapshot/MCP hooks）、`config.py`、`registry.py`、`contracts`（如需）、前端。
- 跑 `pytest` / `vitest` / `vue-tsc` / 源码门禁；修集成冲突。
- 出口：全绿 + 新模块可通过真实入口调用。

### G-A3 · 真后端/真壳 E2E + 产品验收

- 真后端：写后校验真实探针、权限模式、snapshot/revert、MCP 工具、事件日志/评测。
- 真壳：任务时间线/审批/Diff/语音/桌宠不回归；G3 P1-P8 按 `G3-产品验收清单` 取证。
- 出口：假完成=0、失败可交付、P1-P8 达标或记录基线；才放行 Wave B。

---

## 5. 全局硬约束（所有 Lane 逐字遵守）

1. **基线**：开工先 `git status --short`；HEAD 必须等于 AG-0 基线；工作树有非本 Lane 改动 → 停手。不得在 master 直接跑多个 Lane。
2. **git**：禁止 commit/push/stash/checkout/reset/clean；只在自己的 worktree/分支工作；主控统一提交。
3. **服务**：禁止重启/kill 8000/8082/5175/3307/6380/真壳；不跑 `npm run tauri dev`；不伪造真壳截图。
4. **密钥**：不读取/回显 `.env`、`DASHSCOPE_API_KEY`、`JWT_SECRET`、`API_KEY_SECRET`、Kwey/DayMind token；报告/日志/commit 不写 token。
5. **禁止 mock 冒充**：单测可用 fake/临时目录；不得用 mock 数据冒充真后端/真壳；外部产品能力不得写进 Verbot 的实现证据。
6. **依赖**：不新增第三方依赖（MCP 卡先用标准库 + 已有 httpx 实现最小协议；若必须 `mcp` SDK → 停手上报）；不新增 LLM 调用。
7. **契约**：不改既有 12 WS 事件字段语义；不改任务状态枚举；不改 `contracts/**`/`database/**`；需要则停手交 AG-ARCH。
8. **PET/SE**：不碰 PET 链；不回退 SE-5/6/7；不引用 `_L3归档_md/**`；不修 `test_wake.py` flake。
9. **测试**：不 import `.vue`（除非未来卡明确允许）；纯函数用 vitest/pytest；组件用源码门禁；每个实现卡必须给原始输出。
10. **报告**：每条验收贴原始输出；未实测项、已知限制、部分失败必须列明；不许只写“通过”。

---

## 6. Wave A 卡索引

| 卡 | 类型 | 目标 | 关键交付 |
|---|---|---|---|
| `cards/AG-0-BASELINE.md` | 主控 | 冻结可复现基线 + worktree | baseline commit/tag、测试基线、worktree 清单 |
| `cards/AG-1-VERIFY.md` | 实现 | 写后校验接线 + 完成门禁 | `verify_policies.py` / probes / orchestrator hook / 负例测试 |
| `cards/AG-2-CONTEXT.md` | 实现 | Rules/AGENTS.md + 工作区索引 + 上下文组装 | 新 `app/context/**` + 纯函数测试 + hook 规格 |
| `cards/AG-3-PERMISSION.md` | 实现 | 权限模式 + allow/ask/deny + 受保护路径 | 新 `permission_policy.py` + 决策矩阵测试 + hook 规格 |
| `cards/AG-4-WORKSPACE.md` | 实现 | 文件快照/Diff/Revert 核心 | 新 `app/workspace/**` + 临时目录测试 + hook/API 规格 |
| `cards/AG-5-MCP.md` | 实现 | 最小 MCP Client（stdio + Streamable HTTP） | 新 `app/mcp/**` + 假服务器测试 + hook 规格 |
| `cards/AG-6-EVENTLOG.md` | 纯设计 | 事件日志/投影 + 评测证据 | 设计文档 + 与 SE-5/6/7/G3 的映射；零代码 |

> Wave B 预览（不进本波）：`AG-B1-SUBAGENTS`（子 Agent/团队）、`AG-B2-JOBS`（Jobs/定时）、`AG-B3-WORKTREE-BROWSER`（Worktree/浏览器/电脑）、`AG-B4-OFFICE`（docx/xlsx/pptx 交付）、`AG-B5-SURFACES`（CLI/API/远程）、`AG-B6-EVAL`（评测集/看板）、`AG-B7-UI`（审批中心/Diff/Artifact）。Wave C：SkillHub/SDK/云 Worker/OTel/多模型路由/语音桌宠深化。

---

## 7. Wave B/C（Wave B 已起草，见 `AG-WaveB-派发说明.md`）

### Wave B（在 A 的可信闭环之后）

1. **B1 子 Agent/Agent Teams**：独立上下文、工具集、结果协议、容量/取消；UI 可视化；依赖 AG-2/3/5。
2. **B2 Jobs/Scheduler**：用户定时/周期任务；后台可见/取消/恢复；依赖 AG-6 事件日志。
3. **B3 Worktree/Browser/Computer**：环境隔离 + 浏览器/电脑操作；依赖 AG-3/4。
4. **B4 Office 交付**：docx/xlsx/pptx 模板/生成/预览；对标 WorkBuddy；依赖 AG-4。
5. **B5 CLI/API/远程入口**：任务提交、Session、Artifact、IM/邮件/日历派活。
6. **B6 评测集/看板**：G3 P1-P8 数据采集、模型/提示词/工具回归。
7. **B7 UI**：审批中心、Diff/Revert、Artifact、子 Agent 可视化。
8. **B8 事件日志实现**：由 AG-6 设计冻结后实现。

### Wave C（生态/护城河）

- SkillHub/插件市场、SDK、云 Worker、OTel、全量评测、多模型路由、语音/桌宠深化、DayMind/Kwey 一等公民连接器。

---

## 8. 派发方式与提示词

1. 主控先执行 `AG-0-BASELINE.md`，得到基线 commit/tag 和每个 Lane 的 worktree 路径。
2. 把 `AG-WaveA-新智能体接管提示词.md` 中对应 Lane 的整段 prompt 投给一个智能体；每个 prompt 已包含该 Lane 的卡面、白名单、验收和停手。
3. 每个 Lane 只在自己的 worktree/分支工作；完成后交 `report/AG-x-报告.md`，**不 commit**。
4. 主控按 G-A1 评审接口，再进 G-A2 集成；G-A2 只由主控改共享文件。
5. Wave A 全部通过 G-A3 后，才起草 Wave B 卡。

**推荐并行顺序**：

- 第一批（互不依赖）：AG-1、AG-2、AG-3、AG-4、AG-5、AG-6。
- 若智能体数量有限：先 AG-1（可信完成）+ AG-6（设计），再 AG-3（权限）→ AG-2（上下文）→ AG-4（快照）→ AG-5（MCP）。
- AG-1 是唯一改 `orchestrator.py` 的 Lane；它未完成时不要让其他 Lane 改共享文件。

---

## 9. 验收与证据

- 每个实现卡：pytest 原始输出（passed/skipped/失败清单）、文件清单、`git status --short`、白名单 diff；未实测项单列。
- 每个设计卡：章节完整性、与现有代码/SE 文档的引用、无代码/无 CSS、未实测标注。
- G-A2：全量相关 pytest + vitest + type-check；G-A3：真后端/真壳证据 + G3 P1-P8。
- 禁止：只贴“全绿”不贴数字；用单测替代真机；把设计示意写成实测。

---

## 10. 停手/上报（所有 Lane）

- 基线不干净/HEAD 不符/缺少 verify.py → 停。
- 需要改共享文件（orchestrator/config/registry/contracts/database/UI）→ 停，交主控 G-A2。
- 需要新增依赖/新增 LLM 调用/新增契约字段 → 停。
- 需要读取/回显密钥、重启服务、起真壳 → 停。
- 发现与 SE-5/6/7、G3、PET 语义冲突 → 停，贴证据。
- 验收不可测/章节缺失 → 补齐再交。

---

## 11. 已裁决 / 仍待事项（2026-11-22 主控同步）

> 用户已答复「补派 AG-2 / 授权 AG-0 commit/tag / 同步 / 同意 / 批准」。以下为决议。

1. **基线范围（已决）**：AG-1 两批以 `f3dfe17` 为基线；AG-0 报告 + 本同步文档纳入 baseline；AG-4 未跟踪产物与 G-A2 阻塞报告不纳入 baseline（AG-4 由 G-A2 处理）；AG-3/5/6 以各自 worktree 产物为输入。
2. **exec 完成口径（已决）**：`code_exec`/`shell_exec` 无通用只读探针 → 默认 `unverified`、不自动完成；已在 AG-1 第二批落地，报告已同步。
3. **MCP 依赖策略（已决）**：不新增 `mcp` SDK；AG-5 用标准库 + 现有 httpx 实现最小 JSON-RPC；运行时接入 feature flag 默认 false。
4. **权限模式集合（已决）**：采用 AG-3 的 `read_only / workspace_write / auto / danger_full_access`；默认 `workspace_write`，但整体 feature flag 默认 false，G-A3 验证后再开。
5. **快照存储（已决）**：AG-4 使用本地 `.verbot/snapshots`（内容寻址 + manifest），不引入 Java DB/对象存储；feature flag 默认 false。
6. **事件日志落地（已批准）**：AG-6 选型为 **Java MySQL `task_events` canonical + Python 只读投影**；按 L1 变更流程交 SE-0/AG-ARCH，G-A2 不改 contracts/DB。
7. **AG-2（已交付并接入）**：`app/context/**` + 38/1 skip 测试 + 报告；G-A2 已接 `ag_context_enabled`（默认 false）与 LLM 前 ContextBundle 注入，失败只降级。

---

## 12. 一句话

**Wave A 不是“再做一个 Agent 功能”，而是给 Verbot 补上 WorkBuddy/Trae/Qoder/Codex/DeepSeek Harness 共有的四层底座：可信完成、上下文、权限、环境、扩展；先让任务真的完成并可验证，再谈规模和生态。**
---

## 13. 主控接管更新（2026-11-22）

- 用户裁决：**接管并补完**——验证/评测线与本批 AG 规划文档**共库接管**，未按 AG-0 的 worktree/独立分支路径执行（AG-0 的“先冻结干净基线再开 worktree”改为“主控在主干收口后作为基线”）。
- 已交付（AG-1 第一批）：`verify.py` / `product_eval.py` / `verify_policies.py`（file_write 回读）+ orchestrator 工具结果校验 + **任务级完成闸** + 验证/集成测试；全量 pytest 1098 passed / 33 skipped。详见 `ag/report/AG-1-报告.md`、`se/report/SE-VERIFY-EVAL-报告.md` §8。
- §0 基线列表已过期：SE-3/4 设计文档**已在 master**（Wave1 合入），非未跟踪；verify/eval 与首批接线随本轮提交进入基线。
- 第二批（同日）：**exec 口径已裁决**「默认阻断（最安全）」；Kwey/DayMind 异步只读探针、未注册写/外部工具全局兜底（`TOOL_MODES` 20 工具）已交付；定向 40 passed、全量 1149 passed / 34 skipped；真后端 file_write 正例任务 10714171280 done（回读一致）。
- 仍未交付：**真实后端「工具谎报成功」负例**（生产工具无构造面；集成测试 fake 覆盖）、真实 Kwey/DayMind 服务回读、live 基线与门槛冻结（36 条种子集已交付）；**P4 不宣称整体通过**。
- Wave B 已起草：`AG-WaveB-派发说明.md` + `cards/WB-1~4` + `AG-WaveB-派发提示词.md`；范围=评测闭环/运行态收尾/事件日志实现/Jobs 增强。W-D1（eval-only clarify）/W-D3（事件日志 L1）/W-D4（沙箱镜像）**已裁决**；W-D2/5/6 按建议 provisional；WB-2b/3b 开工前需 G-A3 并行线提交。
