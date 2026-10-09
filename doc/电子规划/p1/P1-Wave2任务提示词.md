# P1 Wave 2 · 四份可直接投喂的任务提示词

| 项目 | 内容 |
|---|---|
| 版本 | v1.0 |
| 制定日期 | 2026-10-06 |
| 最近更新 | 2026-10-06（首版；**逐文件核对 Wave 1 真实产物后编写**，不照抄 `多Agent执行计划.md` §3.2 的旧行数与旧现状描述——见「使用说明」的偏差清单） |
| 效力等级 | **L2**（P1 阶段派工附件） |
| 覆盖范围 | **Wave 2 的 T6-T9**，共 4 张任务卡（T10/T11 归 Wave 3，只在附录 C 提及） |
| 上游依据 | `架构决策记录.md` **v1.7**（D1-D40）、`P1落地设计.md` v1.1、`安全沙箱设计.md` v2.0、`多Agent执行计划.md` v2.1、`contracts/**` |
| 前置条件 | **Wave 1 出口门禁 26 项全绿（已达成，见 `doc/电子规划/p1/wave1-报告/`）**；Gate 0 全部完成（含 G0-3 契约补齐、G0-5 云端语音实测、G0-7 本地语音通道部署） |

---

## 使用说明

### 为什么是四张卡（而不是照抄计划）

《多 Agent 执行计划》§3.2 把 Wave 2 定义为 **T6-T9 四张卡**，本文件与之一致，不增不减。
但本文件在动笔前**逐文件核对了 Wave 1 的真实产物**，发现 §3.2 的「现状」栏多数已过期：
它写的是 Wave 1 开工前的**空壳状态**，而 Wave 1 完成后多个文件已被大量填充。
若照抄，会让执行智能体重复造轮子、甚至重写既有正确实现，因此本文件以**真实代码为准**。

### 与 §3.2「现状」栏的偏差清单（本文件据此编写，务必先读）

| # | §3.2 的旧描述 | 真实代码现状（已核实） | 对本卡的影响 |
|---|---|---|---|
| 1 | `orchestrator.py`(124 行) 五个方法全抛 `NotImplementedYetError` | **891 行**，LangGraph 图骨架、6 节点、条件边、事件函数、`build_task_graph()` 均已就位；**唯一缺口**是 `execute` 节点（及 `_call_llm_for_reply`）没有接工具循环 | T6 = **补 ReAct 工具循环**，不是重写整个 `orchestrator.py` |
| 2 | `ws.py`(428 行) 第 31 行「只验三段结构与 `exp`、未验签名」 | **513 行**，`_verify_signature` 已用 `hmac.compare_digest` 校验 HS256/384/512；**但 `jwt_secret` 为空时会降级放行** | T7 = 把 `ws.py` 改为 **fail-closed**（对齐 `voice.py` 的 `require_jwt_user`），不是从零写签名 |
| 3 | `state.py` 第 110 行 `TODO(P1)`「与 Java 核对 Redis 值结构」 | `set_agent_status` 现写 **JSON 字符串 + 30s TTL**；而 §6.2 定案为 **Hash**、TTL「无」，且 Java `AgentServiceImpl.status()` 用 `opsForHash().entries()` 读 —— **Python 写 String、Java 读 Hash，读不到** | T7 负责改 `state.py`（见附录 B 交叉点 #1） |
| 4 | `Voice.vue` 是壳 | **670 行**，push-to-talk、波形、ASR/TTS 调用、播报开关均已实现 | T8 = **接真实链路 + 修契约偏差**，不是从零写页面 |
| 5 | `java_callback.py` 主体可用但缺重试 | 213 行，六方法已在；**缺重试/退避/可观测性**（第 28 行 TODO）；两个回调入参仍是 `dict` | T7 补可靠性 + 强类型化 |
| 6 | `callback` 落库未提 | Java 侧只有 **4 个 DTO**（conversation/output/notification/memory）；`tasks/status`、`tasks/steps` 仍用 `Map`；`CallbackServiceImpl` 六方法**全抛 TODO** | T9 补 2 个 DTO + 六处落库 |
| 7 | `callback.py` 第 93 行「两个回调请求体契约未定义」 | **契约已不再未定义**：G0-3 已在 `java-api.yaml` 补齐 `CallbackTaskStatusRequest`/`CallbackTaskStepRequest` | T7 据此把两个回调改强类型、删除该 TODO |

> 凡本文件「已核实的事实」均来自实际读取的源文件；凡依赖 Gate 0 / 契约结论而尚未二次核对的，均在卡内标注为「**待核对**」，不得臆造。

### 派发规则

1. **T6-T9 四张卡可并行派发**——四张卡的【可写路径】互不重叠（见附录 B）。
2. 每段提示词自包含，可整段复制投喂。
3. **【上报条件】是硬约束**：命中任一条必须停下，不得自行决定。
4. 每张卡完成后产出执行报告到 `doc/电子规划/p1/wave2-报告/`（该目录由各卡自行创建）。
5. Wave 2 出口门禁见附录 A；**全绿后才派发 Wave 3（T10/T11）**。

### 四张卡的共同上下文（每张卡里都已重复，无需额外补充）

- 统一响应体 `{code, message, data}`；分页 `{records, total, page, size}`
- 错误码**已冻结且跨语言共用**（13 个），**不得新增码值**，新场景复用现有码 + 靠
  `http_status` 与 `message` 区分（完整映射见 `P1落地设计.md` §9.1-§9.2）
- 命名一律 snake_case（JSON 字段 / Redis 键 / 表列 / 路径单词段）；多词路径段用 kebab-case（D39）
- **不留假实现**：未实现的能力抛 `NotYetImplementedError` 或返回 501，
  禁止用静音音频、空列表、伪造成功冒充结果
- 三条边界铁律（ADR §5）：业务表只有 Java 能写；Python 仅对 `agent_memories`、
  `memory_vectors` 直连；实时链路不绕 Java；Java 不做 AI 判断，Python 不做身份认证
- WS 事件字段以 `contracts/ws/events.md` 为准，**已冻结，不得改字段**

---

## T6 · LangGraph 单 Agent 编排 + ReAct 工具循环

````markdown
【任务编号】T6
【智能体角色】AG-PY-CORE（Python 核心）
【驱动者】成员 A
【前置依赖】T1 已合并（6 工具可执行 + L1 沙箱门禁）；T2 已合并（ASR/TTS 可用）；
            T3 已合并（intent.classify 可用）；T4 已合并（Java agent/task 接口可调）；
            G0-2 已完成（Redis 值类型已定，见 P1落地设计 §6.2）；
            **Wave 1 出口门禁 26 项全绿（已达成）**

【任务目标】
把 orchestrator.py 里「图骨架已搭好、但执行节点仍是占位」的部分补成真正的
ReAct 工具循环，让 P1 的第二个验收标准「本地文件读写」成立：
文本 → 意图识别 → （goal 模式）工具循环执行 → 汇总回复 → 回调落库 → 播报。
图骨架、六个节点、条件边、事件推送函数、post-confirmation 子链【均已存在】，
本卡**只补缺口，不得整体重写**。

【权威依据】
1. doc/电子规划/p1/P1落地设计.md —— §5.1（AgentRunState）、§5.2（图结构与实现要点）、
   §5.3（LLM 调用约定：复杂节点用 reasoning 档、Tool Calls 二选一但须注释写明）、
   §4（六工具规格）、§6.1（五态状态机）、§6.2（Redis 键：agent:status 为 Hash）、
   §6.3（WS 事件）、§7.2（AgentConfig 增 api_key、TaskExecuteRequest 增 user_id）
2. doc/架构决策记录.md v1.7 —— D2/R3（Java 直连 Redis 读状态）、D10（默认模型）、
   D32/D36/D37（工具与沙箱）、§5 三条边界铁律、§6 Redis 键规范
3. doc/多Agent执行计划.md —— §1.2（所有权：app/core/** 归 AG-PY-CORE；
   **state.py 归 AG-PY-STATE**）、§3.2 T6
4. contracts/ws/events.md §5.1/§5.2（agent_status / task_progress 字段）
5. contracts/openapi/python-internal.yaml（TaskExecuteRequest / AgentConfig / TaskInputRequest）
6. ai-python/app/core/orchestrator.py 现有 **891 行**（【先完整读一遍再动手】）
7. ai-python/app/core/state.py 现有 169 行（**【只读】**，属 AG-PY-STATE）
8. ai-python/app/tools/registry.py（T1 产出，只调用）：get_tool_registry / list_enabled /
   assert_invokable / ToolSpec.handler
9. ai-python/app/core/llm.py（受保护，**只读**）：build_chat_model(role=...)

【已核实的现有接口与事实，必须复用，不要另写一套】
orchestrator.py（891 行）现状【与《多Agent执行计划》§3.2 写的"124 行、五个方法全抛
NotImplementedYetError"不符，以本节为准】：
- 已有 dataclass `TaskRunContext`（第 68 行）；`_running_tasks` 进程内字典（第 90 行，
  TODO(P2) 迁 Redis）；`list_running_tasks` / `get_run_context`（第 94/99 行）
- 已有 TypedDict `TaskGraphState`（第 109 行）
- 六个节点函数已全部存在：
  · `fetch_agent_config_node`（第 134 行，含 TODO(P1 联调)）
  · `classify_intent_node`（第 163 行，已调 intent.classify）
  · `plan_node`（第 207 行，TODO(P1 后期)：reasoning 档 + Tool Catalog 真实规划）
  · `execute_node`（第 252 行）——【本卡主战场】
  · `persist_node`（第 290 行，已实现回调 conversation_logs + task_status）
  · `notify_node`（第 340 行，已实现 notification + tts_request + set_agent_status(done)）
- `build_task_graph()`（第 392 行）已 add_node 六节点 + `add_conditional_edges(_route_after_intent)`
  + `compile()`（第 429 行）；边为：
  START→fetch_agent_config→classify_intent→[plan|execute]；plan→END（等确认）；
  execute→persist→notify→END
- 已有事件发送私有函数：`_emit_task_progress` / `_emit_conversation_message` /
  `_emit_plan_review` / `_emit_notification` / `_emit_tts_request`
- 已实现外部入口：`submit_task`（第 446）、`stop_task`（第 587）、`start_agent`（第 617）、
  `stop_agent`（第 631）、`submit_user_input`（第 658）、`_run_task_graph`（第 488）、
  `_handle_task_error`（第 513）、`_run_post_confirmation`（第 545）
- **本卡要补的占位**：
  · `execute_node`（第 252-287 行）：现为单轮 `_call_llm_for_reply`，未接工具，第 256 行 `TODO(P1 后期)`
  · `_call_llm_for_reply`（第 845 行）：同上，第 851 行 `TODO(P1 后期)`
- **【已知错误，本卡顺手修正】** `persist_node` 第 330 行回调 task_status 时传
  `{"status": "completed"}`，但契约 `CallbackTaskStatusRequest.status` 的枚举是
  `planning/executing/waiting_input/done/error/retrying/cancelled`，**没有 "completed"**
  —— 应改为 `"done"`（T7 会把该回调签名改为强类型，本卡只需保证取值合法）。

state.py（169 行，属 AG-PY-STATE，本卡【只调用不修改】）：
- `set_agent_status(*, user_id, agent_id, agent_name, status, task_id=None, message="",
  publish=True) -> AgentStatusSnapshot`：写 Redis 并可选推 WS
- **当前写的是【JSON 字符串 + 30 秒 TTL】**（第 122 行 `redis.set(..., ex=30)`），
  与 §6.2「Hash、字段 status/task_id/message/agent_name/updated_at」不一致——
  【这是 T6/T7 的交叉点】：按 §1.2 所有权，state.py 归 AG-PY-STATE，**由 T7 负责改成 Hash**；
  T6【不得改 state.py】，只按「Hash、snake_case 字段」的契约调用。详见附录 B #1。

registry.py（T1 产出，只调用）：`get_tool_registry()` 返回单例；`list_enabled()` /
`assert_invokable(code)` / `ToolSpec.handler`（`Optional[Callable]`）；
工具执行前必须 `assert_invokable(code)`；涉及路径/出站的工具其 handler 内部已调用
`resolve_safe_path` / `assert_outbound_allowed`（T1 已保证，不要重复实现）。

llm.py（受保护，只读）：`build_chat_model(role=..., temperature=..., **overrides)`。
【注意】llm.py 只注入 `enable_thinking` 的 extra_body；若要做原生 tool calling，
需确认返回的模型对象是否可直接 `.bind_tools`（受保护文件不改；若不能，见【上报条件】）。

【可写路径】
- ai-python/app/core/orchestrator.py（【仅限】补齐 execute_node / _call_llm_for_reply 的
  工具循环、修正 persist_node 的 status 取值、必要时补私有辅助函数；**不得重写既有图/节点骨架**）
- ai-python/app/schemas/internal.py（【仅限】按 §7.2 给 AgentConfig 增
  `api_key: Optional[SecretStr] = None`；`TaskExecuteRequest.user_id` 已存在，不要重复加）
- ai-python/tests/test_orchestrator.py（新建）
- doc/电子规划/p1/wave2-报告/T6-报告.md（新建）

【禁止改动】
- 【绝对禁止】修改 ai-python/app/core/state.py（属 AG-PY-STATE/T7；见附录 B #1）
- 不得修改 ai-python/app/core/llm.py、app/core/config.py、app/schemas/ws_events.py、
  app/schemas/common.py（均为受保护 / 他人所有权）
- 不得修改 app/tools/**、app/safety/**（T1 / AG-PY-TOOL）
- 不得修改 app/routers/ws.py、app/services/**（T7 / AG-PY-STATE、T2 / AG-PY-VOICE）
- 不得修改 contracts/**、database/**、frontend/**、backend-java/**
- 不得新增 ErrorCode 码值（冻结码表）
- 不得把工具实现在 orchestrator 内复制一份（必须经 registry）
- 不得新增 Redis 键或改 §6.2 之外的键结构
- 不得引入 P1落地设计 §十 之外的新依赖

【已知陷阱】
1. 【不要把 orchestrator.py 当空壳】它已 891 行、图已 compile、六节点与事件函数都在。
   整体重写会破坏既有的 `_emit_*`、`_run_post_confirmation`、`submit_user_input` 逻辑，
   会被 review 打回。**只补 execute 的工具循环 + 修一处 status 取值**。
2. 【Redis 结构冲突（T6/T7 交叉点）】state.py 现写 JSON String + 30s TTL，而
   §6.2 定案为 Hash、字段 status/task_id/message/agent_name/updated_at、TTL「无（随心跳刷新）」，
   且 backend-java `AgentServiceImpl.status()` 用 `opsForHash().entries()` 读 Hash。
   该修正在【T7 的 state.py】里做；T6 只按 Hash 契约调用 `set_agent_status` 并据此写验收。
   若 T6 先合并而 T7 未合并，T6 的「Redis 五态可被 Java 读到」验收项应标注为
   「**依赖 T7 的 state.py 改动**」，**不要自己改 state.py**。
3. 【工具循环必须走 registry + 门禁】取 handler 用 registry，不要另写 file_search 等实现；
   执行前 `assert_invokable(code)`；路径/出站校验由 T1 的 handler 内部完成，不要重复实现。
4. 【max_turns 上限】ReAct 循环必须受 `agent_config.max_turns` 限制（§5.2），防死循环。
5. 【MemorySaver 导入路径】必须 `from langgraph.checkpoint.memory import MemorySaver`
   （P3 文档写的 `from langgraph.checkpoint import MemorySaver` 是错的，且 P3 文档已降级 L3）。
   若 P1 图骨架尚未挂 checkpointer，本卡按 §5.2 补上；**thread_id = `f"{user_id}:{agent_id}"`**
   （不是 P3 文档示例里的 `user_001`）。
6. 【工具调用二选一，必须注释写明】§5.3：可用百炼原生 tool calling 或手写 plan，二选一，
   但**必须在代码注释里写明选了哪种**。默认建议原生 tool calling。
7. 【plan 模式不要动】plan 模式 P1 是「生成计划→END→等用户确认→`_run_post_confirmation`」，
   属 §5.2 既定行为；本卡只补 **goal 模式**的 execute 工具循环。
8. 【不吞异常】节点异常要让 `_handle_task_error` 接住并把状态转 `error`（§3.2 验收），
   不要 `try/except` 后静默返回成功。
9. 【reasoning 档仅限 plan/reflect】§5.3：`qwen3.8-max` 只能用于 plan/reflect，
   execute / 汇总用默认档；且非推理类节点显式关思考模式。
10. 【callback 强类型由 T7 负责】本卡**不**把 `report_task_status` 改成强类型——那是 T7
    的范围（`callback.py` 强类型模型）。T6 只需把 status 取值改成契约枚举内的 `"done"`。

【动作】
1. 完整读 orchestrator.py（891 行）、state.py（169 行，**只读**）、registry.py、llm.py、
   internal.py，确认现状与【已核实的事实】一致。
2. 【修正 persist_node】第 330 行 `report_task_status` 的 `{"status": "completed"}` 改为
   `"done"`，并补 `result_summary`（用 final_output 摘要）。
3. 【补 execute_node 的 ReAct 工具循环】：
   a) 从 `state["agent_config"].skills` 取可用技能码，用 `registry.assert_invokable` 过滤，
      得到本次可绑定的工具集（仅 `list_enabled` 中的 P1 工具）；
   b) 组装 messages（system_prompt + conversation_history + user_input），
      用 `build_chat_model(role="default")` 绑定工具（原生 tool calling；若不可行见【上报条件】）；
   c) 循环执行：LLM → 若返回 tool_calls → 对每个 call：`assert_invokable` → 取 handler 执行
      → 收集 `ToolResult` → 以 tool 消息回填 messages → 继续；直到无 tool_calls 或达到
      `agent_config.max_turns`；
   d) 每执行一个工具：发 `task_progress`（含 `tool_used`）+ 视需要回调 `report_task_step`；
   e) 循环结束生成最终回复文本，写回 `conversation_history` 与 `final_output`。
4. 【补 _call_llm_for_reply 或直接内联】使 execute 分支真正走工具循环；在函数 docstring 里
   写明选了「原生 tool calling」（§5.3 要求）。
5. 【图骨架收尾（仅当缺失才补）】若 `build_task_graph()` 尚未挂 MemorySaver checkpointer，
   按 §5.2 补 `graph.compile(checkpointer=MemorySaver())`，并确认 thread_id 为
   `f"{user_id}:{agent_id}"`（在 `_run_task_graph` 的 config 里）。
   【不要】改节点名、边、条件路由函数。
6. 【internal.py】给 `AgentConfig` 增 `api_key: Optional[SecretStr] = None`（§7.2），
   `model_config` 保持 `extra="ignore"`。
7. 【新增单测】tests/test_orchestrator.py：
   - mock `build_chat_model` 返回含 tool_calls 的响应，验证 file_search 被 registry 取到并执行、
     结果回填、循环终止；
   - 验证 max_turns 上限生效（构造持续返回 tool_calls 的 mock，确认不超上限）；
   - 验证异常路径：工具抛 `ApiError` → 状态转 `error`、异常不被吞；
   - 验证 persist 的 status 为 `"done"`。
8. 跑 pytest，附输出末尾。

【验收标准】
- [ ] 控制台可跑通「文本 → 意图 → file_search → 结果」（附实际输入输出）
- [ ] goal 模式的 execute 节点执行真实工具循环，工具经 `registry.assert_invokable` 门禁；
      代码中**无**复制自 `tools/` 的工具实现
- [ ] ReAct 循环受 `agent_config.max_turns` 限制，有单元测试证明不会死循环
- [ ] 工具调用方式为「原生 tool calling」（或手写 plan），并在注释中写明
- [ ] persist_node 回调的状态取值为契约枚举内的 `"done"`（非 `"completed"`）
- [ ] 异常时 Agent 状态转 `error` 且异常不被吞（有单测）
- [ ] 若补了 checkpointer：导入路径为 `langgraph.checkpoint.memory.MemorySaver`，
      thread_id 为 `user_id:agent_id`
- [ ] `AgentConfig` 增 `api_key`（SecretStr，可空）；`TaskExecuteRequest.user_id` 未被重复添加
- [ ] 【交叉点】报告中声明本卡**未改 state.py**；「Redis 五态 Hash」验收项标注为依赖 T7
- [ ] tests/test_orchestrator.py 新建且 pytest 全绿（原有用例无回归）
- [ ] 未修改【可写路径】之外的任何文件（附 git status）

【上报条件】
- llm.py（受保护）返回的模型对象无法 `bind_tools`，且手写 plan 也无法在不改 llm.py 的前提下实现
- 需要修改 state.py 才能满足验收（那是 T7 的所有权，必须停下走 AG-ARCH 转交，**不要自己改**）
- Java 侧 `AgentServiceImpl` 读取的 Hash 字段名与 §6.2 的字段集不一致（需 B 确认）
- `registry.list_enabled()` 返回的工具与 §4.8 / `seed.sql` 的 8 条 skills 不一致（说明 T1 未完成）
- 需要新增 Redis 键、或需改 §6.2 的状态字段集
- 需要改 app/schemas/ws_events.py 才能发某个事件（禁止改动区）
- 工具循环里发现某工具 handler 存在【真实安全漏洞】（不是缺失维度，而是既有逻辑有问题）

【执行报告格式】
# T6 执行报告
## 一、结论
## 二、orchestrator.py 改动明细（execute 工具循环 + persist 修正 + 图骨架收尾，附 git diff）
## 三、ReAct 工具循环的实现说明（工具绑定方式、循环终止条件、max_turns 落点）
## 四、与 registry 的门禁协作说明（assert_invokable 的调用点、未复制工具实现的自证）
## 五、§5.3 二选一的抉择说明（原生 tool calling / 手写 plan，及理由）
## 六、状态机与 Redis 的对接说明（调用 state.set_agent_status 的五个时机）
## 七、【交叉点声明】state.py 归 T7，本卡未改；T6 验收对此项的依赖与当前状态
## 八、internal.py 的 AgentConfig.api_key 补充说明（SecretStr、脱敏自证）
## 九、新增单测清单与 pytest 结果
## 十、给下游（T7 / T10）的移交说明：事件与回调的触发点、Redis 结构与 T7 的衔接
## 十一、遗留问题与需人确认事项
````

---

## T7 · 回调可靠性 + WS 真实签名校验 + 状态结构对齐

````markdown
【任务编号】T7
【智能体角色】AG-PY-STATE（Python 状态与回调）
【驱动者】成员 A
【特别授权】本任务获得修改【受保护文件】ai-python/app/core/state.py 的授权，
            授权范围严格限定为「把 agent:status 的写入结构由 JSON 字符串改为 Hash，
            并同步改读/清方法」。授权来源：
            doc/多Agent执行计划.md §1.2（state.py 归 AG-PY-STATE）+ §3.2 T6 动作③
            的落点转移（§1.2 明确「AG-PY-CORE/T6 只调用不修改；状态字段变更走 AG-ARCH 转交」）。
【前置依赖】T4 已合并（Java callback 六个入口可调）；G0-3 已完成（回调契约已补齐，
            含 CallbackTaskStatusRequest/CallbackTaskStepRequest 已定义）；
            T2 已合并（voice.py 已有 require_jwt_user 可复用）；
            T0 已合并（config.py 已有 jwt_secret/jwt_algorithm_list/require_jwt_secret）；
            **Wave 1 出口门禁 26 项全绿（已达成）**

【任务目标】
三件事：
(a) 【安全缺口】把 ws.py 的 JWT 校验从「可降级放行」改为 **fail-closed 真实签名校验**，
    对齐 voice.py 的 `require_jwt_user`；
(b) 【结构冲突】把 state.py 的 `agent:status` 由 JSON 字符串改为 **Hash**，对齐 §6.2
    与 Java `AgentServiceImpl` 的 `opsForHash` 读取；
(c) 【可靠性】给 java_callback.py 补失败重试/退避 + 可观测性，并按**已冻结的契约**
    把 callback.py 的两个占位回调改成强类型模型。

【权威依据】
1. doc/电子规划/p1/P1落地设计.md —— §3.1（voice 鉴权改 JWT 的理由）、§6.2（agent:status
   为 Hash、字段与 TTL）、§6.3（WS 事件与安全缺口）、§9.2（40101 用于无签名/过期/伪签名）
2. doc/安全沙箱设计.md v2.0 —— §十 检查清单第 **13** 项（WebSocket JWT 签名校验，P1 安全缺口）、
   第 **14** 项（Origin 校验）
3. doc/架构决策记录.md v1.7 —— D2/R3（Java 直连 Redis 读状态）、D21（Redis Stream 思路，
   P2 才正式上队列）、§6（Redis 键规范）、R1（回调路径表）、§5 边界铁律
4. doc/多Agent执行计划.md —— §1.2（ws.py / java_callback.py / state.py 归 AG-PY-STATE）、§3.2 T7
5. contracts/ws/events.md §5.1/§5.2（agent_status / task_progress 字段，冻结）
6. contracts/openapi/java-api.yaml（callback 六入口 + 六个 Request schema）
7. ai-python/app/routers/ws.py 现有 **513 行**（【先完整读一遍再动手】）
8. ai-python/app/routers/voice.py（T2 产出，只读）：`require_jwt_user` 的 fail-closed 范式
9. ai-python/app/core/state.py 现有 169 行
10. ai-python/app/services/java_callback.py 现有 213 行
11. ai-python/app/schemas/callback.py 现有 107 行
12. ai-python/app/core/config.py（T0 产出，**只读**）：jwt_secret / jwt_algorithm_list /
    require_jwt_secret() 已就位

【已核实的现有接口与事实，必须复用，不要另写一套】
ws.py（513 行）现状【与 §3.2 写的"428 行、第 31 行只验三段结构与 exp"不完全一致，以本节为准】：
- 已有 `_verify_signature(...)`：用 HMAC + `hmac.compare_digest` 校验 HS256/384/512，
  **但当 `settings.jwt_secret` 为空时会「降级为只校验结构并放行」**（注释写"仅开发期模式"）
  ——这正是要修的安全缺口；
- 已有 `validate_token` / `_extract_user_id` / `WsAuthError` / `JwtIdentity`；
- 已有 `ConnectionManager`（`send_to_user` 等）、30 秒心跳、Origin 校验
  （`DEFAULT_ALLOWED_ORIGINS = localhost:5173 / 127.0.0.1:5173`）；
- 已有 `get_connection_manager()`（被 state.py 局部导入使用）。

voice.py（T2 产出）的 `require_jwt_user` 范式（照它改 ws）：
  1) `settings.require_jwt_secret()` 未配置 → 直接失败（**不静默放行**）；
  2) 解析 `Authorization: Bearer <token>`；
  3) `validate_token` 真实校验签名；
  4) 失败 → 401 + code **40101**。

state.py（169 行）现状：
- `set_agent_status` 第 122 行 `await redis.set(key, snapshot.to_json(), ex=AGENT_STATUS_TTL_SECONDS)`
  （String + 30s）；
- `get_agent_status` 第 143 行用 `redis.get` + `json.loads`；`clear_agent_status` 用 `redis.delete`；
- **§6.2 定案**：`agent:status:{user_id}:{agent_id}` 为 **Hash**，字段
  `status/task_id/message/agent_name/updated_at`，TTL「无（随心跳刷新）」；
  30 秒 TTL 属 `agent:heartbeat:{agent_id}`（String）；
- **【Java 侧实证】** backend-java `AgentServiceImpl.status()` 用
  `redisTemplate.<String,String>opsForHash().entries(key)` 读取，并取
  `agent_name/status/task_id/progress/message` 等键——当前的 String 写入【Java 读不到】。

java_callback.py（213 行）现状：
- `JavaCallbackClient`（httpx）+ `_auth_headers`（X-Internal-Key）；
- `report_conversation / report_output / report_notification / report_memory`（强类型入参）；
- `report_task_status / report_task_step`（**dict 入参**）；
- 第 28 行 `TODO(P1)`：失败重试/退避、失败队列持久化、指标上报均未实现，当前为
  「单次请求 + 失败抛 ApiError」。

callback.py（107 行）现状：
- 已有 `CallbackConversationRequest` / `CallbackOutputRequest` / `CallbackNotificationRequest` /
  `CallbackMemoryRequest`；
- 第 93-97 行 `TODO(P1)`：`CallbackTaskStatusRequest` / `CallbackTaskStepRequest` 标注
  "契约未定义"，故 `report_task_status/step` 暂用 dict。
- **【本卡事实：契约已不再未定义】** java-api.yaml 已定义这两个 schema（G0-3 产物）：
  · `CallbackTaskStatusRequest`：`status`（enum planning/executing/waiting_input/done/error/
    retrying/cancelled）必填；result_summary/error_message/retry_count/started_at/completed_at 可选
  · `CallbackTaskStepRequest`：`step_order`, `description`, `status`（enum pending/executing/
    done/error/skipped）必填；tool_used/input_params/output_result/duration_ms 可选
  → 故本卡应新增这两个强类型模型，并把 java_callback 对应方法改签名为强类型。

【可写路径】
- ai-python/app/routers/ws.py（【仅限】把签名校验改为 fail-closed；**不得改**端点路径 /
  事件字段 / 心跳 / Origin 既有逻辑）
- ai-python/app/core/state.py（【仅限】把 agent:status 写/读/清由 String 改为 Hash，
  字段与 §6.2 对齐）
- ai-python/app/services/java_callback.py（【仅限】补重试/退避/可观测性 + 把两个回调改强类型）
- ai-python/app/schemas/callback.py（【仅限】新增 CallbackTaskStatusRequest /
  CallbackTaskStepRequest；修正 CallbackMemoryRequest 的 user_id 必填与 source 字段）
- ai-python/tests/test_ws_auth.py（新建）
- ai-python/tests/test_state.py（新建）
- ai-python/tests/test_java_callback.py（新建）
- doc/电子规划/p1/wave2-报告/T7-报告.md（新建）

【禁止改动】
- 不得修改 app/core/config.py（受保护；jwt_secret 已就位）、app/core/llm.py、
  **app/core/orchestrator.py（T6）**、app/schemas/ws_events.py、app/schemas/common.py
- 不得修改 app/routers/voice.py、app/services/asr.py、app/services/tts.py（T2 / AG-PY-VOICE）
- 不得修改 app/tools/**、app/safety/**（T1 / AG-PY-TOOL）
- 不得修改 contracts/**（契约唯一真源，改契约走 AG-ARCH）、backend-java/**、frontend/**、database/**
- 不得新增 ErrorCode 码值（WS 鉴权失败统一复用 **40101**）
- 不得改 ws.py 的端点路径 `/ws/agent_status`、事件名与 data 字段（events.md 已冻结）
- 不得改 state.py 的 Redis 键名模板 `agent:status:{user_id}:{agent_id}`
- 不得为回调引入 Redis Stream 队列（D38 推 P3；P1 只做简单退避重试）
- 不得引入重量级并发/重试依赖（不引入 celery/arq 等）

【已知陷阱】
1. 【ws.py 已有签名函数，别重写】`_verify_signature` 已存在且用 `compare_digest`；
   真正要改的是**【它在 jwt_secret 为空时降级放行】**。目标是「密钥缺失 → 直接拒绝」，
   对齐 voice.py 的 `require_jwt_user`。**不要推翻既有解析逻辑**，只改 fail-open → fail-closed。
2. 【别把 ws 改成用 httpx 调 Java】身份认证在 Python 侧只做「校验 Java 签发的 JWT」，
   不查 Java、不查库（§5 铁律 3）。
3. 【state.py 结构必须与 Java 对齐】写 Hash 用 `hset(name, mapping=...)`，键全部 snake_case，
   字段必须是 `status/task_id/message/agent_name/updated_at`；task_id 是数字，Redis Hash 值是
   字符串，**写入前统一转 str**（Java 侧按 String 读）。TTL 对齐 §6.2：`agent:status` 无 TTL
   （随心跳刷新）；**不要继续给 30s TTL**。同时**不要动** `agent:heartbeat` 的 30s TTL
   （那是另一个键）。
4. 【HGETALL 全空要返回 None】Java 侧读不到会当"不存在"；Python `get_agent_status` 在键不存在时
   应返回 `None`（保持现有语义）。
5. 【重试不能吞错也不能无限重】java_callback 的重试要：有限次退避（如 3 次、指数退避）、
   最终失败**仍抛 ApiError**（调用方可决定是否阻塞）；失败要打日志（含 task_id/回调类型/code），
   但不回显敏感字段。**P1 不做持久化失败队列**（D38 / §4.1：P2 才上）。
6. 【强类型化前提已满足】callback.py 第 93 行 TODO 的前提（契约未定义）**已不成立**——
   java-api.yaml 已定义这两个 schema，本卡据此新增强类型模型并删掉该 TODO。改完后
   `report_task_status/report_task_step` 的入参由 dict 改为模型；【注意】orchestrator.py（T6）
   也在调这两个方法，**签名变更需与 T6 对齐**：T6 会把 persist 的 status 改成枚举内的 `"done"`，
   本卡只需保证模型接受该值。**【不要】改 orchestrator.py**——若发现调用处不兼容，走【上报条件】。
7. 【CallbackMemoryRequest 字段修正】契约 `CallbackMemoryRequest` 的 `user_id` 是【必填】，
   `source` 固定 `ai_extracted`。现有模型把 user_id 设为 Optional、缺 source，需按契约修正。
8. 【Origin 校验保留】CSWSH 防护（§十 第 14 项）已实现，不要删；签名修好后仍要保留 Origin 校验。
9. 【不要改 jwt_algorithm_list 的语义】算法清单来自 config.py，直接复用。

【动作】
1. 完整读 ws.py（513 行）、voice.py、state.py、java_callback.py、callback.py、config.py，核对现状。
2. 【ws.py fail-closed】把 `_verify_signature` 的「jwt_secret 为空则跳过」改为：调用
   `settings.require_jwt_secret()`，未配置则拒绝（对齐 voice.py）；签名校验失败一律
   `WsAuthError` → 40101。补 tests/test_ws_auth.py：伪签名 / 过期 / 无签名 / 无 Bearer 均被拒。
3. 【state.py 改 Hash】：
   - `set_agent_status`：改用 `redis.hset(key, mapping={...})` 写 Hash（字段 snake_case，值转 str），
     去掉 `ex=30`（对齐 §6.2）；
   - `get_agent_status`：改用 `redis.hgetall`，空则 `None`；
   - `clear_agent_status`：保留 `delete`；
   - 保留 WS 推送逻辑（`build_agent_status` + `send_to_user`）不变；
   - 补 tests/test_state.py（用 fakeredis 或 mock redis）。
4. 【java_callback.py 可靠性】给 `_request` 加有限次指数退避重试（默认 3 次），失败打结构化日志
   （回调类型 / task_id / code），最终失败仍抛 `ApiError`；把 `report_task_status` /
   `report_task_step` 入参改为强类型模型。
5. 【callback.py 强类型】新增 `CallbackTaskStatusRequest` / `CallbackTaskStepRequest`
   （字段与枚举严格照 java-api.yaml）；修正 `CallbackMemoryRequest`（user_id 必填、补 source）；
   删除第 93 行 TODO；补 tests/test_java_callback.py（载荷序列化与重试行为）。
6. 跑 pytest，附输出末尾。

【验收标准】
- [ ] ws.py 在 jwt_secret 缺失时【拒绝】连接（不再降级放行）；伪签名/过期/无签名均 401（40101），有单测
- [ ] ws.py 未改端点路径、事件名、data 字段、心跳、Origin 既有逻辑
- [ ] state.py 写入 `agent:status:{user_id}:{agent_id}` 为 Hash，字段
      `status/task_id/message/agent_name/updated_at`（全部 snake_case）；hgetall 可读；
      与 Java `opsForHash().entries` 兼容；TTL 对齐 §6.2（无 TTL / 随心跳刷新）
- [ ] `agent:heartbeat` 的 30s TTL 未被误改
- [ ] java_callback 有有限次退避重试，失败打日志且最终抛 ApiError；**未**引入 Redis Stream / 重量级队列
- [ ] callback.py 新增两个强类型模型且字段/枚举与 java-api.yaml 完全一致；CallbackMemoryRequest
      user_id 改为必填并补 source
- [ ] 三个新测试文件全绿；原有 pytest 无回归
- [ ] 未修改【可写路径】之外的任何文件（附 git status）；**未新增 ErrorCode**
- [ ] 报告中给出【与 T6 的接口对齐声明】：report_task_status 签名变更、状态取值

【上报条件】
- config.py 的 jwt_secret / jwt_algorithm_list / require_jwt_secret 不存在或与预期不符
  （说明 T0 未完成）
- 发现 orchestrator.py（T6）对 report_task_status/report_task_step 的调用与强类型模型不兼容，
  且无法在不改 orchestrator.py 的前提下兼容
- Java 侧 `opsForHash` 读取的字段名与 §6.2 定案字段集不一致（需 B 确认后走 AG-ARCH）
- 契约 java-api.yaml 的两个 callback schema 与 §6.2 或实际落库表字段冲突
- 需要改 contracts/** 或需要新增 Redis 键
- 需要引入新依赖来实现重试（本卡要求零新依赖）
- 发现 ws.py 存在【其他真实安全漏洞】（不止签名降级）

【执行报告格式】
# T7 执行报告
## 一、结论
## 二、ws.py 鉴权改动说明（fail-closed 实现、与 voice.require_jwt_user 的一致性、保留项清单）
## 三、state.py 结构改动说明（String→Hash、字段/值类型、TTL 决策、与 Java 读取的兼容自证）
## 四、「S11/S12 与安全清单第 13/14 项」的覆盖对照
## 五、java_callback 重试与可观测性说明（次数/退避/日志字段/失败语义）
## 六、callback.py 强类型化说明（两个新模型字段与契约逐项对照；CallbackMemoryRequest 修正）
## 七、【与 T6 的接口对齐声明】签名变更清单 + 状态取值 + 交叉点状态
## 八、三个新测试文件清单与 pytest 结果
## 九、给 T10 的移交说明（如何验证伪造 token 被拒、回调失败重试）
## 十、遗留问题与需人确认事项
````

---

## T8 · 桌面语音助手调试页（Voice.vue 接真实链路）

````markdown
【任务编号】T8
【智能体角色】AG-WEB（前端）
【驱动者】成员 D
【前置依赖】T2 已合并（`/api/v1/voice/asr`、`/tts` 可用且为 JWT 鉴权）；G0-3 已完成（契约成文）；
            **Wave 1 出口门禁 26 项全绿（已达成）**

【任务目标】
把 Voice.vue 从「已有骨架但未接真实链路」补成可用调试页：
按住说话 → 上传整段音频 → 显示识别文本 → 展示 Agent 执行状态 → 播放 TTS。
实时状态**复用受保护的 `ws/client.ts`**，不重复造轮子。

【权威依据】
1. doc/电子规划/p1/P1落地设计.md —— §1.1（按键→ASR→Agent→TTS）、§3.1（voice 接口 JWT 鉴权）、
   §8（前端 P1 范围：push-to-talk、16kHz 采集、波形、播报开关、模式开关仅 UI 预留）
2. doc/架构决策记录.md v1.7 —— D3（唯一 WS 入口）、D14（Vue 页面）、D26（音频参数）、
   §9.5（P1 不做唤醒词）、§12（模式切换只做 UI 预留）
3. doc/多Agent执行计划.md —— §1.2（frontend/src/** 归 AG-WEB）、§3.2 T8
4. contracts/ws/events.md §5（六类事件；§5.6 `tts_request` 字段 agent_id/text/session_id）
5. contracts/openapi/python-voice.yaml（`/asr` `/tts` 请求/响应）
6. frontend/src/views/Voice.vue 现有 **670 行**（【先完整读一遍再动手】）
7. frontend/src/ws/client.ts 现有 423 行（**【受保护，只读复用】**）
8. frontend/src/api/voice.ts（`recognizeSpeech` / `synthesizeSpeech`）
9. prototype/ui-prototype.html 的语音助手页与 `:root` 设计令牌

【已核实的现有接口与事实，必须复用，不要另写一套】
Voice.vue（670 行）现状【与 §3.2 写的"是壳"不符，以本节为准】已实现：
- push-to-talk：MediaRecorder 按住录音、松键上传；
- 波形：Web Audio AnalyserNode 实时 24 柱；
- ASR：`handle_asr` / `send_asr` → `recognizeSpeech({audio_base64, audio_format, sample_rate:16000})`；
- TTS：`handle_tts_request` → `synthesizeSpeech({text, session_id})`，含 SpeechSynthesis 兜底；
- 播报开关 / 音量；模式切换（机器监听置灰标注 P5）。
- **【需修正】**文件头注释仍引用已废弃的 `scaffold_spec.md` §9/§8/§1（该文档已降级无效力），
  应改为引用 `P1落地设计.md`。

ws/client.ts（423 行，受保护）：单例 WsClient；处理 6 类事件；退避
[1000,2000,4000,8000,16000,30000]、MAX_RETRIES=10、30s 心跳、重连后
`GET /api/v1/agents/status` 全量恢复；`TtsRequestEventData = {agent_id, text, session_id}`。

api/voice.ts：`recognizeSpeech` → `POST /api/v1/voice/asr`；`synthesizeSpeech` →
`POST /api/v1/voice/tts`（经 `api/request.ts`，含 401 处理）。

【可写路径】
- frontend/src/views/Voice.vue（【仅限】接口联调、状态展示、tts_request 消费、注释修正）
- frontend/src/api/voice.ts（【仅限】类型与调用对齐 python-voice.yaml；不得改鉴权/请求封装）
- frontend/src/components/**（如需新增展示子组件）
- doc/电子规划/p1/wave2-报告/T8-报告.md（新建）

【禁止改动】
- 【绝对禁止】frontend/src/ws/client.ts、frontend/src/api/request.ts、frontend/vite.config.ts（受保护）
- 不得把任何密钥写进前端代码
- 不得改 agent 事件名 / WS 端点 / data 字段（events.md 冻结）
- 不得实现唤醒词、VAD、机器监听音频采集（P1 明确不做，§9.5 / §12）
- 不得改 backend-java/**、ai-python/**、contracts/**
- 不得引入新的重型依赖（如需依赖须上报）

【已知陷阱】
1. 【Voice.vue 已大幅实现，别重写】目标是把已有实现接到真实链路并修正与契约的偏差，
   不是从零写页面。重写会丢掉已有的推测交互与波形逻辑。
2. 【别改 ws/client.ts】实时状态（agent_status/task_progress/notification/tts_request）全部通过它；
   它是受保护文件。若发现它缺能力，走【上报条件】，**不要改**。
3. 【tts_request 由 WS 触发】§5.6：后端推 `tts_request`（agent_id/text/session_id），
   前端据此调 `/tts` 播放；不要另写轮询。
4. 【音频参数】§3.2/D26：上行 16kHz 单声道 16bit PCM（或 wav），下行 mp3 24000Hz；
   采集后需重采样到 16kHz；上限 5MB/60s（超限应得到 413，前端给出明确提示）。
5. 【模式切换只做 UI 预留】机器监听必须置灰并标注 P5，**不得实现其采集**。
6. 【播放要能用真实音频】不得用静音/占位音频冒充；TTS 失败要给出可见错误。
7. 【文件头注释过期】改成引用 `P1落地设计.md` §8，不要保留 `scaffold_spec.md`（无效力）。
8. 【构建门槛】验收要求 `npm run build` 与 `vue-tsc` 通过（§3.2）。

【动作】
1. 完整读 Voice.vue（670 行）、ws/client.ts（**只读**）、api/voice.ts、prototype/ui-prototype.html 语音页。
2. 对齐接口：核对 `recognizeSpeech/synthesizeSpeech` 的字段与 python-voice.yaml 一致，缺则补类型。
3. 接实时状态：订阅 `agent_status`（五态上色）、`task_progress`（进度）、`tts_request`（播放）、
   `notification`（提示），全部通过既有 WsClient。
4. 补状态展示区：展示当前 Agent 五态、任务进度、最近通知（复用 `:root` 设计令牌）。
5. 修 TTS 播放链路：优先真实 `/tts` 音频；失败给可见错误（不静默）。
6. 修正文件头注释引用；清理对 `scaffold_spec.md` 的引用。
7. 处理 413/401 的可见提示（上限与登录失效）。
8. 跑 `npm run build` 与 `vue-tsc`，附输出末尾。

【验收标准】
- [ ] 浏览器按住说话 → 页面出识别文本 → Agent 执行 → 页面播报（附录屏/步骤说明）
- [ ] 实时状态经 ws/client.ts 收到 agent_status/task_progress/tts_request/notification 并正确展示
- [ ] TTS 使用真实 `/tts` 音频；无静音/占位冒充；失败有可见错误
- [ ] 音频重采样到 16kHz；超 5MB/60s 有 413 提示
- [ ] 机器监听置灰并标注 P5，**未**实现其采集
- [ ] 未改 ws/client.ts、api/request.ts、vite.config.ts（附 git status/diff）
- [ ] 前端代码无任何密钥
- [ ] 文件头注释不再引用 scaffold_spec.md
- [ ] `npm run build` 与 `vue-tsc` 通过（附输出末尾）

【上报条件】
- ws/client.ts 缺少消费某类事件的能力，需要改它（受保护，必须上报）
- python-voice.yaml 的字段与 Voice.vue / api/voice.ts 现状冲突
- 需要把内部密钥或任何 secret 写进前端才能联调（**绝对禁止**）
- 需要引入新的前端依赖或改动 vite 配置
- G0-3 尚未冻结 `tts_request` 字段导致无法确定播放契约

【执行报告格式】
# T8 执行报告
## 一、结论
## 二、Voice.vue 改动明细（联调点、状态展示、TTS 播放、注释修正）
## 三、与 ws/client.ts 的协作说明（消费了哪些事件、未改动的自证）
## 四、音频采集与重采样说明（16kHz 单声道、上限校验、413 处理）
## 五、与 python-voice.yaml 的字段对照表
## 六、模式切换 UI 预留说明（P5 置灰）
## 七、构建与类型检查结果（npm run build / vue-tsc 输出末尾）
## 八、给 T10 的移交说明（端到端点、如何复测）
## 九、遗留问题与需人确认事项
````

---

## T9 · callback 模块六个入口完整落库

````markdown
【任务编号】T9
【智能体角色】AG-JAVA（Java 后端）
【驱动者】成员 B
【前置依赖】T4 已合并（agent/task 模块与 MySQL 可写）；G0-1 已完成（mvn compile 通过）；
            **Wave 1 出口门禁 26 项全绿（已达成）**

【任务目标】
把 CallbackServiceImpl 的六个入口从 TODO 占位补成真实落库，并补齐两个缺失的 DTO
（task status / task step），使 Python 回调能真正写入 `tasks` / `task_steps` /
`conversation_logs` / `outputs` / `notifications` / `global_memories` 六表。

【权威依据】
1. contracts/openapi/java-api.yaml —— callback 六入口 + 六个 Request schema
   （CallbackTaskStatusRequest / CallbackTaskStepRequest / CallbackConversationRequest /
    CallbackOutputRequest / CallbackNotificationRequest / CallbackMemoryRequest）
2. doc/电子规划/p1/P1落地设计.md —— §7.1（callback 六入口；outputs/notifications/
   conversation_logs 表逻辑要有，暂无对外查询接口）、§9.2（错误码映射）
3. doc/架构决策记录.md v1.7 —— R1（回调路径表）、D4/R4（私有记忆 agent_memories：
   Java 只读 + 软删，写入归 Python）、D23（日志保留 30 天）、§5 铁律 1（业务表只有 Java 能写）
4. database/schema.sql —— tasks / task_steps / conversation_logs / outputs /
   notifications / global_memories 六表结构
5. doc/多Agent执行计划.md —— §1.2（backend-java/src/** 归 AG-JAVA）、§3.2 T9
6. backend-java/.../callback/controller/CallbackController.java 现有 111 行
7. backend-java/.../callback/service/CallbackServiceImpl.java 现有 78 行（六方法全 TODO）
8. backend-java/.../callback/service/CallbackService.java
9. backend-java/.../callback/dto/（现有 **4 个** DTO）
10. backend-java/.../common/config/RedisConfig.java（标杆作用，**勿改**）

【已核实的现有资产与事实，必须复用，不要重复造】
CallbackController.java（111 行）：`@RequestMapping("/api/v1/callback")`，六入口齐全：
- `PUT /tasks/{task_id}/status` → `@RequestBody(required=false) Map<String,Object>`（**【待强类型化】**）
- `POST /tasks/{task_id}/steps` → `@RequestBody(required=false) Map<String,Object>`（**【待强类型化】**）
- `POST /conversations` / `outputs` / `notifications` / `memories` → `@Valid` + 强类型 DTO
- 鉴权：X-Internal-Key（`InternalKeyInterceptor`，常量时间比较），**不走 Sa-Token**；本模块勿改鉴权。

DTO 目录现有 4 个：CallbackConversationRequest / CallbackOutputRequest /
CallbackNotificationRequest / CallbackMemoryRequest。**【缺】** CallbackTaskStatusRequest /
CallbackTaskStepRequest（需本卡新增，字段照 java-api.yaml）。

CallbackServiceImpl.java（78 行）：六方法均抛
`BusinessException(ResultCode.INTERNAL_ERROR, "TODO(P1): ...落库待实现")`。注释给出目标表：
tasks / task_steps / conversation_logs / outputs / notifications / global_memories。
`ResultCode` 已冻结（13 码），**不得新增**。

【可写路径】
- backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java
- backend-java/src/main/java/com/verbot/callback/controller/CallbackController.java
  （【仅限】把两个 Map 入参改为强类型 DTO）
- backend-java/src/main/java/com/verbot/callback/dto/CallbackTaskStatusRequest.java（新建）
- backend-java/src/main/java/com/verbot/callback/dto/CallbackTaskStepRequest.java（新建）
- backend-java/src/main/java/com/verbot/callback/mapper/**（新建，如需要）
- backend-java/src/main/resources/mapper/**（新建 XML，如需要）
- backend-java/src/test/**/callback/**（新建测试）
- doc/电子规划/p1/wave2-报告/T9-报告.md（新建）

【禁止改动】
- 不得修改 backend-java/.../common/**（含 RedisConfig、ResultCode、InternalKeyInterceptor）
- 不得修改 callback 以外的模块（agent/task/auth 等）
- 不得修改 pom.xml、application*.yml（如确需新增配置走【上报条件】）
- 不得修改 contracts/**、database/schema.sql、ai-python/**、frontend/**
- 不得新增 ResultCode 码值
- 【绝对禁止】实现 agent_memories 的写接口（D4/R4：私有记忆 Java 只读 + 软删，写入归 Python）
- 不得为 outputs/notifications 等新增对外查询接口（§7.1：P1 不实现这些模块的查询）

【已知陷阱】
1. 【六方法全是 TODO】CallbackServiceImpl 目前无一实现；参考同模块 DTO 与既有 Service 的写法，
   不要发明新框架用法。使用项目既有的 MyBatis-Plus Mapper/Service 风格。
2. 【两个 DTO 缺失且当前用 Map】Controller 的 status/steps 用 Map 承接（注释明说"契约未定义"），
   但契约其实已定义（CallbackTaskStatusRequest / CallbackTaskStepRequest）——
   本卡新增 DTO 并把 Controller 入参改为强类型；改后 Java 与 Python（T7 的强类型模型）对齐。
3. 【tasks 状态取值】CallbackTaskStatusRequest.status 枚举为
   planning/executing/waiting_input/done/error/retrying/cancelled；落库时与 `tasks` 表状态字段
   映射需一致（**以 schema.sql 的枚举为准**，不要写契约外的值）。
4. 【user_id 来源】回调体自带 user_id（Python 信任传递）；落库时以回调体 user_id 为准，
   不得从会话上下文臆造。全局记忆 user_id **必填**。
5. 【Private memory 边界】`/callback/memories` 写的是【global_memories】（Java 可写）；
   `agent_memories` 不在本卡范围，且 Java 侧对它只读 + 软删（D4/R4）。**不要混淆两张表**。
6. 【日志保留 30 天】D23：涉及日志类表（conversation_logs / system_logs）保留 30 天；
   本卡落库即可，清理策略如有实现需符合 D23。
7. 【幂等 / 重复回调】Python 侧回调可能重试（T7 加了退避重试），落库需考虑重复回调
   （如 task_steps 按 (task_id, step_order) 唯一，或做 upsert/存在性判断），避免重复插入。
   具体唯一性**以 schema.sql 约束为准**。
8. 【错误码】落库失败返回 50001 INTERNAL_ERROR（复用），**不得新增码**。
9. 【不要改鉴权】X-Internal-Key 校验已由拦截器完成，本卡不碰。

【动作】
1. 完整读 CallbackController.java、CallbackServiceImpl.java、CallbackService.java、4 个 DTO、
   schema.sql 六表、ResultCode、InternalKeyInterceptor（后两者**只读**）。
2. 新增 `CallbackTaskStatusRequest` / `CallbackTaskStepRequest`（字段与枚举严格照 java-api.yaml），
   加 `jakarta.validation` 注解；把 Controller 两个 Map 入参改为 `@Valid` 强类型。
3. 实现六个落库：
   - `callbackTaskStatus`：更新 `tasks`（status/result_summary/error_message/retry_count/
     started_at/completed_at）；
   - `callbackTaskStep`：插入 `task_steps`（step_order/description/tool_used/input_params/
     output_result/status/duration_ms），处理重复回调；
   - `callbackConversation`：插入 `conversation_logs`（user_id/agent_id/task_id/role/content/
     token_count/metadata）；
   - `callbackOutput`：插入 `outputs`（file_name/file_type/file_path/file_size/...）；
   - `callbackNotification`：插入 `notifications`（type/title/content/agent_id/task_id）；
   - `callbackMemory`：插入 `global_memories`（user_id/category/content/source=ai_extracted）。
   全部落库前做必要参数校验；失败抛 `BusinessException(50001)`。
4. 补 Java 测试（callback 六入口，可用 MockMvc 或 Service 层单测）。
5. 跑 `mvn compile`、`mvn test`；如需实际验证，用正确的 X-Internal-Key 手工打六个回调，
   确认 MySQL 对应表有数据、错误 Key 返回 401/403。

【验收标准】
- [ ] Python 回调后 MySQL 六表（tasks/task_steps/conversation_logs/outputs/notifications/
      global_memories）对应有数据
- [ ] 新增两个 DTO 且字段/枚举与 java-api.yaml 逐项一致；Controller 不再用 Map 承接
- [ ] 错误 Internal-Key 返回 401/403（沿用既有拦截器）
- [ ] **未**实现 agent_memories 写接口（只读 + 软删边界遵守）
- [ ] **未**新增 ResultCode 码值；落库失败复用 50001
- [ ] 重复回调不产生脏数据（幂等/唯一性处理有测试）
- [ ] `mvn compile` 与 `mvn test` 通过；附输出末尾
- [ ] 未越界修改 callback 之外的模块（附 git status）
- [ ] 日志类表符合 D23（30 天）的策略（如有实现）

【上报条件】
- schema.sql 的六表字段与 java-api.yaml 的 Request 字段存在无法调和的冲突
- 需要修改 common/**（ResultCode/拦截器/RedisConfig）或 pom.xml/application.yml
- tasks/task_steps 表缺少支持回调落库的必要列（那属 schema 变更，需走 ADR 三处同改）
- 需要新增 ResultCode 码值
- 需要为 outputs/notifications 等新增对外查询接口（越出 P1 范围）
- 发现回调落库会违反 §5 铁律 1（例如需要 Python 直写业务表）

【执行报告格式】
# T9 执行报告
## 一、结论
## 二、两个新 DTO 与 Controller 强类型化说明（字段与契约逐项对照）
## 三、六入口落库实现说明（逐入口：目标表、字段映射、幂等处理）
## 四、与 schema.sql 的字段对照与状态枚举映射
## 五、错误码与鉴权处理说明（401/403、50001，未新增码）
## 六、agent_memories 边界遵守说明（只读 + 软删，未实现写接口）
## 七、重复回调 / 幂等处理说明
## 八、D23 日志保留策略说明（如涉及）
## 九、测试清单与 mvn test 结果 + 手工回调实测（含错误 Key 的 401/403 证据）
## 十、给 T10 的移交说明（如何端到端验证回调落库）
## 十一、遗留问题与需人确认事项
````

---

## 附录 A：Wave 2 出口门禁

T6-T9 全部完成后逐条核对（共 **24 项**）。**全绿才派发 Wave 3（T10/T11）**。

| # | 出口条件 | 来源 |
|---|---|---|
| 1 | `orchestrator.py` 的 `execute` 节点实现真实 ReAct 工具循环，工具经 `registry.assert_invokable` 门禁，无复制自 `tools/` 的实现 | T6 |
| 2 | ReAct 循环受 `agent_config.max_turns` 限制，有单测证明不会死循环 | T6 |
| 3 | 控制台跑通「文本 → 意图 → file_search → 结果」 | T6 |
| 4 | `persist_node` 回调状态取值为契约枚举内的 `done`（非 `completed`） | T6 |
| 5 | 异常时 Agent 状态转 `error` 且异常不被吞 | T6 |
| 6 | `AgentConfig` 增 `api_key`（SecretStr，可空）；`TaskExecuteRequest.user_id` 未被重复添加 | T6 |
| 7 | `state.py` 的 `agent:status` 写为 **Hash**，字段与 §6.2 / `events.md` §5.1 一致，Java `opsForHash` 可读 | T7 |
| 8 | `ws.py` 在 `jwt_secret` 缺失时**拒绝**连接；伪签名/过期/无签名均 401（40101），有单测 | T7 |
| 9 | `ws.py` 未改端点 / 事件字段 / 心跳 / Origin 既有逻辑 | T7 |
| 10 | `java_callback` 有有限次退避重试、失败日志且最终抛错；未引入 Redis Stream / 重量级队列 | T7 |
| 11 | `callback.py` 新增 `CallbackTaskStatusRequest`/`CallbackTaskStepRequest`，字段/枚举与契约一致；`CallbackMemoryRequest` 已修正 | T7 |
| 12 | **未**新增 ErrorCode 码值 / ResultCode 码值（两侧） | T6+T7+T9 |
| 13 | `Voice.vue` 经 `ws/client.ts` 消费 `agent_status`/`task_progress`/`tts_request`/`notification` | T8 |
| 14 | TTS 用真实音频；无静音/占位冒充；16kHz 采集；超限 413 有提示 | T8 |
| 15 | `ws/client.ts`、`api/request.ts`、`vite.config.ts` **未被修改** | T8 |
| 16 | `npm run build` 与 `vue-tsc` 通过 | T8 |
| 17 | Java callback 六入口落库，六表（tasks/task_steps/conversation_logs/outputs/notifications/global_memories）有数据 | T9 |
| 18 | 新增两个 Java DTO 且 Controller 不再用 `Map`；错误 Internal-Key 返回 401/403 | T9 |
| 19 | **未**为 `agent_memories` 实现 Java 写接口（只读 + 软删边界） | T9 |
| 20 | `mvn compile` 与 `mvn test` 通过 | T9 |
| 21 | 四份执行报告齐备，且「给 T10 的移交说明」章节均已填写 | 全部 |
| 22 | 各卡的 `git status` 证明未越界修改他人所有权范围的文件 | 全部 |
| 23 | `pytest` 全部通过（原有 + T6/T7 新增），无回归 | T6+T7 |
| 24 | 四张卡的【可写路径】无重叠（`state.py` 交叉点按附录 B #1 处理） | 全部 |

> **第 7 项与第 12 项是 Wave 2 的两个"硬骨头"**：第 7 项是 Wave 1 遗留的 Redis 结构冲突
> （Python 写 String、Java 读 Hash），第 12 项是要同时守住 Python 与 Java 两侧的冻结码表。
> 这两项最容易在并行时被误判，复核时**必须附 hgetall 实测输出 / grep 证据**。

## 附录 B：Wave 2 文件所有权与冲突检查

| 智能体 | 独占写权限 | 与其他卡的边界 |
|---|---|---|
| `AG-PY-CORE`（T6） | `app/core/orchestrator.py`、`app/schemas/internal.py`（**仅** `AgentConfig.api_key`）、`tests/test_orchestrator.py` | **只调用不修改** `app/core/state.py`（归 T7）；不得改 `tools/**`、`llm.py`、`config.py`、`ws_events.py` |
| `AG-PY-STATE`（T7） | `app/routers/ws.py`、`app/core/state.py`、`app/services/java_callback.py`、`app/schemas/callback.py`、`tests/test_ws_auth.py`、`tests/test_state.py`、`tests/test_java_callback.py` | 与 T6 的两处交叉：`state.py` 结构、`report_task_status/step` 签名（见下 #1/#2） |
| `AG-WEB`（T8） | `frontend/src/views/Voice.vue`、`frontend/src/api/voice.ts`、`frontend/src/components/**` | 不得改 `ws/client.ts`、`api/request.ts`、`vite.config.ts`（受保护） |
| `AG-JAVA`（T9） | `backend-java/.../callback/**`（含新建 DTO、mapper、测试） | 不得改 `common/**`、其他模块、`pom.xml`、`application*.yml` |

**需要注意的重叠**：

1. **`app/core/state.py`（T6 与 T7 的交叉点）**：`多Agent执行计划` §3.2 的 T6【动作】③
   提到「state.py 把五态写入 Redis Hash」，但 §1.2 文件所有权矩阵把 `state.py` 明确
   划给 **`AG-PY-STATE`**，并写「**`AG-PY-CORE`（T6 编排）只调用不修改**；若需改状态字段，
   走 `AG-ARCH` 转交」。本文件据此裁决：**`state.py` 的 Hash 修正在 T7 执行**，
   T6 只按「Hash、snake_case 字段」契约调用，并据此写验收。
   影响：T6 的「Redis 五态可被 Java 读到」验收项**依赖 T7 的 state.py 改动**——
   若 T6 先合并，该项应标注为依赖项而非失败。
   **建议**：T7 的 `state.py` 改动优先合并，或 T6/T7 同批提交（T7 先）。

2. **`report_task_status` / `report_task_step` 的签名（T7 改、T6 调用）**：
   T7 把入参由 `dict` 改为强类型模型后，T6 的 `persist_node` 调用需兼容。
   规约：两卡**先对齐模型字段名**，T6 的调用点写成**关键字参数**（与模型字段同名），
   T6 只把 status 取值改为枚举内的 `"done"`；**T6 不得改 `java_callback.py`**。
   若发现不兼容且无法在不改对方文件的前提下解决，走各自【上报条件】。

3. **`app/schemas/internal.py`**：§1.2 未显式列出；`P1落地设计.md` §7.2 明说
   「属 `AG-PY-CORE`，T6 执行」→ 归 **T6**，且**仅限** `AgentConfig.api_key`。

4. **`app/schemas/callback.py`**：§1.2 未显式列出；按语义（回调模型）归 **`AG-PY-STATE`（T7）**。

5. **`doc/电子规划/p1/wave2-报告/` 目录**：四卡共同新建，**各写各的报告文件**，互不覆盖。
   该目录归 `AG-ARCH`（§1.2 的 `doc/电子规划/p*/`），但各卡仅新增自己的一份报告，不构成越界。

6. **`tests/**` 归属说明**：§1.2 把 `ai-python/tests/**`、`backend-java/src/test/**` 划给
   `AG-QA`。Wave 2 沿用 **Wave 1 的既有惯例**（各卡自建对应单测，见 `wave1-报告/`）：
   T6 写 `test_orchestrator.py`、T7 写 3 个测试文件、T9 写 callback 测试，
   均**只新增自己那份**，不修改他人测试文件；`AG-QA`（T10）在 Wave 3 做端到端验收。

**推荐派发顺序**：

```
Wave 2 四张卡【可并行】（【可写路径】互不重叠，见上表）：
第 1 步（并行）  T6(AG-PY-CORE)   T7(AG-PY-STATE)   T8(AG-WEB)   T9(AG-JAVA)
                    └─ 依赖均已满足：T6←T1+T2+T3+T4；T7←T4+G0-3；T8←T2+G0-3；T9←T4
                    └─ T6 与 T7 的交叉点（state.py / 回调签名）按「需要注意的重叠 #1/#2」约定
                    └─ T9（Java）只依赖 T4，可与其余三卡完全并行，不受 Python 侧影响
```

即：**四张卡可一次性全部投喂**；仅需 T6/T7 的负责人就 `state.py` 结构与回调签名先行口头对齐。

## 附录 C：Wave 2 完成后的下一步

Wave 2 出口全绿后，派发 Wave 3（见 `doc/多Agent执行计划.md` §3.3）：

| 卡 | 角色 | 内容 | 依赖 |
|---|---|---|---|
| T10 | `AG-QA` | 双重验收标准端到端测试：**标准一 语音问答闭环**（按键→ASR→单 Agent→TTS）+ **标准二 本地文件读写**（`file_search` 搜到真实文件、`file_read` 读出 PDF/DOCX/XLSX/TXT、`file_write` 写入 `output/` 并经回调登记 `outputs`），外加安全用例（系统目录被拦、`../` 穿越被拦、Windows 大小写变体被拦、`code_exec`/`shell_exec` 返回 40301「P2 阶段开放」、伪造 JWT 被拒）；输出可复跑的 `scripts/verify-p1.ps1` | T6+T7+T8+T9 |
| T11 | `AG-WEB` | `Agents.vue` / `Tasks.vue` / `Dashboard.vue` 接真实数据（**可选**，时间紧张可顺延 P2；但 ADR §10 提示 A 是关键路径，建议做掉） | T4 |

> **T10 是 P1 达标的最终门禁**：ADR §9.4 的双重标准**两项都达标才算 P1 通过**。
> T10 不通过则回退到对应卡整改，**不得下调验收标准**。
>
> Wave 3 的提示词尚未编写。需要时按本文同样的七段式体例补写。

---

*Verbot 项目组 · 2026-10-06 · 本文档为 L2，随 Wave 2 执行结果更新*