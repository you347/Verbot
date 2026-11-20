# SE-6B · 实现：clarify 评估器 + 挂起节点 + 三层记忆回写 + Java endpoint（Wave3 · BE）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P7 / §2 所有权 / §4 G3；用户 portfolio #6（8.1 澄清决策 Prompt + 8.2 工程）；**SE-0 动作 1/3/4（metadata.clarify + /clarify 端点 + Redis 幂等）+ D58 + D56**；`ai-python/app/core/memory.py` §5 边界铁律
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：评估器纯函数 + clarify 节点 + 记忆回写 + Java endpoint + 单测 + **orchestrator hook 规格** + `doc/电子规划/se/report/SE-6B-报告.md`
- 相位：Wave3 BE 泳道。**只新建模块 + 单测**；`orchestrator.py` 图接线由**主控 G3** 按本卡 hook 规格做。
- 技术栈：Python（FastAPI/LangGraph）+ Java（Spring Boot）；评估器**纯函数零 IO 零 LLM**；复用既有 interrupt/resume/breadcrumb；不新增依赖。

---

## 0. 前置事实（先读，读错白干一轮）

1. **挂起/续跑基座可复用（不重造）**：`orchestrator.py:489 await_confirmation_node` 用 `:503 interrupt()` 真正挂起（checkpointer 按 thread_id 持久化）；`:1496 _resume_task_graph` / `:1529 Command(resume=decision)` 同 thread_id 续跑；`:1690 submit_user_input` 是 waiting_input 续写入口；`:1769 _remember_ctx_breadcrumb` / `:1799 _restore_ctx_breadcrumb` Redis `orchestrator:ctx:{task_id}`（7 天 TTL）跨重启恢复。**clarify 复用此模式**，新增一个 clarify 挂起类型（与 plan 确认/tool_permission 并列）。
2. **D56 thread_id**：主图 `thread_id=session_id`，worker `{session_id}:{task_id}`。clarify 挂起在 worker 图，resume 同 thread。
3. **记忆边界铁律（memory.py §5/§6，关键）**：
   - Python **仅**可直写 `agent_memories`（私有长期）+ `memory_vectors`（向量元数据）。
   - `global_memories`（共享长期）**仅 Java 可写**，Python 须经 **`/api/v1/callback/memories`** 回调。
   - 业务表（conversation_logs/tasks 等）**只有 Java 能写**。
   ⇒ **三层回写必须遵守此边界**（见动作 4），Python 不得直写 global_memories/业务表。
4. **agent_memories 字段**（memory.py:17/131）：user_id/agent_id/category/content/source/confidence/expiry_type/acl + version（乐观锁 expected_version，M1 增量列）。category 枚举见 memory.py:56；confidence 枚举:82。
5. **ReAct 循环**：`execute_node:677` → `_call_llm_for_reply:2459`（百炼原生 tool calling，max_turns:2550 防死循环）。clarify 评估在**计划/执行前**判定信息缺口，**不是**为判定额外调 LLM（评估器纯规则/纯函数，参照 PET-14 零 LLM 铁律）。
6. **WS 发射**：`_emit_conversation_message:1893`（role/content/metadata）。clarify 卡经此发 role=assistant `metadata.clarify`（SE-0 冻结），**无新事件**。
7. **Java endpoint 模式**：`TaskController @RequestMapping("/api/v1/tasks")`，既有 `/{id}/confirm:105`、`/{id}/input:133`、`/{id}/permission:92` 等。新增 `/{id}/clarify` 仿此（additive，D52）；Java→Python 内部转发（python-internal `/tasks/{id}/clarify`，SE-0）。
8. **task_progress 无 version**；clarify 卡 version 由前端派生（SE-0 动作 5）；后端 resumeToken 幂等用 Redis SETNX（SE-0 动作 4）。
9. **密钥/服务/git 铁律**同派发说明 §3。改 Python/Java 后 live 不热更，验收以 in-process pytest / mvn test 为准；真后端 E2E 主控 G3（需授权重启）。开工现采 git status；定位按符号名。

## 1. 可写路径（白名单）

- `ai-python/app/core/clarify_evaluator.py`（**新建**：纯函数 detectDefects/toGaps/routeGaps/buildQuestions，零 IO 零 LLM）
- `ai-python/app/core/clarify.py`（**新建**：clarify 挂起节点 + resume 解析 + 三层回写编排 + maxClarifyRounds）
- `ai-python/tests/test_clarify_evaluator.py`、`test_clarify.py`（**新建**：纯函数单测 + 节点 mock 单测）
- `backend-java/src/main/java/com/verbot/task/controller/TaskController.java`（**仅**：新增 `/{id}/clarify` 端点方法；既有端点不动）
- `backend-java/src/main/java/com/verbot/task/service/**`（**仅**：clarify resume 转发逻辑，新增方法/类；不改既有 input/confirm）
- `backend-java/src/main/java/com/verbot/task/dto/**`（**新建**：ClarifyResumeRequest/Response DTO）
- `backend-java/src/test/java/com/verbot/task/**Clarify*Test.java`（**新建**：Mockito 单测）
- `doc/电子规划/se/report/SE-6B-报告.md`（新建，含**orchestrator hook 规格**）

## 2. 禁止

- 直接改 `orchestrator.py`（图接线 = **主控 G3**；本卡交 hook 规格：节点名/插入点/调用签名）。
- 重造挂起机制（复用 interrupt/Command(resume=)/breadcrumb）；为 clarify 判定**新增 LLM 调用**（评估器纯函数零 LLM）。
- Python **直写 global_memories / 业务表**（须经 Java 回调 / Java 写）；违反 memory.py §5 边界。
- 新增 WS 事件（clarify 走 metadata.clarify）；改 metadata.clarify 字段语义（SE-0 冻结）；改既有端点/枚举。
- 无限追问（maxClarifyRounds=2 后强制降级）；静默丢弃 newIntents（不可映射→append 新轮 + 显式通知）。
- 改前端（SE-6F）；改 SE-7B steer 文件；新增依赖；起 mock 伪造真后端。
- 重启/kill 服务、起真壳；commit/push/stash/checkout/reset/clean；读取/回显密钥；stage .env；修 test_wake.py flake；引用 L3；碰 PET 链。

## 3. 动作

### 动作 1 · clarify_evaluator.py（8.1 澄清决策，纯函数零 IO 零 LLM）
- **`detectDefects(draft, criteria) → defects[]`**：对照 criteria 检 draft 信息缺口（纯规则）。
- **`toGaps(defects) → gaps[]`**：每 gap `{slot, why_needed, blocks_what}`（reduce 缺陷到槽位）。
- **`routeGaps(gaps, {tools, memory, defaults}) → routes[]`**：四路优先级 **TOOL_RESOLVABLE > SAFE_DEFAULT > ASK_USER > UNRESOLVABLE**：
  - 工具可解 → TOOL_RESOLVABLE（不追问）。
  - 有安全默认 → SAFE_DEFAULT（不追问，记 defaultIfSkipped）。
  - **ASK_USER 前必先查 memory 去重**（命中→复用既有事实，不重复问；给命中日志）。
  - 无解 → UNRESOLVABLE。
- **`buildQuestions(askUserGaps) → questions[]`**：**≤3**，只 blocking slots；每问 `{slot,question,options[],allowOther:true,defaultIfSkipped}`；options 非穷举；allowOther 恒 true。
- **`needClarify` 判定**：所有 gap 非 ASK_USER → `needClarify=false`（无卡）；有 ASK_USER → true。
- 严格输出结构 `{defects,routes,questions,needClarify}`（可单测，零 IO）。
- 单测：空 gaps / 全工具可解→needClarify=false / 记忆命中→不重复问（贴命中日志）/ questions≤3 allowOther 全 true / 四路优先级 / 安全默认。

### 动作 2 · clarify.py（挂起节点 + resume，复用基座）
- **clarify 挂起节点**（仿 await_confirmation_node:489）：评估器 needClarify=true → 构造 metadata.clarify（cardId/round/slots/questions/resumeToken/allowOther/defaultIfSkipped/status=awaiting_input）→ `_emit_conversation_message` role=assistant 下发 → `interrupt()` 挂起（checkpointer 持久化）+ 写 breadcrumb（含 clarify 上下文，跨重启恢复）。
- **resume 解析**（仿 submit_user_input:1690 / _resume_task_graph:1496）：收 `{resumeToken,slotPatch,otherText,skip}` → `Command(resume=...)` 同 thread_id 续跑。
  - **resumeToken 幂等**：Redis `clarify:resume:{resumeToken}` SETNX+TTL（SE-0 动作 4）；同 token 第二次→返回首次结果，**不重复续跑**。
  - **skip** → 用 defaultIfSkipped + 产 assumptionNote（经 metadata 下发前端显示）。
  - **otherText 不可映射** → `newIntents` append 为**新轮**（新 task/round，Java 落库）+ 显式时间线通知「已新增需求：…」（**禁静默丢弃**）；可映射 → slotPatch 补槽续跑。
- **maxClarifyRounds=2**：同任务 clarify 轮数达 2 → **强制降级交付**（列未确认项 assumptionNote，不再追问第 3 轮）。
- **非阻塞**：clarify 挂起期间会话输入仍可用（waiting_input 语义复用，composer 不锁；与 SE-7F 协同）。
- 节点 mock 单测：挂起→interrupt 调用 / resume 同 thread / 幂等×3 只续跑一次 / skip 默认 / newIntents 新轮 / 2 轮降级。

### 动作 3 · Java endpoint（additive）
- `TaskController` 新增 `POST /{task_id}/clarify`（仿 /confirm:105 /input:133）：收 ClarifyResumeRequest `{resumeToken,slotPatch?,otherText?,skip}` → service 转发 python-internal `/tasks/{id}/clarify` → 返回 `{ok,cardVersion,newIntents?}`。
- 幂等/状态冲突错误码沿用既有族（40001/40901/50001）；不改既有端点。
- DTO + service + Mockito 单测（转发正确 / 幂等返回 / 错误码）。

### 动作 4 · 三层记忆回写（遵守 memory.py §5 边界，关键）
- **log 层（完整原文）**：clarify Q&A 完整原文 → 经 `_emit_conversation_message` 落 conversation_logs（**Java 写**）/ system_logs 留痕。Python 不直写业务表。
- **info 层（本次事实）**：本次澄清确定的事实 → **Python 直写 agent_memories**（私有长期，category/source/confidence 按 memory.py 枚举；乐观锁 expected_version）。
- **knowledge 层（跨会话稳定）**：可复用稳定知识 → **经 Java 回调 `/api/v1/callback/memories` 写 global_memories**（Python **不得直写**）。
- **升级判据**：「**下次能否省一个问题**」——能省→升 knowledge 层；仅本次有用→留 info 层；完整原文→log 层。给判据函数（纯规则）。
- **记忆去重**（动作 1 ASK_USER 前）：查 agent_memories/global_memories 命中既有事实→复用不重复问（命中日志）。
- 单测：三层路由正确 / knowledge 经回调非直写 / 升级判据 / 去重命中。

### 动作 5 · orchestrator hook 规格（报告必含，主控 G3 接线）
- clarify 节点入图位置（build_worker_graph:958 哪个节点后 / 条件边：needClarify=true→clarify 节点→interrupt；resume→execute）。
- 节点函数名/签名（`clarify_node(state)->dict`）+ 调用点。
- resume 入口（submit_user_input:1690 如何区分 clarify resume vs plan confirm vs tool_permission——按挂起类型/breadcrumb 标记路由）。
- breadcrumb 扩展字段（clarify 上下文/resumeToken/round 计数）。
- import/接线 diff 草案（主控据此改 orchestrator，本卡不直接改）。

## 4. 验收（每条贴原始输出；真后端 E2E 主控 G3）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 全工具可解→无卡 | routeGaps 全 TOOL_RESOLVABLE/SAFE_DEFAULT → needClarify=false；贴纯函数单测真值 |
| V-2 | 记忆命中→不重复问 | ASK_USER 前查记忆命中→复用，贴**命中日志** + 单测 |
| V-3 | questions≤3 allowOther | buildQuestions ≤3，allowOther 全 true，只 blocking slots；贴单测 |
| V-4 | 四路优先级 | TOOL>SAFE_DEFAULT>ASK_USER>UNRESOLVABLE 路由正确；贴单测真值 |
| V-5 | resumeToken 幂等 | 同 token×3 → 只续跑一次（Redis SETNX），card version+1 only；贴 mock 单测（真后端 G3） |
| V-6 | 挂起续跑复用 | interrupt/Command(resume=) 同 thread_id + breadcrumb 恢复；贴节点单测 + hook 规格 |
| V-7 | skip→默认+assumptionNote | skip 用 defaultIfSkipped + assumptionNote；贴单测 |
| V-8 | newIntents 新轮 | 不可映射 otherText→append 新轮 + 显式通知（禁静默丢弃）；贴单测 |
| V-9 | 2 轮降级 | maxClarifyRounds=2 后强制降级列未确认项，无第 3 轮；贴单测 |
| V-10 | 三层回写边界 | log→Java/conversation_logs；info→agent_memories 直写；knowledge→Java 回调 global_memories（**Python 不直写**）；升级判据「省一个问题」；贴单测 + 边界自查 |
| V-11 | 零 LLM+门禁 | 评估器纯函数零 IO 零 LLM；pytest 全绿（既有不回归）；mvn test 绿；工作区相对快照只多白名单 |

## 5. 上报 / 停手

- 需直接改 orchestrator.py（图接线）→ 停，交主控 G3（本卡只交 hook 规格）。
- 发现 interrupt/breadcrumb 基座不可复用 / clarify 与 plan 确认/tool_permission resume 路由冲突 → 贴证据交主控裁决。
- 三层回写需 Python 直写 global_memories/业务表（违反 §5 边界）→ 停，改经 Java 回调，不越界。
- 评估器需 LLM 才能判定缺口 → 停（违零 LLM 铁律），交主控裁决（纯规则覆盖度）。
- 真后端 E2E（挂起续跑/幂等×3/记忆命中/2 轮降级真机）由**主控 G3** 跑（需授权重启 Python/Java）；子智能体只交 in-process pytest/mvn test + mock 单测，不冒充真后端。
- 与 SE-6F metadata.clarify 字段 / normalizeOther 映射不一致 → 贴证据交主控对齐。