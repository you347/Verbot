# SE-7B · 实现：ReAct 步骤边界 steer 注入 + 临界区协议 + Java endpoint（Wave3 · BE）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P8 / §2 所有权 / §4 G3；用户 portfolio #7（Steering 后端）；**SE-0 动作 1/3/4（steer 走 metadata + /steer 端点 + Redis 幂等/计数）+ D58 + D56**
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：steer 模块 + 边界协议 + Java endpoint + 单测 + **orchestrator execute_node hook 规格** + `doc/电子规划/se/report/SE-7B-报告.md`
- 相位：Wave3 BE 泳道。**只新建模块 + 单测**；`orchestrator.py execute_node` 边界接线由**主控 G3** 按本卡 hook 规格做。
- 技术栈：Python（FastAPI/LangGraph）+ Java（Spring Boot）；不新增依赖/LLM；复用既有 ReAct 循环 + WS 发射。

---

## 0. 前置事实（先读）

1. **ReAct 循环 = 注入点**：`orchestrator.py:677 execute_node` → `:2459 _call_llm_for_reply`（百炼原生 tool calling，`:2550 max_turns` 防死循环，循环轮数受 agent_config.max_turns 限制）。**steer 只在步骤边界（ReAct turn 之间）注入**，**禁 mid-streaming-token 改上下文**。
2. **当前无 mid-run steering**（派发说明 §0 P8）：运行中锁输入（前端 composer_send_blocked + 后端 40001）。SE-7F 解锁为 outbox；本卡建后端边界注入。
3. **WS 发射**：`_emit_conversation_message:1893`（role/content/metadata）。steer 注入后 append role=user `metadata{steered:true,queueId,atStep}`（SE-0 冻结，**无新事件**）= 前端 APPLIED 信号。
4. **steer 端点（SE-0 冻结）**：Java `POST /api/v1/tasks/{id}/steer` body `{clientMessageId,queueId,version,payload}` → python-internal `POST /tasks/{id}/steer` → `{ok,accepted,reason?,atStep?,pending?}`。
5. **幂等/计数（SE-0 动作 4）**：Redis `steer:{task_id}:{clientMessageId}` SETNX（同 id 幂等）；`steer:count:{task_id}` INCR（**maxSteerPerRun=5**，run 结束清）。
6. **运行态真源**：`_running_tasks`（进程缓存，真源 Java task_runs，D51）；run 结束/取消语义见 `_mark_task_cancelled`（agent_status done+message，tasks.status cancelled）。**run fail/cancel 不清前端队列**（SE-7F 保持 queued）；后端 run 结束信号让前端降级 steering→queued。
7. **D56 thread_id**：worker `{session_id}:{task_id}`；steer 注入当前 run 的上下文（同 thread）。
8. **Java endpoint 模式**：`TaskController @RequestMapping("/api/v1/tasks")`，既有 /confirm:105 /input:133 /permission:92。新增 /steer 仿此（additive，D52）。
9. **密钥/服务/git 铁律**同派发说明 §3。改 Python/Java 后 live 不热更，验收以 in-process pytest / mvn test 为准；真后端 E2E 主控 G3（需授权重启）。开工现采 git status；定位按符号名。

## 1. 可写路径（白名单）

- `ai-python/app/core/steer.py`（**新建**：原子 drain + 步骤边界注入协议 + 临界区 pending + maxSteer 计数 + replanHint）
- `ai-python/tests/test_steer.py`（**新建**：纯函数/mock 单测）
- `backend-java/src/main/java/com/verbot/task/controller/TaskController.java`（**仅**：新增 `/{id}/steer` 端点；既有不动）
- `backend-java/src/main/java/com/verbot/task/service/**`（**仅**：steer 转发逻辑新增方法/类；不改既有 input/confirm）
- `backend-java/src/main/java/com/verbot/task/dto/**`（**新建**：SteerRequest/Response DTO）
- `backend-java/src/test/java/com/verbot/task/**Steer*Test.java`（**新建**：Mockito 单测）
- `doc/电子规划/se/report/SE-7B-报告.md`（新建，含**execute_node hook 规格**）

## 2. 禁止

- 直接改 `orchestrator.py`（execute_node 边界接线 = **主控 G3**；本卡交 hook 规格）。
- **mid-streaming-token 改上下文**（只在步骤边界注入）；run fail/cancel 清前端队列（前端 SE-7F 保持 queued，后端只发 run 结束信号）。
- 新增 WS 事件（steer 走 conversation_message metadata）；改 metadata 语义（SE-0）；改既有端点/枚举/ReAct max_turns 语义。
- 为 steer 新增 LLM 调用（注入是上下文拼接，非额外 LLM 判定）；超 maxSteerPerRun=5 仍接受。
- 改前端（SE-7F）/ SE-6B clarify 文件；新增依赖；起 mock 伪造真后端。
- 重启/kill 服务、起真壳；commit/push/stash/checkout/reset/clean；读取/回显密钥；stage .env；修 test_wake.py flake；引用 L3；碰 PET 链。

## 3. 动作

### 动作 1 · steer.py（原子 drain + 边界协议）
- **`drain(runId)` 原子取**：从待注入缓冲原子取 queued 项→设 steering（防重复注入，CAS/锁）；同 clientMessageId 幂等（Redis SETNX）。
- **步骤边界注入**：在 ReAct turn 之间（_call_llm_for_reply 一轮结束、下一轮开始前）把 steer payload 作为 user 指令拼入当前上下文；**禁 mid-token**。
- **临界区协议**：`inCriticalSection`（如工具调用执行中/不可中断段）→ **不发 APPLIED**，返回 `{accepted:true,pending:true}` + 前端 UI「将在当前步骤后生效」；离开临界区到下一步边界才注入 + 发 APPLIED。
- **注入后**：`_emit_conversation_message` append role=user `metadata{steered:true,queueId,atStep}`（= 前端 APPLIED 信号）+ 设 `run.replanHint=true`（提示后续步骤可重规划）。
- **maxSteerPerRun=5**：Redis `steer:count:{task_id}` INCR；超 5 → 拒绝 `{accepted:false,reason:"建议新建任务"}`；run 结束清计数。
- **run 结束有 steering 项**：发 run 结束信号（既有 agent_status done / tasks.status），前端降级 steering→queued 正常 flush（后端不自动重发）。
- **注入序**：seq 与 injectedAt 分离（steer=乱序取，injectedAt 记实际注入步）；多项 steer 按到达序在边界依次注入。
- 纯函数/mock 单测：drain 原子性（并发取不重复）/ 同 clientMessageId 幂等 / 边界注入（非 mid-token）/ 临界区 pending→离开才 APPLIED / maxSteer5 第 6 拒绝 / replanHint 置位 / run 结束降级信号 / injectedAt 记录。

### 动作 2 · Java endpoint（additive）
- `TaskController` 新增 `POST /{task_id}/steer`（仿 /input:133）：收 SteerRequest `{clientMessageId,queueId,version,payload}` → service 转发 python-internal `/tasks/{id}/steer` → 返回 `{ok,accepted,reason?,atStep?,pending?}`。
- 错误码沿用既有族；maxSteer 超限/临界区 pending 透传后端结果；不改既有端点。
- DTO + service + Mockito 单测（转发正确 / accepted/pending/reason 透传 / 幂等）。

### 动作 3 · execute_node hook 规格（报告必含，主控 G3 接线）
- **注入点**：`_call_llm_for_reply:2459` ReAct 循环哪两个 turn 之间调 `steer.drain` + 拼接上下文（精确插入点/调用签名）。
- **临界区判定**：哪些段标 inCriticalSection（工具执行中/不可中断段），离开判定。
- **steer 缓冲来源**：python-internal /steer 收到的项如何入待注入缓冲（Redis/进程态，与 _running_tasks 协同）。
- **APPLIED 发射点**：注入后 _emit_conversation_message 调用位置 + metadata 构造。
- **replanHint 消费**：后续步骤如何读 replanHint（是否触发重规划，不强制）。
- **run 结束清计数/降级信号**：run 结束钩子位置。
- import/接线 diff 草案（主控据此改 orchestrator，本卡不直接改）。

## 4. 验收（每条贴原始输出；真后端 E2E 主控 G3）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 边界注入 | steer 在 ReAct turn 边界注入，**非 mid-token**；贴 mock 单测 + hook 规格 |
| V-2 | drain 原子 | 并发 drain 不重复注入；贴单测真值 |
| V-3 | clientMessageId 幂等 | 同 id×3 → 注入一次（Redis SETNX）；贴单测 |
| V-4 | 临界区 pending | inCriticalSection→{accepted,pending:true} 不发 APPLIED；离开边界才注入+APPLIED；贴时序单测 |
| V-5 | APPLIED metadata | 注入后 append role=user metadata{steered:true,queueId,atStep}；贴单测 + 发射原文 |
| V-6 | replanHint | 注入后 run.replanHint=true；贴单测 |
| V-7 | maxSteer5 | 5 后第 6 拒绝 reason="建议新建任务"；贴单测真值 |
| V-8 | run 结束降级 | run 结束有 steering→发结束信号（前端降级 queued），后端不自动重发；贴单测 |
| V-9 | injectedAt 分离 | seq 与 injectedAt 分离，乱序取记实际步；贴单测 |
| V-10 | Java 透传 | /steer 转发 + accepted/pending/reason 透传；贴 mvn test |
| V-11 | 零 LLM+门禁 | steer 无额外 LLM；pytest 全绿（既有不回归）；mvn test 绿；工作区相对快照只多白名单 |

## 5. 上报 / 停手

- 需直接改 orchestrator.py（execute_node 接线）→ 停，交主控 G3（本卡交 hook 规格）。
- 发现 ReAct 循环无可插入的步骤边界 / 临界区无法判定 / mid-token 不可避免 → 贴证据交主控裁决（不强行 mid-token）。
- steer 缓冲与 _running_tasks/Redis 运行态真源冲突（D51）→ 贴证据交主控。
- 需新增 WS 事件 / 改 metadata 语义 / 改 max_turns → 停（改契约）。
- 真后端 E2E（边界注入/临界区/maxSteer/flush 序真机）由**主控 G3** 跑（需授权重启 Python/Java）；子智能体只交 in-process pytest/mvn test + mock 单测，不冒充真后端。
- 与 SE-7F steer 协议（pending/APPLIED/降级）不一致 → 贴证据交主控对齐。