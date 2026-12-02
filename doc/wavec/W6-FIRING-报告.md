# W6 实载补口子报告（Firing / Java Scrape / JSON 脱敏）

- 仓库：`C:\Users\Lenovo\Desktop\Verbot`
- 基线：HEAD `110dc7f`
- 执行时间：2026-12-01
- 工作树说明：仅改动本报告允许的文件；未触碰其它 Lane 的未提交改动，未提交/推送/stash/clean。

---

## 1. 结论速览

| 项 | 结果 | 证据 |
|---|---|---|
| JSON 日志正文脱敏 | 代码 + 测试完成；`JsonLogEncoderTest` 5/5、全量 Java 1277/0 通过；新 jar 运行时以 `logback-json.xml` 启动，9 字段 JSON 行且无密钥泄漏 | `JsonLogEncoder.java`、`JsonLogEncoderTest.java`、`.run/h3-e2e-json.log` |
| 告警真实 firing | 先以临时 fixture 验证规则引擎；随后**真实 Java 指标**（MySQL `harness_jobs.state=unknown` → `/actuator/prometheus`）经 Prometheus 抓取后 `VerbotHarnessJobUnknown` 进入 `firing`（gate PASS=4） | `.run/wavec/w6-real-firing.json`、`.run/w6-alert-all-rules.log` |
| 9 条规则覆盖 | `promtool test rules alerts_test.yml`：9/9 规则在确定性时间序列下触发成功 | `deploy/monitoring/prometheus/alerts_test.yml` |
| Java `/actuator/prometheus` | HTTP 200，含 `verbot_harness_jobs` 4 个状态 + 54 行 `jvm_*` | `.run/wavec/java-actuator-prometheus.txt` |
| Prometheus 抓取 Java | `up{job="verbot-java"}=1`，target health=up | `.run/wavec/w6-prom-targets.json` |
| Grafana Java 面板 | 原看板 Java UP=UP；临时 Java 面板显示 Harness unknown=0、JVM heap=87MiB 且 JVM 曲线有数据 | `.run/wavec/grafana-java-w6.png`、`grafana-original-dashboard.png` |
| 未验证项 | 除 unknown 外的规则未在真实业务负载下逐一制造条件（规则层已 promtool 全触发） | 见 §6 |

---

## 2. JSON 日志正文脱敏（代码 + 测试）

### 2.1 实现位置

- `backend-java/src/main/java/com/verbot/common/logging/JsonLogEncoder.java`
  - 仅处理 `message` 与 `exception` 两个正文字段；
  - 9 字段结构（`time/level/logger/message/run_id/task_id/tool/event/exception`）不变；
  - 不新增依赖，仍使用项目自带 Jackson 3 / logback；
  - 编码失败兜底行不变。

### 2.2 脱敏规则

替换值统一为 `<redacted>`；键值型规则保留键名，便于定位。

| 规则 | 覆盖示例 | 替换结果 |
|---|---|---|
| `Authorization: Bearer/Basic <credential>` | `Authorization: Bearer eyJ...` | `Authorization: Bearer <redacted>` |
| 键值对（大小写不敏感） | `token=`、`ticket=`、`password=`、`api_key=`、`secret=`、`client_secret=`、`access_token=`、`refresh_token=`、`auth_token=` | `token=<redacted>` 等，保留键名 |
| `dmak_` 前缀 | `dmak_ABCDEF123456` | `<redacted>` |
| `sk-` 前缀 | `sk-proj-abcdefgh12345678` | `<redacted>` |
| JWT | `eyJ....eyJ....c2ln...` | `<redacted>` |
| 长 hex | 32 字符以上十六进制（AES/SHA-256/HMAC 常见形态） | `<redacted>` |
| 长密钥样式 | 40 字符以上、字母数字下划线连字符且同时含字母与数字 | `<redacted>` |

处理顺序：Authorization → 键值对 → `dmak_`/`sk-` → JWT → 长 hex → 长密钥样式，避免已替换的 `<redacted>` 被二次匹配。

### 2.3 测试

新增：`backend-java/src/test/java/com/verbot/common/logging/JsonLogEncoderTest.java`

覆盖：
- 固定 9 字段、普通正文原样保留；
- `token/ticket/password/api_key/refresh_token/Authorization` 脱敏且保留键名；
- `dmak_`、`sk-`、JWT、长 hex、长密钥样式；
- `exception` 堆栈正文脱敏；
- `null` 事件不产出内容。

验证方式（已运行 Maven）：
- `mvn -Dtest=JsonLogEncoderTest test`：5/5 通过；
- 全量 `mvn test`：1277 tests / 0 failures（201 skipped）；
- 新 jar 以 `--logging.config=classpath:logback-json.xml` 真实启动（H3 恢复 E2E）：
  - 控制台/文件为 9 字段 JSON 行（`time/level/logger/message/run_id/task_id/tool/event/exception`）；
  - `json-log-no-secret` 通过：INTERNAL_KEY、MySQL 口令、JWT secret、API Key secret、token
    均未出现在日志文本中；证据 `.run/h3-e2e-json.log`。

> 测试密钥均为示例/随机值，未读取或打印任何真实环境密钥。

---

## 3. 告警真实 firing

### 3.1 环境与配置

- Prometheus 容器：`prom/prometheus:latest`，宿主机 `127.0.0.1:19090`；
- 规则文件：真实挂载 `deploy/monitoring/prometheus/alerts.yml` → `/etc/prometheus/rules/alerts.yml`；
- 临时配置：`.run/wavec/prometheus-firing.yml`；
- 临时指标服务：`.run/wavec/w6_fixture_server.py`（`:18081/metrics`）；
- `promtool check rules`：`SUCCESS: 9 rules found`（`.run/wavec/w6-promtool-check.txt`）。

抓取目标（均 up）：
- `prometheus` → `127.0.0.1:9090`
- `verbot-harness-fixture` → `host.docker.internal:18081`（临时 unknown=1）
- `verbot-java` → `host.docker.internal:18084/actuator/prometheus`（真实 Java）

### 3.2 firing 证据

规则：

```yaml
alert: VerbotHarnessJobUnknown
expr: verbot_harness_jobs{state="unknown"} > 0
for: 1m
labels:
  severity: critical
  component: harness
```

临时 fixture 暴露：

```text
verbot_harness_jobs{state="unknown"} 1
```

`/api/v1/alerts` 实际返回（`.run/wavec/w6-prom-alert-firing.json`）：

- `alertname=VerbotHarnessJobUnknown`
- `state=firing`
- `severity=critical`
- `component=harness`
- `job=verbot-harness-fixture`
- `instance=host.docker.internal:18081`
- `state=unknown`（指标标签）
- `value=1e+00`
- `activeAt=2026-12-01T13:34:06.888537248Z`

`/api/v1/query?query=ALERTS{alertname="VerbotHarnessJobUnknown"}` 返回：

- `ALERTS{alertstate="firing",alertname="VerbotHarnessJobUnknown",severity="critical",component="harness",...} 1`

> 说明：firing 的 `unknown=1` 来自临时 fixture（用于验证规则引擎与真实 rule file 加载）；真实 Java 进程本次 `unknown=0`，未在 DB 中制造 unknown Job。规则、加载方式、抓取链路均为真实，指标源为临时 fixture，详见 §6。

### 3.3 真实 Java 指标 firing（后续补口）

脚本：`scripts/gate_w6_alert_e2e.py`（一次性 MySQL/Redis/Java + Prometheus 容器）。

1. Java 以 `verbot.harness.jobs.enabled=true` 启动，日志/指标真实；
2. MySQL `harness_jobs` 插入一条 `state=unknown` 的真实 Job 行；
3. Java `/actuator/prometheus` 出现
   `verbot_harness_jobs{application="verbot-backend",state="unknown"} 1.0`；
4. Prometheus 以仓库真实 `deploy/monitoring/prometheus/alerts.yml` 加载规则，
   `metrics_path=/actuator/prometheus` 抓取真实 Java；
5. `VerbotHarnessJobUnknown` 进入 `firing`，`value=1e+00`，
   `activeAt=2026-12-01T14:13:46Z`；证据 `.run/wavec/w6-real-firing.json`。

结果：`W6 ALERT RESULT PASS=3 FAIL=0`（metric/ready/firing）。

---

### 3.5 9 条规则确定性触发（promtool）

`deploy/monitoring/prometheus/alerts_test.yml` 覆盖：

- `VerbotJavaDown` / `VerbotPythonDown`（up=0 持续 2m）
- `VerbotHarnessJobUnknown`、`VerbotHarnessLeaseExpired`、`VerbotHarnessQueueBacklog`、
  `VerbotHarnessCancelStuck`、`VerbotHarnessRetryRejected`、`VerbotHarnessSpoolCleanupFailing`
- `VerbotToolCacheHitRatioLow`（hit/miss rate 比值 + `for 30m`）

```text
docker run --rm -v deploy/monitoring/prometheus:/rules \
  --entrypoint promtool prom/prometheus:latest test rules /rules/alerts_test.yml
→ SUCCESS
```

`gate_w6_alert_e2e.py` 已把该测试纳入门禁（PASS=4）。

---

## 4. Java scrape

### 4.1 启动

- jar：`backend-java/target/verbot-backend-0.0.1-SNAPSHOT.jar`（文件时间 2026-12-01 00:35，构建早于本次脱敏改动）；
- 启动参数：`--server.port=18084 --spring.profiles.active=dev --management.endpoints.web.exposure.include=health,prometheus`；
- dev MySQL `127.0.0.1:3307`、Redis `127.0.0.1:6380`；
- 健康检查：`/actuator/health` 返回 `status=UP`。

### 4.2 `/actuator/prometheus`

- HTTP 200，约 30,492 bytes；
- `verbot_harness_jobs` 四个状态均为 0：

```text
verbot_harness_jobs{application="verbot-backend",state="cancel_requested"} 0.0
verbot_harness_jobs{application="verbot-backend",state="queued"} 0.0
verbot_harness_jobs{application="verbot-backend",state="running"} 0.0
verbot_harness_jobs{application="verbot-backend",state="unknown"} 0.0
```

- `jvm_*`：`jvm_memory_used_bytes` 等 54 行；
- 原始文本：`.run/wavec/java-actuator-prometheus.txt`。

### 4.3 Prometheus 抓取结果

- `up{job="verbot-java"} = 1`；
- target `host.docker.internal:18084` health=`up`，lastError 为空；
- 证据：`.run/wavec/w6-prom-targets.json`、`.run/wavec/w6-prom-up-query.json`；
- `verbot_harness_jobs` 同时返回 Java 真实序列与 fixture 序列（`.run/wavec/w6-prom-java-jobs-query.json`）。

---

## 5. Grafana

### 5.1 原看板导入

- `grafana/grafana:latest`，宿主机 `127.0.0.1:13000`；
- 数据源：`w6-prom` → `http://host.docker.internal:19090`；
- 导入 `.run/wavec/grafana-import.json`：HTTP 200，UID `verbot-harness-w6`；
- `dashboard_read` HTTP 200，面板 datasource 已正确替换为 `w6-prom`；
- Java UP 面板显示 **UP**（`up{job="verbot-java"}=1`）；
- 原看板没有 JVM 面板；其 Harness Jobs 时间序列面板在当前 Grafana 版本显示 No data，但同一查询经 Grafana 数据源代理与 `/api/ds/query` 均返回 8 个序列 × 3 个点（详见 §6）。

截图：
- `.run/wavec/grafana-original-dashboard.png`（原看板：Java UP=UP，Python No data）

### 5.2 临时 Java 面板（补充证据）

为确认 `verbot_harness_jobs` 与 JVM 面板非 No data，额外生成并导入临时看板：
- `.run/wavec/grafana-java-import.json`
- UID：`verbot-w6-java-temp`

面板结果（Playwright + 系统 Edge，headless）：
- Java scrape UP：**1**
- Harness unknown Jobs (Java)：**0**
- JVM heap used (Java)：**87 MiB**
- JVM memory used (Java)：7 条时间序列有可见曲线

截图：
- `.run/wavec/grafana-java-w6.png`（最终 Java 面板证据）
- `.run/wavec/grafana-java-w6-temp.png`（同一截图原文件）

Grafana 数据源代理查询证据：
- `.run/wavec/w6-grafana-ds-query.json`（`java_up`/`harness_jobs`/`jvm_memory` 均返回数据）

---

## 6. 未验证项 / 限制

1. **Maven 与运行时已复验**：`JsonLogEncoderTest` 5/5、全量 Java 1277/0；新 jar 已用
   `logback-json.xml` 真实启动并通过 9 字段/无密钥断言（`.run/h3-e2e-json.log`）。
   原 §5 的 scraper/Grafana 证据仍来自旧 jar，但只依赖指标端点，与本次编码器改动无关。
2. **firing 已完成真实指标补口**：§3.2 的 fixture 仅用于规则引擎验证；§3.3 已用真实 Java
   `/actuator/prometheus`（MySQL `harness_jobs.state=unknown`）完成 firing（`gate_w6_alert_e2e.py`）。
3. **9 条规则已全部规则层触发**：`alerts_test.yml` 用 `promtool test rules` 对 9 条规则
   逐一构造指标与 `for` 时间窗，`SUCCESS`；未在真实业务负载下逐一制造其余 8 条条件。
4. **原看板 Harness Jobs 面板显示 No data**：Grafana 面板请求已返回 8 个序列（每序列 3 个采样点），但当前 Grafana 版本未渲染出折线；未修改 `deploy/monitoring/grafana/verbot-dashboard.json`。Java UP stat 面板正常显示 UP。临时 Java 面板已证明 `verbot_harness_jobs` 与 JVM 指标可正常展示。
5. **Grafana/JVM 面板**：仓库原看板未内置 JVM 面板（README 已注明），本次用临时看板补充验证，不代表原看板新增 JVM 面板。
6. **清理**：`w6-firing-prometheus`、`w6-java-grafana` 容器已删除；Java 临时进程已停止；`verbot-mysql`/`verbot-redis` 已恢复为停止状态。

---

## 7. 文件清单

修改/新增（允许范围内）：

- `backend-java/src/main/java/com/verbot/common/logging/JsonLogEncoder.java`
- `backend-java/src/test/java/com/verbot/common/logging/JsonLogEncoderTest.java`
- `doc/wavec/W6-FIRING-报告.md`

`.run/wavec` 临时配置/证据：

- `deploy/monitoring/prometheus/alerts_test.yml`（9 条规则 promtool 测试）
- `prometheus-firing.yml`
- `w6_fixture_server.py`、`w6_live_verify.py`、`w6_stack_up.py`、`w6_grafana_debug.py`、`w6_grafana_temp_dashboard.py`
- `w6-prom-alert-firing.json`、`w6-prom-alerts.json`、`w6-prom-alerts-state.json`、`w6-prom-rules.json`、`w6-prom-targets.json`、`w6-prom-java-jobs-query.json`、`w6-promtool-check.txt`
- `java-actuator-prometheus.txt`、`w6-live-result.json`
- `w6-grafana-ds-query.json`、`w6-dashboard-read.json`
- `grafana-java-import.json`、`grafana-java-w6.png`、`grafana-java-w6-temp.png`、`grafana-original-dashboard.png`
- `compile-check/`（javac + smoke 产物）