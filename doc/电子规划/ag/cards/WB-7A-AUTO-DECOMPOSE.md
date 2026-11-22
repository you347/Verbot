# WB-7A · 自动拆解（Leader LLM 生成子任务方案，用户确认后执行）

- 类型：全栈实现卡（Python + Java + OpenAPI additive + 前端）；**不新建 Agent 运行时**。
- 依赖：无（复用现有 `POST /tasks/{id}/supervise` / `TaskScheduler` / `ManagerAgent`）；与 G-B2 可并行，但 TaskDrawer/api/task/Java task 包为唯一写者。
- 定位：Qoder 式触发的 **Stage A**：用户点「自动拆解」→ Leader LLM 生成 2~4 个子任务方案 → 预览/编辑 → 用户确认后才走现有 supervise 并行执行。
- 关键约束：decompose 本身**零副作用**；不自动执行；不新增 DB/WS/AgentRun/权限语义。

## 1. 目标 / 非目标

### 目标

1. 顶层任务抽屉新增「自动拆解」按钮（保留原手工「拆解执行」）。
2. 新增 `POST /api/v1/tasks/{task_id}/decompose`（additive）：根据父任务输入 + 当前用户可用 Agent 目录，生成 2~4 个子任务方案。
3. 方案进入现有拆解弹窗：Agent、描述、依赖、理由可编辑；用户点「开始并行执行」才调用现有 `POST /supervise`。
4. LLM 失败/非法输出：明确错误并回退手工填写，不伪造方案、不自动执行。
5. 复用现有 `supervise` 链路（子任务/父子 run/ManagerAgent 汇总）；本卡不改执行语义。

### 非目标

- 不做主 Agent 自动 `delegate` / AgentRun / 子 run 身份（Stage B，WB-6 签字后）。
- 不做 worktree/唯一写者/权限交集/Teams（Stage B/C）。
- 不新增 DB 表/列、WS 事件、事件日志字段；不改 `supervise`/调度器/ManagerAgent 语义。
- 不做自动执行、后台静默拆解、无限重试。
- 不新增第三方依赖；不新增模型路由/密钥（复用 `app/core/llm.py`）。

## 2. 现状与复用点

- 现有手工入口：`TaskDrawer.vue` 的 `can_supervise`（顶层任务）、`supervise_rows`、`handle_supervise`；确认后 `POST /tasks/{id}/supervise`。
- 现有后端：`TaskController.supervise` → `TaskServiceImpl.supervise`（归属校验、子任务/父子 run/Mandate、调 Python `/tasks/supervisor`）。
- 现有执行：`run_supervisor_task`（`TaskScheduler` ≤4/≤4/1/600s）+ `ManagerAgent` 汇总；本卡只填 `subtasks`，不改执行层。
- 现有 LLM：`app/core/llm.py` 的模型工厂；不要硬编码模型名/密钥。

## 3. API 语义

### 3.1 公共端点（OpenAPI additive）

```http
POST /api/v1/tasks/{task_id}/decompose
Authorization: Bearer <JWT>
Content-Type: application/json

{ "max_subtasks": 3, "instruction": "可选补充要求（≤500 字）" }

200:
{ "subtasks": [
  { "agent_id": 7, "description": "审查 API 命名并给出修改建议", "depends_on": [], "reason": "只读审查，适合 reviewer" }
] }
```

- 仅任务所有者；仅顶层任务（`parent_task_id == null`）；与手工拆解同条件，不新增状态门槛。
- `max_subtasks` 默认 3，范围 2..4；越界 400。
- `instruction` 可选，≤500 字；只作为补充要求，不覆盖系统约束。
- `agent_id` 必须属于当前用户可用/启用的 Agent 列表；`depends_on` 为本次结果下标（0 起），必须无自环/环、在范围内。
- 至少 2 个、至多 `max_subtasks` 个；描述非空且 ≤500 字。
- **decompose 不创建 tasks/task_runs/mandates/conversation_logs，不执行工具，不写 DB。**
- 错误：越权/非顶层 404/400；参数非法 400；LLM 失败/超时/非法 JSON 422 或 502；错误信息可展示但不含 prompt/密钥。

### 3.2 Java → Python 内部端点

```http
POST /internal/tasks/decompose
{
  "parent_task_id": 123,
  "user_id": 1,
  "input_text": "...",
  "workspace_path": "...",
  "max_subtasks": 3,
  "instruction": "",
  "agents": [
    {"agent_id": 7, "name": "reviewer", "description": "...", "skills": ["file_read"]}
  ]
}
→ 200 {"subtasks": [...]}
```

- 复用现有 internal key 鉴权；Java 不把 API key/工作区文件内容传给 Python；Python 不直连 MySQL。
- Agent 目录由 Java 按当前用户归属/启用状态生成；只传 id/name/description/skills，不传密钥。

## 4. LLM 与校验

- 复用 `app/core/llm.py` 的现有模型工厂（建议低温度；具体 chat/reasoning 档由实现者按现有成本策略选，不新增模型路由）。
- 一次点击一次调用；超时/失败不无限重试；记录一次用量（复用现有 usage 回调路径，如可）。
- Prompt 只含父任务输入、Agent 目录、可选 instruction；明确“不得调用工具、只输出 JSON”。
- Python 侧严格校验：
  - 2..max 个子任务；agent_id 在目录中且不重复到无法调度（同一 Agent 可多子任务但受 ≤1 并发限制，需在 reason 中说明）；
  - 描述非空/≤500；depends_on 为整数下标、无自环/环；
  - 未知字段忽略；非法 JSON/超时/非法 agent 一律报错，不伪造。
- 不把父任务文件内容/密钥/完整 Agent 配置放入 prompt。

## 5. 前端交互

- `TaskDrawer.vue`：
  - 在「拆解执行」旁新增「自动拆解」按钮（仅 `can_supervise` 时显示）；点击后 loading，调用 decompose。
  - 成功：复用现有拆解弹窗，将返回方案填入 `supervise_rows`（Agent、描述），并展示 depends_on/理由摘要；用户可修改、增删。
  - 失败/超时：保留手工入口，明确提示“自动拆解失败，请手工填写/重试”；不自动提交。
  - 用户点击「开始并行执行」才调 `superviseTask`；decompose 不改变任务状态。
- `frontend/src/api/task.ts`：新增 `decomposeTask(task_id, payload)` 类型/调用；不新增 WS。
- 保持现有手工路径、样式和错误提示；不做大改版。

## 6. 可写白名单

- Python：`ai-python/app/services/decompose.py`（新）、`app/routers/internal.py`（仅新增内部路由）、`app/schemas/internal.py`（additive）、`tests/test_wb7a_decompose.py`
- Java：`backend-java/**/task/**`（TaskController/Service/相关 DTO）、`backend-java/**/agent/client/**`（internal client）、对应测试
- `contracts/openapi/java-api.yaml`（**仅 additive** decompose 端点/响应）
- 前端：`frontend/src/api/task.ts`、`frontend/src/components/workbench/TaskDrawer.vue`、`frontend/tests/wb7a-*.spec.ts`
- `doc/电子规划/ag/report/WB-7A-报告.md`
- **不改** `database/**`、`contracts/ws/**`、`contracts/events/**`、事件日志、权限/快照/调度器/ManagerAgent 语义、PET/SE；不新增依赖。

## 7. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 顶层任务返回 2~4 个合法方案；agent_id 均为当前用户可用 Agent | 单测 + 真 LLM 手动 |
| V-2 | 非法 agent/环/超上限/非法 JSON/超时 → 明确错误；UI 回退手工 | 单测 + 前端测试 |
| V-3 | decompose 前后 tasks/task_runs/mandates 行数不变 | DB 计数/测试 |
| V-4 | 用户确认后走既有 supervise；子任务/父子 run/ManagerAgent 正常 | 接口 + 真任务 |
| V-5 | 手工拆解路径零回归；无 WS/DB 契约改动；OpenAPI 纯 additive | `git diff` + 回归 |
| V-6 | 不泄露密钥/文件正文；一次点击一次 LLM 调用；错误不暴露 prompt | 单测/日志检查 |
| V-7 | 前端 loading/失败回退/编辑后确认路径正确 | vitest/type-check + 手工 |

## 8. 停手

- Q-D1 未批准新增 LLM 调用/需要新模型/密钥/依赖 → 停。
- 需要 DB/WS/新任务状态/自动执行（无用户确认） → 停。
- 需要改 `supervise`/调度器/ManagerAgent/权限语义 → 停（Stage B）。
- LLM 输出无法稳定校验、需要无限重试 → 停，降级手工。
- 与 WB-5/G-B2 的 TaskDrawer/api/task/Java task 文件冲突 → 停，贴冲突点。

## 9. 交付

- 代码 + 测试 + `doc/电子规划/ag/report/WB-7A-报告.md`：端点、prompt/校验、失败回退、原始测试/type-check、DB 前后计数、真实任务（如主控跑）、`git status --short`、白名单 diff、未实测项。**不 commit**。