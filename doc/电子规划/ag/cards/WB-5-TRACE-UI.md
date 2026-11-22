# WB-5 · 工作台事件 Trace UI v1（工具 / 权限 / 校验 / 子 Agent 下钻）

- 依赖：WB-3c 只读事件端点；WB-3d 提供真实事件样本（至少一次 allow/deny/verification/checkpoint）。
- 现状（现采）：中栏有 ThinkingChain/ToolCallCard/TaskCard，右侧有 TaskTrackerPanel；MultiAgentPanel 的父子结构靠轮询 `GET /tasks/{id}`（默认 15s），工具参数/结果在抽屉/TaskStep，时间线只显示步骤摘要；没有事件游标/回放，也没有子 agent 下钻。
- 定位：**纯前端投影卡**，让 WB-3c/3d 的事件真正可见；不改后端、不改 WS 契约、不做子 Agent 通信/Worktree。

## 1. 目标 / 非目标

### 目标

1. 新增事件 API client：`GET /tasks/{id}/events`、`GET /sessions/{id}/events`，支持 `after/limit/types`；错误/空态可见。
2. 新增事件投影 store/reducer：按 `stream_id + seq` 游标加载、按 `event_id` 去重；把事件映射为：
   - 计划/步骤/工具调用/权限请求与决定/写后校验/完成判定/checkpoint/错误；
   - 工具卡：工具名、参数引用、结果引用、状态、真实耗时；缺失字段只渲染骨架；
   - 权限卡：工具、风险、允许/拒绝/超时；不展示密钥/全文；
   - 校验/checkpoint 徽标：verified/failed/unverified、saved/resumed。
3. 时间线接入 ThinkingChain：
   - 完成后折叠、失败保持展开（复用现有规则）；
   - 真实 duration/阶段标签，不用定时器“演”进度；
   - 未知事件类型进通用卡，不丢事件。
4. 子 Agent 面板 v1：
   - 保留现有 MultiAgentPanel 的父任务分组/状态；
   - 选中 worker 后按 `task_id` 加载其事件，下钻展示该子任务的工具 trace（抽屉或内嵌）；
   - 父子结构优先用任务 API 的 `parent_task_id`；事件带 `agent_id` 时按 agent 过滤；**不做发消息/停止/Worktree**（下一卡）。
5. 刷新/重连：
   - 按 cursor 续拉，去重且不丢页；保留滚动位置；
   - 事件 API 不可用时回退现有 WS/TaskStep 行为，显示明确降级提示，不阻塞聊天。
6. 真实性与回归：不造步骤、不造耗时、不用 mock 冒充真后端；保留现有 SE-5/6/7 行为。

### 非目标

- 不改后端/DB/contracts/WS；不新增 WS 事件或字段。
- 不做子 agent 发消息/停止/审批聚合/Worktree/团队管理（WB-6 设计后另卡）。
- 不做大规模视觉重构；不重写 ConversationPanel/ComposerBar。
- 不做原始 CoT 展示；只展示事件/步骤/摘要。

## 2. 交互与数据流

```text
任务选中 / WS task_progress / agent_status
  → eventTrace.load(task_id, after_cursor)
  → GET /api/v1/tasks/{id}/events?after=&limit=
  → normalize + dedupe(event_id) + group(step_order/tool_call_id)
  → ThinkingChain / ToolCallCard / PermissionCard / Badge
  → MultiAgentPanel：选中 worker → load(worker_task_id) → 子 trace
```

- 事件是时间线的**证据源**；现有 `task_progress` 只作为“触发刷新/运行态”的提示，不与其字段混用造数据。
- 游标按任务/会话各存一份；任务切换时重置；不支持跨 stream 全序，按 `occurred_at` 仅做展示排序。
- 事件 API 尚未就绪时，卡可先完成 reducer/组件骨架与回退路径，但**不得把 fixture 当成真后端验收**。

## 3. 可写白名单

- `frontend/src/api/events.ts`（新增）
- `frontend/src/stores/eventTrace.ts` 或 `frontend/src/composables/useEventTrace.ts`（新增，二选一）
- `frontend/src/components/workbench/ThinkingChain.vue`
- `frontend/src/components/workbench/ThinkingStepItem.vue`
- `frontend/src/components/workbench/ToolCallCard.vue`
- `frontend/src/components/workbench/TaskCard.vue`
- `frontend/src/components/workbench/TaskDrawer.vue`
- `frontend/src/components/workbench/TaskTrackerPanel.vue`
- `frontend/src/components/MultiAgentPanel.vue`
- `frontend/src/views/Dashboard.vue`（仅接线/最小改动）
- `frontend/tests/wb5-*.spec.ts`（纯 reducer/API adapter；组件按源码门禁）
- `doc/电子规划/ag/report/WB-5-报告.md`
- **不改** `contracts/**`、`backend-java/**`、`ai-python/**`、`database/**`、`src/ws/client.ts`、`src/views/Agents.vue`、`ComposerBar.vue`、`session.ts`、PET/语音链。

## 4. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 真实任务事件能在时间线逐条渲染；工具参数/结果/状态与 API 一致 | 真后端 task_id + 截图/接口对照 |
| V-2 | 权限 allow/deny、verification failed/unverified、checkpoint saved/resumed 有可见卡/徽标 | 真任务 + 截图 |
| V-3 | 分页 cursor 无重复/漏页；刷新/切换任务后去重正确；滚动位置保持 | vitest + 手工 |
| V-4 | 子 Agent 面板选中 worker 能下钻其工具 trace；父分组/状态不回归 | 真后端 + 截图 |
| V-5 | 失败步骤展开、完成折叠、真实耗时；无假计时器/假数据 | 源码门禁 + vitest |
| V-6 | 事件 API 不可用时回退旧行为且提示可见；不阻塞聊天 | 故障注入/停服前测试 |
| V-7 | 零后端/契约/WS diff；不影响 SE-5/6/7 | `git status` + 回归测试 |

## 5. 停手

- WB-3c 未就绪/字段不足（如无 event_id/seq/types）→ 停，贴所需字段，不改后端。
- 需要新增 WS 事件/字段或改契约 → 停，交 AG-ARCH/G-A2。
- 需要后端新增“子 agent 汇总/消息”接口 → 停（WB-6 后另卡）。
- 需要重构 ConversationPanel/ComposerBar 或改 session.ts → 停，交主控评估。
- 与 `doc/前端重构/02-任务与会话-任务书.md` 的 AG-FE-CORE 仍在修改的 `workbench/**`/`Dashboard.vue` 冲突 → 停，贴冲突点。
- 无法用真实事件验证、只能靠 mock → 停，报告未实测。

## 6. 交付

- 前端代码 + `frontend/tests/wb5-*.spec.ts` + `doc/电子规划/ag/report/WB-5-报告.md`：
  真后端 task_id、事件条数、渲染截图/关键 DOM、`vue-tsc`/vitest/源码门禁原始输出、`git status --short`、白名单 diff、未实测项。**不 commit**。