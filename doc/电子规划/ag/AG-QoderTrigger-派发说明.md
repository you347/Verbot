# AG Qoder 式触发 · 分阶段派发说明

> 定位：跨卡编排文档，**非 L1 契约、非 L2 真源**。契约真源仍是 `contracts/**` + ADR + `database/schema.sql`。
> 依据：`AG-WaveB2-派发说明.md`、`WB-6-决策包.md`、`cards/WB-6-AGENT-RUN-DESIGN.md`、现有 `POST /tasks/{id}/supervise` / `TaskScheduler` / `ManagerAgent` / MultiAgentPanel。
> 目标：把当前“用户在抽屉里手工填子任务”的触发，逐步升级为 Qoder 式触发；不一次性引入第二状态源或不可控的自动执行。

## 0. 结论

Qoder 式触发拆成三层，Verbot 分三阶段补齐：

| 阶段 | 能力 | 是否自动执行 | 依赖 | 状态 |
|---|---|---|---|---|
| **A. 自动拆解（本轮先做）** | 用户点「自动拆解」→ Leader LLM 生成 2~4 个子任务方案 → 预览/修改 → 确认后复用现有 `supervise` | **否**：必须用户确认 | 无（复用现有 supervise） | 卡 `WB-7A` 已起草 |
| **B. delegate / AgentRun** | 主 Agent 在任务循环里调用 `delegate` 创建子 run；显式点名 / 按角色 description 隐式委派；父子事件、权限交集、worktree、控制面 | 是（受权限/上限约束） | **WB-6 D1-D8/D10 签字** + G-B2（WB-3c/3d 合并、worker run_id 修复） | 未卡化，待签 |
| **C. Agent Teams / TL** | 角色团队、负责人/团员、团队任务与权限面板 | 是 | B 完成后的独立设计 | 未卡化 |

**一句话**：Stage A 先给“负责人拆解”的体验和低风险闭环；Stage B 才做真正的主 Agent 自动委派；Stage C 再做团队。

## 1. 现状与差距

- 当前唯一触发：顶层任务抽屉「拆解执行」→ 用户至少填 2 行（Agent + 描述）→ `POST /tasks/{id}/supervise` → Java 建子任务/子 Mandate/父子 run → Python `/tasks/supervisor` → ≤4 worker + ManagerAgent 汇总。
- 缺：模型生成子任务方案、角色描述路由、主 Agent 可调用 `delegate`、AgentRun 身份、父子事件归属、权限交集、worktree/唯一写者。
- 现有资产可直接复用：`TaskScheduler`（纯规则）、`ManagerAgent`（LLM 汇总）、`supervise` 链路、子任务 `parent_task_id`、MultiAgentPanel。
- 风险（WB-6 已记录）：子 Mandate 可能比父宽、worker 复用父 session、worker state 缺 `run_id`/`token_budget`、无 worktree、UI 15s 轮询。

## 2. Stage A · 自动拆解（先做）

### 2.1 目标

1. 顶层任务抽屉新增「自动拆解」入口；一次点击调用 Leader LLM 生成 **2~4 个**子任务方案（执行 Agent、描述、依赖、理由）。
2. 结果进入现有拆解弹窗，用户可改 Agent/描述/依赖；**只有点击「开始并行执行」才调用 `supervise`**，decompose 本身零副作用。
3. LLM 失败/返回非法：明确报错并回退手工填写，不伪造子任务、不自动执行。
4. 复用现有 `TaskScheduler`/`ManagerAgent`/`supervise`，不新建子 Agent 运行时；不新增 DB/WS。

### 2.2 API（additive）

```http
POST /api/v1/tasks/{task_id}/decompose
Authorization: Bearer <JWT>
{ "max_subtasks": 3, "instruction": "可选补充要求，≤500 字" }
→ 200 { "subtasks": [
    { "agent_id": 7, "description": "...", "depends_on": [], "reason": "..." }
  ] }
```

- 仅任务所有者、仅顶层任务（`parent_task_id == null`）；与手动拆解同条件，不新增状态门槛。
- `max_subtasks` 默认 3，范围 2..4；`instruction` 可选、≤500 字。
- decompose **不写 tasks/task_runs/mandates/conversation_logs**，不创建子任务。
- Java 只做鉴权/校验/转发；Python 内部端点 `POST /internal/tasks/decompose` 调 LLM。
- 返回的 `agent_id` 必须属于当前用户可用的 Agent 列表；`depends_on` 为本次结果下标，0 起，无自环/环。
- 错误：LLM 失败/超时 502；输出不合法 422/400；越权/非顶层 404/400；UI 回退手工。

### 2.3 LLM 与安全

- 复用现有 `app/core/llm.py` 的模型工厂（建议 `chat` 或 `reasoning` 档，低温度）；**一次点击一次调用，不新增模型路由/密钥**。
- Prompt 只含：父任务输入、可用 Agent 的 id/name/description/skills、可选 instruction；**不传 API key/工作区文件内容/密钥**。
- 严格 JSON 输出；Python 侧校验 2..max、agent_id 合法、描述非空、依赖合法；失败即报错，不重试到无限。
- 不在 decompose 中执行工具、不做网络请求、不写任务表。

### 2.4 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 顶层任务返回 2~4 个合法方案，agent_id 全部属于当前用户 | 单测 + 真 LLM 手动 |
| V-2 | 非法 agent/依赖环/超上限/非法 JSON/LLM 超时 → 明确错误，UI 回退手工 | 单测 |
| V-3 | decompose 本身不产生 tasks/task_runs/mandates 行 | DB 前后计数 |
| V-4 | 用户修改后确认，才调用现有 supervise；子任务/父子 run 正常 | 接口 + DB |
| V-5 | 手工拆解原路径零回归；不改 WS/DB 契约 | 回归测试 + git diff |
| V-6 | 不泄露/不打印 key、prompt 不含密钥；一次调用仅一份用量 | 测试/日志 |

### 2.5 白名单（单 Lane 全栈）

- `ai-python/app/services/decompose.py`（新）、`app/routers/internal.py`、`app/schemas/internal.py`（additive）
- `backend-java/**/task/**`（TaskController/Service、DTO）、`backend-java/**/agent/client/**`（internal client）、对应测试
- `contracts/openapi/java-api.yaml`（**仅 additive** decompose 端点/响应）
- `frontend/src/api/task.ts`、`frontend/src/components/workbench/TaskDrawer.vue`、必要测试
- `doc/电子规划/ag/report/WB-7A-报告.md`
- **不改** database/WS/事件日志/权限/工作区快照/PET/SE；不新增依赖；不自动执行。

### 2.6 停手

- 需要新增 LLM 调用未获批准、需要新模型/密钥/依赖 → 停。
- 需要 DB/WS/新任务状态/自动执行（无确认） → 停。
- 需要改 `supervise` 语义或 AgentRun → 停（Stage B）。
- LLM 输出无法稳定校验、需要无限重试 → 停，降级手工。

## 3. Stage B · delegate / AgentRun（待 WB-6 签字）

Stage A 只是“Leader 生成方案、用户确认”，**主 Agent 仍不能自主 spawn**。Stage B 才接 Qoder 式隐式触发：

- 主 Agent 工具目录增加 `delegate`/`Agent` 工具：角色/description、prompt、工具白名单、模型、预算、权限、隔离方式。
- 触发模式：显式点名/@；按角色 description 隐式匹配；manager-as-tools（父保留控制权），handoff 后续再议。
- 子 run 创建复用/扩展 supervise；子上下文只传 prompt+引用，默认回摘要；父可 list/read/wait/send/stop。
- 事件：`agent_id/parent_agent_id/agent_run_id` 归属；单 stream 不做全序；WB-3c/3d 先合并。
- 权限：父 mandate ∩ 子工具 ∩ 派发 allowlist；只收紧；审批集中；headless ask→deny。
- 隔离：写类 worktree、只读共享、unique-writer、冲突拒绝；并发 4/1、嵌套 2、超时 600s。
- 前置：**WB-6 D1-D8/D10 签字**；G-B2 完成；worker state 补 `run_id`（否则事件幂等退化）；WB-6 的 9 条阻塞决策 + 12 未决项处理。
- 卡拆分沿用 WB-6 §4：WB-7 读模型/事件归属 → WB-8 delegate/结果 → WB-10 权限 → WB-9 控制面 → WB-11 worktree → WB-12 UI → WB-13 预算/评测。**不得与 WB-3d/G-B2 并行改 orchestrator。**

## 4. Stage C · Agent Teams / TL（后续）

角色团队、负责人/团员、团队任务/进度/权限面板，对应 Qoder Agent Teams / WorkBuddy 专家团；等 B 的 AgentRun/权限/控制面稳定后独立设计，不在本计划直接实现。

## 5. 顺序与唯一写者

```text
Stage A（WB-7A）── 可并行于 G-B2，但 TaskDrawer/api/task/Java task 包为唯一写者
        │
G-B2（3c/3d/5 合并 + 真 E2E）── 必须先完成，Stage B 才有事件归属基础
        │
WB-6 签字（D1-D8/D10）── 阻塞 Stage B
        │
Stage B（WB-7..13）── 按依赖串行/并行
        │
Stage C（Teams/TL）
```

- Stage A 与 WB-5 文件不相交（WB-5 未改 TaskDrawer/api/task.ts；若实际有冲突，停手）。
- Stage A 不依赖 WB-3c/3d；但 **Stage B 依赖 G-B2**。
- Stage A 的 LLM 调用是新增能力，派发前需用户明确批准；默认一次点击一次调用，不做后台自动拆解。

## 6. 裁决记录

| # | 决策 | 建议 | 状态 |
|---|---|---|---|
| Q-D1 | 是否允许新增一次 decompose LLM 调用 | 允许，仅用户点击时一次；不新增模型/密钥 | **已批准（2026-11-22，随「分阶段全做」裁决）** |
| Q-D2 | 自动拆解是否必须用户确认后执行 | 是；decompose 零副作用 | 已按方向确定 |
| Q-D3 | Stage B 触发模式 | manager-as-tools + 显式/description 隐式；handoff 后置 | **已签（WB-6 D2/D5，2026-11-23）** |
| Q-D4 | Stage B 前置 | WB-6 9 条阻塞决策 + G-B2 + worker run_id | **已完成；WB-7 起实施** |

> Stage A 已派发（2026-11-22）：worktree `wb7a`（`feat/wb7a-auto-decompose`，基线 `94c4155`）；真实 LLM E2E 由主控执行，Lane 用 fake LLM 单测，不读 `.env`/不重启服务。
> **Stage A 状态（2026-11-22）**：WB-7A 主体 + 依赖编辑/下发补丁已交付。依赖只允许选择前序子任务（保证无环），删行/过滤后自动重映射，确认时写入 `SubtaskSpec.depends_on`；Python 31 + Java 105 + 前端 type-check/全量 425/426（唯一失败为既有 `pet-idle-emit` CRLF 环境问题）通过。真实 LLM/真任务 E2E 未测，待 G-B2 合并/重启后补。Lane 报告 §5 的“依赖不下发”已被本补丁覆盖，归档时需更正。
> **Stage B 已启动（2026-11-23）**：WB-6 D1-D10 已全签；G-B2 已合入；WB-7（AgentRun 读模型 + 事件归属）已派发到 `wb7`，见 `AG-StageB-派发说明.md`。
> 后续 WB-8 delegate 仍需 L1-C3 internal 端点批准；WB-7 是只读卡，不启动 delegate/worktree。