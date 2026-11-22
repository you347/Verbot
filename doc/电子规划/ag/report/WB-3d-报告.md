# WB-3d 报告 · Python 语义事件上报（permission / verify / checkpoint / tool trace）

> 执行者：WB-3d（worktree `C:/Users/Lenovo/Desktop/Verbot-worktrees/wb3d`，分支 `feat/wb3d-semantic-events`）
> 基线：`94c4155`（代码等同 `043d1ef`，已含 WB-3b）。开工 `git status --short` 为空；**未 commit/push**。
> 依据：`doc/电子规划/ag/cards/WB-3d-PY-SEMANTIC-EVENTS.md`、`AG-WaveB2-派发说明.md` §3/§5（W-D7 已签）、`contracts/events/canonical-events.yaml`。
> 真实任务/真后端验收由主控执行；本卡**未重启/未 kill 服务、未读 .env/token、未连接数据库、未调用真实事件写入**。

---

## 0. 结论摘要

1. 新增 `app/services/semantic_events.py`：canonical 事件白名单、稳定 `event_id`（`evt-<sha256(producer|type|semantic_key)[:32]>`）、payload 校验（引用/长度/hash/枚举，单条 ≤16KB 拒绝不截断）、进程内成功去重、复用 `java_callback` 批量端点与 1s/3s/9s 重试+死信/Effect 语义。
2. `java_callback` 新增 `report_events(events, mode=...)` 调 `POST /api/v1/callback/events`；请求体保持契约 DTO 原形（**不注入** `request_id`，DTO 未声明该字段），Effect 队列 key 仍用内部 `request_id`。
3. 只在既有执行点加 emit：16 个 canonical 类型、覆盖 orchestrator / clarify / steer 的既有分支；**未改任务状态机、完成口径、权限/工具语义、WS、DB、contracts、config**；未新增 `tool_call_finished`。
4. 全部事件按 W-D7 本批 best-effort（失败只记日志、不改变工具/任务结果）；`emit(..., fail_closed=True)` 已提供，验收后切换点见 §4。
5. 测试：`tests/test_wb3d_semantic_events.py` 27 条全过；受影响既有套件 301 条全过；全量 ai-python 套件 1481 passed / 14 skipped，另有一次已知 wake 计时 flake（见 §5.3）。

---

## 1. 事件清单与 emit 点

所有事件 `producer=python`、`schema_version=1`、`actor=python`、批次 `mode=critical`（本批 16 类在 canonical-events.yaml 均为 `critical=true`）。

| # | 事件 | emit 点（文件 · 符号） | 触发条件（既有分支） | payload（只放引用/长度/hash/枚举） | semantic_key |
|---|---|---|---|---|---|
| 1 | `tool_call_started` | `orchestrator._call_llm_for_reply` | 权限/审批通过后、`_call_tool_handler_with_snapshot` 前 | step_order, tool, tool_call_id | `tool_call:{task}:{run}:{step}:{call}:started` |
| 2 | `tool_call_blocked` | 同上（7 个既有拦截分支） | `tool_unbound`（不在技能集）、`tool_not_invokable`（registry/阶段门禁，原异常继续上抛）、`tool_unavailable`（handler=None）、`policy_deny`、`policy_ask_no_context`、`policy_ask_panel_closed`、`approval_denied` | step_order, tool, tool_call_id, reason_code | `tool_call:{task}:{run}:{step}:{call}:blocked` |
| 3 | `permission_requested` | `orchestrator._request_tool_permission` | 面板 `_emit_tool_permission_request` **发出前**（无任务上下文直接返回时不发） | request_id, tool, risk | `permission:{task}:{request_id}:requested` |
| 4 | `permission_decided` | 同上 | `allow_once/allow_task/deny` 返回后；超时分支写 `decision=timeout`（返回值仍 `deny`） | request_id, decision, tool | `permission:{task}:{request_id}:decided` |
| 5 | `verification_result` | `orchestrator._call_llm_for_reply` | ① `verify_tool_result_async` 结果追加到 `verifications` 后；② 被 policy/审批阻断工具的 `verification_for_blocked_tool` failed 结果 | step_order, tool, tool_call_id, mode（`TOOL_MODES`）, status, blocks_completion | `verify:{task}:{run}:{step}:{call}:{mode}` |
| 6 | `completion_decided` | `orchestrator.execute_node` | `decide_completion(verifications)` 判定后（不改收口逻辑） | completed, blockers_count | `completion:{task}:{run}` |
| 7 | `checkpoint_saved` | `orchestrator._run_task_graph` / `_resume_task_graph` | 仅 `ainvoke` 返回 `__interrupt__`（clarify 卡 / await_confirmation）；**不按 super-step** | thread_id, node, interrupted=true（checkpoint_id 可得则附；不可得附 seq_hint） | `checkpoint:{thread_id}:{checkpoint_id 或 task-{task}-{seq_hint}}:saved` |
| 8 | `checkpoint_resumed` | `orchestrator._resume_task_graph` | `Command(resume=...)` 前（plan 确认 / clarify 恢复） | thread_id, resume_kind（`clarify` / `plan_confirmation`；checkpoint_id/seq_hint 同上） | `checkpoint:{thread_id}:{checkpoint_id 或 task-{task}-{seq_hint}}:resumed` |
| 9 | `clarify_requested` | `clarify.clarify_node` | 澄清卡创建（`_emit_card_once` 后） | card_id, round, message_id（当前为空串，见 §6）, question_count, slot_keys | `clarify:{task}:{card_id}:requested` |
| 10 | `clarify_resumed` | `clarify.clarify_node` | `interrupt()` 返回并解析续跑值后 | card_id, decision_kind（answer/skip/other/empty）, message_id（空串）, resume_token_hash, slot_keys | `clarify:{task}:{card_id}:resumed:{token_hash}:{decision_hash}` |
| 11 | `clarify_degraded` | `clarify.clarify_node` | 轮数达 `MAX_CLARIFY_ROUNDS=2` 强制降级交付 | card_id, round, reason_code=`max_rounds` | `clarify:{task}:{card_id}:degraded` |
| 12 | `steer_submitted` | `steer.submit_steer` | 受理成功入缓冲；孤儿兜底补入队 | client_message_id, queue_id, accepted=true | `steer:{task}:{client_message_id}:submitted` |
| 13 | `steer_applied` | `steer.inject_at_boundary` | 步骤边界 drain 后逐项注入成功 | queue_id, client_message_id, at_step | `steer:{task}:{queue_id}:applied:{at_step}` |
| 14 | `steer_dropped` | `steer.end_run` / `steer.ensure_run` | run 结束仍未注入（`run_ended`）；新 run 替换旧缓冲（`run_replaced`） | queue_id, reason_code | `steer:{task}:{queue_id}:dropped` |
| 15 | `steer_rejected` | `steer.submit_steer` | 任务未在运行（`run_not_active`）；超过 maxSteerPerRun=5（`max_steer_per_run`） | client_message_id, reason_code | `steer:{task}:{client_message_id}:rejected:{reason_code}` |
| 16 | `error_raised` | `orchestrator._handle_task_error` | 任务终态 error 收尾 | phase=`execute`, error_code, error_class, message_chars, message_sha256 | `error:{task}:{run}:{phase}:{class}:{message_sha256}` |

**不新增**：无 `tool_call_finished`（工具结果由 Java `tool_result_recorded` + `task_steps` 权威负责）；无 checkpoint super-step 事件；无 WS/DB/契约改动。

### 1.1 顺序与幂等（实现要点）

- `started` 在 handler 前、`blocked` 分支全部 `continue`/`raise`，不会先 started 再 blocked。
- `permission_requested` 在面板前；`permission_decided` 在用户/超时决定后。
- 同一 `semantic_key` 恒等 → 同一 `event_id`；Java 按 `event_id` 幂等（duplicate）。进程内额外记录**成功发送**的 `event_id`（LRU 4096）避免重放重复 HTTP；失败不记录，允许重试。
- `checkpoint_saved/resumed` 只在 interrupt/恢复；`checkpoint_id` 不可得时用 `task-{task_id}-{node/round/token-hash}` 稳定 `seq_hint`，禁止随机/时间戳（AG-6 D8）。
- 模型未给 `tool_call_id` 时 key 用 `no-call-id-{tool}` 兜底（稳定）；clarify 只存 token/decision 哈希，不存可重放 token/回答正文；error 只存 message 长度+SHA256。
- 所有 emit 调用外包 try/except（orchestrator/clarify/steer 各一个 `_emit_semantic*` wrapper），**事件失败只 WARN，不改变工具/任务原始错误与返回**。

---

## 2. 失败策略（W-D7）

- 复用 `java_callback` 现有失败语义：HTTP 429/5xx/网络异常按 1s/3s/9s 重试 3 次；耗尽后落死信并抛 `ApiError`；Effect 队列先入队后发（Outbox）。
- 本批**所有事件 best-effort**：`semantic_events.emit` 默认 `fail_closed=False`，构造/上报失败返回 `False` + WARN；调用方 wrapper 再兜一层，确保不掩盖原工具/任务错误（含 `tool_not_invokable` 分支：先 emit 再 `raise` 原异常）。
- 关键事件（permission_decided / verification_result / completion_decided 等）验收后切 fail-closed 的开关已预留：`semantic_events.emit(..., fail_closed=True)` 会向上抛；**本批未启用**，且未新增 config flag。
- 超限拒绝：单条 payload >16384 字节抛 `PayloadTooLarge`（不回显内容、不截断）；调用点按 best-effort 降级为未上报并 WARN。整批 >64 条 / >256KB 同样拒绝（本批单事件批次，不会触发）。
- 请求体不含 `request_id`（`CallbackEventBatchRequest` 未声明该字段）；Event 幂等由每条 `event_id` 承担。

---

## 3. 文件清单 / 白名单 diff

```
 M ai-python/app/core/clarify.py            +109 / -0
 M ai-python/app/core/orchestrator.py       +447 / -3
 M ai-python/app/core/steer.py              +95  / -0
 M ai-python/app/services/java_callback.py  +47  / -1
?? ai-python/app/services/semantic_events.py        （新，423 行）
?? ai-python/tests/test_wb3d_semantic_events.py     （新，1170 行）
?? doc/电子规划/ag/report/WB-3d-报告.md             （本文件）
```

`git status --short`（交付时）：

```
 M ai-python/app/core/clarify.py
 M ai-python/app/core/orchestrator.py
 M ai-python/app/core/steer.py
 M ai-python/app/services/java_callback.py
?? ai-python/app/services/semantic_events.py
?? ai-python/tests/test_wb3d_semantic_events.py
?? doc/电子规划/ag/report/WB-3d-报告.md
```

白名单核对：
- `orchestrator.py` 仅新增 emit wrapper/调用与只读 `aget_state` 探测；3 行删除均为把原 `return await wait_for(...)` 改为 `decision = await wait_for(...)` 以便发 `permission_decided`（判定/顺序不变），以及 import 拆行。
- `clarify.py` / `steer.py` 仅新增 emit helper 与调用；无判定/状态机改动。
- `java_callback.py` 新增 `report_events` 与 `_request/_request_impl` 的 additive `inject_request_id` 参数（默认 True，既有回调行为不变）。
- **未改** Java/DB/contracts/WS/frontend/config.py；未新增依赖；未 commit/push/stash/checkout/reset/clean；未重启/kill 服务；未读/回显 `.env`/token。
- 主检出 `C:/Users/Lenovo/Desktop/Verbot` 的未提交 G-A3 改动未读取/未合并/未复制；本实现不依赖它们。

---

## 4. 测试（原始输出）

环境：`py -3.14 -m pytest`（本机 venv 无 pytest）。

### 4.1 WB-3d 新测试（27 条）

```
$ py -3.14 -m pytest tests/test_wb3d_semantic_events.py -q
...........................                                              [100%]
=============================== warnings summary ===============================
..\..\..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  ... DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated ...
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
27 passed, 13 warnings in 2.46s
```

覆盖：event_id 稳定/手工 SHA256 对拍；>16KB 拒绝且不回显内容；未登记类型/缺必填键/空白 semantic_key 拒绝；fake Java callback 捕获 snake_case 批次；成功去重 + 失败后重试；fail_closed 抛出；`report_events` 不注入 `request_id`；started 在 handler 前；policy deny / approval deny / unbound 的 blocked 且无 started；permission requested→allow_once、timeout→denied(timeout)；写后校验失败 verification_result + completion false；校验通过 completion true；checkpoint_id/fallback key；`_run_task_graph` 计划 interrupt saved；`_resume_task_graph` resumed→saved（clarify 再挂起）；error_raised 只存 hash/长度；clarify requested/resumed/degraded；steer submitted/applied/dropped/rejected/limit；事件端点故障不改变工具循环与最终输出。

### 4.2 受影响既有套件（301 条）

```
$ py -3.14 -m pytest tests/test_orchestrator.py tests/test_clarify.py tests/test_java_callback.py \
    tests/test_ag_permission_policy.py tests/test_run_lifecycle.py tests/test_multiagent_interrupt_cancel.py \
    tests/test_effect_queue.py tests/test_p45_session_context.py -q
301 passed, 13 warnings in 5.66s
```

### 4.3 全量 ai-python

第一次全量：

```
1481 passed, 14 skipped, 15 warnings in 58.21s
```

第二次全量（同一代码）：

```
FAILED tests/test_wake.py::test_streaming_loop_can_wake_twice_in_one_asr_session
1 failed, 1481 passed, 14 skipped, 15 warnings in 60.67s
```

- `test_wake.py` 是**已知计时 flake**（项目记忆登记「disclose but never fix」），与本卡改动无关（wake 模块零改动）；单独重跑 `tests/test_wake.py` 为 `31 passed`。未修复、未跳过。
- 无其它失败；14 skipped 为既有 realDb/真后端类跳过（`MYSQL_PORT=1` 等）。

### 4.4 真实任务 / 真后端

- **未实测**：未发起真实任务、未调用 Java `/callback/events` 写入、未查 WB-3c 端点/事件表、未重启服务。无真实 `task_id` 可报。
- 已做静态对拍：`CallbackEventItem/BatchRequest` 字段、`event_id` 正则（`evt-[0-9a-f]{32}`）、payload 必填键、permission/clarify/steer 等 canonical 类型与 `EventRegistry` 一致（以 `contracts/events/canonical-events.yaml` 为准）。

---

## 5. 未实测 / 未闭合 / 风险（不得当已通过）

1. **真实任务 V-1~V-5 未实测**：allow/deny/verify/checkpoint/clarify/steer 的真后端事件行、`session:{session_id}` 归属、Java 去重均需主控用 WB-3c 查询或事件表对拍。本卡只用 fake/mock，不冒充真后端。
2. **`checkpoint_id` 可得性未在真 LangGraph + SqliteSaver 上实测**：代码路径 `graph.aget_state(config)["configurable"]["checkpoint_id"]`，失败/缺失自动回落 D8 稳定 key（`task-{task_id}-{seq_hint}`）；真机是否返回 id 待主控验证。
3. **clarify `message_id` 为空串**：D7 的 Python 落库端点（`/callback/clarify/messages`）不在本卡白名单（`clarify.py` 仅允许 emit），且 WB-3b 报告标注 SE-6F 前端去重门禁未关闭；为避免伪造 conversation_logs id / 避免双写重复卡，`clarify_requested/resumed` 的 `message_id` 交付 `""`，`card_id`/round/哈希已可完整定位。若要求真实 `message_id`，需主控批准接 D7 端点（超本卡范围）。
4. **fail-closed 未启用**：关键事件在验收后切换需 `semantic_events.emit(fail_closed=True)` + 三个调用方 wrapper 不再吞异常（约一行/处）；本批按 W-D7 保持 best-effort。
5. **事件端点故障时的时延未实测**：`permission_requested`（面板前）与 `started`（handler 前）是 awaited emit；Java 端点不可达时 `java_callback` 会重试 1s/3s/9s（最长约 13s）后才 fail-open。任务仍可继续，但面板/工具启动可能延迟；真机时延未测。
6. **WB-5 消费未验证**：事件 payload 已按引用/枚举设计，但前端 reducer/时间去重/回退未在本卡验证。
7. **Java 侧未改动/未跑**：`report_events` 的 snake_case body 已按 DTO 静态对齐；未跑 Java 测试、未对真服务发请求。
8. **`message_id`/`content_chars` 等 D7 建议字段**：本卡只存引用与哈希；未存 clarify 正文/答案/命令原文（事件中无正文）。
9. **进程内去重缓存为 best-effort**：LRU 4096，服务重启后清空；跨重启重复投递仍由 Java `event_id` 幂等兜底。
10. **`error_raised` 为建议项**：只在 `_handle_task_error` 终态 error 发；取消（`CancelledError`）不为此事件（走既有取消语义）。
11. **clarify 续跑的 checkpoint_resumed 覆盖范围**：生产两条入口（`/tasks/{id}/clarify` 与 `submit_user_input` 的「其他补充」）都注入 `orchestrator.schedule_clarify_resume` → `_resume_task_graph`，会发 resumed；`clarify._default_schedule_resume`（仅未注入 scheduler 的测试/旧调用）不经过本发射点，属预期边界。

---

## 6. 停手检查

- 未新增/修改事件类型（只用 canonical-events.yaml 已登记的 Python planned 类型）；未改 `contracts/**`、`database/**`、WS、frontend、`config.py`。
- 未存命令原文/正文/密钥：payload 仅 id/枚举/计数/SHA256；error 只存长度+哈希；clarify 只存 token/decision 哈希。
- 未与 WB-2b 冲突：本卡期间 `orchestrator.py` 仅本 worktree 修改 emit；未触碰 MCP/registry 语义。
- 关键事件 fail-closed 未启用，不会让现有任务在事件端点故障时不可完成。