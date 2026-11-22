# AgentRun 与子智能体设计（WB-6 决策版）

> 状态：**纯设计 v1（待签字，未实施）**。本文不写代码、不改 CSS、不改 `contracts/**`、不改 `database/**`、不改 WS/前端；所有 DDL、接口、payload 键均为**设计提议**，不是已执行事实。
> 卡面：`doc/电子规划/ag/cards/WB-6-AGENT-RUN-DESIGN.md`；派发：`doc/电子规划/ag/AG-WaveB2-派发说明.md` §3/§5（W-D7/W-D8/W-D9 已裁决 2026-11-22，W-D10 不阻塞设计）。
> 基线：worktree `wb6`，分支 `feat/wb6-agentrun-design`，HEAD `94c4155`（代码等同 `043d1ef`）。
> 方法：只读静态检索 `ai-python/app/core/orchestrator.py`、`ai-python/app/safety/permission_policy.py`、`backend-java/**/task/**`、`backend-java/**/callback/**`、`backend-java/**/event/**`、`database/schema.sql`、`contracts/events/canonical-events.yaml`、`contracts/ws/events.md`、`frontend/src/components/MultiAgentPanel.vue`；**未启动任何服务/子 agent/Worktree，未连接数据库，未跑测试，未读取密钥**。
> 数据纪律：文中上限、容量、延迟、层级等均为**设计建议**，未实测；不把设计示意写成实测结论。

---

## 0. 结论摘要（TL;DR）

1. **不建第二状态源**：`tasks`（当前业务态）+ `task_runs`（运行态唯一真源）+ LangGraph checkpoint（图执行态）继续是权威；AgentRun 是**只读投影/读模型**，不新建 `agent_states`/`agent_runs` 状态表，不定义第二状态机。
2. **身份优先复用现有主键**：`agent_run_id = task_runs.run_id`（`CHAR(36)` UUID，跨进程唯一，一个 run 一次尝试）；父子关系由 `tasks.parent_task_id` 表达；`agent_id` 由 Java 从 `tasks.agent_id` 反查（`EventStore.resolveTaskScope` 已是该路径）；**不引入新的运行 ID 体系**。
3. **编排先 manager-as-tools**：父 agent 保留最终回答/汇总权，`delegate` 只创建子 run；现有 `TaskScheduler`（纯规则）+ `ManagerAgent`（只做语义审批/冲突裁决/汇总）继续保留。handoff（控制权完全转交）留到后续，不在首版。
4. **上下文只传 prompt + 引用**：子 run 不继承父完整历史；默认只回摘要 + 产物/事件引用；完整 transcript 按需经只读端点读取。现状 worker 已传 `conversation_history: []`，但仍有“父子共享 session 写入/通知/短期记忆”的旁路，必须显式隔离。
5. **控制面先只读后写**：`list/read/wait` 先落地（读模型 + 事件查询，依赖 WB-3c），`send/stop` 再落地（复用既有 `/input`、`/steer`、`/clarify`、`/stop` 语义，不新增 WS）。
6. **事件归属字段进 payload，不先加列**：现有 envelope 已有 `agent_id`（Java 反查）与 `correlation_id`；`agent_run_id` 直接取 `task_events.run_id`；`parent_agent_id/parent_task_id` 由 Java 从父链派生后写入 payload（可选键，向后兼容）。若读端点需要服务端按父过滤，再申请 additive 列（交 AG-ARCH）。
7. **事件流分工不变**：一个事件只进一个 stream（`session:{id}` / `task:{id}`），**不做跨 stream 全序**；父子事件同 session 流，UI 按 `agent_run_id/task_id/agent_id` 归属分组；不新增“子 agent 专用总线”。
8. **写隔离：worktree + unique-writer**：写类子 run 用独立 worktree/branch（路径落 `tasks.workspace_path`，不新增表）；只读子 run 共享父工作区；unique-writer 作用域在派发参数声明并由调度/权限层校验；冲突默认拒绝，不自动合并；合并/评审/清理是显式动作。
9. **权限只收紧**：子 run 有效工具集 = 父 mandate ∩ 子 agent 技能 ∩ 派发 allowlist；审批集中在 leader（父）会话；headless/无人审批时 `ask`→`deny`（现状许可超时已按 deny，见 `orchestrator.py:2412-2414`）；子 agent 不得自行放宽权限；全链路 `permission_requested/decided` 审计。
10. **首版 UI 只做投影**：agent 列表/状态/子 trace 下钻/汇总；不做发消息/停止/Worktree 管理；**不默认展示 raw CoT**；沿用既有 `agent_status` WS 与 WB-5 事件组件，不新增 WS 事件。
11. **迁移全 additive + flags 默认 false**：旧 supervisor/worker 行为在开关关闭时完全不变；回滚只关开关，不 drop 列/表。
12. **卡内不定义 L1 契约**：需要的契约/DB 变更只列清单（§14），由 AG-ARCH 裁决；本卡零代码/CSS/契约/DB diff。

---

## 1. 现状与问题

### 1.1 身份与数据载体现状（只读静态核对）

| 载体 | 现状（证据） | 能表达什么 | 缺口 |
|---|---|---|---|
| `tasks` | 含 `parent_task_id`（`database/schema.sql:215-247`）、`session_id`、`agent_id`、`workspace_path`、`token_budget`、`current_run_id`、状态枚举 `created/planning/executing/waiting_input/done/error/retrying/cancelled` | 父/子任务关系、子任务归属、工作区 | 无“运行实例”语义；`parent_task_id` 只有一跳，不限制嵌套层数 |
| `task_runs` | `run_id CHAR(36)` 唯一、`task_id`、`attempt_no`、`state pending/running/ended`、`heartbeat_at`、`ended_reason`（`database/schema.sql:867-892`）；注释明确“运行态唯一真源” | 一次执行尝试、心跳、失联收口 | 无 `parent_run_id`、无 `role`、无 `tool_scope/context_policy/permission_mode` 持久字段 |
| `sessions` | `session_id` 主键、`agent_id`（创建后不可变）、`workspace_path`（`schema.sql:783-807`） | 会话归属/工作区 | 子任务继承父 `session_id`，但子 agent ≠ `sessions.agent_id`；会话层无“多 agent”字段 |
| `agent_configs` | 每 agent 的 `system_prompt/model/temperature/max_turns/workspace_path`（`schema.sql:150-175`）；技能经 `agent_skills` 绑定 | 子 run 的 agent 角色/模型/提示词 | 无“子 agent 专用预算/工具白名单/权限模式”配置 |
| `task_mandates` | `scope_json={workspace_path, allowed_tools, write_outputs}`、`policy_version`、`revoked_at`（`schema.sql:828-865`；`TaskMandateService.buildScope:332-339`） | 每任务的工具/工作区授权 | 子任务各自签发：`issue(child)` 用**子 agent 绑定技能**（`TaskMandateService.issue:117-119`），可能比父授权更宽 |
| `task_events` | WB-3b canonical envelope：`run_id/agent_id/session_id/stream_id/stream_seq/correlation_id`（`schema.sql:895-937`） | 事件归属到 task/run/agent | 无 `parent_task_id/parent_agent_id/agent_run_id` 显式字段（`agent_run_id` 可复用 `run_id`） |
| `work_reports` | 结构化报告：`status/summary/deliverables/conclusions/evidence/open_issues/blockers/follow_ups`（`schema.sql:605-624`） | 子任务结果 | 无 `diff_ref/checkpoint_refs/usage/error_code`；worker 复用 `persist_node` 理论会写，但真实落库与 `run_id` 归属未验证（§9） |
| `agent_messages` | 通信审计（`schema.sql:579-601`） | agent 间消息 | 与 AgentRun 无关联；Hub 通信是另一条链路 |
| Redis/进程态 | `_running_tasks`、`_pending_permissions`、`agent_status`（`orchestrator.py:138-148`） | 进程内运行态/许可等待 | 重启即丢；不是审计真源 |

### 1.2 运行时编排现状（M1-E supervisor）

- 入口：`POST /api/v1/tasks/{task_id}/supervise` → Java `TaskServiceImpl.supervise`（`TaskServiceImpl.java:675-770`）在事务内建子任务行、子 Mandate、父子 run（`TaskWriteTxService.prepareSupervise:179-211`），再调 Python `POST /api/v1/tasks/supervisor`。
- 子任务行继承：`child.setSessionId(parent.getSessionId())`（`TaskServiceImpl.java:698`）、`child.setWorkspacePath(parent.getWorkspacePath())`（704）、`child.setParentTaskId(parent.getId())`（707）；**未继承 `token_budget`**（同段无 `setTokenBudget`；`setTokenBudget` 只在 363/366/822 出现）。
- Python：`run_supervisor_task`（`orchestrator.py:4872+`）用 `TaskScheduler`（依赖/排队/并发/超时）调度，`_run_worker_subtask`（`orchestrator.py:4686-4728`）为每个子任务跑**参数化单 agent 图**；worker `thread_id` 为 `{session_id}:{task_id}` 或 legacy 回退（`_task_thread_id:1199-1216`、`_worker_thread_id:1225-1235`）——与父图同 session、不同 checkpoint 命名空间。
- 汇总：`ManagerAgent.aggregate`（`orchestrator.py:4518+`）做冲突裁决 + 汇总；`ManagerAgent` 是**唯一 LLM 语义角色**（`orchestrator.py:4061-4075`）。
- 限额：`SchedulerLimits(max_children_per_parent=4, max_concurrent=4, task_timeout_seconds=600, max_concurrent_per_agent=1)`（`orchestrator.py:4146-4162`）；Java 侧全局并发 `max-concurrent-runs=12`、单用户 `3`（`application.yml:161-162`）；run 心跳 30s（`orchestrator.py:165`）、看门狗 90s 失联（`TaskRunWatchdog.java:30`）。
- 停止：`stop_task` 对 supervisor 父任务级联取消父/子句柄与全部 run 心跳（`orchestrator.py:1782-1819`、`_stop_supervisor_task:1758+`）。

### 1.3 事件与 UI 现状

- 事件：Java `EventStore.resolveTaskScope` 以 `SELECT id, session_id, user_id, agent_id FROM tasks WHERE id=?` 反查归属（`EventStore.java:117-127`）；`agent_id` 是**该 task 行的执行 agent**（子任务即子 agent），`run_id` 可为空；无父归属字段。
- 事件流：同一 session 的父子任务事件进同一条 `session:{id}` 流；没有跨 stream 全序承诺（AG-6 §3.1/§3.4；W-D8 已裁决）。
- UI：`MultiAgentPanel.vue` 以 `parent_task_id` 分组（列表项已含该字段，`TaskServiceImpl.toListItem:1340-1357`），但步骤/状态仍每 **15s** 轮询任务详情（`refresh_ms=15000`、`max_details=24`、`setInterval`，`MultiAgentPanel.vue:52-53, 264-265`）；实时状态来自 WS `agent_status`（`contracts/ws/events.md:97-127`，仅 `agent_id/agent_name/status/task_id/message`，无 run/父归属）。
- 无子 trace 下钻；无“子 run 结果”统一视图；worker 的 assistant 消息、notification、TTS 会进入父会话链路（见 §1.4）。

### 1.4 问题清单（本设计必须回答）

| # | 问题 | 证据 | 风险 |
|---|---|---|---|
| P1 | **worker 只是子任务**，没有独立运行身份 | 子任务=参数化单 agent 图（`orchestrator.py:4066-4075`）；`Subtask` 仅 task_id/agent_id/run_id（`4099-4145`） | UI/审计无法稳定引用“一次子 agent 运行”；重试/并发时归属漂移 |
| P2 | **复用父 session** | 子任务继承 session（`TaskServiceImpl.java:698`）；worker thread 同 session（`orchestrator.py:1212-1216`） | 会话时间线混入子 agent 输出；会话级 agent 归属与子 agent 不一致 |
| P3 | **事件无 parent 归属** | envelope 只有 `run_id/agent_id/session_id/correlation_id`（`schema.sql:895-937`） | 无法按父/子聚合；只能 join `tasks.parent_task_id`，跨重启/跨服务成本高 |
| P4 | **UI 轮询父子结构** | `MultiAgentPanel.vue:52-53,264-265` 15s 拉详情 | 延迟/请求量；子任务秒级完成时展示抖动（源码注释已承认） |
| P5 | **无 worktree/写隔离** | 全仓检索无 worktree 实现；子任务共享父 `workspace_path`（`TaskServiceImpl.java:704`） | 多子 agent 同时写同一工作区会互相覆盖；唯一写者靠派发纪律 |
| P6 | **子预算缺失** | 子任务未继承 `token_budget`；worker state 无 `token_budget`（`_run_worker_subtask:4697-4713`） | 子 run 实际不限预算；父预算无法约束总量 |
| P7 | **状态回调重复/无 run 归属** | worker `persist_node` 用 `state.get("run_id")`（worker state 未设 run_id，`orchestrator.py:866-880`）上报一次；supervisor 又用 `_persist_subtask_status`（`4758-4778`）带 `run_id` 上报一次 | 同一子任务两条状态报告，其中一条无法绑定 run；`reported` 事件语义噪声 |
| P8 | **跨会话副作用** | worker `persist` 将 assistant 消息写入父 session 的 `conversation_logs`（`orchestrator.py:810-855`）；`notify` 为每个子 agent 发 notification/tts/agent_status（`953-1000`）；短期记忆按 `session:agent:{user}:{agent}:s:{session}` 写入（`891-905`） | 用户看到 N 条“任务完成”；子 agent 结论污染会话；记忆桶跨 run 串扰 |
| P9 | **权限可能放宽** | 子 Mandate 用子 agent 技能签发（`TaskMandateService.issue:117-119`）；Python 只对单 agent submit 校验 Mandate（`_validate_mandate:205-240` 调用点 `1309`），worker 路径未校验子 Mandate | 子 agent 工具集可能大于父；权限策略只在单 agent 链路生效 |
| P10 | **许可审批不可持久** | `_pending_permissions` 进程内字典（`orchestrator.py:148`）；WS `tool_permission_request` 只在内存（`2189+`） | 重启/换实例丢失；无审计；子 agent 无统一审批入口 |

### 1.5 设计边界

- 本文**不**定义新的任务状态枚举、不定义新的 WS 事件、不定义 L1 契约；一切以 `tasks/task_runs` 与 canonical 事件日志为既有真源。
- 本文**不**把 supervisor 改写成“自治 agent 团队”；manager-as-tools 是“父保留控制权”的渐进方案。
- 本文**不**做 Agent Teams 市场、远程 A2A、自动合并、跨机器调度。

---

## 2. AgentRun 身份模型

### 2.1 定义

> **AgentRun = 一个 agent 在一次任务尝试中的执行实例**，对应 `task_runs` 的一行；它有稳定的 `agent_run_id`、所属 `task_id/session_id/agent_id`、父 run 引用、角色、状态、预算、工具范围、权限模式、上下文策略与工作区引用。

### 2.2 读模型优先（推荐）

**结论：AgentRun 首先是读模型（projection），不是新表。**

- 数据来源：`task_runs`（run_id/attempt/state/heartbeat/ended_reason）+ `tasks`（status/parent_task_id/agent_id/session_id/workspace_path/token_budget/current_run_id）+ `agent_configs`（role/model/system_prompt）+ `task_mandates`（scope）+ `task_events`（历史）。
- 稳定 ID：`agent_run_id := run_id`。`task_runs.run_id` 已是跨进程唯一 UUID，且回调/心跳/事件均已携带；不需要派生第二套 ID。
- 父引用：`parent_run_id := parent_task.current_run_id`（父任务当前/最近 run）；`parent_task_id := tasks.parent_task_id`；`parent_agent_id := parent_task.agent_id`。
- 组合键：`(task_id, run_id)` 唯一；`task_runs` 已有 `UNIQUE(run_id)` 与 `UNIQUE(task_id, attempt_no)`（`schema.sql:889-891`）。
- 读模型可重建：任意时刻从业务表重算同一 AgentRun；不做回写，不缓存为真源。

**为什么不是新表**：`task_runs` 已是运行态唯一真源；新建 `agent_runs` 会立刻产生“两套 run 生命周期/两套心跳/两套状态”的第二状态源风险，且与 `tasks.parent_task_id` 的双写一致性难以保证（AG-6 §0/§1.3 同一原则）。

### 2.3 字段映射

| 设计字段 | 读模型来源 | 现状是否可得 | 说明 |
|---|---|---|---|
| `agent_run_id` | `task_runs.run_id` | 是 | 一个尝试一个 ID；重试产生新 run_id |
| `parent_run_id` | 父任务 `current_run_id`（或按父 `task_id` 最近 `running` run） | 是（需 join） | 父任务可能重试；建议取“派发时父 run”，由 Java 在子任务创建时固化（可用现有 `task_runs` 查询） |
| `agent_id` | `tasks.agent_id` | 是 | 子任务行即子 agent；supervisor 父任务行是父 agent |
| `parent_agent_id` | 父任务 `tasks.agent_id` | 是（join `tasks.parent_task_id`） | 不新增列 |
| `role` | `agent_configs.name/role_description` + 派发参数 | 部分 | “manager/worker/reviewer”等角色建议放**派发参数/读模型输出**，不新增 DB 枚举 |
| `task_id` | `task_runs.task_id` | 是 | 子任务 = 独立 task 行 |
| `session_id` | `tasks.session_id` | 是 | 子任务继承父 session（现状），设计上保留但需隔离副作用（§4/§7） |
| `workspace/worktree` | `tasks.workspace_path` | 是 | 写类子 run 的 worktree 路径写在这里（§7）；不新增表 |
| `status` | `task_runs.state` + `tasks.status` + 心跳 | 是 | 见 §2.6 派生规则 |
| `budget` | `tasks.token_budget`（父）+ 派发参数（子） | 部分 | 子预算需显式分配；见 D8 |
| `tool_scope` | `task_mandates.scope_json.allowed_tools` ∩ 派发 allowlist | 是（组合） | 读模型输出“有效工具集”，不持久化第二份 |
| `permission_mode` | 全局 `ag_permission_mode` + 派发参数 | 部分 | 子 run 取 `min(parent, child)`；见 D7 |
| `context_policy` | 派发参数（默认 `prompt_refs_only`） | 否 | 读模型输出策略名；若需重启后仍可审计，才考虑 additive 列（§14） |

### 2.4 `agent_run_id` 取值建议

| 选项 | 说明 | 结论 |
|---|---|---|
| **A. 复用 `task_runs.run_id`** | 已有、唯一、回调/心跳/事件已使用；UI/审计可直接引用 | **推荐** |
| B. `task:{task_id}:run:{attempt_no}` 派生 | 可读性好 | 需要跨表生成/校验，且与现回调 `run_id` 不一致，易漂移；不推荐 |
| C. 新 UUID 存 `task_runs` 新列 | 显式“agent run”语义 | 与 `run_id` 1:1，纯冗余；只有未来允许多 agent 共享一个 run 时才需要，当前无此需求 |

**补充**：若未来一个 `task_run` 内出现多个并行 agent（例如同一 run 下的多角色协作），`run_id` 不足以表达，届时再引入 `agent_run_id = run_id:role` 之类的派生键；本卡不预留新列。

### 2.5 何时升级为 additive 列/表（触发条件）

只有满足以下任一条件，才向 AG-ARCH 申请 additive 变更（**本卡不申请**）：

1. `context_policy/tool_scope/permission_mode/parent_run_id` 必须在**重启后、无父任务行可 join**时仍可审计/执行（例如父任务被删除、run 跨会话迁移）；
2. 需要服务端按 `parent_run_id/parent_agent_id` 做 SQL 过滤/分页（事件读端点无法只靠 payload 索引）；
3. 需要 unique-writer 的跨进程租约（见 §7.3），且现有 `task_slots` 无法表达写作用域。

优先顺序：`task_runs` 加可空列 → 独立 `agent_run_meta` 表（1:1，最后手段）→ 不新建状态表。

### 2.6 状态派生（不新增状态机）

| AgentRun 状态（读模型） | 派生规则 |
|---|---|
| `pending` | `task_runs.state='pending'` 或 `tasks.status='planning'` |
| `running` | `task_runs.state='running'` 且心跳新鲜（≤90s，`TaskRunWatchdog:30`） |
| `waiting_input` | `tasks.status='waiting_input'`（plan/clarify 挂起） |
| `stalled` | `task_runs.state in ('pending','running')` 且心跳过期；Java watchdog 会收口为 `ended_reason='restarted'`（`TaskRunService.sweepStaleRuns`） |
| `done/error/cancelled` | `tasks.status` 终态 + `task_runs.ended_reason`（completed/error/cancelled/superseded/revoked） |

**约束**：读模型不得“先写状态再等业务表”；UI/接口返回的 `status` 必须能追溯到 `tasks/task_runs` 的具体字段；事件日志只做证据，不改状态（AG-6 §5.1）。

---

## 3. 编排模式

### 3.1 manager-as-tools 优先

- 父 agent（manager）保留：任务拆解、派发顺序、最终回答、冲突裁决、汇总署名。
- 子 agent 只执行被派发的子任务；不得自行创建“同级/上级”agent；不得直接向用户发最终答复（可产出中间结果）。
- 实现形态：manager 的 LLM 通过 **`delegate` 工具**发起子 run；工具实现负责“创建子任务 + 启动子 run + 返回 agent_run_id”。当前 supervisor（Java 先建子任务行、Python 再编排）是 manager-as-tools 的**特例**（manager 在 Python 之外决定子任务），首版可继续复用。

### 3.2 `delegate` 输入（设计示意，非 L1）

```json
{
  "role": "researcher",
  "agent_id": 12,
  "prompt": "调研 X 的三个方案，输出对比表",
  "constraints": ["只读，不写文件", "最多 3 个来源"],
  "references": [
    {"kind": "message", "id": 901},
    {"kind": "step", "task_id": 42, "step_order": 3},
    {"kind": "artifact", "output_id": 77},
    {"kind": "path", "path": "docs/spec.md", "mode": "read"}
  ],
  "workspace": {"mode": "readonly", "path": null},
  "budget": {"tokens": 20000, "timeout_seconds": 600},
  "tool_allowlist": ["file_read", "web_search"],
  "permission_mode": "workspace_write",
  "result_schema": "agent_run_result_v1"
}
```

要点：

- `prompt` 是唯一“任务说明”入口；`constraints` 是硬约束（权限/只读/数量上限），不得只写在 prompt 里靠模型自觉（调度/权限层必须执行）。
- `references` 只放**引用**（message/step/artifact/path），不放正文；正文由子 run 按需读取（§4.4）。
- `workspace.mode in {readonly, worktree}`；`worktree` 时由 dispatch 层创建（§7）。
- `tool_allowlist` 只能是父有效工具集的**子集**；超出即拒绝派发（D7）。
- `agent_id` 必填；不允许“匿名子 agent”。

### 3.3 `delegate` 输出（设计示意，非 L1）

```json
{
  "agent_run_id": "3f0c9a7d-...",
  "task_id": 88,
  "parent_task_id": 42,
  "agent_id": 12,
  "status": "running",
  "accepted": true,
  "queue_position": 0,
  "limits": {"timeout_seconds": 600, "tokens": 20000}
}
```

- `accepted=false` 时必须带 `reason_code`（`permission_widening`/`workspace_conflict`/`children_limit`/`depth_limit`/`budget_exhausted`/`agent_not_allowed`）。
- 创建子任务的业务写入仍只由 Java 执行（ADR §5 边界）；Python 的 `delegate` 工具必须经 Java 内部端点/回调（§14 L1-C3），**不得直写 `tasks`**。

### 3.4 与现有 supervisor 的关系

| 维度 | 现有 supervisor | manager-as-tools（目标） |
|---|---|---|
| 谁决定子任务 | 调用方（Java API 的 `subtasks`） | 父 agent 的 `delegate` 工具（LLM 决策 + 规则校验） |
| 子任务落库 | Java `supervise` 事务 | Java 内部 delegate 端点（新建 task/run/mandate） |
| 调度 | Python `TaskScheduler` | 同上（复用） |
| 汇总 | `ManagerAgent.aggregate` | 同上（父保留最终回答） |
| 迁移 | 保留 | 新增 `ag_subagent_delegate_enabled` 开关；supervisor 路径不变 |

**首版实现建议**：先让 `delegate` 工具走“内部端点创建子任务 → 复用 `run_supervisor_task` 的单子任务批次”，避免复制一套调度器；等读模型/控制面稳定后再做真正的多轮 delegate。

### 3.5 handoff 备选（不采用于首版）

- handoff = 父把控制权/会话所有权完全交给子 agent，父不再回答。
- 不采用原因：与 Verbot 的“单会话单主 agent + 用户面向父任务”的产品语义冲突；审批/取消/预算归属会转移到子 agent，现有 `tasks/sessions` 模型没有“会话所有权转移”的表达；回滚困难。
- 保留条件：未来出现“专家接管”产品需求，且能定义会话所有权迁移 + 审计 + 回滚，再单独立卡。

---

## 4. 上下文协议

### 4.1 原则

1. **只传任务，不传历史**：父不把完整 `conversation_history`、思考链、工具正文注入子 run。
2. **引用优先**：只传 message_id/step/artifact/path/event 游标；正文按需读取。
3. **默认只回摘要**：子 run 默认返回 ≤2KB 摘要 + 产物/事件引用；完整 transcript 需显式读取。
4. **最小权限上下文**：子 run 的 system prompt 来自自己的 `agent_configs`；父的私有记忆/短期记忆默认不注入。
5. **可审计**：传了什么引用、读了什么 transcript，必须能在事件/结果中追溯（引用 id，不存正文）。

### 4.2 输入协议（逻辑）

```text
AgentRunInput {
  prompt, constraints,
  references[],            # message/step/artifact/path/event cursor
  workspace{mode, path},
  budget{tokens, timeout_seconds},
  tool_allowlist[],        # 父有效集的子集
  permission_mode,         # min(parent, requested)
  result_schema,
  context_policy = "prompt_refs_only"
}
```

- `context_policy` 首版只允许 `prompt_refs_only`；未来可增加 `parent_summary_only`（父自报摘要）与 `readonly_transcript`（显式授权读父 transcript）。
- 子 run 的 `conversation_history` 必须为空数组（现状 worker 已是 `[]`，`orchestrator.py:4706`）；不得把父 `short_term_context` 传入。

### 4.3 输出协议（默认）

- `summary`（≤2KB，纯文本摘要）、`artifacts[]`（output_id/path/哈希）、`evidence[]`（step/tool_call/event 引用）、`open_issues[]`、`usage`。
- 完整工具轨迹/消息正文不随结果返回；父可按 `agent_run_id` 读取子 trace（§4.4）。

### 4.4 按需读取 transcript

- 读路径：既有 `GET /tasks/{id}`（步骤）+ WB-3c 的 `GET /tasks/{id}/events`、`GET /sessions/{id}/events`（canonical 事件）+ `GET /sessions/{id}/messages`（消息）。
- 默认 UI 不展示 raw transcript；只有“查看详情/审计”动作才拉取，并做脱敏（不显示密钥/完整命令/绝对路径）。
- 不新增 WS；transcript 是拉取式只读。

### 4.5 当前差距（必须显式修正）

| 差距 | 证据 | 设计处理 |
|---|---|---|
| worker 写父会话消息 | `persist_node` 将 assistant 消息回调到父 session（`orchestrator.py:810-855`） | 子 run 的 assistant 中间消息默认**不落父会话**；只落子任务结果/事件；若要保留，需 `metadata.subagent=true` + 前端折叠（后续卡） |
| worker 发通知/TTS | `notify_node` 每个 worker 都发 `task_done`/`tts_request`/`agent_status`（`953-1000`） | 子 run 不直接通知用户；由父任务统一通知；worker 只更新自身 agent 状态（或完全由读模型投影） |
| worker 写短期记忆 | `_remember_turn` 用子 agent + 父 session 键（`891-905`） | 子 run 默认 `memory_enabled=false`；或写入子 session 命名空间（不污染父） |
| 子预算缺失 | 子任务无 `token_budget`，worker state 无该字段 | 派发时必须分配预算（≤父剩余）；超出即 `budget_exhausted`（D8） |

---

## 5. 控制面

### 5.1 能力矩阵

| 能力 | 首版 | 语义 | 依赖 | 不新增 WS |
|---|---|---|---|---|
| `list` | 是 | 按父任务列子 AgentRun（读模型） | `GET /tasks` + `parent_task_id`（已存在）；建议 additive `GET /tasks/{id}/agent-runs` | 是 |
| `read` | 是 | 读单个 AgentRun 状态/结果/事件游标 | `GET /tasks/{id}` + WB-3c events | 是 |
| `wait` | 是（服务端建议） | 等待 run 终态或超时；返回最新状态 | 读模型 + 事件游标；服务端长轮询/客户端轮询二选一 | 是 |
| `send` | 第二期 | 向运行中的子 run 发追加指令 | 现有 `/tasks/{id}/input`、`/steer`、`/clarify` 语义 | 是 |
| `stop` | 第二期 | 停止子 run（可选级联） | 现有 `/tasks/{id}/stop` + Python `stop_task` 级联 | 是 |

**实现顺序**：`list/read/wait`（只读）→ `send`（复用 steer/input）→ `stop`（复用 stop）；每一期都要有权限与审计。

### 5.2 状态机（读模型，不是新状态机）

```text
pending ──dispatch──> running ──ok──> done
   │                    │  │
   │                    │  ├─error──> error
   │                    │  ├─cancel─> cancelled
   │                    │  └─timeout> error(timeout)  # 契约无 timeout 状态，映射为 error
   │                    └─waiting_input（plan/clarify 挂起）
   └─superseded(cancelled)/revoked(cancelled)
```

- 状态名一律以 `tasks.status` 与 `task_runs.state/ended_reason` 为准；读模型不引入 `paused/resuming` 等新枚举。
- `waiting_input` 只用于真正的图挂起（plan/clarify）；子 run 默认不允许 plan 模式（派发时可禁用），避免子任务等待用户确认造成父任务卡死。
- `timeout` 在 `tasks.status` 映射为 `error`（现状 `_CONTRACT_TASK_STATUS["timeout"]="error"`，`orchestrator.py:4090-4099`）。

### 5.3 心跳与租约

- 现状：Python 每 30s 调 `POST /api/v1/callback/tasks/{task_id}/runs/{run_id}/heartbeat`（`orchestrator.py:165,257-278`）；Java 90s 无心跳判失联（`TaskRunWatchdog:30`），`sweepStaleRuns` 收口为 `restarted`。
- AgentRun 直接复用该心跳/租约；不新增租约表。
- 子 run 必须携带自己的 `run_id` 心跳；supervisor 父 run 心跳覆盖整段编排（现状已做，`orchestrator.py:4936`）。
- 读模型判定 `stalled` 必须用**服务端时间**（`heartbeat_at`），不用客户端时间（AG-6 §3.6）。

### 5.4 取消级联

- 父取消 → 子全部取消（现状 `_stop_supervisor_task` 已做父/子句柄 + run 心跳级联，`orchestrator.py:1758+`）。
- 子失败 → 父收 `partial`，不得伪造 `done`（`_build_subtask_report` 已把失败映射为 error，`4737-4757`）；父汇总必须带 `sources`，未完成项进 `open_issues`（`ManagerAgent.aggregate` 已保留来源，`4518+`）。
- 子取消不自动重试；重试由父/用户显式动作；重试产生新 `run_id`（新 AgentRun），旧 run 保留。
- `stop` 的权限：只有任务所有者/leader 可停；子 agent 不能停父/同级。

### 5.5 并发/嵌套/超时（首版上限）

| 维度 | 首版建议 | 来源/现状 |
|---|---|---|
| 单父子 run 数 | ≤4 | `SchedulerLimits.max_children_per_parent=4`（`orchestrator.py:4150-4153`） |
| 单批次并发 worker | ≤4 | `SchedulerLimits.max_concurrent=4`（4154-4155） |
| 单 agent 并发 | ≤1 | `SchedulerLimits.max_concurrent_per_agent=1`（4158-4161） |
| 嵌套层数 | ≤2（父→子；子不得再派发） | **本设计新增建议**；现状无限制（`tasks.parent_task_id` 可链式） |
| 单子任务超时 | 600s | `SchedulerLimits.task_timeout_seconds=600`（4156-4157） |
| 父编排总超时 | 建议 1800s（未实测） | 现状按批次最小剩余预算（`_batch_timeout_seconds`），无父总超时 |
| Java 全局/单用户并发 | 12 / 3 | `application.yml:161-162`（`TaskDispatchLimiter`） |
| 子 token 预算 | 必须 ≤ 父剩余预算（按派发分配） | 现状缺失（P6） |

- 嵌套限制建议由 **dispatch 层**校验（Java 建子任务前检查 `parent_task_id` 链深度 ≤2），Python 侧再做一次防御；两层都拒绝才算数。
- **现状缺口**：Java `supervise` 在创建子任务行前**不校验** ≤4（`SubtaskSpec` 无数量约束，`TaskServiceImpl.java:675-770`）；Python `TaskScheduler.add_many` 超限时抛错（`orchestrator.py:4187-4209`），此时子任务行已由 Java 建好，可能留下未执行的行。WB-7/WB-8 应把“数量/深度校验前移到 Java 事务内”列为验收项。
- 超时/取消/预算耗尽都写 `error`/`cancelled` + `ended_reason`，不新增状态。

### 5.6 与现有端点映射

| 控制面动作 | 现有端点/实现 | 备注 |
|---|---|---|
| list | `GET /api/v1/tasks`（含 `parent_task_id`，`TaskServiceImpl.toListItem`） | 需按父过滤/分页；读模型可先在前端聚合 |
| read | `GET /api/v1/tasks/{id}` + WB-3c `GET /tasks/{id}/events` | 事件端点是 WB-3c 交付，不在本卡定义 |
| wait | 无专用端点 | 建议客户端轮询 read（首版），不新增服务端长轮询 |
| send | `POST /api/v1/tasks/{id}/input`（挂起续跑）、`/steer`（运行中插话）、`/clarify` | 子 run 首版禁用 plan/clarify，只保留 steer/input 的“追加指令”语义 |
| stop | `POST /api/v1/tasks/{id}/stop` → Python `stop_task` | 级联已实现 |

---

## 6. 事件归属

### 6.1 字段与进入方式

| 字段 | 现状 | 建议 |
|---|---|---|
| `agent_id` | `task_events.agent_id`，Java 从 `tasks.agent_id` 反查（`EventStore.resolveTaskScope:117-127`） | 保持；子任务行即子 agent，天然正确 |
| `agent_run_id` | = `task_events.run_id`（列已存在） | **不新增列**；读端点/投影用 `run_id` 作为 agent_run_id |
| `parent_agent_id` | 无 | 由 Java 在 ingest 时按 `tasks.parent_task_id → tasks.agent_id` 派生，写入 payload 可选键；**不采信回调自报** |
| `parent_task_id` | 无 | 同上；payload 可选键（子任务 envelope 的 `task_id` 已有，父 id 需派生） |
| `turn_id` | 无 | 映射现有 `step_order`/`round`；不新增列 |
| `step_id` | 现有 `step_order`（`task_steps`） | 沿用；事件 payload 已有 `step_order` |
| `tool_call_id` | 现有 `tool_result_events.tool_call_id` / 事件 payload | 沿用 |

### 6.2 为什么先放 payload 而不是加列

- 事件读端点（WB-3c）按 `stream_id/seq` 分页；父子聚合可以在客户端/投影层完成，不要求服务端按 `parent_agent_id` 过滤。
- 加列会扩大 L1 面（DDL/索引/回填），且当前没有“必须 SQL 过滤父”的证据；payload 可选键可向后兼容（消费者忽略未知键，AG-6 §2.4）。
- 若 WB-7 的读模型证明需要服务端过滤（例如大 session 下钻性能不足），再申请 additive 列（§14 DB-D3）。

### 6.3 stream 分工

- 一个事件只进一个 stream：`session:{session_id}`（有会话）或 `task:{task_id}`（legacy）；**不复制事件到父/子两个 stream**（AG-6 §3.1）。
- 父子事件天然同 session 流（子任务继承父 session）；顺序只保证 per-stream，**不做跨 stream 全序**（W-D8）。
- UI 投影按 `(parent_task_id, agent_run_id, agent_id)` 分组；组内按 `seq`；跨组不比较先后。
- 不新增“子 agent 专用总线/stream”；需要独立视图时用查询过滤，不复制数据。

### 6.4 事件类型策略

- **不新增事件类型**（首版）：子 run 生命周期用现有 `run_started/run_ended/reported/task_step_*/tool_call_*` + `agent_id/run_id/parent_*` 表达。
- 若确需 `subagent_started/subagent_finished/subagent_error`，只作为 **L1 候选清单**交 AG-ARCH（§14 L1-C1），本卡不登记、不实现；在批准前用 `run_*` 事件 + 归属字段替代。
- `subagent` 语义不得新造第二套“开始/结束”事件与 `run_*` 双写（会重复计数）。

### 6.5 UI 分组与去重

- 子 trace：按 `agent_run_id` 过滤事件（`run_id`），按 `seq` 排序；父 trace 按 `task_id` 过滤。
- 同一事件只显示一次；父子视图共享同一事件数据，不复制。
- `agent_status`（WS）只用于实时状态；历史/下钻一律走 REST 事件，不用 WS 回放。

---

## 7. 隔离与写冲突

### 7.1 工作区策略（派发参数）

| 模式 | 适用 | 行为 |
|---|---|---|
| `readonly` | 检索/分析/评审类子 run | 共享父工作区，工具层只允许读；禁止写文件/执行副作用命令 |
| `worktree` | 写代码/产物的子 run | 为子 run 创建独立 git worktree + branch；子 run 的 `tasks.workspace_path` 指向该目录 |
| `shared_write`（不推荐） | 单写者且无并发 | 仅当 unique-writer 声明覆盖全工作区且无其他写者；首版默认禁止 |

- 现状所有子任务共享父 `workspace_path`（`TaskServiceImpl.java:704`）；`worktree` 模式是新增实现（WB-11），不改变现有 supervisor 默认行为（flag 关闭）。
- `tasks.workspace_path` 已存在，可直接存 worktree 路径，**不新增表/列**；派发参数另存 `workspace_ref`（读模型输出）。

### 7.2 worktree/branch 生命周期（设计）

```text
create:  父工作区必须是 git repo；worktree 根 = <ag_worktree_root>/<parent_task_id>/<child_task_id>，
         默认放在工作区**之外**（如 %LOCALAPPDATA%/Verbot/worktrees，或 settings.ag_worktree_root）；
         不放工作区内 .verbot（该目录属排除/敏感目录，见 ai-python/app/workspace/paths.py:50-58）。
         branch = agent/<parent_task_id>-<child_task_id>-<run_id 前 8 位>;
         写入 tasks.workspace_path（子任务行）。
run:     子 run 只在该目录读写；工具层校验路径必须在该 worktree 根内（复用 sandbox_guard 根目录机制）。
finish:  终态后保留 worktree（供评审/合并），记录 diff 引用（文件清单/补丁哈希），不自动合并。
cleanup: 父任务终态 + 保留期（建议 7 天，未实测）后删除 worktree/branch；删除前必须有“已合并/已放弃”标记。
```

- 不使用 `git reset/clean` 等破坏性操作；失败时保留现场。
- 同一父任务的多个写子 run 各自独立 worktree；不得共用 branch。
- 非 git 工作区：回退 `readonly` 或拒绝写类派发（`workspace_not_git`）。

### 7.3 unique-writer 作用域

- 派发参数声明 `write_scope`：`{mode: "files", paths: [...]}` 或 `{mode: "workspace"}`。
- 校验层（Java dispatch + Python 防御）维护“活跃写作用域”集合；**重叠即拒绝**（`workspace_conflict`），不自动排队/自动合并。
- 作用域释放：子 run 终态（done/error/cancelled/timeout）即释放；进程崩溃由心跳/看门狗收口后释放。
- 首版可用进程内/Redis 锁 + `task_slots` 扩展；跨进程租约表是**条件性 L1**（§14 DB-D3），不在本卡建表。

### 7.4 只读共享

- 只读子 run 可共享父工作区；工具层强制只读（`file_write/shell_exec` 等禁止，或 `permission_mode=read_only`）。
- 只读 run 不得创建 worktree（避免目录膨胀）；其产出只能是摘要/引用，不落文件。
- 只读共享不产生写冲突，不需要 unique-writer。

### 7.5 合并/评审/清理

- 合并是**显式动作**：由用户或 leader agent 发起；先评审 diff，再合并到父分支；禁止自动合并（与 G3“不假装完成”一致）。
- 评审输入：`diff_ref`（文件清单/补丁哈希）+ 子 run 结果 + 验证结论；评审记录进审计（事件/报告），不改任务状态机。
- 清理：worktree 删除必须记录 `cleanup` 审计；未合并的 worktree 不得静默删除。
- 冲突：合并冲突默认拒绝并保留现场，交用户/leader 决策。

### 7.6 当前差距与不做的事

- 现状无 worktree、无唯一写者校验（P5）；本卡只设计，不创建 worktree、不跑 git 命令。
- 不做“自动合并/自动清理/跨机器 worktree”；不做 Agent Teams 市场。

---

## 8. 权限

### 8.1 继承只收紧

- 子 run 的有效权限 = `min(父 permission_mode, 子请求 permission_mode)`；有效工具集 = `父 mandate.allowed_tools ∩ 子 agent 技能 ∩ 派发 tool_allowlist`。
- 父 mandate 撤销 → 子 run 在安全点重校验并停止（复用 `_assert_mandate_active`，`orchestrator.py:196-203`、`712`）。
- 子 agent 不得提升权限：不得申请父没有的 `danger_full_access`；不得把 `workspace_write` 提升为 `danger_full_access`。
- 现状风险：子 Mandate 用子 agent 技能单独签发（`TaskMandateService.issue:117-119`），可能比父宽；必须在派发时求交集并拒绝 `permission_widening`。

### 8.2 审批集中 leader

- 审批入口只有一个：leader（父任务）会话；子 run 的 `ask` 决定上报给 leader，不直接打扰用户（除非 leader 选择转发）。
- 审批范围/有效期显式：`allow_once` / `allow_task`（仅本次子 run）/ `deny`；跨子 run 不复用“allow_task”。
- `tool_permission_request` 现有 WS 事件继续使用（不新增 WS）；子 run 的请求必须带 `agent_run_id` 归属（payload 扩展，见 §14 L1-C4）。
- 审批超时按拒绝（现状已实现：`orchestrator.py:2390-2414`，默认 120s）。

### 8.3 headless `ask` → deny

- 无交互审批人（headless/定时/嵌套子 run）时：`ask` 一律转 `deny`，带 `reason_code=no_approver`；不得默认放行。
- headless 判定：派发参数 `interactive=false` 或父任务本身无会话/无前端在线；由调度层显式传入，不靠“猜”。
- `deny` 不重试、不自动降级为 `allow`；子 run 返回 `blocked` + 建议。

### 8.4 工具白名单

- 三层交集：`agent_skills`（技能绑定）→ `task_mandates.scope_json.allowed_tools`（任务授权）→ 派发 `tool_allowlist`。
- 未知工具 fail-closed（`permission_policy` 对未知工具拒绝，`permission_policy.py:70-95`）。
- 子 run 不得调用“管理类工具”（delegate/stop 其他 run/修改权限）；管理工具只对 leader 开放。
- 现状 worker 未校验子 Mandate（P9）；WB-10 必须补上 `_validate_mandate` 等价的子 run 校验。

### 8.5 审计

- 每个许可请求/决定写 `permission_requested/permission_decided`（WB-3d 登记，当前 `planned`，`contracts/events/canonical-events.yaml:223-236`），带 `agent_id/run_id/parent_*` 归属与 `decided_by`。
- 审批结果不得只存在内存：进程内 future 只做等待，事件是审计真源（AG-6 §2.3）。
- 审计不含密钥/完整命令/正文；只存 `args_digest/args_chars/risk/reason_code`。

### 8.6 当前差距

| 差距 | 证据 | 处理 |
|---|---|---|
| 策略开关默认关闭 | `ag_permission_enabled=False`（`config.py:247`） | 子 run 权限校验必须在 WB-10 默认开启（或随子 agent 开关显式开启），不能依赖旧开关 |
| 子 Mandate 未在 Python 校验 | worker 路径无 `_validate_mandate` | WB-10 在子 run 启动前校验 |
| 审批只存内存 | `_pending_permissions`（`orchestrator.py:148`） | 事件审计 + 重启后过期拒绝 |
| 子工具集可能更宽 | 子 Mandate 用子 agent 技能签发 | 派发时求交集并拒绝扩权 |

---

## 9. 结果协议

### 9.1 字段（`agent_run_result_v1`，设计示意）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `agent_run_id` | string | 是 | = `task_runs.run_id` |
| `task_id` | int | 是 | 子任务 id |
| `parent_task_id` | int | 是 | 父任务 id |
| `agent_id` | int | 是 | 子 agent id |
| `status` | enum | 是 | `done/error/cancelled/timeout/blocked`（映射契约状态，不新增 `tasks.status`） |
| `summary` | string | 是 | ≤2KB 摘要；不含正文/密钥 |
| `artifacts` | array | 否 | `{output_id, file_name, size, sha256_prefix}` 引用 |
| `diff` | object | 否 | `{ref, files_changed, insertions, deletions, base_commit}`；worktree 模式必填 |
| `checkpoint_refs` | array | 否 | `{thread_id, checkpoint_id?, node, step_order}`；不可得则空并标 `unavailable` |
| `conflicts` | array | 否 | `{topic, detail, sources[]}`（来自 ManagerAgent.arbitrate） |
| `usage` | object | 否 | `{input_tokens, output_tokens, llm_calls, duration_ms, is_estimated}` |
| `error` | object | 否 | `{code, message_chars, message_sha256, retryable}`；不存完整堆栈 |
| `open_issues` | array | 否 | 未完成/需人工关注项 |
| `evidence` | array | 否 | step/tool_call/event 引用 |

### 9.2 与 `work_reports` 对齐

- 现有 `work_reports` 已有 `status/summary/deliverables/conclusions/evidence/open_issues/blockers/follow_ups`（`schema.sql:605-624`），可作为结果落库载体；新增字段优先放 `deliverables/evidence` JSON，不急于加列。
- 若需要结构化 `diff/usage/error_code`，可作为 `evidence`/`deliverables` 的约定键，或对 `work_reports` 做 additive 列（§14 DB-D4），本卡不申请。
- 子 run 必须**系统写入** `work_reports`（worker 复用 `persist_node`，理论会写；但字段不含 `diff/checkpoint_refs/usage/error_code`，且真实落库未验证）；WB-8 把“结果落库 + 新字段”作为验收项。

### 9.3 失败/冲突/部分完成

- 子失败：`status=error` + `error.code`；父汇总标记 `partial`，不伪造 `done`。
- 子超时：`status=timeout`（读模型），契约任务状态映射 `error`；父继续汇总其余结果。
- 冲突：`ManagerAgent.arbitrate` 输出 `conflicts[]`，父汇总必须带来源；冲突不自动裁决为“正确”，交用户/leader。
- 假完成：有写类工具但无 `verification_result` 的子 run 不得 `completed=true`（沿用 AG-6 §7.4）；父汇总不得把未验证子结果当完成。

### 9.4 校验

- 结果 payload ≤16KB（与事件同限）；超限拒绝，不截断冒充完整。
- `agent_run_id/task_id/parent_task_id/agent_id` 必须与业务表一致（Java 反查校验，不采信自报）。
- 摘要不得包含密钥/完整命令/绝对路径（沿用事件脱敏规则）。

---

## 10. UI 投影

### 10.1 首版范围（D9）

- agent 列表：按父任务分组，展示 `agent_run_id/agent_id/role/status/progress/当前步骤`。
- 状态：来自读模型（`tasks/task_runs`）+ 现有 `agent_status` WS 增量；不新增 WS。
- 子 trace 下钻：按 `agent_run_id` 过滤事件/步骤；只读。
- 汇总：父任务汇总（summary/conclusions/conflicts/open_issues）+ 子结果列表。
- **不做**：发消息/停止/Worktree 管理/自动合并（第二期）。

### 10.2 投影模型

```text
ParentTaskView {
  parent_task_id, status, summary,
  agents: AgentRunView[],
  conflicts: [...], open_issues: [...]
}
AgentRunView {
  agent_run_id, agent_id, role, status,
  progress, current_step,
  summary?, artifacts?, diff_ref?, usage?,
  event_cursor, last_seq
}
```

- 数据获取：`GET /tasks?parent_task_id=...`（若后端支持）或前端按现有列表过滤 + `GET /tasks/{id}`；事件用 WB-3c 端点。
- 不允许前端自行“猜”父子关系：以 `parent_task_id`/`agent_run_id` 为准。
- 轮询策略：首版保留 15s 轮询作为兜底（`MultiAgentPanel.vue:52-53`）；WB-3c/5 就绪后改为事件增量 + 低频对账；不新增 WS。

### 10.3 子 trace 下钻

- 入口：AgentRun 行 → 抽屉/面板；内容：步骤、工具调用、权限、验证、checkpoint 摘要。
- 默认折叠失败/完成；详情按需展开；事件按 `seq` 排序展示。
- 不显示 raw LLM CoT、不显示完整 prompt/正文；只显示步骤描述、工具名、参数摘要、结果摘要。

### 10.4 不默认展示 raw CoT

- 默认视图只有任务/步骤/工具/状态/摘要；LLM 思考链不进入事件（AG-6 未定义 CoT 事件）。
- 若未来提供“调试视图”，必须显式开启、按租户/用户权限、做脱敏，且不作为产品默认。

### 10.5 降级

- 事件 API 不可用 → 回退现有任务详情/轮询；不阻塞任务执行。
- 读模型字段缺失 → 显示 `unknown`，不推断状态。
- 子 agent 无事件 → 只显示任务状态与结果摘要，不伪造 trace。

---

## 11. 迁移与回滚

### 11.1 总原则

- **additive 优先**：新字段可空/有默认；旧代码路径不变。
- **flags 默认 false**：所有子 agent 新行为由开关控制；关闭时等价当前 supervisor/worker。
- **业务表仍是权威**：读模型/投影不回写；事件只追加。
- **回滚不破坏数据**：保留新增列/字段；不 drop、不回滚业务行。

### 11.2 建议开关（命名示意，WB-7+ 实现时定稿）

| 开关 | 默认 | 作用 | 回滚 |
|---|---|---|---|
| `ag_subagent_enabled` | false | 子 agent 运行时总开关（读模型/控制面/派发） | 置 false，回到现状 |
| `ag_subagent_delegate_enabled` | false | manager-as-tools `delegate` 工具 | 置 false，仅保留 supervisor |
| `ag_subagent_context_isolation` | true（随总开关） | 子 run 不写父会话/通知/记忆 | 置 false，恢复旧副作用（不推荐） |
| `ag_subagent_permissions` | false | 子 run 权限交集/审批集中/headless deny | 置 false，回到父任务权限 |
| `ag_subagent_worktree` | false | 写类子 run 独立 worktree | 置 false，共享工作区 |
| `ag_subagent_budget_split` | false | 子预算分配/总量约束 | 置 false，子 run 不限额（现状） |

### 11.3 阶段

| 阶段 | 内容 | 出口条件 | 回滚 |
|---|---|---|---|
| P0 签字 | D1-D10 批准 | 用户/AG-ARCH 签字 | 不实施 |
| P1 读模型 | AgentRun 投影 + 事件归属（payload） | 只读验证：父子/run/agent 对账 100% | 关读接口/字段，无 schema 影响 |
| P2 控制面只读 | list/read/wait | 与 `tasks/task_runs` 对账；无第二真源 | 关端点 |
| P3 delegate | manager-as-tools + 结果协议 | 子任务落库/结果/审计闭环；旧 supervisor 回归绿 | 关 `delegate`，回 supervisor |
| P4 权限 | 交集/集中审批/headless deny | deny 路径可复现；无扩权 | 关权限开关 |
| P5 worktree | 写隔离/unique-writer | 冲突拒绝可复现；清理审计 | 关 worktree 开关 |
| P6 控制面写 | send/stop | 取消级联/审批审计 | 关端点/开关 |
| P7 UI | 子 trace 下钻/汇总 | 真壳验证；回退旧面板 | 前端开关/旧组件 |

> 本卡只做设计；以上阶段是 WB-7+ 的实施建议，未执行。

### 11.4 回滚矩阵

| 触发 | 回滚动作 | 数据影响 | 业务影响 |
|---|---|---|---|
| 读模型与业务表不一致 | 停读接口/投影，回退前端旧面板 | 无 | 无（仍走 tasks/WS） |
| delegate 创建子任务失败 | 关 `delegate`，回 supervisor | 已建子任务按 error 收口 | 父任务可重试 |
| 权限交集导致子任务大面积 deny | 关权限开关，回父任务权限 | 无 | 子任务恢复旧行为（但仍有扩权风险，需修复而非长期关闭） |
| worktree 创建失败/磁盘不足 | 关 worktree，回共享工作区 | 已建 worktree 保留/人工清理 | 写并发风险回归，需降并发 |
| 事件归属字段错误 | 忽略 payload 键/停读 | 无 | 无 |
| 子预算分配导致任务失败 | 关预算开关，恢复不限额 | 无 | 成本风险回归 |

---

## 12. 决策清单 D1-D10

> 每项给出推荐/备选、理由、影响面、回滚、签字人、是否阻塞。**未签字前不实现子 agent 运行时。**

### D1 · AgentRun 身份：读模型 vs 新表

| 项 | 内容 |
|---|---|
| **推荐** | **读模型优先**：`agent_run_id = task_runs.run_id`；父子由 `tasks.parent_task_id`；不新建 `agent_runs` 表；只有 §2.5 条件成立才申请 additive 列（优先 `task_runs` 加可空列） |
| 备选 | （a）立即在 `task_runs` 加 `parent_run_id/context_policy/tool_scope/permission_mode`；（b）新建 `agent_runs` 表 |
| 理由 | `task_runs` 已是“运行态唯一真源”；新表/双写会产生第二状态源；`run_id` 已贯穿回调/心跳/事件；读模型可重建、可回滚 |
| 影响面 | Java 读 DTO/查询；前端读模型；无 DB 变更（本卡） |
| 回滚 | 删除读 DTO/停接口；无 schema 影响 |
| 签字人 | AG-ARCH + 主控 |
| 是否阻塞 | **是**（WB-7 前置） |

### D2 · 编排模式：manager-as-tools vs handoff

| 项 | 内容 |
|---|---|
| **推荐** | **manager-as-tools**：父保留最终回答/汇总；`delegate` 工具创建子 run；现有 supervisor 保留为兼容路径；handoff 后续再议 |
| 备选 | （a）handoff（控制权转交）；（b）保持纯 API 编排（无 LLM 决策） |
| 理由 | 与 Verbot “父任务对用户负责”一致；审批/取消/预算归属清晰；现有 `ManagerAgent` 已是 manager 模式；handoff 缺少会话所有权模型 |
| 影响面 | Python 编排/工具；Java 内部 delegate 端点（L1-C3）；无 DB |
| 回滚 | 关 `ag_subagent_delegate_enabled`，回 supervisor |
| 签字人 | AG-ARCH + 主控 |
| 是否阻塞 | **是**（WB-8） |

### D3 · 子上下文：prompt+引用 / 不传全历史 / 只回摘要

| 项 | 内容 |
|---|---|
| **推荐** | 只传 `prompt + constraints + references[]`；不继承父 `conversation_history`/CoT；默认只回 ≤2KB 摘要 + 产物/事件引用；transcript 按需只读；子 run 默认不写父会话/通知/短期记忆 |
| 备选 | （a）继承最近 N 轮；（b）传完整父 transcript；（c）共享父短期记忆 |
| 理由 | 隔离上下文、避免污染/串扰；降低 token；符合“引用而非正文”；现有 worker 已传空历史，差在旁路副作用 |
| 影响面 | Python worker state/记忆/通知/conversation 回调；prompts；无 DB |
| 回滚 | `ag_subagent_context_isolation=false` 恢复旧副作用（不推荐长期） |
| 签字人 | SE-0 + AG-ARCH |
| 是否阻塞 | **是**（WB-8/WB-10） |

### D4 · 结果协议字段

| 项 | 内容 |
|---|---|
| **推荐** | `{agent_run_id, task_id, parent_task_id, agent_id, status, summary, artifacts[], diff, checkpoint_refs[], conflicts[], usage, error, open_issues[], evidence[]}`；落 `work_reports`（新增键优先放 JSON） |
| 备选 | （a）自由文本摘要；（b）新建结果表；（c）直接复用 `work_reports` 旧字段不扩展 |
| 理由 | 父子/审计/UI 都需要稳定引用；与现有 `work_reports` 大部分重合；不存正文/堆栈 |
| 影响面 | Python `_build_subtask_report`；`POST /callback/reports` payload additive；UI |
| 回滚 | 旧消费者忽略新键；无 schema 影响 |
| 签字人 | AG-ARCH |
| 是否阻塞 | **是**（WB-8） |

### D5 · 事件归属与 stream

| 项 | 内容 |
|---|---|
| **推荐** | `agent_id` 保持 Java 反查；`agent_run_id = run_id`（已有列）；`parent_task_id/parent_agent_id` 写入 payload 可选键（Java 派生）；`turn_id/step_id/tool_call_id` 沿用现有 `step_order/tool_call_id`；单 stream + 归属过滤；不新增 WS；不做跨 stream 全序；首版不新增事件类型 |
| 备选 | （a）`task_events` 立即加 `parent_agent_id/parent_run_id` 列；（b）每 agent 一个 stream；（c）新增 `subagent_*` 事件 |
| 理由 | 兼容现有 envelope；避免 DDL/索引扩张；WB-3c 已按 stream 分页；父子聚合可在投影层完成 |
| 影响面 | Java `EventStore` payload 注入；`contracts/events` 可选键；前端分组 |
| 回滚 | 忽略 payload 键；无 schema 影响 |
| 签字人 | AG-ARCH |
| 是否阻塞 | **是**（WB-7） |

### D6 · 写隔离

| 项 | 内容 |
|---|---|
| **推荐** | 写类子 run：独立 git worktree + branch（`tasks.workspace_path` 存路径）；只读子 run：共享父工作区只读；unique-writer 作用域在派发参数声明、冲突默认拒绝、不自动合并；合并/评审/清理显式化 |
| 备选 | （a）共享工作区 + 文件锁；（b）patch/overlay 隔离；（c）不做隔离（现状） |
| 理由 | 多写并发覆盖是确定性风险；worktree 是 git 原生隔离；路径可复用现有列；文件锁跨进程不可靠 |
| 影响面 | Python workspace/dispatch；Java 子任务 `workspace_path`；文件系统；测试 |
| 回滚 | 关 `ag_subagent_worktree`，回共享工作区（需降并发） |
| 签字人 | 主控 + AG-ARCH |
| 是否阻塞 | **是**（WB-11；可与 WB-9/10 并行准备，但写类子 run 上线前必须完成） |

### D7 · 权限

| 项 | 内容 |
|---|---|
| **推荐** | 只收紧：有效工具集 = 父 mandate ∩ 子 agent 技能 ∩ 派发 allowlist；权限模式取 `min(parent, child)`；审批集中 leader；headless `ask`→`deny`（`no_approver`）；子 agent 不得放宽/自我审批；`permission_requested/decided` 审计 |
| 备选 | （a）子 agent 独立审批（直接问用户）；（b）沿用子 Mandate 独立签发（现状，可能扩权）；（c）默认 allow |
| 理由 | 最小权限；现有子 Mandate 可扩权（P9）；许可超时已 deny（现状可复用）；审计需要事件 |
| 影响面 | `permission_policy`/orchestrator/Java mandate/WS 许可卡（leader）/事件 |
| 回滚 | 关 `ag_subagent_permissions`，回父任务权限（扩权风险回归，需修复） |
| 签字人 | 主控 + AG-ARCH |
| 是否阻塞 | **是**（WB-10；写/执行类子 run 上线前必须完成） |

### D8 · 并发/嵌套/超时

| 项 | 内容 |
|---|---|
| **推荐** | 沿用 `SchedulerLimits`：≤4 子/父、≤4 并发、≤1/agent、600s/子；新增嵌套 ≤2 层、父总超时 1800s（建议）、子预算 ≤ 父剩余；取消级联；子失败→父 partial |
| 备选 | （a）提高上限；（b）允许无限嵌套；（c）子 run 不设预算（现状） |
| 理由 | 与现有调度器/Java 并发上限一致；嵌套限制防止递归爆炸；子预算缺失是现状硬缺口（P6） |
| 影响面 | `SchedulerLimits`/Java dispatch/预算；配置开关 |
| 回滚 | 恢复旧限额/关预算开关 |
| 签字人 | 主控 |
| 是否阻塞 | **是**（WB-8/WB-13） |

### D9 · UI 首版范围

| 项 | 内容 |
|---|---|
| **推荐** | 列表 + 状态 + 子 trace 下钻 + 汇总；不做发消息/停止/Worktree；不默认展示 raw CoT；复用 WB-5 事件组件与现有 WS；事件 API 不可用回退旧面板 |
| 备选 | （a）全控制 UI；（b）只做列表；（c）等事件化完成后一次性做 |
| 理由 | 只读投影风险最低；控制面需要权限/审计先就绪；WB-5 已规划 trace 组件 |
| 影响面 | 前端组件/轮询；无后端新 WS |
| 回滚 | 保留旧 `MultiAgentPanel` |
| 签字人 | 主控 |
| 是否阻塞 | **否**（可分期） |

### D10 · 迁移/回滚

| 项 | 内容 |
|---|---|
| **推荐** | 全 additive；flags 默认 false；旧 supervisor/worker 行为不变；回滚只关开关；不 drop 列/表；不新增 WS/状态枚举 |
| 备选 | （a）big-bang 切换；（b）先改默认行为再补开关 |
| 理由 | 子 agent 是高风险能力；可回滚是上线前提；旧路径必须可对照 |
| 影响面 | 配置/测试/运维；无 DB（本卡） |
| 回滚 | 见 §11.4 |
| 签字人 | AG-ARCH + 主控 |
| 是否阻塞 | **是**（所有 WB-7+） |

---

## 13. WB-7+ 实现卡清单与依赖

> 以下为**建议拆分**，不是已派发；每卡独立签字/独立 worktree/独立验收。

| 卡 | 内容 | 主要文件（预估） | 依赖 | 出口条件 |
|---|---|---|---|---|
| **WB-7** | AgentRun 读模型 + 事件归属（payload 可选键；读 DTO；不做新表） | Java `task` 读 DTO/查询、`event/EventStore`；Python 无或极少 | WB-6 签字；WB-3c/3d 合并；D1/D5 | 父子/run/agent 对账 100%；旧接口回归绿；零 WS diff |
| **WB-8** | delegate + manager-as-tools + 结果协议 | Java 内部 delegate 端点（L1-C3）、任务/run/mandate 创建；Python `delegate` 工具、`_build_subtask_report`、结果落库 | WB-7；D2/D3/D4/D8；L1-C3 批准 | 子任务创建/执行/结果/审计闭环；旧 supervisor 回归绿；开关默认 false |
| **WB-9** | 控制面 list/read/wait/send/stop | Java 读端点/内部端点；Python `stop_task` 复用；前端 API client（后期） | WB-7（只读）；WB-8（send/stop）；D9（send/stop 二期） | 只读先验收；send/stop 有权限/审计；取消级联可复现 |
| **WB-10** | 权限收紧 + 审计 | `permission_policy`、orchestrator、Java mandate、事件 | WB-7/WB-8；D7 | 交集/扩权拒绝/headless deny 可复现；`permission_*` 事件落库 |
| **WB-11** | worktree / unique-writer / 合并评审清理 | Python workspace/dispatch、Java 派发校验 | WB-8/WB-10；D6 | 写冲突默认拒绝；worktree 生命周期/清理审计；回滚开关验证 |
| **WB-12** | 子 Agent UI 投影 | 前端 `MultiAgentPanel`/WB-5 组件/事件 client | WB-5；WB-7；D9 | 列表/状态/下钻/汇总；无 raw CoT；回退旧面板 |
| **WB-13** | 预算/配额与评测回归 | Python budget、Java dispatch、评测脚本 | WB-8..WB-11；D8 | 子预算不超父；假完成/取消/超时用例通过；基线对比 |

**依赖顺序（建议）**：

```text
WB-6 签字
  └─ WB-7（读模型/事件归属，需 WB-3c/3d 合并）
       ├─ WB-8（delegate/结果，需 L1-C3 批准）
       │    ├─ WB-10（权限/审计）──┬─ WB-11（worktree/unique-writer）
       │    ├─ WB-9（控制面；send/stop 二期）
       │    └─ WB-12（UI；另需 WB-5）
       └─ WB-13（评测/预算；在 WB-8..WB-11 后）
```

- 可并行：WB-9 与 WB-10（文件不相交时）；WB-12 在 WB-5 就绪后可与 WB-10 并行。
- 串行硬约束：WB-8 不得与 WB-3d 并行改 `orchestrator.py`（派发说明 §3）；WB-11 不得与 WB-9 同时改派发/工具层（需拆文件所有权）。

---

## 14. 约束与 L1 变更清单（交 AG-ARCH）

### 14.1 设计硬约束（本卡确认）

1. **不建第二状态源**：不新建 `agent_states`/`agent_runs` 状态表；AgentRun 是读模型；`task_runs` 是运行态唯一真源；事件是证据，不回写业务表。
2. **不新增 WS**：不新增/不改 12 个 WS 事件与字段；实时状态继续用 `agent_status/task_progress`；子 trace 用 REST/事件拉取。
3. **不默认展示 raw CoT**：UI 默认只有任务/步骤/工具/状态/摘要；不把 LLM 思考链写入事件或默认展示。
4. **不在本卡定义 L1**：本文所有 DDL/接口/payload 键均为提议；未批准前不得实现。
5. **不自动合并/不自动放宽权限/不自动重试写类子 run**：与 G3“不假装完成”一致。
6. **不读取/回显密钥**：事件/结果/审计只存引用、长度、哈希、枚举。

### 14.2 需要的契约变更清单（L1，待 AG-ARCH）

| 编号 | 契约 | 变更 | 必要性 | 备注 |
|---|---|---|---|---|
| L1-C1 | `contracts/events/canonical-events.yaml` | 为 run/task_step/tool_call/permission 等事件增加**可选** payload 键：`agent_run_id`, `parent_task_id`, `parent_agent_id`, `role`；不新增事件类型（`subagent_*` 仅候选，未批准不实现） | WB-7 事件归属 | 可选键不升主版本；消费者忽略未知键；如果 AG-ARCH 认为不应进 registry，则仅在 L2 设计文档约定 |
| L1-C2 | `contracts/openapi/java-api.yaml` | additive 只读：`GET /api/v1/tasks/{task_id}/agent-runs`（读模型列表/详情）；或扩展现有 `GET /tasks/{id}` 响应 | WB-7/WB-12 | 只读、owner-only；分页/游标 |
| L1-C3 | `contracts/openapi/java-api.yaml`（internal 段） | `POST /api/v1/internal/tasks/{task_id}/delegate`（或等价内部端点）：Java 建子任务/run/mandate 并返回 `agent_run_id`；X-Internal-Key | WB-8 manager-as-tools | Python 不得直写业务表；旧的 `supervise` 用户端点保留 |
| L1-C4 | `contracts/openapi/java-api.yaml`（callback） | `POST /api/v1/callback/reports` additive 字段：`diff_ref/checkpoint_refs/usage/error_code`（或约定放进 `evidence` JSON） | WB-8 结果协议 | 不存正文/堆栈；≤16KB |
| L1-C5 | `contracts/openapi/java-api.yaml`（events 读） | 已由 WB-3c 定义 `GET /tasks/{id}/events`、`GET /sessions/{id}/events` | WB-7/WB-12 | **不在本卡定义**；此处仅登记依赖 |

> `contracts/ws/events.md`、`ai-python/app/schemas/ws_events.py`、`contracts/openapi/python-internal.yaml`：**零改动**（本设计不新增 WS/Python 内部契约；delegate 方向是 Python→Java callback）。

### 14.3 需要的 DB 变更清单（条件性，待 AG-ARCH）

| 编号 | 变更 | 触发条件 | 建议 |
|---|---|---|---|
| DB-D1 | 无 | 首版读模型 | **本卡不申请**；`task_runs.run_id` + `tasks.parent_task_id` 已够 |
| DB-D2 | `task_runs` additive 可空列：`parent_run_id CHAR(36)`, `context_policy JSON`, `tool_scope JSON`, `permission_mode VARCHAR(20)`, `workspace_ref VARCHAR(500)` | 重启后仍需审计/执行且无法 join 父行；或需要服务端过滤 | 优先加在 `task_runs`；不新建状态表 |
| DB-D3 | `task_events` additive 可空列：`parent_agent_id BIGINT UNSIGNED`, `parent_task_id BIGINT UNSIGNED`（+索引） | 事件读端点需服务端按父过滤/性能不足 | 先 payload；有证据再加列 |
| DB-D4 | `work_reports` additive 可空列：`diff_ref JSON`, `checkpoint_refs JSON`, `usage JSON`, `error_code VARCHAR(48)` | 结果结构化查询/统计需要 | 首版放 JSON；有证据再加列 |
| DB-D5 | unique-writer 租约表（如 `task_write_scopes`） | 跨进程/多实例写冲突必须服务端仲裁 | 先用现有 `task_slots`/Redis；表是最后手段 |

> 任何 DB 变更必须走 `database/migrations/` + `schema.sql` 同步 + 回滚演练；本卡零 DB diff。

### 14.4 与 SE-5/6/7、G3、PET 冲突检查

| 对象 | 结论 | 依据 |
|---|---|---|
| `contracts/ws/events.md` 12 事件 | 零改动 | 本设计只读；§14.2 明确零 WS |
| `ws_events.py` 字段 | 零改动 | 同上 |
| `tasks.status` 枚举 | 零改动 | 读模型只派生，不新增状态 |
| SE-5 `sessionCards` 双仓 | 零改动 | 子 trace 不复用/不改 SE-5 仓；投影并行只读 |
| SE-6B/6F clarify | 零改动 | 子 run 首版禁用 clarify/plan；不改变既有语义 |
| SE-7B/7F steer | 零改动 | `send` 复用既有 steer 语义（二期），不新增 WS/字段 |
| G3 评测 | 兼容 | 子 run 结果需验证，不伪造 done；事件引用可复算 |
| PET 链 | 零改动 | 子 run 默认不发 PET/TTS；由父任务统一 |

---

## 15. 未实测与停手声明

### 15.1 未实测

- 未启动/重启任何服务，未连接 MySQL/Redis，未跑 Java/Python/前端测试；所有代码行为来自静态阅读。
- 未创建 worktree、未跑 git 分支操作、未执行任何子 agent。
- 未验证：`task_runs.run_id` 在父/子链路上的完整可得性；父 `current_run_id` 在子任务创建事务中的时序；`tasks.parent_task_id` 链深度限制的实际数据分布。
- 未验证：worker `persist_node` 状态回调是否真的缺 `run_id`（静态阅读 `_run_worker_subtask` 未设 `state["run_id"]`；运行时以真后端取证为准）。
- 未验证：子任务 `work_reports` 写入路径是否已发生；`notify`/`conversation` 副作用在真实 UI 的表现。
- 未验证：`permission_policy` 在子 run 工具集的交集可行性（现有策略按单任务构造）。
- 文中所有上限（4/1/2/600s/1800s/7 天）、容量、延迟均为设计建议，未实测。

### 15.2 停手声明

- 未改 `contracts/**`、`database/**`、WS、前端、orchestrator、permission 代码；零代码/CSS/契约/DB diff。
- 未新增依赖、未新增服务、未新增 LLM 调用、未读取/回显密钥、未重启服务、未起真壳、未 commit/push/stash/checkout/reset/clean。
- 未把设计示意写成实测；未声称任何 WB-7+ 已实施。

### 15.3 停手条件（实现阶段）

出现以下任一情况，WB-7+ 必须停手并上报主控/AG-ARCH：

1. 需要第二状态源（新 `agent_states/agent_runs` 状态表）才能说清 → 停。
2. 需要改 WS/`contracts/ws/**`/`tasks.status` 枚举 → 停。
3. 需要 Python 直写业务表（绕过 Java）→ 停。
4. 需要自动合并/自动放宽权限/默认 allow → 停。
5. 需要破坏性回滚（drop 列/表、reset/clean）→ 停。
6. 与 SE-5/6/7、G3、PET 语义冲突 → 停，贴证据。

---

## 附录 A · 现状-目标映射速查

| 现状对象 | 目标 AgentRun 语义 | 是否新增 |
|---|---|---|
| `tasks`（子任务行） | AgentRun 的 task 归属 | 否 |
| `task_runs.run_id` | `agent_run_id` | 否 |
| `tasks.parent_task_id` | `parent_task_id` | 否 |
| 父任务 `tasks.agent_id` | `parent_agent_id` | 否（join） |
| `tasks.agent_id` | `agent_id` | 否 |
| `tasks.workspace_path` | worktree/工作区引用 | 否 |
| `task_mandates.scope_json` | `tool_scope` | 否（读模型组合） |
| `agent_configs` | `role/system_prompt/model` | 否 |
| `task_events` | 事件证据 | 否（仅 payload 可选键） |
| `work_reports` | 结果落库 | 否（键约定/additive 条件） |
| `SchedulerLimits` | 并发/嵌套/超时 | 部分（嵌套/预算需新增规则） |

## 附录 B · 设计示意：一次 manager-as-tools 子 run（未实测）

```text
父任务 42（agent A）stream session:s-1
  seq=10 run_started        payload={run_id: r-42, agent_id: A}
  seq=11 task_step_started  payload={step_order: 2, tool: delegate, agent_run_id: r-42}
  seq=12 created(child)     payload={task_id: 88, parent_task_id: 42, agent_id: B}
  seq=13 run_started(child) payload={run_id: r-88, agent_id: B, parent_task_id: 42, parent_agent_id: A}
  seq=14 tool_call_started  payload={run_id: r-88, step_order: 1, tool: file_read, agent_id: B}
  ...
  seq=30 run_ended(child)   payload={run_id: r-88, ended_reason: completed}
  seq=31 reported(child)    payload={to_status: done, run_id: r-88}
  seq=32 run_ended(parent)  payload={run_id: r-42, ended_reason: completed}
```

对齐：`created`/`reported` 是实际落库的 legacy 字符串（AG-6 §2.3 映射，禁止双写语义名）；子事件与父事件同 session 流；父/子归属靠 `run_id/agent_id/parent_task_id`；不承诺父 seq=32 与子 seq=30 的跨任务先后语义，只保证同 stream 的 `seq` 单调。