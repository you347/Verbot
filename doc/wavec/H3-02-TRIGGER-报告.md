# H3-02 触发入口与恢复 E2E 收口报告

- 仓库：`C:\Users\Lenovo\Desktop\Verbot`
- 基线：HEAD `110dc7f`（本报告全部改动尚未提交）
- 执行时间：2026-12-01
- 口径：真实 Java / MySQL / Redis / Python 全链路；**仅 LLM 层**用确定性假模型
  （`scripts/h3_recovery_fake_llm.py`），图/检查点/面包屑/回调/重挂/续跑均为生产代码。

---

## 1. 结论速览

| 项 | 结果 | 证据 |
|---|---|---|
| `run_recovery_requested` canonical 事件 | 已登记 Java/契约，执行层 claim 后短事务写入（fail-closed） | `EventRegistry.java`、`contracts/events/canonical-events.yaml` |
| `run_recovered` canonical 事件 | Python 重挂成功后上报（semantic_key 用 target run） | `app/services/semantic_events.py`、`app/core/recovery.py` |
| 内部触发端点 | `POST /api/v1/internal/recovery/run`（X-Internal-Key） | `InternalRecoveryController.java` |
| 异常映射 | 404/409/502 + `data.reason_code` | `RecoveryExceptionHandler.java` |
| 自动扫描看门狗 | `RecoveryWatchdog`，默认关闭，候选粗筛后仍走完整资格判定 | `RecoveryWatchdog.java`、`application.yml` |
| checkpoint run_id 重绑 | 重挂成功后把图内 `run_id` 改为 target，续跑回调归新 attempt | `app/core/recovery.py` |
| 真实全栈 E2E | **PASS=24 FAIL=0**（JSON 日志模式，82.1s） | `.run/h3-e2e-json.log` |
| Java 聚焦测试 | 24/24（含执行层、控制器、异常映射、看门狗、JSON 脱敏） | 本报告 §5 |
| 全量回归 | Java **1277/0**（201 skipped）；Python **2755 passed / 16 skipped** | `.run/java-full.log`、`.run/python-full3.log` |

---

## 2. 触发入口

### 2.1 内部端点

```http
POST /api/v1/internal/recovery/run
X-Internal-Key: <VERBOT_INTERNAL_KEY>
Content-Type: application/json

{"task_id": 1, "source_run_id": "a106b309-..."}
```

- 复用既有 `InternalKeyInterceptor`（`/api/v1/internal/**`），未改安全配置；
- 请求体 `RecoveryRunRequest` 只接收 `task_id/source_run_id`，不接收正文/工具参数/密钥；
- 响应 `RecoveryRunData`：`recovery_id/source_run_id/target_run_id/policy/decision`，
  evidence 只含短枚举/计数/run_id。

### 2.2 执行顺序（既有执行层，无改动）

资格判定 → `startRun` 建 target → H3-01 `create` → `claim` →
`run_recovery_requested` 事件（短事务 fail-closed）→ `dispatching` → Python 重挂 →
`markRunning` + recovery `running→succeeded`；任何一步失败显式补偿
（recovery failed + target run ended(error)），不会出现「succeeded 但没重挂」。

### 2.3 自动扫描（默认关闭）

`verbot.harness.recovery.watchdog.enabled=false` 时不注册 Bean。打开后候选 SQL：

- `tasks.status='waiting_input'`、未软删、`updated_at <= NOW()-grace`；
- 该任务最新一条 `task_runs` 为 `ended`（正常等待时最新 run 不应 ended）。

候选只做粗筛，逐个调用执行层（完整资格判定复核）；单个候选失败只记日志，不中断本轮。

配置（`application.yml`）：

```yaml
verbot.harness.recovery.watchdog:
  enabled: false
  scan-interval-ms: 60000
  initial-delay-ms: 60000
  grace-seconds: 30
  max-candidates: 20
```

---

## 3. canonical 事件

| 事件 | producer | critical | semantic_key | payload |
|---|---|---|---|---|
| `run_recovery_requested` | java | true | `task:{task_id}:recovery:{recovery_id}:requested` | `recovery_id/source_run_id/target_run_id/policy` |
| `run_recovered` | python | true | `task:{task_id}:run:{run_id}:recovered:{recovery_id}` | `recovery_id/divergences` |

- Java 事件在 H3-01 create/claim 成功后、Python 重挂前写入；写入失败直接补偿，不重挂；
- Python 事件在卡片已重发/已置 waiting_input 后 best-effort 上报（事件失败不回滚重挂，
  避免「卡片已发但接口 5xx」导致前端重复操作）；`divergences` 正常为空列表；
- 两条事件已由真实 E2E 断言落库（`task_events`）。

---

## 4. checkpoint run_id 重绑（本次修复）

**问题**：图状态里的 `run_id` 是源 run。只切 `ctx.run_id` 不更新 checkpoint，
`Command(resume)` 之后的 `task_status/run_heartbeat/run_ended` 仍带**已 ended 的旧 run**，
target run 永远 running。

**修复**：`rehang` 在唯一中断/挂起类型校验通过后、重发卡片前：

```python
await compiled.aupdate_state(config, {"run_id": target})
```

只改 `run_id` 通道，不 resume、不动其它状态；失败 fail-closed（409），不会留下
「卡片已重发但续跑写错 run」。单测断言 `graph.updates == [{"run_id": TARGET_RUN}]`。

---

## 5. 测试与证据

### 5.1 Java 聚焦

```text
mvn -f backend-java/pom.xml -Dtest='InternalRecoveryControllerTest,RecoveryExceptionHandlerTest,
  RecoveryWatchdogTest,RecoveryExecutionServiceTest,JsonLogEncoderTest' test
Tests run: 24, Failures: 0, Errors: 0, Skipped: 0
BUILD SUCCESS
```

覆盖：成功闭环、Python 重挂失败补偿、create 冲突/幂等、startRun 失败、资格拒绝、
claim 失败、事件写失败 fail-closed；控制器投影；404/409/502 映射；看门狗候选 SQL 映射、
单候选失败隔离、查询异常隔离；JSON 9 字段与脱敏。

### 5.2 Python

```text
py -3.14 -m pytest tests/test_recovery.py tests/test_recovery_real_checkpoint.py -q
18 passed
```

新增：`run_recovered` 上报（semantic_key/payload）、事件异常不抛出、
checkpoint `run_id` 重绑断言。

### 5.3 真实全栈 E2E

脚本：`scripts/gate_h3_recovery_e2e.py`（一次性 MySQL/Redis/Java/Python，随机端口）。

流程与断言（`.run/h3-e2e-json.log`，`H3 RESULT PASS=24 FAIL=0`，`DURATION=82.1s`）：

1. plan 任务真实执行 → `waiting_input` + `plan_hash=12ba86847464`；
2. 终止 Python（模拟崩溃）→ Java run 看门狗把源 run 收口为 `ended/restarted`，
   任务仍 `waiting_input`；
3. 重启 Python（同一 SQLite checkpoint + Redis 面包屑）→ 内部端点触发恢复：
   `decision.allowed=true (ELIGIBLE)`、recovery `succeeded`、target run `running`；
4. `task_events` 同时存在 `run_recovery_requested` 与 `run_recovered`；
5. Python 日志出现「恢复重挂完成」且带 target run；
6. 用户 `POST /tasks/{id}/confirm`（approve）→ 任务 `done`、
   **target run** `ended/completed`（续跑回调归新 attempt）；
7. 本次以 `--json-log` 启动 Java：日志为 9 字段 JSON，`json-log-no-secret` 通过
   （内部密钥/MySQL 口令/JWT secret/API Key secret/token 均未出现在日志）。

### 5.4 全量回归

```text
mvn -f backend-java/pom.xml test
Tests run: 1277, Failures: 0, Errors: 0, Skipped: 201
BUILD SUCCESS

py -3.14 -m pytest -q
2755 passed, 16 skipped, 27 warnings in 1222.07s
```

回归期间修复了 3 个「单测泄漏到真实 Java/Redis」的 hermetic 问题
（`test_clarify.py`、`test_mandate_enforcement.py`、`test_multiagent_interrupt_cancel.py`
的 autouse fixture 屏蔽 `semantic_events.emit` / `steer.ensure_run`）；
无生产代码语义变化。全量 Python 运行时另起了临时 Redis（127.0.0.1:6380），
结束后已删除容器。

### 5.5 边界与未做

- 假模型只覆盖：意图结构化输出、计划 JSON、ReAct 最终答复；不覆盖真实模型质量；
- 未验证：真实 LLM 下的同类流程（需真实密钥/额度）；clarify 分支重挂 E2E
  （已有单测，未做全栈）；多 worker 并发恢复竞争（H3-01 单测覆盖 CAS/幂等）；
- 看门狗默认关闭，未在 E2E 中开启自动扫描（人工内部端点触发）。