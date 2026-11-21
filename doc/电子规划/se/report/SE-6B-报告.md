# SE-6B 执行报告 · clarify 后端（评估器 + 挂起节点 + 三层记忆回写 + Java endpoint）

- 任务卡：`doc/电子规划/se/cards/SE-6B-CLARIFY-BE.md`（Wave3 · BE）
- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P7 / §2 所有权 / §3 全局硬约束；`contracts/ws/events.md` §5.3；
  `contracts/openapi/java-api.yaml` + `python-internal.yaml` `/tasks/{task_id}/clarify`；
  `doc/架构决策记录.md` D58（§16.8）/ D56；`ai-python/app/core/memory.py` §5/§6
- 相位职责：**本卡只新建模块 + 单测**；`orchestrator.py` 图接线 = 主控 G3（本报告 §5 交 hook 规格）
- 真后端 E2E / 真机续跑：**本卡不做、不冒充**（主控 G3，需授权重启 Python/Java）

---

## 0. 现场快照

### 0.1 开工快照（task 开始时现采）

```
$ git rev-parse --short HEAD
d55f7dd
$ git status --short
（空 —— 工作区干净，Wave2 已提交）
```

### 0.2 收尾快照（本报告落盘时现采）

```
$ git status --short
 M backend-java/src/main/java/com/verbot/task/controller/TaskController.java
 M frontend/src/components.d.ts
?? ai-python/app/core/clarify.py
?? ai-python/app/core/clarify_evaluator.py
?? ai-python/tests/test_clarify.py
?? ai-python/tests/test_clarify_evaluator.py
?? backend-java/src/main/java/com/verbot/task/dto/request/ClarifyResumeRequest.java
?? backend-java/src/main/java/com/verbot/task/dto/response/ClarifyResumeData.java
?? backend-java/src/main/java/com/verbot/task/service/ClarifyPythonClient.java
?? backend-java/src/main/java/com/verbot/task/service/HttpClarifyPythonClient.java
?? backend-java/src/main/java/com/verbot/task/service/TaskClarifyService.java
?? backend-java/src/test/java/com/verbot/task/controller/TaskClarifyControllerTest.java
?? backend-java/src/test/java/com/verbot/task/service/TaskClarifyServiceTest.java
?? doc/电子规划/se/report/SE-6B-报告.md
?? doc/电子规划/se/report/SE-6F-报告.md
?? doc/电子规划/se/report/SE-7F-报告.md
?? frontend/src/api/clarify.ts
?? frontend/src/api/steer.ts
?? frontend/src/components/workbench/ClarifyCard.vue
?? frontend/src/components/workbench/QueueBar.vue
?? frontend/src/stores/clarify.ts
?? frontend/src/stores/messageQueue.ts
?? frontend/src/styles/queue.css
?? frontend/src/utils/clarifyResume.ts
?? frontend/src/utils/steerBridge.ts
?? frontend/tests/se6f-clarify-card.spec.ts
?? frontend/tests/se6f-clarify-resume.spec.ts
?? frontend/tests/se7f-message-queue.spec.ts
?? frontend/tests/se7f-queue-bar.spec.ts
?? frontend/tests/se7f-steer-bridge.spec.ts
```

> **并行泳道归属说明**：上面 `frontend/**`、`M frontend/src/components.d.ts`、
> `SE-6F-报告.md`、`SE-7F-报告.md` 均属**并行泳道 SE-6F / SE-7F**（同工作区同时写），
> **不是本卡产出**；本卡一个字节都没碰前端。下面 §6 有逐项白名单自查。

---

## 1. 交付物清单（白名单逐条对照）

| 白名单路径 | 本卡产出 | 类型 |
|---|---|---|
| `ai-python/app/core/clarify_evaluator.py` | 评估器纯函数（零 IO / 零 LLM） | 新建 |
| `ai-python/app/core/clarify.py` | clarify 挂起节点 + resume 解析 + 三层回写 + `MAX_CLARIFY_ROUNDS` | 新建 |
| `ai-python/tests/test_clarify_evaluator.py` | 纯函数单测 23 例 | 新建 |
| `ai-python/tests/test_clarify.py` | 节点/续跑 mock 单测 15 例 | 新建 |
| `backend-java/.../task/controller/TaskController.java` | **仅新增** `POST /{task_id}/clarify` + 双参构造（1 参构造保留、行为不变） | 改（additive） |
| `backend-java/.../task/service/ClarifyPythonClient.java` | Java→Python 转发接口（含 `ClarifyPayload` record） | 新建 |
| `backend-java/.../task/service/HttpClarifyPythonClient.java` | RestClient 实现 + 上游状态→冻结码映射 | 新建 |
| `backend-java/.../task/service/TaskClarifyService.java` | 归属校验 + 原样转发 | 新建 |
| `backend-java/.../task/dto/request/ClarifyResumeRequest.java` | 续跑请求 DTO | 新建 |
| `backend-java/.../task/dto/response/ClarifyResumeData.java` | 续跑响应 DTO（`ok/cardVersion/newIntents`） | 新建 |
| `backend-java/src/test/java/com/verbot/task/service/TaskClarifyServiceTest.java` | Mockito 单测 9 例（含 wire 命名 snake_case 断言 2 例） | 新建 |
| `backend-java/src/test/java/com/verbot/task/controller/TaskClarifyControllerTest.java` | 路由/透传单测 3 例 | 新建 |
| `doc/电子规划/se/report/SE-6B-报告.md` | 本报告（含 orchestrator hook 规格） | 新建 |

**`TaskController.java` 的改动边界**（`git diff` 关键片段，全部为新增；既有端点一行未动）：

```diff
+import com.verbot.task.dto.request.ClarifyResumeRequest;
+import com.verbot.task.dto.response.ClarifyResumeData;
+import com.verbot.task.service.TaskClarifyService;
+import org.springframework.beans.factory.annotation.Autowired;
...
+    private final TaskClarifyService taskClarifyService;
+
     public TaskController(TaskService taskService) {
+        this(taskService, null);
+    }
+
+    @Autowired
+    public TaskController(TaskService taskService, TaskClarifyService taskClarifyService) {
         this.taskService = taskService;
+        this.taskClarifyService = taskClarifyService;
     }
...
+    @PostMapping("/{task_id}/clarify")
+    public ApiResponse<ClarifyResumeData> clarify(@PathVariable("task_id") long taskId,
+                                                  @Valid @RequestBody ClarifyResumeRequest request) {
+        if (taskClarifyService == null) {
+            throw new BusinessException(ResultCode.INTERNAL_ERROR, "澄清服务未装配");
+        }
+        return ApiResponse.ok(taskClarifyService.submitClarify(taskId, request));
+    }
```

> **与 SE-7B 声明的同一文件**：按派发说明，SE-7B 在本卡收口后才派发；本卡对该文件只做上述
> **纯增量**，未动既有端点/枚举/字段，SE-7B 后续合并不冲突。

---

## 2. 动作落地（按符号，不按行号）

### 2.1 动作 1 · `clarify_evaluator.py`（纯函数零 IO 零 LLM）

| 符号 | 作用 |
|---|---|
| `detectDefects(draft, criteria)` | 对照判据检缺口：`missing` / `empty` / `ambiguous`（随便/都行/any…）/ `invalid`（`kind` 校验：`absolute_path` / `file_path` / `dir_path` / `int`+`min/max` / `enum` / `regex`） |
| `toGaps(defects, criteria=None)` | 缺陷按槽位归约，每 gap 必带 `{slot, why_needed, blocks_what}`（另带 `blocking/askable/options/keywords/safe_default/default_if_skipped/reusable/...`） |
| `routeGaps(gaps, {tools, memory, defaults})` | 四路优先级判定；**记忆命中在 ASK_USER 之前**，命中即 `SAFE_DEFAULT + source=match_memory`，并给出 `log` 文案（命中日志由节点落） |
| `buildQuestions(askUserGaps)` | 只取 blocking + `ASK_USER`，**≤3**，`{slot, question, options[], allowOther:true, defaultIfSkipped}`（键集与 events.md §5.3 冻结一致） |
| `needClarify(routes)` | 存在 blocking 的 `ASK_USER` → true；其余（工具/默认/记忆/无解）→ false |
| `evaluate(draft, criteria, context=None)` | 总入口，返回**严格四键** `{defects, routes, questions, needClarify}` |
| `normalizeOther(otherText, slots)` | 「其他补充」归一化 → `{slot_patch, new_intents, clauses}`；恒满足 `len(slot_patch)+len(new_intents)==clauses`（**不发散、不丢弃**） |
| `shouldEscalateToKnowledge(fact, criterion)` | 升级判据「下次能否省一个问题」：仅用户明确回答 / 非一次性（本次、临时、日期形）/ 非含糊 / 判据未标 `reusable=False` → 升 knowledge 层 |

**两档默认的语义**（契约 `defaultIfSkipped` 的落地口径）：

- `safe_default` —— **安全默认**：直接 `SAFE_DEFAULT` 路由，**根本不问**（卡里仍记 `defaultIfSkipped`）；
- `default_if_skipped` —— **软默认**：仍然问（问题里带 `defaultIfSkipped`），用户点「跳过」时按它降级（V-7）。

### 2.2 动作 2 · `clarify.py`（挂起 + resume，复用既有基座）

| 符号 | 作用 |
|---|---|
| `MAX_CLARIFY_ROUNDS = 2` | 轮数上限；达上限**强制降级交付**并列出未确认项（V-9） |
| `clarify_node(state, *, criteria=None, draft=None, context=None, deps=None)` | 挂起节点：评估 → 发卡（`_emit_conversation_message` + `metadata.clarify`）→ 置 `waiting_input`（非阻塞）→ `interrupt(card)`；续跑后解析补丁/其他补充/跳过 → 重新评估（≤2 轮）→ 三层回写 → 返回状态增量 |
| `parse_clarify_resume(decision, card, strict=False)` | 解析 `{resumeToken, slotPatch, otherText, skip}`；兼容 `bool`/`None`；token 不一致 `strict=True` 抛 409，节点内只 WARN（不丢用户补丁） |
| `resume_clarify(*, task_id, resume_token, session_id=None, slot_patch=None, other_text=None, skip=False, deps=None)` | HTTP 入口：读上下文 → **Redis SETNX 幂等** → 版本 +1 → 归一化 otherText（newIntents 回传 Java 开新轮）→ 后台 `Command(resume=...)` 续跑 |
| `remember_clarify_context` / `read_clarify_context` | 挂起上下文 `clarify:ctx:{task_id}`（TTL 7d，版本**只增不减**）—— 对齐面包屑语义，进程重启仍可校验 token 并续跑 |
| `apply_three_layer_writeback(...)` | log/info/knowledge 三层回写（见 §2.4） |
| `_task_thread_id(context)` | **直接调用** `orchestrator._task_thread_id(...)`，主图=`session_id`、worker=`{session_id}:{task_id}`（不自造规则） |
| `_resume_graph` / `_default_schedule_resume` | `orchestrator._get_task_graph()` 单例 + `Command(resume=...)` 同 thread；`asyncio.create_task` 后台续跑（HTTP 立即返回） |
| `ClarifyDeps` | 全部副作用注入点（emit/interrupt/redis/memory_lookup/write_agent_memory/report_global_memory/schedule_resume/notify_parked），单测全 fake |

**复用而非重造**（逐条对应卡面 §0）：
- 挂起：`langgraph.types.interrupt`（与 `await_confirmation_node` 同机制）；
- 续跑：`Command(resume=...)` + `orchestrator._task_thread_id` 同一 thread_id + `orchestrator._get_task_graph()` 同一 compiled graph；
- 跨重启：Redis 上下文 7 天 TTL（同 `_remember_ctx_breadcrumb` 语义）；
- 下发：`orchestrator._emit_conversation_message`（**零新 WS 事件**）。

**幂等键（D58 §六，写读均 Python）**：
```
clarify:resume:{resume_token}   SETNX + TTL 7d   → 同 token 第二次返回首次结果、不重复续跑
clarify:card:{task_id}:{round}  SETNX + TTL 7d   → interrupt 重放时抑制重复发卡
clarify:ctx:{task_id}           SET    + TTL 7d  → 挂起上下文（card/version/criteria/run_id）
```
`resumeToken` **确定性生成**（`clr-{task_id}-r{round}-{sha1(session|task|round)[:16]}`）：
LangGraph 续跑会**重放节点开头**，token 必须跨重放/重启恒等，否则用户手里的卡与幂等键漂移。

**非阻塞**：挂起时经 `notify_parked` 置 `waiting_input`（Agent 状态 + Java `report_task_status`），
composer 不锁；澄清卡与会话输入并行可用（与 SE-7F 协同，见 §5.4 的 `/input` 守卫建议）。

### 2.3 动作 3 · Java endpoint（additive）

```
POST /api/v1/tasks/{task_id}/clarify
  body  {resume_token, slot_patch?, other_text?, skip?}   → ClarifyResumeRequest（camelCase 内部，Jackson 全局 snake_case）
  data  {ok, card_version, new_intents?}                  → ClarifyResumeData
  → TaskClarifyService：归属校验（40401）→ 原样转发 python-internal `POST /api/v1/tasks/{id}/clarify`
     （session_id 从 tasks.session_id 回填，历史任务空串 → Python 按 legacy 拼 thread_id）
```
- **幂等/状态冲突**：Java 只转发（D58：幂等键写读均 Python）；上游 HTTP 409 → 业务码 **40901**（HTTP 409）、
  404 → 40401、400 → 40001、其余 → 50001（**沿用既有族，未新增码值**）。
- 既有 `/confirm`、`/input`、`/permission` 语义与代码**零改动**。
- **wire 命名**由单测钉死：转发体 `resume_token/session_id/slot_patch/other_text/skip`、
  响应体 `ok/card_version/new_intents`（`payloadSerializesSnakeCase` / `responseDataSerializesSnakeCase`）。

### 2.4 动作 4 · 三层记忆回写（遵守 memory.py §5 边界）

| 层 | 承载 | 谁写 | 实现符号 |
|---|---|---|---|
| log | Q&A **完整原文** → `conversation_logs` | **Java**（Python 只下发 `conversation_message` + system_logs 留痕） | `_compose_qa_text` + `_emit` |
| info | 本次澄清确定的事实 → `agent_memories` | **Python 直写**（`memory.write_agent_memory`，`category/confidence/expiry_type` 取冻结枚举） | `apply_three_layer_writeback` 的 info 分支 |
| knowledge | 跨会话稳定知识 → `global_memories` | **仅 Java**（Python 经 `POST /api/v1/callback/memories`） | info 分支 → `java_callback.report_memory` |

- 升级判据「**下次能否省一个问题**」：`shouldEscalateToKnowledge`（纯规则，见 §2.1）。
- 去重：`_default_memory_lookup` 先查私有（`memory.search_agent_memories`）再查共享
  （`memory.search_global_memories`），命中 → 复用且**不追问**，命中日志：
  `clarify 记忆命中：slot=… 层=… memory_id=… → 复用既有事实，不再追问`。
- 任一层失败 **fail-soft**（只记日志，不阻断任务）。

---

## 3. 验收 V-1~V-11（逐项贴证据）

### V-1 全工具可解 → 无卡（真值 + 单测）

```
$ py -3.14 -X utf8 -c "... ev.evaluate({}, crit, {'tools': {...}}) ..."
== V-1 tools
 routes = [('target_dir', 'TOOL_RESOLVABLE', None), ('output_format', 'TOOL_RESOLVABLE', None), ('page_size', 'TOOL_RESOLVABLE', None)]
 needClarify = False  questions = []
== V-1 defaults
 routes = [('target_dir', 'SAFE_DEFAULT', 'default'), ('output_format', 'SAFE_DEFAULT', 'default'), ('page_size', 'SAFE_DEFAULT', 'default')]
 needClarify = False  questions = []
```
单测：`test_all_resolvable_by_tools_needs_no_clarify`、`test_safe_default_needs_no_clarify_and_records_default`、
`test_node_emits_no_card_when_gaps_resolvable_by_tools`（节点级：`interrupts == [] and emitted == []`）。

### V-2 记忆命中 → 不重复问（命中日志 + 单测）

```
== V-2 memory
 routes = [('target_dir', 'SAFE_DEFAULT', 'match_memory'), ('output_format', 'ASK_USER', None), ('page_size', 'ASK_USER', None)]
 needClarify = True  questions = [('output_format', True), ('page_size', True)]
 hit log = clarify 记忆命中：slot=target_dir 层=agent_memories memory_id=88 → 复用既有事实，不再追问
```
单测：`test_memory_hit_reuses_fact_instead_of_asking`（断言 `route=SAFE_DEFAULT / source=match_memory /
default_if_skipped=D:/work/reports / log 原文`）、`test_memory_hit_wins_over_soft_default`、
`test_node_memory_hit_avoids_question_and_logs_hit`（caplog 断言真实日志行）。

### V-3 questions ≤3 / allowOther 全 true / 只 blocking（单测）

`test_questions_capped_at_three_and_only_blocking`：
- 5 个 blocking + 1 个非 blocking → `len(questions)==3`（`MAX_CLARIFY_QUESTIONS==3`）
- 槽位恰为 `blocking_0/1/2`（非 blocking 永不被问）
- `all(q["allowOther"] is True)`
- 键集恰为 `{slot, question, options, allowOther, defaultIfSkipped}`

### V-4 四路优先级（真值 + 单测）

```
== V-4 mixed: routes = [('target_dir', 'ASK_USER'), ('output_format', 'SAFE_DEFAULT'), ('page_size', 'TOOL_RESOLVABLE')]  needClarify = True
```
`test_four_route_priority`：4 个 gap 一次判定出
`[TOOL_RESOLVABLE, SAFE_DEFAULT, ASK_USER, UNRESOLVABLE]`；`s_tool` 同时具备工具与默认 → 仍走 **TOOL**；
`test_tool_beats_task_permission_ask`：`askable=True` + 有工具 → 不问人。

### V-5 resumeToken 幂等（mock 单测；真后端 G3）

`test_resume_token_idempotent_three_times`：
```
results[0] == results[1] == results[2] == {"ok": True, "cardVersion": 1}
len(harness.scheduled) == 1        # 只续跑一次
harness.redis.set_nx_calls == 3    # 三次都尝试 SETNX
harness.redis.nx_claims == 1       # 只成功占位一次
context["version"] == 1 ; context["card"]["status"] == "resolved"
```
另有 `test_resume_token_mismatch_is_conflict`（40901/409，未调度续跑）、
`test_resume_without_context_is_conflict`（40901/409）。
Java 侧：`TaskClarifyServiceTest.submitClarify_sameTokenForwardsTwice`（同 token 两次 → 卡片版本仍 1，Java 只转发、幂等在 Python）。

### V-6 挂起续跑复用（节点单测 + hook 规格）

`test_node_parks_with_card_metadata_and_breadcrumb`：
```
journal[:2] == ["emit", "interrupt"]          # 先发卡后挂起
card["status"]=="awaiting_input" card["round"]==1 card["allowOther"] is True
card["resumeToken"].startswith("clr-12-r1-")
set(card) <= FROZEN_CARD_KEYS                  # 只用 SE-0 冻结键
emitted[0]["metadata"] == {"clarify": card}
harness.parked == 1                            # waiting_input（非阻塞）
redis["clarify:ctx:12"]["card"]["resumeToken"] == card["resumeToken"]
CLARIFY_TTL_SECONDS == 7*24*3600
```
`test_resume_thread_id_reuses_orchestrator_rule`：主图 `sess-1`、worker `sess-1:12`、legacy `legacy:1:3:12`
—— 全部与 `orchestrator._task_thread_id(...)` 的返回值**逐字相等**（同 thread 续跑）。
接线细节见 §5（节点名/插入点/条件边/resume 路由/breadcrumb 字段/diff 草案）。

### V-7 skip → 默认 + assumptionNote（单测）

`test_node_skip_uses_default_and_records_assumption`：
```
interrupts[0]["questions"][0]["defaultIfSkipped"] == "Markdown"
out["clarify_answers"] == {"output_format": "Markdown"}
out["clarify_assumptions"] 含 "已跳过澄清"
emitted[-1]["content"] 含 "假设"；emitted[-1]["metadata"]["clarify"]["status"] == "resolved"
emitted[-1]["metadata"]["clarify"]["assumptionNote"] 存在
writes == 1 ； reports == []        # 默认值不是稳定知识 → 只进 info 层
```

### V-8 newIntents 新轮（单测 + 真值，禁静默丢弃）

```
== V-8 normalizeOther = {"slot_patch": {"output_format": "Markdown"}, "new_intents": ["另外加一份周报"], "clauses": 2}
```
`test_node_other_text_maps_slot_and_appends_new_intent`：
`answers == {"output_format": "Markdown"}`、`clarify_new_intents == ["另外帮我顺便检查依赖更新"]`、
时间线出现 `已新增需求：…` 一条（`metadata is None`，不是澄清卡）。
`test_normalize_other_maps_slot_and_keeps_unmapped_intents`：`len(slot_patch)+len(new_intents)==clauses`。
`resume_clarify` 层：`test_resume_other_text_returns_new_intents`（回传 `newIntents` 给 Java 开新轮）。

### V-9 2 轮降级（单测）

`test_two_rounds_then_force_degrade`：
```
MAX_CLARIFY_ROUNDS == 2
[card["round"] for card in interrupts] == [1, 2]     # 绝无第 3 轮
len(interrupts) == 2
out["clarify_degraded"] is True
assumptions 含 "上限" + "未确认项"
emitted 含 "降级交付"
```

### V-10 三层回写边界（单测 + 边界自查）

`test_three_layer_writeback_routes_by_tier`：
```
log:        emitted[0]["content"] 含 "澄清记录（完整原文）" + 两个值；metadata.clarify.status == "resolved"
knowledge:  reports == 1 条；category ∈ {preference, personal_info, habit, special_memory}
            tiers["knowledge"][0]["via"] == "java_callback:/api/v1/callback/memories"
info:       writes == 1；category=task_preference / source=ai_auto / confidence=medium / expiry_type=temporary
```
`test_should_escalate_to_knowledge`（8 组参数化：user→True；default/skip→False；reusable=False→False；
「随便」→False；「本次先做 3 页」→False；「2026-12-01」→False；空值→False）。
`test_writeback_fail_soft_does_not_raise`：三层全抛异常也不上抛、结果为空。
`test_clarify_module_has_no_direct_global_memories_write`：源码扫描无
`insert/update/delete … global_memories`、无 `write_global_memory`。

**边界自查（逐条）**：
- Python 直写的表只有 `agent_memories`（+既有 `write_agent_memory` 内部同步的 `memory_vectors`）—— 与 memory.py §5 权限矩阵一致；
- `global_memories` 仅经 `java_callback.report_memory` → `POST /api/v1/callback/memories`（Java 写）；
- 业务表（`conversation_logs` / `tasks`）**零直写**：log 层只 `_emit_conversation_message`，Java 落库；
- 无任何新增 SQL / mapper / 表结构改动。

### V-11 零 LLM + 门禁

- 评估器：`clarify_evaluator.py` 只 import `re` + `collections.abc` + `typing`，**零 IO / 零模型 / 零日志**（`log` 文案由纯函数返回、由节点落）；
- `clarify.py` 无任何 LLM 调用与外部 HTTP 客户端，实测 grep：

```
$ grep -inE "chat_model|ChatOpenAI|llm|invoke|requests|httpx" ai-python/app/core/clarify*.py
clarify_evaluator.py:19:1. **纯函数：零 IO、零 LLM、零全局状态** …（docstring）
clarify_evaluator.py:642:    规则（纯规则，零 LLM）：…（docstring）
clarify.py:1040:    return await graph.ainvoke(Command(resume=dict(decision)), config=config)   # LangGraph 续跑，非 LLM
$ grep -nE "INSERT|UPDATE |DELETE |_execute\(|SELECT " ai-python/app/core/clarify*.py
（无命中 —— 零 SQL / 零业务表直写）
```
- pytest 定向 38 passed / 全量见 §4；mvn 全量见 §4；工作区相对开工快照**只多白名单**（§0.2 / §6）。

---

## 4. 门禁原始输出

### 4.1 pytest 定向

```
$ cd ai-python
$ py -3.14 -m pytest tests/test_clarify_evaluator.py tests/test_clarify.py -q
........................................................................ [100%]
38 passed, 13 warnings in 0.23s
PYTARGET_EXIT=0
```

### 4.2 pytest 全量

```
（见 §4.2.1 的一次运行中断披露 + §4.2.2 串行复跑结果）
```

#### 4.2.1 一次运行中断（环境性，已披露原始栈）

与 mvn 全量并发跑时，pytest 在 **20%** 处 `Windows fatal exception: access violation`，
崩溃点位于**既有** `app/core/effects.py`（`_claim_due_sync` / `_close_sync`，TestClient lifespan 关闭线程）：

```
.....Windows fatal exception: access violation
Current thread 0x00016b78 [asyncio_0] (most recent call first):
  File "C:\Users\Lenovo\Desktop\Verbot\ai-python\app\core\effects.py", line 376 in _claim_due_sync
...
Thread 0x00015744 [asyncio-portal-...] (most recent call first):
  File "C:\Users\Lenovo\Desktop\Verbot\ai-python\app\core\effects.py", line 291 in _close_sync
  File "C:\Users\Lenovo\Desktop\Verbot\ai-python\app\app\main.py", line 210 in _shutdown_resources
PYFULL_EXIT=139
```

- 与 clarify 代码**无交集**（崩溃线程只触 `effects.py` 的 sqlite 关闭/领取路径）；
- 同一命令在**串行**（不与 mvn 并行）下复跑结果为 §4.2.2；
- 按派发说明「不要反复重跑到绿」，此处只做一次串行复跑并如实披露，交主控复核。

#### 4.2.2 串行复跑（**最终态代码**，无并发进程）

```
$ py -3.14 -m pytest -q
1043 passed, 33 skipped, 21 warnings in 35.50s
PYFULL_EXIT=0
```
（`passed=1043 / skipped=33 / failed=0`、退出码 0；其中本卡新增 38 例。
`test_wake.py` 的已知 timing flake 本次**未出现**，按派发说明**未修**。）

> 说明：开工只采了 `git status` 快照，**改动前未单独跑全量 pytest 基线**；
> 按新增 38 例推算改动前约为 1005 passed / 33 skipped。既有模块零改动（`git status` 可证），
> 故全量差异只可能来自新增的两个测试文件。

### 4.3 mvn 全量

基线（本卡改动**之前**，同环境现跑）：

```
$ cd backend-java && "D:/apache-maven-3.9.16/bin/mvn.cmd" -q test
MVN_BASELINE_EXIT=0
surefire 汇总：tests=403 failures=0 errors=0 skipped=0 files=47
```

本卡改动后（**最终态**，`../.run/logs/se6b-mvn.log`，运行窗口 13:13:56–13:14:20）：

```
$ "D:/apache-maven-3.9.16/bin/mvn.cmd" -q test > ../.run/logs/se6b-mvn.log 2>&1; echo MVN_EXIT=$?
MVN_EXIT=0
surefire 汇总（target/surefire-reports/*.txt）：tests=415 failures=0 errors=0 skipped=0 files=49
```

新增 12 例（403 → 415，零失败/零错误/零跳过）：

```
Test set: com.verbot.task.service.TaskClarifyServiceTest
Tests run: 9, Failures: 0, Errors: 0, Skipped: 0
Test set: com.verbot.task.controller.TaskClarifyControllerTest
Tests run: 3, Failures: 0, Errors: 0, Skipped: 0
```

> 全量曾在基线运行时出现一次 `TaskWatchdog` 的 ERROR 日志（既有用例的预期分支，非失败），
> surefire 汇总 0 失败；无端口/DB 重复键类并发失败，按派发说明未反复重跑。

---

## 5. 动作 5 · orchestrator hook 规格（主控 G3 据此接线，本卡不改 orchestrator）

### 5.1 节点名与签名

```python
# ai-python/app/core/clarify.py（已交付）
async def clarify_node(
    state: TaskGraphState,          # 只吃状态；下列 kwargs 均有默认值，图内调用只传 state
    *, criteria=None, draft=None, context=None, deps: ClarifyDeps | None = None,
) -> dict[str, Any]
```

**节点名**：`"clarify"`（建议）。**返回值**（LangGraph 只保留 TypedDict 已声明的键，必须同时改 `TaskGraphState`）：

| 返回键 | 类型 | 含义 |
|---|---|---|
| `clarify_need` | bool | 恒为 `False`（条件边据此放行到后续节点） |
| `clarify_round` | int | 已用澄清轮数（后续运行据此继续计数，永不 > 2） |
| `clarify_answers` | dict | `{slot: value}`（含补丁/默认/其他补充映射结果） |
| `clarify_new_intents` | list[str] | 「其他补充」里不可映射的新意图（Java 开新轮落库） |
| `clarify_assumptions` | list[str] | 跳过/降级的 assumptionNote 明细 |
| `clarify_degraded` | bool | 是否触发 2 轮强制降级 |
| `clarify_questions` | list[dict] | 本轮实际问过的问题（观测用） |
| `clarify_routes` | list[dict] | 最终四路路由结果（观测用） |
| `clarify_memory` | dict | 三层回写结果 `{log, info, knowledge}`（观测用） |

**输入（state 键，G3 需一并声明到 `TaskGraphState`）**：

| 输入键 | 谁填 | 说明 |
|---|---|---|
| `clarify_criteria` | 建议在 `classify_intent_node` 末尾或 `submit_task` 初始 state 填 | 判据列表（结构见 `clarify_evaluator` 模块 docstring）。**为空 = 不做澄清**（节点直通，零副作用） |
| `clarify_draft` | 同上 | `{slot: value}` 草稿（可由 `input_text` / `workspace_path` / `plan_steps` 派生） |
| `clarify_context` | 可选 | `{tools: {slot: 工具名}, defaults: {slot: 值}, memory: {slot: 命中}}` |
| `clarify_round` / `clarify_answers` / `clarify_new_intents` / `clarify_assumptions` | 本节点回填 | 轮次与已答槽位（跨运行累积） |

**判据来源建议**（零 LLM，不许为判定加模型调用）：`clarify_draft` 直接取
`{"target": input_text, "workspace_path": workspace_path}`；`clarify_criteria` 用**静态最小集**，例如
`[{"slot": "workspace_path", "label": "工作区路径", "kind": "absolute_path", "blocks": ["execute"]}]`
再加按需的 `output_format`（`enum` + `options`）——是否默认启用由主控裁决（本卡不替用户定业务判据）。

### 5.2 插入点与条件边（`build_worker_graph` diff 草案）

**推荐接法**：clarify 插在「计划生成之后、计划确认之前」，并在 goal 模式也走一次（评估器与模式无关）。

```diff
--- a/ai-python/app/core/orchestrator.py
+++ b/ai-python/app/core/orchestrator.py
@@
-from app.core import ...
+from app.core.clarify import clarify_node   # ← 放在既有 import 区（无循环依赖：clarify 只在函数内 import orchestrator）
@@ def build_worker_graph(...)
     graph.add_node("await_confirmation", await_confirmation_node)
+    graph.add_node("clarify", clarify_node)
     graph.add_node("execute", execute_node)
@@
     graph.add_conditional_edges(
         "classify_intent",
         _route_after_intent,
         {
             "plan": "plan",
-            "execute": "execute",
+            "execute": "clarify",          # goal 模式也先过澄清评估（判据为空则直通）
         },
     )
-    graph.add_edge("plan", "await_confirmation")
+    graph.add_edge("plan", "clarify")      # plan 模式：计划 → 澄清 → 确认
+    # clarify 之后按模式分流（复用既有 _route_after_intent，不新增函数）
+    graph.add_conditional_edges(
+        "clarify",
+        _route_after_intent,
+        {"plan": "await_confirmation", "execute": "execute"},
+    )
     graph.add_edge("await_confirmation", "execute")
```

- **interrupt 语义**：`clarify_node` 内部 `interrupt(card)`（与 `await_confirmation_node` 同一机制，checkpointer 按
  `thread_id` 持久化）；plan 模式下会出现「先澄清再确认」两个挂起点，各自独立续跑。
- **不想改 goal 模式时的最小接法**：只做 `graph.add_edge("plan", "clarify")` + `graph.add_conditional_edges("clarify", …)`，
  `classify_intent` 的 `"execute"` 保持 `"execute"`（则澄清仅在 plan 模式生效）。
- **不建议**：把 clarify 放到 `execute` 之后（那时工具已开始动作，缺口已造成副作用）。

### 5.3 `TaskGraphState` 新增字段（LangGraph 会丢弃未声明键）

```python
    # ---- SE-6B clarify（D58）：评估器驱动的挂起类型 ----
    clarify_criteria: list[dict[str, Any]]
    clarify_draft: dict[str, Any]
    clarify_context: dict[str, Any]
    clarify_round: int
    clarify_answers: dict[str, Any]
    clarify_new_intents: list[str]
    clarify_assumptions: list[str]
    clarify_degraded: bool
    clarify_questions: list[dict[str, Any]]
    clarify_routes: list[dict[str, Any]]
    clarify_memory: dict[str, Any]
```

### 5.4 resume 入口路由：clarify vs plan 确认 vs tool_permission

| 挂起类型 | 续跑入口 | 现状 |
|---|---|---|
| plan 确认 | `POST /tasks/{id}/input` → `submit_user_input`（`ctx.waiting_confirmation==True`） | 既有，**不改** |
| tool_permission | `POST /tasks/{id}/permission` → `resolve_tool_permission` | 既有，**不改** |
| **clarify** | **新** `POST /tasks/{id}/clarify` → **`clarify.resume_clarify(...)`** | 本卡已交付 Python 函数；**HTTP 路由待 G3 接**（§5.7） |

**三者互斥的判定依据**：不靠猜 `interrupt` 载荷，而靠 **Redis 上下文**：
`clarify:ctx:{task_id}` 存在且 `status=="awaiting_input"` → 是 clarify 挂起；
`ctx.waiting_confirmation` 为真 → plan 确认；tool_permission 有独立的进程内 request_id 表且走独立端点。
因此**不需要改 `submit_user_input` 的路由逻辑**。

**建议的可选守卫**（防「澄清挂起时用户从会话输入框直接发消息」被 400 挡掉）：

```python
# orchestrator.submit_user_input 内，`if not ctx.waiting_confirmation:` **之前**插入
from app.core import clarify
clarify_ctx = await clarify.read_clarify_context(task_id)
if clarify_ctx and clarify_ctx.get("status") == clarify.STATUS_AWAITING_INPUT and not ctx.waiting_confirmation:
    # 会话输入当「其他补充」喂给澄清卡（非阻塞语义），而不是报 400
    return await clarify.resume_clarify(
        task_id=task_id,
        resume_token=clarify_ctx["card"]["resumeToken"],
        session_id=session_id,
        other_text=content,
    )
```
> 该守卫是**建议项**（会增加一次 Redis GET）；不做也不影响澄清卡主链路（卡片走 `/clarify`）。

**续跑心跳 / mandate 缺口（重要）**：`clarify._default_schedule_resume` 只做
`graph.ainvoke(Command(resume=…))`，**没有** `_resume_task_graph` 里的
`_assert_mandate_active` + `_start_run_heartbeat_for`（本卡不能改 orchestrator）。建议 G3 二选一：

```python
# 方案 A（推荐）：在 orchestrator 增一个薄包装，复用既有守卫
async def resume_task_graph_for_clarify(task_id: int, decision: dict) -> None:
    ctx = _running_tasks.get(task_id) or await _restore_ctx_breadcrumb(task_id)
    if ctx is None:
        raise ApiError(ErrorCode.NOT_FOUND, f"任务 {task_id} 不存在或已结束", http_status=404)
    await _resume_task_graph(ctx, decision=decision)

# 接线时注入：
# clarify.resume_clarify(..., deps=clarify.ClarifyDeps(
#     schedule_resume=lambda ctx, decision: asyncio.create_task(
#         orchestrator.resume_task_graph_for_clarify(int(ctx["task_id"]), decision))))
```
方案 B：接受当前最小实现（无心跳），由 Java watchdog 的 90s 判定兜底 —— 风险见 §7。

### 5.5 breadcrumb 扩展字段

本卡**不改** `orchestrator:ctx:{task_id}`（避免与 orchestrator 抢同一个 key / 读改写竞态），
而是写**兄弟键** `clarify:ctx:{task_id}`（同样 7 天 TTL），结构与建议合并进面包屑的字段完全一致：

```json
{
  "task_id": 12, "user_id": 1, "agent_id": 3, "session_id": "sess-1", "run_id": "run-1",
  "status": "awaiting_input|resolved",
  "version": 0,
  "card": {"cardId": "clarify-12-1", "round": 1, "slots": ["target_dir"],
           "questions": [{"slot": "target_dir", "question": "…", "options": [], "allowOther": true, "defaultIfSkipped": null}],
           "resumeToken": "clr-12-r1-<16hex>", "allowOther": true,
           "defaultIfSkipped": {}, "status": "awaiting_input"},
  "criteria": [{"slot": "target_dir", "...": "..."}]
}
```
**G3 若要合并进面包屑**：在 `_remember_ctx_breadcrumb` 的 payload 里加
`"clarify": (await read_clarify_context(ctx.task_id)) or None`，并在 `_restore_ctx_breadcrumb` 里
把它塞回 `TaskRunContext`（或在续跑前读兄弟键）。两者并存也安全（同源同版本）。

### 5.6 Python 内部 HTTP 路由（不在本卡白名单，G3 必做，否则 Java 转发 404）

```diff
--- a/ai-python/app/schemas/internal.py
+class TaskClarifyRequest(BaseModel):
+    """python-internal.yaml#TaskClarifyRequest（SE-0 / D58）。"""
+    model_config = ConfigDict(extra="ignore")
+    resume_token: str = Field(description="澄清卡 resumeToken（幂等键）")
+    session_id: str = Field(max_length=64, description="会话标识（D56，续跑复用同一 thread_id）")
+    slot_patch: Optional[dict[str, Any]] = Field(default=None, description="槽位补丁")
+    other_text: Optional[str] = Field(default=None, description="其他补充")
+    skip: bool = Field(default=False, description="跳过澄清")

--- a/ai-python/app/routers/internal.py
+@router.post(
+    "/tasks/{task_id}/clarify",
+    response_model=InternalResponse,
+    summary="转发澄清卡续跑给 Python（SE-6B / D58）",
+)
+async def submit_task_clarify(
+    payload: TaskClarifyRequest,
+    task_id: Annotated[int, Path(description="任务 ID")],
+) -> InternalResponse:
+    from app.core import clarify
+    data = await clarify.resume_clarify(
+        task_id=task_id,
+        resume_token=payload.resume_token,
+        session_id=payload.session_id,
+        slot_patch=payload.slot_patch,
+        other_text=payload.other_text,
+        skip=payload.skip,
+    )
+    return InternalResponse(data=data)
```

### 5.7 G3 接线检查清单

1. `TaskGraphState` 加 §5.3 的 11 个键；
2. `build_worker_graph` 按 §5.2 加节点/条件边；
3. `classify_intent_node`（或 `submit_task` 初始 state）填 `clarify_criteria` / `clarify_draft`；
4. `routers/internal.py` + `schemas/internal.py` 按 §5.6 加端点（否则 Java 转发打空）；
5. 续跑守卫按 §5.4 方案 A 包一层（heartbeat/mandate）；
6. `frontend` 侧 metadata.clarify 的消费由 SE-6F/主控负责（字段已与 SE-0 冻结一致，无偏差）；
7. 真后端 E2E：8 项（全工具可解无卡 / 记忆命中不重复问 / ≤3 问 allowOther / 其他输入开新轮 /
   同 token×3 幂等 / 挂起期间仍可发消息 / 跳过→默认+assumptionNote / 2 轮强制降级）。

---

## 6. 白名单自查 / 禁止项逐条自查

| 禁止项（卡 §2） | 自查结论 | 证据 |
|---|---|---|
| 改 `orchestrator.py` | **未改** | `git status` 无该文件 |
| 改 `memory.py` 既有逻辑 | **未改** | 只 import `write_agent_memory` / `AgentMemoryRecord` / `GLOBAL_MEMORY_CATEGORIES` |
| 改 contracts/** | **未改** | `git status` 无 contracts 变更 |
| 改其他卡文件 / 前端 | **未改** | `git status` 的 frontend/SE-6F/SE-7F 文件属并行泳道 |
| 重造挂起机制 | **未重造** | 复用 `langgraph.types.interrupt` + `Command(resume=)` + `orchestrator._task_thread_id` / `_get_task_graph` / `_emit_conversation_message` |
| 为 clarify 新增 LLM 调用 | **零 LLM** | `clarify_evaluator.py` 无模型/网络 import；`clarify.py` 无 LLM 调用 |
| Python 直写 global_memories / 业务表 | **没有** | knowledge 层只走 `java_callback.report_memory`；`test_clarify_module_has_no_direct_global_memories_write` |
| 新增 WS 事件 | **没有** | 只用既有 `conversation_message`（`_emit_conversation_message`） |
| 改 `metadata.clarify` 字段语义 | **没有** | `set(card) <= FROZEN_CARD_KEYS`（单测断言） |
| 改既有端点/枚举 | **没有** | 控制器仅新增 `/{task_id}/clarify`；`ResultCode`/`ErrorCode` 零改动 |
| 无限追问 | **没有** | `MAX_CLARIFY_ROUNDS=2` + 降级（V-9） |
| 静默丢弃 newIntents | **没有** | `new_intents` 全量回传 + 时间线「已新增需求：…」（V-8） |
| 新增第三方依赖 | **没有** | Python 只用 stdlib（`re`/`hashlib`/`json`/`asyncio`）；Java 只用既有 Spring/MyBatis-Plus |
| 起 mock 伪造真后端 | **没有** | 单测全为 in-process 假件；未起服务、未截图冒充 |
| 重启/kill 服务、起真壳 | **没有** | 全程未碰 :8000/:8082/真壳 |
| commit/push/stash/checkout/reset/clean | **没有** | 只读 `git status` / `git diff` |
| 读取/回显密钥、stage `.env` | **没有** | 未读取任何密钥；未 `git add` |
| 修 `test_wake.py` flake | **未修** | flake 本次未出现 |
| 引用 L3 归档 / 碰 PET 链 | **没有** | 无相关改动 |

---

## 7. 未闭合项与风险（交主控裁决 / G3 收口）

| # | 项 | 状态 | 影响 / 建议 |
|---|---|---|---|
| 1 | **orchestrator 图接线** | 未做（卡禁） | 本卡只交 §5 规格；不接线则 clarify 不会在真实任务里触发 |
| 2 | **Python 内部 `/tasks/{id}/clarify` 路由 + schema** | 未做（不在白名单） | 不接则 Java 转发 404 → 业务码 50001；§5.6 给出现成 diff |
| 3 | **续跑 heartbeat / mandate 重校验** | 缺口 | `clarify._default_schedule_resume` 无 `_assert_mandate_active` + `_start_run_heartbeat_for`；长续跑可能被 Java watchdog 判 restarted。建议 §5.4 方案 A |
| 4 | clarify 挂起期间 `/input` 语义 | 建议项 | 现 `/input` 在 `waiting_confirmation=False` 时 400；§5.4 给了「当 otherText 处理」的守卫，是否启用由主控裁决（影响 `/input` 既有语义边界） |
| 5 | 记忆去重的默认实现 | 生效但依赖 Chroma | `_default_memory_lookup` 走向量检索；Chroma 不可用时 fail-soft（去重失效但**不降级成关键词匹配**，与 memory.py 既有铁律一致）。单测用注入实现 |
| 6 | `_claim_once` Redis 故障 | fail-open | 幂等键写失败按首次处理（可用性优先），极端情况下可能重复续跑一次；如需严格幂等可改 fail-closed（会影响可用性，未擅自改） |
| 7 | `card_version` 计数归属 | 已约定 | 服务端 `clarify:ctx.version` 每次受理 +1 并作为 `card_version` 返回，前端映射到本地单调计数（D58「本地单调」语义不变） |
| 8 | 两档默认（`safe_default` / `default_if_skipped`） | 已在 §2.1 说明 | 若 SE-6F/契约希望「只有一个默认」，需主控对齐（本卡不擅自改判据字段语义） |
| 9 | pytest 全量一次 access violation | 环境性，已披露 | §4.2.1 原始栈；与 clarify 无交集；串行复跑绿 |
| 10 | 真后端 E2E / 真机续跑 / 幂等×3 真机 | **未做（本卡不做）** | 主控 G3（需授权重启 Python/Java） |

---

## 8. 附录 · 关键常量与键

```
MAX_CLARIFY_QUESTIONS = 3          # events.md §5.3 / D58：questions ≤ 3
MAX_CLARIFY_ROUNDS    = 2          # 卡面：2 轮后强制降级
CLARIFY_TTL_SECONDS   = 604800     # 7d，与 breadcrumb 对齐
clarify:resume:{resume_token}      # SETNX + TTL（幂等）
clarify:card:{task_id}:{round}     # SETNX + TTL（抑制 interrupt 重放重复发卡）
clarify:ctx:{task_id}              # SET + TTL（挂起上下文 / 版本计数）
cardId      = "clarify-{task_id}-{round}"（确定性）
resumeToken = "clr-{task_id}-r{round}-{sha1(session_id|task_id|round)[:16]}"（确定性，跨重放恒等）
409 冲突    = 40901（冻结码表复用，HTTP 409；不新增码值）
```