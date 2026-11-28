# A1 竞品能力基线报告（2026-11-27）

- 报告人：A1 竞品调研员
- 审计日：2026-11-27
- 被审对象：Verbot（只读核查，用于对标）
- 调研对象：WorkBuddy、Trae、ZCode（智谱）、DeepSeek Harness + Open Interpreter、Manus、Claude Code、OpenAI Codex
- 报告性质：**外部能力基线**，不是 L1 契约、不是 L2 真源。所有外部能力均以 2026-11-27 当日可访问的官方页面/官方仓库为准；未能打开或未检索到的，显式写"未找到公开资料"。
- 与上一份内部报告的关系：`doc/电子规划/agent-systems-deep-dive-2026-11-22.md`（下称"1122 报告"）是起点；本报告逐条复核其关键外部断言（见 §1.3），并补齐 ZCode / Manus / Claude Code。

---

## 0. 结论摘要（先看这 10 条）

1. **七家的收敛点已从"会规划"变成"受控执行 + 可验证交付 + 可扩展外壳"**：规划确认、工具 schema、权限模式、沙箱、审计、定时任务、Skills、MCP 已成标配；差异在"谁把哪一层做成了产品"。
2. **WorkBuddy 是"办公交付 + 电脑操控"的天花板**。2026-11-20 上线电脑操控（识别桌面应用界面并点击/输入/滚动，无需目标软件有 API），右侧栏内置浏览器（Agent 可点击/输入/滚动/读 DOM，也可通过扩展控制外部 Chrome）与终端，两者叠加后 Verbot 在"能操作什么"上落后一个量级。来源：<https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Right-Sidebar>、<https://original.ifeng.com/c/8yDF3Mhunqm>。
3. **WorkBuddy 的"专家团"是用户可配置多 Agent**：官方原文"团长会自动拆解、分配给最合适的团员并行执行，最后整合交付"，团员有独立人设与工具链；配合"一个 Skill 可被多个 Agent 复用"形成"角色×能力"二维扩展。Verbot 的 supervisor 是固定 manager/worker，不是用户可组合团队。来源：<https://www.workbuddy.cn/docs/workbuddymini/features/Expert>、<https://www.workbuddy.cn/docs/enterprise/225463745197285376>。
4. **Trae 在 2026-10-09 已完成一次重要产品合并**：TraeCode + TraeWork 合并为 "all-new TRAE"，形态是 **Agent Mode + IDE Mode**，覆盖 desktop/web/mobile。1122 报告"Trae = IDE 内的 Agent / SOLO"的描述**已过期**，必须改为"Agent 模式（含多 Agent 编排）+ IDE 模式 + Plan/Spec/Goal 三工作流"。来源：<https://docs.trae.ai/>、<https://baike.baidu.com/en/item/TRAE/6691808>。
5. **Trae 的 Plan/Spec/Goal 是三种"可交付的计划形态"**：Plan 在 `.trae/documents/` 落规划文档、Spec 在 `.trae/specs/` 落 `spec.md`+`tasks.md`+`checklist.md`、Goal 是多轮自主直到满足完成条件。Verbot 只有 plan_review（确认/不确认），没有 Spec 产物、没有 checklist 作为验收契约。来源：<https://docs.trae.cn/ide_built-in-workflows>。
6. **ZCode 是本轮最值得抄结构的一家**：官方定位 ADE（Agentic Development Environment），四档权限（计划/变更前确认/自主/完全访问）、Goal Mode 用"文件/测试等具体证据"判定完成、Subagents 隔离上下文、动态 workflow（Agent 写编排脚本调度并行子 Agent 并交叉验证）、四类项目记忆、7 类 Hooks。来源：<https://zcode.z.ai/cn/docs/agent-framework>、<https://zcode.z.ai/cn/docs/goal>、<https://zcode.z.ai/cn/docs/workflow>、<https://zcode.z.ai/cn/docs/memory>、<https://zcode.z.ai/cn/docs/hooks>。
7. **DeepSeek Harness 的"model-visible means logged"是目前最硬的会话真源原则**：append-only SessionEvent 日志是唯一真源，模型历史由日志投影；审批四态 fail-closed（`allowed-once/rejected/cancelled/unavailable`），`never` 策略在服务内拦截、晚注册的 answerer 也无法绕过。这不是"最佳实践文章"，是可核对的源码级文档。来源：<https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md>、`docs/subsystems/approval.md`。
8. **Open Interpreter 已变成 Rust 版 Codex 分支 + "harness 模拟器"**：`/harness` 可切换 native / claude-code / claude-code-bare / zcode / kimi-code / kimi-cli / qwen-code / deepseek-tui / swe-agent / minimal。这证明**"harness（系统提示 + 工具 schema + 消息转换 + 路由）本身就是可复用资产"**，而不是某家产品的私有实现。来源：<https://github.com/OpenInterpreter/open-interpreter>、<https://www.openinterpreter.com/docs/terminal/harness>。
9. **Manus 的 6 条上下文工程经验仍是"记忆/上下文"章的最佳教材**：KV-cache 命中率优先（缓存 $0.30/MTok vs 未缓存 $3/MTok）、mask 而非删除工具、文件系统当外部记忆、todo.md 复诵目标、保留错误轨迹、避免 few-shot 节律化。Verbot 目前一条都没有显式实现。来源：<https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus>。
10. **Verbot 不是全面落后**：plan/goal 双模式、clarify 评估器、steer/outbox、Effect 租约、canonical event store（`task_events` + `task_event_streams`）在 2026-11-22 之后已明显补齐，1122 报告的"缺失清单"有多项**已经过期**（详见 §8）。真正落后的是：**浏览器/电脑操作、用户可配置多 Agent、定时任务、Hooks、Spec 产物、上下文压缩/KV-cache 策略**。

---

## 1. 方法与证据等级

### 1.1 实际使用的手段

| 手段 | 具体做法 |
|---|---|
| 联网检索 | WebSearch 关键词见 §1.4；优先中文官方站（workbuddy.cn / docs.trae.cn / zcode.z.ai），其次英文官方站 |
| 页面抓取 | WebFetch 抓官方文档正文；对 JS 渲染导致正文缺失的页面，改用 `curl` 抓 raw README / raw docs（GitHub raw） |
| 源码级取证 | DeepSeek Harness：`curl` 下载 `docs/architecture.md`、`docs/subsystems/{tools,approval,sandbox,session,subagent}.md` 到 `.run/audit-2026-11-27/A1/`，逐段阅读；Open Interpreter：下载 `README.md` 与经典 Python 版 `interpreter/core/core.py` |
| 交叉验证 | 官方文档 × 官方仓库 × 产品发布新闻/百科 × 社区问答（Trae 论坛、知乎）四方对照；冲突时以官方为准并标注 |
| 仓库只读核查 | Verbot：`grep`/`sed` 只读 `ai-python/app/{core,tools,safety,mcp,workspace}`、`frontend/src`、`backend-java/.../event`；未运行、未改任何文件 |
| 未做 | 未购买/登录任何外部产品，未真机试用；因此"实际体验/性能"层面一律标 ❓ |

### 1.2 证据等级

| 标记 | 含义 |
|---|---|
| ✅ | 官方文档/官方仓库明确，可给出 URL |
| ◐ | 官方只给片段、或需二手源补齐、或能力存在但边界未说明 |
| ❓ | 未找到公开资料 / 页面 403 / 需真机验证 |
| 🅥 | Verbot 仓库文件:行号证据 |

### 1.3 对 1122 报告关键外部断言的逐条复核

| # | 1122 报告断言 | 复核结论 | 证据 |
|---|---|---|---|
| 1 | WorkBuddy 面向职场角色、一句话交付多模态结果、本地文件夹工作区 | ✅ 成立 | <https://www.workbuddy.ai/docs/zh/workbuddy/Overview> |
| 2 | WorkBuddy 20+ 预置 Skill、一个 Skill 可绑定多个 Agent | ✅ 成立（20+ 由官方发布新闻与腾讯云文章佐证；"一个 Skill 可被多个 Agent 复用"为官方文档原文） | <https://finance.sina.com.cn/tech/shenji/2026-03-09/doc-inhqknrq6995105.shtml>、<https://www.workbuddy.cn/docs/enterprise/225463745197285376> |
| 3 | WorkBuddy 定时/周期任务、消息应用远程派活 | ✅ 成立（Automation 支持间隔/单次/每日/每周/双周/每月/每年；无 cron 表述） | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Automation-Guide> |
| 4 | WorkBuddy 多 Agent 并行 | ✅ 成立，且原文更强："团长自动拆解、分配、并行执行、整合交付" | <https://www.workbuddy.cn/docs/workbuddymini/features/Expert> |
| 5 | WorkBuddy 权限模式：高风险暂停确认；企业版凭证/连接器 | ✅ 成立（两档：默认权限 / 完全访问；安全中心 + 审计中心） | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Permission-Modes> |
| 6 | 同族 CodeBuddy Code 有 Agent Teams（共享任务列表、独立上下文、spawn 权限、project>user>plugin） | ✅ 成立（官方 CLI 文档确认 team-lead、shared task list、independent context window；配置在 `~/.codebuddy/teams/{team}/config.json`） | <https://www.codebuddy.cn/docs/cli/agent-teams> |
| 7 | Trae 定位"IDE 内的 Agent / SOLO" | ❌ **已过期**。2026-10-09 起 TraeCode 与 TraeWork 合并为 all-new TRAE，双模式 Agent/IDE，三端 | <https://docs.trae.ai/>、<https://baike.baidu.com/en/item/TRAE/6691808> |
| 8 | Trae 自定义 Agent 可勾选"可被其他 Agent 调用" | ◐ 方向成立，但 2026-11 官方措辞变为"主 Agent 会主动调用工具、MCP Server 或子智能体" | <https://docs.trae.ai/ide/agent-overview?_lang=zh> |
| 9 | Trae MCP 支持 stdio/SSE/Streamable HTTP，内置 Agent 自动获得全部 MCP | ✅ 传输层成立（三种）；"内置 Agent 自动获得"本次未复核到原文，标 ◐ | <https://docs.trae.cn/ide_model-context-protocol> |
| 10 | Trae Rules：全局/项目、Always/globs/description/@Rule、@Rule 优先级最高、可导入 AGENTS.md | ✅ 成立（`~/.trae-cn/user_rules`、`.trae/rules/`、四种生效方式、Settings>Rules 勾选 AGENTS.md） | <https://docs.trae.cn/ide_rules> |
| 11 | DeepSeek Harness：Everything is a plugin、PTC runtime、审批 ask/never、沙箱三模式、session append-only、Jobs/Schedule/Worktree、OTel | ✅ 全部成立，且为**源码级文档**（本报告 §5 直接引用原文） | `docs/architecture.md`、`docs/subsystems/{tools,approval,sandbox}.md`（GitHub raw） |
| 12 | DeepSeek Harness 计划模式用 `exit_plan_mode` 提交 Markdown 计划 | ◐ 未在本次抓取的 architecture/tools/approval/sandbox 四篇中出现；plan 子系统文档本次未取到，标"未复核" | — |
| 13 | Codex：AGENTS.md、Skills、Subagents、Sandbox+Approvals、Cloud、Agents API、context compaction | ◐ 仓库 README 已极简（只讲安装），`docs/sandbox.md` 等已退化为指向 `developers.openai.com/codex/security` 的一行链接，而该页 403 | <https://github.com/openai/codex>、https://developers.openai.com/codex/security（403） |
| 14 | Codex 官方生态 60k+ 开源项目采用 AGENTS.md | ❓ 本次未复核到该数字，不作为结论使用 | — |
| 15 | Qoder（阿里）相关段落 | 本轮任务不要求复核 Qoder，未复核；保留 1122 报告原结论 | — |

### 1.4 搜索关键词（可复现）

`WorkBuddy 腾讯 AI Agent 官方文档 Skills` / `WorkBuddy 记忆 用户画像 会话记忆 项目记忆` / `WorkBuddy 浏览器 桌面控制 电脑操作` / `WorkBuddy 多Agent 并行 专家团` / `WorkBuddy 权限 安全 沙箱` / `WorkBuddy 自动化 定时任务` / `Trae SOLO Builder 多Agent` / `Trae MCP stdio SSE Streamable HTTP` / `TRAE Agent mode multiple agents 2026` / `Trae 上下文 代码库索引 上下文压缩` / `ZCode 智谱 Coding Agent` / `ZCode 沙箱 权限 模式` / `DeepSeek agent harness github` / `Open Interpreter github architecture` / `Manus context engineering KV-cache` / `Manus Wide Research 官方` / `Codex CLI sandbox approval policy`。

---

## 2. WorkBuddy（腾讯）— 办公交付 + 电脑操控型桌面 Agent

### 2.1 架构概览（文字示意图）

```
┌ 入口层 ────────────────────────────────────────────────────────────┐
│ 桌面 App（主）  │  移动 App（远程/云双模式）  │  Slack/Telegram/Discord │
│  定时任务（Automation，无人在场）                                   │
└───────────────┬────────────────────────────────────────────────────┘
                │ 选一个本地文件夹 = 工作区（workspace 即权限边界）
┌ 编排层 ───────▼────────────────────────────────────────────────────┐
│ 主 Agent ──(技能匹配/专家匹配)──> 专家团（团长 + 团员并行 + 整合）    │
│   ├ 任务列表（进行中/已完成/失败，可批量删除/归档）                  │
│   └ 子任务产物落到工作区 / 资料库                                   │
└───────────────┬────────────────────────────────────────────────────┘
┌ 能力层 ───────▼────────────────────────────────────────────────────┐
│ Skills(文件夹+SKILL.md) │ Connectors(MCP+CLI) │ Experts(人设+方法+工具)│
│ 内置浏览器(点击/输入/滚动/读DOM) │ 终端 │ 电脑操控(无障碍+录屏)       │
│ Office 读写(Word/Excel/PPT/PDF/Markdown) │ 资料库(RAG)              │
└───────────────┬────────────────────────────────────────────────────┘
┌ 治理层 ───────▼────────────────────────────────────────────────────┐
│ 安全沙箱（命令先过沙箱） │ 两档权限（默认/完全访问）│ 安全中心        │
│ （文件/命令/网络策略）    │ 审计中心（记录每次拦截）│ 删除进回收站     │
│ 修改前自动备份            │ 技能上传安全检测（高危需人工确认）        │
└───────────────┬────────────────────────────────────────────────────┘
┌ 记忆层 ───────▼────────────────────────────────────────────────────┐
│ 用户画像记忆（夜间抽取，本地存储，可看可改可删）                     │
│ 项目记忆 CODEBUDDY.md（兼容 AGENTS.md）+ .codebuddy/{rules,agents,   │
│ skills,commands}（project > user 优先级）                           │
│ 会话上下文（单次任务内）                                            │
└────────────────────────────────────────────────────────────────────┘
```

证据：Overview <https://www.workbuddy.ai/docs/zh/workbuddy/Overview>；右侧栏 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Right-Sidebar>；项目配置 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Project>。

### 2.2 主循环（伪代码，依据公开文档重建，非官方源码）

> 说明：WorkBuddy 闭源，官方未公开 Agent 主循环实现。以下为**按文档行为重建**，仅用于对比结构。

```python
def workbuddy_turn(user_input, workspace, experts, skills, connectors):
    # 1) 上下文装配：项目记忆 + 用户画像 + 可用技能/专家/连接器 + 资料库 RAG
    ctx = load_project_memory(workspace)        # CODEBUDDY.md + .codebuddy/*
    ctx += load_user_profile_memory()           # 夜间抽取的画像
    ctx += select(skills, experts, connectors)  # 按描述匹配
    ctx += rag_library(user_input)

    # 2) 规划 + 分工
    plan = llm.plan(user_input, ctx)
    if needs_team(plan):
        team = expert_team_lead.decompose(plan)      # 团长拆解
        results = parallel_run(team.members, ctx)    # 团员并行，各有工具链
        plan = team_lead.integrate(results)
    else:
        plan = single_agent.execute(plan)

    # 3) 执行：每个动作先过沙箱/权限
    for step in plan.steps:
        decision = sandbox.decide(step)              # 工作区内可直接执行
        if decision.requires_confirm:                # 越界/删除/脚本/网络
            if not await user.confirm(step): continue
        result = dispatch(step)                      # 技能 / 连接器 / 浏览器 / 终端 / 电脑操控
        task_list.update(step, result)
        if step_failed(result):
            ui.mark_failed(step)                     # 红点标记，不吞错

    # 4) 交付 + 落盘
    deliver(plan.artifacts)                          # Word/Excel/PPT/PDF/MD/图表
    if scheduled: notify(desktop | mobile_push | wecom_bot)
    return artifacts
```

行为依据：任务状态"进行中/已完成/失败 + 红点" <https://www.workbuddy.cn/docs/workbuddy/Task-Management>；失败红标与推送 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Automation-Guide>；专家团拆解/并行/整合 <https://www.workbuddy.cn/docs/workbuddymini/features/Expert>。

### 2.3 工具体系

| 项 | 事实 | 证据 |
|---|---|---|
| 注册单位 | **Skill = 一个文件夹 + `SKILL.md`**（脚本 + 工作流 + 资源），可来自内置/市场/自建/上传包 | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market> |
| 调用方式 | 对话中直接调用；可启停（启停状态跨设备同步，**仅对新会话完全生效**） | 同上 |
| 作用域 | 用户配置目录（全局）或项目文件夹（局部） | <https://www.workbuddy.ai/docs/zh/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills> |
| 供应链 | 上传技能先过安全检测：**非高危自动安装，高危需人工确认** | 同上 |
| 连接器 | Connector = "MCP + CLI" 或 "Skill + CLI"；QQ邮箱/腾讯文档/乐享/会议/TAPD/网盘；按连接器授权，OAuth token 安全存储；不主动抓取数据 | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Connector> |
| 内置工具面 | 浏览器（打开 URL、截图、设备工具栏、Agent 点击/输入/滚动/读 DOM、可经扩展控 Chrome）、终端（多标签并发）、文件预览、变更（changes） | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Right-Sidebar> |
| 电脑操控 | 通过"辅助功能 + 屏幕录制"权限，识别桌面应用界面并点击/输入/滚动；**目标软件无需 API/连接器/网页版**（2026-11-20 上线） | <https://original.ifeng.com/c/8yDF3Mhunqm>、<https://m.sohu.com/a/1104742414_122066678> |
| 可见性 | Skill 一个可被多个 Agent 复用，是"Agent 能力的主要来源" | <https://www.workbuddy.cn/docs/enterprise/225463745197285376> |

**未找到公开资料**：Skill 的 frontmatter 字段清单、工具 JSON Schema、工具注册 API（官方没有开发者级文档）。

### 2.4 记忆与上下文

| 层 | 机制 | 证据 |
|---|---|---|
| 用户画像记忆 | 从会话历史抽取"事实/偏好/人际/近期跟进"，**每晚更新**；本地存储、仅本人可见；可查看摘要、对话式修改、设置里删除；可导入其他 AI 的习惯；**不消耗积分** | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Memory> |
| 项目记忆 | `CODEBUDDY.md` 作为项目级记忆文件（架构/约定/常用命令）；兼容 `AGENTS.md`、`.codebuddy/CODEBUDDY.md`、用户级配置 | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Project> |
| 项目配置 | `.codebuddy/{rules,agents,skills,commands}`；任务创建时自动注入项目指令/连接器/专家/技能/资料库；RAG 格式化资料库 | 同上 |
| 优先级 | **项目级 > 用户级**；同名冲突项目优先；项目之间隔离；个人连接器票据留在本地 | 同上 |
| 会话上下文 | 单次任务会话；定时任务**每次执行创建独立 Session** | <https://www.workbuddy.cn/docs/enterprise/225463773576941568> |
| 上下文压缩 | 未找到公开资料（官方文档未描述 compaction 策略） | — |

要点：WorkBuddy 的记忆是**"画像（跨会话、自动）+ 项目（文件、显式）+ 会话（临时）"三层**，且画像层是**用户可治理**的（可看可改可删），这是 Verbot 目前没有的产品化程度。

### 2.5 错误处理与降级

| 场景 | 行为 | 证据 |
|---|---|---|
| 网络中断 | **自动续跑**：恢复后接在原回复后继续，不新开一轮；用户可关闭自动继续 | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Error-Code> |
| 任务失败 | 任务列表红点标记；提供重试按钮 | <https://www.workbuddy.cn/docs/workbuddy/Task-Management>、Error-Code |
| 错误码 | 1001 → 切换模型；3002 → 检查网络；其余按提示重试/反馈 | 同上 |
| 无人值守 | 定时任务有频率、最长时长、并发上限；失败在列表标红 | Automation-Guide |
| 恢复语义 | 任务中断后可"继续处理现有任务，不必重开" | Task-Management |

**未找到公开资料**：工具级重试策略、指数退避、模型降级链的具体参数。

### 2.6 安全机制

| 机制 | 事实 | 证据 |
|---|---|---|
| 权限档位 | 两档：**默认权限**（以工作区为边界，越界/高风险暂停确认）/ **完全访问**（全局生效，不再逐次确认，风险自负） | <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Permission-Modes> |
| 高风险定义 | 写受保护路径、删除文件、执行脚本、网络访问需要确认 | 同上 |
| 沙箱 | 命令**先经安全沙箱判断，不直接与操作系统交互**；工作区内常规读写可直接执行 | <https://news.qq.com/rain/a/20260803A09ERC00> |
| 删除保护 | 删除进回收站；修改前自动备份 | Permission-Modes |
| 策略中心 | 安全中心管理文件/命令/网络策略；**审计中心记录所有拦截** | Permission-Modes |
| 数据面 | 画像本地存储、不分享第三方；企业版有凭证/连接器管理 | Memory、<https://www.tencentcloud.com/techpedia/144768?lang=zh> |

评价：**"两档权限 + 安全中心 + 审计中心 + 备份/回收站"是面向非技术用户的最优解**——用户不需要理解 allow/ask/deny 规则，只需要理解"工作区内/外"。

### 2.7 值得抄的 3 个 + 劝退的 1 个

**值得抄：**

1. **工作区即权限边界 + 两档模式**。把"权限"简化成"文件夹内自由、文件夹外确认"，比 Verbot 现在的 mode+规则+路径三层叠加更易懂；Verbot 已有 `permission_policy` 四模式 🅥`ai-python/app/safety/permission_policy.py:39-46`，但前端只在团队任务抽屉里暴露，普通用户无感（🅥`frontend/src/components/workbench/TaskDrawer.vue:1062`）。
2. **"改前备份 + 删除进回收站"**。比"快照回滚"更朴素但更有效：用户不需要理解 checkpoint，只需要知道"文件能找回来"。Verbot 已有 SnapshotManager（🅥`ai-python/app/core/orchestrator.py:2844-2893`），但默认关闭且无 UI 入口。
3. **画像记忆的用户治理面**：可看摘要、对话式修改、删除生效范围说明（"删除停止未来使用，但不撤回过去输出"）。这句话本身就是产品设计——它把记忆的边界讲清楚了。

**劝退：**

- **"完全访问权限"全局生效且不再逐次确认**。这是把安全责任整体转移给用户；对企业/办公场景（可能触及生产数据）是高风险默认值。Verbot 的 `DANGER_FULL_ACCESS` 至少还保留 `min_mode` 与子 run 降级（🅥`permission_policy.py:70+`、`orchestrator.py:6846`），应坚持"永不隐式启用 danger"，不要学这档的"全局静默"。

---

## 3. Trae（字节）— Agent Mode + IDE Mode 的双面开发平台

### 3.1 架构概览（文字示意图）

```
┌ 产品面（2026-10-09 起合并）────────────────────────────────────────┐
│  Agent Mode（想法→交付，可编排多 Agent） │ IDE Mode（深度编码）      │
│  三端：desktop / web / mobile                                      │
└──────────────┬─────────────────────────────────────────────────────┘
┌ 工作流层 ─────▼─────────────────────────────────────────────────────┐
│ Chat（问答） │ Agent（计划→确认→逐步执行） │ Plan │ Spec │ Goal      │
│  Plan  → .trae/documents/ 规划文档（确认后执行）                    │
│  Spec  → .trae/specs/{spec.md, tasks.md, checklist.md}             │
│  Goal  → 多轮自主执行，自评进度直到满足完成条件                     │
└──────────────┬─────────────────────────────────────────────────────┘
┌ 上下文层 ─────▼─────────────────────────────────────────────────────┐
│ Rules（~/.trae-cn/user_rules + .trae/rules，4 种生效方式）          │
│ 代码库索引（自动/手动重建，可忽略敏感文件） │ 上下文压缩            │
│ @file/@folder/@rule/@docs │ AGENTS.md（Settings 勾选后进上下文）    │
└──────────────┬─────────────────────────────────────────────────────┘
┌ 执行层 ───────▼─────────────────────────────────────────────────────┐
│ 内置工具：Read / Edit / Terminal / Preview / Web search             │
│ 自定义 Agent（Prompt + 工具集 + MCP）│ 子智能体（主 Agent 主动调用） │
│ MCP Client：stdio / SSE / Streamable HTTP                          │
│ DiffView 变更视图 │ Vercel 部署 │ Supabase 后端                     │
└────────────────────────────────────────────────────────────────────┘
```

证据：合并公告 <https://docs.trae.ai/>；内置工作流 <https://docs.trae.cn/ide_built-in-workflows>；Agent 概览 <https://docs.trae.ai/ide/agent-overview?_lang=zh>；Rules <https://docs.trae.cn/ide_rules>；MCP <https://docs.trae.cn/ide_model-context-protocol>。

### 3.2 主循环（伪代码，依据官方工作流文档重建）

```python
def trae_turn(user_input, workflow):        # workflow ∈ {chat, agent, plan, spec, goal}
    ctx = assemble(
        rules=load_rules(user_rules, project_rules, at_rule),   # @Rule 优先级最高
        index=codebase_index.query(user_input),                 # 代码库索引
        files=parse_at_mentions(user_input),                    # @file/@folder
        agents_md=settings.include_agents_md,
    )

    if workflow == "plan":
        doc = llm.write_plan(ctx)                  # 写入 .trae/documents/
        if not user.confirm(doc): return revise(doc)
        steps = doc.steps
    elif workflow == "spec":
        spec = llm.write_spec(ctx)                 # spec.md / tasks.md / checklist.md
        if not user.confirm(spec): return revise(spec)
        steps = spec.tasks
    elif workflow == "goal":
        goal = llm.define_goal_and_done_criteria(ctx)
        while not self_eval_satisfied(goal):       # 多轮自主，自评进度
            step = llm.next_step(goal, history)
            run(step)
            if budget_exhausted(): break
        return deliver(goal)
    else:
        steps = llm.plan(ctx)                      # Agent 模式：先给可执行计划

    for step in steps:
        tool = llm.choose_tool(step)               # 内置工具 / MCP / 子智能体
        result = call(tool, approval=policy(tool)) # 权限审批
        if result.failed:
            llm.observe_error(result)              # 错误进上下文，再决定重试/改计划
        if context.too_long:
            compact_context()                      # 仅内置 Agent 支持
    show_diff(view="DiffView")                     # 变更逐文件/逐行展示
```

依据：Plan/Spec/Goal 的行为与落盘路径 <https://docs.trae.cn/ide_built-in-workflows>；上下文压缩"超出窗口自动触发、也可手动，仅内置 Agent" <https://docs.trae.cn/ide_context-compaction>；子智能体调用 <https://docs.trae.ai/ide/agent-overview?_lang=zh>。

### 3.3 工具体系

| 项 | 事实 | 证据 |
|---|---|---|
| 内置 Agent | Chat（问答）、Agent（需求拆解→方案→编码→重构→修 bug，**先给可执行计划，确认后逐步执行**） | <https://docs.trae.ai/ide/agent-overview?_lang=zh> |
| 自定义 Agent | 配置 Prompt + 工具集 + MCP；可一键导入/分享 | 同上、<https://docs.trae.ai/ide/agent> |
| 子智能体 | 官方原文：主 Agent 面对复杂任务会"主动调用工具、MCP Server 或**子智能体**来处理具体模块" | 同上 |
| MCP | Agent 作为 MCP Client；**stdio / SSE / Streamable HTTP** 三种传输；需手动添加，再在自定义 Agent 中选用；官方声明不审核第三方 Server | <https://docs.trae.cn/ide_model-context-protocol> |
| 环境工具 | Read/Edit/Terminal/Preview/Web search（1122 报告口径，2026-11 仍适用） | <https://docs.trae.ai/ide/agent> |
| 权限 | 文档存在 "Permission Approval" 章节，但本次抓取未取得细则 | ❓（导航可见，正文未取到） |

**未找到公开资料**：工具 JSON Schema 定义方式、工具注册 API、MCP 工具级审批粒度。

### 3.4 记忆与上下文

| 项 | 事实 | 证据 |
|---|---|---|
| Rules 位置 | 全局 `~/.trae-cn/user_rules`（Win: `%userprofile%/.trae-cn/user_rules`）；项目 `.trae/rules/` | <https://docs.trae.cn/ide_rules> |
| 生效方式 | ①`alwaysApply: true` ②glob 匹配 ③AI 按 description 判断 ④`@Rule` 手动；**@Rule 优先级最高** | 同上 |
| AGENTS.md | Settings > Rules 勾选"将 AGENTS.md 包含在上下文中"，读取仓库根部 agent 文件 | 同上 |
| 代码库索引 | 工作区索引，可开自动索引、可手动重建、可配置忽略文件保护敏感数据；供 @Folder 使用 | <https://docs.trae.cn/ide_codebase-indexing> |
| 上下文压缩 | 超出窗口自动触发或手动按钮；移除冗余、保留与当前任务相关的关键内容；**仅内置 Agent 支持** | <https://docs.trae.cn/ide_context-compaction> |
| 长期记忆 | 未找到公开资料（无 Global/Project Memory 文档） | — |

### 3.5 错误处理与降级

| 项 | 事实 | 证据 |
|---|---|---|
| 错误进上下文 | 工具失败结果进入对话，由模型观察后重试/改计划（与 Manus "keep the wrong stuff in" 同构） | 由 Agent 模式行为推断 ◐ |
| 上下文超限 | 自动 compaction；也可手动压缩 | <https://docs.trae.cn/ide_context-compaction> |
| 计划不通过 | 用户可拒绝/要求重写计划（Plan 文档确认环节） | <https://docs.trae.cn/ide_built-in-workflows> |
| 长任务 | Goal 工作流"多轮自主执行 + 自评进度"，避免一次性失败 | 同上 |
| 断点续跑/崩溃恢复 | 未找到公开资料 | — |

### 3.6 安全机制

| 项 | 事实 | 证据 |
|---|---|---|
| 权限审批 | 有 "Permission Approval" 文档章节，具体模式未取到 | ❓ |
| MCP 供应链 | 官方明确"不审查/不背书第三方 MCP Server"——责任在用户 | <https://docs.trae.cn/ide_model-context-protocol> |
| 敏感文件 | 代码库索引可配置忽略文件 | <https://docs.trae.cn/ide_codebase-indexing> |
| 沙箱 | 未找到公开资料（IDE 本地执行，无沙箱描述） | — |
| 审计 | 未找到公开资料 | — |

### 3.7 值得抄的 3 个 + 劝退的 1 个

**值得抄：**

1. **Spec 三件套 `spec.md / tasks.md / checklist.md`**。它把"计划"升级成"可验收的契约"：checklist 就是验收清单，Agent 完成后逐条对照。Verbot 的 plan_review 只有"确认/不确认"（🅥`ai-python/app/core/orchestrator.py:1230` await_confirmation 节点），可以低成本加一个 `checklist` 字段。
2. **`@Rule` 优先级最高 + 4 种生效方式**。这是"规则既可自动又可手动"的最简实现，比纯 glob 或纯 always 都灵活。
3. **Goal 工作流把"完成条件"显式化**：先定义 done criteria，再循环自评。这与 Verbot 的 `decide_completion`（🅥`ai-python/app/core/verify.py`）方向一致，但 Trae 把它做成了用户可选的工作流，而不是隐藏的校验。

**劝退：**

- **"官方不审核第三方 MCP Server"的免责式集成**。在个人 IDE 里可接受，在"能读写本地文件 + 执行命令"的助手里等于把供应链风险外包给用户。Verbot 若要接 MCP，必须保留工具级权限与来源标记（现有 `mcp__{server}__{tool}` 命名空间 🅥`ai-python/app/mcp/client.py:1-20` 已经是好基础）。

---

## 4. ZCode（智谱 / Z.ai）— 官方名称与定位

**名称核实**：官方名称为 **ZCode**，由 Z.ai（智谱）出品，官方自我描述为 **"Z.ai 官方 GLM-5.4 Agent Harness"**，产品形态是 **ADE（Agentic Development Environment）**。文档站：<https://zcode.z.ai/cn/docs/welcome>。与"智谱清言/CodeGeeX"不是同一产品线，**不要混称**。

### 4.1 架构概览（文字示意图）

```
┌ 交互面 ────────────────────────────────────────────────────────────┐
│ 桌面端工作台（任务/对话/文件/终端/浏览器/Git 状态同一上下文）        │
│ 远程开发 │ 远程控制 │ Bot Channel（IM 派活）│ 插件（含 MCP App UI） │
└──────────────┬─────────────────────────────────────────────────────┘
┌ Agent 内核 ───▼─────────────────────────────────────────────────────┐
│ ZCode Agent（自研，面向 Long Horizon Task）                         │
│  任务理解 → 模型调用(GLM-5.4) → 权限控制 → 文件引用(@) → 命令执行    │
│  → 变更审查(Diff) → 提交；关键上下文保持在同一条任务线上            │
│  Goal Mode：多轮自主，按"文件/测试等具体证据"判定完成               │
│  Workflow：Agent 写编排脚本 → 并行调度 Subagents → 交叉验证 → 聚合  │
└──────────────┬─────────────────────────────────────────────────────┘
┌ 能力层 ───────▼─────────────────────────────────────────────────────┐
│ Subagents（general-purpose / Explore / 自定义 Markdown 定义）        │
│ Skills(SKILL.md) │ Plugins │ MCP │ Slash Commands │ Hooks(7 类)    │
│ 内置浏览器 │ Computer Use（macOS 辅助功能+录屏；Win 免配置）        │
│ Worktree（并行任务隔离）│ 闲时任务 │ 定时自动化                      │
└──────────────┬─────────────────────────────────────────────────────┘
┌ 治理层 ───────▼─────────────────────────────────────────────────────┐
│ 四档：计划模式 / 变更前确认(默认) / 自主模式 / 完全访问             │
│ 完全访问需勾选"我已了解风险" │ 自主模式危险命令仍确认               │
│ 撤销：按轮恢复文件（保留对话），列出安全/不安全/忽略文件            │
│ 记忆：~/.zcode/cli/memories/projects/<project>/memory/ + MEMORY.md  │
└────────────────────────────────────────────────────────────────────┘
```

证据：welcome / agent-framework <https://zcode.z.ai/cn/docs/agent-framework>；safety-confirm <https://zcode.z.ai/cn/docs/safety-confirm>；workflow <https://zcode.z.ai/cn/docs/workflow>。

### 4.2 主循环（伪代码，依据官方文档重建）

```python
def zcode_turn(goal, mode):            # mode ∈ {plan, confirm, autonomous, full}
    ctx = task_line_context()          # 文件/终端/浏览器/Git 状态在同一任务线内保持
    ctx += memory_index("MEMORY.md")   # 项目记忆索引，新会话自动检索

    if mode == "plan":
        plan = llm.plan(goal)
        await user.approve(plan)       # 计划先出，确认后才编辑

    while not goal_satisfied(goal):    # Goal Mode：证据驱动
        step = llm.next_step(goal, ctx)
        for call in step.tool_calls:   # 多轮工具调用
            if risk(call) and mode != "full":
                await confirm(call)    # 变更前确认档：改文件/执行命令前确认
            out = execute(call)        # 文件 / 终端 / 浏览器 / MCP / Subagent
            if out.failed:
                ctx.append(out.error)  # 失败进上下文，模型自我修正
            evidence.append(out)       # 文件/测试结果 → 完成判定的证据
        if workflow_enabled(step):
            script = llm.write_orchestration_script(step)   # Agent 写编排脚本
            results = run_parallel_subagents(script)        # 并行子 Agent
            evidence += cross_verify(results)               # 交叉验证
            ctx += aggregate_staged(results)                # 分阶段聚合
        if evidence_satisfies(goal, evidence): break
        if limit_reached(): break
    review_diff()                      # Diff 审查后收口
```

依据：Goal Mode "round after round + concrete evidence (files or tests)" <https://zcode.z.ai/cn/docs/goal>；workflow "agent writes an orchestration script to schedule parallel sub-agents + cross-verification + staged aggregation" <https://zcode.z.ai/cn/docs/workflow>；四档模式 <https://zcode.z.ai/cn/docs/agents>。

### 4.3 工具体系

| 项 | 事实 | 证据 |
|---|---|---|
| Agent | ZCode Agent（自研默认）；Subagents：内置 general-purpose、Explore；自定义 Subagent 用 Markdown 定义，可指定工具权限与模型 | <https://zcode.z.ai/cn/docs/subagents> |
| 工具面 | 终端、浏览器、文件预览/编辑、MCP、Computer Use、Worktree | <https://zcode.z.ai/cn/docs/ADE-tools>、browser-use、computer-use |
| 浏览器 | 自然语言驱动：点击元素、填表单、截图、录制、视口调整；**网页文本只作上下文、不作指令**；按站点复用标签页；Chrome cookie 需手动导入 | <https://zcode.z.ai/cn/docs/browser-use> |
| Computer Use | 鼠标/键盘/看屏操作原生应用；macOS 需"辅助功能+屏幕录制"，Windows 免配置；不支持 Linux；锁屏不可用 | <https://zcode.z.ai/cn/docs/computer-use> |
| Skills | `SKILL.md` + YAML frontmatter（name/description）；用户级/项目级/插件注册；`$` 手动或按描述自动触发；可打包进插件上架市场 | <https://zcode.z.ai/cn/docs/skill> |
| MCP | 独立文档页（`/mcp-services`），支持 UI 插件（MCP App） | <https://zcode.z.ai/cn/docs/welcome>、changelog |
| Hooks | `SessionStart` / `UserPromptSubmit` / `PreToolUse` / `PermissionRequest` / `PostToolUse` / `PostToolUseFailure` / `Stop`；可注入上下文、阻断请求、改写工具入参；JSON 配置 + matcher；**exit 0 放行、exit 2 拒绝** | <https://zcode.z.ai/cn/docs/hooks> |
| Commands | `/goal /compact /init /workflow /plan /side /btw /reload`；自定义命令存 `~/.zcode/commands`，支持 `$1` 参数与 `` !`cmd` `` 动态注入 | <https://zcode.z.ai/cn/docs/commands> |

**未找到公开资料**：完整工具清单与每个工具的 JSON Schema（官方未公开 schema 定义方式）。

### 4.4 记忆与上下文

| 项 | 事实 | 证据 |
|---|---|---|
| 记忆类型 | 四类：**user / feedback / project / reference** | <https://zcode.z.ai/cn/docs/memory> |
| 存储 | 本地 Markdown：`~/.zcode/cli/memories/projects/<project>/memory/` | 同上 |
| 检索 | 新会话通过 `MEMORY.md` 索引自动检索；**按项目隔离，不跨项目共享** | 同上 |
| 任务线上下文 | 关键上下文保持在同一条任务线内，避免长任务状态丢失 | <https://zcode.z.ai/cn/docs/agent-framework> |
| 上下文压缩 | `/compact` 命令；无更多公开参数 | <https://zcode.z.ai/cn/docs/commands> |
| 撤销粒度 | 按轮；"对话+文件重置"回到执行前；"撤销"只恢复文件但保留对话，并列出安全/不安全/忽略文件；**不做 Git 回滚** | <https://zcode.z.ai/cn/docs/edit-history> |

### 4.5 错误处理与降级

| 项 | 事实 | 证据 |
|---|---|---|
| 工具失败 | `PostToolUseFailure` Hook 可介入；失败结果留在上下文供模型自我修正（与 Manus 同构） | <https://zcode.z.ai/cn/docs/hooks> |
| 完成判定 | **必须有具体证据（文件/测试）**，不是"工具返回成功" | <https://zcode.z.ai/cn/docs/goal> |
| 长任务 | 同一任务线保状态；任务分组/视图管理；支持"闲时任务"（off-peak 免费执行） | agent-framework、welcome |
| 配置服务不可用 | changelog 提到"配置服务不可用时，工作流…"（降级行为存在，细节未展开） | <https://zcode.z.ai/cn/changelog> |
| 崩溃恢复 | 未找到公开资料 | — |

### 4.6 安全机制

| 项 | 事实 | 证据 |
|---|---|---|
| 四档权限 | 计划 / 变更前确认（默认）/ 自主（仅风险时询问）/ 完全访问（需勾选风险声明） | <https://zcode.z.ai/cn/docs/safety-confirm> |
| 危险命令 | 自主模式下，危险命令执行前仍先征求确认（changelog 明确） | <https://zcode.z.ai/_next/changelog> |
| 撤销/回滚 | 按轮文件级撤销，安全/不安全/忽略分类展示 | <https://zcode.z.ai/cn/docs/edit-history> |
| 沙箱 | 3.18.2 版本"enhanced sandbox security"；**具体实现未公开** | <https://zcode.z.ai/cn/changelog> |
| 浏览器隔离 | 有数据隔离，Chrome cookie 需手动导入 | <https://zcode.z.ai/cn/docs/browser-use> |
| 审计 | 未找到公开的审计日志文档 | — |
| Hooks 作为治理点 | `PreToolUse` / `PermissionRequest` 可在工具执行前阻断（exit 2） | <https://zcode.z.ai/cn/docs/hooks> |

### 4.7 值得抄的 3 个 + 劝退的 1 个

**值得抄：**

1. **Goal Mode 的"证据判定完成"**：`evidence = 文件/测试结果`，而不是模型自称完成。这是对 Verbot 假完成风险的直接解法；Verbot 的 `verify.py` 已有 `unverified 不允许计入完成` 的原则（🅥`ai-python/app/core/verify.py:1-25`），但探针覆盖与"证据清单"产品化不足。
2. **动态 workflow：Agent 写编排脚本调度并行子 Agent + 交叉验证 + 分阶段聚合**。这是"多 Agent"最省接口的做法——不需要预定义 DAG，让模型生成编排代码。Verbot 的 supervisor 是固定批调度（🅥`orchestrator.py` `_run_supervisor_task`），可借鉴"脚本化编排"作为 P1 演进。
3. **Hooks 的 7 个事件 + exit 2 语义**。极低成本换来巨大的可治理性（企业可插入自己的合规检查）。Verbot 目前没有 hook 点。

**劝退：**

- **"撤销不做 Git 回滚、只按轮恢复文件"**。对代码仓库场景，这会在"部分文件被外部改动"时产生不一致；ZCode 自己也承认列出"不安全文件"。Verbot 面向文档/办公，做"文件级快照 + 冲突提示"就够，**不要**为了对标去实现半吊子 Git 回滚。

---

## 5. DeepSeek Harness（官方）+ Open Interpreter（极简 harness 代表）

### 5.0 为什么放在一起

DeepSeek Harness（`dsh`）代表**"插件化 Agent Runtime"**的工程上限；Open Interpreter 2026 年的 Rust 版代表**"harness 可移植"**的另一条路——它把 Claude Code / ZCode / Kimi / Qwen / DeepSeek / SWE-agent 的 harness 都模拟了一遍（`/harness` 切换）。两者共同证明：**Agent 的护城河不在模型调用，而在 harness（系统提示 + 工具 schema + 消息转换 + 路由 + 审批 + 沙箱）**。

---

### 5.A DeepSeek Harness（dsh）

#### 5.A.1 架构概览（文字示意图）

```
┌ 表面层 ────────────────────────────────────────────────────────────┐
│ Web UI │ HTTP Server │ Sidebar │ headless │ SDK(TS/Python) │ ACP   │
│ Electron 桌面（打包同一 dsh 运行时）                                │
└──────────────┬─────────────────────────────────────────────────────┘
┌ 组合层（Cordis 插件树）────────────────────────────────────────────┐
│ profile（web/headless/sdk/sdk-minimal/acp）                        │
│   = bundles 有序叠加 + cordis.patch.yml + home patch + --patch     │
│ 每层可 patch 任意一行配置；插件卸载 = 注册回滚（effect）           │
└──────────────┬─────────────────────────────────────────────────────┘
┌ 内核（也是插件，可替换）───────────────────────────────────────────┐
│ core/session（append-only SessionEvent 日志 = 唯一真源）            │
│ core/system-prompt（提示分段 + 工具 schema 装配）                  │
│ core/tools（scoped registry + 守卫执行管线）                       │
│ core/agent + core/agent-loop（默认 driver）                        │
│ llm/llm（消息/流词汇 + adapter seam）                              │
└──────────────┬─────────────────────────────────────────────────────┘
┌ 能力接缝（seam = Definition + Provider + Consumer）────────────────┐
│ ctx.fs │ ctx.shell │ ctx.terminals │ ctx.sandbox │ ctx.approval    │
│ ctx.jobs │ ctx.commands │ ctx.webhookRuntime │ ctx.goals │ ctx.agents│
└──────────────┬─────────────────────────────────────────────────────┘
┌ 治理 ─────────▼─────────────────────────────────────────────────────┐
│ 审批：ask/never + 四态 allowed-once/rejected/cancelled/unavailable  │
│ 沙箱：read-only / workspace-write / danger-full-access              │
│ 强制力：full / partial（partial 时要求绝对边界必须拒绝）            │
│ 审计：approval/asked + approval/decided 成对写日志（不进模型上下文）│
└────────────────────────────────────────────────────────────────────┘
```

证据：`docs/architecture.md`（本报告 §1.1 已下载，行 9-23、55-66、89-110、146-150）；`docs/subsystems/approval.md`。

#### 5.A.2 主循环（官方文档 turn flow，源码级）

官方 `architecture.md` 的 turn flow 原文结构（简化转写）：

```text
turn/start
  claim next-step input + one queued message
  snapshot model selection; assemble prompt sections + step-admitted tool schemas
  -> agent/pre-step (可 reject / enter / 改写 messages)
  step/start
    agent/request -> prepareCall
    commit system/message; rebuild system head after compaction
    append user/message; derive & freeze model history from the log
    stream -> agent/assistant-stream -> assistant/message | assistant/attempt
    tool/call* -> tools/pre-execute -> tools/execute -> tools/post-execute -> tool/result*
  step/end
  若还有工具结果待请求或新输入 -> 下一个 step
turn/end
```

要点（原文）：
- **"Model-visible means logged"**：每个模型请求必须能从日志重建；新的模型可见输入必须新增 session event。
- **失败步骤会"记录缺失的工具结果"**（failed steps record missing tool results），不会静默丢失。
- **compaction 后重建 system head**，保留指令层、丢弃可重建内容。

证据：`docs/architecture.md:89-110`、`:126`、`:134-138`。

#### 5.A.3 工具体系

| 项 | 事实 | 证据 |
|---|---|---|
| ToolDefinition | `ToolSchema` + **强制 `output` 声明**（canonical JSON 输出契约）+ `execute` + 可选 `timeoutMs` / `isConcurrencySafe` / `presentCall` / `presentResult` | `docs/subsystems/tools.md:9-104` |
| Schema DSL | 统一 JSON-value DSL：string/number/integer/boolean/null/array/object/json/oneOf；object 必须显式 `additionalProperties`；**不支持的 JSON Schema 关键字直接拒绝**（不会"接受但不校验"） | `tools.md:108-161` |
| 防泄漏 | `schemas()` 用 allowlist 构造模型可见 schema，`output/execute/timeoutMs/...` **绝不进入模型请求** | `tools.md:11`、`:64-70` |
| 作用域 | `ToolRestriction{allow,deny}` 按 scope 相交；scope 自有注册豁免 | `tools.md:163-178` |
| 条件激活 | 注册可带 `when(ctx)`；**AgentLoop 每个 step 解析一次**，决定该 step 的工具声明与批次 | `tools.md:180-222` |
| 调度 | `parallel` / `exclusive`，exclusive 形成顺序屏障；批内并发上限可覆盖 | `tools.md:388-398`、`:303` |
| 策略管线 | `tools/pre-execute` → execute → `tools/post-execute`，waterfall + 单调策略 | `tools.md:311-313` |

这套设计的关键差异：**工具注册是"带输出契约的类型化契约"，不是"名字+描述+参数"**。输出必须声明 schema，运行时校验；这直接掐死了"工具返回了什么没人知道"的问题。

#### 5.A.4 记忆与上下文

| 项 | 事实 | 证据 |
|---|---|---|
| 会话真源 | append-only `SessionEvent` 日志；模型历史由 `deriveMessages()` 从日志投影 | `architecture.md:132-138` |
| 审计与模型分离 | `approval/asked` / `approval/decided` 为 **log-only**，不进模型 transcript | `approval.md:88` |
| 压缩 | 有 compaction 摘要事件；首个 compaction 后的 attempt 会清空保留的 system additions 并用捕获的 instructions 重建初始 system 节点 | `architecture.md:122` |
| 注入 | `agent.inject()` 把上下文投递到下一个被接纳的请求 | `architecture.md:169` |
| 记忆分层 | 未在本轮抓取的四篇文档中出现；1122 报告提到的 skills/system-prompt 需另核 | ❓ |
| 投影 | `dsh-session-projection` 注册 unit 折叠已提交事件，客户端通过 `snapshot()` 读视图 | `architecture.md:140` |

#### 5.A.5 错误处理与降级

| 项 | 事实 | 证据 |
|---|---|---|
| 失败工具结果 | 失败 step 会**补记缺失的工具结果**，保证日志可重建 | `architecture.md:126` |
| 审批不可用 | 缺失/非属主/抛异常/不合规的 answerer 一律 `unavailable` → 调用方 fail-closed | `approval.md:21` |
| 取消 | 取消发生在准备阶段时，system 与 user 提交都不落地 | `architecture.md:120` |
| 初始化回滚 | AgentLoop 回滚失败的初始化，串行等待 `agent/created` | `architecture.md:79` |
| 关停 | 关停时取消并等待活跃工作，即使队列清理失败也先释放资源 | 同上 |
| 会话修复 | 未封口的尾部中断由 handle 消费者修复；迁移只补一条有界的 `turn/end` | `architecture.md:136` |
| 重试 | 重试保留同一次 assembly；源变化等到下一次 assembly | `architecture.md:122` |

#### 5.A.6 安全机制

| 项 | 事实 | 证据 |
|---|---|---|
| 审批结果 | 封闭四态；**只有 `allowed-once` 是授权**；其余三态调用方必须拒绝 | `approval.md:21-29` |
| 策略 | `ask` / `never`；`never` 在服务内部先于 waterfall 判定，晚注册的 `prepend` answerer 也无法绕过 | `approval.md:33-47`、`:86` |
| 审计配对 | 每个 `ApprovalRequestId` 配对 `asked`/`decided`；未记录的决定不允许返回 | `approval.md:9-11`、`:120-131` |
| 沙箱模式 | `read-only` / `workspace-write` / `danger-full-access`；后两档才可下发给 provider，danger 直接不调 sandbox | `docs/subsystems/sandbox.md:15-38` |
| OS 后端 | Linux bwrap/Landlock、macOS Seatbelt、Windows ACL restricted-token | `sandbox.md:5` |
| 强制力诚实 | `full` / `partial`；partial（旧 Landlock、Windows ACL 硬链接等）时"要求绝对边界的消费者必须拒绝或暴露该差异" | `sandbox.md:40-56` |
| 边界声明 | 网络与进程可见性**不在**文件沙箱保证内（诚实划界） | `sandbox.md:15`、`:30` |

#### 5.A.7 值得抄的 3 个 + 劝退的 1 个

**值得抄：**

1. **"Model-visible means logged" + 失败补记工具结果**。Verbot 有 canonical event store（🅥`backend-java/.../event/service/EventStore.java:41-52`，`task_events` + `task_event_streams` + `stream_seq`），但 Python 侧的 LangGraph checkpoint 与 WS 事件仍是另一条链；DSH 的"单一日志 + 投影"能消除这种双写。
2. **审批四态 fail-closed + `never` 在服务内拦截**。Verbot 的 `permission_policy` 已是 fail-closed（🅥`permission_policy.py:3-10` "未知/无法解析 → deny"），但缺少"不可用也要拒绝"的显式语义与配对审计。
3. **`full/partial` 强制力诚实**。Windows 上的沙箱往往只能做到 partial，DSH 要求"需要绝对边界就拒绝"，这是 Verbot `sandbox_guard` 应该补的一条（目前只有"是否启用 Docker 沙箱"的布尔）。

**劝退：**

- **Cordis 插件树的组合复杂度**。profile + bundle + patch 三层叠加、每行可 patch，对内部团队是强大，对交付是负担（DSH 自己仍在 public preview）。Verbot 现阶段应做"工具/技能注册契约 + 少量 extension point"，**不要**上"一切皆插件"的运行时。

---

### 5.B Open Interpreter（极简 harness 代表）

#### 5.B.1 架构概览（文字示意图）

```
经典 Python 版（仍在社区 fork 维护）:
  用户输入 → LLM(messages: system/user/assistant+code/computer) →
  流式 chunk 分流（message / code / console / confirmation）→
  代码块执行 → 输出回填为 role=computer 的消息（截断 max_output=2800）→ 下一轮

2026 Rust 版（当前主线，Codex fork）:
  ┌ TUI / exec / ACP / SDK（Codex exec 协议兼容）┐
  │ /harness 选择：native | claude-code | claude-code-bare | zcode |
  │               kimi-code | kimi-cli | qwen-code | deepseek-tui |
  │               swe-agent | minimal                        │
  ├ 每个 harness = 系统提示 + 工具定义 + wire API 路由 + 响应处理 ┤
  ├ 运行时能力：native sandbox(mac/linux/win)、MCP、skills、hooks、 │
  │  permissions、AGENTS.md、`.agents/skills`、Computer Use(QA skill)│
  └ 本地状态：~/.openinterpreter（仅配置与运行时状态）              ┘
```

证据：README <https://github.com/OpenInterpreter/open-interpreter>（行 45-66 "Harness Emulation"、行 87-119 "Portable by default"/"Features"、行 147-148 "Rust version, based on Codex"）；经典核心 `interpreter/core/core.py`（`max_output=2800` 行 49，`truncate_output` 行 453-459）。

#### 5.B.2 主循环（伪代码）

```python
# 经典版（Minimal Harness 的原型）
messages = [system_prompt]
while True:
    user = input()
    messages.append({"role": "user", "content": user})
    for chunk in llm.stream(messages):
        if chunk.type == "code":
            safe = confirm_or_auto_run(chunk)      # auto_run 开关
            if not safe: continue
            output = exec_in_language(chunk.language, chunk.code)   # python/js/shell
            messages.append({"role": "computer", "type": "console",
                             "content": truncate(output, max_output=2800)})
        else:
            messages.append(chunk)                 # assistant 文本
```

依据：`core.py:311-459` 的消息装配与 `truncate_output`；`exec` 函数形态由第三方镜像确认（"equips a function-calling model with an exec() function which accepts a language and code"）<https://github.com/libretto-ai/example-open-interpreter> ◐。

#### 5.B.3 工具体系

| 版本 | 工具形态 | 证据 |
|---|---|---|
| 经典 0.1.x | **单函数 `exec(language, code)`**（工具面 = 1） | 第三方镜像 ◐ |
| 经典 0.2+ | messages 里区分 `assistant/code` 与 `computer/console`，用"代码块"当工具调用 | `core.py:311-459` |
| 2026 Rust | Codex 工具集 + harness 形状覆盖（不同 harness 有不同工具 schema） | README / harness docs |

#### 5.B.4 记忆与上下文

- 经典版：**无长期记忆**，`self.messages` 即全部上下文；靠 `max_output` 截断控制膨胀。
- 2026 版：`AGENTS.md`（仓库级指令）+ `.agents/skills`（共享技能目录）+ MCP/ACP；产品私有状态只放 `~/.openinterpreter`。
- **未找到公开资料**：压缩/摘要策略。

#### 5.B.5 错误处理与降级

| 项 | 事实 | 证据 |
|---|---|---|
| 输出过长 | `truncate_output(content, max_output=2800)`，控制台输出强制截断 | `core.py:453-459` |
| 执行异常 | 异常输出回填为 console 消息，模型下一轮可见（"keep the wrong stuff in"） | `core.py` 行为 ◐ |
| 停止 | `stop_event` 检查，支持中断 | `core.py:333-335` |
| 模型降级 | 2026 版 `/model` 切换 + `--chat-completions` 兼容任意 OpenAI 兼容 provider | README |

#### 5.B.6 安全机制

| 项 | 事实 | 证据 |
|---|---|---|
| 确认 | `auto_run=False` 时每个代码块执行前确认 | `core.py:363-364` |
| 沙箱 | 2026 版"Runs commands inside native sandboxing on macOS, Linux, and Windows" | README 行 110 |
| 权限 | 支持 permissions / hooks（Codex 继承） | README 行 119 |
| 责任边界 | 经典版无沙箱，代码在本机直接执行；这是它历史上最大的风险点 | ◐（推断自架构） |

#### 5.B.7 值得抄的 3 个 + 劝退的 1 个

**值得抄：**

1. **"harness 可切换"的思路**：把系统提示 + 工具 schema + 消息转换抽成可替换单元。Verbot 的 `prompts/agent_define.py`（246 行）可以演进成"按 Agent 类型选择 harness 模板"，而不是写死一套。
2. **输出截断的硬预算**（2800 字符）。Verbot 有 tool result 折叠与 token budget，但"单条工具输出硬上限"更简单可靠。
3. **Portable by default**：优先用共享标准目录（`AGENTS.md`、`.agents/skills`、MCP、ACP），产品私有状态最小化。这降低了用户迁移成本，也降低了"被锁定"的抵触。

**劝退：**

- **经典版"代码块即工具调用"的设计**。它没有工具 schema、没有参数校验、没有权限粒度（只有一个整体的 auto_run 开关）。Verbot 的 `ToolSpec` + `input_schema`（🅥`ai-python/app/tools/registry.py:72-95`）已经比它严谨，**不要**为了"极简"退回字符串代码块。

---

## 6. 补充三家：Manus / Claude Code / OpenAI Codex

### 6.1 Manus

#### 6.1.1 架构概览（文字示意图）

```
用户（Web/App）
  → 任务进入云端
  → 每个任务一个独立云虚拟机 Sandbox（E2B / Firecracker microVM）
       ├ 文件系统（可读写）
       ├ 网络
       ├ 终端
       └ 浏览器（可视化，用户可接管）
  → Planner（规划）→ Executor（执行，约 29 个工具）→ 自检/交付
  → Wide Research：并行上百个子 Agent，每个都是完整 Manus 实例，
     通过"agent-to-agent 协作协议"分发与汇总
  → 交付物（文档/表格/网站/报告）+ 任务回放
```

证据：Sandbox <https://manus.im/zh-cn/blog/manus-sandbox>（"为每一个任务分配完全独立的云虚拟机…互不影响，可以并行执行"；7 天/21 天回收后关键文件可恢复）；Wide Research <https://manus.im/blog/introducing-wide-research>（"system-level mechanism for parallel processing, and a protocol for agent-to-agent collaboration"）、<https://manus.im/features/wide-research>（"hundreds of AI agents in parallel"）。

#### 6.1.2 主循环（伪代码，据公开博客重建）

```python
def manus_task(goal):
    vm = sandbox.create()                  # 每任务一台云 VM
    todo = write_todo_md(goal)             # 复诵：目标写进文件，反复回读
    while not done(goal):
        ctx = build_context(               # KV-cache 友好：前缀稳定、只追加
            stable_prefix=system+tools,    # 工具定义不动态增删（mask 而非 remove）
            history=append_only_log,
            recitation=read(todo),         # 把目标"复诵"到上下文末尾
            files=vm.fs.list_relevant(),
        )
        action = llm.act(ctx)              # 工具：shell/python/browser/file...
        result = vm.execute(action)
        if error(result):
            log_keep(result.error)         # 保留错误，不擦除
        todo.update(progress)
    return deliver(vm.artifacts)
```

依据：6 条经验 <https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus>。

#### 6.1.3 工具体系

- 公开材料只到"能力面"：终端、文件、浏览器、搜索、代码执行、文档生成；**工具清单与 schema 未公开**（第三方统计约 29 个工具，标 ◐）。
- Wide Research 的子 Agent 不是"专用角色"，而是**通用 Manus 实例**，靠协议协作——这与 WorkBuddy 的"专家角色"路线相反。

#### 6.1.4 记忆与上下文（Manus 最强的一块）

| 经验 | 具体做法 | 证据 |
|---|---|---|
| KV-cache 命中率优先 | 输入输出比约 100:1；缓存 $0.30/MTok vs 未缓存 $3/MTok；保持前缀稳定、上下文只追加 | 同上 |
| Mask 而非删除工具 | 动态增删工具会破坏缓存并让模型困惑；改用状态机在解码时 **mask token logits**，约束可选动作 | 同上 |
| 文件系统即记忆 | "unlimited in size, persistent by nature"；可恢复压缩（丢网页正文但保留 URL） | 同上 |
| 复诵（Recitation） | Agent 维护 `todo.md`，把目标"复诵"到上下文末尾，缓解 lost-in-the-middle；任务平均 50 次工具调用 | 同上 |
| 保留错误 | 不隐藏失败；擦除轨迹会让模型失去纠错证据 | 同上 |
| 避免 few-shot 节律 | 统一上下文会让模型模仿模式而漂移；用不同序列化模板制造"结构化变化" | 同上 |

#### 6.1.5 错误处理与降级

- 错误保留在上下文（见上）；Sandbox 回收后"关键文件自动休眠/恢复"（免费 7 天、Pro 21 天）——这是**任务级持久化**的产品化。
- **未找到公开资料**：重试次数、超时、模型降级链。

#### 6.1.6 安全机制

- 每任务独立 VM、Zero Trust 隔离（官方博客口径）；用户可在界面上接管浏览器/查看执行过程。
- **未找到公开资料**：权限模式、审批流、审计日志。

#### 6.1.7 值得抄的 3 个 + 劝退的 1 个

**值得抄：**

1. **复诵（todo.md）**。极低成本对抗长任务"忘目标"，Verbot 可在 `execute_node` 每 N 步把目标 + 已完成清单追加到上下文尾部。
2. **KV-cache 友好的上下文组织**（稳定前缀、只追加、工具不动态增删）。Verbot 用百炼 OpenAI 兼容接口，缓存收益直接体现在成本上。
3. **文件系统当外部记忆 + 可恢复压缩**（丢正文留 URL）。比"摘要"更可靠，因为可回溯。

**劝退：**

- **"每任务一台完整 VM"**。对 Manus 的云端定位合理，对 Verbot 的本地桌面定位是灾难（启动成本、资源占用、离线不可用）。Verbot 应坚持"本地工作区 + 可选 Docker 沙箱"。

---

### 6.2 Claude Code

#### 6.2.1 架构概览

```
终端 CLI / IDE 插件 / 桌面
  → 主 Agent（读代码库、改文件、跑命令）
      ├ 工具：Read/Edit/Write/Bash/Glob/Grep/WebFetch/Task...
      ├ 权限：deny > ask > allow；模式 default/acceptEdits/plan/auto/dontAsk/bypassPermissions
      ├ 沙箱：macOS Seatbelt / Linux bubblewrap（限制写与网络出站）
      ├ Hooks：SessionStart / PreToolUse / PostToolUse / Stop / SubagentStop ...
      ├ Subagents：Markdown + YAML frontmatter（name/description/tools），独立上下文窗口
      ├ Skills：SKILL.md + frontmatter（含 allowed-tools 预批准）
      ├ MCP：接外部工具
      └ 记忆：CLAUDE.md 层级（managed policy > 项目 > 用户 > 本地）+ imports
  → 上下文：接近上限时 auto-compact 摘要旧历史；/compact 可给指令
```

证据：权限 <https://code.claude.com/docs/en/permissions>；沙箱 <https://code.claude.com/docs/en/sandboxing>；Subagents <https://code.claude.com/docs/en/sub-agents>；Hooks <https://code.claude.com/docs/en/hooks>；记忆 <https://code.claude.com/docs/en/memory>；Skills <https://code.claude.com/docs/en/skills>；压缩 <https://code.claude.com/docs/en/costs>。

#### 6.2.2 主循环（伪代码）

```python
def claude_turn(user_msg):
    ctx = load(CLAUDE_md_hierarchy, imports, auto_memory)
    while True:
        resp = llm(ctx)
        if not resp.tool_calls: return resp.text
        for call in resp.tool_calls:
            decision = permissions.evaluate(call)     # deny > ask > allow
            if decision == DENY: ctx += tool_error("denied"); continue
            if decision == ASK and not user.approve(call): continue
            hook_out = run_hooks("PreToolUse", call)  # 不能绕过 deny/ask
            if hook_out.blocked: continue
            result = sandboxed_execute(call)          # Seatbelt / bubblewrap
            run_hooks("PostToolUse", result)
            ctx += result
        if ctx.near_limit: ctx = compact(ctx)         # 只保留根指令，嵌套规则按需重载
```

注：闭源产品，此伪代码为**按文档语义重建**，非官方实现。

#### 6.2.3 工具体系

- 工具以 `Tool(specifier)` 规则语法授权；通配符必须谨慎放在子命令之后。
- Skills 的 frontmatter 支持 `allowed-tools`：调用该技能的**当轮**预批准指定工具。
- Subagent 的 frontmatter 支持 `tools` 允许/拒绝清单，实现"专用最小权限"。

#### 6.2.4 记忆与上下文

| 项 | 事实 | 证据 |
|---|---|---|
| 记忆层级 | managed policy → 项目 → 用户 → 本地；支持 imports | <https://code.claude.com/docs/en/memory> |
| 压缩 | auto-compact 摘要旧历史；`/compact` 可带指令；tool result clearing 也是压缩手段 | <https://code.claude.com/docs/en/costs> |
| 压缩后 | 保留根指令，嵌套/路径作用域规则需按需重载 | memory |
| 子 Agent | 独立上下文窗口，只回传摘要 | sub-agents |

#### 6.2.5 错误处理与降级

- Hook 退出码：`0` 成功、`2` 阻断、其他为非阻断错误（除非 `onFailure: block`）。
- 未找到公开资料：工具级重试/退避。

#### 6.2.6 安全机制（本组最完整的企业治理）

| 项 | 事实 | 证据 |
|---|---|---|
| 规则顺序 | **deny → ask → allow**；任意 scope 的 deny 都生效 | permissions |
| 模式 | default / acceptEdits / plan / auto / dontAsk / bypassPermissions | permissions |
| managed settings | **最高优先级，命令行参数也无法覆盖** | permissions |
| Hooks | PreToolUse 在提示前运行，但**不能绕过 deny/ask** | permissions、hooks |
| 受保护路径 | `.git` 等在 bypassPermissions 下仍跳过 | permissions |
| 沙箱 | Seatbelt / bubblewrap；限制写与网络出站；沙箱内命令可自动批准 | sandboxing |
| 沙箱局限 | 忽略代理变量的工具、需要嵌套 namespace 的工具会失败 | sandboxing |

#### 6.2.7 值得抄的 3 个 + 劝退的 1 个

**值得抄：**

1. **managed settings 不可被覆盖**。企业策略 > 用户偏好，这条对 Verbot 未来做企业版是必需的（现在 Java 侧只有 `X-Internal-Key`，没有"策略强制层"）。
2. **"沙箱内命令自动批准"**。用沙箱换审批噪音下降，比"逐条弹窗"体验好得多。
3. **Hook + 权限的明确边界**（hook 不能绕过 deny/ask）。很多产品把 hook 做成"万能后门"，Claude Code 明确划界。

**劝退：**

- **bypassPermissions 模式**。与 WorkBuddy 的"完全访问"同理，是把安全责任整体转移；Verbot 不应提供"一键关闭全部确认"的开关。

---

### 6.3 OpenAI Codex

#### 6.3.1 架构概览

```
表面：Codex CLI（Rust）│ IDE 扩展 │ Codex App（桌面）│ Codex Web（云）
  → 本地：sandbox（read-only / workspace-write / danger-full-access）
          + approvals（on-request / never；untrusted 已于 2026 年退役）
  → 云：并行云沙箱、长会话、context compaction、PR/变更摘要、Agents API
  → 上下文：AGENTS.md（最近的一层自动读取）、Skills、Subagents、MCP
```

证据：仓库 <https://github.com/openai/codex>（README 仅安装说明）；`docs/sandbox.md` 已退化为一行指向 <https://developers.openai.com/codex/security>（该页 403，本次未能读取，标 ❓）；沙箱/审批模式由三方交叉验证：<https://continuumcode.ai/guides/codex-sandbox/>、<https://blakecrosley.com/blog/codex-untrusted-approval-policy-retired>、<https://github.com/stormzhang/ai-coding-guide/blob/main/codex/15-permissions.md>。

#### 6.3.2 主循环

- 官方未公开 turn flow；从 OI（Codex fork）与权限模型可推断为"模型 → 工具调用 → 沙箱执行 → 审批拦截 → 结果回填"的标准 ReAct。
- **本报告不对 Codex 主循环给伪代码**，避免用训练记忆冒充调研（硬约束）。

#### 6.3.3 工具体系

- 工具面：shell/文件编辑/搜索/apply_patch/plan 等（CLI 口径）；MCP 可扩展；Skills 以目录形式提供。
- 具体 schema **未找到公开资料**（仓库 docs 已迁走且 403）。

#### 6.3.4 记忆与上下文

- `AGENTS.md`：开放格式，Agent 自动读取"最近的" AGENTS.md；生态规范见 <https://agents.md/>。
- 上下文压缩：1122 报告称 Agents API 提供 context compaction；本次**未能复核**（403），保留为 ◐。

#### 6.3.5 错误处理与降级

- **未找到公开资料**（官方 security 页 403）。

#### 6.3.6 安全机制

| 项 | 事实 | 证据（三方，标 ◐） |
|---|---|---|
| 沙箱三模式 | read-only / workspace-write / danger-full-access | continuumcode、stormzhang |
| 审批策略 | 2026-08 起为 `on-request` / `never`；`untrusted` 已退役 | blakecrosley |
| 组合方式 | 沙箱定边界、审批定何时暂停；`--sandbox read-only` + `on-request` 为最保守组合 | 同上 |
| 网络 | workspace-write 默认关网（三方口径） | ayautomate |

#### 6.3.7 值得抄的 3 个 + 劝退的 1 个

**值得抄：**

1. **AGENTS.md 作为开放约定**（而非私有配置）。Verbot 若做项目规则，应直接兼容 AGENTS.md，而不是自创格式——WorkBuddy、Trae、OI 都已兼容，这已是事实标准。
2. **沙箱与审批正交**：沙箱管"能碰什么"，审批管"什么时候停"。Verbot 现在是混在 `sandbox_guard` + `tool_permission_request` 里，建议显式拆成两维。
3. **`on-request` 的语义**：只在"需要越界"时请求，而不是每个动作都问。

**劝退：**

- **`danger-full-access` + `never` 的组合**（等价于无限制）。任何产品都应保留"至少记录"的最低门槛。

---

## 7. 横向对比表

> 格 = 一句话实现方式。"—" = 未提供或未找到公开资料。Verbot 列仅作对照（🅥 见 §8）。

| 能力维度 | WorkBuddy | Trae | ZCode | DeepSeek Harness | Open Interpreter | Manus | Claude Code | Codex | Verbot（被审） |
|---|---|---|---|---|---|---|---|---|---|
| 产品形态 | 办公桌面 Agent + 移动远程 | Agent Mode + IDE Mode，三端 | ADE 桌面工作台 | 插件化 Runtime（Web/HTTP/SDK/ACP） | Rust CLI（Codex fork）+ harness 切换 | 云端通用 Agent | 终端 CLI + IDE + 桌面 | CLI/IDE/桌面/云/API | 桌面工作台 + 语音 + 桌宠 |
| 规划与确认 | 自主规划 + 专家团拆解 | Plan/Spec/Goal 三工作流，计划落 `.trae/` | 四档模式，计划模式先出计划 | `agent/pre-step` 可 reject/rewrite + plan 子系统 | 无显式计划（ReAct） | Planner 隐式 | plan 模式（只读规划） | 未公开 | plan/goal 双模式 + plan_review |
| 任务并行 | 多 Agent 并行 + 多任务列表 | 同项目多任务 + Agent 编排 | Subagents 并行卡片 + Worktree | Jobs + parallel/exclusive 调度 | 单线程 | Wide Research 上百子 Agent | 后台 subagent 并行 | 云并行 | supervisor 批并发 4 |
| 多 Agent 定义 | 专家（人设+方法+工具），团长协调 | 自定义 Agent + 子智能体 | Markdown 定义 Subagent（工具/模型） | Subagent provider + Agent Teams | 无 | 通用实例 + 协作协议 | Markdown + frontmatter | Subagents | 固定 manager/worker |
| 工具注册 | Skill 文件夹 + SKILL.md | 内置工具 + 自定义 Agent 工具集 | 内置 + Skill + Plugin + MCP | `ToolDefinition` + 强制 output schema | 代码块（经典）/ Codex 工具（新版） | 未公开 | 内置工具 + `Tool(specifier)` 规则 | 未公开 | `ToolSpec`（参数说明 + 可选 input_schema） |
| 工具 Schema | 未公开 | 未公开 | 未公开 | 统一 JSON-value DSL + 运行时校验 | 无（经典） | 未公开 | 未公开 | 未公开 | 元数据生成 + MCP 原生 schema |
| MCP | Connector = MCP + CLI | Client，stdio/SSE/Streamable HTTP | 支持，含 MCP App UI | 与普通工具同层，带取消/权限 | 支持 | 未公开 | 支持 | 支持 | 已实现 Client + 命名空间，运行时可合并 |
| Skills | 市场 + 上传 + 安全检测 | 自定义 Agent 近似 | SKILL.md + 插件市场 | 分层注册，model/user invocable | `.agents/skills` 共享 | 未公开 | SKILL.md + allowed-tools | Skills | DB skills（只读展示）+ 固定工具 |
| Hooks | 未找到 | 未找到 | 7 类事件，exit 2 拒绝 | 事件瀑布（pre/post-execute） | 支持（继承 Codex） | 未公开 | 6+ 类事件，exit 2 | 未公开 | 无 |
| 沙箱 | 命令先过安全沙箱 | 未找到 | 3.18.2 增强（细节未公开） | read-only/workspace-write/danger + full/partial | 原生三平台沙箱 | 每任务独立 VM | Seatbelt/bubblewrap | 三模式 | Docker L2 + 路径白名单 |
| 权限模式 | 两档（默认/完全访问） | Permission Approval（细则未取到） | 四档 | ask/never + 四态 fail-closed | auto_run 开关 | 未公开 | 6 档 + deny>ask>allow | on-request/never | 四档 + allow/ask/deny + 受保护路径 |
| 审计 | 审计中心记录拦截 | 未找到 | 未找到 | asked/decided 成对 log-only | 无 | 未公开 | 未找到 | 未公开 | canonical event store（task_events） |
| 记忆分层 | 画像（夜间）+ 项目 CODEBUDDY.md + 会话 | Rules + 代码索引（无长期记忆） | 四类记忆（user/feedback/project/reference），按项目隔离 | session log + projection | 无 | 文件系统即记忆 | CLAUDE.md 四层 + auto-memory | AGENTS.md | 四象限记忆 + 向量 |
| 上下文压缩 | 未找到 | auto/manual，仅内置 Agent | `/compact` | compaction 摘要 + 重建 system head | 输出截断 2800 | 可恢复压缩 + 复诵 | auto-compact + `/compact` | Context compaction（未复核） | 工具结果折叠 + token budget |
| 浏览器/电脑 | 内置浏览器 + 外部 Chrome + 电脑操控 | Preview/Web search | 内置浏览器 + Computer Use | browser-use/computer-use 插件 | QA skill（agent-browser/cua） | 云 VM 内浏览器 | 无（CLI） | computer/browser（云） | 仅 web_search/web_scrape |
| 定时任务 | 间隔/日/周/双周/月/年 + 云沙箱 | 未找到 | Automations + 闲时任务 | Jobs + Schedule（cron/rrule） | 无 | 未找到 | 未找到 | 云任务 | 无（DayMind 仅工具） |
| 交付物 | Word/Excel/PPT/PDF/MD/图表 | 代码/Diff/部署 | 代码/Diff/提交 | office-kit/deliverables 插件 | 代码/终端输出 | 文档/表格/网站 | 代码改动 | 代码/PR | docx/xlsx/报告/任务卡 |
| 错误恢复 | 断网自动续跑 + 重试 + 红点 | 错误进上下文 + compaction | 证据判定 + 失败 hook | 补记失败结果 + 幂等审计 | 输出回填 | 保留错误 + VM 休眠恢复 | hook 退出码 | 未公开 | Effect 租约 + 心跳 + checkpoint |
| 可观测 | 审计中心 | 未找到 | usage-stats | OTel + token meter + session telemetry | 无 | 任务回放 | 未找到 | 未公开 | usage + health + 步骤 |

---

## 8. 对 Verbot 的对标启示（只读核查）

> 核查基线：当前主工作树。只读 `grep`/`sed`，未运行服务、未改任何文件。

### 8.1 已对齐（不需要再投入）

| 维度 | Verbot 现状 | 证据 | 对标 |
|---|---|---|---|
| 任务图 | 8 节点：fetch_agent_config → classify_intent → plan → clarify → await_confirmation → execute → persist → notify | 🅥`ai-python/app/core/orchestrator.py:1226-1233` | Trae/ZCode 的 plan→confirm→execute |
| 双模式 | 输入条 plan/goal 切换 | 🅥`frontend/src/components/workbench/ComposerBar.vue:91`、`:802-807` | Trae Plan/Goal、ZCode Plan |
| 权限策略 | 四模式 read_only/workspace_write/auto/danger_full_access + allow/ask/deny + 受保护路径 + 危险形态，**fail-closed** | 🅥`ai-python/app/safety/permission_policy.py:3-10`、`:39-46` | ZCode 四档、Codex 三模式 |
| 策略已接线 | `_evaluate_permission_policy` 在 execute 前调用 | 🅥`orchestrator.py:2788`、`:4146` | — |
| 写后校验 | `verify.py` 纯核心 + `verify_probes` + `verify_policies`，**已在 execute 内调用** | 🅥`orchestrator.py:68-72`、`:4581`；`ai-python/app/core/verify.py:1-25` | ZCode Goal 证据判定 |
| 文件快照 | `SnapshotManager` 在工具调用前建快照（受 `ag_snapshot_enabled` 控制） | 🅥`orchestrator.py:2844-2893`；`app/workspace/snapshots.py` | ZCode 按轮撤销、WorkBuddy 改前备份 |
| MCP | Client（initialize/tools/list 分页/tools/call）+ `mcp__{server}__{tool}` 命名空间 + runtime 合并进 registry | 🅥`app/mcp/client.py:1-20`、`app/tools/registry.py:413`、`orchestrator.py:916/2779/3850` | Trae/Claude Code MCP |
| 统一事件日志 | Java `task_events` + `task_event_streams`（stream_seq、幂等键、事件注册表 IMPLEMENTED/PLANNED） | 🅥`backend-java/.../event/service/EventStore.java:41-52`、`EventRegistry.java:77+` | DSH append-only log |
| 人机协作 | clarify 卡 + 澄清评估器 + steer/outbox + 权限面板 | 🅥`app/core/{clarify,clarify_evaluator,steer}.py` | 各家 approval |
| 语音/桌宠 | ASR/TTS/唤醒/听写 + Tauri 桌宠浮窗 | 🅥`app/routers/voice.py`、`desktop/src-tauri` | 无对标（差异化） |

**结论**：1122 报告"缺失"清单中的 **MCP、权限模式、写后校验、文件快照、统一事件日志** 五项，在 2026-11-27 的主工作树中**已不再是空白**。这一点必须纠正，否则总控会基于过期基线做优先级判断。

### 8.2 落后（建议投入）

| 维度 | 差距 | 对标 | 建议优先级 |
|---|---|---|---|
| 浏览器/电脑操作 | registry 只有 `web_search`/`web_scrape`，无浏览器自动化、无桌面操控 | WorkBuddy（内置浏览器 + Chrome 扩展 + 电脑操控）、ZCode（浏览器 + Computer Use）、Manus（VM 浏览器） | **P0**（这是"能做什么"的量级差） |
| 用户可配置多 Agent | supervisor 固定 manager/worker，团队权限只能在 TaskDrawer 里配 | WorkBuddy 专家团、ZCode Subagents、Claude Code Subagents | P1 |
| 定时/周期任务 | 无调度器；只有 `daymind_due_reminders` 工具 | WorkBuddy Automation、ZCode Automations、DSH Schedule | P1 |
| Hooks | 无任何生命周期钩子 | ZCode 7 类、Claude Code 6+ 类、DSH 事件瀑布 | P1（企业治理入口） |
| Spec/验收契约 | plan_review 只能确认，无 checklist 产物 | Trae `spec.md/tasks.md/checklist.md` | P1（低成本高收益） |
| 上下文压缩 | 只有工具结果折叠 + token budget，无摘要/compaction | Trae、ZCode、Claude Code、Manus | P1 |
| 复诵/KV-cache 策略 | 无 todo 复诵、无前缀稳定策略 | Manus | P2（成本优化） |
| 工具输出契约 | `ToolSpec` 只有 `parameters: dict[str,str]`（自然语言描述），无强制 output schema | DSH `ToolDefinition.output` | P2（质量工程） |
| 电脑操作审计 | 有事件日志，但无"拦截审计"产品面 | WorkBuddy 审计中心 | P2 |

### 8.3 领先（应保持，不要为对标丢掉）

| 维度 | Verbot 现状 | 为什么领先 |
|---|---|---|
| 主动澄清 | clarify 卡 + 评估器 + ≤3 问 + Redis 幂等 | 七家里只有 ZCode/Claude Code 有类似的"提问"能力，但都没有独立评估器 |
| 运行中干预 | steer + outbox + 步骤边界插话 + run 结束降级 queued | 多数产品只有"停止/审批"，没有"插话排队" |
| 可靠性工程 | Effect 队列租约/dead/replay + run 心跳 + LangGraph checkpoint | 比 DSH 之外的多数产品更偏生产 |
| 端到端语音 + 桌宠 | 唤醒/听写/流式 TTS/浮窗状态 | 无直接竞品 |
| 中文企业栈 | Java 稳态层 + Python 智能层 + Sa-Token + Internal Key | 与 WorkBuddy 企业版同赛道但更轻 |

### 8.4 一句话建议

**不要为了"像 WorkBuddy"去做 Office 套件，也不要为了"像 Trae"去做 IDE。** Verbot 的最短路径是：先把 **浏览器/电脑操作** 补上（这是"能力边界"），再把 **Spec/checklist + Hooks + 定时任务** 补齐（这是"可控性"），最后用 **复诵 + 压缩 + 输出契约** 降本增效（这是"可持续"）。

---

## 9. Findings（A1-01 ~ A1-16）

> severity 口径：对 Verbot 的威胁程度。竞品显著领先记 高/中；产品/文档风险记 低。

### A1-01 · 高 · WorkBuddy 已具备"内置浏览器自动化 + 桌面电脑操控"，Verbot 无对应能力
- **claim**：WorkBuddy 右侧栏内置浏览器支持 Agent 点击/输入/滚动/读 DOM，并可经扩展控制外部 Chrome；2026-11-20 上线电脑操控，可在目标软件无 API 的情况下识别界面并点击/输入/滚动。Verbot registry 仅 23 个工具，无浏览器/电脑类工具。
- **evidence**：<https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Right-Sidebar>；<https://original.ifeng.com/c/8yDF3Mhunqm>；🅥`ai-python/app/tools/registry.py:103-390`（工具码清单，无 browser/computer）
- **suggestion**：P0 立项"浏览器工具"（Playwright/CDP，先只读+截图+点击，走权限 ASK）；桌面操控延后到 P1 并强绑定审批与审计。

### A1-02 · 高 · WorkBuddy"专家团"是用户可配置多 Agent，Verbot 为固定编排
- **claim**：官方原文"团长会自动拆解、分配给最合适的团员并行执行，最后整合交付"，团员有独立人设与工具链；一个 Skill 可被多个 Agent 复用。Verbot supervisor 是固定 manager/worker。
- **evidence**：<https://www.workbuddy.cn/docs/workbuddymini/features/Expert>；<https://www.workbuddy.cn/docs/enterprise/225463745197285376>；🅥`orchestrator.py` `_run_supervisor_task`/`TaskScheduler`（固定批并发 4）
- **suggestion**：P1 做"团队配置"：Agent 角色 + 工具集 + 并行/依赖，复用现有 supervisor 调度器。

### A1-03 · 高 · WorkBuddy / ZCode / DSH 均有定时任务，Verbot 无调度器
- **claim**：WorkBuddy Automation 支持间隔/单次/每日/每周/双周/每月/每年，每次执行独立 Session，支持桌面通知/移动推送/企微机器人；ZCode 有 Automations + 闲时任务；DSH 有 Jobs/Schedule（cron/rrule）。Verbot 只有 `daymind_due_reminders` 工具。
- **evidence**：<https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Automation-Guide>；<https://www.workbuddy.cn/docs/enterprise/225463773576941568>；<https://zcode.z.ai/cn/docs/welcome>；DSH `docs/architecture.md:164`；🅥`registry.py` 仅 daymind_due_reminders
- **suggestion**：P1 在 Java 侧加 `schedules` 表 + Quartz/Spring Scheduling，Python 侧复用现有 run 入口；先支持 daily/weekly + 通知。

### A1-04 · 中 · WorkBuddy 三层记忆（画像/项目/会话）+ 夜间抽取 + 用户可治理，Verbot 四象限但缺"画像层产品化"
- **claim**：WorkBuddy 画像记忆从会话抽取事实/偏好/人际/跟进，每晚更新，本地存储，可看可改可删，不消耗积分；项目记忆用 `CODEBUDDY.md`（兼容 AGENTS.md）；项目 > 用户优先级。
- **evidence**：<https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Memory>；<https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Project>；🅥`ai-python/app/core/memory.py:130+`（四象限 + ACL + 字段级读权限）
- **suggestion**：Verbot 记忆底座更强（ACL/版本/向量），缺的是"用户可读可改的画像页"与"项目记忆文件"；P1 加 Memory 页编辑与 `AGENTS.md` 兼容读取。

### A1-05 · 中 · WorkBuddy 安全中心 + 审计中心 + 改前备份/回收站，Verbot 有策略但无审计产品面
- **claim**：WorkBuddy 两档权限 + 安全中心（文件/命令/网络策略）+ 审计中心（记录所有拦截）+ 删除进回收站 + 修改前自动备份；技能上传先安全检测，高危人工确认。
- **evidence**：<https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Permission-Modes>；<https://www.workbuddy.ai/docs/zh/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills>
- **suggestion**：Verbot 已有事件日志与快照，P2 加"拦截审计"查询页（读 task_events 中 permission 类事件）即可对齐 80%。

### A1-06 · 中 · Trae 的 Spec 三件套可低成本补齐 Verbot 的"验收契约"
- **claim**：Trae Spec 工作流在 `.trae/specs/` 生成 `spec.md`/`tasks.md`/`checklist.md`，把计划升级为可验收契约；Plan 在 `.trae/documents/` 落规划文档。Verbot plan_review 只能确认。
- **evidence**：<https://docs.trae.cn/ide_built-in-workflows>；🅥`orchestrator.py:1230`（await_confirmation）
- **suggestion**：在 plan 节点增加 `acceptance_checklist` 字段，UI 展示并在 verify 阶段逐条判定。

### A1-07 · 高 · Hooks 缺失使 Verbot 无法被企业"外挂治理"
- **claim**：ZCode 提供 7 类 hook（含 PreToolUse/PermissionRequest/PostToolUseFailure），Claude Code 提供 6+ 类且明确 hook 不能绕过 deny/ask；DSH 用事件瀑布做同等能力。Verbot 无 hook 点。
- **evidence**：<https://zcode.z.ai/cn/docs/hooks>；<https://code.claude.com/docs/en/hooks>；<https://code.claude.com/docs/en/permissions>；🅥`ai-python/app/core/orchestrator.py`（无 hook/dispatch 注册）
- **suggestion**：P1 在 `_call_tool_handler_with_snapshot` 前后加 `pre_tool_use`/`post_tool_use` 回调，配置走 Java 下发的策略；先支持"阻断"与"审计"两种动作。

### A1-08 · 中 · ZCode Goal Mode 用"证据"判定完成，Verbot verify 已接线但缺"证据清单"
- **claim**：ZCode Goal Mode "verifies completion via concrete evidence like files or tests, stopping only when goals are met"；Verbot `verify.py` 已有 verified/failed/unverified/skipped 四态且"无探针 = unverified 不允许计入完成"，但探针覆盖与用户可见证据不足。
- **evidence**：<https://zcode.z.ai/cn/docs/goal>；🅥`ai-python/app/core/verify.py:1-25`、`orchestrator.py:4581`
- **suggestion**：把 verify 结果做成"完成证据卡"（文件路径/字节数/回读摘要/测试输出），与任务卡并列展示。

### A1-09 · 中 · ZCode 的"脚本化编排"是多 Agent 的更轻解法
- **claim**：ZCode workflow 中 Agent 编写编排脚本调度并行子 Agent，并做交叉验证与分阶段聚合；Verbot 是固定 supervisor 批调度。
- **evidence**：<https://zcode.z.ai/cn/docs/workflow>
- **suggestion**：P2 评估"Agent 生成 DAG JSON（而非任意脚本）→ 复用 TaskScheduler 执行"，兼顾可控与灵活。

### A1-10 · 中 · DSH 的"单一日志 + 投影"优于 Verbot 的"双写 + 分散状态"
- **claim**：DSH 明确"Model-visible means logged"，模型历史由 append-only 日志投影；Verbot 的 Java `task_events`、Python LangGraph checkpoint、Redis state、WS 事件是四条链。
- **evidence**：DSH `docs/architecture.md:132-140`；🅥`backend-java/.../EventStore.java:41-52`、`app/core/state.py`
- **suggestion**：明确"task_events 为唯一审计真源，checkpoint 仅为恢复缓存"，并在文档中写死该边界（避免继续漂移）。

### A1-11 · 中 · 审批"不可用即拒绝"的四态语义值得显式化
- **claim**：DSH `ApprovalOutcome` 为 `allowed-once/rejected/cancelled/unavailable`，只有 allowed-once 是授权；answerer 缺失/异常一律 unavailable→拒绝。Verbot 策略已 fail-closed，但审批结果类型与审计配对未显式化。
- **evidence**：DSH `docs/subsystems/approval.md:21-29`、`:86-88`；🅥`permission_policy.py:3-10`
- **suggestion**：在 `tool_permission_request` 的结果里加 `unavailable` 态并写审计事件，前端显示"审批不可用=已拒绝"。

### A1-12 · 中 · Manus 的复诵 + KV-cache 策略可显著降本
- **claim**：Manus 以 KV-cache 命中率为第一优先级（缓存 $0.30 vs 未缓存 $3/MTok，输入输出比 ~100:1），用 todo.md 复诵目标，mask 而非删除工具。
- **evidence**：<https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus>
- **suggestion**：P2 做两件事：①系统提示+工具 schema 保持稳定前缀（不按任务裁剪工具列表）；②每 N 步把目标与进度追加到上下文尾部。

### A1-13 · 中 · Claude Code 的 managed settings 与"沙箱内自动批准"是企业版必需
- **claim**：Claude Code 的 managed settings 优先级最高、命令行也无法覆盖；沙箱内命令可自动批准以降低审批噪音。
- **evidence**：<https://code.claude.com/docs/en/permissions>；<https://code.claude.com/docs/en/sandboxing>
- **suggestion**：Verbot 未来企业版需要"策略强制层"（Java 下发、Python 不可覆盖）；沙箱内只读命令可默认 allow。

### A1-14 · 中 · Open Interpreter 证明"harness 可移植"，Verbot 的提示词应模板化
- **claim**：OI 2026 版可通过 `/harness` 在 native/claude-code/zcode/kimi/qwen/deepseek-tui/swe-agent/minimal 间切换，说明 harness = 系统提示 + 工具 schema + 消息转换 + 路由，是可复用资产。
- **evidence**：<https://github.com/OpenInterpreter/open-interpreter>（行 45-66）；<https://www.openinterpreter.com/docs/terminal/harness>
- **suggestion**：把 `prompts/agent_define.py` 拆为"harness 模板 + 角色覆盖"，便于按模型调优而不改代码。

### A1-15 · 低 · 内部 1122 报告的"缺失清单"已部分过期，存在基线漂移
- **claim**：1122 报告称 Verbot 无 MCP / 无权限模式 / verify 未接线 / 无文件快照 / 无统一事件日志；2026-11-27 核查显示五项均已落地（MCP client+runtime、四模式策略、verify 接线、SnapshotManager、task_events）。同时 `app/mcp/client.py` 文件头仍写"**不**接入 registry/orchestrator"，与 `orchestrator.py:916` 实际调用矛盾。
- **evidence**：🅥`ai-python/app/mcp/client.py:1-20` vs `orchestrator.py:916`、`registry.py:413`；🅥`permission_policy.py:39-46`；🅥`orchestrator.py:4581`、`:2844-2893`；🅥`EventStore.java:41-52`
- **suggestion**：总控在派发 A2~A6 时以本轮核查为准；并让 A3/A4 修正 `mcp/client.py` 的过期注释（本轮只读，未改）。

### A1-16 · 低 · Trae 产品形态已变，旧资料会误导对标
- **claim**：TraeCode + TraeWork 于 2026-10-09 合并为 all-new TRAE（Agent Mode + IDE Mode，desktop/web/mobile）；"Builder 模式"在 2026-11 官方文档导航中已无独立入口（2025 年资料中的三模式 Chat/Builder/SOLO 属历史形态）。
- **evidence**：<https://docs.trae.ai/>；<https://baike.baidu.com/en/item/TRAE/6691808>；<https://docs.trae.ai/ide/changelog>
- **suggestion**：对外竞品分析统一改用"Agent Mode / IDE Mode / Plan-Spec-Goal"，不再用"Builder/SOLO"。

---

## 10. 未找到公开资料清单（显式声明）

| 产品 | 未找到项 |
|---|---|
| WorkBuddy | Agent 主循环实现、工具 JSON Schema、Skill frontmatter 字段、上下文压缩策略、工具级重试参数 |
| Trae | 权限审批细则、沙箱机制、长期记忆、断点续跑；Builder 当前状态（官方导航无独立页） |
| ZCode | 完整工具清单与 schema、沙箱实现细节、审计日志文档、崩溃恢复 |
| DeepSeek Harness | 记忆分层文档（本轮未取 skills/session 全文）、plan 子系统 `exit_plan_mode`（未复核） |
| Open Interpreter | 压缩策略；经典版 `exec` 函数 schema 仅有第三方镜像 |
| Manus | 工具清单/schema、权限与审批、重试与降级参数、审计 |
| Claude Code | 工具级重试/退避；闭源，主循环为文档重建 |
| Codex | 官方 security 页 403；工具 schema；主循环；context compaction 未复核 |

---

## 11. 参考来源（访问日期 2026-11-27）

**WorkBuddy**
- 产品页 <https://www.workbuddy.cn/>、<https://www.workbuddy.ai/>
- 概览 <https://www.workbuddy.ai/docs/zh/workbuddy/Overview>
- 技能 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market>、<https://www.workbuddy.ai/docs/zh/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills>
- 企业版技能（一个 Skill 多 Agent 复用）<https://www.workbuddy.cn/docs/enterprise/225463745197285376>
- 连接器 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Connector>
- 专家中心 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Expert-Center>、专家团 <https://www.workbuddy.cn/docs/workbuddymini/features/Expert>
- 记忆 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Memory>
- 项目 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Project>
- 默认权限与安全沙箱 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Permission-Modes>
- 右侧边栏 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Right-Sidebar>
- 定时任务 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Automation-Guide>
- 错误码 <https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Error-Code>
- 任务管理 <https://www.workbuddy.cn/docs/workbuddy/Task-Management>
- App 概览 <https://www.workbuddy.cn/docs/workbuddyapp/Overview>、多端协同 <https://www.workbuddy.cn/docs/workbuddyapp/features/Multidevice>
- 电脑操控报道 <https://original.ifeng.com/c/8yDF3Mhunqm>、<https://m.sohu.com/a/1104742414_122066678>
- 20+ Skills 发布 <https://finance.sina.com.cn/tech/shenji/2026-03-09/doc-inhqknrq6995105.shtml>
- 安全设置解读 <https://news.qq.com/rain/a/20260803A09ERC00>
- Agent Teams（同族 CLI）<https://www.codebuddy.cn/docs/cli/agent-teams>

**Trae**
- 合并公告 <https://docs.trae.ai/>；合并日期百科 <https://baike.baidu.com/en/item/TRAE/6691808>
- Agent 概览 <https://docs.trae.ai/ide/agent-overview?_lang=zh>；自定义 Agent <https://docs.trae.ai/ide/agent>
- 内置工作流 <https://docs.trae.cn/ide_built-in-workflows>
- SOLO 模式 <https://docs.trae.ai/ide/solo-mode?_lang=zh>
- Rules <https://docs.trae.cn/ide_rules>
- MCP <https://docs.trae.cn/ide_model-context-protocol>
- 代码库索引 <https://docs.trae.cn/ide_codebase-indexing>
- 上下文压缩 <https://docs.trae.cn/ide_context-compaction>
- 更新日志 <https://docs.trae.ai/ide/changelog>、<https://docs.trae.cn/ide_changelog>
- 社区（多任务并行）<https://forum.trae.cn/t/topic/603721>

**ZCode / Z.ai**
- 官网 <https://zcode.z.ai/cn>；文档首页 <https://zcode.z.ai/cn/docs/welcome>
- Agent 框架 <https://zcode.z.ai/cn/docs/agent-framework>；Agent <https://zcode.z.ai/cn/docs/agents>
- Goal <https://zcode.z.ai/cn/docs/goal>；Subagents <https://zcode.z.ai/cn/docs/subagents>；Workflow <https://zcode.z.ai/cn/docs/workflow>
- 安全操作确认 <https://zcode.z.ai/cn/docs/safety-confirm>
- 记忆 <https://zcode.z.ai/cn/docs/memory>；编辑历史 <https://zcode.z.ai/cn/docs/edit-history>
- Hooks <https://zcode.z.ai/cn/docs/hooks>；Skill <https://zcode.z.ai/cn/docs/skill>；Commands <https://zcode.z.ai/cn/docs/commands>
- 浏览器 <https://zcode.z.ai/cn/docs/browser-use>；Computer Use <https://zcode.z.ai/cn/docs/computer-use>
- 更新日志 <https://zcode.z.ai/cn/changelog>、<https://zcode.z.ai/_next/changelog>

**DeepSeek Harness**
- 仓库 <https://github.com/deepseek-ai/deepseek-harness>
- `docs/architecture.md`、`docs/subsystems/tools.md`、`docs/subsystems/approval.md`、`docs/subsystems/sandbox.md`（经 raw.githubusercontent.com 下载，副本存于 `.run/audit-2026-11-27/A1/`）

**Open Interpreter**
- 仓库 <https://github.com/OpenInterpreter/open-interpreter>
- Harness 文档 <https://www.openinterpreter.com/docs/terminal/harness>
- 经典版核心 `interpreter/core/core.py`（社区 fork `endolith/open-interpreter`）
- exec 函数描述（第三方镜像）<https://github.com/libretto-ai/example-open-interpreter>

**Manus**
- 上下文工程 <https://manus.im/blog/Context-Engineering-for-AI-Agents-Lessons-from-Building-Manus>
- Sandbox <https://manus.im/zh-cn/blog/manus-sandbox>
- Wide Research <https://manus.im/blog/introducing-wide-research>、<https://manus.im/features/wide-research>

**Claude Code**
- 概览 <https://code.claude.com/docs/en/overview>
- 权限 <https://code.claude.com/docs/en/permissions>；沙箱 <https://code.claude.com/docs/en/sandboxing>
- Subagents <https://code.claude.com/docs/en/sub-agents>；Hooks <https://code.claude.com/docs/en/hooks>
- 记忆 <https://code.claude.com/docs/en/memory>；Skills <https://code.claude.com/docs/en/skills>；成本/压缩 <https://code.claude.com/docs/en/costs>

**Codex**
- 仓库 <https://github.com/openai/codex>；AGENTS.md <https://agents.md/>
- `docs/sandbox.md`（指向 <https://developers.openai.com/codex/security>，403）
- 三方交叉 <https://continuumcode.ai/guides/codex-sandbox/>、<https://blakecrosley.com/blog/codex-untrusted-approval-policy-retired>、<https://github.com/stormzhang/ai-coding-guide/blob/main/codex/15-permissions.md>

**Verbot（只读核查）**
- `ai-python/app/core/orchestrator.py`、`app/core/verify.py`、`app/core/memory.py`
- `ai-python/app/tools/registry.py`、`app/mcp/client.py`
- `ai-python/app/safety/permission_policy.py`、`sandbox_guard.py`
- `ai-python/app/workspace/snapshots.py`
- `frontend/src/components/workbench/ComposerBar.vue`、`TaskDrawer.vue`
- `backend-java/src/main/java/com/verbot/event/service/{EventStore,EventRegistry}.java`

---

## 12. 一句话收束

**七家已经把"Agent 能不能干活"变成了工程问题：WorkBuddy 把"手"伸到桌面，Trae 把"计划"变成契约，ZCode 把"完成"变成证据，DSH 把"事实"变成日志，Manus 把"上下文"变成成本，Claude Code 把"治理"变成配置，Codex 把"沙箱"变成默认。Verbot 的骨架不缺，缺的是把这六件事中的三件（浏览器/电脑、Spec/checklist、Hooks/定时）在 2027 年前做实。**