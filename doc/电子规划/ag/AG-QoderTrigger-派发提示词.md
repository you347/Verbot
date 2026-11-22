# AG Qoder 式触发 · 派发提示词（Stage A）

> 先读 `AG-QoderTrigger-派发说明.md`。Stage A 只做“自动拆解 + 用户确认”，不做主 Agent 自动 delegate。
> 派发前必须确认 Q-D1（新增一次 decompose LLM 调用）已被用户批准。

---

## §0 通用纪律（WB-7A）

- 只改本卡白名单；不 commit/push/stash/checkout/reset/clean。
- 不重启/kill 服务、不起真壳、不读/回显 `.env`/密钥/token。
- 不新增依赖/模型路由；不新增 DB/WS/事件字段。
- 位置按符号名，不按行号；不重造 supervise/调度器/ManagerAgent。
- 交付：代码 + `doc/电子规划/ag/report/WB-7A-报告.md`（原始测试/type-check、DB 前后计数、文件清单、git status、白名单 diff、未实测项）。不 commit。

---

## WB-7A · 自动拆解（Leader LLM → 用户确认 → supervise）

```
你是 Verbot Qoder 式触发 Stage A 的 WB-7A 执行者。仓库：<WORKTREE>；分支：feat/wb7a-auto-decompose；基线：94c4155。
只在自己的 worktree 工作，不要改主检出。

先读：
- doc/电子规划/ag/cards/WB-7A-AUTO-DECOMPOSE.md（任务书，逐条遵守）
- doc/电子规划/ag/AG-QoderTrigger-派发说明.md §2/§5（Q-D1/Q-D2）
- 现有 TaskDrawer.vue 的 can_supervise/supervise_rows/handle_supervise
- TaskController/TaskServiceImpl.supervise、PythonInternalClient.runSupervisor
- ai-python/app/routers/internal.py、app/schemas/internal.py、app/core/llm.py
- contracts/openapi/java-api.yaml（仅 additive）

Q-D1 已批准：新增一次 decompose LLM 调用；一次点击一次调用，不新增模型路由/密钥。
Q-D2：decompose 本身零副作用；只有用户确认后才调现有 POST /tasks/{id}/supervise。

任务：
1) Python 新 app/services/decompose.py：根据父任务 input + 当前用户 Agent 目录 + max_subtasks/instruction，
   用现有模型工厂生成严格 JSON（2..max 个子任务：agent_id/description/depends_on/reason）；
   校验 agent 归属/数量/描述/依赖无环；失败/超时/非法 JSON 明确报错，不伪造。
2) Python 内部端点 POST /internal/tasks/decompose（internal key；不直连 DB、不传密钥/文件正文）。
3) Java 新增 POST /api/v1/tasks/{task_id}/decompose（owner-only、仅顶层），组装 Agent 目录并调 Python；
   decompose 不写 tasks/task_runs/mandates/conversation_logs；OpenAPI additive。
4) 前端 TaskDrawer：「自动拆解」按钮（仅 can_supervise）→ decompose → 复用现有拆解弹窗预填方案/理由，
   用户可编辑；只有「开始并行执行」才调 supervise；失败回退手工。api/task.ts 增加类型/调用。
5) 测试：Python fake LLM（合法/非法 agent/环/超限/坏 JSON/超时/零副作用）；Java owner/顶层/转发/错误；
   前端 decompose prefill/失败回退/确认走 supervise；type-check/source gate。

白名单：ai-python/app/services/decompose.py（新）、app/routers/internal.py、app/schemas/internal.py、
backend-java task/** 与 agent/client/** 及测试、contracts/openapi/java-api.yaml（仅 additive）、
frontend/src/api/task.ts、frontend/src/components/workbench/TaskDrawer.vue、frontend/tests/wb7a-*.spec.ts、
WB-7A 报告。
禁止改 database/WS/事件日志/权限/快照/调度器/ManagerAgent/PET/SE/依赖。

停手：Q-D1 未批、需要新模型/密钥/依赖、需要 DB/WS/自动执行、需要改 supervise/ManagerAgent 语义、
与 WB-5/G-B2 的 TaskDrawer/api/task/Java task 文件冲突 → 停并贴证据。
真实 LLM E2E/真任务由主控执行；你不能重启服务/读 .env；用 fake LLM 单测，不要把 fixture 当真实证据。
交付：代码+测试+WB-7A-报告；完成后最终回复总结改动、测试、阻塞。不 commit。
```

---

## Stage B / C（暂不可派发）

- **Stage B（delegate/AgentRun/worktree/权限/控制面）**：必须等 `WB-6` D1-D8/D10 签字 + G-B2（WB-3c/3d 合并、worker run_id 修复）后，按 WB-6 §4 拆 WB-7..WB-13；本文件暂不提供实现 prompt。
- **Stage C（Teams/TL）**：在 B 稳定后独立设计。
- 不要在 WB-7A 中偷跑 delegate/AgentRun/权限交集/worktree。