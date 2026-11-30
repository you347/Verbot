# Wave E 验收汇总（2026-12-01）

- 基线：`f713cf0`（已推送）
- 范围：H3-02 真实 ports/执行层/H3-01 create；W6 Python `/metrics`、Prometheus/Grafana 实载、Spring JSON 日志
- 状态：**未提交/未推送**

## 1. H3-02 集成闭环

- 新增 `harness/recovery/adapters`：
  - `JdbcRecoveryEligibilityPorts`：tasks/task_runs/task_mandates/task_run_recoveries 真实查询；
  - `RecoveryPythonClient`/`HttpRecoveryPythonClient`：内部 key 调 Python checkpoint/rehang。
- H3-01 增加 `policy` 列（迁移 `2026-12-02_task_run_recoveries_policy.sql` + rollback），
  create 支持 `waiting_input_rehang` 白名单。
- 执行层 `RecoveryExecutionService`：
  evaluate → startRun(target) → H3-01 create → claim → dispatching → Python rehang →
  markRunning → running → succeeded；失败补偿 recovery failed + target ended(error)。
- Python `app/core/recovery.py` + 内部路由：
  `checkpoint_view`（短视图，无副作用）与 `rehang`（plan 重发 plan_review / clarify 重发卡，
  置 waiting_input、target 心跳；不 Command(resume)、不执行工具）。
- 证据：Java 定向 66 通过（含 JDBC ports RealDb 5、执行层 7）；Python 18 通过；
  真实 LangGraph + MemorySaver checkpoint E2E **2/2**；Java 全量 **1270/0/0/3**。
- 未做：Java↔Python 全栈“真实任务挂起 → execute → 用户回复续跑”E2E；
  Controller/canonical `run_recovery_requested/run_recovered` 未接；plan/clarify 之外边界仍 fail-closed。

## 2. W6 实载与日志

- Python `/metrics`：`prometheus-client`；`verbot_python_ws_connections` + process_*；
  连接/断开幂等增减；测试 4 passed，回归 96 passed。
- Prometheus：`promtool check rules` → **9 rules**；真实实例加载 3 组 9 条 health=ok，
  `up{job="verbot-ai-python"}=1`、WS/RSS 指标可查。
- Grafana：镜像健康、数据源健康、导入 dashboard 200/回读 200；
  主控用 Playwright 真实渲染截图 `.run/wavec/grafana-dashboard.png`
  （Python 面板 UP；Java 面板 No data，因未起 Java scrape）。
- Spring JSON：新 jar 以 `--logging.config=classpath:logback-json.xml` 实际启动；
  health 200，`java-json.log` **28 行**全部 JSON 可解析、9 字段齐全。
- 主控同步：`VerbotPythonDown` 改为 `up{job="verbot-ai-python"}`，README 改 `/metrics`；
  `environment.yml` 补 `prometheus-client`；promtool 复核 9 rules。
- 未做：真实异常 firing；Grafana Java 面板数据；`/actuator/prometheus` + blackbox 联合实测。

## 3. 全量门禁

| 项 | 结果 |
|---|---|
| Java 全量 | **1270 tests / 0 failures / 0 errors / 3 skipped** |
| Python 主全量 | **2347 passed / 13 skipped / 0 failed**（20m57s） |
| Python 隔离 16 文件 | 全部通过（约 393 passed / 3 skipped） |
| H3 定向 | 66 通过（含 RealDb ports 5） |
| H3 真实 checkpoint | 2/2 |
| Promtool | SUCCESS 9 rules |
| Spring JSON | 28 行、9 字段 |
| Grafana | API 导入/回读 + 真实截图 |
| 契约/迁移 | FAIL=0；新迁移成对 |

## 4. 剩余风险

- H3 执行入口尚未接 Controller/watchdog；canonical 恢复事件未登记。
- 未做真实全栈 plan/clarify 挂起→恢复→用户回复 E2E。
- 告警未构造真实异常 firing；Java `/actuator/prometheus` 未与 Grafana 面板联调。
- 全文日志仍可能含业务 message（编码器不额外加正文，但不做内容脱敏）。
- 所有改动未提交/未推送。