# WB-6 决策包 · AgentRun 与子智能体（签字版）

> 状态：**D1-D10 已签（2026-11-23，用户/主控按建议全签）；WB-7 起实施**。本文件只记录决策、未决项与拆分建议，不改任何代码、CSS、契约、数据库、WS、前端。
> 版本：v1.0（WB-6）。
> 卡面：`doc/电子规划/ag/cards/WB-6-AGENT-RUN-DESIGN.md`。
> 设计真源：`doc/电子规划/ag/design/AgentRun-与子智能体.md`（v1，§1-§15；D1-D10 在 §12）。
> 派发：`doc/电子规划/ag/AG-WaveB2-派发说明.md` §3/§5（W-D7/W-D8/W-D9 已裁决 2026-11-22；W-D10 不阻塞设计）。
> 基线：worktree `wb6`，分支 `feat/wb6-agentrun-design`，HEAD `94c4155`（代码等同 `043d1ef`）。
> 证据方法：只读静态检索 `database/schema.sql`、`contracts/events/canonical-events.yaml`、`contracts/ws/events.md`、`backend-java/**`、`ai-python/**`、`frontend/**` 的关键文件；**未连接数据库、未启动/重启服务、未跑测试、未创建 worktree、未跑子 agent、未读取密钥**。

---

## 0. 结论摘要

1. **决策条数：D1-D10 共 10 条**，全部给出推荐/备选/影响/回滚/签字人/是否阻塞；其中 **9 条阻塞 WB-7+**（D1-D8、D10），**D9（UI 范围）不阻塞**（可分期）。签字前不得实现子 agent 运行时。
2. **身份结论**：AgentRun 是**读模型**，`agent_run_id = task_runs.run_id`；父子由 `tasks.parent_task_id` 表达；**不新建 `agent_runs`/`agent_states` 状态表**，不引入第二状态机。`task_runs` 仍是运行态唯一真源。
3. **编排结论**：manager-as-tools 优先（父保留最终回答/汇总/审批），`delegate` 只创建子 run；现有 `TaskScheduler`（纯规则、零 LLM）+ `ManagerAgent`（只做语义审批/冲突裁决/汇总）保留；handoff 后续再议。
4. **上下文结论**：只传 prompt + 约束 + 引用；不传父完整历史/CoT；默认只回 ≤2KB 摘要 + 产物/事件引用；transcript 按需只读。现状 worker 已传空 `conversation_history`，但仍有共享 session 的消息/通知/记忆旁路，必须由开关隔离。
5. **事件结论**：`agent_id` 保持 Java 反查（`EventStore.resolveTaskScope`）；`agent_run_id` 直接用 `run_id`；`parent_task_id/parent_agent_id` 先写 payload 可选键（Java 派生），不先加列；单 stream + 归属过滤；**不新增 WS、不做跨 stream 全序、不新增事件类型**。
6. **隔离结论**：写类子 run 独立 worktree/branch（路径复用 `tasks.workspace_path`）；只读子 run 共享工作区；unique-writer 作用域在派发参数声明，冲突默认拒绝、不自动合并；合并/评审/清理显式化。
7. **权限结论**：只收紧；有效工具集 = 父 mandate ∩ 子 agent 技能 ∩ 派发 allowlist；审批集中 leader；headless `ask`→`deny`；子 agent 不得放宽/自我审批；`permission_*` 事件审计。
8. **三条硬约束（设计已遵守）**：**不建第二状态源、不新增 WS、不默认展示 raw CoT**；**不在本卡定义 L1 契约**——需要的契约/DB 变更只列清单交 AG-ARCH（设计 §14.2/§14.3）。
9. **未决项 12 条**（§3）：命名、父归属存储、delegate 端点形态、worktree 根/分支、合并权限、子预算分配、嵌套校验位置、子 run 是否允许 plan/clarify、UI 范围、registry 可选键、权限交集语义、结果落库载体。
10. **WB-7+ 拆 7 卡**（§4）：WB-7 读模型/事件归属 → WB-8 delegate/结果 → WB-10 权限 → WB-9 控制面 → WB-11 worktree → WB-12 UI → WB-13 预算/评测。
11. **本包零代码/CSS/契约/DB diff**：`git status --short` 只出现两份白名单文档（§5）。

---

## 1. 现状核对（只读静态证据）

### 1.1 关键事实

| 项 | 事实 | 证据 |
|---|---|---|
| 子任务身份 | 子任务=独立 `tasks` 行，`parent_task_id` 指向父；子任务继承父 `session_id` 与 `workspace_path`，**未继承 `token_budget`** | `database/schema.sql:215-247`；`TaskServiceImpl.java:675-770`（`child.setSessionId:698`、`setWorkspacePath:704`、`setParentTaskId:707`；同段无 `setTokenBudget`） |
| 运行身份 | `task_runs.run_id CHAR(36)` 唯一；`state pending/running/ended`；`heartbeat_at`；“运行态唯一真源” | `database/schema.sql:867-892` |
| 子任务 run | 每个子任务建独立 run + mandate | `TaskWriteTxService.prepareSupervise:179-211`；`TaskMandateService.issue:117-119` |
| worker 实现 | worker = 参数化单 agent 图；`thread_id={session_id}:{task_id}`；空 `conversation_history`；state **未设 `run_id`/`token_budget`** | `orchestrator.py:4061-4075, 4686-4728, 1199-1235` |
| 调度限额 | ≤4 子/父、≤4 并发、≤1/agent、600s；无嵌套限制 | `orchestrator.py:4146-4162` |
| Java 并发/心跳 | 全局 12、单用户 3；心跳 30s；看门狗 90s | `application.yml:161-162`；`orchestrator.py:165`；`TaskRunWatchdog.java:30` |
| 事件归属 | envelope 有 `run_id/agent_id/session_id/stream_id/stream_seq/correlation_id`；`agent_id` 由 Java 从 `tasks.agent_id` 反查；**无 parent 字段** | `database/schema.sql:895-937`；`EventStore.java:117-127` |
| 事件流 | 一个事件只进一个 stream（`session:{id}`/`task:{id}`）；不承诺跨 stream 全序 | AG-6 §3.1/§3.4；W-D8 裁决（派发说明 §5.1） |
| 事件 registry | 21 个事件 `status: planned`（其中 18 个 producer=python）；无 `subagent_*` 类型 | `contracts/events/canonical-events.yaml:1-326`（permission 事件 223-236） |
| 汇总 | `ManagerAgent` 只做语义审批/冲突裁决/汇总；`aggregate` 保留来源 | `orchestrator.py:4410-4560, 4518+` |
| 子任务结果 | `_build_subtask_report` 输出 task_id/parent_task_id/agent_id/status/summary/deliverables/conclusions/evidence/open_issues；`work_reports` 表已存在 | `orchestrator.py:4737-4757`；`schema.sql:605-624` |
| 状态回调重复/缺 run | worker `persist` 用 `state.get("run_id")` 上报；supervisor 又用 `_persist_subtask_status` 带 `run_id` 上报 | `orchestrator.py:866-880, 4758-4778` |
| 共享 session 副作用 | worker 写父 session 的 assistant 消息、发 notification/tts/agent_status、写短期记忆（子 agent + 父 session 键） | `orchestrator.py:810-855, 891-905, 953-1000` |
| 权限 | 子 Mandate 用子 agent 技能单独签发；Python 只对单 agent submit 校验 Mandate；策略开关默认 false；许可超时 deny | `TaskMandateService.java:117-119, 332-339`；`orchestrator.py:205-240, 1309, 2218-2270, 2390-2414`；`config.py:247-248` |
| UI | MultiAgentPanel 15s 轮询详情（max 24）；实时状态来自 WS `agent_status`（无 run/父字段） | `MultiAgentPanel.vue:52-53, 264-265`；`contracts/ws/events.md:97-127` |
| 无 worktree | 全仓检索无 worktree 实现；子任务共享父工作区 | 只读检索（`ai-python/app/workspace/**` 只做快照/diff）；`TaskServiceImpl.java:704` |

### 1.2 问题清单（与设计 §1.4 一致）

| # | 问题 | 结论 |
|---|---|---|
| P1 | worker 只是子任务，无独立运行身份 | 用 `run_id` 作为 `agent_run_id` 解决 |
| P2 | 复用父 session | 保留 session 归属，但隔离副作用（消息/通知/记忆） |
| P3 | 事件无 parent 归属 | payload 可选键 + Java 派生；条件性加列 |
| P4 | UI 轮询父子结构 | 首版保留 15s 兜底，WB-5 事件化后降频 |
| P5 | 无 worktree/写隔离 | WB-11 独立卡，flag 默认 false |
| P6 | 子预算缺失 | 派发时分配，≤父剩余 |
| P7 | 子状态回调重复且一条缺 run_id | WB-8 统一收口（只保留带 run_id 的路径） |
| P8 | 子 run 副作用污染父会话 | D3 隔离；默认不写父消息/通知/记忆 |
| P9 | 子工具集可能比父宽 | D7 交集 + 扩权拒绝 |
| P10 | 许可审批只在内存、无审计 | `permission_*` 事件 + 过期拒绝 |

---

## 2. D1-D10 签字表

> 状态：**全部“已签”（2026-11-23）**。签字表示同意**建议与边界**；WB-7+ 按签字口径实施。

| # | 决策 | 推荐摘要 | 备选 | 影响面 | 回滚 | 签字人 | 阻塞 | 状态 |
|---|---|---|---|---|---|---|---|---|
| **D1** | AgentRun 身份：读模型 vs 新表 | 读模型；`agent_run_id = task_runs.run_id`；不新建状态表；条件性 `task_runs` 加可空列 | 立即加列；新建 `agent_runs` 表 | Java 读 DTO/查询、前端读模型；本卡无 DB | 删除读 DTO/停接口；无 schema 影响 | AG-ARCH + 主控 | **是** | 已签（2026-11-23） |
| **D2** | 编排模式 | manager-as-tools；父保留最终回答/汇总；`delegate` 只创建子 run；supervisor 兼容保留；handoff 后续 | handoff；纯 API 编排 | Python 编排/工具；Java 内部端点 L1-C3 | 关 `ag_subagent_delegate_enabled`，回 supervisor | AG-ARCH + 主控 | **是** | 已签（2026-11-23） |
| **D3** | 子上下文 | 只传 prompt+约束+引用；不传父全历史/CoT；默认只回 ≤2KB 摘要+引用；transcript 按需只读；子 run 默认不写父消息/通知/记忆 | 继承最近 N 轮；传完整 transcript；共享父短期记忆 | Python worker state/记忆/通知/conversation 回调 | 关 `ag_subagent_context_isolation`（恢复旧副作用，不推荐长期） | SE-0 + AG-ARCH | **是** | 已签（2026-11-23） |
| **D4** | 结果协议 | `{agent_run_id,task_id,parent_task_id,agent_id,status,summary,artifacts,diff,checkpoint_refs,conflicts,usage,error,open_issues,evidence}`；落 `work_reports`（新键优先 JSON） | 自由文本；新建结果表；只用旧字段 | Python 结果组装；`callback/reports` additive；UI | 旧消费者忽略新键；无 schema 影响 | AG-ARCH | **是** | 已签（2026-11-23） |
| **D5** | 事件归属与 stream | `agent_id` Java 反查；`agent_run_id=run_id`；`parent_task_id/parent_agent_id` 写 payload 可选键；单 stream+归属过滤；不新增 WS/事件类型；不做跨 stream 全序 | 立即加列；每 agent 一 stream；新增 `subagent_*` 事件 | Java EventStore payload；events registry 可选键；前端分组 | 忽略 payload 键/停读；无 schema 影响 | AG-ARCH | **是** | 已签（2026-11-23） |
| **D6** | 写隔离 | 写类子 run 独立 worktree/branch（路径复用 `tasks.workspace_path`）；只读共享；unique-writer 冲突拒绝、不自动合并；合并/评审/清理显式 | 共享工作区+文件锁；patch/overlay；不隔离 | Python workspace/dispatch；Java 派发校验；文件系统 | 关 `ag_subagent_worktree`，回共享工作区（需降并发） | 主控 + AG-ARCH | **是** | 已签（2026-11-23） |
| **D7** | 权限 | 只收紧：父 mandate ∩ 子 agent 技能 ∩ 派发 allowlist；模式取 min；审批集中 leader；headless `ask`→deny；子 agent 不得放宽；`permission_*` 审计 | 子 agent 独立审批；沿用子 Mandate 独立签发；默认 allow | `permission_policy`/orchestrator/Java mandate/WS 许可卡/事件 | 关 `ag_subagent_permissions`（扩权风险回归，需修复） | 主控 + AG-ARCH | **是** | 已签（2026-11-23） |
| **D8** | 并发/嵌套/超时 | 沿用 4/4/1/600s；新增嵌套 ≤2 层、父总超时 1800s（建议）、子预算 ≤父剩余；取消级联；子失败→父 partial | 提高上限；无限嵌套；子不设预算（现状） | `SchedulerLimits`/Java dispatch/预算/配置 | 恢复旧限额/关预算开关 | 主控 | **是** | 已签（2026-11-23） |
| **D9** | UI 首版范围 | 列表+状态+子 trace 下钻+汇总；不做发消息/停止/Worktree；不默认 raw CoT；复用 WB-5；API 不可用回退旧面板 | 全控制 UI；只做列表；等事件化后一次性做 | 前端组件/轮询；无后端新 WS | 保留旧 `MultiAgentPanel` | 主控 | **否**（可分期） | 已签（2026-11-23） |
| **D10** | 迁移/回滚 | 全 additive；flags 默认 false；旧 supervisor/worker 行为不变；回滚只关开关；不 drop/不新增 WS/状态枚举 | big-bang；先改默认再补开关 | 配置/测试/运维；本卡无 DB | 见设计 §11.4 | AG-ARCH + 主控 | **是** | 已签（2026-11-23） |

### 2.1 逐条补充说明

**D1**：`task_runs` 已是运行态唯一真源（`schema.sql:867-892`）；`run_id` 已贯穿回调/心跳/事件（`orchestrator.py:257-278`；`contracts/openapi/java-api.yaml:3638` 的 heartbeat 端点）。新表/新 ID 会引入双写与一致性问题。读模型可重建、可回滚，且不阻碍未来按设计 §2.5 条件升级。

**D2**：现有 `ManagerAgent` 已是 manager 模式（只做审批/裁决/汇总，`orchestrator.py:4410-4560`）；`TaskScheduler` 保持纯规则（`4146-4162`）。handoff 缺少会话所有权迁移模型，且会把审批/取消/预算归属转给子 agent，与 Verbot 产品语义冲突。

**D3**：现状 worker 已传空 `conversation_history`（`orchestrator.py:4706`），但 `persist`/`notify`/`_remember_turn` 仍写父 session（`810-855, 891-905, 953-1000`）。D3 的核心不是“少传”，而是“隔离副作用 + 引用式上下文”。

**D4**：`work_reports` 已有大部分字段（`schema.sql:605-624`），但子任务是否系统写入未验证；结果协议必须能表达 `diff/checkpoint_refs/usage/error_code`，否则 worktree/预算/恢复无法审计。

**D5**：`agent_id` 已由 Java 反查（`EventStore.java:117-127`），子任务行天然是子 agent；`agent_run_id` 复用 `task_events.run_id` 列，**不需要新列**。父归属先放 payload，避免 DDL/索引扩张；WB-3c 的读端点按 stream 分页，父子聚合在投影层完成。

**D6**：当前子任务共享父 `workspace_path`（`TaskServiceImpl.java:704`），并发写会互相覆盖。worktree 是 git 原生隔离；路径可复用现有 `tasks.workspace_path` 列；不做自动合并，避免“假装完成”。

**D7**：子 Mandate 由子 agent 技能签发（`TaskMandateService.issue:117-119`），可能比父宽；Python 只在单 agent submit 校验 Mandate（`_validate_mandate:205-240`，调用点 `1309`），worker 路径未校验。许可超时已按 deny（`orchestrator.py:2390-2414`），headless 可直接沿用该语义并显式标 `no_approver`。

**D8**：`SchedulerLimits` 的 4/4/1/600s 已是现状（`4146-4162`）；缺少的是**嵌套上限**与**子预算**。建议嵌套 ≤2 层、父总超时 1800s（未实测），由 Java dispatch 与 Python 双层校验。

**D9**：只读投影风险最低；WB-5 已规划 trace 组件与事件 API 消费。发消息/停止需要权限与审计先就绪，放二期。

**D10**：子 agent 是高风险能力；旧 supervisor/worker 必须可对照。所有新行为必须 flag 默认 false，回滚只关开关；不 drop 列/表、不改 WS/状态枚举。

---

## 3. 未决项（签字前需明确或接受“先按建议”）

| # | 未决项 | 现状/冲突 | 建议 | 需谁裁决 |
|---|---|---|---|---|
| U1 | `agent_run_id` 是否作为对外字段名 | 内部可直接用 `run_id`；契约/UI 用 `agent_run_id` 更清晰 | 对外统一 `agent_run_id`，值=`run_id`；文档标注等价 | AG-ARCH |
| U2 | `parent_task_id/parent_agent_id` 放 payload 还是加列 | payload 兼容但不可索引；加列需 DDL | 首版 payload；有服务端过滤证据再加列（DB-D3） | AG-ARCH |
| U3 | `delegate` 的 Java 端点形态 | 现有 `supervise` 是用户端点（JWT），Python 不能直接调 | 新增 internal 端点（L1-C3）或复用 callback 通道；二选一在 WB-8 设计时定 | AG-ARCH + 主控 |
| U4 | worktree 根/分支命名/保留期 | 无现状实现；工作区内 `.verbot` 是排除/敏感目录（`ai-python/app/workspace/paths.py:50-58`） | 建议 worktree 根放工作区之外（如 `%LOCALAPPDATA%/Verbot/worktrees`，或 `settings.ag_worktree_root`）；分支 `agent/<parent>-<child>-<run8>`；保留 7 天（未实测） | 主控 + AG-ARCH |
| U5 | 合并权限归谁 | 现状无合并概念 | 用户显式合并；leader agent 只能“建议合并”不能自动合并 | 主控 |
| U6 | 子预算分配/回收规则 | 子任务无预算 | 派发时分配 ≤父剩余；未用预算是否回收需产品决定；首版不回收 | 主控 |
| U7 | 嵌套层数校验位置 | 现状无限制 | Java dispatch 校验 + Python 防御；深度 ≤2 | AG-ARCH |
| U8 | 子 run 是否允许 plan/clarify | plan 会挂起等用户，父任务可能卡死 | 首版禁止子 run plan/clarify；只允许 goal/steer | SE-0 + 主控 |
| U9 | UI 是否本期做发消息/停止 | D9 建议不做 | 二期；先只读投影 | 主控 |
| U10 | events registry 是否登记可选键 | registry 是 L1；可选键会改契约 | 登记为可选键（不升主版本）；若 AG-ARCH 反对则只在 L2 文档约定 | AG-ARCH |
| U11 | 权限模式 `min()` 的枚举序 | `read_only < workspace_write < auto < danger_full_access`（`permission_policy.py:39-47`） | 按该序取 min；`auto` 对子 run 视为 `workspace_write`（禁止子 run 自动放行高风险） | 主控 + AG-ARCH |
| U12 | 结果落 `work_reports` 还是新表 | `work_reports` 已有；无 diff/usage 字段 | 首版 JSON 键；不新建表；条件性 additive 列（DB-D4） | AG-ARCH |

---

## 4. WB-7+ 实现卡清单与依赖

### 4.1 卡片

| 卡 | 内容 | 关键交付 | 依赖 | 出口条件 |
|---|---|---|---|---|
| **WB-7** | AgentRun 读模型 + 事件归属 | 读 DTO/查询；事件 payload 可选键；父子对账脚本 | WB-6 签字；WB-3c/3d 合并；D1/D5 | 父子/run/agent 对账 100%；零 WS diff |
| **WB-8** | delegate + manager-as-tools + 结果协议 | Java internal delegate 端点；Python `delegate` 工具；结果落库 | WB-7；D2/D3/D4/D8；L1-C3 批准 | 子任务创建/执行/结果/审计闭环；旧 supervisor 回归绿；开关 false |
| **WB-9** | 控制面 list/read/wait/send/stop | 只读端点；send/stop 复用；权限/审计 | WB-7（只读）；WB-8（send/stop）；D9（send/stop 二期） | 只读验收；send/stop 可停/可审计；取消级联 |
| **WB-10** | 权限收紧 + 审计 | 交集、扩权拒绝、headless deny、`permission_*` 事件 | WB-7/WB-8；D7 | deny 可复现；无扩权；事件落库 |
| **WB-11** | worktree / unique-writer / 合并评审清理 | worktree 生命周期；冲突拒绝；清理审计 | WB-8/WB-10；D6 | 冲突默认拒绝；回滚开关验证 |
| **WB-12** | 子 Agent UI 投影 | 列表/状态/下钻/汇总；复用 WB-5 | WB-5；WB-7；D9 | 无 raw CoT；回退旧面板 |
| **WB-13** | 预算/配额与评测回归 | 子预算、假完成/取消/超时用例、基线 | WB-8..WB-11；D8 | 子预算不超父；评测用例通过 |

### 4.2 依赖顺序

```text
WB-6 签字
  └─ WB-7（读模型/事件归属，需 WB-3c/3d 合并）
       ├─ WB-8（delegate/结果，需 L1-C3 批准）
       │    ├─ WB-10（权限/审计）──┬─ WB-11（worktree/unique-writer）
       │    ├─ WB-9（控制面；send/stop 二期）
       │    └─ WB-12（UI；另需 WB-5）
       └─ WB-13（评测/预算；在 WB-8..WB-11 后）
```

- **串行硬约束**：WB-8 不得与 WB-3d 并行改 `orchestrator.py`（派发说明 §3）；WB-11 与 WB-9 同时触碰派发/工具层时必须拆文件所有权。
- **可并行**：WB-9 与 WB-10（文件不相交时）；WB-12 在 WB-5 就绪后可与 WB-10 并行。
- **启动门禁**：WB-6 D1-D10 签字 + AG-ARCH 批准 L1-C1/C3/C4（按需）+ 主控确认白名单/窗口。

---

## 5. 零代码证据

### 5.1 工作树状态

- 开工核对：`git status --short` 为空；分支 `feat/wb6-agentrun-design`；HEAD `94c4155`。
- 收工核对（仅两份白名单文档为未跟踪新增）：

```text
$ git status --short
?? doc/电子规划/ag/design/AgentRun-与子智能体.md
?? doc/电子规划/ag/report/WB-6-决策包.md

$ git diff --stat
（空）

$ git diff --stat --cached
（空）
```

- 仅两份白名单文档为**未跟踪新增**；无任何已跟踪文件改动；无 staged diff。
- 分支：`feat/wb6-agentrun-design`；HEAD：`94c4155`（开工核对干净，见执行记录）。

### 5.2 白名单核对

| 允许 | 实际 |
|---|---|
| `doc/电子规划/ag/design/AgentRun-与子智能体.md` | 新建，仅此文件 |
| `doc/电子规划/ag/report/WB-6-决策包.md` | 新建，仅此文件 |
| 代码/CSS/contracts/DB/WS/前端 | **零改动**（`git diff --stat` 为空） |

### 5.3 禁止事项核对

- 主检出 `C:/Users/Lenovo/Desktop/Verbot` 仅只读引用卡面/派发文档，未写入。
- 未 commit/push/stash/checkout/reset/clean。
- 未创建 worktree、未跑子 agent、未启动/重启服务、未起真壳。
- 未读取/回显 `.env`/token/密钥。
- 未把设计示意写成实测；未声称任何 WB-7+ 已实施。

---

## 6. 未实测 / 未验证

> 以下项不得在 WB-7+ 报告中写成“已通过”。

1. **未连接数据库**：`task_events`/`task_runs` 的实际数据分布、父子链深度、`current_run_id` 填充率均未实库核对。
2. **未跑测试**：`mvn test`、`pytest`、`vitest`、`vue-tsc` 均未执行；现有用例是否因本设计（零代码）变化：无。
3. **未验证 worker `run_id` 缺失**：静态阅读 `_run_worker_subtask` 未设 `state["run_id"]`，`persist` 用 `state.get("run_id")`；运行时是否真的空值以真后端为准。
4. **未验证子任务 `work_reports` 写入**：worker 复用 `persist_node`（理论会写），但 worker state 缺 `run_id` 与真实落库未实测；字段也不含 `diff/checkpoint_refs/usage`。
5. **未验证子 Mandate 校验缺口**：worker 路径未调用 `_validate_mandate` 为静态结论；运行时是否被其他层拦截未复现。
6. **未验证共享 session 副作用**：worker 的 assistant 消息/通知/TTS/短期记忆是否在真实 UI 可见、是否重复，未跑真壳。
7. **未验证权限交集可行性**：`PermissionPolicy` 当前按单任务/单工作区构造，子 run 交集/父审批转发的实现方式未设计到代码级。
8. **未验证 worktree**：未创建/worktree 未跑 git 操作；保留期、磁盘占用、清理安全性均未实测。
9. **未验证事件 payload 可选键的消费方兼容**：WB-5/前端 reducer 是否忽略未知键未跑。
10. **未验证嵌套限制/父总超时/子预算分配**：均为设计建议，未实测。
11. **未验证 `agent_status` 多 worker 覆盖**：同一 agent 并发上限 1 已缓解，但多 worker/多父任务时的 UI 表现未实测。
12. **未验证 L1-C3 端点形态**：internal delegate 的鉴权/幂等/事务边界未设计到 DDL/接口级，交 WB-8。

---

## 7. 签字区与停手项

### 7.1 签字表

| 决策 | 建议摘要 | 批准人 | 签字 | 日期 | 状态 |
|---|---|---|---|---|---|
| D1 | 读模型；`agent_run_id=run_id`；不建状态表 | AG-ARCH + 主控 | ______ | ____ | 已签（2026-11-23） |
| D2 | manager-as-tools；supervisor 兼容；handoff 后续 | AG-ARCH + 主控 | ______ | ____ | 已签（2026-11-23） |
| D3 | prompt+引用；不传全历史；只回摘要；隔离副作用 | SE-0 + AG-ARCH | ______ | ____ | 已签（2026-11-23） |
| D4 | 结果协议 12 字段；落 `work_reports`（JSON 优先） | AG-ARCH | ______ | ____ | 已签（2026-11-23） |
| D5 | `agent_run_id=run_id`；父归属 payload；单 stream；不新增 WS/事件 | AG-ARCH | ______ | ____ | 已签（2026-11-23） |
| D6 | worktree + unique-writer；冲突拒绝；不自动合并 | 主控 + AG-ARCH | ______ | ____ | 已签（2026-11-23） |
| D7 | 只收紧；审批集中 leader；headless deny；审计 | 主控 + AG-ARCH | ______ | ____ | 已签（2026-11-23） |
| D8 | 4/4/1/600s + 嵌套 ≤2 + 父总超时 1800s + 子预算 | 主控 | ______ | ____ | 已签（2026-11-23） |
| D9 | UI 只读投影；不做 send/stop/Worktree；无 raw CoT | 主控 | ______ | ____ | 已签（2026-11-23） |
| D10 | additive + flags 默认 false；旧行为不变 | AG-ARCH + 主控 | ______ | ____ | 已签（2026-11-23） |

**主控确认（L1 变更范围）**：____________________  日期：__________

**并行线隔离确认（WB-3c/3d/5 文件不冲突）**：____________________  日期：__________

### 7.2 停手项（WB-6 期间已遵守；WB-7+ 继续有效）

1. 未签字（D1-D10 任一阻塞项未签）→ 不得实现子 agent 运行时。
2. 需要改 `contracts/ws/**`、`ws_events.py`、`tasks.status` 枚举 → 停。
3. 需要第二状态源（`agent_states`/`agent_runs` 状态表）→ 停，交 AG-ARCH。
4. 需要 Python 直写业务表、需要自动合并/默认 allow/自动放宽权限 → 停。
5. 需要破坏性回滚（drop 列/表、git reset/clean）→ 停。
6. 需要创建 worktree/跑子 agent/重启服务/读密钥 → 停，交主控。
7. 与 SE-5/6/7、G3、PET 语义冲突 → 停，贴证据。

---

## 附录 A · 建议 L1 变更清单（交 AG-ARCH，本卡不实施）

| 编号 | 变更 | 必要性 | 说明 |
|---|---|---|---|
| L1-C1 | `contracts/events/canonical-events.yaml` 增加可选 payload 键 `agent_run_id/parent_task_id/parent_agent_id/role` | WB-7 | 不新增事件类型；`subagent_*` 仅候选 |
| L1-C2 | `java-api.yaml` additive `GET /tasks/{task_id}/agent-runs`（读模型） | WB-7/WB-12 | owner-only；分页 |
| L1-C3 | `java-api.yaml` internal `POST /internal/tasks/{task_id}/delegate` | WB-8 | X-Internal-Key；Python→Java 建子任务 |
| L1-C4 | `callback/reports` additive `diff_ref/checkpoint_refs/usage/error_code` | WB-8 | 或放 `evidence` JSON |
| L1-C5 | `GET /tasks/{id}/events`、`GET /sessions/{id}/events` | WB-7 依赖 | 由 WB-3c 定义，本卡只登记 |

**DB 变更**：本卡零变更；条件性清单见设计 §14.3（DB-D2 `task_runs` 加列、DB-D3 `task_events` 加列、DB-D4 `work_reports` 加列、DB-D5 unique-writer 租约表）。一律待 AG-ARCH 批准，且必须 additive + 回滚演练。

## 附录 B · 证据索引（文件:行）

| 证据 | 位置 |
|---|---|
| `tasks`（含 `parent_task_id`） | `database/schema.sql:215-247` |
| `task_runs`（run_id/心跳/状态） | `database/schema.sql:867-892` |
| `task_events`（canonical envelope） | `database/schema.sql:895-937` |
| `sessions` | `database/schema.sql:783-807` |
| `task_mandates` | `database/schema.sql:828-865` |
| `work_reports` | `database/schema.sql:605-624` |
| `agent_messages` | `database/schema.sql:579-601` |
| 子任务创建/继承 session/workspace/parent | `backend-java/.../task/service/TaskServiceImpl.java:675-770, 1340-1357` |
| 子任务 run/mandate 事务 | `backend-java/.../task/service/TaskWriteTxService.java:179-246` |
| 子 Mandate 签发 | `backend-java/.../task/service/TaskMandateService.java:117-119, 332-339` |
| 事件 scope 反查 | `backend-java/.../event/service/EventStore.java:117-127` |
| 调度器/ManagerAgent/worker | `ai-python/app/core/orchestrator.py:4061-4162, 4410-4560, 4686-4805, 4872-5200` |
| 心跳/停止级联 | `ai-python/app/core/orchestrator.py:165, 257-278, 1758-1819` |
| 权限策略/许可 | `ai-python/app/safety/permission_policy.py:39-47`；`ai-python/app/core/orchestrator.py:2218-2270, 2390-2414`；`ai-python/app/core/config.py:247-248` |
| 事件 registry | `contracts/events/canonical-events.yaml:1-326` |
| WS `agent_status` | `contracts/ws/events.md:97-127` |
| UI 轮询 | `frontend/src/components/MultiAgentPanel.vue:52-53, 264-265` |
| Java 并发/看门狗 | `backend-java/src/main/resources/application.yml:161-162`；`backend-java/.../task/service/TaskRunWatchdog.java:30` |