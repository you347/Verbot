# WB-8 · delegate + manager-as-tools + 结果协议（Stage B 第二卡）

- 类型：Java + Python 实现；新增 **L1-C3 internal delegate 端点**；开关默认 false。
- 依赖：WB-7 读模型/事件归属；WB-6 D2/D3/D4/D8 已签（2026-11-23）；L1-C3 端点按 D2 口径落地（AG-ARCH 如要求改 shape → 停手）。
- 定位：让父 Agent 通过 `delegate` 工具创建**一个**子 run，子 run 在隔离上下文执行并返回摘要/引用；父保留最终回答/汇总（manager-as-tools），不采用 handoff。

## 1. 目标 / 非目标

### 目标

1. **Java internal delegate 端点**（additive，L1-C3）：
   ```http
   POST /api/v1/internal/tasks/{task_id}/delegate
   X-Internal-Key: <internal>
   { "agent_id": 7, "description": "...", "role": "reviewer",
     "depends_on": [], "command_mode": "goal",
     "tool_allowlist": ["file_read"], "budget": 20000,
     "context_policy": "isolated" }
   → 200 { "accepted": true, "task_id": 1080, "agent_run_id": "<run_id>", "status": "created" }
   ```
   - 校验：父任务存在/未软删；父任务 owner 只由 internal 信任链保证（不采信外部 user_id）；嵌套深度 ≤2；单父 ≤4 子；父 total timeout/budget 未耗尽；agent 存在；有效工具 = 父 mandate ∩ 子 agent 技能 ∩ `tool_allowlist`（基础 D7）；冲突/扩权返回 `accepted=false + reason_code`（`permission_widening`/`children_limit`/`depth_limit`/`budget_exhausted`/`agent_not_allowed`）。
   - 写入：复用现有 `TaskWriteTxService`/`TaskMandateService`/`task_runs` 事务，创建 child task + run + mandate；**不新增表/列**；返回 `agent_run_id=run_id`。
   - 不直接执行子任务；执行由 Python delegate 工具用现有 worker/supervisor 单子任务批次完成（避免复制调度器）。
2. **Python `delegate` 工具**：
   - 新增工具（名称 `delegate`/等价），参数：agent_id、description、role、depends_on、tool_allowlist、budget、context_policy；**默认 flag false，不改变现有工具目录**。
   - 父 agent 调用 → 通过 `java_callback`/内部客户端调 Java delegate 端点（X-Internal-Key，不直写 DB）→ 用 `run_supervisor_task` 单子任务或 `_run_worker_subtask` 执行 → 返回 D4 结果；父保留控制权。
   - 首版**同步**：delegate 工具等待子 run 结束并返回摘要；异步 spawn/list/wait/send/stop 留给 WB-9。
3. **上下文隔离（D3）**：
   - 子 state `conversation_history=[]`、只传 description/constraints/refs；不传父完整历史/CoT。
   - 子 run 默认**不写父会话 assistant 消息、不发父 notification/TTS、不写父短期记忆**；通过 state 标记/开关实现，旧 supervisor 路径行为不变。
4. **结果协议（D4）**：
   - 返回 `{agent_run_id,task_id,parent_task_id,agent_id,status,summary,artifacts,diff,checkpoint_refs,conflicts,usage,error,open_issues,evidence}`；
   - 摘要 ≤2KB + 引用；落 `work_reports`（优先 JSON 新键，不新建表）。
5. **限额（D8 基础）**：≤4 children/父、全局 ≤4 并发、单 agent ≤1、600s/子、嵌套 ≤2、父总超时 1800s；取消级联（复用现有 stop/registry）。
6. 开关 `ag_subagent_delegate_enabled` 默认 false；关闭时行为与当前 supervisor 完全一致。

### 非目标

- 不做 handoff；不做 async background/控制面 send/stop（WB-9）；不做 worktree/unique-writer（WB-11）；不做完整权限交集审计（WB-10，本卡只做基础 allowlist）；不做 UI（WB-12）；不做预算评测（WB-13）。
- 不新增 DB 表/列/WS/事件类型；不改现有 `POST /tasks/{id}/supervise` 用户端点语义。

## 2. 端点与结果语义

- Internal key 复用现有 `X-Internal-Key` 通道；不接受外部 JWT 替代。
- `accepted=false` 必须带 `reason_code`；HTTP 200 返回拒绝（与现有 callback 风格一致）或 403/409（由实现选择并一致），但不得静默创建半套数据。
- 子 task/run/mandate 的创建必须与父状态/配额检查同事务；失败不留下孤儿子任务（复用 `prepareSupervise`/`failSupervise` 补偿模式）。
- `agent_run_id` 直接使用 `task_runs.run_id`（D1），不新造 ID。
- 结果只存引用/摘要；`diff/checkpoint_refs/usage` 以引用 ID/JSON 表示，不存正文/堆栈。

## 3. 可写白名单

- Java：`backend-java/**/task/**`（internal delegate controller/service）、`backend-java/**/agent/client/**`（如需 internal client 复用）、对应测试。
- Python：`ai-python/app/tools/**`（delegate 工具注册/实现）、`app/core/orchestrator.py`（工具执行/上下文隔离/结果收口，**本卡唯一写者**）、`app/services/java_callback.py` 或新增内部客户端、`app/core/config.py`（仅 additive flag）、`app/schemas/**`（工具入参/结果，additive）、对应测试。
- `contracts/openapi/java-api.yaml`（internal 段 additive）；`doc/电子规划/ag/report/WB-8-报告.md`。
- **不改** `database/**`、`contracts/ws/**`、`contracts/events/**`、frontend、registry 既有语义、现有 supervisor API。

## 4. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | internal delegate 创建 child task/run/mandate，`agent_run_id=run_id`，父/子关系正确 | 单测 + 真实 DB |
| V-2 | 父 agent 的 delegate 工具一次创建并执行一个子 run，返回 D4 摘要；父继续回答 | 真实任务/单测 |
| V-3 | 子默认不写父会话消息/通知/记忆；旧 supervisor 行为不变 | 回调计数 + 回归 |
| V-4 | 4 子/深度 2/超时/预算/工具扩权/冲突 → 拒绝且不落半套数据 | 负例单测 |
| V-5 | flag=false 时工具目录/行为零差异 | 回归 + 工具目录快照 |
| V-6 | 无 DB/WS/事件类型/前端改动；OpenAPI 仅 additive | git diff |
| V-7 | 结果摘要 ≤2KB，引用不存正文；无密钥/堆栈 | 单测/DB 检查 |

## 5. 停手

- L1-C3 端点 shape 未获 AG-ARCH 确认、需要 DB 表/列/WS、需要新依赖/模型路由 → 停。
- 需要 async/控制面/UI/worktree/完整权限交集 → 停（后续卡）。
- 父 Mandate 交集无法在现有 mandate/skills 数据上计算 → 停并贴样例。
- 与 WB-7/其他 Lane 的 Java event/task 文件冲突 → 停，贴冲突点。

## 6. 交付

- 代码 + 测试 + `doc/电子规划/ag/report/WB-8-报告.md`：端点示例、拒绝矩阵、真实任务 ID、原始测试输出、git status、白名单 diff、未实测项。**不 commit**。