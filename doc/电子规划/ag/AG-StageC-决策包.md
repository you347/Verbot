# AG Stage C 决策包 · Teams（多智能体协作）

> 定位：跨卡规划/决策文档，**非 L1 契约、非 L2 真源**；契约真源仍是 `contracts/**` + ADR + `database/schema.sql`。
> 依据：`doc/电子规划/ag/design/AgentRun-与子智能体.md`、`doc/电子规划/ag/report/G-B2-StageB-报告.md`、`cards/WB-6..WB-13`、Stage B 报告，以及只读代码核对（`ai-python/app/tools/delegate_tool.py`、`ai-python/app/core/orchestrator.py#run_delegate_child`、`backend-java/**/agentrun/**`、`backend-java/**/task/**`）。
> 状态：**待用户签字**。Stage A（WB-7A）、Stage B（WB-7..13）已签前提不重开；本包只决定 Teams 层。

## 0. 结论（TL;DR）

1. 推荐 **Leader 计划式团队（Team Plan + Team Run）**：父 Agent 提议 2~4 名成员与 DAG → 用户预览确认 → Java 一次事务建子任务/run/mandate → Python 用 `TaskScheduler` 调度、按成员并发调用 Stage B `run_delegate_child` → 父汇总。团队不是新运行时，是 Stage B 子 run 的组织层。
2. C1/C2 **不新增表/列、不新增事件类型、不改 WS、不改 delegate/supervise/callback 现有协议**；只允许 additive 团队端点/可选字段，且需 AG-ARCH 签字。团队身份由 `tasks.parent_task_id` + `task_runs.run_id` + `agent_configs` 派生。
3. 事件驱动团队/持久队列**不作为首版**：会引入团队/队列表、成员心跳/租约、新事件与 WS，形成第二状态源，成本和回滚风险都高于收益。
4. 共 11 个决策 C-D1..C-D11；分 C1（计划与执行）、C2（面板与控制）、C3（模板与运营，可选）三阶段，每阶段可独立验收/回滚。
5. **已闭合前提（2026-11-23）**：① worktree 真 LLM E2E 已跑通（父 `10714171750` → 子 `10714171751`，分支 `agent/10714171750-10714171751-b4076da7`，子 run 仅在 worktree 写入 `notes/wb11.txt`，主工作区干净、未自动合并）；② 权限开启时 `delegate` 被按未知工具拒绝的缺口已修（`delegate=EXTERNAL`，默认 ask、read_only DENY、headless deny）。

## 1. 目标与非目标

### 目标

- 让顶层任务能形成“负责人 + 2~4 名角色成员”的团队方案，成员有明确职责、依赖、预算、工具与工作区边界。
- 用户确认后执行：每个成员是一个 Stage B 子 run（`agent_run_id = run_id`），有独立上下文/权限/预算/超时，父保留最终汇总权。
- 团队层可看、可控、可审计：成员列表/状态/摘要/预算、单成员停止/插话、显式改派；不依赖新 WS。
- 失败可解释：成员失败 → 父 partial，下游依赖 blocked，不伪造完成；取消级联沿用现有 stop。
- 全程可回滚：开关默认 false；C1/C2 零 schema；C3 才讨论可复用模板持久化。

### 非目标

- 不做 handoff（控制权/会话所有权转移）；父始终对用户负责。
- 不做自动 merge/PR、远程/云 worktree、自动删除用户分支；worktree 仍待人工评审。
- 不做 OAuth/Agent 市场、团队模板市场、跨租户共享、计费结算。
- C1/C2 不新建团队表、队列表、消息表；不新增 WS/事件类型；不新增任务状态。
- 不做成员间直连消息总线、无限并发/无限嵌套、后台静默组队、团队级独立审批中心。

## 2. 与 Stage A/B 的能力边界与复用点

| 能力 | 现有实现（已签） | Stage C 用法 | 是否新增 |
|---|---|---|---|
| 团队身份 | `tasks.parent_task_id`、`task_runs.run_id`、`agent_configs`；AgentRun 读模型 | 团队=父任务+子 run 集合；成员=子任务；`agent_run_id=run_id` | 不加表/列 |
| 计划 | Stage A `decompose` 生成 2~4 子任务方案，用户确认后 `supervise` | 扩展为团队方案（角色/依赖/预算/隔离/关键性），仍“预览→确认” | additive 团队计划端点 |
| 执行 | `TaskScheduler`（DAG/并发/超时/预算）+ `run_supervisor_task` | 团队 runner 复用 `TaskScheduler`；每成员调用 Stage B `run_delegate_child`（支持异构预算/工具/隔离） | 新团队编排函数，不改旧 supervisor 语义 |
| 控制 | `GET /tasks/{id}/agent-runs`、`GET/POST /agent-runs/{run_id}(/stop)`、task input/steer | 列表/详情/停止复用；send 复用 input/steer，wait 客户端轮询 | 仅 additive 改派端点 |
| 权限 | 父 mandate ∩ 子技能 ∩ allowlist；模式取 min；集中审批；headless deny | 每成员沿用同一交集；团队计划不得放大父权限 | 不新增权限模型 |
| 隔离 | WB-11 `WorktreeManager`/`UniqueWriter`（进程内）；不自动合并 | 每成员按 Stage B 参数选择 shared/worktree 与写作用域 | 不加表/租约 |
| 预算 | WB-13 父剩余预算、子预算、未用不回收 | 确认时把父剩余分配到成员；Σ成员预算≤父剩余；耗尽 error | 不加预算账本 |
| UI | WB-5 事件 trace、WB-12 MultiAgentPanel、AgentRun 短码 | 团队计划预览 + 团队面板 + 成员 trace 下钻；轮询/刷新 | 前端 additive |
| 持久化 | `work_reports` JSON、`tasks/task_runs` | 计划快照写父任务工作报告 JSON；成员状态从子任务派生 | C1/C2 零 DB |

**明确不加/不改（C1/C2 硬边界）**

- **不加表/列**：不建 `teams/team_members/team_tasks/team_queue`；不扩 `tasks`/`task_runs`/`task_mandates`；不改 `database/schema.sql` 与迁移。
- **不加事件**：不新增 `team_*`/`member_*` 事件；复用 `task_*`、`permission_*`、`tool_call_*`、`completion_*`；事件 payload 不加必填键。
- **不改协议**：不改 delegate 输入/输出（D4 字段）、`POST /callback/reports` 形状、`/supervise` 现有字段语义、events envelope/WS；团队端点与可选字段一律 additive，需 AG-ARCH 确认。
- **不改状态机**：不新增 `queued/partial` 等任务状态；团队状态由子任务状态聚合派生。
- **不改调度器语义**：`TaskScheduler` 只复用；4 子/父、4 并发、1/agent、600s/子、1800s/父不抬高。
- **不改权限**：团队级 mandate 不存在；每成员仍是父 mandate 的子集；审批仍在父任务/leader 上下文。
- `backend-java/**/schedule/**` 是 Jobs/定时任务包，**不是**团队队列；现有 `TaskDispatchQueueScanner` 只做 dispatch 补位，不复用为团队主队列。
- `fail-closed` 口径保持 Stage B：控制/回调/事件是既有 best-effort；不因 Teams 改成全局 fail-closed；`send/wait` 不新增服务端阻塞，沿用 input/steer + 轮询。

**关键代码事实（决定方案取舍）**

- `run_supervisor_task` 批处理当前是**同构**的：整批一个 `token_budget`、一个 `tool_allowlist`、一个 `permission_mode`、一个 `context_isolated`；不适合直接承载异构成员。
- `run_delegate_child` 已按**单子 run** 支持预算/工具/模式/worktree/unique-writer，并返回 D4；因此团队 runner 应“调度层复用 `TaskScheduler`、执行层复用 `run_delegate_child`”，而不是改旧 supervisor 批处理。
- `TaskDelegateService` 已把父剩余预算、4/1/2/1800s、权限交集、拒绝 reason_code 收在 Java 事务侧；团队计划确认应复用同一校验口径。

## 3. Teams 形态方案对比与推荐

| 维度 | 方案 A：Leader 计划式团队（推荐） | 方案 B：事件驱动团队/持久队列 |
|---|---|---|
| 数据模型 | 父任务+子任务/子 run；计划快照存 `work_reports` JSON；成员身份派生 | 新增 `teams/team_members/team_tasks`（或复用 tasks+team_id）+ 队列/租约/邮箱；需迁移 |
| 控制面 | 确认/启动/成员 stop/send/显式改派；`wait` 轮询；无队列服务 | assign/claim/ack/heartbeat/pause/resume/priority；成员可异步领取任务 |
| UI | 计划预览 + 团队面板 + 成员 trace；只读为主，有限控制 | 实时看板/收件箱/队列泳道/审批中心；通常需要 WS 或高频轮询 |
| 成本 | 1 次规划 LLM + N 个既有子 run；无新基础设施；C1 约 2 卡 | 新表/队列/协调器/租约/幂等/新事件/WS；至少 4~6 卡，长期运维成本高 |
| 主要风险 | 计划质量、静态计划、串行/部分失败；可预览/校验/partial 缓解 | 第二状态源、重复消费/顺序、卡死队列、预算归属、迁移回滚、与 Stage B 约束冲突 |
| 结论 | **C1/C2 采用**；先把“团队方案+受控执行”跑通 | **暂不采用**；只有出现“跨任务持续团队/大规模异步成员”证据，再单独立项 |

**推荐理由**：Verbot 已有 `tasks.parent_task_id`、`task_runs`、Stage B delegate/权限/隔离/控制面；方案 A 只加“计划+编排+投影”，不制造第二套状态。方案 B 的队列/租约在单机单实例、≤4 成员场景下收益很小，却会破坏“零 DB/零 WS”的可回滚前提。

## 4. 需要用户拍板的决策项 C-D1..C-D11

### C-D1 团队触发与定义

- **选项**：(a) 用户显式「组建团队」→ 预览→确认（推荐）；(b) 父 Agent 在任务循环里自动组队，无确认；(c) 预置固定团队模板直接运行。
- **推荐**：a。团队=父任务+冻结的 `team_plan_v1`（2~4 成员）；确认前零副作用；确认后不静默换人，改人走停止/改派或重新规划。
- **影响面**：入口/预览 UI、团队计划端点、Stage A `decompose` 复用；不新增团队实体表。
- **回滚**：隐藏入口/关 `ag_team_enabled`；旧 `decompose`/`supervise` 路径不变。
- **阻塞**：C1。

### C-D2 成员选择

- **选项**：leader 从当前用户 Agent 目录提议、用户可编辑（推荐）；用户手工逐个选；父 Agent 绑定固定 roster。
- **推荐**：leader 提议 2~4 名，必须属于 owner 的未删除 Agent；禁止匿名/自动创建 Agent；同 Agent 并发 ≤1，同角色多任务需串行依赖或拒绝；预览展示角色、理由、工具/预算。
- **影响面**：planner prompt/目录、Java 校验、UI。
- **回滚**：回退手工选人（Stage A 手工拆解）。
- **阻塞**：C1。

### C-D3 预算聚合

- **选项**：确认时按父剩余预算预留并分配到成员（推荐）；团队共享池动态扣减；新建团队预算账本/表。
- **推荐**：团队预算=确认时父剩余（父 `token_budget` − 父 `llm_usage` − 已分配子预算）；Σ成员预算≤团队预算；每成员走 Stage B 子预算；未用**不回收**；超限计划拒绝；UI 显示计划/已用/剩余。
- **影响面**：Java 计划校验/子任务 `token_budget`、Python 子 run 预算、UI。
- **回滚**：关团队入口，回 Stage B 默认预算；无 schema。
- **阻塞**：C1。

### C-D4 上下文共享

- **选项**：成员隔离 + 团队 brief/引用（推荐）；共享父完整对话/CoT；共享可变团队白板。
- **推荐**：每成员只收 `prompt + constraints + references + team brief`（目标/接口/产物引用）；不传父历史/CoT/私有记忆，不传同伴 transcript；leader 只读成员 D4 摘要；共享只通过产物引用。
- **影响面**：prompt/state/token/泄露风险。
- **回滚**：回 Stage B 纯 isolated prompt。
- **阻塞**：C1。

### C-D5 任务队列/并发

- **选项**：复用现有 `TaskScheduler` DAG + Stage B 子 run（推荐 C1/C2）；持久化团队队列/事件驱动；无限并发/自动扩缩。
- **推荐**：团队 runner 用 `TaskScheduler` 做依赖/并发/超时；上限 4 子/父、4 并发、1/agent、600s/子、1800s/父；不新增持久队列；超限计划必须缩减或拆阶段，拒绝给 reason_code；现有 queued 扫描不用于团队主流程。
- **影响面**：调度/延迟/计划规模；不改 DB/WS。
- **回滚**：回普通 2~4 子 supervise/delegate。
- **阻塞**：C1。

### C-D6 跨成员通信

- **选项**：leader 中转 + 依赖/产物引用（推荐）；成员直连消息/邮箱；共享事件总线。
- **推荐**：不新增成员间消息协议；成员只通过 DAG 依赖、产物引用、leader 汇总交换；用户可用现有 input/steer 对单个成员插话；leader 不自动广播；不做 peer-to-peer/新事件类型。
- **影响面**：协议/UI；避免第二总线。
- **回滚**：去掉跨成员依赖，成员独立执行。
- **阻塞**：C2（send 部分）。

### C-D7 停止/改派

- **选项**：成员 stop + 父 stop 级联 + 显式用户改派（推荐）；leader 自动改派/重试；只读不可控。
- **推荐**：成员 stop 复用 `/agent-runs/{run_id}/stop`；父 stop 级联沿用现有；改派仅在用户显式操作时创建同父新子 run（引用被替换 run），旧 run 保留；改派预算重新校验；不自动重试/不静默替换；worktree 保留待评审。
- **影响面**：控制端点/UI/预算/审计。
- **回滚**：隐藏改派入口，保留 stop/级联；无 schema。
- **阻塞**：C2。

### C-D8 权限继承

- **选项**：Stage B 交集继承（推荐）；团队级更宽 mandate；成员独立审批。
- **推荐**：每成员=父 mandate ∩ 子 Agent 技能 ∩ 计划 allowlist；模式取 min；审批集中父任务/leader；headless `ask→deny`；计划不得放大父权限；worktree/unique-writer 沿用 Stage B；不做团队级审批中心。
- **影响面**：Java mandate/计划校验、Python 执行、审计。
- **回滚**：关团队入口，Stage B delegate 权限不变。
- **阻塞**：C1。

### C-D9 失败策略

- **选项**：全部成功否则团队 error；部分成功+open issues+下游阻塞（推荐）；自动重试/改派。
- **推荐**：成员失败→团队 partial，下游依赖标记 blocked/skipped，不伪造 done；计划可标 critical，critical 失败→团队 error；不自动重试；最终汇总列缺失成员/证据；用户可显式改派。
- **影响面**：汇总/状态/UI；`partial` 是结果语义，不新增 `tasks.status`。
- **回滚**：团队汇总退回 Stage B supervisor partial 口径；隐藏团队结论。
- **阻塞**：C1。

### C-D10 UI 范围

- **选项**：全团队控制台（聊天/队列/看板/审批）；计划预览+只读团队面板+有限控制（推荐 C1/C2）；只 API 无 UI。
- **推荐**：C1 计划预览/编辑/确认；C2 团队面板（角色/run/状态/预算/摘要）+ 成员 stop/send/显式改派；轮询/刷新，不加 WS；不展示 raw CoT；失败回退旧 MultiAgentPanel；不做拖拽看板/市场/移动端大改。
- **影响面**：前端范围/测试。
- **回滚**：隐藏团队入口/面板，保留 Stage B UI。
- **阻塞**：C1 预览；C2 面板/控制。

### C-D11 持久化

- **选项**：不加表，计划快照写现有 `work_reports` JSON（推荐 C1/C2）；additive `teams/team_members` 表（C3）；第二状态库（拒绝）。
- **推荐**：C1/C2 零 DB 变更；确认后的 `team_plan_v1` 随父任务工作报告 JSON 留痕，成员身份/状态由子 `tasks + task_runs + agent-runs` 派生；C3 若需跨任务复用模板，再 additive 表+迁移/回滚。
- **影响面**：审计/刷新/UI；DB 零改动。
- **回滚**：停写 JSON 键；无 schema；C3 迁移 down。
- **阻塞**：C1（口径）；C3（表）。

## 5. 分阶段实施 C1/C2/C3

| 阶段 | 范围 | 验收判据（必须真 E2E） | 证据要求 | 回滚 |
|---|---|---|---|---|
| **C1 团队计划与执行** | 团队方案提议/预览/确认；Java 一次事务建成员子任务/run/mandate；Python 团队 runner（`TaskScheduler` + 并发 `run_delegate_child`）；父汇总；开关默认 false | 顶层任务 3 成员+1 依赖：确认前 tasks/task_runs 零新增；确认后 3 子 run、依赖顺序正确、角色/预算/工具生效；非法成员/环/超限/超预算明确拒绝；父 done/partial 正确；旧 decompose/supervise 零回归 | 真实任务/run ID、DB 前后计数、API 响应、pytest/Maven 原始输出、白名单 diff、零 schema/WS/事件 diff | 关 `ag_team_enabled`/隐藏入口；无 schema |
| **C2 团队面板与控制** | 只读团队面板；成员 stop/send；显式改派；partial/critical 与预算展示；owner-only | 停 1 成员不伤兄弟/父；send/steer 到达成员；改派生成新 run、旧 run 保留、预算超限拒绝；critical 失败→团队 error，非 critical→partial；UI 显示角色/run/状态/预算；无新状态/WS/DB | 真实任务/run ID、DOM/截图（可得时）、API、type-check/vitest、拒绝矩阵 | 隐藏面板/控制入口；stop/级联不变 |
| **C3 团队模板与运营（可选）** | 可复用团队模板、历史/成本视图、评测集；仅在 C1/C2 验收且 C-D11 选 B 后启动 | 模板 CRUD owner-only；迁移 up/down 演练；从模板发起团队；C1/C2 零回归；真实 E2E | 迁移回滚日志、真实任务、全量回归、白名单 diff | 迁移 down + 隐藏入口；不 drop 用户数据 |

- 每阶段独立签字、独立 worktree、独立验收；C1 未过不派 C2；C3 未签字不启动。
- 所有真 E2E 必须由主控重启服务/提供任务环境；Lane 不得自行重启或读 `.env`。

## 6. 风险清单与未决项

| # | 风险/未决 | 影响 | 处置 |
|---|---|---|---|
| R1 | 计划质量差、角色错配 | 团队无效/成本浪费 | 预览可编辑、Agent 目录校验、非法计划 fail-closed；不自动执行 |
| R2 | 团队 runner 成为第二编排路径 | 取消/心跳/状态回调分叉 | 复用 `TaskScheduler`+`run_delegate_child`+现有注册表；C1/C2 必须真 E2E stop/cancel |
| R3 | 批处理 supervisor 同构，不能直接承载异构成员 | 预算/工具串味 | 明确不走旧 `run_supervisor_task` 批处理；每成员独立 `run_delegate_child` |
| R4 | 预算不回收 | 计划过大提前耗尽 | 确认时严格分配并显示；超限拒绝；用户拆阶段 |
| R5 | unique-writer 仅进程内 | 多实例写冲突 | C1/C2 限单实例；不承诺跨进程；跨实例需另立卡 |
| R6 | worktree 无自动合并、flag 默认 false | 写入隔离依赖人工评审 | 真 LLM E2E 已通过（2026-11-23，task 10714171750/751）；默认 shared；保留现场人工评审；不自动合并/删除分支 |
| R7 | 无 per-agent `permission_mode` 列 | 成员模式只能全局/请求取 min | 不造列；计划只收紧；文档明示 |
| R8 | 依赖/计划快照无 DB 列 | 刷新后依赖图不可重建 | 计划 JSON 留痕；UI 以子任务状态为主，依赖仅展示 |
| R9 | `work_reports` 是否适合存确认时计划 | 审计口径争议 | 先按 additive JSON 键；AG-ARCH 若否决，退化为父报告末尾留痕 |
| R10 | 团队面板轮询延迟/负载 | 体验下降 | 复用现有刷新/WS 显示态触发；接口不可用回退旧面板 |
| R11 | 规划 LLM 成本/超时 | 入口失败 | 一次点击一次调用；超时/非法回退手工；不无限重试 |
| R12 | additive 端点/字段未获 AG-ARCH 批准 | 无法开工 | 签字前不写代码；端点/字段形状在卡内确认 |

**未决项**：团队模板是否值得持久化（C3）；`critical` 是否只放计划 JSON（推荐）还是新字段；`send` 对 goal 模式成员的语义边界（沿用 steer）；依赖图是否需要在 C2 落库（当前建议不落）；additive 端点命名/字段形状；多实例 unique-writer；团队成本估算精度。（worktree 真 E2E、delegate 权限能力分类已闭合，见 §0.5。）

## 7. 明确不做

- handoff、会话所有权转移、子 Agent 直接面向用户最终答复。
- 自动 merge/PR、远程/云 worktree、自动删除分支、自动解决写冲突。
- OAuth/Agent 市场、团队市场、跨租户共享、计费/结算。
- C1/C2 新表/新列、新 WS、新事件类型、新任务状态、第二状态源。
- 成员直连消息总线/邮箱、后台静默组队、无限并发/嵌套、团队级独立审批中心。
- 原始 CoT 默认展示、正文/密钥/命令原文入库、跨 stream 全序承诺。

## 8. 签字

- [x] C-D1..C-D11 **按推荐全签**（2026-11-23，用户）。
- [x] AG-ARCH：同意 additive 端点/可选字段原则；具体形状在 WB-14 卡内冻结并复审，不改既有 delegate/supervise/callback/events/WS 形状。
- [x] 主控确认 C1 真 E2E 环境与 3 成员样例（Java/Python/DB 可用，重启由主控执行）。
- [ ] 以上完成前：**不建 worktree、不写代码、不派卡**。