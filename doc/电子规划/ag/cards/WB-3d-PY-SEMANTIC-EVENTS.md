# WB-3d · Python 语义事件上报（permission / verify / checkpoint / tool trace）

- 依赖：WB-3b 的 `POST /api/v1/callback/events` 已验收；`contracts/events/canonical-events.yaml` 已登记 Python 事件类型；WB-3a D5/D8 已签。
- 现状（现采）：Java 已能写 canonical 日志；`tool_result_recorded` 等 Java 事件已实现；但 `tool_call_started/blocked`、`permission_requested/decided`、`verification_result`、`completion_decided`、`checkpoint_saved/resumed` 仍是 `planned`，Python 没有 emit；这些证据只活在 WS/进程内。
- 定位：让 Python 的关键动作进入同一事件流；**只增上报，不改业务语义、不改 WS、不改 DB/契约**。

## 1. 目标 / 非目标

### 目标

1. 新增 Python 事件上报 helper（建议 `ai-python/app/services/semantic_events.py`）：
   - 按 `contracts/events/canonical-events.yaml` 的 event_name/semantic_key 生成稳定 `event_id`（`evt-<sha256(producer|type|semantic_key)[:32]>`）；
   - payload 只放引用/长度/hash/枚举，不放正文；≤16KB；
   - 复用既有 `java_callback` 批量端点与失败语义，不直连 MySQL。
2. 在既有执行点 emit（**只加调用，不重构**）：

| 事件 | 触发点（符号定位） | 关键 payload |
|---|---|---|
| `tool_call_started` | 权限/审批通过后、handler 执行前 | step_order, tool, tool_call_id |
| `tool_call_blocked` | policy deny、审批 deny、工具未登记/未绑定/面板关闭 | step_order, tool, tool_call_id, reason_code |
| `permission_requested` | `_request_tool_permission` 发出面板请求时 | request_id, tool, risk |
| `permission_decided` | 收到 allow_once/allow_task/deny/timeout 后 | request_id, decision |
| `verification_result` | 写后校验结果落 trace/verifications 时 | step_order, tool, tool_call_id, mode, status |
| `completion_decided` | 任务收口完成闸判定时 | completed, blockers_count |
| `checkpoint_saved` | LangGraph **interrupt**/checkpoint 保存时（按 AG-6 D8，不按每个 super-step 记） | thread_id, node, interrupted |
| `checkpoint_resumed` | `Command(resume)`/clarify/审批恢复时（仅中断恢复） | thread_id, resume_kind |
| `clarify_requested/resumed/degraded` | clarify 卡创建/恢复/降级 | card_id, round, message_id/decision |
| `steer_submitted/applied/dropped/rejected` | steer 入队/生效/丢弃/拒绝 | client_message_id, queue_id, at_step/reason_code |
| `error_raised` | 任务终态 error（建议） | phase, error_code/class, message_sha256/chars |

> 不新增 `tool_call_finished`：工具结果由 Java 的 `tool_result_recorded` + `task_steps` 负责；Python 只报“开始/被阻断”，避免双写结果。

3. 顺序与幂等：
   - `started` 必须在实际执行前；`blocked` 替代 `started`，不得先报 started 再报 blocked；
   - `permission_requested` 在面板发出前，`permission_decided` 在用户/超时决定后；
   - 同一 `semantic_key` 重试只产生一个 `event_id`；不因重试产生重复审计；
   - emit 失败不得掩盖工具/任务原始错误；
   - `checkpoint_saved/resumed` 只记 interrupt/恢复，不按每个 super-step 刷事件（AG-6 D8）；
     `checkpoint_id` 可得则写，不可得按 D8 用 `thread_id+node+seq_hint` 生成稳定 key，禁止随机/时间戳。
4. 失败策略按 W-D7（见派发文档）：
   - 建议沿用 `java_callback` 现有失败语义；非关键事件 best-effort；
   - 关键事件（permission_decided / verification_result / completion_decided）在事件日志启用验收后 fail-closed；
   - 不新增开关/不改 `config.py`，除非 W-D7 明确批准 additive flag。

### 非目标

- 不改任务状态机/完成口径/权限语义/工具 schema；
- 不新增事件类型、不改 `contracts/**` / `database/**` / WS；
- 不存命令原文/正文/密钥；不做第二真源；
- 不重构 orchestrator 的工具循环。

## 2. 事实约束

- 现有工具执行已有收口 `_call_tool_handler_with_snapshot`；AG-3 policy、审批、AG-1 verify、AG-4 snapshot 都在同一条 ReAct 循环里。WB-3d **只在这些点插入 emit**，不改变顺序/判定。
- `tool_result_recorded` 已由 Java 在业务回调时写入；不要把结果再写成 Python 事件。
- `stream_id` 由 Java 按 task 反查 session 推导，Python 不自报；正常任务事件落在 `session:{session_id}`，legacy 无 session 才落 `task:{task_id}`。不要假设任务事件一定在 task 流。
- 事件 payload 与 WB-3b 的 16KB/敏感度/批次上限一致；超限拒绝并报错，不静默截断正文。
- 事件查询由 WB-3c 提供；WB-3d 验收应调用该 API 或 Java 事件表对拍。

## 3. 可写白名单

- `ai-python/app/services/java_callback.py`（仅新增事件批量上报方法/复用现有 client）
- `ai-python/app/services/semantic_events.py`（新增）
- `ai-python/app/core/orchestrator.py`（**仅 emit 调用**；本卡是该文件本批唯一写者）
- `ai-python/app/core/clarify.py`、`app/core/steer.py`（仅 emit 调用，如事件点在此）
- `ai-python/tests/test_wb3d_semantic_events.py`、必要的既有测试夹具
- `doc/电子规划/ag/report/WB-3d-报告.md`
- 若 W-D7 批准开关：`app/core/config.py` 仅 additive 字段；否则不改。
- **不改** Java/DB/contracts/WS/frontend；不改工具/权限/完成语义。

## 4. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | allow_once 真任务产生 `tool_call_started` + `permission_requested/decided`，可查询 | task_id + WB-3c/DB 输出 |
| V-2 | deny/未登记/面板关闭产生 `tool_call_blocked`，无 started | 单测 + 真任务 |
| V-3 | 写后校验失败产生 `verification_result` 且任务不收口 done | 单测 + 验证场景 |
| V-4 | 任务完成/阻断产生 `completion_decided`（completed/blockers_count 正确） | 单测 |
| V-5 | clarify/steer/checkpoint 各至少 1 条事件；`event_id` 重试稳定、无重复 | 单测 + 真实任务 |
| V-6 | payload ≤16KB、无正文/密钥；超限拒绝 | 单测 |
| V-7 | 不改 WS/DB/contracts；emit 失败不掩盖原错误；无第二真源 | `git status` + 失败注入测试 |

## 5. 停手

- 需要新增/修改事件类型或 `contracts/**` → 停，交 AG-ARCH/WB-3 契约流程。
- 需要改 DB/WS/任务状态/权限语义 → 停。
- 事件必须存命令原文/正文/密钥 → 停，改引用。
- `orchestrator.py` 与 WB-2b/其他 Lane 冲突 → 停，贴冲突点；本卡期间 orchestrator 只能由 WB-3d 改 emit。
- 关键事件 fail-closed 会导致现有任务在 Java 事件端点故障时不可完成 → 停，交 W-D7 裁决。

## 6. 交付

- 代码 + 测试 + `doc/电子规划/ag/report/WB-3d-报告.md`：事件清单、emit 点、失败策略、真实 task_id、原始 pytest 输出、`git status --short`、白名单 diff、未实测项。**不 commit**。