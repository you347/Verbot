# V2-A1 · 审批状态机与幂等（P0）— Stage V2 Phase A

- 依据：`AG-V2-PhaseA-派发说明.md` §1/§3；`output/verbot-agent-product-research-2026-11-24.md` §4.1/§9.1。
- 基线：D1-3 合并后的 master（当前 `ff79f60`）。
- 性质：**审批可靠性实现卡**；允许一次 additive DB 迁移。不改审批的业务语义（仍是 allow_once / allow_task / deny，超时=拒绝）。

## 1. 目标

1. **并发不互相覆盖**：前端不再用全局单例 `tool_permission`；改为按 `task_id + request_id` 归档的 Map/队列，一个请求的响应只影响自己。
2. **失败可恢复**：请求状态至少覆盖 `requested / submitting / approved / denied / failed / expired`；提交中防重复点击；失败保留原请求并允许重试；成功必须等 Java 2xx 后才移除。
3. **服务端持久化**：Java 保存审批请求与决定，按 `(approval_task_id, request_id)` 幂等；浏览器重连/刷新后可通过 owner-only API 补拉仍 pending 的请求。
4. **参数与策略绑定**：审批绑定 `tool + args_hash + policy_version + run_id`；Python 回执时复核，任一不符即拒绝执行（不静默降级）。
5. **不重复执行**：同一 `request_id` 重复决定只产生一次有效决策；已超时/已决定/任务已结束的请求不得再触发工具执行。

## 2. 非目标

- 不做 Python 进程重启后的 run 自动 resume（属控制面/恢复卡）；重启后等待中的 Future 丢失时，只能标记 expired，不得假装批准。
- 不做“所有 file_write 都弹窗”的风险分类扩张（属后续卡）；本卡只固化现有高风险/MCP/策略 ask 的审批链路。
- 不改 SandboxGuard/NetworkGuard/Mandate 的语义；不改审批三档枚举。
- 不新增 LLM 调用、不新增第三方依赖、不改 WS 鉴权（A6 单独做）。

## 3. 可写白名单

### DB

- `database/schema.sql`
- `database/migrations/2026-11-26_tool_permission_requests.sql`（新建）
- `database/migrations/2026-11-26_tool_permission_requests_rollback.sql`（新建）
- 建议表 `tool_permission_requests`：`id / request_id / task_id / approval_task_id / user_id / agent_id / run_id / tool / risk / args_hash / policy_version / status / decision / reason / expires_at / decided_by / decided_at / created_at / updated_at`；唯一键 `(approval_task_id, request_id)`；索引 `(approval_task_id, status, expires_at)`。字段名可微调，但幂等键与绑定字段必须存在。

### Java

- `backend-java/src/main/java/com/verbot/task/**`（审批 service/controller/DTO；可新增 `ToolPermissionService` / `InternalToolPermissionController`）
- `backend-java/src/main/java/com/verbot/common/**`（仅必要错误码/配置，不扩码表语义）
- 对应 `backend-java/src/test/java/com/verbot/task/**`
- `contracts/openapi/java-api.yaml`（additive：pending 查询；现有 permission 端点补幂等/错误说明）
- `contracts/openapi/python-internal.yaml`（additive：注册请求；回执字段）
- `contracts/ws/events.md`（additive：审批事件字段，不改旧字段）

### Python

- `ai-python/app/core/orchestrator.py`（审批/Future/回执/参数 hash/策略版本段）
- `ai-python/app/routers/internal.py`
- `ai-python/app/schemas/internal.py`
- `ai-python/app/schemas/ws_events.py`
- `ai-python/app/services/java_callback.py`（仅审批注册/状态回调 helper，additive）
- `ai-python/tests/**`（对应测试）

### 前端

- `frontend/src/stores/task.ts`
- `frontend/src/components/ToolPermissionDialog.vue`
- `frontend/src/components/workbench/ConversationPanel.vue`（仅工具卡审批状态徽标）
- `frontend/src/api/task.ts`
- `frontend/src/ws/client.ts`（仅审批事件类型/字段消费，不重写重连；重连恢复属 A3）
- `frontend/tests/**`
- 报告：`doc/电子规划/ag/report/V2-A1-报告.md`

**不改**：`outputs`、`office`、`mandate` 签发、团队计划/执行、Dashboard、Outputs 页面、`contracts/events`。

## 4. 动作

### 4.1 前端：Map + 状态机

- `tool_permissions: Map<string, ToolPermissionRequest>`，key = `${task_id}:${request_id}`；另派生 `pendingPermissions`（按 `expires_at`/到达顺序）。
- `applyToolPermission(data)`：同 key 重复事件只更新不重复插入；不同请求全部保留。
- `respondToolPermission(requestId, decision)`：
  - 该请求进入 `submitting`，禁止重复点击；
  - 2xx 后标记 approved/denied 并移除（或保留短历史）；
  - 网络/4xx/5xx 后进入 `failed`，保留参数与错误信息，允许重试；
  - 404（已超时/已结束）标记 `expired`，不再重试，不静默关闭其它请求。
- `rehydratePendingApprovals(taskId)`：任务详情加载、WS 重连后调用 Java pending API；与本地 Map 按 key 合并，服务端状态优先。
- `ToolPermissionDialog.vue`：显示当前请求 + “还有 N 个待审批”；倒计时按各自 `expires_at` 计算；失败态显示原因和“重试”；不再 `.catch(() => undefined)`。
- `ConversationPanel.vue`：若审批事件带 `step_order`/`tool_call_id`，对应工具卡显示审批状态徽标；映射不到时不影响 dialog 队列。

### 4.2 Java：持久化 + 幂等 + owner-only

- 新增 internal 注册端点（`X-Internal-Key`）：Python 在发出 WS 审批事件**之前**注册；Java 校验 `task_id/approval_task_id/run_id/user/agent` 归属一致，写入 `requested`；重复 `(approval_task_id, request_id)` 返回首次结果（幂等），不覆盖 args_hash/policy_version。
- 新增 owner-only `GET /api/v1/tasks/{task_id}/permissions?status=pending`：只返回该用户该任务的未过期 pending；过期项返回 `expired` 或不返回（前端据此清理）；响应含 dialog 必需字段（request_id/tool/args/workspace_path/risk/reason/expires_at/step_order）。
- 扩展既有 `POST /api/v1/tasks/{task_id}/permission`：
  - 归属校验失败 404，不枚举；
  - 记录不存在/已过期 → 409 或 410（固定一种），不得转发给 Python；
  - 已决定且 decision 相同 → 200 幂等；不同 → 409；
  - `requested/failed` → 置 `submitting`，转发 Python；Python 成功→approved/denied；转发失败→failed，允许同 decision 重试；
  - 转发必须携带 `request_id + args_hash + policy_version + tool`，不能只带 request_id。
- 超时：pending 查询按 `expires_at` 视作 expired；Python 超时后不再可批准。是否补写 Java expired 状态可 best-effort，但不得阻断主流程。

### 4.3 Python：注册、复核、幂等

- `TaskRunContext`/`TaskGraphState` 增加 mandate 的 `policy_version`（从 `payload.mandate` 带入；缺失时审批 fail-closed，不使用伪造版本）。
- `_request_tool_permission`：
  - 计算规范化参数 hash（稳定 JSON：键排序、UTF-8、SHA-256）；
  - 先调 Java internal 注册；注册失败 → 不弹“可批准”面板，按 deny/`approval_unavailable` 处理并审计；
  - WS 事件 additive 携带 `run_id / args_hash / policy_version / step_order? / tool_call_id? / expires_at`；
  - `_pending_permissions` 存对象：`future + tool + args_hash + policy_version + run_id + decision?`。
- `resolve_tool_permission`：
  - 校验 `tool/args_hash/policy_version` 与挂起记录一致；不一致返回 conflict（不执行）；
  - 已解决且 decision 相同 → 幂等成功；不同 → conflict；
  - 找不到/已超时 → 404；不得重新创建 Future。
- 超时语义保持 deny；审计事件 `permission_decided` 的 reason 保持/补齐 `timeout`。

## 5. 验收（V-1 ~ V-6）

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 两个并发审批同时存在、独立响应、互不覆盖；对话框可见队列 | 前端 vitest + store 原始输出 |
| V-2 | 提交中防重复；失败保留可重试；成功仅在 2xx 后移除；超时显示 expired | 前端 vitest（mock 失败/超时） |
| V-3 | 同一 request_id 重复决定只生效一次；不同 decision → 409；过期不转发 | Java 单测 + Python 单测 |
| V-4 | 篡改 tool/args_hash/policy_version/run_id 后 Python 拒绝执行并审计 | Python 单测（gather 并发） |
| V-5 | 浏览器重连/刷新可从 Java 补拉 pending；已结束/过期不复活 | Java 单测 + 前端 vitest + 真 DOM（可得时） |
| V-6 | 现有高风险审批（shell/code/MCP/策略 ask）语义零回归；无新依赖 | 定向回归 + `git diff --stat` |

## 6. 测试与停手

- 定向：Java 审批 service/controller 单测；Python `test_orchestrator` 审批段 + internal router；前端 `task` store/dialog vitest + type-check。
- 真 E2E（主控）：真实任务触发一次高风险审批 → 批准/拒绝；断线/刷新后能补拉；重复提交不二次执行。并发两请求优先用确定性测试驱动（`asyncio.gather`/双请求注入），不依赖 LLM 同时产出。
- 全量由主控串行跑，不在卡内跑。
- 停手：需要 run 自动 resume、改审批三档语义、改 WS 鉴权、移除既有契约字段、新增依赖 → 停并贴证据。
- 报告：表结构/端点/字段冻结、幂等与过期口径、原始测试输出、`git status --short`、未实测项（尤其 Python 重启后的审批行为）。