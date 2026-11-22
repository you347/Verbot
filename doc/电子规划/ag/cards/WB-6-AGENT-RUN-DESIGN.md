# WB-6 · AgentRun 与子智能体决策包（纯设计）

- 类型：**设计卡，零代码/CSS/契约/DB 改动**。
- 依赖：WB-3c/3d 的事件字段与查询能力（设计时以其为目标）；现有 `TaskScheduler`/`ManagerAgent`、`tasks.parent_task_id`、`task_runs`、事件日志、MultiAgentPanel。
- 目的：在写任何子智能体运行时之前，冻结“身份/控制/事件归属/隔离/权限/结果协议”的决策，避免第二状态源和不可回滚的 schema 扩张。
- 依据：本轮调研（Qoder Agent Teams/CLI subagent、Claude Code subagents、Trae、WorkBuddy 专家团、OpenAI Agents SDK、LangGraph、AG-UI、A2A）与 Verbot 现状盘点。

## 1. 目标 / 非目标

### 目标

产出一份可签字的设计文档 `doc/电子规划/ag/design/AgentRun-与子智能体.md`，至少覆盖：

1. **现状与问题**：tasks/task_runs/sessions 与 worker 的关系；worker 复用父 session；事件无 parent 归属；UI 轮询；无 worktree。
2. **AgentRun 身份模型**：`agent_run_id / parent_run_id / agent_id / role / task_id / session_id / workspace/worktree / status / budget / tool_scope / permission_mode / context_policy`。
3. **编排模式**：manager-as-tools（父保留控制权）优先，handoff 作为后续可选；spawn/delegate 的输入输出。
4. **上下文协议**：父只传任务 prompt/约束/引用；子不继承完整历史；默认只回摘要+产物引用；按需读 transcript。
5. **控制面**：list/read/wait/send/stop、状态机、心跳/租约、取消级联、并发/嵌套/超时。
6. **事件归属**：`agent_id/parent_agent_id/agent_run_id/turn_id/step_id/tool_call_id` 如何进入 canonical 事件；task stream 与 session stream 的分工；不做跨 stream 全序。
7. **隔离与写冲突**：worktree/branch、unique-writer 作用域、只读共享、合并/评审/清理。
8. **权限**：继承只收紧、审批集中 leader、headless `ask`→deny、子 agent 工具白名单、审计。
9. **结果协议**：status/summary/artifacts/diff/checkpoint refs/conflicts/usage/error code。
10. **UI 投影**：agent 列表/状态/子 trace 下钻/汇总；不做原始 CoT 默认展示。
11. **迁移/回滚**：additive 优先、flags 默认 false、失败回退、旧 worker 行为保持。
12. **决策清单 D1-Dn**：每项给推荐/备选/影响/回滚/是否阻塞，供用户/AG-ARCH 签字。

### 非目标

- 不写实现代码、不建表、不改 contracts/DB/WS/前端。
- 不创建 worktree、不接真实子 agent、不跑任务。
- 不定义 L1 契约；需要的契约变更只列清单，交 AG-ARCH。
- 不做 Agent Teams 市场/远程 A2A 实现。

## 2. 建议方案（供决策包展开，不是已决结论）

### 2.1 身份：先做“读模型”，不先建新状态表

- 现状已有 `tasks.parent_task_id`、`task_runs`（run_id/attempt/heartbeat）、`agent_configs`；worker 是参数化单 Agent 图。
- 建议 **AgentRun 先作为读模型/投影**（task + task_run + agent_config + event），不新建 `agent_runs` 表；只有当持久化上下文/预算/工作区引用无法由现有字段表达时，才申请 additive 列/表。
- 理由：避免第二状态源；现有 `task_runs` 已是“运行态唯一真源”；UI 只需要稳定 `agent_run_id` 映射。
- 需决策：`agent_run_id` 是否直接复用 `run_id`，还是派生稳定 id；父/子如何映射到 `parent_task_id`。

### 2.2 编排：manager-as-tools 优先

- 父 agent 调 `delegate` 工具创建子 run；父保留最终回答/汇总权。
- 子 run 有自己的 system prompt/工具/模型/预算/超时/权限；输入只来自任务 prompt + 引用。
- 子结果只回 `{status, summary, artifacts, diff/checkpoint refs, conflicts, usage}`；父按需读子 transcript。
- handoff（控制权完全转交）留到后续；Verbot 现有 ManagerAgent 已符合 manager 模式。

### 2.3 事件：复用 canonical log，不新增“子 agent 专用总线”

- 在现有事件 envelope 上补 `agent_id/parent_agent_id/agent_run_id`（Java 已有 agent_id；其余字段需评估是否放 payload 或 additive 列）。
- 子 agent 的事件与父事件同流/同 session 流；UI 按 agent 归属分组。若需要独立 stream，必须评估事件重复/顺序，不在本设计强行引入。
- `subagent_started/finished/error` 这类语义优先用现有 `task_step/tool_call` + agent 字段表达；如需新事件类型，列 L1 变更清单，不在本卡新增。

### 2.4 控制面与 UI

- 先做只读监控（list/status/read trace），再做 send/stop；先 manager 内部工具，再做用户侧面板。
- 状态来自 task_runs/heartbeat + 事件；UI 不靠轮询父子结构（WB-5 v1 仍可轮询，后续事件化）。
- 审批集中在 leader 会话；子 agent 不能自行放宽权限；批准范围/有效期要显式。

### 2.5 隔离与上限

- 写代码/产物的子 agent 用独立 worktree/branch；只读检索类共享工作区。
- unique-writer 作用域在派发参数中声明，并由调度器/权限层校验；冲突默认拒绝，不自动合并。
- 建议首版上限：单父 ≤4 子、单 agent ≤1 并发、嵌套 ≤2 层、单子任务超时 600s、token 预算独立；与现有 `SchedulerLimits` 对齐。
- 取消级联；父失败/取消 → 子取消；子失败 → 父收 partial，不伪造 done。

## 3. 必须回答的决策（输出到决策包）

| # | 决策 | 建议 | 阻塞实现？ |
|---|---|---|---|
| D1 | AgentRun 是读模型还是新表 | 读模型优先；不足再 additive 表 | 是 |
| D2 | 编排模式 | manager-as-tools 优先；handoff 后续 | 是 |
| D3 | 子上下文 | 只传 prompt+引用，不传全历史；默认只回摘要 | 是 |
| D4 | 结果协议字段 | status/summary/artifacts/diff/checkpoint/conflicts/usage | 是 |
| D5 | 事件归属字段与 stream | agent_id/parent_agent_id/agent_run_id；单 session 流 + 归属过滤 | 是 |
| D6 | 写隔离 | 写类 worktree、只读共享、unique-writer | 是 |
| D7 | 权限 | 只收紧、集中审批、headless ask→deny | 是 |
| D8 | 并发/嵌套/超时 | 4/1/2 层、600s；可调 | 是 |
| D9 | UI 首版范围 | 列表+状态+子 trace 下钻；消息/停止后置 | 否（可分期） |
| D10 | 迁移/回滚 | flags 默认 false；旧 worker 行为不变 | 是 |

> 每项在正式文档中必须给出：推荐/备选、为什么、影响面、回滚、需谁签字、是否阻塞。

## 4. 可写白名单

- `doc/电子规划/ag/design/AgentRun-与子智能体.md`（新建）
- `doc/电子规划/ag/report/WB-6-决策包.md`（新建，签字记录）
- **不改** 任何代码/CSS/contracts/DB/WS/前端；不创建 worktree；不跑子 agent。

## 5. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 12 个章节完整；D1-D10 每项有推荐/备选/影响/回滚/签字人 | 文档结构 + 审阅 |
| V-2 | 与现有 tasks/task_runs/sessions、TaskScheduler/ManagerAgent、事件 registry 逐项对齐 | 引用/映射表 |
| V-3 | 明确“不建第二状态源/不新增 WS/不默认暴露 raw CoT” | 设计约束 |
| V-4 | 给出可拆分的实现卡清单（WB-7+）与依赖顺序 | 文档 §实现路线 |
| V-5 | 零代码/CSS/契约/DB diff | `git status --short` + `git diff --stat` |
| V-6 | 未实测/待裁决项列明；不把设计示意写成实测 | 报告 |

## 6. 停手

- 需要改 contracts/DB/WS/代码才能把设计说清 → 不做，只列“需要的 L1 变更清单”。
- 需要启动子 agent/Worktree/真实服务 → 停，交主控。
- 发现与 SE-5/6/7、G3、PET 语义冲突 → 停，贴证据。
- 设计无法在现有事件/任务模型上落地且必须第二状态源 → 停，交 AG-ARCH 裁决。

## 7. 交付

- `doc/电子规划/ag/design/AgentRun-与子智能体.md`
- `doc/电子规划/ag/report/WB-6-决策包.md`：D1-D10 签字表、未决项、可拆实现卡。
- **不 commit**；由主控统一提交。