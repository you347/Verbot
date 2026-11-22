# AG Wave B2 派发提示词（逐 Lane）

> 上一批（WB-1..4）见 `AG-WaveB-派发提示词.md`；本批**不要在主工作区并行跑共享文件 Lane**，全部用 worktree。

> 使用方式：主控先读 `AG-WaveB2-派发说明.md` §3/§4/§5，按阶段把对应段落**整段**投给一个智能体。
> 未裁决的 W-D7/W-D8/W-D9 不得开跑。所有 Lane 共用 §0 纪律。
> 本批修改共享文件（orchestrator/前端），**全部使用独立 worktree**；不要在主工作区直接跑多个 Lane。

---

## §0 通用纪律（每个 Lane 逐字遵守）

- 你在 Verbot 仓库工作；基线见各 Lane；**只改本 Lane 白名单内文件**。
- 禁止 `git commit / push / stash / checkout / reset / clean`；提交由主控统一做。
- 禁止重启/kill 8000/8082/5175/3307/6380、起真壳、`npm run tauri dev`、Docker build/run。
- 禁止读取/回显 `.env`、API key、JWT、任何 token；报告/日志不写密钥。
- 不新增第三方依赖；不新增 LLM 调用；不改 `contracts/**`/`database/**`（除本卡明确 additive 批准）。
- 定位代码按符号名，不按行号；不重写既有模块，不造第二真源。
- 交付：代码/文档 + `doc/电子规划/ag/report/<卡号>-报告.md`（原始输出、文件清单、`git status --short`、白名单 diff、未实测项）。**不 commit**。
- 遇停手条件 → 停并贴证据，不自行绕过。

---

## WB-3c · 事件投影与只读查询

```
你是 Verbot Wave B2 的 WB-3c 执行者。仓库：<WORKTREE>；分支：feat/wb3c-events-read；基线：94c4155（代码等同 043d1ef）。
先读：
- doc/电子规划/ag/cards/WB-3c-EVENT-PROJECTION.md
- doc/电子规划/ag/AG-WaveB2-派发说明.md §3/§5（W-D8）
- database/schema.sql 的 task_events/task_event_streams
- backend-java 的 EventStore / EventRegistry / EventExportService / 现有 Controller 鉴权
- contracts/openapi/java-api.yaml

任务：
1) 新增 GET /api/v1/tasks/{task_id}/events 与 GET /api/v1/sessions/{session_id}/events；
   after 游标 + limit(1..500) + types；canonical only（schema_version>=1 AND stream_seq IS NOT NULL）；
   task 端点按 task_id 过滤（有 session 时正常落 session:{id} 流，legacy 落 task:{id} 流），
   session 端点按 session_id 过滤；cursor 含 (stream_id, seq)；无跨 stream 全序承诺。
2) 归属校验：当前用户只能读自己的 task/session；不存在/越权 404；非法 cursor/limit/types 400。
3) 响应 events[] + next_cursor；字段与 EventExportService JSONL 对拍。
4) 保留 JSONL 导出；不新增 Python 直读 MySQL；不改 schema/索引。
5) 测试：legacy 排除、分页无重复/漏页、同 cursor 稳定、鉴权、边界、导出对拍。

白名单：backend-java event 包 + 测试、contracts/openapi/java-api.yaml（仅 additive 两个 GET）、WB-3c 报告。
禁止改 database/**、contracts/events/**、contracts/ws/**、Python、前端。
停手：需要加索引/改 schema、需要跨 stream 全序、需要 WS、需要写回业务表、鉴权无法在现有 Controller 落地。
报告：doc/电子规划/ag/report/WB-3c-报告.md。
```

---

## WB-3d · Python 语义事件

```
你是 Verbot Wave B2 的 WB-3d 执行者。仓库：<WORKTREE>；分支：feat/wb3d-semantic-events；基线：94c4155（代码等同 043d1ef）。
前置：WB-3b callback/events 已验收；W-D7 已裁决。你本批是 ai-python/app/core/orchestrator.py 的唯一写者；WB-2b 不得并行。
先读：
- doc/电子规划/ag/cards/WB-3d-PY-SEMANTIC-EVENTS.md
- contracts/events/canonical-events.yaml（Python planned 事件与 semantic_key）
- ai-python/app/services/java_callback.py
- orchestrator.py 的 _evaluate_permission_policy / _request_tool_permission /
  _call_tool_handler_with_snapshot / verification / completion 收口 / interrupt-resume
- clarify.py / steer.py 的既有事件点

任务：
1) 新增 app/services/semantic_events.py：稳定 event_id（evt-<sha256(producer|type|semantic_key)[:32]>）、
   payload 只放引用/长度/hash/枚举、≤16KB、复用 java_callback 批量端点。
2) 只在既有执行点加 emit（不改顺序/判定）：
   tool_call_started/blocked、permission_requested/decided、verification_result、
   completion_decided、checkpoint_saved/resumed、clarify_*、steer_*、error_raised（建议）。
   工具结果不另发 finished（Java tool_result_recorded 已是权威）。
3) 幂等/顺序：started 在 handler 前；blocked 替代 started；同 semantic_key 重试只产生一个 event_id；
   emit 失败不得掩盖原工具/任务错误。
4) 失败策略按 W-D7；本批不新增 config flag（除非主控批准）。
5) 测试：fake callback 捕获、allow/deny/verify/checkpoint、16KB、event_id 稳定、失败注入、无 WS/DB。

白名单：app/services/java_callback.py、semantic_events.py（新）、orchestrator.py（仅 emit）、
clarify.py/steer.py（仅 emit）、tests/test_wb3d_semantic_events.py、WB-3d 报告。
停手：需要新事件类型/contracts/DB/WS、需要存正文/命令原文、与 WB-2b 冲突、关键事件 fail-closed 会让现有任务不可完成。
报告：doc/电子规划/ag/report/WB-3d-报告.md。
```

---

## WB-5 · Trace UI v1

```
你是 Verbot Wave B2 的 WB-5 执行者。仓库：<WORKTREE>；分支：feat/wb5-trace-ui；基线：94c4155（代码等同 043d1ef）。
前置：WB-3c 只读端点就绪；W-D9 已裁决；用 WB-3d 的真实事件样本验收。
先读：
- doc/电子规划/ag/cards/WB-5-TRACE-UI.md
- frontend/src/components/workbench/{ThinkingChain,ThinkingStepItem,ToolCallCard,TaskCard,TaskDrawer,TaskTrackerPanel}.vue
- frontend/src/components/MultiAgentPanel.vue、views/Dashboard.vue
- frontend/src/stores/task.ts、agent.ts、api/task.ts、ws/client.ts（只读，不改）
- WB-3c 报告（端点/游标/响应）

任务：
1) 新增 api/events.ts + stores/eventTrace.ts（或 composable）：cursor 加载、event_id 去重、错误/空态。
2) 时间线：事件映射为步骤/工具/权限/校验/checkpoint/错误卡；工具参数/结果按引用渲染，
   缺失只骨架；完成折叠、失败展开、真实 duration；未知类型进通用卡。
3) 子 Agent 面板：保留 MultiAgentPanel 分组/状态；选中 worker 加载其 task 事件并下钻工具 trace；
   不做发消息/停止/Worktree；父结构优先用 parent_task_id。
4) 刷新/重连：按 cursor 续拉、去重、保留滚动；事件 API 不可用时回退 WS/TaskStep 并显示降级提示。
5) 测试：纯 reducer/API adapter vitest；源码门禁；真实后端 task_id + 截图/DOM；零后端/契约/WS diff。

白名单：frontend/src/api/events.ts、stores/eventTrace.ts（新）、workbench 下 ThinkingChain/ThinkingStepItem/
ToolCallCard/TaskCard/TaskDrawer/TaskTrackerPanel、MultiAgentPanel.vue、Dashboard.vue（仅接线）、
frontend/tests/wb5-*.spec.ts、WB-5 报告。
禁止改 contracts/backend/Python/DB/ws/client.ts/ComposerBar/ConversationPanel/session.ts/Agents.vue。
停手：WB-3c 未就绪/字段不足、需要新 WS/契约、需要后端新接口、需要重构会话/Composer、只能 mock 验收。
报告：doc/电子规划/ag/report/WB-5-报告.md。
```

---

## WB-6 · AgentRun 与子智能体决策包（纯设计）

```
你是 Verbot Wave B2 的 WB-6 执行者。仓库：<WORKTREE>；分支：feat/wb6-agentrun-design；基线：94c4155（代码等同 043d1ef）。
先读：
- doc/电子规划/ag/cards/WB-6-AGENT-RUN-DESIGN.md
- doc/电子规划/ag/design/AG-6-事件日志与投影.md
- 现有 TaskScheduler/ManagerAgent、tasks.parent_task_id、task_runs、MultiAgentPanel、
  contracts/events/canonical-events.yaml

任务：只产设计文档与决策包，零代码/CSS/契约/DB：
1) 现状/问题：worker 子任务、复用父 session、事件无 parent、轮询 UI、无 worktree；
2) AgentRun 身份模型：读模型 vs 新表；agent_run_id 与 tasks/task_runs/sessions 映射；
3) 编排：manager-as-tools 优先；spawn/delegate 输入输出；handoff 备选；
4) 上下文：只传 prompt+引用、不传全历史、默认只回摘要、按需读 transcript；
5) 控制面：list/read/wait/send/stop、状态机、心跳/租约、取消级联、并发/嵌套/超时；
6) 事件归属：agent_id/parent_agent_id/agent_run_id；stream 分工；不做跨 stream 全序；
7) 隔离：worktree、unique-writer、只读共享、合并/评审/清理；
8) 权限：只收紧、集中审批、headless ask→deny、工具白名单、审计；
9) 结果协议 + UI 投影 + 迁移/回滚；
10) D1-D10 每项给推荐/备选/影响/回滚/签字人/是否阻塞；列 WB-7+ 实现卡清单。

白名单：doc/电子规划/ag/design/AgentRun-与子智能体.md、report/WB-6-决策包.md。
停手：需要改代码/DB/契约才能说清、需要起子 agent/Worktree/真实服务、发现与 SE/PET 语义冲突。
报告：doc/电子规划/ag/report/WB-6-决策包.md。
```

---

## 主控准备清单（派发前）

1. 工作树干净：HEAD = `94c4155`；当前 orchestration/conftest 残留改动先提交或隔离。
2. 登记 W-D7（事件失败策略）、W-D8（查询鉴权/游标）、W-D9（UI 范围）；W-D10 不阻塞。
3. 建 worktree：`wb3c` / `wb3d` / `wb5` / `wb6`，各自分支，基线 `94c4155`。
4. Phase 1 并行派发 WB-3c + WB-3d + WB-6；WB-3c 端点就绪后再派 WB-5。
5. WB-2b 必须等 WB-3d 释放 orchestrator；WB-4 等 WB-3c 完成后再排。
6. 收报告 → 主控逐 Lane verify → G-B2 → 用户授权后统一 commit；WB-6 签字后才拆 WB-7+。