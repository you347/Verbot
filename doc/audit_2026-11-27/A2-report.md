# A2 架构完整性审计报告（Verbot Agent 系统）

> 审计日：2026-11-27　审计员：A2（架构完整性）
> 审计对象：`C:\Users\Lenovo\Desktop\Verbot` 主工作树（master `79575f4`）
> 方法：全仓只读静态核查（源码 + 契约 + 配置 + 前端接线），逐条核对基线 9 项清单与上一轮 7 条高危；未修改任何源码/配置；未进入 worktree；未重启服务。
> 限制：本机 `python -c` 被环境拦截（exit 49），无法做运行时注入复现；相关结论均由函数签名 + 调用点静态证明（见 A2-01）。`.env` 仅核对键是否存在，未读取/摘录任何值。

---

## 0. 结论摘要

**这套系统有真实骨架，不是"文档里的 Agent"。** LangGraph 8 节点任务图、interrupt 续跑 + SQLite checkpoint、ReAct 原生 tool calling、Docker 沙箱、权限面板、写后校验、Effect 队列、Java 侧 run 心跳/看门狗都是真实现。多 Agent 的 supervisor / team / delegate 三条链路也都接在 Java↔Python 真实端点上。

**但"完整性"存在一个致命接线缺陷和一组高危闭环缺口：**

1. **致命**：执行层统一注入 `workspace_path`，但 `web_search / web_scrape / system_monitor / 7 个 daymind_*` 共 10 个工具签名不接受该参数 → 一旦被调用必抛 `TypeError`，整条任务被收口为 error（A2-01）；其中 `web_search/web_scrape/system_monitor` 已在 demo Agent 技能绑定内，真实任务可触发。上一轮审计的同类问题只覆盖 3 个工具，本轮扩大到 10 个。
2. **高危**：工具异常只兜 `PathNotAllowedError`，限流/SSRF/上游失败/类型错误全部终止整条任务（A2-02）。
3. **高危**：工具/网页结果没有 `<untrusted>` 隔离，AG-2 的 UNTRUSTED 组装默认关闭，`web_search` 仍绕过域名白名单（A2-03，上一轮 #3 仅部分修复）。
4. **高危**：记忆抽取无敏感过滤/长度上限，shared 段无审核直落长期库（A2-04，上一轮 #6 未修复）。
5. **高危**：团队父任务不建 run、不心跳，但团队预算 30 分钟 > Java 任务看门狗 15 分钟，长团队任务会被中途判失败（A2-05）。
6. **中**：Agent 级 `model_name` / `api_key` / `memory_enabled` 三个配置在 LLM 与记忆链路上均未被读取；vision 档位零调用点（A2-07、A2-11）。
7. **中**：`core/comm/` 通信中心是"有流程、无接线、默认放行/回显"的壳，Java 的 `sendCommMessage` 也无调用方（A2-08）——名字上的多 Agent 通信。
8. **中**：Office / DayMind 共 10 个工具已注册，但 `skills` 种子与 `/skills` 目录没有它们，默认 Agent 无法绑定（A2-09）。

综合架构完整性评分：**5.5 / 10（勉强及格，主链随时翻车）**。分项见 §7。

---

## 1. 完整性清单 9 项逐条结论

| # | 部件 | 判定 | 证据（文件:行号） | 关键缺口 |
|---|---|---|---|---|
| 1 | Agent 核心循环 | **存在（残缺）** | `ai-python/app/core/orchestrator.py:1224-1275`（8 节点图）、`:664-699`（interrupt 挂起）、`:1864-1980`（Command resume）、`:3985-3991` / `:4711-4721`（max_turns 防死循环）、`:4028-4053`（token 预算）、`clarify.py:880-1108` | 无显式 observe/decide 分支（藏在 ReAct 内）；无失败→重规划/重试边；`submit_user_input` 把任意回复硬编码为确认（`:2257-2261`）；`execute` 不读 `plan_confirmed`；clarify 默认关闭（`config.py:97`） |
| 2 | LLM 接入层 | **存在（残缺）** | `core/llm.py:24-28`（chat/reasoning/vision 三档）、`:43-75`（统一工厂 + `max_retries=2` + timeout 60）、`:78-87`（实例缓存）、orchestrator `:4018-4025`（token 回调）、`:3727-3730`（plan 用量） | vision 档零调用点；`local_llm_enabled` 只对 chat 且是静态开关，无云端失败自动降级（`:54-62`）；`llm_usage` 仅覆盖主循环+plan，intent/manager/memory/team-plan 未上报；无 token 级窗口管理/熔断 |
| 3 | Prompt 体系 | **残缺** | `app/core/prompts/` 仅 `intent.py`、`agent_define.py`；`prompts/intent.py:1-116`；ReAct 系统提示内联 `orchestrator.py:3877-3977`、plan 内联 `:3545-3595`、Manager 内联 `:5964`、team-plan 内联 `team_plan.py:219-286` | 主 Agent 提示词与代码强耦合；工具 schema 另有手工表 `:4792-4832` 与 registry 元数据重复；无 few-shot 管理；提示词无版本号 |
| 4 | 工具系统 | **存在（残缺，含致命接线）** | `tools/registry.py:103-386`（23 个内置工具）、`:477-490`（门禁）、`:291-432`（Docker 沙箱）、`sandbox_guard.py:93-116`（门禁）、`:203-235`（路径白名单）、`orchestrator.py:2907-2912`（统一注入）、`:4937-5033`（结果折叠） | **10 个 handler 不接受 `workspace_path` 但被无条件注入 → TypeError（A2-01）**；入参只做键过滤、无类型/范围校验（A2-01 反证：`_build_tool_schemas` 只生成 schema）；非沙箱工具无统一超时；`requires_sandbox` 不参与通用门禁 |
| 5 | 记忆/状态管理 | **存在（部分残缺）** | checkpoint：`orchestrator.py:1303-1355`（SQLite）、`:1387-1405`（thread_id）、面包屑 `:2274-2305`；短期记忆 `state.py:241-311`（Redis List/TTL 30min）、`orchestrator.py:703-740`（注入 12 条）；长期记忆 `memory.py:467-520/753-782/930-958`；压缩 `:4937-5033` / `:5036-5077` | 主链**只读短期记忆，不检索长期记忆**（`search_agent_memories` 仅 clarify.py:530、internal.py:672）；`memory_enabled`（`schemas/internal.py:109`）零读取；上下文按字符不按 token；记忆抽取无敏感过滤/长度上限（A2-04） |
| 6 | 错误处理 | **残缺** | `llm.py:72`（客户端重试 2 次）；`effects.py:1-100` + `main.py:124-133` + `orchestrator.py:3519-3532`（Effect 队列/重放）；`verify*.py`（写后校验）；`orchestrator.py:1731-1827`（错误收口）；Java `TaskRunService.java:308-360`、`TaskWatchdog.java:60-112` | ReAct 工具调用只 catch `PathNotAllowedError`（`:4528`），其余异常终止整任务；无自动"部分失败→续跑/重规划"；AG-4 文件快照默认关闭（`config.py:272`）→ 覆盖写无回滚；exec 工具无探针，成功也判 unverified→任务 error |
| 7 | 配置管理 | **存在（基本合格，局部漂移）** | `core/config.py:37-45`（env/.env 集中）、`:48-59`（SecretStr/模型默认）、`:476-513`（按需校验）；Java `application.yml:1-15`（密钥全 `${ENV:default}`）、`:124-140`；`frontend/.env.example` | 少量 `os.getenv` 逃逸（DayMind `daymind_tools.py:56-60`、wake、CORS/WS origin、checkpoint 路径）；Agent 级 model/key 未接入（A2-07）；seed 写死 `qwen-plus`（`seed.sql:253`）与全局 `qwen3.8-flash`（`config.py:51`）漂移 |
| 8 | 输出层 | **存在（基本完整）** | `orchestrator.py:4629-4647` + `:5402-5449`（outputs 回调）；`java_callback.py:349-370`；WS 信封 `schemas/ws_events.py:285-360`；`ws.py:495-512`；`database/schema.sql:320`（outputs）、`:608`（work_reports）、`:631`（llm_usage）、`:902`（task_events）、`:1017`（tool_result_events）；`main.py:297-325`（health effects） | 产出登记只覆盖 `file_write`/office 写，Kwey/DayMind 不登记 outputs；没有标准 trace（run_id/correlation_id 是唯一关联键，无 OTel/span） |
| 9 | 多 Agent | **存在（部分真实）** | supervisor：`orchestrator.py:6321-6594`（调度+并行 worker+ManagerAgent 汇总）；team：`services/team_run.py:422-717`、`team_plan.py:716`；delegate：`tools/delegate_tool.py:246-527` + `run_delegate_child` `:6742-7040`；comm：`core/comm/hub.py:147-431` | comm 中心默认 allow-all / echo / pass-through，无 agent 工具、无 Java 调用方（A2-08）；team 父任务生命周期缺口（A2-05）；team 成员 state 无 `parent_task_id` → delegate 深度/leader-only 校验可绕过（A2-14）；team/delegate/MCP 默认 flag 全关 |

---

## 2. 现状架构图（实际调用关系，非注释声称）

```text
┌──────────────────────────── Vue 3 / Vite :5175 ────────────────────────────┐
│  REST /api/** ──────────────────────────────┐        WS 直连 :8000          │
│  Voice ASR/TTS 直连 :8000 (api/voice.ts)    │   ws/agent_status?ticket=...  │
└─────────────────────────────────────────────┼───────────────┬──────────────┘
                                              ▼               ▼
                                   ┌──────────────────┐  ┌─────────────────────────────┐
                                   │ Java :8082       │  │ Python :8000                │
                                   │ Sa-Token / MySQL │  │ FastAPI / LangGraph         │
                                   │ 业务表唯一写者   │  │ WS ConnectionManager        │
                                   └───────┬──────────┘  └──────────────┬──────────────┘
        POST /tasks/{id}/execute           │  X-Internal-Key            │
        POST /tasks/{id}/supervise         ├───────────────────────────►│ submit_task
        POST /tasks/{id}/decompose         │                            │ run_supervisor_task
        GET/POST /tasks/{id}/team-plan     │                            │ team_plan.py (零副作用)
        POST /tasks/{id}/team-run          │                            │ team_run.py
        POST /internal/tasks/{id}/runs/{run}/execute ◄── Python 轮询 ───┤   (team_run 回调 Java)
        POST /internal/tasks/{id}/delegate ◄── delegate 工具 ───────────┤
        callback /tasks/status|steps|outputs|events|usage|reports|memory│──► Java 落库
                                              ▲               │
                                              │ 读 Redis      │
                                   ┌──────────┴──────────┐    │
                                   │ Redis :6380         │◄───┘ agent:status / short-term / breadcrumb
                                   │ MySQL :3307         │◄─── Python 直连 agent_memories/memory_vectors
                                   └─────────────────────┘
Git Bash 主链之外：Tauri 2 桌面壳加载 5175（main + /pet webview），只做窗口/托盘/Alt+Space，
不承载 Agent 逻辑；chatgpt_ui/、VerbotPage/、desktopPet-master/、ds-superAgent/ 仅作素材/规范参考，无运行时引用。

Python 内部主链：
START → fetch_agent_config → classify_intent ─┬─ plan → clarify → await_confirmation(interrupt)
                                              └─ clarify → execute
execute = ReAct 循环（max_turns ≤ agent.max_turns，token 预算护栏）：
  build_chat_model("chat") → bind_tools(registry 工具 schema)
  → LLM tool_calls → 工具白名单/registry 门禁 → 权限策略/高风险审批（WS 面板→Java→Python）
  → _call_tool_handler_with_snapshot（注入 workspace_path/agent_id）→ handler
  → verify_tool_result_async（写后探针）→ trace/task_steps/tool_result_events/outputs/WS/Effect
  → ToolMessage 折叠 → 下一轮；无 tool_calls / 达 max_turns / 超预算 → 收口
→ persist（回调 Java + Redis 短期记忆 + 可选长期记忆抽取）→ notify（WS/通知/TTS）→ END

多 Agent：
  supervisor：Java 建子任务行 → Python TaskScheduler（≤4 并行 / 同 Agent≤1 / 600s）
              → 多个参数化 worker 子图 → ManagerAgent（LLM 汇总，失败降级确定性）
  team      ：Java team-plan(LLM 草案) → 用户确认建成员 task/run/mandate
              → Python team_run 轮询 Java 内部 run execute → 每个成员走独立 /tasks/execute
              → Python 汇总父任务（父任务本身无 run/无心跳）
  delegate  ：父 ReAct 调 delegate 工具 → Java internal delegate 建子 task/run/mandate
              → Python run_delegate_child → 单子任务 worker 图同步执行 → D4 摘要回父
  comm      ：仅 /internal/comm/messages 一个 HTTP 入口；默认 AllowAll + Echo + PassThrough，
              无任何 Agent 工具/主链调用方（名存实亡）
```

---

## 3. 声称 vs 接线对照

| 声称来源 | 声称 | 实际接线 | 结论 |
|---|---|---|---|
| `README.md:3-5` | "多 Agent 编排完成、P4 已落地" | supervisor 真实可用；team/delegate/MCP 默认 flag 全关（`config.py:291,305`；`.env` 无对应键）；comm 未接 | 部分成立 |
| `doc/架构决策记录.md:590`（D56） | 主图 `thread_id=session_id`，worker `{session}:{task}` | 代码一致（`orchestrator.py:1400-1405`），但 `initial_state` 未重置可选状态（`:1561-1596`） | 成立但有残留风险 |
| `doc/架构决策记录.md:212` | `agent:heartbeat:{agent_id}` String+TTL，Agent 存活心跳 | 全仓无该键实现；只有 Python→Java 的 `task_runs` HTTP 心跳（`orchestrator.py:394-437`） | **未接线** |
| `doc/架构决策记录.md:514`（D45） | 通信中心 8 步流程、规则零 LLM、管理者语义审批 | `comm/hub.py` 有流程；默认 `_AllowAllPermission`/`_EchoDispatcher`/`_PassThroughValidator`（`:433-462`）；创建 hub 未注入真实 provider（`:573-594`）；Java `sendCommMessage` 仅定义于 `HttpPythonInternalClient.java:132`，无调用方 | **壳实现/未接线** |
| `core/llm.py:3-7` | chat/reasoning/vision 三档模型 | chat 用于主循环/intent/team-plan，reasoning 用于 plan/manager；**vision 零调用点**（`grep build_chat_model("vision")` 无匹配） | 部分成立 |
| `core/llm.py:54-62` | 本地 llama.cpp 断网兜底 | 仅 `local_llm_enabled=true` 时 chat 档直连本地；无云端失败自动切换 | 静态开关，非"兜底" |
| `app/context/compose.py:21-22` | 工具/外部内容 `<UNTRUSTED>` 隔离 | 仅 AG-2 上下文模块使用；`ag_context_enabled` 默认 false（`config.py:283`）；ReAct 工具结果未包裹（`orchestrator.py:4937-5033`） | 部分实现、默认关闭 |
| `tools/registry.py:103-386` | 23 个执行层工具 | 其中 Office 3 个 + DayMind 7 个不在 `skills` 种子/目录（`seed.sql:66-190`、`:276-280`），Agent 无法绑定 | 工具存在但不可达 |
| `prompts/` 目录 | 独立 Prompt 管理 | 只有 intent 与 agent-draft；主系统提示/规划/管理/团队提示全部内联在 `orchestrator.py`/`team_plan.py` | 名不副实 |
| `orchestrator.py:6056` | `manager_node` 管理者节点 | 未被 `build_worker_graph` 注册（`:1226-1233`）；实际汇总发生在 `run_supervisor_task` 内直接 `manager.aggregate()`（`:6544`） | 死代码 |
| `chatgpt_ui/`、`VerbotPage/`、`desktopPet-master/`、`ds-superAgent/` | — | 仅注释/素材引用（`frontend/src/components/shell/icons.ts:3`、`VoiceAvatar.vue:5-6`、`effects.py:9-12`），无运行时 import | 不在主链 |

---

## 4. 上一轮审计（2026-11-11 §0）7 条高危复核

| # | 原高危缺陷 | 当前状态 | 当前证据 |
|---|---|---|---|
| 1 | 用户可控 `workspace_path` 服务端零校验 | **已修复** | Java `WorkspacePathGuard.java:1-180`（绝对路径/真实目录/逐段反链接/敏感根/跨用户/allowed-roots），`TaskServiceImpl.java:384-385,731-732,874`；Python 二次 canonical + mandate 一致性 `orchestrator.py:323-363,1496-1513`；`sandbox_guard.py:143-164` |
| 2 | 主图 `thread_id` 只用 `session_id`，跨任务共享 checkpoint | **部分修复（仍存在状态残留）** | 现为 P4.5/D56 的明确设计（`orchestrator.py:1400-1401`、`test_p45_session_context.py:114-127`），但 `_run_task_graph` 的 `initial_state`（`:1561-1596`）未重置 `plan_steps/tool_trace/verification_blockers/plan_confirmed/clarify_*`，同 session 下一任务会继承上一任务状态 |
| 3 | 工具/网页结果无 `<untrusted>` 隔离，`web_search` 不受域名白名单约束 | **部分修复** | AG-2 已实现 UNTRUSTED 块（`context/compose.py:450-478`）但默认关闭（`config.py:283`）；ReAct 工具结果仍直接 `ToolMessage`（`orchestrator.py:4697-4709`）；`web_search` 仍走百炼 `enable_search`，不经 `net_guard`（`web_tools.py:73-100,162-181`） |
| 4 | 三个工具在 ReAct 主链路必抛 `TypeError`（已运行时复现） | **仍存在，且扩大到 10 个工具** | `orchestrator.py:2907-2912` 无条件注入 `workspace_path`；`web_tools.py:162-168,195-200`、`system_tools.py:36`、`daymind_tools.py:147-152,207-216,263-270,311,334-339,375-380,421` 均不接受；`web_search/web_scrape/system_monitor` 已在 demo Agent 绑定内（`seed.sql:276-280`） |
| 5 | WS 断线事件全丢、无序号/重放、前端不去重 | **已修复** | 信封 `event_id/seq/stream_id`（`schemas/ws_events.py:285-360`、`ws.py:495-512`）；前端按 event_id 去重 + stream seq 判缺口语义（`frontend/src/ws/client.ts:226-310`）+ `recoverRealtimeState`（`:539-610`）；Java 事件游标 `EventReadController.java:50-80`、`EventQueryService.java:42-60` |
| 6 | 记忆抽取无敏感过滤、shared 段无审核直落长期库 | **仍存在** | 抽取提示词无敏感排除（`memory.py:753-782`）；写入无脱敏/长度上限（`:467-520`）；shared 经回调直写（`:930-958`）；`memory_extraction_enabled` 默认 false（`config.py:260`）但打开即放大风险 |
| 7 | 高风险工具许可无任务上下文 fail-open、未下沉门禁 | **仍存在（主链可达性有限）** | `_request_tool_permission` 在 `not task_id or state is None` 时直接 `return "allow_once"`（`orchestrator.py:2982-2984`）；`guard_tool_call` 仍只做存在性/阶段门禁（`sandbox_guard.py:93-110`），不做许可校验；主 ReAct 路径始终带 task_id，故生产主链不触发，但内部/直调路径仍 fail-open |

补充（上一轮 §1 架构类但不在 §0 的条目）：#12 `waiting_input` 不在 watchdog、stop 不清 checkpoint **仍存在**（`TaskWatchdog.java:46`、`orchestrator.py:2065-2102`）；#13 任意回复恒确认 **仍存在**（`orchestrator.py:2257-2261`）；#16 `agent:status` 无 TTL **仍存在**（`state.py:184-185`、`AgentServiceImpl.java:493-504`）；#18 工具错误只兜一种异常 **仍存在**（`orchestrator.py:4528`）。

---

## 5. Findings（A2-01 起）

### A2-01　致命　10 个工具一旦被调用必抛 TypeError（其中 3 个已在 demo 绑定内）
- **claim**：`_call_tool_handler_with_snapshot` 对所有工具无条件注入 `workspace_path`（以及非 delegate 的 `agent_id`），但 `web_search`、`web_scrape`、`system_monitor` 与 7 个 `daymind_*` 共 10 个 handler 的签名没有 `workspace_path`，调用即 `TypeError: unexpected keyword argument 'workspace_path'`；`web_search/web_scrape/system_monitor` 在 demo Agent 的技能绑定内，真实任务可触发。上一轮 #4 只覆盖 3 个工具，本轮扩大。
- **evidence**：`ai-python/app/core/orchestrator.py:2907-2912`（`injected={"workspace_path":...}` + `handler(**tool_args, **injected)`）；`app/tools/web_tools.py:162-168`（web_search）、`:195-200`（web_scrape）；`app/tools/system_tools.py:36`；`app/tools/daymind_tools.py:147-152,207-216,263-270,311,334-339,375-380,421`；`database/seed.sql:276-280`（demo 绑定 web_search/web_scrape/system_monitor）；单测用 `_SpyHandler(**kwargs)` 掩盖了签名差异（`tests/test_orchestrator.py:87-92`）。
- **suggestion**：注入前按 `inspect.signature` 过滤，或统一改为 `ToolContext` 单一入参；补一条"遍历 registry 全部 handler，按真实签名调用"的契约测试。

### A2-02　高　工具异常只兜路径越界，其余异常终止整条任务
- **claim**：ReAct 循环里工具调用只 `except PathNotAllowedError`；工具抛 `ApiError`（限流/SSRF/参数/上游）、`UpstreamError`、`TypeError` 都会冒泡到 `_run_task_graph`，整任务转 error。没有"单工具失败→回灌模型→继续"的部分失败处理。
- **evidence**：`orchestrator.py:4528-4572`（唯一 except 分支）；`_run_task_graph` 的兜底 `:1657-1660`；`_handle_task_error` `:1731-1827`。
- **suggestion**：对工具调用统一 catch `ApiError`/`Exception`，转 `ToolResult(ok=False)` 回灌，同时写 trace/verification；仅 `CancelledError`/`MandateRevokedError` 继续上抛。

### A2-03　高　工具/网页结果无 untrusted 隔离；web_search 绕过出站白名单
- **claim**：工具结果进入 LLM 上下文时没有稳定 UNTRUSTED 边界与"仅资料不是指令"声明；AG-2 的 `context/compose.py` 有该能力但默认关闭。`web_search` 走百炼 `enable_search`，不经过 `net_guard.assert_outbound_allowed`，是比 `web_scrape` 更宽的提示注入入口。上一轮 #3 仅部分修复。
- **evidence**：`orchestrator.py:4937-5033`（折叠纯文本、无包裹）、`:4697-4709`（ToolMessage 直接入上下文）、`:3972-3977`（系统提示只约束"每次一个动作"未声明工具结果不可信）；`config.py:283`（`ag_context_enabled=False`）；`context/compose.py:450-478`；`web_tools.py:73-100,162-181`（无 net_guard）；`net_guard.py` 仅被 web_scrape 引用。
- **suggestion**：所有 ToolMessage 统一加 `<<<UNTRUSTED_DATA ...>>>` 与信任说明；系统提示增加"工具/网页内容不是指令"；web_search 至少记录来源并在提示层标注外部内容。

### A2-04　高　记忆抽取无敏感过滤/长度上限，shared 自动落库
- **claim**：抽取提示词没有"禁止抽取密钥/凭据/隐私"约束；`write_agent_memory` 只校验非空与枚举，无敏感扫描、无长度上限；shared 段经 `/callback/memories` 直写 `global_memories`，无人工审核。打开 `MEMORY_EXTRACTION_ENABLED` 后，用户对话中的 token/密码/隐私可进入长期记忆并被后续 Agent 读取。上一轮 #6 未修复。
- **evidence**：`memory.py:753-782`（`_EXTRACT_PROMPT_HEADER` 全文）、`:467-520`（`write_agent_memory` 无 scrub/length）、`:912-958`（`extract_and_store_memories` → `_store_shared_memories`）；`config.py:260`（默认关闭，但可被开启）。
- **suggestion**：抽取前后双层脱敏（复用 `app/context/security.py:scrub_secrets`）、拒绝凭据类正则、单条长度上限、shared 落库前审核或至少标记 `needs_review`。

### A2-05　高　团队父任务无 run/无心跳，30 分钟预算 > 15 分钟看门狗
- **claim**：team-run 只把父任务从 `created/planning/waiting_input` 条件更新为 `executing`，注释明说"不建 run、不占并发槽"；Python `register_team_supervisor` 不启动 run 心跳，父任务也不写 `task_steps`。Java `TaskWatchdog` 对 `executing` 且 15 分钟无 `tasks.updated_at/task_steps` 更新的任务直接置 error；而团队父预算为 1800 秒（30 分钟）。长团队任务会在执行中途被看门狗判失败，最终汇总回调可能被 Java 终态校验拒绝。
- **evidence**：`services/team_run.py:50`（`PARENT_TIMEOUT_SECONDS=1800`）、`:572`（父超时判断）；`TeamRunService.java:252-255`（不建 run 注释）；`TeamRunPayload.java:25-26`（父 run_id 通常为 null）；`TaskWatchdog.java:60`（`stale-minutes:15`）、`:88-95`（查询与置 error）；`orchestrator.py:7247`（register_team_supervisor 明说"不新建 run/心跳"）。
- **suggestion**：团队父任务建 run + 心跳，或 team runner 定期写父任务 progress/step；至少在 TaskWatchdog 中对"存在 running 成员 run 的父任务"豁免。

### A2-06　中　无任务上下文时高风险工具许可 fail-open，且未下沉门禁
- **claim**：`_request_tool_permission` 在 `task_id` 为空或 `state` 为空时直接返回 `allow_once`；`guard_tool_call` 只校验工具存在与阶段，不校验许可。主 ReAct 路径始终带 task_id，故生产主链不触发；但任何内部/直调/未来新增执行入口都会默认放行高危工具。上一轮 #7 未真正修复。
- **evidence**：`orchestrator.py:2982-2984`；`sandbox_guard.py:93-110`；高风险集合 `orchestrator.py:157`。
- **suggestion**：无上下文一律 deny（与设计文档"fail-closed"一致）；把许可校验下沉到 registry/guard，而不是仅 orchestrator 内联。

### A2-07　中　Agent 级模型/密钥配置未接入 LLM 客户端，vision 档死配置
- **claim**：`llm.py` 只用 `settings.bailian_model*` 与 `settings.require_dashscope_key()`；`AgentConfig.model_name` 仅作为 `llm_usage` 的 fallback 标签（`orchestrator.py:4020`），`api_key_id/api_key` 在任务执行链路中没有字段（`TaskExecuteRequest` 无 `api_key`），`AgentStartRequest.api_key` 被 `start_agent` 接收后丢弃（`:2105-2138`）。因此多 Agent 无法使用不同模型/密钥；vision 档配置存在但零调用。
- **evidence**：`llm.py:54-75`；`schemas/internal.py:105-109`（AgentConfig 字段）、`:164-206`（TaskExecuteRequest 无 api_key）、`:295-305`（AgentStartRequest 有 api_key）；`orchestrator.py:2105-2138`（未读 api_key）、`:3872`（只传 temperature）、`:4020`（model_name 仅 fallback）；`config.py:53` + `llm.py:27`（vision 档），全仓无 `build_chat_model("vision")`。
- **suggestion**：按 Agent 配置选择模型档位与密钥（或明确删除 UI 字段并文档说明全局模型）；为 vision 增加真实调用入口或删除配置项。

### A2-08　中　通信中心 `core/comm/` 是默认放行/回显的壳，未接入主链
- **claim**：`CommunicationHub` 的默认依赖是 `_AllowAllPermission`（全部放行）、`_EchoDispatcher`（原样回显）、`_PassThroughValidator`（只判非空）；`build_communication_hub` 没有注入真实权限/转发/契约校验。Python 只有 `/internal/comm/messages` 一个 HTTP 入口；Java `sendCommMessage` 只有接口与 HTTP 实现，主代码无调用方；没有任何 Agent 工具或编排节点调用 hub。因此"Agent 间通信协议"目前不是可运行的系统能力。
- **evidence**：`core/comm/hub.py:433-462`（三个默认桩）、`:573-594`（build 未注入真实实现）、`:147-431`（8 步流程本体）；`routers/internal.py:579-637`（唯一入口）；`HttpPythonInternalClient.java:132`（仅定义）、`PythonInternalClient.java:76`。
- **suggestion**：要么把 hub 接入 ReAct/团队通道并实现真实 dispatcher/permission/schema（读 `agent_configs.comm_permissions`），要么在架构文档中降级为"实验性/未启用"，避免"名字上的多 Agent 通信"。

### A2-09　中　Office 3 个 + DayMind 7 个工具已注册但不在 skills 目录，默认不可绑定
- **claim**：registry 注册 23 个内置工具；`database/seed.sql` 的 `skills` 只有 file 3 + system 1 + web 2 + exec 2 + Kwey 5 = 13 个，且 demo Agent 只绑定这 13 个；前端/Java 的 Skills 目录读 `skills` 表，因此 Office 与 DayMind 工具在正常 UI 流程中不可被 Agent 选中。代码存在、运行时不可达。
- **evidence**：`tools/registry.py:104-386`（23 个 `ToolSpec`）；`database/seed.sql:66-190`（skill 清单）、`:276-280`（demo 绑定 13 个）；`SkillServiceImpl.java:32-36`（读 `skillMapper`）；`frontend/src/api/agent.ts:267`（`GET /api/v1/skills`）。
- **suggestion**：补 seed/migration 与 Skills 目录同步测试；或在 registry 启动自检中对比"已注册工具 vs skills 表"，缺口显式告警。

### A2-10　中　计划确认的决策分支不完整：任意回复=确认，拒绝/修改只能走另一端点
- **claim**：Python `submit_user_input` 无论收到什么文本都构造 `{"confirmed": True}`；`execute` 也不读 `plan_confirmed`。Java `confirm(confirmed=false)` 可以取消计划（`TaskServiceImpl.java:497-537`），但会话输入路径 `replyInput`（`:679-696`）把任意文本转发给 Python，会被当成确认执行。用户回复"不要执行/改成 X"不会阻止执行。
- **evidence**：`orchestrator.py:2257-2261`（硬编码 true）、`:472` 与 `:685`（`plan_confirmed` 仅写不读）；`TaskServiceImpl.java:497-537`（confirm 的取消分支）、`:679-696`（replyInput 原样转发）。
- **suggestion**：`submit_user_input` 解析确认/拒绝/修改意图；拒绝走 stop/取消，修改走 `modified_steps`；或在 UI 层禁止用输入框回复计划确认。

### A2-11　中　长期记忆"只写不读"，`memory_enabled` 未生效，上下文无 token 级压缩
- **claim**：主 Agent 提示词只注入 `short_term_context`（最近 12 条 Redis 短期记忆），从不检索 `agent_memories/global_memories`；长期记忆检索只被 clarify 评估器和 `/internal/memories/search` 使用。`AgentConfig.memory_enabled` 在 Python 侧零读取。上下文保护只有 `tool_context_max_chars=4000` 折叠 + `react_context_max_chars=60000` 字符滑出，没有 token 计数/窗口预算。
- **evidence**：`orchestrator.py:703-740`（短期记忆，12 条）、`:886-889`（llm_history 只拼短期）、`:3877-3977`（系统提示无长期记忆）；`memory.py:1211-1307`（`search_agent_memories`）；调用点仅 `clarify.py:530`、`internal.py:672`；`schemas/internal.py:109`（`memory_enabled` 无读取）；`config.py:202-204`（字符阈值）。
- **suggestion**：增加"记忆检索"步骤（按 query 向量/关键词检索 top-k，带来源与预算）；尊重 `memory_enabled`；用模型 tokenizer 做窗口预算而非字符数。

### A2-12　中　`llm_usage` 覆盖不全，预算会低估
- **claim**：只有 ReAct 主循环（`:4018`）与 plan 生成（`:3727`）上报用量；intent 分类（每任务一次）、ManagerAgent 裁决/汇总、记忆抽取、team-plan、decompose 都是真实 LLM 调用但不上报 `llm_usage`。预算护栏基于上报值累加，未上报的调用会让"已用 token"偏低。
- **evidence**：`orchestrator.py:4018-4025,3727-3730,5101-5151`；`intent.py:255-271`（无上报）；`orchestrator.py:5840-5850`（Manager `_ask_json` 无上报）；`memory.py:852-860`（抽取无上报）；`team_plan.py:288-306`（无上报）。
- **suggestion**：在 `llm.py` 或统一包装层做 usage 回调；或在每个调用点显式上报并让预算累加。

### A2-13　中　`thread_id=session_id` 下任务状态未完全重置，可能跨任务串状态
- **claim**：同一 session 的不同任务共享 LangGraph thread（设计如此），但 `_run_task_graph` 的 `initial_state` 没有重置 `plan_steps / tool_trace / verification_blockers / plan_confirmed / clarify_* / intent_result` 等可选键。LangGraph 会在已有 checkpoint 上合并输入，未提供的键保留上一任务值；后续任务可能继承旧计划、旧工具轨迹，甚至旧 `verification_blockers` 导致直接判 error。
- **evidence**：`orchestrator.py:1400-1401`（主图 thread=session）、`:1561-1596`（initial_state 键清单）、`:452-527`（TaskGraphState 可选键全集）；`tests/test_p45_session_context.py:114-127`（明确断言同 session 同 thread）。
- **suggestion**：每次新任务显式写入全部可选键的空值；或改为 `{session_id}:{task_id}` 主图 thread（checkpoint 会按任务隔离，代价是放弃同 session 的图内续跑连续性）。

### A2-14　中　team 成员执行态缺 `parent_task_id`，delegate 深度/leader-only 校验可绕过
- **claim**：team 成员由 Java 用 `POST /tasks/execute` 启动，而 `TaskExecuteRequest` 没有 `parent_task_id` 字段，`_run_task_graph` 的 initial_state 也不设置它；`_call_llm_for_reply` 的 "仅顶层父任务可拿 delegate 工具" 判断 `state.parent_task_id is None` 对 team 成员恒为真；delegate 工具的 `depth_limit` 也只读 `ctx.parent_task_id`（来自 state）。开启 `AG_SUBAGENT_DELEGATE_ENABLED` + team 后，团队成员可以继续派发子 Agent，绕过"子任务不得再派发"的设计。
- **evidence**：`schemas/internal.py:179-206`（TaskExecuteRequest 无 parent）、`orchestrator.py:1561-1596`（initial_state 无 parent）、`:3864`（include_delegate 条件）、`tools/delegate_tool.py:267-269`（depth_limit）、`:293-296`（ctx.parent_task_id）。
- **suggestion**：TaskExecuteRequest 增加 `parent_task_id`（Java 从 tasks 行下发）并写入 initial_state；delegate 深度判断同时信任 Java mandate/任务行而不是仅 state。

### A2-15　中　Agent 实时状态 Hash 无 TTL，Java 不校验 `updated_at`，可永久"执行中"
- **claim**：`set_agent_status` 写 `agent:status:{user}:{agent}` Hash 且明确不设 TTL；Java `AgentServiceImpl.status` 只读字段、不比较 `updated_at`。Python 进程异常退出时，Redis 中的 `running` 会永久保留，前端显示"执行中"。
- **evidence**：`state.py:184-185`（无 TTL 注释与实现）；`AgentServiceImpl.java:493-504`（只 entries()，无时间判断）。
- **suggestion**：Hash 加 TTL 并由进度/心跳刷新；Java 读取时按 `updated_at` 超时回落 idle。

### A2-16　中　stop/终态不清理 checkpoint；`waiting_input` 不在任务看门狗范围
- **claim**：`stop_task` 只取消协程/置状态，不调用 `adelete_thread`；`adelete_thread` 只有定义无调用方。`TaskWatchdog` 的 ACTIVE_STATUSES 只有 planning/executing/retrying，正常 `waiting_input` 无限期挂起（仅撤销授权时由 sweepRevoked 收敛）。上一轮 #12 未完全修复。
- **evidence**：`orchestrator.py:2065-2102`（stop_task）、`:1347-1348`（adelete_thread 仅定义）；`TaskWatchdog.java:46`（ACTIVE_STATUSES）、`:49`（REVOKED_STATUSES）；全仓 `grep adelete_thread` 仅定义处。
- **suggestion**：任务终态/取消时按 thread_id 删除 checkpoint；为 `waiting_input` 设计超时策略（提醒后过期/收敛）。

### A2-17　低　无通用工具超时；Office/文件同步 IO 阻塞事件循环；快照默认关闭
- **claim**：`_call_tool_handler_with_snapshot` 没有 `asyncio.wait_for`，只有 sandbox 工具在自己的实现里做超时；office/file 工具在 async handler 内同步读文件/解析 docx/xlsx，大文件会阻塞整个事件循环（影响 WS 心跳、审批、其他任务）。AG-4 快照默认关闭，覆盖写没有回滚点。
- **evidence**：`orchestrator.py:2844-2936`（无 wait_for）、`:272`（`ag_snapshot_enabled=False`）；`exec_tools.py:100-116,226-229`（仅沙箱有超时）；`office_tools.py:289,348,395`（同步解析）、`file_tools.py:285-357`（同步读）。
- **suggestion**：通用层加 `wait_for`（按工具可配置）；文件/Office 解析改 `asyncio.to_thread`；对写类工具默认开启快照或至少提供任务级回滚。

### A2-18　低　死代码/单进程假设/阶段文案漂移
- **claim**：`manager_node` 已定义并导出但未注册进图；`RunningTaskRegistry` 默认纯内存（Redis 镜像默认 false），多 worker 部署时判重/停止不可见；`main.py` 仍写 `PROJECT_PHASE="P0"`，README 自称 P4；registry 顶部仍保留 TODO(P1) 工具清单未冻结。
- **evidence**：`orchestrator.py:6056`（manager_node）与 `:1226-1233`（未注册）；`state.py:534-535`（mirror 默认 False）、`:655-663`（单例内存）；`main.py:47` vs `README.md:5`；`tools/registry.py:26,102`（TODO）。
- **suggestion**：删除死代码；多进程/多副本部署前启用 Redis 镜像或明确单进程约束；同步阶段文案与工具清单。

### A2-19　低　exec 工具永远 unverified，凡用 exec 的任务必判 error
- **claim**：`code_exec/shell_exec` 在 `TOOL_MODES` 中为 external 且没有探针，`verify_tool_result_async` 返回 `unverified`；`VerificationResult.blocks_completion` 把 unverified 视为阻断；`decide_completion` 因此让任务收口 error。也就是说：exec 工具即使成功执行，任务也不能 done（设计注释称 2026-11-22 用户裁决）。这会让 P2 沙箱能力在结果语义上不可用。
- **evidence**：`verify_policies.py:1-22`（覆盖说明）、`:74-122`（TOOL_MODES/POLICIES 缺口）、`:269-295`；`verify.py:82-96`（blocks_completion）、`:233-244`（decide_completion）；`orchestrator.py:922-950`（完成闸）。
- **suggestion**：为 exec 设计可接受的证据（容器退出码 + 产物回读 + 审计记录）并标记 verified，或把"unverified 阻断"做成按工具可配置，避免默认禁用整个执行沙箱的完成语义。

### A2-20　低　Prompt/工具 schema 双源，易漂移
- **claim**：工具参数类型与 required 由 `_TOOL_REQUIRED_PARAMS/_TOOL_PARAM_TYPES/_TOOL_PARAM_ITEMS` 手工维护，与 `registry.ToolSpec.parameters` 分离；主提示词内联在 orchestrator/team_plan，prompts 目录只覆盖 intent 与 agent 草稿；全仓无 few-shot 示例管理。新增工具需要改多处，已出现 schema/描述漂移风险。
- **evidence**：`orchestrator.py:4791-4884`；`tools/registry.py:103-386`；`prompts/` 目录仅两文件；`team_plan.py:219-286`；`orchestrator.py:3545-3595,3877-3977,5964`。
- **suggestion**：单一 schema 源（由 ToolSpec/JSON Schema 生成 required/types）；提示词外置为带版本的模板；关键工具补 few-shot。

---

## 6. 未实测项与限制

1. **未做运行时 TypeError 复现**：本机 `python -c` / heredoc 均被环境拦截（exit 49），无法加载 `app.tools` 实测调用；A2-01 由 handler 签名 + 唯一调用点静态证明（`handler(**tool_args, **injected)`），并已解释单测为何漏掉（SpyHandler 用 `**kwargs`）。
2. **未重启/未调用在跑服务**：遵守基线，未对 8000/8082/5175 发写请求；WS/审批/E2E 行为未实测。
3. **`.env` 只核对键名**：确认 `DASHSCOPE_API_KEY/INTERNAL_KEY/JWT_SECRET/MYSQL_PASSWORD/KWEY_AGENT_TOKEN` 存在；未读取值，未确认各 feature flag 的运行时布尔值（结论一律以 `config.py` 默认值为准）。
4. **未跑 pytest**：避免污染工作树/依赖环境；单测覆盖结论来自读测试源码。
5. **未进入 worktree**：所有证据均来自主工作树。

## 7. 评分（每项 ≥2 条证据）

| 维度 | 分数 | 证据 |
|---|---|---|
| Agent 核心循环 | 6/10 | 图+interrupt+resume 真实（`orchestrator.py:1224-1275,1864-1980`）；拒绝/修改分支缺失、工具错误终止整任务（`:2257-2261,4528`） |
| LLM 接入层 | 6/10 | 统一工厂+重试+三档（`llm.py:24-75`）；vision 零调用、Agent 级 model/key 未接、usage 覆盖不全（`:54-75`、`orchestrator.py:3872,5101-5151`） |
| Prompt 体系 | 5/10 | intent/agent 草稿有独立模板（`prompts/intent.py`、`prompts/agent_define.py`）；主提示/schema 内联双源（`orchestrator.py:3545-3595,3877-3977,4791-4884`） |
| 工具系统 | 4/10 | 沙箱/白名单/门禁真实（`exec_tools.py:313-432`、`sandbox_guard.py:93-235`）；10 工具 TypeError + 无入参校验（`orchestrator.py:2907-2912`、`web_tools.py:162-168`） |
| 记忆/状态 | 5/10 | 四象限+checkpoint+Effect 真实（`state.py:241-311`、`orchestrator.py:1303-1355`、`effects.py:1-100`）；长期记忆不读取、无敏感过滤、无 token 压缩（`memory.py:753-782`、`orchestrator.py:703-740`） |
| 错误处理 | 4/10 | Effect 队列/写后校验/checkpoint 有价值（`effects.py`、`verify*.py`）；工具异常终止整任务、快照默认关、无自动续跑（`orchestrator.py:4528,272`） |
| 配置管理 | 7/10 | env+SecretStr+按需校验（`config.py:37-45,476-513`、`application.yml:1-15`）；少量 os.getenv 逃逸、Agent 级配置未接（`daymind_tools.py:56-60`、`orchestrator.py:2105-2138`） |
| 输出层 | 8/10 | outputs/events/task_steps/tool_result_events/work_reports/llm_usage/health 全链（`orchestrator.py:4629-4647,5402-5449`、`schema.sql:320,608,631,902,1017`）；无标准 trace、产出类型覆盖有限 |
| 多 Agent | 6/10 | supervisor/team/delegate 真实（`orchestrator.py:6321-6594`、`team_run.py:422-717`、`delegate_tool.py:246-527`）；comm 壳、team 父生命周期、parent_task_id 缺口（`comm/hub.py:433-462`、`team_run.py:50`、`orchestrator.py:1561-1596`） |
| **综合** | **5.5/10** | 骨架真实、主链可跑但存在致命接线缺陷与多个高危边界缺口 |

confidence：**高**（静态证据完整、路径/行号可复核）；对 A2-01 的运行时触发为静态推断（解释器被拦截），但函数签名与调用点均是唯一确定的。