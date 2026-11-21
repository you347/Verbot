# SE-7B 执行报告 · steer 后端（原子 drain + 步骤边界注入 + 临界区协议 + maxSteer5 + Java endpoint）

- 任务卡：`doc/电子规划/se/cards/SE-7B-STEER-BE.md`（Wave3 · BE）
- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P8 / §2 所有权 / §3 全局硬约束；`contracts/openapi/java-api.yaml` +
  `python-internal.yaml` `/tasks/{task_id}/steer`；`contracts/ws/events.md` §5.3 SE 扩展段；
  `doc/架构决策记录.md` D58（§16.8）/ D56 / D51
- 相位职责：**本卡只新建模块 + 单测**；`orchestrator.py execute_node` 步界接线与
  `routers/internal.py` 路由 = 主控 G3（本报告 §4 交 hook 规格）
- 真后端 E2E（真 run 边界注入 / 临界区 / maxSteer / flush 序）：**本卡不做、不冒充**（主控 G3，需授权重启 Python/Java）

---

## 0. 现场快照

### 0.1 开工快照（task 开始时现采，HEAD=d55f7dd）

```
$ git rev-parse HEAD
d55f7ddb370cd39e9b2ea0b1ce4e87f66edaec47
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

> 上述 SE-6B / SE-6F / SE-7F 交付为同波次并行泳道产物，**本卡未改其一字节**；
> `TaskController.java` 的 clarify 改造为 SE-6B 既有改动，本卡只在其上**追加** `/steer`。

### 0.2 收尾快照（本报告落盘前现采）

```
$ git status --short
 M backend-java/src/main/java/com/verbot/task/controller/TaskController.java
 M frontend/src/components.d.ts
?? ai-python/app/core/clarify.py
?? ai-python/app/core/clarify_evaluator.py
?? ai-python/app/core/steer.py
?? ai-python/tests/test_clarify.py
?? ai-python/tests/test_clarify_evaluator.py
?? ai-python/tests/test_steer.py
?? backend-java/src/main/java/com/verbot/task/dto/request/ClarifyResumeRequest.java
?? backend-java/src/main/java/com/verbot/task/dto/request/SteerRequest.java
?? backend-java/src/main/java/com/verbot/task/dto/response/ClarifyResumeData.java
?? backend-java/src/main/java/com/verbot/task/dto/response/SteerResponse.java
?? backend-java/src/main/java/com/verbot/task/service/ClarifyPythonClient.java
?? backend-java/src/main/java/com/verbot/task/service/HttpClarifyPythonClient.java
?? backend-java/src/main/java/com/verbot/task/service/HttpSteerPythonClient.java
?? backend-java/src/main/java/com/verbot/task/service/SteerPythonClient.java
?? backend-java/src/main/java/com/verbot/task/service/TaskClarifyService.java
?? backend-java/src/main/java/com/verbot/task/service/TaskSteerService.java
?? backend-java/src/test/java/com/verbot/task/controller/TaskClarifyControllerTest.java
?? backend-java/src/test/java/com/verbot/task/controller/TaskSteerControllerTest.java
?? backend-java/src/test/java/com/verbot/task/service/HttpSteerPythonClientTest.java
?? backend-java/src/test/java/com/verbot/task/service/TaskClarifyServiceTest.java
?? backend-java/src/test/java/com/verbot/task/service/TaskSteerServiceTest.java
?? doc/电子规划/se/report/SE-6B-报告.md
?? doc/电子规划/se/report/SE-6F-报告.md
?? doc/电子规划/se/report/SE-7B-报告.md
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

**相对开工快照，本卡只多出 11 个新文件**（10 个代码/测试 + 1 个 report；`TaskController.java` 仍为已存在的 M，
只在其中追加 steer 行/字段/端点，SE-6B 的 clarify 行一字节未动）。逐条见 §6。

---

## 1. 交付清单

| 路径 | 内容 | 类型 |
|---|---|---|
| `ai-python/app/core/steer.py` | 原子 drain / 步界注入 / 临界区 pending / maxSteer5 / replanHint / injectedAt / run 结束降级 | 新建 |
| `ai-python/tests/test_steer.py` | 15 个纯函数/mock 单测（V-1~V-9、运行态/参数校验、零 LLM 源码门禁） | 新建 |
| `backend-java/.../task/dto/request/SteerRequest.java` | `{client_message_id, queue_id, version, payload}` DTO（camelCase→snake_case） | 新建 |
| `backend-java/.../task/dto/response/SteerResponse.java` | `{ok, accepted, pending?, reason?, at_step?}` data DTO | 新建 |
| `backend-java/.../task/service/SteerPythonClient.java` | 内部转发客户端接口 + `SteerPayload` record（含 session_id） | 新建 |
| `backend-java/.../task/service/HttpSteerPythonClient.java` | RestClient 实现 + 上游状态→冻结业务码映射 | 新建 |
| `backend-java/.../task/service/TaskSteerService.java` | 归属/运行态校验 + 原样转发（幂等在 Python） | 新建 |
| `backend-java/.../task/controller/TaskController.java` | **仅新增** `POST /{task_id}/steer` + 字段注入承载（clarify 与既有端点零改动） | 改（additive） |
| `backend-java/src/test/java/com/verbot/task/service/TaskSteerServiceTest.java` | 11 例 Mockito（转发/归属/运行态/透传/幂等/wire） | 新建 |
| `backend-java/src/test/java/com/verbot/task/controller/TaskSteerControllerTest.java` | 5 例（路由注册/clarify 并存/透传/未装配 50001） | 新建 |
| `backend-java/src/test/java/com/verbot/task/service/HttpSteerPythonClientTest.java` | 2 例（状态码映射/码表冻结） | 新建 |
| `doc/电子规划/se/report/SE-7B-报告.md` | 本报告（含 execute_node hook 规格） | 新建 |

---

## 2. 实现说明

### 2.1 `steer.py` 公开 API 与状态机

| 符号 | 作用 |
|---|---|
| `submit_steer(task_id, client_message_id, queue_id, version, payload, session_id, deps)` | HTTP 受理：运行态探测 → 幂等 SETNX → `steer:count:{task_id}` INCR → 入缓冲；返回 `{ok, accepted, pending?, reason?, at_step?}` |
| `ensure_run(task_id, run_id, session_id)` | run 开始时登记缓冲（新 run_id 替换旧缓冲、DEL 计数；**不自动重发**旧项） |
| `drain(task_id, queue_ids?/limit?)` | **原子**取件：`queued → steering`（`run.lock` + 逐项 CAS）；同一项绝不被两次 drain 取到 |
| `inject_at_boundary(state, step_order, queue_ids?)` | 步界注入：drain → 逐项发 APPLIED（`conversation_message` role=user，metadata `{steered,queueId,atStep}`）→ 标 `injected` + 记 `at_step`/`injectedAt` → 置 `replanHint` |
| `critical_section(task_id)` / `begin_critical` / `end_critical` | 临界区（工具执行 / LLM 生成等不可中断段）；期间受理一律 `pending=true`、不发 APPLIED |
| `replan_hint(task_id)` / `consume_replan_hint(task_id)` | run 级重规划提示（注入后置位，可消费；是否触发重规划不强制） |
| `end_run(task_id, emit_run_end?)` | run 结束：未注入项 → `dropped` 并返回 `degraded` queueId 列表；DEL 计数；`auto_resend=false`；沿用既有 `agent_status done`/`tasks.status` 信号（无新 WS 事件） |
| `buffered(task_id, statuses?)` / `reset_all()` | 诊断/单测；进程态隔离 |

状态机：`queued --drain--> steering --注入成功--> injected`；`run 结束且未注入 --> dropped`。
`seq` = 到达序（缓冲内单调）；`at_step` = 实际注入步（可乱序取，V-9）。
Redis 只承载幂等（`steer:{task_id}:{client_message_id}` SETNX + TTL 7d）与计数
（`steer:count:{task_id}` INCR，上限 5、run 结束 DEL）；待注入缓冲是**进程态**（与
`orchestrator._running_tasks` 同生命周期，D51：多进程可见性镜像默认关闭）。
同一 run 的 submit/drain 共享 `run.lock`（asyncio.Lock），CAS 与 Redis await 都在锁内，
并发不重取、不重复计数。Redis 故障时 fail-open 到进程内 `by_client_id` 去重 + `run.count` 计数。

### 2.2 Java 链路（additive）

```
POST /api/v1/tasks/{task_id}/steer  (SteerRequest)
  → TaskSteerService.submitSteer
      归属校验(40401) → 运行态校验 planning|executing|retrying(否则 40901) → payload.text 校验(40001)
      → session_id 从 tasks 行回填 → HttpSteerPythonClient.submitSteer
  → POST {python}/api/v1/tasks/{task_id}/steer  (X-Internal-Key, snake_case)
  ← {code,message,data:{ok,accepted,pending?,reason?,at_step?}}（accepted/pending/reason 原样透传）
```

- **构造器冲突处置**：SE-6B 已占用 `TaskController` 的单参/双参构造器，本卡**一行不改**其构造器，
  `/steer` 服务用 `@Autowired` **字段注入**（Spring 先构造器注入再回填字段）；控制器单测用
  `ReflectionTestUtils.setField` 注入 mock。`/clarify` 端点与既有端点签名/行为零改动
  （`TaskSteerControllerTest#clarifyEndpointStillRegistered` 断言并存）。
- 错误码沿用既有族、不扩码表：409 → 40901（`ACCOUNT_EXISTS` 码值复用，与 SE-6B clarify 同法）、
  404 → 40401、400 → 40001、其余 → 50001。
- 零新 DB 列、零新 WS 事件、零新增 LLM 调用、零新增依赖。

---

## 3. 验收（逐项贴证据；真后端 E2E 属主控 G3，本卡不冒充）

### V-1 边界注入（非 mid-token）

单测：`tests/test_steer.py::test_boundary_injection_only_at_step_boundary`
（受理后 `assert h.emitted == []`；仅 `inject_at_boundary(step_order=2)` 后 2 条 APPLIED，`atStep=[2,2]`）；
`test_lazy_run_registration_and_no_auto_inject_without_boundary`（无边界 → 永不注入）。
边界规格见 §4（注入点 = `_call_llm_for_reply` 的 `for _turn in range(max_turns)` 循环顶、
`bound_model.ainvoke(messages)` **之前**）。**结论：注入只发生在 turn 之间，不触碰流式 token。**

### V-2 drain 原子（并发不重复）

`test_drain_atomic_across_concurrent_callers`：5 个 `asyncio.gather(drain(...))` 合计只取到
`["q-1"]`，其余为空；再并发 4 个 drain 取 4 项，`sorted(taken)==["q-11".."q-14"]` 且无重复。
`buffered(queued)==[]`、项状态落 `steering`（不会被后续 drain 再取）。

### V-3 clientMessageId 幂等（同 id×3 → 注入一次）

`test_client_message_id_idempotent`：三次同 id → 进程内索引命中（`set_nx_calls==1`），
`nx_claims==1`（Redis SETNX 只占位一次）、`incr_calls==1`、缓冲 1 项；
清空局部索引后再提交 → 走 Redis SETNX（`set_nx_calls==2, nx_claims==1`）返回 duplicate，
仍不重复入队/计数；注入后重复提交返回 `{"ok":true,"accepted":true,"pending":false,"at_step":4}`。

### V-4 临界区 pending（不发 APPLIED；离开并到边界才 APPLIED）

`test_critical_section_pending_then_applied_on_boundary`：
临界区内（含嵌套）提交返回 `{"ok":true,"accepted":true,"pending":true}`、`emitted==[]`、
项仍 `queued`；离开临界区后提交 `pending=false`，**仍未发 APPLIED**（等边界）；
`inject_at_boundary(step=3)` 一次注入 3 项，全部 `atStep=3`；journal 顺序
`["submitted","nested-left","left","boundary"]`。

### V-5 APPLIED metadata（冻结三键 + 发射原文）

`test_applied_metadata_frozen_keys_and_emission`：`role=="user"`、`content=="改成中文标题"`、
`set(metadata)=={"steered","queueId","atStep"}`、`metadata=={"steered":true,"queueId":"q-5","atStep":7}`。
真模块 in-process 运行原文（`SteerDeps` 假 Redis/假发射，非伪造后端）：

```
APPLIED emit[0]: {"role": "user", "content": "改用周报格式", "metadata": {"steered": true, "queueId": "q-1", "atStep": 2}}
```

### V-6 replanHint

`test_replan_hint_set_after_injection_and_consumable`：注入前 `False`，注入后 `True`，
`consume` 一次 `True` 再 `False`；再次注入重新置位。真模块原文：
`replanHint: True consume: True`。

### V-7 maxSteerPerRun=5（第 6 拒绝 reason 冻结）

`test_max_steer_five_accepted_sixth_rejected`：前 5 次 accepted、缓冲 5 项、计数键=5；
第 6 次 `{"ok":true,"accepted":false,"reason":"建议新建任务"}`、缓冲仍 5、计数回退为 5（`decr_calls==1`）；
同 id 重试返回同一拒绝（不再 INCR）；第 7 个新 id 仍拒绝。真模块原文：

```
submit#2..#7 accepted: [True, True, True, True, False, False]
6th total truth: {"ok": true, "accepted": false, "reason": "建议新建任务"}
```

### V-8 run 结束降级（发结束信号，不自动重发）

`test_run_end_degrades_pending_and_never_resends`：A 已注入、B 仍在缓冲时 `end_run` →
`degraded==["q-b"]`（前端 steering→queued 正常 flush）、`signal_required=true`、
`signal="existing_agent_status_done"`、`auto_resend=false`、`count=2`、信号回调恰好 1 次；
之后 `buffered==[]`、`drain==[]`、`emitted` 仍只有 1 条（不自动重发）、计数键已 DEL；
重复 `end_run` 不再发信号。`test_run_end_without_pending_sends_no_signal`：无 pending 不发信号。
真模块原文：

```
end_run: {"degraded": ["q-2", "q-3", "q-4", "q-5"], "signal_required": true, "signal": "existing_agent_status_done", "auto_resend": false, "count": 5, "replan_hint": false}
post-end drain: [] buffered: []
```

### V-9 seq 与 injectedAt 分离（乱序取记实际步）

`test_injected_at_separated_from_arrival_seq`：A/B/C 的 seq=1/2/3；先 `queue_ids=["q-b"]`
在 step=2 注入 B（`seq==2, at_step==2`），再在 step=5 注入 A/C（`seq/at_step==(1,5),(3,5)`）；
A 先到却后注入（`at_step=5`），B `injected_at` 早于 A。真模块原文：
`injected item: queueId=q-1 seq=1 status=injected atStep=2`。

### V-10 Java 透传

`mvn -q test`：`MVN_EXIT=0`；本卡新增 18 个用例全绿——
`TaskSteerControllerTest` 5/0/0/0、`TaskSteerServiceTest` 11/0/0/0、`HttpSteerPythonClientTest` 2/0/0/0。
覆盖：路由 `@PostMapping("/{task_id}/steer")`；clarify 路由并存；session_id 回填；
client_message_id/text 去空白；queue_id/version/payload 原样；
`accepted=false + reason="建议新建任务"` 与 `pending=true` 原样返回；非运行态 40901；
归属 40401；payload.text 空 40001；上游无 data 不伪造成功（ok=false/accepted=false）；
同 client_message_id 两次转发（幂等在 Python）；wire `client_message_id/queue_id/session_id/at_step` snake_case。

### V-11 零 LLM + 门禁

- 零 LLM：`test_steer_module_has_no_llm_call_and_no_new_ws_event` 源码门禁断言
  `steer.py` 不含 `build_chat_model` / `langchain` / `from app.core.llm` /
  `from app.schemas.ws_events` / `build_conversation_message`；只用既有
  `_emit_conversation_message` 通道。
- pytest 全量：`1058 passed, 33 skipped, 0 failed`（exit 0，串行一次通过；本次**未出现**
  `effects.py` access violation，也未出现 `test_wake.py` flake）。
- mvn 全量：`MVN_EXIT=0`；fresh surefire = 432 tests / 0 failures / 0 errors / 0 skipped
  （52 份报告，其中 1 份为历史 `TempRealMailSendVerificationTest` 残留 XML，不属于本次执行）。
- 工作区相对开工快照只多白名单（§6）。

---

## 4. 动作 3 · execute_node hook 规格（主控 G3 据此接线；本卡不改 orchestrator）

### 4.1 注入点（精确到符号）

`_call_llm_for_reply(agent_config, conversation_history, *, ..., state, plan_steps, trace, budget)`
中的 ReAct 循环：

```python
max_turns = max(1, int(agent_config.max_turns or 1))
for _turn in range(max_turns):
    # V3-P 安全点（既有）
    _assert_mandate_active(task_id)
    # ── SE-7B 注入点：turn 边界（上一个 turn 的工具回填已完成、下一次 LLM 调用尚未开始）──
    if state is not None and task_id is not None:
        injected = await steer.inject_at_boundary(state, step_order=step_order)
        for item in injected:
            messages.append(HumanMessage(content=steer.context_message(item)))
        if injected and steer.consume_replan_hint(task_id):
            # 可选：允许后续步骤据此调整计划；不新增 LLM 调用，不强制触发重规划
            messages.append(SystemMessage(content="[用户插话] 执行中补充了新的要求；后续步骤可据此调整计划。"))
    # 既有：P6/C1 总量水位保护
    _evict_stale_tool_messages(messages)
    ai = await bound_model.ainvoke(messages)
    ...
```

- `HumanMessage` / `SystemMessage` 已在 `_call_llm_for_reply` 顶部 import。
- `step_order` 即循环内既有递增变量（工具步序号）；`inject_at_boundary` 内部取
  `at_step = max(1, step_order)` → 首轮未执行工具时记第 1 步。
- **禁止**把注入放到 `bound_model.ainvoke` 的流式回调/`astream_events` 中（mid-token）；
  本注入点位于两次 `ainvoke` 之间，`messages` 只在此处追加。
- `execute_node` 本身**无需改动**（它调用 `_call_llm_for_reply`）；`conversation_history`
  不需追加插话（`persist_node` 只回传 assistant，避免重复落库）。

### 4.2 临界区判定（`inCriticalSection`）

| 段 | 建议接线 | 说明 |
|---|---|---|
| 工具执行 | `async with steer.critical_section(task_id):` 包住 `result = await handler(**call_args, workspace_path=..., agent_id=...)` | 已过 `_assert_mandate_active` 的不可中断段；期间受理 → `pending=true`、不发 APPLIED |
| LLM 生成 | `async with steer.critical_section(task_id):` 包住 `ai = await bound_model.ainvoke(messages)` | 流式/生成中属不可中断段；不包也能保证不 mid-token 注入，但 `pending` 文案会失真（建议包） |
| 高风险工具许可等待 | 可选：`async with steer.critical_section(task_id):` 包住 `await _request_tool_permission(...)` | 人等许可期间同理 |
| 离开判定 | `critical_section` 的 `finally` 深度归零即离开 | 离开后**仍要等到下一 turn 边界**才注入（drain 只在 4.1 调用） |

### 4.3 steer 缓冲来源与 `_running_tasks` / Redis 协同

- run 开始（`submit_task` 中 `_running_tasks[task_id] = ctx` 且 `await _remember_ctx_breadcrumb(ctx)` 之后）：

```python
from app.core import steer
await steer.ensure_run(ctx.task_id, run_id=ctx.run_id, session_id=ctx.session_id)
```

- plan 模式续跑入口 `_resume_task_graph`（`_start_run_heartbeat_for(...)` 之后）同样调用一次
  `ensure_run`（幂等；进程重启后重建缓冲）。
- HTTP 受理：`routers/internal.py` 的 `/tasks/{task_id}/steer` → `steer.submit_steer(...)`；
  缓冲落在**进程态** `_runs[task_id]`（与 `_running_tasks` 同生命周期）。
- 运行态真源是 Java `task_runs`（D51）；`submit_steer` 用 `orchestrator._running_tasks` 做进程内探测，
  未运行时返回 `accepted=false`（不建缓冲）；若 G3 漏接 `ensure_run`，受理会惰性建缓冲兜底。
- 幂等/计数在 Redis（写读均 Python）；多进程/多 worker 插话**不在支持范围**（D51 镜像默认关闭）——
  需会话粘性（同一 task 的 `/steer` 与 run 落在同一 Python 进程）。

### 4.4 APPLIED 发射点

`steer.inject_at_boundary` 内部逐项调用（默认转真实 `_emit_conversation_message`）：

```python
await _emit_conversation_message(
    state,                       # 需含 task_id/user_id/session_id/agent_id
    role="user",
    content=item.text,           # payload.text 原样
    metadata={"steered": True, "queueId": item.queue_id, "atStep": item.at_step},
)
```

- 时机：在边界内、`messages.append(...)` 的同一同步段完成（先发 APPLIED 再返回、调用方紧接着 append；
  两者之间无 LLM 调用，不存在 mid-token 风险）。
- metadata 键集冻结（events.md §5.3 / D58）：`steered`(Bool) / `queueId`(String) / `atStep`(Int)，
  camelCase **不得改名**；**无新 WS 事件**、无 `steer_pending` 消息（pending 由 `/steer` 响应驱动前端）。
- 发射失败：记 WARN、项仍标 `injected`（不回滚已入上下文，避免重复注入）；前端在 run 结束时降级。

### 4.5 replanHint 消费

- 置位：每次成功注入后 `run.replan_hint=True`。
- 消费：`steer.consume_replan_hint(task_id)`（读并清除），建议在 4.1 注入后同一 turn 内读取一次；
  可选动作 = 追加 `SystemMessage` 提示允许调整计划 / 让 `plan_steps` 仅作参考。
- **不强制**触发重规划，也**不得**为它新增 LLM 调用（零 LLM 铁律）。

### 4.6 run 结束：清计数 + 降级信号

在**既有** run 释放点各调一次 `await steer.end_run(ctx.task_id)`（幂等）：

| 位置 | 符号 |
|---|---|
| 图正常结束/异常取消的 ctx 释放 | `_run_task_graph` 的 `finally`，`if not ctx.waiting_confirmation:` 分支（`_running_tasks.pop(...)` 前后均可） |
| 异常收尾 | `_handle_task_error` 的 `finally`（`_running_tasks.pop` 前后） |
| 取消/停止 | `_mark_task_cancelled` 末尾（`set_agent_status` 之后） |
| plan 确认后 resume 到终态 | `_resume_task_graph` 的 `finally`（`_running_tasks.pop` 前后） |
| `stop_task` / `stop_agent` 直接释放分支 | 上述路径未覆盖时兜底调 `end_run`（幂等） |

- `end_run` 语义：未注入项标 `dropped`、返回 `degraded`（queueId 列表）、DEL `steer:count:{task_id}`、
  `auto_resend=false`（**后端不自动重发**）。
- run 结束信号沿用**既有** `agent_status done` / `tasks.status`（不新增 WS 事件）；前端在收到 run 结束
  事件时调 `steer_bridge.on_run_end()` → steering 降级 queued 正常 flush（SE-7F）。
- 注意：`waiting_confirmation=True`（plan 挂起）与 clarify 挂起期间**不要**调 `end_run`（run 未结束）。

### 4.7 Python 内部 HTTP 路由（不在本卡白名单，G3 必做，否则 Java 转发 404）

```diff
--- a/ai-python/app/schemas/internal.py
+class TaskSteerRequest(BaseModel):
+    """python-internal.yaml#TaskSteerRequest（SE-0 / D58）。字段 snake_case。"""
+    model_config = ConfigDict(extra="ignore")
+    client_message_id: str = Field(description="客户端消息 ID（幂等键）")
+    queue_id: str = Field(description="outbox 队列项稳定 ID")
+    version: int = Field(description="队列项版本（原样透传）")
+    session_id: str = Field(max_length=64, description="会话标识（D56）")
+    payload: dict[str, Any] = Field(description="全元数据快照（text 必填）")

--- a/ai-python/app/routers/internal.py
+@router.post(
+    "/tasks/{task_id}/steer",
+    response_model=InternalResponse,
+    summary="转发运行中插话给 Python（SE-7B / D58）",
+)
+async def submit_task_steer(
+    payload: TaskSteerRequest,
+    task_id: Annotated[int, Path(description="任务 ID")],
+) -> InternalResponse:
+    from app.core import steer
+    data = await steer.submit_steer(
+        task_id=task_id,
+        client_message_id=payload.client_message_id,
+        queue_id=payload.queue_id,
+        version=payload.version,
+        payload=payload.payload,
+        session_id=payload.session_id,
+    )
+    return InternalResponse(data=data)
```

### 4.8 G3 接线检查清单

1. `submit_task`：`_running_tasks[task_id] = ctx` 后 `await steer.ensure_run(...)`；
2. `_resume_task_graph`：补一次 `ensure_run`（重启重建缓冲）；
3. `_call_llm_for_reply` 循环顶按 4.1 注入（`inject_at_boundary` + `HumanMessage` + 可选 `SystemMessage`）；
4. 工具 `handler(...)` 与 `bound_model.ainvoke(messages)` 按 4.2 包 `critical_section`；
5. `routers/internal.py` + `schemas/internal.py` 按 4.7 加端点（否则 Java 转发 404）；
6. 5 个 run 释放点按 4.6 调 `end_run`；
7. 前端 G3：run 结束事件 → `steer_bridge.on_run_end()`；`conversation_message.metadata` 到达 →
   `steer_bridge.on_conversation_message(meta)`（SE-7F 已交付）；
8. 真后端 E2E（主控）：运行中连发 5/第 6 拒绝、临界区 pending→延迟 APPLIED、边界注入 badge、
   run fail 队列保留、刷新恢复 steering→queued、同 clientMessageId×3 幂等、maxSteer 计数跨 run 清零。

---

## 5. 门禁原始输出

```
$ cd ai-python
$ py -3.14 -m pytest tests/test_steer.py -q
...............                                                          [100%]
15 passed, 13 warnings in 0.13s          # exit=0（PYTEST_EXIT=0）

$ py -3.14 -m pytest -q
...........                                                              [100%]
1058 passed, 33 skipped, 21 warnings in 35.44s   # exit=0（PYTEST_FULL_EXIT=0；日志 .run/logs/se7b-pytest-full.log）

$ cd ../backend-java
$ "D:/apache-maven-3.9.16/bin/mvn.cmd" -q test > ../.run/logs/se7b-mvn.log 2>&1; echo MVN_EXIT=$?
MVN_EXIT=0
# 日志 .run/logs/se7b-mvn.log；surefire 本次执行新增/刷新报告聚合：
reports=52 tests=433 failures=0 errors=0 skipped=0
# 其中 1 份为历史残留（TempRealMailSendVerificationTest.xml，上次运行遗留，本次 fresh 口径）：
fresh_tests=432 failures=0 errors=0 skipped=0 stale_reports=1
# 本卡 18 例：
Tests run: 5, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.task.controller.TaskSteerControllerTest
Tests run: 2, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.task.service.HttpSteerPythonClientTest
Tests run: 11, Failures: 0, Errors: 0, Skipped: 0 -- in com.verbot.task.service.TaskSteerServiceTest
```

> 定向 Java 门禁亦已跑：`mvn -q -Dtest="*Steer*Test" test` → `MVN_TARGETED_EXIT=0`（日志 `.run/logs/se7b-mvn-targeted.log`）。
> 本次全量 pytest 串行一次通过，**未出现** SE-6B 提过的 `effects.py` access violation，也未出现 `test_wake.py` flake。

---

## 6. 白名单自查（相对开工快照）

| 禁止项（卡 §2 / 派发说明 §3） | 自查结论 | 证据 |
|---|---|---|
| 改 `orchestrator.py` | **未改** | `git status` 无该文件；接线规格见 §4（交主控 G3） |
| 改 SE-6B clarify 已交付文件 | **未改** | `git status` 中 clarify* 文件与本卡开工快照一字节不差 |
| 改前端（SE-7F 等） | **未改** | `git status` 的 frontend/** 全部为并行泳道既有产物 |
| 改 contracts/** | **未改** | `git status` 无 contracts 变更 |
| 改既有端点/枚举/max_turns | **未改** | `TaskController` 只追加 `/steer` + 字段/import/javadoc 行；`ResultCode`/`ErrorCode` 零改动；`TaskSteerControllerTest#clarifyEndpointStillRegistered` 断言 clarify 路由原样 |
| mid-streaming-token 注入 | **没有** | 注入仅在 `inject_at_boundary`（turn 边界）；测试 `test_boundary_injection_only_at_step_boundary` |
| run fail/cancel 清前端队列 | **没有** | `end_run` 只返回 `degraded`，`auto_resend=false`，不改前端队列 |
| 新增 WS 事件 / 改 metadata 语义 | **没有** | 仅既有 `conversation_message`；metadata 键集 `{steered,queueId,atStep}` 单测断言 |
| 为 steer 新增 LLM 调用 | **没有** | 源码门禁 `test_steer_module_has_no_llm_call_and_no_new_ws_event` |
| 超 maxSteerPerRun=5 仍接受 | **没有** | V-7 单测：第 6/7 次 `accepted=false, reason="建议新建任务"` |
| 新增依赖 | **没有** | Python 只用 stdlib（asyncio/json/time/dataclasses/contextlib）；Java 只用既有 Spring/MyBatis-Plus/Mockito |
| 起 mock 伪造真后端 | **没有** | 全部 in-process 假件单测；未起服务、未截图冒充 |
| 重启/kill 服务、起真壳 | **没有** | 未碰 :8000/:8082/:5175/真壳 |
| commit/push/stash/checkout/reset/clean | **没有** | 只读 `git status` / `git diff` |
| 读取/回显密钥、stage `.env` | **没有** | 未读取任何密钥；未 `git add` |
| 修 `test_wake.py` flake | **未修** | 本次未出现 |
| 引用 L3 归档 / 碰 PET 链 | **没有** | 无相关改动 |

---

## 7. 与 SE-7F / SE-6B / 契约的协议对齐结论

| 项 | 结论 | 证据 |
|---|---|---|
| 请求体字段 | **一致**：前端 `frontend/src/api/steer.ts#to_steer_wire` 发 `client_message_id/queue_id/version/payload`（snake）；Java `SteerRequest` camelCase + 全局 `SNAKE_CASE` 映射接收；payload 为 Map 原样透传；`session_id` 前端不带、**Java 从 tasks 行回填**（D58 与 python-internal 必填） | `TaskSteerServiceTest#submitSteer_forwardsPayload` |
| 响应字段 | **一致但以 contracts 为准**：卡面写 `{ok,accepted,reason?,atStep?,pending?}`；契约（R11 线格式）与 SE-7F 都读 **`at_step`**。Java DTO `atStep` → wire `at_step`，前端 `from_steer_data` 读 `at_step` 归一化为 camelCase `atStep`。**采用契约口径**，不按卡面字面输出 `atStep` | `TaskSteerServiceTest#responseSerializesSnakeCase`、`frontend/src/api/steer.ts` |
| accepted=false 语义 | **一致**：超限/非运行态返回 `accepted=false + reason`；前端 `applySteerResponse` 将 steering 回退 queued 并显示 reason（内容不丢） | 单测 V-7 + `messageQueue.ts#applySteerResponse` |
| pending 语义 | **一致**：临界区 → `accepted=true, pending=true`；前端保持 steering + 「将在当前步骤后生效」，**不**标 APPLIED；无 at_step 时一直等到 metadata | 单测 V-4 + `steerBridge.ts#STEER_PENDING_NOTE` |
| APPLIED 信号 | **一致**：`conversation_message` role=user `metadata{steered:true,queueId,atStep}`；前端 `applySteeredMetadata` 要求 `steered===true` 且 `queueId` 为 string，完全匹配；无新 WS 事件 | 单测 V-5 + `messageQueue.ts#is_steered_metadata` |
| run 结束降级 | **一致**：后端 `end_run` 只回 `degraded` 且 `auto_resend=false`；前端 `on_run_end` 把 steering→queued（run fail 队列保留）。G3 需把既有 `agent_status`/`tasks.status` 结束事件接到 `steer_bridge.on_run_end()` | 单测 V-8 + `steerBridge.ts#on_run_end` |
| 与 SE-6B clarify 并存 | **一致**：两套 Redis 键前缀分离（`clarify:*` vs `steer:*`）；TaskController 构造器零改动（steer 用字段注入）；clarify 端点/行为不变 | `TaskSteerControllerTest#clarifyEndpointStillRegistered` |
| 与 D58 / D51 / D56 | **一致**：零新 WS 事件、零新 DB 列；幂等键 `steer:{task_id}:{client_message_id}` SETNX TTL 7d；计数 `steer:count:{task_id}` INCR 上限 5、run 结束 DEL；缓冲与 `_running_tasks` 同为进程态（D51）；thread 定位靠 Java 回填 session_id（D56） | 本报告 §2/§4；常量单测 |

---

## 8. 未闭合项与风险（交主控 G3 / 裁决）

| # | 项 | 状态 | 影响 / 建议 |
|---|---|---|---|
| 1 | **orchestrator 接线** | 未做（卡禁） | 不接线则插话只入缓冲、永不注入；按 §4 接 |
| 2 | **Python 内部 `/steer` 路由** | 未做（不在白名单） | 不接则 Java 转发 404（SE-6B 同样把路由交 G3）；按 §4.7 接 |
| 3 | 多进程/多 worker | 不支持（D51） | `/steer` 与 run 必须在同一 Python 进程（会话粘性）；否则受理后等不到边界 |
| 4 | APPLIED 发射失败 | 已降级处理 | 项已注入但前端可能错过 metadata；靠 run 结束降级兜底，不重试（避免重复注入） |
| 5 | 幂等键跨 run 孤儿 | 已兜底 | 当前 run 缓冲缺失但幂等键仍为「已受理」时，`_recover_orphan` 在当前 run 补入队一次（不重复计数）；若旧 run 已注入但更新结果前崩溃，存在极窄窗口重复注入，需 G3 知悉 |
| 6 | `end_run` 漏接 | 风险 | 漏一个释放点 → 计数残留到下次 `ensure_run`（会 DEL）；建议按 §4.6 全覆盖 |
| 7 | Java 运行态口径 | 已定 | `planning/executing/retrying` 接受（与前端 SESSION_BLOCKING 一致）；`waiting_input`（plan 确认/clarify 挂起）拒绝——若产品要「挂起时插话」，需另行裁决 |
| 8 | Redis 不可用 | 已 fail-open | 幂等降级为进程内、计数降级为 `run.count`（本 run 内仍严格 max=5；跨重启不保证） |
| 9 | 门禁计数含并行泳道 | 说明 | pytest 1058/33、mvn 432 均含 SE-6B/6F/7F 未提交交付；本卡新增 15（Py）+18（Java）全绿 |
| 10 | surefire 残留 XML | 说明 | `TempRealMailSendVerificationTest.xml` 为上次运行残留（类已不在源码），本次 fresh 口径 432 例；不影响 `MVN_EXIT=0` |

---

## 9. 结论

- 本卡白名单内交付全部完成：`steer.py`（原子 drain / 步界注入 / 临界区 pending / maxSteer5 /
  replanHint / injectedAt / run 结束降级）+ 15 个 mock 单测 + Java `/steer` 全链路 + 18 个 Mockito 单测。
- 未改 `orchestrator.py` / clarify 已交付文件 / 前端 / contracts；execute_node 接线规格见 §4。
- 定向与全量门禁全绿（pytest 1058 passed / 33 skipped；mvn 432 fresh tests / 0/0/0；均 exit 0）。
- 真后端 E2E（真 run 边界注入 / 临界区延迟 APPLIED / maxSteer / flush 序）**未做、不冒充**，属主控 G3。