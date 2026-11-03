# P4-E · 协作可观测性 + 待确认计划入口（AG-FE-OBS）

- 依据：`P4落地设计.md` §3（T47/T48 后续波次）；问题清单 P1-1、P1-2、P0-3
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 现状：`GET /api/v1/messages`、`GET /api/v1/workspaces` **前端 0 调用**；
  `plan_review` 只走 WS，错过事件后 `waiting_input` 任务无入口确认
- 可写路径：`frontend/src/api/message.ts`（新增）、`frontend/src/api/workspace.ts`（新增）、
  `frontend/src/views/Tasks.vue`、`frontend/src/views/Agents.vue`、
  `frontend/src/components/observability/**`（新增）、`doc/电子规划/p4/report/P4-E-报告.md`
- 禁止：`router/index.ts`、`AppLayout.vue`、`Voice.vue`、`styles/**`、`theme.css`、
  `api/task.ts`（**只读**，类型不够就本地声明，不要改它）、`package.json`、
  `backend-java/**`、`ai-python/**`、`contracts/**`
- 交付物：`doc/电子规划/p4/report/P4-E-报告.md`

## 动作

1. `api/message.ts`：`listMessages({ task_id?, workspace_id?, agent_id?, message_type?, status?, page, size })`，
   类型严格对齐契约 `MessageItem`（共 15 个字段：`id / workspace_id / sender_agent_id / recipient_agent_id /
   message_type / task_id / request_id / purpose / info_scope / body / status / priority / token_budget /
   created_at / updated_at`）。
2. `api/workspace.ts`：`listWorkspaces()`（`id / name / description`）。
3. `Tasks.vue` 详情新增**「协作」页签**：
   - 按 `task_id = 当前任务` 查询，分页（默认 20）；
   - 卡片展示 `from → to`（用 agents 列表把 id 映射成名字，查不到就显示 `#id`）、`message_type`、
     `status`、`purpose`、时间、`body` 摘要（可展开）；
   - **两种空态必须区分**：① 该任务确实没有通信；② 当前任务是父任务，子任务的通信在各自任务下
     （提示文案，不伪造分组）。
4. `Agents.vue` 表单新增**「工作区」下拉**（提交 `workspace_id`），与既有 `workspace_path`（文件路径）
   **两个字段同时存在**，界面上要有区分说明。禁止把 `workspaces` 当路径选择器。
5. `Tasks.vue` 详情新增**「待确认计划」卡片**：当 `status === 'waiting_input'` 且 `plan_steps` 非空时渲染，
   展示步骤并可「确认执行 / 驳回」，调**既有** `POST /tasks/{id}/confirm`（带 `confirmed`），
   成功后刷新详情。**不新增后端字段、不改契约。**
6. 可选增量：若 `agent_message` 事件已通电（P4-F 卡），订阅后只做「有新记录」提示与增量追加；
   收不到事件时靠手动刷新，**不得伪造实时**。

## 验收（贴原始输出）

1. `npm run type-check` = 0 error。
2. 真实通信记录可见：跑一次 `POST /tasks/{id}/supervise`（两个子任务）后，协作页签出现记录；
   若库中只有一个 Agent，可在 demo 账号下**真实新建**第二个 Agent 用于联调，并在报告说明用了哪种方式。
3. 空态两种文案分别可见（用一个无通信任务 + 一个父任务各验一次）。
4. Agent 表单：选择工作区 → 保存 → 刷新后回显正确；`workspace_path` 未被覆盖。
5. 关页面 → 用 plan 模式建任务 → 重新打开页面 → 详情出现「待确认计划」→ 确认后任务继续执行至终态。
6. 控制台 0 error；`api/task.ts` 无改动（`git diff --stat` 证明）。

## 上报

- `GET /messages` 返回字段不足以区分请求/响应/广播 → 停，上报（可能需契约只增字段）。
- 父任务场景下**拿不到子任务 id 列表**（`TaskListItem` 无 `parent_task_id`）→ 按第 3 条降级处理并**明确上报**，
  不要自己拼一个假分组。
- `confirm` 返回 409 且无业务码 → 记录原文并上报（码表缺口属 L1）。
