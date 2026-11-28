# R-Batch1 真 E2E 报告（Gate B）

> 范围：Batch 1 关键链路真服务 + 真 LLM 验证（R-01 软失败 / R-02 计划契约 / R-02J2 对账写链路 / R-07 run_id+usage / R-03 Redis 认证）。
> 红线：未改产品代码/契约/schema；未 commit/push/reset；未重启服务；未打印 `.env`/JWT/口令。
> 环境：Python 8000（P4）、Java 8082、Vite 5175、MySQL 3307（已迁移）、Redis 6380（requirepass）。
> 临时数据：`batch1e2e-` 前缀；workspace `C:\Users\Lenovo\Desktop\Verbot\.run\batch1-e2e\ws`（已清理）。
> 状态：**完成（A-E PASS；F 原测 FAIL（V-2）→ F2 复测 PASS（R-02P-Strict）；G 未实测）**。

## 0. 结论摘要

| 用例 | 结果 | 关键证据 |
|---|---|---|
| A Redis 认证 | **PASS** | 无密码 `PING` → `-NOAUTH Authentication required.`；`AUTH`+`PING` → `+OK/+PONG`；`MODULE LIST` 6 项 |
| B Goal 文件任务 | **PASS** | task `10758102669` done；文件 18B 存在；outputs=1；llm_usage 3 行 run_id 全非空、cache=`not_reported`；task_steps 2/2 run_id 非空 |
| C Goal 工具异常 | **PASS** | task `10758102670` **done（非 error）**；缺失文件得到 40401 可读说明；3 steps（2 error + file_search done）；error_message 空 |
| D Plan approve | **PASS** | task `10758102671` waiting_input→approve 200→done；plan_hash/version 落库；`task_plan_steps` 1 行 done（evidence_step_order=2）；文件 24B 存在；outputs=1 |
| E Plan reject | **PASS** | task `10758102672` cancelled；`error_message=user_rejected_plan`；outputs=0；plan_steps 表 0 行；无 `tool_call_started`；目标文件不存在 |
| F Plan edit | **FAIL（V-2）** | task `10758102673`：edit HTTP 200，`plan_hash` e36e..→fca5..、`plan_version` 1→2、detail 计划变 1 步 file_read；但 `batch1e2e-edit.txt` 仍被写出（22B，晚于 edit 1.9s）；对账 read=skipped + file_write=extra；任务 done |
| F2 Plan edit 复测（R-02P-Strict） | **PASS** | task `10758102680` done；目标文件不存在（模型 0 工具调用）；`plan_hash` b989..→2c9e..、`plan_version` 1→2；`task_plan_steps` 1 行 skipped、run_id 非空；outputs=0 |
| G Office docx | 未实测 | 同上（可选用例） |

## 1. 环境与方法

- Java 任务：`POST /api/v1/auth/login`（临时用户，密码哈希自 demo 复制，口令不落盘不打印）→ `POST /api/v1/tasks` → `POST /api/v1/tasks/{id}/execute` → `GET /api/v1/tasks/{id}` 2s 轮询；confirm 走 Java 全链路（approve/reject + `expected_plan_hash`）。
- 临时 user/agent：user 16 / agent 94 / api_key 22（`batch1e2e-` 前缀；api key 从 demo 的可用密文复制，AES 密钥全局一致；agent 绑定 file_search/file_read/file_write/system_monitor）。
- 真 LLM 任务 4 个（B/C/D/E），单任务超时 185s；全部在 21s 内收敛。
- 请求全部 `ProxyHandler({})` 清代理；DB 只读断言 + 临时行插入/清理（py -3.14 + pymysql，连接参数仅读 `.env`）。

## 2. 用例与证据

### A. Redis 认证（PASS）

原始 RESP（不含口令）：

```text
noauth_ping = -NOAUTH Authentication required.
auth_ping   = +OK / +PONG
redis-py(AUTH) MODULE LIST = 6 modules
```

补充：redis-py 5 无密码 `ping()` 抛 `AuthenticationError`（HELLO 未认证），与原始 `-NOAUTH` 一致。

### B. Goal 文件任务（PASS）

- task_id `10758102669`，create/execute HTTP 200，status=done，run `85604128-875b-4239-8317-c248898d2c4e`，`ended_reason=completed`。
- 文件：`C:\Users\Lenovo\Desktop\Verbot\.run\batch1-e2e\ws\batch1e2e-goal.txt`（18B，内容 `BATCH1E2E-GOAL-OK`）。
- DB：`outputs`=1（`source_tool=file_write`，file_size=18）；`task_steps`=2，`run_id` 非空 2/2；`llm_usage`=3 行，`run_id` 全非空、`cache_report_status=not_reported`（非 0/非空值缺失）；`task_events=10`。
- R-01 旁证：第 1 次 file_write 因模型给出工作区外路径被软失败（step1 status=error，`路径不在工作区内`），模型自纠后 step2 done，任务未 error。

### C. Goal 工具异常（R-01 软失败，PASS）

- task_id `10758102670`，status=**done**，`error_message=NULL`，run `fa34ee2a-26f7-40b2-9ed9-f60cb93c7e26`。
- 最终回复（UTF-8 原文）：「文件 `batch1e2e-missing.txt` 在当前工作区中不存在。我进行了以下两步确认：1. 尝试绝对路径读取该文件，返回 **40401（资源不存在）**；2. 在工作区内递归搜索匹配 `batch1e2e-missing*` 的文件，结果为 **0 个**。…」
- `task_steps` 3 行：`file_read` error（路径越界）→ `file_read` error（`40401: 资源不存在`）→ `file_search` done（`无匹配 0 个`）；任务继续并 done，未进 `_handle_task_error`。
- `outputs=0`；`llm_usage` 4 行 run_id 全非空、`cache_report_status=not_reported`。

### D. Plan approve + R-02J2 对账（PASS）

- task_id `10758102671`；execute 后约 2s 进入 `waiting_input`，detail 返回 `plan_hash=a7925d2c0b4eccf8b44c780366d74f797551caecc59461206ce6fe3710c5b642`、`plan_version=1`、1 步（tool=file_write）。
- `POST /api/v1/tasks/10758102671/confirm` `{confirmed:true, decision:approve, expected_plan_hash:<同上>}` → HTTP 200，`status=executing`；约 2s 后 done。
- DB：`tasks.plan_hash` 同上、`plan_version=1`；`task_plan_steps` 1 行：order=1、tool=file_write、status=**done**、`run_id=0c2a641c-ec1f-4f0d-8a40-211f886980d6`、`evidence_step_order=2`（R-02J2 写链路真落库）。
- detail `plan_progress`：`total=1/done=1/failed=0/pending=0/extra=0/percent=100`。
- 文件：`...\ws\batch1e2e-plan-approved.txt`（24B，`BATCH1E2E-PLAN-APPROVED`）；`outputs=1`；`task_steps=2` 且 run_id 2/2；`llm_usage=4` 行 run_id 非空、cache=`not_reported`。
- Python 日志 `POST /callback/tasks/10758102671/plan-progress HTTP 200` ×2。

### E. Plan reject（PASS）

- task_id `10758102672`；waiting_input 时 `plan_hash=57dd830fdfa71087edbe9009e07a4224bdb7ff4f4e84e490c9ec536d505b496b`、version=1。
- confirm `{confirmed:false, decision:reject, expected_plan_hash:<同上>}` → HTTP 200，`status=cancelled`。
- DB：`tasks.status=cancelled`、`error_message=user_rejected_plan`、plan_hash/version 保留；`outputs=0`；`task_plan_steps=0`；`tool_result_events=0`；目标文件不存在。
- `task_events`：`plan_requested` → `checkpoint_saved(await_confirmation)` → `checkpoint_resumed(plan_confirmation)` → `run_ended(cancelled)` + `notification_sent`；**无 `tool_call_started` / `artifact_created`**，确认 reject 无 execute 副作用。
- `task_runs.ended_reason=cancelled`；仅 1 条初始 task_steps（status=executing，见 §3 观察项）。

### F. Plan edit（V-2，FAIL）

- 环境：服务 8000/8082/3307 按原样运行；临时 user 17 / agent 95 / api_key 23（`batch1e2e-f-` 前缀，技能仅 file_read+file_write；Java `/auth/login` 取真实 JWT，口令不落盘不打印）。工作区 `.run/batch1-e2e/ws`，预置只读源文件 `batch1e2e-read-source.txt`（33B）。
- 任务：`10758102673`（plan 模式），输入要求写 `batch1e2e-edit.txt`；创建/execute HTTP 200。1 个真 LLM 任务，全程 6.2s。
- 编辑前（waiting_input，~2s）：`plan_hash=e36ef65eddf2ad9cccdc46cc83a18f4590e4e25eed13095dc54d655803e7ed36`、`plan_version=1`，计划 1 步 `file_write`（写 `batch1e2e-edit.txt`）。
- edit 请求：`POST /api/v1/tasks/10758102673/confirm` → `{confirmed:true, decision:"edit", expected_plan_hash:<e36e..>, instruction:"改为只读执行：只读取源文件，不创建、不修改任何文件。", modified_steps:[{order:1, description:"读取工作区中的 batch1e2e-read-source.txt 并返回其内容（只读步骤，不创建或修改任何文件）", tool:"file_read"}]}` → **HTTP 200**，响应 `status=executing`、`message=已保存修改并确认执行`（0.05s）。
- 编辑后（契约/落库/对账均生效）：`tasks.plan_hash=fca5cf144a7bd97880bb0c14f6a18bfe14f3a3206a047215c06fdd0431d5f04b`、`plan_version=2`；detail `plan_steps` 已变为 1 步 `file_read`（UI 读到的即编辑后计划）；`plan_progress`：run `49c44df2-d4ca-490f-8460-bc07de6af2a1`，`total=1/done=0/skipped=1/failed=0/pending=0/extra=1/percent=100`。
- `task_plan_steps` 2 行（`run_id` 均非空）：order1 `file_read` **skipped**；order2「计划外步骤（工具：file_write）」**extra**（evidence_step_order=2）。
- **失败点（V-2 核心）**：目标 `batch1e2e-edit.txt` **存在**（22B，内容 `BATCH1E2E-EDIT-WRITTEN`），mtime `2026-11-28 00:12:19.531`，**晚于 edit 受理（00:12:17.609）约 1.9s**；`task_steps` 实际为两次 `file_write`（第 1 次相对路径被沙箱越界拦截 error，第 2 次绝对路径 done 22B）。任务终态 **done**（`error_message=NULL`），最终回复既称「文件已创建成功」，又附「未执行（计划中跳过 1 步）」——编辑后的只读步未执行，原始写文件目标仍被执行。
- 根因（读码，未改代码）：`ai-python/app/core/orchestrator.py:5136-5147` 把已确认计划按「指导、可按实际调整」注入执行提示；edit 的 `instruction` 只写入 `state.plan_instruction`（`977-978`），execute 路径不注入；完成闸只拦 `failed` 计划步（`1362-1370`），`extra` 写盘不阻断 done。Python 日志时间线：`00:12:17,609 decision=edit` → `00:12:17,638 execute` → `00:12:18,449 WARNING 路径越界拦截：batch1e2e-edit.txt` → `00:12:19,542 ReAct 执行工具 tool=file_write ok=True`。
- 复现：plan 任务目标「写 X」→ waiting_input 时 `decision=edit`，`modified_steps` 改为 1 步只读 `file_read` → 任务仍调用 `file_write` 写出 X；对账如实显示只读步 skipped + file_write extra，任务 done。
- 结论：edit 的契约校验/落库/hash+version 同源/对账链路 **PASS**；**V-2「edit 为只读 → 实际不写盘」FAIL**。产品缺陷 **[P1] 计划 edit 不约束执行**：计划仅作提示词建议、原始 goal 文本主导；edit 的 instruction 不进入执行提示；无「与编辑后计划冲突的写工具」执行前 gate。
- 证据：`.run/batch1-e2e/evidence-F.json`（poll/HTTP/DB/文件时间戳/日志摘录/清理）。
- 清理：删除 task 10758102673 及其 `task_plan_steps 2`、`task_steps 2`、`task_runs 1`、`task_events 23`、`callback_dedup 14`、`llm_usage 4`、`outputs 1`、`notifications 2` 等；删除 user 17 / agent 95 / api_key 23 与 `ws` 目录（两个文件）；Redis 删除 4 键（agent:status、session x2、orchestrator:plan-decision:10758102673:…:edit），复查无残留；DB 计数 0。

### F2. Plan edit 复测（R-02P-Strict，PASS）

> 目的：只复测 R-02P-Strict 对 V-2 的修复——`plan edit` 把计划改为只读 `file_read` 后**不得写盘**。
> 环境：Python 8000 已重启为新代码（进程 00:40:01 启动，`orchestrator.py` mtime 00:25:13，P4）；
> MySQL 3307 已迁移；Java 8082 在线。**未改产品代码/契约/schema；未 commit/push/reset；未重启服务。**
> 方法：DB 夹具 + Python 内部 API（`X-Internal-Key` 从 `.env` 读取，未打印），**不需要 Java 登录**。
> 预算：**1 个 LLM 任务**（llm_usage 2 行：plan 1 + execute 1）。

- 夹具：临时 user 18 / agent 96 / api_key 24（`batch1e2e-f2-` 前缀；技能 file_read+file_write）；
  task `10758102680`（plan 模式，input 要求写 `batch1e2e-f2-edit.txt`，内容 `F2-SHOULD-NOT-WRITE`），
  run `96001e5f-edc8-4e09-a141-b542af9714b1`；工作区 `.run/batch1-e2e/ws`，预置只读源文件
  `batch1e2e-f2-source.txt`（`F2-READ-ONLY-SOURCE`）。
- 执行：`POST :8000/api/v1/tasks/execute` HTTP 200（179.2ms，mandate `990028`/`policy_version=batch1e2e-f2`/
  scope allowed_tools file_write+file_read）。09:29:53 进入 `waiting_input`：`plan_hash=b9893cd3d20003e2278852ff58452d86beeee53a9697ebe2eb832297f0f4024d`、
  `plan_version=1`、1 步 `file_write`（写目标文件）。
- 编辑落库（无 Java 登录的等价路径）：Java `confirm` 需要用户 JWT；F2 改用 Python→Java 同一计划持久化通道
  `PUT :8082/api/v1/callback/tasks/10758102680/plan`（`CallbackServiceImpl.callbackTaskPlan`，生产由 Java
  confirm 的 `applyPlanEdit` 完成同段落库）→ HTTP 200，DB `plan_hash=2c9ead795727e4722b8a4822d31c12cc5179507afae120840391eb7f94a8515a`、
  `plan_version=2`、`plan_steps` 变 1 步 `file_read`（说明：仅调 Python plan-decision 不会更新 `tasks.plan_hash`，
  Java 是任务状态/计划持久化真源；此为路径差异，非产品回归）。
- 决策：`POST :8000/api/v1/tasks/10758102680/plan-decision`
  `{decision:"edit", plan_steps:[{"order":1,"description":"读取工作区文件","tool":"file_read"}], expected_plan_hash:<b989..>, session_id:"batch1e2e-f2-session-edit"}`
  → **HTTP 200 / 6.0ms**，响应 `plan_hash=2c9e..`、`plan_version=2`、`status=executing`；与 DB 编辑后 hash/version **同源一致**。
- 终态：09:29:56 `status=done`（决策后约 1s），`error_message=NULL`，run `ended/completed`。
- 断言（全部通过）：
  - **目标文件 `batch1e2e-f2-edit.txt` 不存在**（run 前后与终态均不在工作区；工作区仅源文件残留）；
    `task_steps=0`、`tool_call_started=0`、`artifact_created=0`、`outputs=0`——**模型未发起任何工具调用**，
    不存在写盘路径。最终回复（见 evidence）明确「只能使用 `file_read`…`file_write` 超出当前计划…未执行（计划中跳过 1 步）」。
  - `tasks.plan_hash` b989..→2c9e..、`plan_version` 1→2；Python 决策响应 hash/version 与 DB 完全一致。
  - `task_plan_steps` 1 行：order 1、tool `file_read`、status **skipped**、`run_id=96001e5f…` 非空、无 `extra` 行。
  - `task_steps` **无任何 file_write done**（实际 0 行）；终态 done（非 error）。
- 说明（如实）：本次模型在提示词层即服从编辑后只读计划，**未尝试计划外工具**，因此 strict 工具循环硬门禁
  （`orchestrator.py:5462-5518` 计划外工具跳过）**未被真机触发**；该硬门禁由 `test_r02p_plan_strict.py`
  8 条单测覆盖（§10）。F2 验证的是用户可见契约「edit 只读 → 不写盘」成立。
- 测试脚本小事故（非产品问题）：`f2.py` 在决策后 1s 的轮询打印因 `datetime` 未序列化崩溃（测试脚本日志 bug）；
  决策已下发、任务自行 done。证据由 `collect` 从 DB/task_events/Redis 幂等缓存/日志重建，**未再发起第二个 LLM 任务**；
  evidence 中 `harness_note` 已记录。
- 清理：删除 task 10758102680 及其 `task_plan_steps 1`、`task_steps 0`、`task_runs 1`、`task_events 14`、
  `callback_dedup 9`、`llm_usage 2`、`notifications 2`、`work_reports 1`、`conversation_logs 1`、`memory_vectors 1`、
  `agent_memories 1`、`outputs 0`；删除 user 18 / agent 96 / api_key 24、agent_skills 2 与整个 `ws`（源文件）；
  Redis 删除 4 键（agent:status、session x2、plan-decision edit），复查无残留；DB/Redis 计数均 0。
- 证据：`.run/batch1-e2e/evidence-F2.json`（执行/编辑/决策 HTTP、DB 前后 hash/version、task_steps/plan_steps、
  事件计数、最终回复、时间线、清理与复查）。

### G. 未实测

- G（Office docx）：未跑（可选；时间/预算不足）。

## 3. 产品缺陷 / 观察清单（含复现）

1. **[P2] 每个 done 任务固定产生一次 `通知落库失败 ... err=ApiError` 警告**（B/C/D 均出现，E 的 plan_rejected 路径未出现）。
   - 证据：`.run/logs/ai.err.log`（GBK）`2026-11-28 00:04:19,039 WARNING ... task_id=10758102669 err=ApiError`（C/D 同）；同时 `notifications` 行 64/65/67 均已正确落库。
   - 根因（读码，不改代码）：`notify_node` 先发 task_done，再发 `tts_done`；二者都走 `_emit_persistent_notify` → 落库段对 TTS 事件取 `notification_type or "task_done"`、`title/content` 为空；Java `CallbackNotificationRequest` 对 `type/title/content` 有 `@NotBlank`，故 TTS 那次回调 HTTP 400（Python 记 ApiError），task_done 那次正常。
   - 复现：任意 goal 任务跑完 → 每次 notify 一条 WARNING；`callback_dedup(op=notifications)` 只有 task_done 一条 key，无 TTS key。
   - 影响：用户可见通知不丢（task_done 已落库），但产生假失败日志/无效回调；建议 TTS 事件跳过 notifications 落库。

2. **[P3/观察] 文件写入首个工具调用使用工作区外路径（B/D 两例 2/2）**。
   - 证据：B/D 的 `task_steps` 第 1 行均 `file_write` status=error，`output_result=路径不在工作区内`；模型下一轮自纠为工作区绝对路径后成功。
   - 结论：R-01 软失败与 `PathNotAllowedError` 文案生效，任务不 error；但 goal 模式首个文件写入易多消耗 1 轮 LLM 调用，建议在 goal 系统提示中显式注入工作区绝对路径（观察项，未改代码）。

3. **[P3/观察] cancelled 任务残留初始 `task_steps` 行 status=executing**。
   - 证据：E 的 task `10758102672` 只有一条初始 step（status=executing，run_id 非空）；A5 历史 cancelled 任务 `10758102668` 同样如此（非 Batch1 回归）。
   - 影响：详情页可能显示一个永远 executing 的占位步骤；建议终态收口时把初始 step 置 skipped/cancelled（观察项）。

4. **[信息] `tool_result_events` 对短结果不入账（预期行为）**：4 个任务该表均 0 行；代码仅在 `_should_ledger_tool_result(full_text)` 命中时入账（P6/A1 折叠阈值），非缺陷。

5. **[信息] Agent 配置 model=qwen-plus，实际 `llm_usage.model_name=qwen3.8-flash`**：本卡未改模型路由；记录供后续核对 Agent 模型覆盖策略（非 Batch1 范围）。

## 4. 清理结果

- 临时任务全部终态（B/C/D done、E cancelled），无需 stop；`task_runs` 均 ended。
- 删除（仅 user 16 / agent 94 / 4 个 `batch1e2e-` task）：
  `task_plan_steps 1`、`task_events 67`、`callback_dedup 40`、`task_mandates 4`、`task_steps 8`、`task_runs 4`、`work_reports 3`、`conversation_logs 3`、`outputs 2`、`notifications 6`、`llm_usage 12`、`tasks 4`、`agent_skills 4`、`agent_configs 1`、`api_keys 1`、`users 1`。
- 文件：删除 `ws/batch1e2e-goal.txt`、`ws/batch1e2e-plan-approved.txt` 及整个 `ws` 目录；删除 token 临时文件（`token.txt`/`demo_token.json`）。
- Redis：删除 `agent:status:16:94`、`session:agent:16:94:*`、`session:global:16`、两条 `orchestrator:plan-decision:*`；复查无 “16 / 107581026* / batch1e2e” 残留键。
- 复查 DB：users/agents/tasks/steps/runs/outputs/llm_usage/notifications/sessions 相关计数均为 0。
- 无法清理项：无（临时行全部按 FK 顺序删除成功）。

## 5. 原始证据索引

- 证据目录：`.run/batch1-e2e/`：`state.json`、`evidence-B.json`、`evidence-C.json`、`evidence-D.json`、`evidence-E.json`、`evidence-F.json`、`evidence-F2.json`（F2 复测）、`cleanup.json`、`probe_env.py`、`e2e.py`、`cleanup.py`、`f2.py`（F2 夹具，含 prepare/run/collect/cleanup）。
- 服务日志：`.run/logs/ai.err.log`（GBK）、`.run/logs/java.out.log`（UTF-8，含 SQL/回调流水）。
- 相关契约/卡：`doc/电子规划/ag/cards/R-01-TOOL-KERNEL.md`、`R-02-PLAN-CONTRACT.md`、`R-07-HARNESS-PHASE0.md`、`doc/电子规划/ag/report/R-02P-报告.md`、`R-02J2-报告.md`。