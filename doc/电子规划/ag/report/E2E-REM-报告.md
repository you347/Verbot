# E2E-REM 报告（剩余 E2E 补测）

> 执行时间：2026-11-28 22:06–22:18（Asia/Shanghai）
> 执行者：验证 agent（只写脚本/证据/报告；未改业务代码、未重启服务、未 commit/push、未重置/爆破 demo 密码、未伪造 JWT）
> 运行环境：Java :8082、Python :8000（`AG_PERMISSION_ENFORCE_MODE=enforce`）、前端 :5175、MySQL :3307、Redis :6380、Docker
> 证据目录：`doc/电子规划/ag/evidence/e2e-rem/`

## 总览

| # | 项目 | 结论 | 关键证据 |
|---|------|------|----------|
| 1 | R-12 `.env` enforce（policy ask + 普通写 allow） | **PASS** | `r12-gate-enforce.log` |
| 2 | 多实例容器清理/对账 | **PASS（活跃 Job 为受控 running 行）** | `h3bp-multi-instance.log`、`reconcile-manager-run{1,2}.log` |
| 3 | Task stop + 运行中 Job | **PASS（Java 单测 9/9）；真实 HTTP stop 未实测（JWT 阻塞）** | `java-taskstop-test.log`、`blockers-probe.log` |
| 4 | WS 断线重连 | **PASS（前端编排单测 7/7）；真实断线重连未实测（无合法 ticket）** | `ws-reconnect-vitest.log`、`blockers-probe.log` |
| 5 | R-10 团队长任务 | **N/A（未实测；团队开关关闭）** | `blockers-probe.log` |

---

## 1. R-12 `.env` enforce — PASS

### 命令

```bash
cd C:/Users/Lenovo/Desktop/Verbot/ai-python
PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 \
  py -3.14 ../scripts/gate_enforce_e2e.py
```

### 原始输出（关键行）

```text
===== ENFORCE-1 .env 写入（应 policy ask）=====
execute_http=200
approve 00816705a145 tool=file_write http=200
approve 00816705a145 tool=file_write http=404
task_id=10758210127 final=done
permission_requests= [{'tool': 'file_write', 'status': 'requested', 'decision': None,
  'reason_code': 'policy', 'reason': '受保护路径：环境变量文件（工作区内写入需确认）'}]
env_file_exists=True env_content_ok=True final=done

===== ENFORCE-2 普通工作区写入（应 allow、无 ask）=====
execute_http=200
task_id=10758210128 final=done
permission_requests= []
ok_file_exists=True ok_content=True final=done

RESULT env_final=done env_ok=True normal_final=done normal_ok=True
EXIT=0
```

### 判定

- `.env` 写入注册了 policy 许可：`reason_code=policy`，reason 为受保护路径；`allow_once` 后文件写入成功（`B25_ENFORCE_TEST=1`）。
- 普通工作区 `enforce-ok.txt` 直接 allow，无任何 permission request；内容正确。
- 脚本退出码 0，两项 `final=done`。

### 边界/发现

- 第二次 approve 返回 404（首次 200 已生效），脚本仍正常完成。
- 最终 DB 行 `status=requested / decision=NULL`，但 `reason_code=policy`、文件已写、任务已 `done`；R-12 判定不依赖该列回写。该现象可能是审批状态回写延迟/归属列差异，建议后续单独核对 Java `tool_permission_requests` 更新路径。
- **脚本清理缺陷**：`gate_enforce_e2e.py` 末尾用 `engine.connect()` 执行 `UPDATE ... is_deleted=1` 但未 `commit()`，所以任务/会话实际仍为未删除。本次已手动软删本 agent 产生的 4 个任务（10758210122/123/127/128）及对应 session；脚本本身未改（非业务代码，但建议后续修复）。

---

## 2. 多实例容器清理/对账 — PASS（活跃 Job 为受控 running 行）

### 方法

脚本：`doc/电子规划/ag/evidence/e2e-rem/reconcile_multi_instance_e2e.py`（cwd=`ai-python`，`PYTHONPATH=.`）

1. 创建测试 task 行；构造一个 `harness_jobs.state='running'` 的受控行（见边界），并用**真实 Java 内部 list API** 验证 `state=running` 返回该 job。
2. 创建两个 `verbot.managed=true` 容器（镜像 `verbot-sandbox:py3.13-prebuilt`，`--rm`）：
   - 孤儿：`verbot.job_id=<随机 UUID>`，Java 无对应 Job；
   - 活跃：`verbot.job_id=<测试 running Job>`。
3. 启动两个**独立 Python 进程**，各自 `JobManager(reconcile=reconcile_once).start() → stop()` 一次（环境 `HARNESS_JOBS_ENABLED=true`、`HARNESS_RECONCILE_ENABLED=true`）。
4. 每轮后检查容器状态，最后断言日志与容器结果。

### 命令

```bash
cd C:/Users/Lenovo/Desktop/Verbot/ai-python
PYTHONPATH=. PYTHONIOENCODING=utf-8 PYTHONUTF8=1 \
  py -3.14 ../doc/电子规划/ag/evidence/e2e-rem/reconcile_multi_instance_e2e.py
```

### 原始输出（关键）

Manager 1（`reconcile-manager-run1.log`）：

```text
INFO app.jobs.reconciler 容器对账已终止失主容器：job_id=975a0feb-4346-4310-aed3-1d82b6370ab7
INFO app.jobs.reconciler 容器对账完成：scanned=2 killed=1 skipped=1 errors=0
MANAGER_STARTED=True worker_id=py-112328-753f3f99
MANAGER_STOPPED
```

Manager 2（`reconcile-manager-run2.log`）：

```text
INFO app.jobs.reconciler 容器对账完成：scanned=1 killed=0 skipped=1 errors=0
MANAGER_STARTED=True worker_id=py-104708-f19ba72e
MANAGER_STOPPED
```

总断言（`h3bp-multi-instance.log`）：

```text
JAVA_RUNNING_LIST size=1 contains_test_job=True
PASS orphan_before_running
PASS active_before_running
PASS run1_exit0 exit=0
PASS run1_killed_orphan log contains killed=1
PASS orphan_gone_after_run1 running=False
PASS active_alive_after_run1 running=True
PASS run1_no_error
PASS run2_exit0 exit=0
PASS run2_killed_zero log contains killed=0
PASS orphan_still_gone running=False
PASS active_alive_after_run2 running=True
PASS run2_no_error
RESULT PASS
EXIT=0
```

### 判定

- 孤儿容器只在第 1 个 Manager 被清理一次（`killed=1`）；第 2 个 Manager 扫描时已不存在（`scanned=1 killed=0 skipped=1`），未重复清理。
- 活跃 Job 对应容器在两个 Manager 启动后均保持 `Running=True`，未误杀。
- 两轮 Manager 日志无 `ERROR`/`Traceback`，`errors=0`。
- 两个 Manager 为独立 Python 进程，worker_id 不同。

### 边界（重要）

- 当前 Java 以 `VERBOT_HARNESS_JOBS_ENABLED=false` 运行，内部 create API 返回 `503 HARNESS_JOBS_DISABLED`（证据：`harness-disabled-probe.log`）。因此**无法通过真实 create/claim 链路**得到 running Job。
- 本测试改为直接插入一条受控 `harness_jobs(running)` 测试行（finally 删除），并通过**真实 Java 内部 list API** 验证对账器读取的 running 视图确实包含该 Job。对账器侧读取路径是真实的，但“真实执行中的 Job + 真实容器”未覆盖。
- 容器使用 `--rm`：被 `docker kill` 后自动移除，故第 2 个 Manager 只扫描到活跃容器；这与生产 runner 的 `--rm` 行为一致。

---

## 3. Task stop + 运行中 Job — PASS（Java 单测）；真实 stop 阻塞

### 3.1 复跑现有 Java 单测 — PASS

命令：

```bash
cd C:/Users/Lenovo/Desktop/Verbot/backend-java
NO_PROXY=127.0.0.1,localhost mvn -Dtest=TaskStopConfirmationTest -DfailIfNoTests=false test
```

原始结果：

```text
[INFO] Tests run: 9, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 2.612 s
  -- in com.verbot.task.service.TaskStopConfirmationTest
[INFO] Tests run: 9, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
```

覆盖点（来自测试用例）：

- stop 先写 `stop_requested_at`，Python 成功返回后才写 `stop_confirmed_at`；失败只写 `stop_error`（不伪造成功）。
- H3B-J：run 有非终态 Job（`awaitRunTerminal=false`）→ 写 `harness_jobs_not_confirmed`，Task 仍收口 cancelled。
- H3B-J：Job 等待异常 → 按未确认写 `stop_error`，不阻断 stop。
- H3B-J：Python 失败 + Job 未确认 → 合并保留两段错误信息。
- H3B-J：Job 全部终态（等待 true）→ 不写 `stop_error`。

> 说明：日志中出现一段 `TaskServiceImpl` WARN 与堆栈，是“Python stop 失败”用例的预期异常日志，不是测试失败。

### 3.2 真实 HTTP stop — 未实测（阻塞：JWT）

```text
POST http://127.0.0.1:8082/api/v1/tasks/1/stop   （无 Token）
→ 401 {"code":40101,"message":"未登录或 Token 失效"}
```

demo 密码未知，任务约束禁止重置/爆破，也禁止伪造 JWT；因此未执行“真实用户 stop → 运行中 Job 取消 → 容器终止”的端到端链路。该项以 Java 单测（当前工作区代码）作为可行替代证据。

---

## 4. WS 断线重连 — PASS（前端编排单测）；真实断线重连未实测

### 4.1 现有前端 WS 测试 — PASS

命令：

```bash
cd C:/Users/Lenovo/Desktop/Verbot/frontend
npx vitest run tests/v2a6-ws-ticket.spec.ts
```

原始输出：

```text
✓ tests/v2a6-ws-ticket.spec.ts (7 tests) 9ms
Test Files  1 passed (1)
Tests       7 passed (7)
EXIT=0
```

覆盖点：连接前取 ticket；每次重连重新取 ticket（不复用旧票）；ticket 获取失败进入指数退避、状态可见；旧后端 404 提示版本不匹配且默认不回退 URL JWT；构建期显式开关才允许旧 token 回退；ticket 不写 storage/console。

### 4.2 真实 WS 断线重连 — 未实测

- 合法 ticket 由 Java `POST /api/v1/ws-ticket` 签发，依赖用户 JWT；无 Token 调用返回 `401 未登录或 Token 失效`（证据：`blockers-probe.log`）。
- demo 密码未知，不重置/爆破、不伪造 JWT，故无法取得合法 ticket 做真实连接/断线/重连。
- 结论：**WS 客户端重连编排逻辑 PASS（mock WS 单测）；真实网络断线重连未实测**。

---

## 5. R-10 团队长任务 — N/A（未实测）

- 运行中的 Python 服务 `ag_team_enabled=false`；用内部 key 调用 `POST /api/v1/internal/tasks/1/team-run` 返回：

```text
400 {"code":40001,"message":"team_disabled：团队功能未开启（ag_team_enabled=false）","data":null}
```

- `TeamRunRequest` 还要求 Java 侧已创建成员子任务/run/mandate；当前 Java `VERBOT_HARNESS_JOBS_ENABLED=false`，无法走正常创建链路。
- 打开团队开关需要改配置并重启服务，超出本任务约束；因此未构造团队任务，R-10 团队长任务仍**未实测**。

---

## 清理与遗留

- 对账测试：`RECONCILE-E2E` task/session/harness_jobs 均已在 finally 清理（DB 查询为 0）；`verbot.managed=true` 测试容器均已移除（`docker ps -a --filter label=verbot.managed=true` 为空）。
- R-12 测试文件 `demo-workspace/.env`、`demo-workspace/enforce-ok.txt` 已由脚本删除；本 agent 产生的 4 个任务/会话已手动软删（脚本 commit 缺陷见 §1）。
- 未修改 `app/core/orchestrator.py`、`app/core/config.py`、`app/tools/exec_tools.py`、`permission_policy.py`、Java 业务代码；未 commit/push；未重启任何服务。
- 当前环境两个重要开关：`VERBOT_HARNESS_JOBS_ENABLED=false`、`AG_TEAM_ENABLED=false`；这限制了“真实运行中 Job”和“真实团队任务”的 E2E 覆盖。

## 证据清单（`doc/电子规划/ag/evidence/e2e-rem/`）

| 文件 | 内容 |
|------|------|
| `r12-gate-enforce.log` | R-12 完整运行输出（UTF-8） |
| `h3bp-multi-instance.log` | 多实例对账总输出与 12 项断言 |
| `reconcile-manager-run1.log` / `run2.log` | 两个独立 Manager 的原始日志 |
| `reconcile_multi_instance_e2e.py` | 对账 E2E 脚本（可复跑） |
| `harness-disabled-probe.log` | Java create 503 `HARNESS_JOBS_DISABLED` |
| `java-taskstop-test.log` | `TaskStopConfirmationTest` 9/9 PASS |
| `ws-reconnect-vitest.log` | 前端 WS 重连 7/7 PASS |
| `blockers-probe.log` | team-run 400 `team_disabled`、Java ws-ticket 401、task stop 401 |