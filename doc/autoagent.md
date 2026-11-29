# AutoAgent 自主性升级总体报告

- 报告日期：2026-11-28
- 适用范围：Verbot Agent Harness、Java 控制面、Python 执行面、前端、Tauri 桌面端与 DayMind 通知
- 调研口径：当前工作区静态审计，结合截至 2026-11 的官方框架、产品和安全资料
- 目标：将 Verbot 从 L1+ 的定时/提醒型助手，升级为 L2 目标驱动、事件触发、审批门控的自主 Agent，再在证据充分后开放有限 L3 自主能力
- 文档性质：总体方案与执行计划，不替代后续详细设计、接口契约、数据库迁移和测试用例

## 1. 执行摘要

### 1.1 核心结论

Verbot 当前不缺模型调用循环，也不缺任务审批和通知基础；真正缺少的是把“事件、目标、任务、记忆、投递、恢复”连接起来的自治控制面。

升级应聚焦以下六件事：

1. 建立持久目标与事件收件箱，让 Agent 能被定时器、任务完成事件、DayMind 变化和用户信号唤醒。
2. 补全耐久执行面，包括后台 Job、共享输出 spool、工具调用账本、幂等键、fencing 和安全恢复。
3. 将 Agent Loop 改为短周期、可验证的 Observe → Evaluate → Plan → Act → Verify → Reflect 循环。
4. 分离工作状态、任务记忆、长期事实和程序性经验，所有长期记忆具备来源、置信度、过期和用户控制。
5. 建立主动消息 Outbox、免打扰、通知合并和后台结果审核队列，避免自主 Agent 变成通知轰炸器。
6. 先落地 L2，再通过影子运行、故障注入和安全评估逐步开放 L3。

### 1.2 关键决策

| 编号 | 决策 | 理由 | 撤销条件 |
|---|---|---|---|
| D1 | 保留 Java + MySQL、Python + FastAPI + LangGraph、Vue + Tauri 技术栈 | 现有任务、审批、审计和 LangGraph 基础可复用，推倒重来成本高 | 现有栈出现无法绕过的许可证、性能或维护瓶颈 |
| D2 | Java/MySQL 作为自治控制面，Python 作为执行与投递面 | 与现有 `task_runs`、`task_events`、审批和桌面 API 归属一致 | 单机 Python 方案在长期压测中证明更可靠且无需多 worker |
| D3 | 采用事件驱动的睡眠—唤醒模式，不维持 24 小时模型空转 | 降低成本、减少目标漂移和通知噪音 | 出现必须持续感知的高频本地事件场景 |
| D4 | 继续使用 LangGraph，不引入第二套 Agent 框架 | 已有实现和测试，框架替换会重复建设状态、工具和审批 | LangGraph 无法满足桌面端离线、长期恢复或模型可替换要求 |
| D5 | 暂不引入 Temporal、Kubernetes、Argo 或独立消息队列 | 当前单用户本地场景不需要额外基础设施 | 跨天复杂补偿、多 worker 和严格工作流版本化成为核心需求 |
| D6 | 先开放只读和低风险可逆操作，外部写入全部审批 | 控制副作用和提示注入爆炸半径 | 影子运行证明低风险策略稳定且用户明确要求扩大权限 |
| D7 | 系统通知只作为提醒入口，关键操作落在应用内收件箱 | Windows Action Center 的点击和按钮能力有限 | Tauri/Windows 提供可靠的持久通知动作通道 |

## 2. Verbot 当前现状

### 2.1 自主性分级

本文使用以下分级：

| 等级 | 能力 |
|---|---|
| L0 | 被动响应：用户提问，Agent 回答 |
| L1 | 定时与提醒：按计划创建任务、任务后提醒、关怀播报 |
| L2 | 目标驱动：持久目标、事件触发、自主规划、审批门控、结果验证 |
| L3 | 有限自主：在策略和预算内自动执行可逆写操作，异常时升级人工 |

Verbot 当前处于 **L1+**：定时任务、任务后回顾、DayMind 灵动岛和 TTS 已实现，但持久目标、通用事件触发、耐久自主执行和完整审核队列尚未闭环。

### 2.2 已有能力

| 能力 | 当前实现 | 证据 |
|---|---|---|
| 任务终态小结与随机回顾提醒 | 任务完成后写隐藏 Markdown，并按 18–48 分钟生成提醒 | [proactive.py](../ai-python/app/services/proactive.py):217-348 |
| DayMind 优先、WS 回退 | 提醒优先投递 `/api/notifications`，失败后回退站内通知 | [proactive.py](../ai-python/app/services/proactive.py):316-348 |
| 久坐/喝水关怀 | 任务超过阈值、用户 WS 在线且冷却满足时触发 TTS | [proactive.py](../ai-python/app/services/proactive.py):350-369 |
| 主动服务生命周期 | FastAPI lifespan 启动和停止主动服务 | [main.py](../ai-python/app/main.py):137-145 |
| 高风险工具审批 | 审批绑定 tool、args_hash、policy_version、run_id；超时和不可用均拒绝 | [orchestrator.py](../ai-python/app/core/orchestrator.py):4074-4305 |
| 全局计划与工具审批 UI | 应用壳全局挂载计划审核和工具权限弹窗 | [AppLayout.vue](../frontend/src/components/AppLayout.vue):342-356 |
| 任务控制 | 支持 execute、confirm、stop、retry、input、clarify | [TaskController.java](../backend-java/src/main/java/com/verbot/task/controller/TaskController.java):193-249 |
| 任务审计与审批持久化 | `task_events` 与 `tool_permission_requests` 已存在 | `database/schema.sql` |

### 2.3 关键缺口

| 缺口 | 影响 | 当前证据 |
|---|---|---|
| 无持久目标对象 | 只能完成单次 run，无法持续追求跨会话目标 | 现有核心仍以 task/run 为中心 |
| 无通用事件收件箱 | 定时任务可建任务，但任务完成、文件变化、DayMind 事件不能统一驱动自主评估 | 当前主动逻辑集中在 `proactive.py` |
| 主动状态为本地 JSON | 单机可用，但无法支撑共享恢复、多 worker 和严格租约 | `proactive.py` 使用本地 state 文件 |
| 无真正后台 Job 与共享输出 spool | 长命令恢复、增量输出和跨进程读取未闭环 | 现有 Harness 设计已识别，代码尚未完整落地 |
| 无工具调用账本 | 无法可靠区分未执行、已执行、失败和未知结果 | 当前审批审计不等于副作用账本 |
| 无统一长期记忆 | 会话状态、任务小结、偏好和事实缺少分层治理 | 现有多处记忆实现尚未形成统一契约 |
| 无运行中暂停/恢复 | 用户只能停止后重试，无法从安全边界继续 | [TaskController.java](../backend-java/src/main/java/com/verbot/task/controller/TaskController.java):216-224 |
| 无免打扰和通知偏好 | 自主消息容易造成打扰 | 用户设置目前主要覆盖 TTS 开关和场景 |
| 无系统级通知 | 应用未打开时只能依赖 DayMind 或 WS | [Cargo.toml](../desktop/src-tauri/Cargo.toml):15-24 未包含通知插件 |
| 无自主任务收件箱/审核队列 | 后台提案、等待输入和结果缺少统一入口 | 现有消息中心以任务通知为主 |

### 2.4 已有验证基础

上一轮实现已完成以下验证，本报告未重新执行：

- Verbot 主动提醒测试：21/21 通过。
- Verbot 相关回归：225 个去重测试通过。
- DayMind 类型检查、错误码检查、Lint、构建通过。
- DayMind 单元测试：282/282 通过。
- DayMind 灵动岛 Playwright E2E：2/2 通过。
- Verbot Python → DayMind Notification API 跨服务投递与幂等去重：通过。
- 隔离测试库、测试服务和令牌已清理。

这些验证证明当前 L1+ 主动提醒链路可用，但不能替代 L2/L3 所需的耐久执行、故障注入和自主策略评估。

## 3. 外部调研结论

### 3.1 行业架构共识

#### 3.1.1 自主 Agent 是 Harness，不是一段更长的提示词

2026 年主流方案把 Agent 视为一个运行系统：模型只是决策部件，Harness 负责循环、工具、状态、权限、恢复、审计和评估。

OpenAI Agents SDK 已加入 model-native harness、sandbox、memory、snapshot/rehydrate；Microsoft Agent Framework 提供 Harness Agent，包含 planning/todos、上下文压缩、文件与记忆、工具审批和可观测性。Verbot 的升级方向应是补齐 Harness，而不是继续堆系统提示词。

#### 3.1.2 睡眠—唤醒优于持续空转

Anthropic 的 always-on Agent 架构使用五个原语：event inbox、timers、memory、permissions、outbox。Agent 默认休眠，事件或定时器触发后执行有边界的短 run。

对 Verbot 而言，这意味着：

- 普通时段不持续调用模型。
- 事件先进入持久收件箱，再去重、合并和评估。
- 每个 run 有明确预算、超时、权限和停止条件。
- 等待用户时挂起，不占用执行进程。

#### 3.1.3 外层工作流与内层 Agent Loop 分工

固定流程由代码控制，开放式任务才交给模型：

| 层级 | 负责内容 |
|---|---|
| 外层确定性工作流 | 触发、状态机、预算、审批、重试、超时、停止、投递 |
| 内层 LLM Agent Loop | 理解目标、拆解任务、选择工具、生成内容、处理未知情况 |

这能避免模型自行决定无限重试、忽略预算或在等待时重复执行。

#### 3.1.4 Checkpoint、记忆、事件历史必须分离

- Checkpoint 用于恢复当前任务。
- 长期记忆用于跨会话事实、偏好和经验。
- 事件历史用于审计、回放和确定性恢复。

LangGraph 明确采用 at-least-once 语义，不保证外部副作用 exactly-once。Temporal 的 Event History 能恢复已完成步骤，但同样要求 Activity 和外部系统处理幂等。

#### 3.1.5 主动结果应进入审核队列

OpenAI Codex Automations 在后台按计划执行，结果进入 review queue。自主 Agent 不应把每个中间步骤都推给用户，而应只推送：

- 需要决策的提案。
- 阻塞和截止风险。
- 最终结果。
- 安全与权限事件。

### 3.2 框架与产品对比

| 方案 | 当前优势 | 对 Verbot 的判断 |
|---|---|---|
| OpenAI Agents SDK | Agent loop、session、MCP、sandbox、snapshot/rehydrate、tracing | 可借鉴 Harness 和审批模式，不值得替换现有 Python 编排 |
| Claude Agent SDK/Code | 编码 Harness、subagents、文件记忆、权限 hooks、OTel | 适合研发助手，Verbot 是更广泛的桌面自主助理 |
| Google ADK 2.0 | 图工作流、多 Agent、session/memory、MCP、eval、Cloud Run/GKE | 架构参考价值高，但会引入第二套运行时 |
| Microsoft Agent Framework | Harness Agent、workflow、session/context、middleware、HITL、OTel | 最值得借鉴其 Harness 分层和 bounded looping |
| LangGraph/LangSmith | Checkpointer、Store、interrupt、trace/eval | 继续作为 Python 执行面，补足外围控制面 |
| CrewAI | Crew/Flow、memory、event、guardrails、trace | 角色模板偏产品化，不适合作为 Verbot 核心 |
| Temporal | Event History、timer/signal、activity retry、跨 worker 恢复 | 作为未来耐久基础设施，不在当前阶段引入 |
| Tauri notification plugin | 桌面系统通知、权限请求、动作通道 | 用于紧急提醒，不承载关键审批 |

### 3.3 对 Verbot 的启示

1. 保留现有栈，补自治控制面，不更换 Agent 框架。
2. 先做耐久执行，再开放自主建任务和自动执行。
3. 将 `proactive.py` 从本地提醒服务演进为 Outbox 投递适配器。
4. 将现有任务小结升级为情景记忆，不另起一套孤立记忆。
5. 将前端消息中心升级为自主任务收件箱和审核队列。
6. 所有高影响动作继续走现有审批和 mandate 体系。

## 4. 目标架构

### 4.1 架构分层

| 层级 | 组件 | 主要职责 | 唯一写者 |
|---|---|---|---|
| 交互层 | Vue 工作台、Autonomy Center、Tauri | 展示目标、提案、审批、进度、结果；发送用户命令 | 前端只写本地 UI 状态 |
| 控制层 | Java/MySQL Autonomy Kernel | 目标、事件、策略、预算、调度、租约、Outbox、审计 | Java |
| 执行层 | Python/FastAPI/LangGraph | Agent Loop、工具执行、checkpoint、验证、投递调用 | Python |
| 基础设施层 | MySQL、SQLite Store、共享 spool | 持久状态、记忆、输出分片、恢复 | 按对象归属 |
| 外部系统 | DayMind、模型端点、MCP、文件系统 | 通知、模型推理、外部工具、业务数据 | 各系统自身 |

### 4.2 Autonomy Kernel

Autonomy Kernel 是新增的自治中枢，负责决定“现在是否该做一件事”。

核心对象：

- `agent_goals`：持久目标。
- `agent_inbox`：待评估事件。
- `agent_outbox`：待投递消息。
- `agent_policies`：用户和目标的自主等级、工具范围、预算、免打扰。
- `agent_memory_index`：长期记忆索引与检索元数据。

核心流程：

1. 事件写入 `agent_inbox`，使用 `dedupe_key` 去重。
2. 调度器按 `available_at` 扫描到期事件。
3. 策略层检查用户状态、免打扰、预算、并发、目标状态和工具风险。
4. 低风险事件进入执行；高风险事件生成提案并等待审批。
5. 执行结果写入 `agent_outbox`，由投递器发送到 DayMind、WS、TTS 或系统通知。
6. 所有状态变化写审计事件。

### 4.3 耐久执行面

复用现有 [Agent-Harness-执行面设计](电子规划/ag/design/Agent-Harness-执行面设计.md)，优先落地以下能力：

- **JobStore**：后台作业的持久状态、租约、attempt、next_run_at、last_error。
- **Shared Spool**：stdout/stderr 分片存储，按 `(job_id, seq)` 增量读取。
- **Tool Ledger**：记录每次副作用工具调用的稳定幂等键、参数哈希、状态和结果引用。
- **Fencing**：旧 worker 不得在租约失效后继续提交结果。
- **Checkpoint**：在安全边界保存 LangGraph 状态，不在工具副作用中间点恢复。
- **Retry Policy**：按只读、可幂等写、不可幂等写、未知结果分类处理。

工具状态统一为：

`PREPARED → DISPATCHED → SUCCEEDED | FAILED | UNKNOWN`

`UNKNOWN` 必须先查询或对账，不允许直接重发。

### 4.4 Agent Loop

每个自主循环是一个短 run，推荐状态机：

`DORMANT → TRIGGERED → EVALUATING → PROPOSED | APPROVED → EXECUTING → VERIFYING → REPORTING → DONE`

辅助状态：

- `WAITING_INPUT`
- `WAITING_APPROVAL`
- `PAUSED`
- `FAILED`
- `EXPIRED`

各阶段职责：

| 阶段 | 输入 | 输出 | 停止条件 |
|---|---|---|---|
| Observe | 事件、目标、记忆、业务事实 | 当前上下文 | 事件过期或与目标无关 |
| Evaluate | 上下文、策略、预算 | 执行、提案、忽略 | 无权限、无预算、免打扰 |
| Plan | 目标、成功标准、工具 | 下一步计划 | 计划不可验证 |
| Act | 计划、mandate、审批 | task_run、工具结果 | 工具拒绝、超时、未知结果 |
| Verify | 工具结果、外部证据 | 通过/失败/不确定 | 无法确认结果 |
| Reflect | 验证结果、用户反馈 | 目标状态、记忆、下一步 | 目标完成、取消或过期 |

### 4.5 记忆架构

| 类型 | 内容 | 存储 | 写入规则 |
|---|---|---|---|
| Working Memory | 当前任务图、待办、临时变量 | LangGraph checkpoint | 随 run 更新 |
| Episodic Memory | 任务小结、结果、失败、用户反馈 | MySQL/SQLite Store | 终态自动写入，保留来源 |
| Semantic Memory | 用户偏好、长期项目、人物、约束 | MySQL/SQLite Store | 高置信度、可过期、可编辑 |
| Procedural Memory | 已验证的工具流程和 playbook | MySQL/SQLite Store | 至少一次成功验证，版本化 |

长期记忆必须包含：

- `user_id` 和租户隔离。
- 来源任务/事件/用户输入。
- 创建时间、更新时间、有效期。
- 置信度和版本。
- 用户可查看、修改、删除。
- 不存储密码、令牌和完整认证头。

### 4.6 通知与主动交互

渠道分工：

| 渠道 | 用途 | 限制 |
|---|---|---|
| DayMind 灵动岛 | 任务提案、审批、截止、结果 | 依赖 DayMind 可用 |
| Verbot WS/站内通知 | 应用内实时消息和权威记录 | 用户离线时不可达 |
| Verbot TTS | 久坐、喝水等关怀提醒 | 必须在线，遵守场景开关 |
| Tauri 系统通知 | 紧急事件、应用未打开时提醒 | Windows 点击和动作能力有限 |
| Autonomy Center | 提案、等待输入、审核队列、历史 | 需要新增前端页面和 API |

通知原则：

- 普通进度不推送。
- 同类事件按目标和任务合并。
- 非紧急消息设置频率上限。
- 免打扰时段只允许安全事件和用户明确设置的紧急事件。
- 每条消息可稍后处理、打开任务或标记不感兴趣。

### 4.7 安全与权限

沿用现有审批和 mandate，新增以下模型外控制：

- 工具网关统一实施路径、域名、命令和参数白名单。
- 模型输出不直接获得宿主机 shell 权限。
- 外部写入、支付、删除、安装、提权、数据外发必须审批。
- 审批超时、策略查询失败、审计写入失败均 fail-closed。
- 工具描述、网页、邮件、文件和 MCP 返回内容均视为不可信数据。
- 每个目标有 token、费用、时长、工具次数和并发预算。
- 全局急停与单目标暂停优先于模型决策。

## 5. 数据与接口设计草案

### 5.1 建议新增对象

| 对象 | 关键字段 | 说明 |
|---|---|---|
| `agent_goals` | id、user_id、title、success_criteria、status、priority、autonomy_level、budget_json、next_action_at、expires_at、current_task_id、version | 持久目标，跨多个 task_run |
| `agent_inbox` | id、user_id、event_type、source、payload_json、dedupe_key、status、available_at、claimed_by、lease_until、attempts、last_error | 事件去重、租约和背压 |
| `agent_outbox` | id、user_id、channel、priority、title、body、dedupe_key、status、next_attempt_at、expires_at、related_task_id、created_at | 可靠投递和通知合并 |
| `agent_policies` | id、user_id、scope_type、scope_id、autonomy_level、allowed_tools_json、budget_json、dnd_json、version | 用户/目标/工具策略 |
| `agent_memory` | id、user_id、memory_type、content、source_type、source_id、confidence、valid_until、version、created_at、updated_at | 长期记忆治理 |
| `tool_ledger` | id、task_id、run_id、tool、args_hash、idempotency_key、status、request_id、result_ref、created_at、updated_at | 副作用调用与未知结果 |
| `job_output_chunks` | job_id、seq、stream、content、created_at | 共享输出 spool |

### 5.2 现有对象扩展

- `task_runs`：增加 `goal_id`、`trigger_type`、`autonomy_level`、`checkpoint_cursor`、`fencing_token`。
- `task_events`：继续承载语义事件，不存 stdout/stderr 原文。
- `user_settings`：增加免打扰、通知渠道、自主等级和每日通知上限。
- DayMind `Notification`：继续作为任务提醒投递目标，不污染日历任务和冲突计算。

### 5.3 建议接口

| 接口 | 用途 |
|---|---|
| `GET /api/autonomy/goals` | 获取目标、下一步、预算和状态 |
| `POST /api/autonomy/goals` | 创建目标 |
| `PATCH /api/autonomy/goals/{id}` | 修改、暂停、恢复或取消目标 |
| `GET /api/autonomy/inbox` | 获取提案、等待输入和审核队列 |
| `POST /api/autonomy/inbox/{id}/decision` | 批准、修改、拒绝或稍后处理 |
| `POST /api/tasks/{id}/pause` | 在安全边界暂停 |
| `POST /api/tasks/{id}/resume` | 从 checkpoint 恢复 |
| `GET /api/autonomy/outbox` | 查询主动消息历史 |
| `GET /api/memory` | 查看长期记忆 |
| `DELETE /api/memory/{id}` | 删除记忆 |

接口契约必须先冻结，再并行开发 Java、Python 和前端。

## 6. 关键技术流程

### 6.1 事件触发自主任务

1. Java 接收定时器、任务完成或 DayMind 事件。
2. 写入 `agent_inbox`，以 `event_type + source + source_id + user_id` 生成去重键。
3. 调度器租约事件并调用策略层。
4. 策略通过后创建目标或续跑现有目标。
5. Python 执行短 run，完成后写验证结果和任务小结。
6. Java 更新目标状态并生成 Outbox 消息。
7. 投递器发送到 DayMind 或站内通知。

### 6.2 高风险动作审批

1. Agent 提出工具调用。
2. Tool Ledger 写入 `PREPARED` 和稳定幂等键。
3. 策略层判断风险，触发现有审批。
4. 用户批准后，审批与 tool/args_hash/policy_version/run_id 保持绑定。
5. 工具网关执行并记录 `DISPATCHED`。
6. 成功写 `SUCCEEDED`；明确失败写 `FAILED`；超时或断连写 `UNKNOWN`。
7. `UNKNOWN` 进入查询/对账，不自动重发。

### 6.3 崩溃恢复

1. Java watchdog 发现租约过期。
2. 新 worker 读取任务和 Tool Ledger。
3. 已完成工具不重复执行。
4. `UNKNOWN` 工具进入人工或对账队列。
5. 从最近安全 checkpoint 恢复 LangGraph。
6. 使用 fencing token 拒绝旧 worker 的迟到结果。
7. 恢复完成后生成一条状态通知，避免重复轰炸。

### 6.4 主动消息投递

1. 业务结果写入 `agent_outbox`。
2. 投递前检查免打扰、频率上限和合并键。
3. 优先渠道失败后按配置回退。
4. 每次尝试记录状态和错误。
5. 超过最大次数进入死信队列，供人工处理。
6. 用户确认或忽略后更新消息状态。

## 7. 分阶段执行计划

### 7.1 执行原则

- 先契约、后并行；先隔离环境、后共享环境。
- 每个阶段必须有可运行证据，不以编译通过代替功能通过。
- Java、Python、前端按对象唯一写者实施，避免交叉修改同一热文件。
- 每个阶段保留回滚开关；自主能力默认关闭，按用户/目标逐步开启。
- 不在真实生产库执行未评审迁移，不在本轮自动提交或推送。

### 7.2 Phase 0：耐久执行底座

目标：让长任务可后台运行、可增量输出、可安全恢复。

| 任务 | 交付物 | 依赖 | 验收 |
|---|---|---|---|
| AA-01 | JobStore 表、实体、Repository、租约协议 | 无 | 重复领取只有一个 worker 成功 |
| AA-02 | 共享输出 spool 与 cursor API | AA-01 | 重启后可从 cursor 继续读取，不重复返回旧分片 |
| AA-03 | Tool Ledger 与五态状态机 | AA-01 | 每次副作用可追溯，未知结果可见 |
| AA-04 | 重试分类器 | AA-03 | 只读可重试；不可幂等写和未知结果不自动重试 |
| AA-05 | Checkpoint 与 fencing | AA-01、AA-03 | 旧 worker 迟到结果被拒绝 |
| AA-06 | 故障注入与 E2E | AA-01–AA-05 | 崩溃、断连、重复触发下无重复副作用 |

Phase 0 门禁：

- 未授权工具调用 0。
- 重复副作用 0。
- 未知结果自动重试 0。
- 输出缺口可检测、可恢复。
- 至少覆盖任务启动、工具执行、审批等待、结果提交四个崩溃点。

### 7.3 Phase 1：Autonomy Kernel

目标：建立持久目标、事件触发、策略、预算、免打扰和审核队列。

| 任务 | 交付物 | 依赖 | 验收 |
|---|---|---|---|
| AA-07 | `agent_goals` 与目标 API | Phase 0 契约冻结 | 目标跨多个 run 保持状态 |
| AA-08 | `agent_inbox` 与事件去重 | AA-07 | 同源重复事件只处理一次 |
| AA-09 | 调度器、策略、预算、DND | AA-08 | 越界事件不创建任务 |
| AA-10 | `agent_outbox` 与投递重试 | AA-09 | 通知可去重、合并、回退和死信 |
| AA-11 | Autonomy Center 前端骨架 | AA-07–AA-10 API | 可查看目标、提案、预算和暂停全部 |
| AA-12 | 现有 proactive 服务适配 Outbox | AA-10 | 旧提醒链路无缝迁移，不重复发送 |

Phase 1 门禁：

- 默认只开放只读和低风险可逆任务。
- 所有外部写入必须审批。
- 免打扰违规 0。
- 同一用户同一目标待处理提案最多 1 条。
- 前端可真实完成批准、拒绝、稍后处理和打开任务。

### 7.4 Phase 2：目标循环与记忆

目标：让 Agent 能根据事件主动创建或续跑任务，并从历史中学习。

| 任务 | 交付物 | 依赖 | 验收 |
|---|---|---|---|
| AA-13 | 分层记忆服务与检索 API | AA-07 | 记忆具备来源、置信度、过期和删除 |
| AA-14 | Observe/Evaluate/Plan/Act/Verify/Reflect 循环 | AA-09、AA-13 | 每个 run 有明确停止条件和验证证据 |
| AA-15 | 任务完成、DayMind 事件、定时器触发自主任务 | AA-08、AA-14 | 至少三类真实事件可触发完整闭环 |
| AA-16 | 记忆注入与上下文压缩 | AA-13、AA-14 | 长任务不无限增长上下文 |
| AA-17 | Tauri 系统通知与深链 | AA-10、AA-11 | 应用未打开时可收到紧急提醒并打开对应任务 |

Phase 2 门禁：

- 影子运行 24–48 小时无 P0。
- 自主创建任务可追溯、可取消、可回放。
- 记忆污染测试通过，用户可删除错误记忆。
- 非紧急通知不超过 3 次/小时、5 次/日，合并率 ≥95%。

### 7.5 Phase 3：有限自主 L3

目标：在证据充分后开放可逆写操作，并完善暂停/恢复和持续评估。

| 任务 | 交付物 | 依赖 | 验收 |
|---|---|---|---|
| AA-18 | 运行中暂停/恢复 | Phase 0 checkpoint | 只在安全边界暂停，恢复不重复工具 |
| AA-19 | L3 策略与灰度开关 | Phase 2 影子数据 | 按用户/目标/工具逐级开放 |
| AA-20 | 在线评估、告警和自动回滚 | AA-19 | 质量、成本、时延或安全指标越界时关闭自主能力 |
| AA-21 | 对抗与回归测试集 | 无 | 覆盖注入、工具投毒、重复触发、未知结果和通知风暴 |
| AA-22 | 运维手册与应急演练 | AA-20 | 可全局急停、回滚策略、清理记忆和审计 |

Phase 3 门禁：

- 连续两周安全指标达标。
- 未授权调用 0，重复副作用 0。
- 崩溃恢复测试成功率 ≥99%，RTO ≤60 秒。
- 质量回退 ≤2 个百分点。
- 成本或时延恶化超过 20% 自动回滚。

### 7.6 推荐并行顺序

1. 先冻结 JobStore、Tool Ledger、Inbox、Outbox 和前端 API 契约。
2. Phase 0 中 Java JobStore/spool 与 Python Tool Ledger/checkpoint 可并行。
3. Phase 1 中 Java Kernel 与 Autonomy Center 前端可在契约冻结后并行。
4. Phase 2 的记忆服务与 Agent Loop 有依赖，先记忆契约，后循环接线。
5. Tauri 系统通知可与 Phase 1 前端并行，但必须等 Outbox API 稳定。
6. Phase 3 的评估和对抗测试从 Phase 0 开始建设，不留到最后。

## 8. 测试与验收计划

### 8.1 单元测试

- 目标状态机、事件去重、租约、退避、预算和 DND。
- Tool Ledger 状态迁移与幂等键生成。
- 记忆置信度、过期、租户隔离和删除。
- 通知合并、频率限制和渠道回退。
- 重试分类器的所有工具类型。

### 8.2 集成测试

- Java ↔ Python 任务创建、checkpoint、审批和结果回写。
- Python → DayMind Notification API。
- MySQL/SQLite 重启后的状态恢复。
- 共享 spool 的 cursor 连续性。
- 旧 worker fencing 和迟到结果拒绝。

### 8.3 端到端场景

1. 定时生成工作简报并进入审核队列。
2. 任务完成后自动创建下一步任务。
3. DayMind 事件触发目标重新评估。
4. 高风险工具等待审批，超时按拒绝处理。
5. 用户暂停任务并从安全边界恢复。
6. 重复事件不重复执行。
7. 通知渠道失败后回退且不重复。
8. 应用未打开时收到系统提醒并打开任务。

### 8.4 故障注入

- 在任务启动后、工具调用前、工具调用后、审批等待中、结果提交前分别终止进程。
- 模拟网络断连导致工具结果未知。
- 模拟旧 worker 恢复并提交迟到结果。
- 模拟 DayMind 不可用、WS 离线、TTS 关闭。
- 模拟数据库锁冲突、租约过期和重复消费。

### 8.5 安全测试

- 直接和间接提示注入。
- 恶意网页、邮件、文件和工具描述。
- 越权路径、域名和命令。
- 审批参数篡改。
- 记忆投毒和跨用户读取。
- 令牌、密钥和敏感信息进入日志或记忆。

### 8.6 量化指标

| 指标 | 目标 |
|---|---|
| 未授权工具调用 | 0 |
| 重复外部副作用 | 0 |
| 未知结果自动重试 | 0 |
| 免打扰违规 | 0 |
| 非紧急通知频率 | ≤3 次/小时且 ≤5 次/日 |
| 通知合并率 | ≥95% |
| 崩溃恢复成功率 | ≥99% |
| 恢复时间目标 | ≤60 秒 |
| 质量回退 | ≤2 个百分点 |
| 成本/时延恶化 | >20% 自动回滚 |

## 9. 风险与缓解

| 风险 | 表现 | 缓解 |
|---|---|---|
| 自主目标漂移 | Agent 持续做与用户意图无关的事 | 持久目标、成功标准、到期时间、单步推进和外部验证 |
| 通知风暴 | 用户关闭通知或卸载应用 | Outbox、合并、DND、频率上限、只推送决策和结果 |
| 重复副作用 | 重复发信、重复写入、重复创建任务 | Tool Ledger、幂等键、UNKNOWN 对账、fencing |
| 审批疲劳 | 用户默认批准所有弹窗 | 缩小审批范围、展示风险摘要、自动模式只用于低风险工具 |
| 提示注入 | 网页或文件诱导 Agent 执行恶意工具 | 不可信数据隔离、最小权限、沙箱、出网控制、 trusted supervisor |
| 记忆污染 | 错误事实长期影响后续任务 | 来源、置信度、过期、版本、用户编辑/删除 |
| 框架复杂化 | 多套状态和工具协议无法维护 | 保留单一 Python 执行面和单一 Java 控制面 |
| 迁移风险 | 新表或状态字段破坏现有任务 | additive migration、隔离库验证、灰度开关、回滚脚本 |
| 跨服务不一致 | Java 已创建任务但 Python 未执行 | Outbox、租约、checkpoint、对账和死信 |
| 评估不足 | 只看构建通过就开放自主 | 故障注入、真实 E2E、影子运行和硬门禁 |

## 10. 明确不做

- 不引入 Kubernetes、Argo 或独立消息队列。
- 不把 Effect Queue 当作通用 Job 执行器。
- 不把 stdout/stderr 塞进 canonical events。
- 不缓存任何副作用工具。
- 不自动重试 shell 命令、delegate 或未知结果的 MCP 写操作。
- 不在缺少共享 spool/checkpointer 时宣称支持跨 worker 自动恢复。
- 不默认使用多 Agent；只有并行子任务有明确契约和预算时才使用 delegate/team。
- 不让模型直接持有宿主机凭据或无限工具权限。
- 不把长期记忆当作业务事实源。
- 不在证据不足时直接开放 L3。

## 11. 未验证项与限制

- 后续可派发任务、校准后的轨道进度与验收门禁见 [后续任务安排](后续任务安排-2026-11-29.md)。

- 本报告基于静态代码审计和外部资料，未重新执行全量测试。
- 未对真实生产数据库执行迁移。
- 未验证 Temporal、LangGraph、OpenAI Agents SDK 等在 Verbot 实际模型和工具集上的成本、延迟与恢复基准。
- OpenAI automations API、Gemini 和 Agent 365 的部分官方页面抓取受限，相关细节未作为强结论。
- 具体数据库字段、API 错误码、前端组件拆分和 Rust 通知权限仍需在 Phase 0/1 详细设计中冻结。
- 所有量化门禁是工程建议，不是厂商官方基准。

## 12. 参考资料

### 架构与 Harness

- [Anthropic：Building effective agents](https://www.anthropic.com/research/building-effective-agents)
- [Anthropic：Building always-on agents](https://claude.com/resources/articles/building-always-on-agents)
- [OpenAI：The next evolution of the Agents SDK](https://openai.com/index/the-next-evolution-of-the-agents-sdk/)
- [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/)
- [OpenAI Agents SDK：Human in the loop](https://openai.github.io/openai-agents-python/human_in_the_loop/)
- [Microsoft Agent Framework Overview](https://learn.microsoft.com/en-us/agent-framework/overview/)
- [Google ADK 2.0](https://adk.dev/2.0/)

### 持久化与恢复

- [LangGraph Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- [LangGraph Fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)
- [LangGraph Interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)
- [Temporal Durable Execution](https://docs.temporal.io/durable-execution)

### 产品模式

- [OpenAI：Introducing the Codex app](https://openai.com/index/introducing-the-codex-app/)
- [Tauri Notification Plugin](https://v2.tauri.app/reference/javascript/notification/)

### 安全

- [OWASP AI Agent Security Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html)
- [OWASP Top 10 for Agentic Applications 2026](https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026/)
- [OpenAI：Designing AI agents to resist prompt injection](https://openai.com/index/designing-agents-to-resist-prompt-injection/)
- [Anthropic：How we contain Claude](https://www.anthropic.com/research/how-we-contain-claude)
- [Google DeepMind：Securing the future of AI agents](https://deepmind.google/blog/securing-the-future-of-ai-agents/)
