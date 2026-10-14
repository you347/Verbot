# M1-H · M1 端到端验收报告

- **角色**：AG-QA（生产代码**只读**；发现问题**只上报不改**）
- **日期**：2026-10-14
- **权威依据**：`doc/电子规划/p2/M1_最小闭环任务书.md` M1-H 卡【动作】【验收】【上报条件】
- **产出物**：
  - `scripts/verify-m1.ps1`（端到端门禁脚本，已对真实服务实跑）
  - `ai-python/tests/test_m1_acceptance.py`（进程内确定性验收 + 逐条留证）
  - 本报告

---

## 一、结论摘要（先说结论）

| 项 | 结论 | 说明 |
|---|---|---|
| 闭环八步（真实链路） | ❌ **未全通** | 仅「登录 / 创建 Agent / 创建任务」可经真实 HTTP 跑通；「下发执行」运行时阻塞；其余步骤（通信中心/多 Agent 编排）**未挂 HTTP 入口**，无法经真实链路触发 |
| 闭环八步（进程内） | ✅ **全通** | 以 `CommunicationHub` / `run_supervisor_task` / `ManagerAgent` 真实实现做进程内编排，八步链路成立（见 §三） |
| 「规则请求零 LLM 调用」证据 | ✅ **成立** | 静态（源码不引用 LLM）+ 运行期（patch `build_chat_model` 为抛错哨兵仍成功）双重证据（见 §四） |
| M1 子集逐条留证（测试 1/2/4/5/6/8/9/10） | ✅ **全通过** | 进程内确定性断言，8 条全部覆盖（见 §五） |
| `pytest -q` 基线 | ✅ **不低于 P1** | 全量 `417 passed, 3 skipped`（P1 基线 `402 passed, 2 skipped`；新增 16 例、无回归） |
| `mvn -o test` | ✅ **全绿** | 退出码 `0`（BUILD SUCCESS） |

> **总体判定**：**M1 未完全达标**。触发任务书 M1-H【上报条件】——「任一子步骤无法真实跑通」。核心阻塞为 **§六-B1（Java→Python 下发执行运行时 400）** 与 **§六-A（通信中心/多 Agent 编排未接线 HTTP）**。

---

## 二、环境基线（实跑时）

| 组件 | 结果 | 证据 |
|---|---|---|
| Java 服务 `:8080` | ✅ 监听 | `verify-m1.ps1` A 段 |
| Python 服务 `:8000` | ✅ 监听 | `verify-m1.ps1` A 段；`GET /health` phase=P0 |
| MySQL `8.0.46`（库 `verbot`） | ✅ 监听 | `verify-m1.ps1` A 段 |
| Redis `6379` | ✅ 监听 | `verify-m1.ps1` A 段 |
| 应用登录 `demo / VerbotDemo2026!` | ✅ 成功 | 返回 `code=200`，`data.token` 已签发（`user_id=1`） |

---

## 三、闭环八步逐步结论

任务书闭环定义：**创建 Agent → 分配任务 → 请求信息 →【规则放行｜管理者审批】→ 通信中心转发 → 结构化结果 → 更新共享记忆 → 管理者汇总**。

| 步 | 期望 | 真实 HTTP 链路 | 进程内（真实实现） | 证据 |
|---|---|---|---|---|
| ① 创建 Agent | 自然语言/表单创建 Agent | ✅ 跑通 | ✅ | `POST /api/v1/agents` → `code=200`（agent_id 递增）；`POST /api/v1/agents/draft` 兜底返回含 `io_schema`（`test_m1_b_test1_http_draft_endpoint_fallback`） |
| ② 分配任务 | 建任务并拆子任务派发 | ⚠️ **部分**：建任务 ✅；**拆子任务❌**（无 HTTP 入口、Java 不建 `parent_task_id` 行） | ✅ 一任务拆 ≥2 子任务并行 | 建任务 `code=200`（`task_id`）；`run_supervisor_task` 并行/`parent_task_id`：`test_m1_h_closed_loop_inprocess_eight_stages`；DB：`tasks.parent_task_id IS NOT NULL` 计数=**0** |
| ③ 请求信息 | Agent 间经通信中心请求 | ❌ **不可达**（Hub 未挂路由） | ✅ | `CommunicationHub.send`：`test_m1_h_closed_loop_inprocess_eight_stages` |
| ④ 规则放行｜管理者审批 | 规则零 LLM 直放 / 模糊请求转审批 | ❌ **不可达** | ✅ | 规则放行：`test_m1_d_test4_*`；管理者审批 ESCALATE→approve→forward：闭环用例 |
| ⑤ 通信中心转发 | 经 Hub 转发给接收方 | ❌ **不可达** | ✅ | `dispatcher.calls == 1`（闭环用例） |
| ⑥ 结构化结果 | 结构化工作报告落 `work_reports` | ❌ **不可达**（无触发源） | ✅ | `report_work_report → POST /api/v1/callback/reports`（`test_m1_f_test8_report_callback_posts_reports_and_keeps_evidence`）；`ManagerAgent` 汇总保留来源（`test_m1_f_test8_aggregation_*`） |
| ⑦ 更新共享记忆 | 按需回写共享记忆 | ❌ **不可达** | ✅ | Hub `write_back_memory=True` → `write_back` 被调用（闭环用例 `memory_sink.writes == 1`） |
| ⑧ 管理者汇总 | 汇总多份报告、保留来源、识别冲突 | ❌ **不可达** | ✅ | `ManagerAgent.aggregate` 保留 sources + 冲突检测（`test_m1_f_test8_aggregation_*`） |

**关于「下发执行」（单 Agent 闭环的执行段）**：`POST /api/v1/tasks/{id}/execute` → Java 返回 `500`：

```json
{"code":50001,"message":"调用 Python 内部接口失败（HTTP 400）"}
```

即「单 Agent 执行」在运行时亦被阻塞，详见 §六-B1。

---

## 四、「规则请求零 LLM 调用」证据

三份独立证据（两静态、三运行期，全部通过）：

| 类型 | 用例 | 断言要点 | 结果 |
|---|---|---|---|
| 静态 | `test_m1_zero_llm_static_rule_engine_and_scheduler` | AST 扫描 `app/core/comm/rule_engine.py` 导入集**不含** `app.core.llm`；`TaskScheduler` 源码不含 `build_chat_model` / `core.llm` / `ManagerAgent(` | ✅ |
| 运行期 | `test_m1_zero_llm_runtime_rule_request` | patch `app.core.llm.build_chat_model`/`get_chat_model` 为抛错哨兵后，规则请求 `outcome=="answered"`、`used_llm is False`、`response.body=={"pong":True}`、回调 `status=="answered"` | ✅ |
| 运行期 | `test_m1_zero_llm_runtime_scheduler_path` | 纯调度路径（`manager=None`）在 `build_chat_model` 哨兵下 `used_llm is False`、`aggregation == {}` | ✅ |
| 运行期（既有） | `tests/test_comm.py::test_hub_rule_request_never_calls_llm` | 同上（M1-D 单测，已存在） | ✅ |
| 运行期（既有） | `tests/test_supervisor_scheduler.py::test_scheduler_runtime_never_calls_llm` | 规则调度不调 LLM（M1-E 单测，已存在） | ✅ |

> 结论：**规则请求（可判定请求）零 LLM 调用**成立；LLM 仅出现在**语义分支**（管理者审批 / 汇总），闭环用例中 `approved.used_llm is True` 即为该分支的显式标记。

---

## 五、M1 子集逐条留证（测试 1/2/4/5/6/8/9/10）

| 任务书测试 | 覆盖卡 | 用例（`tests/test_m1_acceptance.py`） | 结果 |
|---|---|---|---|
| 1 Agent 动态创建 | M1-B | `test_m1_b_test1_draft_contains_io_schema_and_normalizes`、`test_m1_b_test1_llm_failure_falls_back_without_blocking`、`test_m1_b_test1_http_draft_endpoint_fallback` | ✅×3 |
| 2 私有隔离 + 细粒度权限 | M1-C | `test_m1_c_test2_private_isolation_and_field_acl` | ✅ |
| 4 按需通信 + 快速放行 | M1-D | `test_m1_d_test4_rule_request_fast_pass_steps_and_zero_llm` | ✅ |
| 5 无效请求拦截 | M1-D | `test_m1_d_test5_invalid_requests_blocked_or_reused` | ✅ |
| 6 通信循环终止 | M1-D | `test_m1_d_test6_loop_terminates_and_budget_precedes_cycle` | ✅ |
| 8 报告汇总 | M1-F | `test_m1_f_test8_aggregation_preserves_sources_and_conflicts`、`test_m1_f_test8_report_callback_posts_reports_and_keeps_evidence` | ✅×2 |
| 9 并发状态更新 | M1-C | `test_m1_c_test9_concurrent_update_no_silent_overwrite` | ✅ |
| 10 成本统计 | M1-G | `test_m1_g_test10_usage_callback_keeps_is_estimated` | ✅ |

单文件结果：`15 passed, 1 skipped`（skipped 为真实链路门控用例，需 `M1_LIVE_E2E=1`）。

---

## 六、阻塞与未接线项清单（按任务书【上报条件】如实记录）

### A. 未接线：通信中心 / 多 Agent 编排无 HTTP 入口（**阻塞闭环③~⑧**）

- **现象**：`CommunicationHub`、`get_communication_hub`、`run_supervisor_task` 仅存在于 `ai-python/app/core/comm/**` 与 `ai-python/app/core/orchestrator.py`，**任何 `app/routers/**` 均未引用**。
- **影响**：多 Agent 通信闭环（③请求信息~⑧管理者汇总）无法经真实 HTTP 触发，只能进程内触发；`agent_messages` / `work_reports` / `llm_usage` 真实表计数恒为 **0**。
- **证据**：`verify-m1.ps1` C/D 段「通信中心/多 Agent 编排 未挂 HTTP 路由」；`app/routers/__init__.py` 的 `http_routers = (internal, agent_draft, voice)`。

### B. 阻塞：Java→Python 下发执行运行时 HTTP 400（**阻塞闭环执行段**）

- **现象**：`POST /api/v1/tasks/{id}/execute` → Java `500 {"code":50001,"message":"调用 Python 内部接口失败（HTTP 400）"}`。
- **根因（已定位并复现）**：JDK `HttpClient`（`RestClient` 底层）对明文 HTTP 发送 **h2c 升级**（`Connection: Upgrade, HTTP2-Settings` / `Upgrade: h2c` / `HTTP2-Settings: ...`），uvicorn 对该请求**不投递请求体**（ASGI 层收到 `Content-Length=498/499` 但 body 长度为 0），FastAPI 因缺字段返回 400（`{"code":40001,"message":"参数校验失败"}`）。
- **证据链**：
  1. **原始 TCP 抓包**：捕获到 Java 出站请求带 h2c 升级头、`User-Agent: Java-http-client/21.0.12.1`、`Content-Length: 498`，且**蛇形命名的 JSON 体正确**（498 字节）。
  2. **ASGI 探针**：同一请求在 ASGI 层 body `len=0`（`verbot_probe_body.log`）。
  3. **受控因果实验**（`verbot_cause.py`）：同一份正确 body，**带 h2c 升级头 → 400**；**不带升级头 → 200**（`{"code":200,...,"data":{"task_id":777,"status":"running","command_mode":"goal"}}`）。→ **因果确认**：JDK HttpClient 的 h2c 升级与 uvicorn 不兼容。
- **影响**：单 Agent「执行」段被阻塞；也因此多 Agent worker 的参数化单 Agent 图在当前运行时同样不可用。

### C. 未接线：`WorkspaceRegistry` 未从 Java 填充

- **现象**：工作区注册表（Hub 第 0 步隔离判定默认数据源）为进程内单例，未见由 Java 侧填充；`workspaces` 表当前为空。
- **影响**：未注册 Agent 的第 0 步隔离判定回退为「放行」（见 `test_hub_unregistered_agents_not_blocked`），跨工作区隔离在真实运行期**不生效**。

### D. 未接线：Java 不创建 `parent_task_id` 子任务行

- **现象**：`tasks.parent_task_id IS NOT NULL` 计数 = **0**。
- **影响**：M1-E「子任务落 `tasks`（`parent_task_id` 非空）」在真实链路未落地；并行子任务的可见性仅存在于进程内 `run_supervisor_task` 的返回值中。

### E. 派生：M1 业务表全为 0 行

- `agent_messages = 0`、`work_reports = 0`、`llm_usage = 0`（A 项的必然结果，非独立缺陷）。

---

## 七、门禁与复跑方式

```powershell
# 端到端门禁（对真实 Java:8080 / Python:8000 取证；退出码 0=无失败项）
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\verify-m1.ps1

# 进程内确定性验收（逐条留证）
cd ai-python
python -m pytest tests/test_m1_acceptance.py -v

# 全量 pytest 基线
python -m pytest -q

# Java 单测
cd backend-java
mvn -o test

# 真实链路门控用例（需服务已起）
$env:M1_LIVE_E2E='1'; python -m pytest ai-python/tests/test_m1_acceptance.py -v
```

本次实跑结果：

- `verify-m1.ps1`：`通过 10 / 警告 0 / 失败 1 / 提示 3`（失败项即 §六-B1 的 execute 400），退出码 `1`。
- `pytest tests/test_m1_acceptance.py`：`15 passed, 1 skipped`。
- `pytest -q`（全量）：`417 passed, 3 skipped`（≥ P1 基线 `402 passed, 2 skipped`）。
- `mvn -o test`：退出码 `0`（BUILD SUCCESS）。

---

## 八、判定与后续

- **M1-H【验收】判定**：**未通过**。
  - 「闭环八步全通」：❌（真实链路仅①登录/①创建 Agent/②创建任务通，其余阻塞）。
  - 「规则请求零 LLM 证据」：✅。
  - 「`pytest -q` 不低于 P1 基线」：✅。
  - 「`mvn -o test` 全绿」：✅。
- **触发【上报条件】**：存在子步骤无法真实跑通（§六-A、§六-B）。
- **建议的修复方向（上报，不由 AG-QA 实施）**：
  1. 为 `CommunicationHub` / `run_supervisor_task` 增加 Java→Python 内部 HTTP 入口（含工作区注册表填充、子任务落库），打通③~⑧；
  2. 打通 Java→Python 下发执行：将 `HttpPythonInternalClient` 的底层客户端显式限定协议为 **HTTP/1.1**（或服务端启用 h2c），以消除 h2c 升级导致的空 body；
  3. 修复后重跑 `scripts/verify-m1.ps1` 与 `M1_LIVE_E2E=1` 门控用例复验。
- **未下调任何验收标准**；本报告所有结论均可由上述脚本/用例复现取证。