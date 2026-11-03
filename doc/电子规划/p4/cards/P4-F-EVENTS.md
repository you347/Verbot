# P4-F · 通信与简报事件通电（AG-PY-EVENTS）

- 依据：`P4落地设计.md` §3（T47 后续波次）；`contracts/ws/events.md` §5.8 / §5.9；问题清单 P1-3
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 解释器：`C:\Users\Lenovo\.conda\envs\verbot\python.exe`
- 现状：两个事件**契约已冻结、字段已定死，但 Python 从未发射**（全仓 `grep report_ready` 无命中）
- 可写路径：`ai-python/app/schemas/ws_events.py`、`ai-python/app/core/comm/hub.py`、
  `ai-python/app/core/orchestrator.py`、`ai-python/tests/test_ws_events*.py`（新增/追加）、
  `doc/电子规划/p4/report/P4-F-报告.md`
- 禁止：`contracts/**`（字段已冻结，**不得改契约**）、`frontend/**`、`backend-java/**`、
  `database/**`、`ai-python/app/services/wake.py`（P4-A 的范围）、`app/routers/**`
- 交付物：`doc/电子规划/p4/report/P4-F-报告.md`

## 动作

1. `ws_events.py`：`WsMessageType` 增加 `AGENT_MESSAGE = "agent_message"`、`REPORT_READY = "report_ready"`；
   同步修正枚举 docstring 里「6 个取值」的过期说法。
2. 新增两个 builder，字段**逐字**对齐契约：
   - `build_agent_message(message_id, from_agent_id, to_agent_id, message_type, task_id, status)`
     → `data: {message_id, from, to, message_type, task_id, status}`
   - `build_report_ready(report_id, agent_id, task_id)` → `data: {report_id, agent_id, task_id}`
   注意 `agent_message` 的键名是 **`from` / `to`**，不是 `from_agent_id`。
3. `hub.py`：`JavaCallbackReporter` 增加 `user_id` 参数（`build_communication_hub` 已持有 `user_id`，
   直接透传）；`report()` 成功拿到 id 后 `send_to_user(user_id, event)`。
4. `orchestrator.py`：`persist_node` 里 `report_work_report(...)` 成功后 emit `report_ready`；
   沿用既有 `_emit_*` 写法（`from app.routers.ws import get_connection_manager`）。
5. **id 来源与降级（关键）**：`message_id` / `report_id` 只能来自 Java 回调响应的 `data`。
   当前 `/callback/messages`、`/callback/reports` 都返回 `ApiResponse`（无 data）——
   **P4-G 卡正在并行补**。本卡要求：拿不到 id → **不发事件**，打一条 `logger.warning`（只打一次，避免刷屏），
   并在报告里如实标注「待 G 卡合并后联调」。**严禁用 0 / -1 / 时间戳伪造 id。**
6. fail-soft：emit 抛任何异常都不得影响任务完成、不得改变事件顺序、不得阻塞主流程。

## 验收（贴原始输出）

1. `pytest -q` ≥ 基线（P4-A 合并后实测值，且不低于 790），0 failed，skipped 仍 3。
2. 定向单测（新增）：
   - 有 id → 事件恰好发一次，`type` / `data` 六键（或三键）与契约逐字一致；
   - 无 id → **不发送** 且只有一条 warning；
   - `send_to_user` 抛错 → 任务流程不中断（用桩验证）。
3. 真机（若 P4-G 已合并）：跑一次双 Agent 拆解，WS 客户端收到 `agent_message`；
   跑完一个任务，收到 `report_ready`。**未合并则如实写"待联调"，不伪造。**
4. 既有事件（`agent_status` / `task_progress` / `notification` / `tts_request`）顺序与字段无变化。

## 上报

- 拿不到 `user_id`（`get_communication_hub()` 单例无归属）→ 停，上报（涉及调用链，不要擅自改路由层）。
- 事件量过大（单任务 > 100 条）→ 停，上报（需定节流策略，不得自行丢事件）。
- 发现契约字段与实现模型冲突 → 停，上报（契约冻结，不得自行改）。
