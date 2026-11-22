# Agent 系统深度调研与 Verbot 对标报告

- 日期：2026-11-22
- 范围：WorkBuddy（腾讯办公 Agent）、Trae（字节 AI IDE）、Qoder（阿里 Agentic Coding 平台）、Codex（OpenAI）、DeepSeek Harness（DeepSeek 开源 Agent Harness）
- 对照对象：Verbot 当前工作区（HEAD `6622065` + 未跟踪的 verify/eval 等并行产物）
- 定位：**跨产品调研报告，非 L1 契约、非 L2 真源**。产品能力以官方文档/官方仓库为准；本文没有购买或登录任何外部产品做真机试用，所有外部能力均标注来源与置信度。
- 数据纪律：外部产品能力截至 2026-11-22 官方文档；Verbot 能力按代码符号与当前工作树核对；未实测项显式标注。

---

## 0. 结论摘要（先看这 12 条）

1. **五家产品的共同收敛点不是“更会聊天”，而是“任务闭环 + 受控执行环境 + 上下文工程 + 可验证交付”**：目标 → 澄清 → 计划/Spec → 工具执行 → 验证 → 交付 → 记忆/复盘。
2. **WorkBuddy 的产品核心是“办公交付物”**：本机文件夹、PDF/Word/Excel/图片输入，Word/Excel/PPT/PDF/Markdown 输出；多 Agent 并行、Skills、MCP、定时任务、消息应用远程派活、权限模式。它最像“AI 同事”，不是 IDE。
3. **Trae 的核心是“IDE 内的 Agent 工作流”**：Agent/SOLO、计划后确认、内置 Read/Edit/Terminal/Preview/Web search、自定义 Agent（可被其他 Agent 调用）、Rules、MCP、DiffView、Vercel/Supabase 预览部署。
4. **Qoder 的核心是“上下文工程 + 受控编码代理”**：Repo Wiki、Memory（Global/Project）、Rules、@Context、Subagents/Agent Teams、MCP；五种权限模式 + allow/ask/deny + 受保护路径 + Hooks；按用户消息 ID 的文件 Checkpoint/Revert；Cloud Agents 长任务 + SSE。
5. **Codex 的核心是“编码 Agent 的多表面交付”**：ChatGPT/IDE/CLI/Cloud/桌面；AGENTS.md、Skills、Subagents、MCP；Sandbox + Approvals；Cloud 并行任务、PR、托管沙箱；Agents API 把 Codex Harness 作为云 Agent 服务暴露。
6. **DeepSeek Harness 的核心是“可组合的 Agent Runtime”**：Everything is a plugin；Web UI/HTTP/Sidebar；工具/权限/沙箱/子智能体/会话日志/压缩/Jobs/定时/Worktree/OTel 都是插件化能力；它更像“Agent 操作系统”，不是单一产品。
7. **Verbot 已经不是一个聊天壳**：当前 master 已有 LangGraph 任务图（含 clarify）、ReAct 工具循环、计划确认、clarify 卡、steer/outbox、会话时间线/任务卡/抽屉/轮次导航、四象限记忆、多 Agent supervisor、工具权限、Docker 沙箱、Effect 队列租约、运行心跳、语音与桌宠。
8. **Verbot 最缺的不是对话能力，而是四层“产品化底座”**：①上下文工程（Rules/Repo Wiki/代码索引/Compaction）；②执行环境（Worktree、文件快照/回滚、Diff、浏览器/电脑操作）；③扩展生态（MCP、Skills/Plugins、SDK）；④验证与评测（写后校验接线、真实探针、评测集、Telemetry）。
9. **Verbot 的差异化资产**：端到端语音（ASR/TTS/唤醒/听写）、桌宠、DayMind 日程/习惯工具、Kwey 知识库工具、本地隐私与安全（JWT/Internal Key/沙箱/路径白名单/SSRF/租约恢复）、中文企业栈。不要为了“像 IDE”把这些丢掉。
10. **如果目标是“和他们极为相似”，正确姿势不是克隆某个产品，而是补齐共性内核**：任务闭环、上下文工程、权限策略、可验证交付、MCP/插件、子智能体/后台任务、事件日志/投影、评测/Telemetry。
11. **优先级建议**：P0 先做“可信完成任务”（verify/eval 接线 + 权限策略 + 文件快照/Diff + 上下文/Rules + MCP 客户端）；P1 做“规模化任务”（子智能体/团队、Jobs/定时、Worktree、远程/CLI/API、办公交付物）；P2 做“生态与护城河”（SkillHub、SDK、云 worker、多模型路由、评测看板、语音/桌宠深化）。
12. **不建议**：在没有单 Agent 验证闭环前上多 Agent 市场；在没做权限策略前开放 MCP/Shell；为了“像 WorkBuddy”先做办公套件却没有文件/交付管线；为了“像 Qoder/Codex”先做 IDE/云而丢掉 Verbot 的语音与个人生产力优势。

---

## 1. 调研方法与证据等级

### 1.1 方法

- **外部**：官方产品页、官方文档、官方 GitHub 仓库/docs。优先官方；第三方教程只在官方信息缺失时作补充，并显式标注。
- **Verbot**：按符号名只读代码（orchestrator、tools、memory、clarify、steer、frontend workbench、contracts、SE 文档）；区分「master 已合入」「工作树未跟踪」「仅设计」。
- **未做**：未购买/登录外部产品，未做真机对照，未跑外部产品的评测；因此外部产品的能力判断是“官方文档能力”，不是“实际体验打分”。
- **可访问性限制**：部分 OpenAI `learn.chatgpt.com` / `developers.openai.com` 页面在本次抓取中返回 403 或超时；相关结论使用官方产品页、官方 GitHub、`agents.md` 与官方搜索摘要，矩阵中以 ◐/❓ 标注不确定项。

### 1.2 证据等级

| 标记 | 含义 |
|---|---|
| ✅ | 官方文档明确，或 Verbot 当前 master 代码已实现 |
| ◐ | 部分能力 / 仅某表面 / 仅工作树未接线 / 仅设计文档 / 官方文档只给了片段 |
| — | 官方未提供或 Verbot 未实现（在当前审计范围内） |
| ❓ | 官方文档未覆盖、页面抓取受限，或需要实测才能确认 |

> 重要：**◐ 不等于没有**。例如 Verbot 的 `verify.py` / `product_eval.py` 已在工作树但未接线；SE-3 两态、SE-4 Minimap 只有设计；Codex 的某些官方页本次抓取失败。

---

## 2. 五个产品速览（他们到底是什么）

### 2.1 WorkBuddy（腾讯）：办公交付型桌面 Agent

**定位**：面向职场角色的全场景 AI Agent 桌面工作区；用户用一句话描述任务，Agent 自主规划并交付多模态结果。

**交互**：桌面 App；选择一个本地文件夹作为工作区，读取其中的 PDF/Word/Excel/图片；也支持从消息应用远程接任务；可设定时/周期任务。

**任务处理**：
- 自主规划与执行；多 Agent 并行工作；产出 Word/Excel/PPT/PDF/Markdown；数据分析和图表。
- Skills + MCP：官方文档摘要提到 20+ 预置 Skill，一个 Skill 可绑定多个 Agent；MCP 接入 GitHub/Jira/腾讯文档等外部系统。
- 权限模式：高风险操作暂停等待确认；企业版有凭证/连接器管理。
- 同族的 **CodeBuddy Code CLI** 文档提供 Agent Teams：共享任务列表、成员消息、team lead、成员独立上下文窗口、spawn 时设定权限（默认 full tool access）；全局/项目目录分别承载 user-level memory、project memory、rules、agents、skills、commands、MCP 配置，优先级 project > user > plugin。

**强项**：办公交付物、文件夹工作区、定时/远程派活、多 Agent、Skills/MCP、企业连接器。
**边界**：官方文档不以“IDE/代码库索引/Repo Wiki/文件级 Revert/Diff”为主；办公 Agent 与 CodeBuddy Code 是同一家族的不同表面，不能把 CLI 的 Agent Teams 能力直接当作办公 App 的能力。

### 2.2 Trae（字节）：IDE 内的 Agent / SOLO

**定位**：AI IDE；在 IDE 与 Agent 模式之间切换，SOLO 是更自主的编码 Agent。

**交互**：IDE + Agent 窗口；SOLO 支持自然语言、语音、上传本地文件；三栏（任务管理 / AI 对话 / 工具）；DiffView 展示影响文件与行。

**任务处理**：
- SOLO：Agent 先生成可执行计划，确认后执行需求拆解、方案设计、编码、重构、修 bug；支持同一项目内多个任务并行；可通过 Vercel 部署、Supabase 后端。
- 自定义 Agent：配置 Prompt、MCP Servers、内置工具（Read/Edit/Terminal/Preview/Web search）；可勾选“可被其他 Agent 调用”，拥有独立上下文；可分享/导入 Agent 配置。
- Rules：全局/项目级；Always Apply、按 globs 指定文件、按 description 智能应用、@Rule 手动引入；@Rule 优先级最高；可导入 AGENTS.md/CLAUDE.md。
- MCP：Agent 作为 MCP Client；支持 stdio/SSE/Streamable HTTP；内置 Agent 自动获得全部已配置 MCP，自定义 Agent 需选择。

**强项**：IDE 内闭环、SOLO 全流程、DiffView、预览/部署、Rules、MCP、自定义 Agent 可复用。
**边界**：Agent Teams/云端托管/企业级审计在本次官方文档中未形成同等明确的证据；办公交付物不是主场景（TraeWork 是相邻办公产品）。

### 2.3 Qoder（阿里）：Agentic Coding 平台族

**定位**：面向真实软件开发的 Agentic Coding 平台；产品族包括 IDE、桌面 App、CLI、JetBrains 插件、Cloud Agents、Agent SDK。

**交互**：IDE/桌面向 Agent 委派任务；CLI 面向终端与自动化；Cloud Agents 通过 API 配置 Agent/Environment、启动 Session、SSE 流式结果。注意：IDE 内的 Quest 窗口官方已宣布退役，能力迁向新桌面 App/CLI/Cloud，本文按产品族能力比较。

**任务处理**：
- Agent Mode：端到端澄清需求 → 规划方案 → 执行代码 → 验证结果；支持 Spec-driven（先生成结构化 Spec）与原型探索；本地环境或 Worktree 隔离；每轮可 Revert、Diff View、编辑已发送消息并回滚到该轮前。
- 上下文工程：Repo Wiki（结构化仓库文档、增量更新）、Memories（Global/Project，稳定偏好与项目背景）、Rules（`.qoder/rules/` 项目级 + `~/.qoder-cn/rules/` 用户级，单次活跃上限 100,000 字符；规则优先于 AGENTS.md）、@file/@folder/@rule。
- 多 Agent：Subagents（CLI SDK）与 Agent Teams（团队负责人协调不同专长角色，对话委派）。
- 安全：五种权限模式（default / accept_edits / auto / bypass_permissions / dont_ask）；allow/ask/deny 规则；受保护路径（`.git`、`.vscode`、shell 启动文件）与危险路径形态强制确认；八层配置优先级；`PreToolUse`/`PermissionRequest` Hooks。
- Checkpoint：记录工具修改的本地文件状态，按 user message ID 回滚；只回滚被跟踪本地文件，不改对话历史，不处理数据库/外部副作用。
- Cloud Agents：托管沙箱、长时异步任务、Session API、SSE。

**强项**：上下文工程、权限治理、Checkpoint/Revert、Cloud Agents、CLI/SDK、Agent Teams。
**边界**：办公文档/个人日程/语音/桌宠不是其主场景；Quest UI 已退役，不能把旧 Quest 截图当现状。

### 2.4 Codex（OpenAI）：编码 Agent 的多表面

**定位**：OpenAI 的编码 Agent；表面包括 ChatGPT、IDE 扩展、CLI、Cloud、桌面；Agents API 把 Codex Harness 作为云 Agent 服务。

**交互**：CLI 本地运行 `codex`；IDE 内使用扩展；Cloud 在 ChatGPT 里派任务；也可通过 Agents API 以编程方式启动 Session。

**任务处理**：
- 官方产品页：多 Agent 工作流，Agent 可并行，使用 computer/browser 工具验证工作直到满足要求。
- AGENTS.md：开放格式，Agent 自动读取最近的 AGENTS.md；用于构建命令、代码风格、项目约束；官方生态已有 60k+ 开源项目采用。
- Skills：把指令、资源、可选脚本打包为任务专用能力，扩展 ChatGPT 与 Codex。
- Subagents：官方文档说明可在交互式 CLI 会话中让 Codex 使用子 Agent，也可由 AGENTS.md/Skill 指令触发委派。
- Sandbox/Approvals：沙箱决定文件/网络边界，Approvals 决定何时暂停；Sandbox 文档提供独立 `codex sandbox` 命令；Auto-review 记录最多 10 条近期拒绝，批准只对精确动作生效。
- Cloud：Cloud coding tasks、并行云沙箱、PR/变更摘要；Agents API 托管 Session、编排、上下文压缩（context compaction）、长会话、并行子 Agent、托管沙箱、工具与 artifacts。

**强项**：编码 Agent 的本地/云多表面；AGENTS.md/Skills/Subagents；Sandbox/Approvals；Cloud 并行与 Agents API。
**边界**：办公文档/日程/语音/桌宠不是其场景；正式 Plan Review UI 在官方资料中不如 Qoder/Trae 明确；部分文档页本次抓取受限。

### 2.5 DeepSeek Harness（DeepSeek）：插件化 Agent Runtime

**定位**：开源 Agent Harness（`dsh`），public preview；Everything is a plugin；既是运行时，也是可扩展的 Agent 产品底座。

**交互**：Web UI、HTTP Server、右侧 Sidebar、客户端 Slots；桌面/本地运行，也可从源码构建。

**任务处理**：
- 插件注册服务；Agent 生命周期；PTC runtime；工具 Schema + `pre-execute` 允许/拒绝/询问；工具执行批处理与并发/独占调度。
- 审批：`ask`/`never`；结果 allowed-once/rejected/cancelled/unavailable；默认 fail-closed；权限预设 + Scope。
- 沙箱：文件效果边界（read-only / workspace-write / danger-full-access）；网络与进程可见性不在文件沙箱保证内；强制执行 full/partial，partial 时要求绝对边界必须拒绝；升级用“批准后重试”，禁止静默无约束穿透。
- MCP：stdio / Streamable HTTP；与普通工具同层，带取消/权限检查。
- Skills：分层注册，可选指令而非会话事件；区分 modelInvocable / userInvocable；项目根优先于用户目录。
- Subagents：独立上下文、spawn/preset、容量控制、跨分支消息、结果 Structured Output、并行/独立取消；权限通过 SubagentInterruptAuthority。
- Session：append-only log 是唯一真源，LLM 历史从日志派生，不另存；可查询/投影/压缩；有 spill 存储。
- 后台/自动化：Jobs（并发上限、生命周期、输出环形缓冲、取消）、Schedule（after/at/every/daily/weekly/cron/rrule；交付到现有/新会话）、Worktrees（隔离 checkout、pin revision、切换/退出/清理）。
- 可观测：OTel、token meter、session telemetry、product telemetry；计划模式使用 `exit_plan_mode` 提交 Markdown 计划给用户审阅；office-kit/browser-use/computer-use/voice-input/deliverables/liveshare 等以插件/子系统存在。

**强项**：插件化架构、事件溯源会话、Jobs/Schedule/Worktree、Subagents、审批/沙箱、OTel/token、多表面（Web/HTTP/Sidebar）。
**边界**：开发者预览，产品化/办公连接器/企业交付不如 WorkBuddy；能力需要自行组装；不是单一“成品”App。

### 2.6 速览对比

| 维度 | WorkBuddy | Trae | Qoder | Codex | DeepSeek Harness | Verbot（当前） |
|---|---|---|---|---|---|---|
| 产品形态 | 办公桌面 Agent | AI IDE / SOLO | IDE/桌面/CLI/Cloud 平台 | ChatGPT/IDE/CLI/Cloud/API | 开源 Agent Harness | 桌面工作台 + 语音 + 桌宠 |
| 主场景 | 办公交付物 | 编码 | 编码/软件工程 | 编码 | 通用 Agent 运行时 | 个人任务/语音/日程/知识 |
| 任务闭环 | ✅ 规划→并行→交付 | ✅ 计划→执行→预览/部署 | ✅ 澄清→Spec/计划→执行→验证 | ✅ 多 Agent/验证 | ✅ 计划→工具→审批→会话 | ✅ 规划→澄清→执行→通知（验证待接线） |
| 环境 | 本地文件夹/办公文件 | IDE/终端/预览/部署 | 本地/Worktree/云沙箱 | 本地沙箱/云沙箱 | 本地/沙箱/Worktree | 本地 Docker 沙箱/工作区白名单 |
| 扩展 | Skills/MCP | MCP/自定义 Agent/Rules | MCP/Subagents/SDK | MCP/Skills/Subagents/AGENTS.md | Plugin/MCP/Skills/SDK | 固定工具 + DayMind/Kwey REST |
| 多 Agent | ✅ 并行/Agent Teams（同族） | ✅ 自定义 Agent 可被调用 | ✅ Subagents/Teams | ✅ 并行/Subagents | ✅ Subagents | ◐ 固定 supervisor/workers |
| 验证/评测 | 交付物为中心 | 预览/部署 | 执行后验证/回滚 | computer/browser 验证 | OTel/token/session telemetry | ◐ verify/eval 纯核心未接线 |

---

## 3. 交互模型对比（用户如何“和 Agent 一起干活”）

### 3.1 五类交互范式

| 范式 | 代表 | 用户动作 | Agent 反馈 | 适合任务 |
|---|---|---|---|---|
| **办公任务台** | WorkBuddy | 选文件夹/发一句话/定时/远程发消息 | 多 Agent 并行处理，产出文档/表格/PPT | 报告、数据分析、资料整理、例行任务 |
| **IDE 协作** | Trae / Qoder / Codex IDE | 在代码上下文里下指令、@文件、看 Diff | 计划确认 → 改代码 → 终端/测试 → Diff/预览 | 功能开发、重构、修 bug |
| **终端/CLI** | Qoder CLI / Codex CLI / DeepSeek Harness | 命令、脚本、Headless 调用 | 工具调用、会话恢复、结构化输出 | 自动化、CI、批量任务 |
| **云任务队列** | Qoder Cloud / Codex Cloud / Agents API | 提交任务、配置环境、看 Session/PR | 长时执行、并行、SSE/PR/Artifact | 后台长任务、多仓库并行 |
| **常驻个人助手** | Verbot | 聊天/语音/桌宠/通知/日程/知识库 | 任务图 + 实时步骤 + 澄清/插话/队列 | 个人事务、语音交互、跨应用协作 |

### 3.2 交互闭环对比

**WorkBuddy**
```
一句话/远程消息/定时触发
  → 选择本地文件夹作为工作区
  → Agent 自主规划
  → 多 Agent 并行（可共享任务/消息）
  → 读取 PDF/Word/Excel/图片
  → 产出 Word/Excel/PPT/PDF/Markdown
  → 高风险操作暂停确认
  → 交付 + 可复用 Skill/连接器
```
特点：**交付物优先**；交互入口是“工作区 + 任务”，不是代码编辑器；定时/远程让它像“同事”而不是“工具”。

**Trae**
```
IDE/Agent 窗口/SOLO
  → 自然语言/语音/文件输入
  → Agent 生成计划（确认）
  → Read/Edit/Terminal/Preview/Web search + MCP
  → DiffView 看变更
  → 预览/部署（Vercel/Supabase）
  → 继续迭代 / 自定义 Agent 复用
```
特点：**代码上下文 + Diff + 预览部署**；Agent 与 IDE 模式可切换；自定义 Agent 可被其他 Agent 调用，形成轻量多 Agent。

**Qoder**
```
Goal/Spec/原型
  → Agent 澄清需求
  → 计划（Plan-driven）或直接执行（Goal-driven）
  → 读取 Repo Wiki/Memory/Rules/@Context
  → 终端/工具/MCP 执行
  → 验证结果
  → Diff/Revert（按消息 ID）
  → 继续迭代 / 云 Agent 长任务
```
特点：**上下文工程 + 权限治理 + 可回滚**；CLI/IDE/Cloud 同一 Agent 能力族；Quest 窗口退役后要按新桌面/CLI/Cloud 理解。

**Codex**
```
CLI/IDE/ChatGPT/Cloud/API
  → 读取最近 AGENTS.md + Skills/Subagents
  → Agent 规划与工具执行
  → Sandbox 限制文件/网络
  → Approvals 在高风险动作前暂停
  → 代码变更/Diff/PR/Artifact
  → computer/browser 验证
  → Cloud 并行/长会话/上下文压缩
```
特点：**AGENTS.md 作为项目规则入口**；本地与云同一“编码 Agent”体验；多 Agent 并行 + 托管沙箱 + Agents API。

**DeepSeek Harness**
```
Web UI/HTTP/Sidebar
  → Agent Loop（工具/审批/沙箱）
  → Session append-only log
  → 投影到 UI（任务/消息/工具/文件）
  → Subagents/Jobs/Schedule/Worktree
  → 事件回放/压缩/OTel
```
特点：**事件溯源 + 插件化**；几乎每个能力都是可替换插件；适合做“平台”而不是单一产品。

**Verbot（当前）**
```
Vue 工作台（聊天/任务卡/时间线/抽屉）
  → 输入/语音/附件/工作区/Agent/模式
  → 意图分类 → plan/clarify → 计划确认
  → ReAct 工具循环（权限面板/沙箱/路径白名单）
  → persist/notify
  → WS 增量：步骤/消息/通知/计划/权限
  → 运行中：outbox 排队 + steer 插话
  → 任务卡/时间线/抽屉/轮次导航
  → 语音播报 + 桌面宠物状态
```
特点：**语音 + 桌宠 + 人机协作（clarify/steer/outbox）** 是差异点；环境/上下文/扩展/验证是短板。

### 3.3 交互差距（Verbot vs 五家）

| 交互能力 | 外部最佳实践 | Verbot 现状 | 差距/动作 |
|---|---|---|---|
| 任务入口 | WorkBuddy 远程/定时；Qoder/Codex CLI/Cloud/API；Trae IDE | 聊天/语音/附件/工作区 | 增加 CLI/API/远程入口（IM/邮件/日程） |
| 计划可见/可编辑 | Trae 计划确认；Qoder Spec/Plan；DeepSeek plan review | plan_review + 确认；clarify；无计划编辑/拒绝 | 计划编辑器、拒绝/修改、Spec 文档 |
| 运行中干预 | Qoder edit message/revert；Codex approvals；DeepSeek approvals | steer/outbox（已合入）；权限面板 | 审批策略引擎、编辑上一条、回滚 |
| 结果查看 | Trae DiffView；Qoder Diff/Revert；Codex PR/云 Artifact | 任务卡/时间线/抽屉；Outputs diff | 工作区 Diff、文件快照、回滚、Artifact 视图 |
| 多表面 | WorkBuddy 桌面+消息；Trae IDE；Qoder IDE/CLI/云；Codex 全表面；DeepSeek Web/HTTP | 桌面工作台 + 语音 + 桌宠 | 根据定位选择 CLI/IDE 插件/云 |
| 通知/常驻 | WorkBuddy 定时/远程；Verbot 语音/桌宠 | 通知/语音/桌宠 | 保持优势；补日程/定时/远程 |
| 多 Agent 可见性 | WorkBuddy/Agent Teams；Qoder Teams；Codex Subagents；DeepSeek Subagents | supervisor 内部编排；UI 有任务卡 | 增加子 Agent 可视化/团队配置 |

---

## 4. Agent 任务处理能力对比

### 4.1 能力矩阵（外部按官方文档；Verbot 按当前工作树）

> 图例：✅ 明确具备；◐ 部分/受限/仅设计/未接线；— 未见；❓ 未验证/文档不足。Verbot 的 ◐ 会在 §5 细分“master/工作树/仅设计”。

| # | 能力 | WorkBuddy | Trae | Qoder | Codex | DeepSeek Harness | Verbot |
|---|---|---|---|---|---|---|---|
| 1 | 自然语言任务 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 2 | 语音输入 | ❓ | ✅ SOLO | ❓ | ❓ | ✅ voice-input | ✅ ASR/唤醒/听写 |
| 3 | 文件/工作区上下文 | ✅ 选文件夹 | ✅ IDE 项目 | ✅ @file/folder | ✅ 仓库 | ✅ workspace | ✅ 工作区白名单/附件 |
| 4 | 代码库索引/Repo Wiki | — | ◐ IDE 上下文 | ✅ Repo Wiki | ◐ 代码搜索/AGENTS.md | ◐ LSP/codebase 工具 | — |
| 5 | Rules / AGENTS.md | ◐ 同族 CodeBuddy 有 rules | ✅ 全局/项目/导入 AGENTS.md | ✅ 规则优先于 AGENTS.md | ✅ AGENTS.md | ✅ system-prompt/skills | —（仅 Agent system_prompt） |
| 6 | 计划/Spec | ✅ 自主规划 | ✅ 计划确认 | ✅ Spec/Plan | ◐ Agent 驱动 | ✅ plan 模式/exit_plan_mode | ✅ plan_review（无编辑/拒绝） |
| 7 | 主动澄清 | ❓ | ◐ 对话内 | ✅ Agent 澄清 | ◐ 交互式提问 | ✅ user-questions | ✅ clarify 评估器/卡 |
| 8 | 计划审批/修改 | ❓ | ✅ 确认 | ✅ 计划/编辑消息 | ◐ | ✅ plan review | ◐ 仅确认，无拒绝/修改 |
| 9 | ReAct/工具循环 | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| 10 | 终端/命令执行 | ◐ 办公场景 | ✅ | ✅ | ✅ | ✅ shell | ✅（沙箱+权限） |
| 11 | 浏览器/电脑操作 | ◐ 数据/文档 | ◐ Preview/Web search | ◐ 终端/浏览器文档 | ✅ computer/browser 验证 | ✅ browser-use/computer-use | —（web_scrape/search 不是电脑操作） |
| 12 | MCP | ✅ 官方产品页 | ✅ stdio/SSE/HTTP | ✅ | ◐/✅ 官方生态（细节页受限） | ✅ stdio/Streamable HTTP | — |
| 13 | Skills/Plugins | ✅ Skills/20+ 预置 | ✅ 自定义 Agent/内置工具 | ✅ Skills/Plugins | ✅ Skills | ✅ 插件/Skills | ◐ DB skills + 固定工具注册表 |
| 14 | 子 Agent/Agent Teams | ✅ 多 Agent/同族 Agent Teams | ✅ 自定义 Agent 可被调用 | ✅ Subagents/Teams | ✅ Subagents/并行 | ✅ Subagents/容量/独立上下文 | ◐ supervisor/workers（固定编排） |
| 15 | 多任务并行 | ✅ | ✅ SOLO 同项目多任务 | ✅ 多 Agent/云 | ✅ 多 Agent/云并行 | ✅ Jobs/并行 | ◐ supervisor 批并发 4、单 Agent 1 |
| 16 | 权限/审批模式 | ✅ 权限模式/高风险确认 | ◐ 文档未细述 | ✅ 五模式/allow-ask-deny/受保护路径/Hooks | ✅ sandbox+approvals/auto-review | ✅ ask/never/presets/fail-closed | ✅ 工具权限面板/路径/SSRF/沙箱；无多模式/规则 |
| 17 | 沙箱/隔离 | ◐ 本地文件夹 | ◐ 本地 IDE | ✅ 本地/Worktree/云沙箱 | ✅ 本地/云沙箱 | ✅ 文件沙箱三模式/Worktree | ✅ Docker L2/路径白名单；无 Worktree |
| 18 | Diff/回滚/Checkpoint | ◐ 交付物 diff | ✅ DiffView | ✅ 按消息 Checkpoint/Revert | ✅ Diff/PR | ✅ Worktree/Session；Diff 视工具 | ◐ Outputs diff；无工作区快照/回滚 |
| 19 | 会话/任务持久化 | ✅ 任务/工作区 | ✅ 任务面板 | ✅ Session/Cloud | ✅ Session/Cloud | ✅ append-only log + projection | ✅ Java tasks + LangGraph checkpoint + WS |
| 20 | 背景任务/定时 | ✅ 周期/远程 | ◐ 任务面板 | ✅ Cloud 长任务 | ✅ Cloud 长任务 | ✅ Jobs/Schedule（cron/rrule） | ◐ 本地异步任务；DayMind 仅工具，无 Verbot 调度器 |
| 21 | 托管云执行 | ◐ 企业平台 | —/❓ | ✅ Cloud Agents | ✅ Cloud/Agents API | ◐ 本地/可扩展 | — |
| 22 | 写后验证/假完成防护 | ◐ 交付物审核 | ◐ 预览 | ✅ 执行后验证 | ✅ computer/browser 验证 | ✅ 审批+沙箱+会话证据 | ◐ verify/eval 纯核心，未接线 |
| 23 | 评测/遥测/成本 | ❓ | ❓ | ◐ 执行记录 | ◐/✅ Agents API | ✅ OTel/token/session telemetry | ◐ token usage/health；无 OTel/评测集 |
| 24 | 交付物 | ✅ Office 文档/图表 | ✅ 代码/预览/部署 | ✅ 代码/变更 | ✅ 代码/PR/Artifact | ✅ office-kit/deliverables | ◐ 文件/报告/任务输出；无 Office 管线 |
| 25 | 企业/安全 | ✅ 企业版/凭证 | ◐ | ✅ 企业级权限/云 | ✅ 管理员控制 | ✅ 自托管/OTel | ✅ JWT/Internal Key/沙箱/本地隐私 |
| 26 | 扩展 SDK/API | ◐ Skills/MCP | ◐ 自定义 Agent | ✅ SDK/CLI/Cloud | ✅ Agents API/MCP | ✅ 插件 SDK/HTTP | ◐ 代码级工具 + REST 集成；无 SDK |

### 4.2 分维度深挖

#### 4.2.1 计划、澄清、执行、验证（任务闭环）

- **WorkBuddy**：强调“自主规划并交付”，但官方文档对“计划是否可编辑/可拒绝”不如 Qoder/Trae 明确；多 Agent 并行和交付物是核心。
- **Trae**：SOLO 先给计划，用户确认后执行；自定义 Agent 可复用；执行后有 DiffView 和预览/部署；验证更多是“看结果/预览”，不是写后探针。
- **Qoder**：澄清 → Spec/Plan → 执行 → 验证；Spec-driven 适合复杂功能；每轮可 Revert/编辑消息；权限与 checkpoint 让“试错”成本低。
- **Codex**：Agent 驱动，官方产品页强调多 Agent 并行 + computer/browser 验证；AGENTS.md/Skills/Subagents 是上下文与编排入口；Cloud 长会话 + 上下文压缩。
- **DeepSeek Harness**：plan 模式通过 `exit_plan_mode` 把完整 Markdown 计划交给 user-questions 审阅；approval/sandbox 独立执行；session log 作为唯一真源。
- **Verbot**：已经具备 plan → clarify → plan_review → execute → persist → notify 的图；clarify 卡/steer/outbox 已合入；**缺“执行后写后验证”的接线**（verify.py 是纯核心，未在 orchestrator 调用）；计划只能确认，不能编辑/拒绝（新增 SE 设计之外）。

**差距结论**：Verbot 的闭环形状已经接近 Qoder/Codex，但“完成判定”仍是工具自报 + 任务状态，缺少 Qoder/Codex/DeepSeek 那种“结果验证/证据”层。**这是 P0 第一优先级。**

#### 4.2.2 上下文工程（Rules、Repo Wiki、Memory、Compaction）

| 能力 | 外部最佳 | Verbot |
|---|---|---|
| 项目规则文件 | Codex AGENTS.md；Trae/Qoder Rules；DeepSeek skills/system prompt；WorkBuddy 同族 CodeBuddy rules | 无 AGENTS.md/项目 rules；只有 Agent 的 system_prompt/role_description |
| 代码库知识 | Qoder Repo Wiki；Codex 代码搜索/AGENTS.md；Trae IDE 索引；DeepSeek LSP/codebase 工具 | 无 Repo Wiki/代码索引；memory 向量只覆盖记忆，不覆盖代码 |
| 记忆 | Qoder Global/Project；WorkBuddy cross-session memory；Codex/DeepSeek session/compaction | 四象限记忆（私有短期 Redis、共享短期、私有长期 MySQL、共享长期+向量）；提取默认关；无显式 Global/Project 用户管理 |
| 上下文压缩 | Codex Agents API context compaction；DeepSeek compaction/spill；Qoder 工程化上下文 | 工具结果折叠 + 短期记忆 + token budget；无会话摘要/compaction |
| @ 引用 | Trae/Codex/Qoder 的 @file/@folder/@rule | 输入条有 @ 产出/技能（现状）；无代码/文件夹引用 |
| 规则优先级 | Qoder 项目/用户/AGENTS.md 优先；Trae @Rule 最高；Codex 最近 AGENTS.md | 无多层规则 |

**差距结论**：Verbot 的 memory 不弱，但“上下文工程”只有 memory 一层；缺少 rules、repo index/wiki、compaction。**P0/P1。**

#### 4.2.3 工具与执行环境

- **外部**：都在把“环境”当产品：WorkBuddy 文件夹+Office；Trae IDE/终端/预览/部署；Qoder Worktree/Cloud sandbox；Codex sandbox/Cloud/computer/browser；DeepSeek sandbox/worktree/browser/computer/office-kit。
- **Verbot**：20 个工具（8 内置 + 5 Kwey + 7 DayMind），Docker L2 沙箱，文件/路径白名单，web_search/web_scrape，语音；没有浏览器自动化、电脑操作、IDE/终端 UI、Worktree、Office 生成管线。
- **结论**：Verbot 的工具是“业务工具 + 个人生产力工具”，不是“代码/办公环境”。要对标：
  - 代码向：worktree、diff/revert、terminal UI、LSP/代码索引；
  - 办公向：docx/xlsx/pptx 生成与编辑、模板、预览、文件夹工作区；
  - 通用：browser/computer use（高风险，需审批）。

#### 4.2.4 权限、沙箱、审批、回滚

| 能力 | 外部 | Verbot |
|---|---|---|
| 权限模式 | Qoder 五模式；Codex sandbox/approvals/auto-review；DeepSeek ask/never/presets；WorkBuddy 权限模式 | 工具权限面板（允许一次/本任务/拒绝）+ 路径/SSRF/沙箱/限流；无用户可配模式 |
| 规则化 allow/ask/deny | Qoder 八层配置 + 受保护路径 + hooks | 固定风险集（shell/code + Kwey 写）+ 代码级 guard |
| 沙箱 | Qoder/Codex/云托管；DeepSeek 三模式；WorkBuddy 本地文件夹 | Docker L2 + 路径白名单 + SSRF + 文件类型/大小限制 |
| 文件回滚 | Qoder 按消息 checkpoint/revert；Trae DiffView；Codex PR/Diff | 只有 LangGraph 对话 checkpoint；无文件快照/回滚；Outputs diff 只读 |
| 审计 | DeepSeek session log/OTel；Qoder 执行记录；Codex approvals 记录 | 任务步骤/工具轨迹/effect 队列/usage，但无统一审计事件日志 |

**结论**：Verbot 的安全底座扎实（本地/密钥/沙箱/路径），但**用户可控的权限策略与回滚**弱于 Qoder/Codex/DeepSeek。P0 应做“策略引擎 + 文件快照/回滚”。

#### 4.2.5 多 Agent、并行、后台、调度

| 能力 | 外部 | Verbot |
|---|---|---|
| 子 Agent | Qoder Subagents；Codex Subagents；DeepSeek Subagents；Trae 自定义 Agent 可被调用；WorkBuddy 多 Agent | supervisor + workers（固定 manager/worker），worker 是 Agent 配置；不是用户自定义团队 |
| Agent Teams | WorkBuddy 同族 Agent Teams；Qoder Teams；DeepSeek 子 Agent 树 | 无用户可见的团队编排/共享任务列表 |
| 并行 | Codex/Qoder/DeepSeek/WorkBuddy | supervisor 批并发 4、单 Agent 1、600s 超时；单任务内部串行 |
| 后台任务 | DeepSeek Jobs；Qoder/Codex Cloud；WorkBuddy 定时 | 本地 async 任务/Effect 队列/run 心跳；无用户级 Jobs/定时 |
| 调度 | WorkBuddy 周期任务；DeepSeek cron/rrule；Qoder/Codex Cloud 提交 | DayMind 只有 `daymind_due_reminders` 工具；无 Verbot 调度器/队列 |
| 结果合并 | Qoder Team lead/审查角色；DeepSeek SubagentResult；WorkBuddy 共享任务列表 | manager 汇总 reports；无结构化结果契约/可视化 |

**结论**：Verbot 的 supervisor 是“内部编排”，不是“用户可组合的 Agent 团队”；后台/调度缺失。P1。

#### 4.2.6 会话、持久化、恢复、事件日志

- **外部最佳**：DeepSeek Harness 的 append-only session log + projections + spill/compaction；Qoder/Codex/WorkBuddy 的会话/任务/云 Session；Trae 任务面板。
- **Verbot**：Java `tasks/sessions/task_runs` + Python LangGraph SQLite checkpoint + WS 增量 + Effect 队列；有 run heartbeat、lease 恢复、dead 队列；**没有统一事件日志/投影**，状态分散在 Java DB、Python 内存/checkpoint、Redis、WS；但有 SE-5 双仓/时间线、任务卡/抽屉/轮次导航。
- **差距**：需要事件源/投影来保证跨重启、审计、调试、回放；Verbot 的 Effect 队列和 checkpoint 是强基础，但没有形成统一产品层。

#### 4.2.7 验证、评测、可观测性

- **外部**：Codex computer/browser 验证 + approvals + Cloud；Qoder 执行后验证/回滚；DeepSeek OTel/token/session telemetry + session log；WorkBuddy 交付物审核；Trae 预览/部署。
- **Verbot**：`verify.py`/`product_eval.py` 纯核心（工作树未跟踪、未接线）；G3 产品验收清单（完成率/澄清/插话/假完成/可追溯/成本/失败/评测）；health、usage、任务步骤；无 OTel/评测集/真实探针。
- **结论**：P0 必须把 verify/eval 接线；否则“工具返回 200 就算完成”的假完成风险仍在，和外部产品的“验证”差距最大。

#### 4.2.8 扩展生态与 SDK

- **外部**：MCP（Trae/Qoder/Codex/DeepSeek/WorkBuddy）、Skills/Plugins（全部）、SDK/API（Qoder/Codex/DeepSeek）、自定义 Agent（Trae/Qoder）。
- **Verbot**：固定 `ToolSpec` 注册表；新增工具要改代码；Kwey/DayMind 是硬编码 REST 工具；无 MCP/插件/SDK。
- **结论**：P0/P1 先做 MCP Client + 工具契约/注册；否则每接一个外部系统都要改 Verbot 代码，无法形成生态。

---

## 5. Verbot 现状审计（grounded）

> 审计时间：2026-11-22；HEAD `6622065` + 工作树未跟踪产物。未跑服务/真壳；以下为代码与文档证据。

### 5.1 已合入 master 的能力（✅）

| 能力 | 证据 | 说明 |
|---|---|---|
| 任务图 8 节点 | `ai-python/app/core/orchestrator.py` `build_worker_graph`：fetch_agent_config / classify_intent / plan / clarify / await_confirmation / execute / persist / notify | 含 clarify 分支与 interrupt/resume |
| ReAct 工具循环 | `_call_llm_for_reply` / `execute_node`；工具调用前 `registry.assert_invokable` | 工具集 = Agent `skills` ∩ registry enabled |
| 计划确认 | `plan_review` WS + `await_confirmation` + `Command(resume)` | 用户确认后同 thread 续跑；当前确认口径宽（无拒绝/编辑） |
| clarify | `app/core/clarify.py`、`clarify_evaluator.py`、`clarify_node`、前端 `ClarifyCard`/`clarify` store | ≤3 问、allowOther、Redis 幂等（SE-6） |
| steer/outbox | `app/core/steer.py`、`frontend/src/stores/messageQueue.ts`、`QueueBar.vue`、`api/steer.ts` | 运行中入队；步骤边界插话；maxSteer=5；run 结束降级 queued |
| 会话时间线 | `sessionCards.ts`、`TaskCard.vue`、`TaskDrawer.vue`、`useTurnNav.ts` | 双仓/任务卡/抽屉/轮次导航（SE-5） |
| 多 Agent supervisor | `_run_supervisor_task` / `_run_single` / `TaskScheduler` | manager + workers；并发 4、单 Agent 1、超时 600s；批执行/依赖/预算 |
| 四象限记忆 | `app/core/memory.py` | 私有短期 Redis、共享短期、私有长期 `agent_memories`、共享长期 + Chroma 向量；提取默认关 |
| 工具集 | `app/tools/registry.py` | 20 个：文件 3、系统 1、Web 2、Kwey 5、exec 2、DayMind 7 |
| 权限/安全 | `sandbox_guard.py`、`tool_permission_request`、workspace 白名单、SSRF、限流、Mandate | shell/code + Kwey 写走许可；路径/文件类型/大小/出站校验 |
| 可靠执行 | `effects.py`（WAL/claim lease/dead/replay）、run heartbeat、checkpoint | 多 worker 租约、dead 补偿、重启重放 |
| 语音/桌宠 | `routers/voice.py`、`wake.py`、`useDictation`、`PetWindow`、PET 链 | ASR/TTS 流式、唤醒、听写、浮窗状态 |
| 外部产品工具 | `kwey_tools.py`、`daymind_tools.py` | Kwey 知识库、DayMind 日程/习惯；REST token/key |

### 5.2 工作树未跟踪/未接线（◐）

| 能力 | 证据 | 状态 |
|---|---|---|
| 写后校验 | `ai-python/app/core/verify.py`、`tests/test_verify.py`（未跟踪） | 纯核心 10 例；未接 orchestrator，无真实探针 |
| 产品评测 | `ai-python/app/core/product_eval.py`、`tests/test_product_eval.py`（未跟踪） | 纯核心 6 例；无评测集/无看板 |
| G3 产品验收 | `doc/电子规划/se/G3-产品验收清单.md`（未跟踪） | P1-P8 门槛为建议值，未实测 |
| 写后校验设计/报告 | `doc/电子规划/se/design/SE-写后校验与产品评测.md`、`report/SE-VERIFY-EVAL-报告.md`（未跟踪） | 接线规格留主控 G3 |

### 5.3 仅设计（◐/—）

| 能力 | 证据 | 状态 |
|---|---|---|
| 输入框两态 | `design/SE-3-输入框两态.md`（本会话交付） | 设计基线；ComposerBar 仍是单态 `auto_resize` |
| Minimap | `design/SE-4-Minimap.md` | 设计基线；未实现 |
| 目标态 deep-think/web/model/quota | SE-3 设计 | 目标态；现状无独立控件/数据源 |

### 5.4 缺失（—，当前审计范围）

| 能力 | 现状 |
|---|---|
| MCP Client/Server | 全仓无 MCP 实现/依赖（仅一份 Docker 评估文档提及 MCP 概念） |
| AGENTS.md/项目 Rules | 无；仅 Agent system_prompt/role_description |
| Repo Wiki/代码库索引 | 无；memory 向量只覆盖记忆，不覆盖代码 |
| 会话上下文 Compaction | 无摘要/压缩层；只有工具结果折叠/token budget |
| 文件快照/回滚/工作区 Diff | 无；Outputs 页有产出文件 diff，不是 agent 工作区快照 |
| Worktree/云沙箱 | 无 Worktree；只有本地 Docker L2 沙箱 |
| 用户级 Jobs/定时 | 无 Verbot 调度器；DayMind 只有 `daymind_due_reminders` 工具 |
| 远程/IM/mobile 入口 | 无；只有桌面工作台/语音/桌宠 |
| 通用 Subagents/Agent Teams | supervisor 固定编排；无用户可组合团队 |
| OTel/统一审计/评测看板 | 无；health/usage/task steps 分散 |
| CLI/IDE 插件/SDK | 无；只有 HTTP API/内部接口 |

### 5.5 Verbot 的真正优势（不要丢）

1. **常驻个人助手形态**：语音唤醒/听写/TTS + 桌宠 + 通知，是 WorkBuddy/Trae/Qoder/Codex 都不具备的“在场感”。
2. **人机协作**：clarify 卡 + plan review + steer + outbox + 权限面板；在“运行中可干预”上已接近 Qoder/Codex。
3. **本地安全与中文企业栈**：JWT/Internal Key/沙箱/路径白名单/SSRF/租约恢复；Java 业务层与 Python Agent 分层。
4. **个人生产力生态**：DayMind（日程/习惯/到点提醒）+ Kwey（知识库搜索/读/写/追加/新建），这是“个人任务 Agent”的差异化护城河。
5. **可靠性工程**：Effect 队列租约、dead/replay、run 心跳、checkpoint、任务状态机；比许多 Demo 级 Agent 产品更扎实。

---

## 6. 和每一家的差距与可借鉴点

### 6.1 WorkBuddy

| 可借鉴 | Verbot 现状 | 建议 |
|---|---|---|
| 文件夹作为工作区 + Office 文件输入/输出 | 有 workspace 白名单/附件/文件工具；无 Office 生成/编辑管线 | 做“文档工作区”工具：docx/xlsx/pptx 模板、读取、生成、预览；绑定本地文件夹 |
| 多 Agent 并行 | supervisor 固定编排；单任务内部串行 | 增加用户可配置 Agent 团队/并行任务；在 UI 展示任务分配与结果合并 |
| Skills + MCP 连接器 | 固定工具 + Kwey/DayMind REST | 把 DayMind/Kwey 包装成 Skills/MCP；接 GitHub/Notion/日历等 |
| 定时/周期 + 远程派活 | 无调度器；无 IM 入口 | 增加 Jobs/Scheduler；接 IM/邮件/日历入口；任务结果回传 |
| 权限模式 | 工具体权限面板 | 增加策略模式（只读/工作区写/自动/危险全开）和规则 |
| 交付物 | 任务报告/输出文件 | 增加“交付物”概念：文档/表格/演示/图表 + 预览/导出 |

### 6.2 Trae

| 可借鉴 | Verbot 现状 | 建议 |
|---|---|---|
| IDE/Agent/SOLO 多模式 | 无 IDE/CLI；桌面工作台 | 若做开发场景，增加 IDE 插件/CLI；否则不要硬做 IDE |
| 计划确认 + DiffView + 预览/部署 | plan_review；无工作区 Diff/预览 | 增加文件快照/Diff/回滚；对代码/文档输出提供预览 |
| 自定义 Agent + 可被其他 Agent 调用 | Agent 配置 + 固定 supervisor | 引入 Agent 定义/团队/子 Agent 调用协议 |
| Rules（AGENTS.md/CLAUDE.md） | 无 | 做项目/用户规则文件 + 优先级 + @rule |
| MCP（stdio/SSE/HTTP） | 无 | 做 MCP Client，先 stdio + Streamable HTTP |
| 内置 Read/Edit/Terminal/Preview/Web | 文件/沙箱/Web 有，无 UI 编辑器/终端 | 选择“文档/任务”环境，而不是编码 IDE |

### 6.3 Qoder

| 可借鉴 | Verbot 现状 | 建议 |
|---|---|---|
| Repo Wiki + Memory + Rules + @Context | 只有 memory；无 repo wiki/rules/代码索引 | P0：工作区索引 + rules；P1：Repo Wiki/知识卡 |
| 五权限模式 + allow/ask/deny + 受保护路径 + hooks | 固定权限面板 + 代码级 guard | 做权限策略引擎；把现有 guard 变成规则 |
| 按消息 Checkpoint/Revert（本地文件） | 无文件快照/回滚 | 做每次工具写的文件快照 + 按轮回滚 + Diff |
| Agent Teams/Subagents | supervisor 固定 | 做子 Agent/团队协议与 UI |
| Cloud Agents + CLI + SDK | 无云/CLI/SDK | 先做本地 Jobs/API；云按定位决定 |
| Spec-driven | plan_review 但无 Spec 文档 | 增加计划/Spec 编辑器与拒绝/修改 |

### 6.4 Codex

| 可借鉴 | Verbot 现状 | 建议 |
|---|---|---|
| AGENTS.md | 无 | P0 项目规则文件 + 读取优先级 |
| Skills/Subagents | 固定工具/固定 supervisor | 做 Skills 包 + 子 Agent 协议 |
| Sandbox + Approvals + auto-review | Docker 沙箱 + 权限面板 | 增加 sandbox 模式/审批规则/自动审查记录 |
| Cloud 并行/长会话/上下文压缩 | 本地 async/checkpoint，无云/压缩 | 先做本地 compaction；云按定位 |
| computer/browser 验证 | 仅 web_scrape/search | 引入浏览器/电脑工具（高风险审批） |
| Agents API / SDK | 无 | 做 Verbot Agent API/SDK（任务提交、Session、Artifact） |

### 6.5 DeepSeek Harness

| 可借鉴 | Verbot 现状 | 建议 |
|---|---|---|
| 插件化 Runtime | 固定 ToolSpec | 做 Tool/Skill 插件接口 + 注册/发现 |
| append-only Session log + projection | Java tasks + checkpoint + WS 分散 | 引入统一事件日志/投影（任务/工具/审批/工件） |
| Jobs/Schedule/Worktree | 无调度/无 worktree | P1 做 Jobs/Scheduler/Worktree |
| Subagents/容量/独立上下文 | supervisor 固定 | 做子 Agent 树/容量/结果协议 |
| 审批 presets + sandbox 三模式 | 权限面板 + Docker | 做策略预设 + 沙箱模式 |
| OTel/token/session telemetry | health/usage | 接 OTel/成本看板 |
| Web UI/HTTP/Sidebar | Vue 工作台 | 保持；可加 HTTP/CLI 入口 |

---

## 7. 目标蓝图：Verbot 要“像他们”，应该像什么？

### 7.1 先做定位选择（关键）

| 定位 | 对标 | 需要的核心 | 风险 |
|---|---|---|---|
| **A. 个人/办公任务 Agent**（推荐） | WorkBuddy + Verbot 语音/桌宠 | 文件夹工作区、Office 交付、Skills/MCP、定时/远程、多 Agent | 办公套件工程量大；需文档/表格/演示管线 |
| **B. 编码 Agent** | Trae/Qoder/Codex | IDE/CLI、Repo Wiki、Rules、Worktree、Diff/Revert、Sandbox、Cloud | 赛道拥挤；Verbot 的语音/桌宠优势用不上 |
| **C. Agent Runtime/平台** | DeepSeek Harness | 插件、Session log、Jobs、Subagents、SDK、OTel | 工程量大；缺少成品场景 |
| **A + 共性内核**（建议） | WorkBuddy 的交付 + Codex/Qoder 的信任层 + DeepSeek 的 Runtime | 个人任务台 + 可验证执行 + 上下文/扩展 | 需要分阶段，不可一次全做 |

**建议**：Verbot 不克隆 IDE；做“**个人任务完成平台**”：以语音/桌宠/日程/知识库为入口，以任务闭环 + 上下文 + 可信执行 + MCP/Skills 为底座，办公/代码作为可插拔环境。

### 7.2 目标参考架构

```text
交互面：桌面工作台（聊天/任务卡/时间线/语音/桌宠）
        + CLI / HTTP API / IDE 插件（按场景）
        + IM/邮件/日历远程入口（P1）
────────────────────────────────────────────
任务与会话内核：append-only 事件日志 + 投影
        （消息/任务/步骤/工具调用/审批/工件/澄清/插话）
────────────────────────────────────────────
Agent Runtime：目标 → 澄清 → 计划/Spec → 审批
        → 执行（ReAct + 子 Agent 并行）→ 验证 → 修复 → 交付
────────────────────────────────────────────
上下文引擎：工作区索引/Repo Wiki + Rules/AGENTS.md
        + Memory（Global/Project/Session）+ Compaction + 检索
────────────────────────────────────────────
工具/连接器：Tool Schema + 权限策略 + Sandbox
        + MCP Client + Skills/Plugins + DayMind/Kwey/Office/浏览器
────────────────────────────────────────────
执行环境：本地工作区/Worktree + 文件快照/Diff/Revert
        + Docker/浏览器/电脑 + 可选云 Worker
────────────────────────────────────────────
质量/运维：写后校验 + 评测集 + OTel/token/成本 + 审计
```

### 7.3 任务闭环（Verbot 目标态）

```text
用户目标（文字/语音/文件/远程）
  → 意图与风险分级（只读/写入/外部副作用）
  → 必要澄清（≤3 问；可跳过给默认假设）
  → 计划/Spec（可编辑、可拒绝、可确认）
  → 工具执行（权限策略 + 沙箱 + 子 Agent）
  → 写后校验（只读探针回读；无证据不算完成）
  → 失败修复（重试/改计划/转人工；不假装成功）
  → 交付（文档/表格/代码/通知/语音）
  → 记忆/复盘（偏好、项目知识、评测样本）
```

### 7.4 路线图（按波次，不写虚假日期）

> 以下为工程优先级，不是承诺工期；每波先做可验证的最小闭环。

**Wave A · 可信任务闭环（P0，最高优先）**

1. **接线 verify/eval**：把 `verify.py` 接入 `execute_node`/任务收口；为写/外部工具注册只读探针；`decide_completion` 阻止假完成；把 `product_eval` 接到评测集。
2. **上下文工程**：项目/用户 Rules（AGENTS.md 兼容）+ 工作区索引/Repo Wiki（先索引文件/符号/关键文档）+ 会话 Compaction（摘要 + token 预算）+ Memory Global/Project 管理。
3. **权限策略**：把现有工具面板升级为模式 + allow/ask/deny + 受保护路径 + 钩子；MCP/子 Agent 也走同一策略。
4. **文件快照/Diff/回滚**：每次写工具记录快照；按轮次/检查点回滚；UI 提供工作区 Diff（不是 Outputs diff）。
5. **MCP Client**：stdio + Streamable HTTP；工具发现/调用/取消/权限；把 DayMind/Kwey 先包装成 Skills/Connector。
6. **统一事件日志/投影**：至少把任务/步骤/工具/审批/工件写入 append-only 事件表；WS/UI 只读投影。

**Wave B · 规模化任务（P1）**

1. **子 Agent/Agent Teams**：独立上下文、工具集、结果协议、容量/取消；UI 可视化团队与共享任务列表。
2. **Jobs/Scheduler**：用户定时/周期任务；后台任务可见/取消/恢复；结果回传语音/通知/IM。
3. **Worktree/环境隔离**：代码/文档工作区；每个任务独立 worktree/文件夹快照；清理策略。
4. **Browser/Computer use**：高风险审批 + 沙箱；用于验证/填表/网页操作。
5. **Office 交付管线**：docx/xlsx/pptx 模板与生成、图表、预览、导出；文件夹工作区。
6. **远程/CLI/API**：CLI 入口、HTTP API/Agent SDK、IM/邮件/日历派活。

**Wave C · 生态与护城河（P2）**

1. **SkillHub/插件市场**：技能包、版本、权限、签名/审核；与 MCP 连接器并列。
2. **云 Worker**：本地优先，云执行可选；长任务/多仓库/多设备。
3. **评测看板**：完成率/步数/返工/介入/假完成/token；模型/提示词/工具变更回归。
4. **OTel/成本/审计**：trace、token、成本、审批记录、数据留存。
5. **语音/桌宠深化**：语音任务确认、播报交付物、桌宠状态与任务/审批联动。
6. **多模型路由**：按任务复杂度/成本选择模型；与 D10 分级策略一致。

### 7.5 每波的可验收结果（建议）

| 波次 | 验收结果（不是功能清单） |
|---|---|
| A | 写操作 100% 有只读回读；假完成=0；规则/索引/压缩可被 Agent 使用；MCP 工具可发现/调用；文件可回滚；事件日志可回放 |
| B | 用户可配置团队并并行完成任务；定时/后台任务可运行/取消/恢复；Office 交付物可生成/预览；浏览器/电脑操作在审批下可用 |
| C | 技能/连接器可安装/升级/审计；云端长任务可用；评测看板可复算；语音/桌宠与任务闭环联动 |

---

## 8. 不建议做的事（避免走错）

1. **不要先做 IDE**：如果 Verbot 的定位是个人/办公助手，IDE 是另一个赛道；先做“文档/任务环境”更贴合语音/桌宠/日程优势。
2. **不要先做云**：本地可信执行（验证/权限/快照）没闭环前，云只会放大风险；先本地，后云。
3. **不要先做插件市场**：没有工具契约、权限策略、版本/签名，插件市场会变成供应链风险；先 MCP/Skills 契约。
4. **不要先做多 Agent 团队**：单 Agent 的完成判定/失败交付/上下文没做好，多 Agent 只会放大“假完成”和成本。
5. **不要把“工具返回 200”当完成**：这是 G3 已识别的最大产品风险；verify.py 接线是 P0。
6. **不要为了收敛/美观隐藏 stop/权限/失败**：参考各家的“显式状态/可追溯/失败可交付”；Verbot 已有基础，别破坏。
7. **不要造第二真源**：会话/任务/草稿/队列/审批各自应有唯一真源；事件日志可以作为统一投影源，但不要复制状态。

---

## 9. 需要用户裁决的关键问题

1. **主对标是谁**：WorkBuddy（办公交付）还是 Qoder/Codex（编码）还是 DeepSeek Harness（平台）？三者路线差异很大。
2. **目标用户**：个人知识工作者、开发者、企业团队，还是“语音个人助手”？
3. **本地优先还是云优先**：Verbot 现有本地安全/隐私是优势；云能带来长任务/多设备，但成本/合规不同。
4. **是否要做 IDE/CLI**：如果不做，编码场景就应通过 MCP/外部 IDE 连接；如果做，需要独立投入。
5. **Office 交付物优先级**：WorkBuddy 的护城河是 Word/Excel/PPT；Verbot 要不要做文档/表格/演示管线？
6. **DayMind/Kwey 的定位**：是 Verbot 的“一等公民连接器”，还是外部插件？这决定 Skills/MCP 设计。
7. **验证/评测投入**：是否接受“没有写后验证就不算完成”的硬门禁？这会降低“看起来完成”的速度，但提升可信度。
8. **多 Agent/定时任务**：是否需要用户可配置团队、周期任务、远程派活？这决定 Wave B 的范围。

---

## 10. 参考来源

> 访问日期：2026-11-22。官方来源优先；部分页面为 JS 渲染/403，标注「官方摘要/抓取受限」。

### WorkBuddy / 腾讯

- WorkBuddy 官方产品页（中文）：https://www.workbuddy.cn/
- WorkBuddy 官方产品页（英文）：https://www.workbuddy.ai/
- WorkBuddy 官方文档概览：https://www.workbuddy.ai/docs/workbuddy/Overview
- WorkBuddy 企业版文档入口：https://www.workbuddy.cn/docs/enterprise/
- CodeBuddy Code Agent Teams（WorkBuddy 同族 CLI；官方文档）：https://www.workbuddy.ai/docs/cli/agent-teams
- CodeBuddy `.codebuddy` 目录/记忆/rules/skills/MCP（官方文档）：https://www.workbuddy.ai/docs/cli/codebuddy-dir
- 官方 MCP 文档（CodeBuddy CLI）：https://www.workbuddy.ai/docs/cli/mcp
- 腾讯云 TechPedia：WorkBuddy SkillHub 与 Skills 指南（第三方/官方云文档）：https://www.tencentcloud.com/techpedia/146492
- 第三方实战指南（Skills/MCP/记忆/多任务）：https://news.qiniu.com/archives/1786500985404

### Trae / 字节

- Trae 官方文档：https://docs.trae.ai/
- 自定义 Agent：https://docs.trae.ai/ide/agent
- SOLO mode：https://docs.trae.ai/ide/solo-mode
- Rules：https://docs.trae.ai/ide/rules
- MCP 概览：https://docs.trae.ai/ide/model-context-protocol
- 在 Agent 中使用 MCP：https://docs.trae.ai/ide/use-mcp-servers-in-agents
- 添加 MCP Server：https://docs.trae.ai/ide/add-mcp-servers
- Trae 产品页 / TraeWork：https://www.trae.ai/ 、https://www.trae.ai/work

### Qoder / 阿里

- Qoder 官方文档：https://docs.qoder.com/
- Agent Mode（Quest 文档）：https://docs.qoder.com/user-guide/quest/agent-mode
- Quest 退役说明：https://docs.qoder.com/user-guide/quest/overview
- Memory：https://docs.qoder.cn/qoder/memory.md
- Repo Wiki：https://docs.qoder.cn/qoder/repo-wiki.md
- Rules：https://docs.qoder.cn/user-guide/rules.md
- Context / @Mention：https://docs.qoder.cn/user-guide/context.md
- CLI Permissions：https://docs.qoder.cn/cli/permissions.md
- CLI Checkpoint/Revert：https://docs.qoder.cn/cli/sdk/checkpoint.md
- Cloud Agents：https://docs.qoder.cn/cloud-agents/overview.md
- Custom Agent Teams：https://docs.qoder.cn/qoder/custom-agent-teams.md
- CLI 概览：https://docs.qoder.cn/cli/overview.md

### Codex / OpenAI

- Codex 产品页：https://openai.com/codex/
- Codex GitHub：https://github.com/openai/codex
- AGENTS.md 开放格式：https://agents.md/
- Agents API 发布说明：https://openai.com/index/introducing-the-agents-api/
- Agents API 文档（抓取受限）：https://developers.openai.com/api/docs/guides/agents-api/overview
- Sandbox 文档（官方摘要）：https://learn.chatgpt.com/docs/sandboxing
- Subagents（官方摘要）：https://learn.chatgpt.com/docs/agent-configuration/subagents
- Build Skills（官方摘要）：https://learn.chatgpt.com/docs/build-skills
- Codex Cloud（官方摘要）：https://learn.chatgpt.com/docs/cloud

### DeepSeek Harness

- 官方产品页：https://www.deepseek.com/harness/
- GitHub 仓库：https://github.com/deepseek-ai/deepseek-harness
- 官方文档站：https://deepseek-harness.github.io/deepseek-harness/
- 官方子系统文档（GitHub raw，master）：
  - architecture: `docs/architecture.md`
  - tools: `docs/subsystems/tools.md`
  - subagent: `docs/subsystems/subagent.md`
  - session: `docs/subsystems/session.md`
  - approval: `docs/subsystems/approval.md`
  - sandbox: `docs/subsystems/sandbox.md`
  - mcp: `docs/subsystems/mcp.md`
  - skills: `docs/subsystems/skills.md`
  - jobs: `docs/subsystems/jobs.md`
  - schedule: `docs/subsystems/schedule.md`
  - plan: `docs/subsystems/plan.md`
  - worktrees: `docs/subsystems/worktrees.md`
- 第三方解读（用于交叉验证，不替代官方）：DataCamp、DeepInfra、MindStudio 等公开文章。

### Verbot 代码/文档证据

- `ai-python/app/core/orchestrator.py`：任务图、clarify、steer、supervisor、TaskScheduler、权限、工具循环
- `ai-python/app/core/clarify.py` / `clarify_evaluator.py`：clarify
- `ai-python/app/core/steer.py`：steer
- `ai-python/app/core/verify.py` / `product_eval.py`（工作树未跟踪）：写后校验/评测纯核心
- `ai-python/app/tools/registry.py`：20 个工具
- `ai-python/app/tools/kwey_tools.py` / `daymind_tools.py`：外部产品连接器
- `ai-python/app/core/memory.py`：四象限记忆
- `ai-python/app/core/effects.py`：Effect 队列租约/恢复
- `frontend/src/stores/sessionCards.ts`、`messageQueue.ts`、`clarify.ts`
- `frontend/src/components/workbench/TaskCard.vue`、`TaskDrawer.vue`、`ClarifyCard.vue`、`QueueBar.vue`
- `frontend/src/composables/useTurnNav.ts`、`useStreamFollow.ts`
- `frontend/src/views/Dashboard.vue`、`components/workbench/ComposerBar.vue`
- `contracts/ws/events.md`、`contracts/openapi/java-api.yaml`
- `doc/电子规划/se/G3-产品验收清单.md`、`report/SE-VERIFY-EVAL-报告.md`、`design/SE-3-输入框两态.md`
- 当前 HEAD：`6622065`（审计时间 2026-11-22）

---

## 11. 一句话收束

**Verbot 已经具备“任务 Agent”的骨架和差异化入口（语音/桌宠/日程/知识库），现在缺的是 WorkBuddy 的交付管线、Trae/Qoder/Codex 的环境与上下文、DeepSeek Harness 的 Runtime 与可验证性。先把“可信完成”做实，再谈像谁。**