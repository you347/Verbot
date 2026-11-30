# W6 实载报告：Python /metrics、Prometheus、Grafana、Spring JSON 日志

> 执行日期：2026-12-01（本地时区）
> 仓库：`C:\Users\Lenovo\Desktop\Verbot`，HEAD `f713cf0`（未提交、未推送）
> 环境：Windows / Docker 29.9.2 / Python 3.14.7（`C:\Users\Lenovo\AppData\Local\Programs\Python\Python314\python.exe`）
> 边界：只改本卡允许的文件；未运行 Maven；未触碰其他 Lane 的并行改动。

---

## 1. 变更文件

| 文件 | 变更 |
|---|---|
| `ai-python/requirements.txt` | 新增 `prometheus-client`（可观测性小节，显式声明） |
| `ai-python/app/core/metrics.py` | 新增：`verbot_python_ws_connections` Gauge + `process_*` 导出 + `render_metrics()` |
| `ai-python/app/main.py` | 注册 `GET /metrics`（`generate_latest`，Prometheus Content-Type） |
| `ai-python/app/routers/ws.py` | `ConnectionManager.connect/disconnect/close_all` 幂等增减连接数 Gauge |
| `ai-python/tests/test_metrics.py` | 新增 4 个用例 |
| `doc/wavec/W6-LIVE-报告.md` | 本报告 |
| `.run/wavec/**` | 临时配置与证据（未提交） |

实现说明（真实数据，无编造）：

- `prometheus_client` 0.26 自带的 `ProcessCollector` **只读 `/proc`**，在 Windows 下 `collect()` 返回空，
  `/metrics` 不会出现 `process_*`。`metrics.py` 因此仅在默认收集器无数据时注册一个 **psutil 实现**
  （`process_virtual_memory_bytes` / `process_resident_memory_bytes` / `process_start_time_seconds` /
  `process_cpu_seconds_total` / `process_num_threads` / Windows 句柄数 `process_open_fds`），
  Linux 下仍走 prometheus_client 原生收集器，不会重复导出。
- **未提供** `verbot_python_jobs_total{state}`：Job 权威状态机在 Java `harness_jobs`；Python `JobManager`
  只暴露本地 `active_job_ids`，没有可安全映射 `queued/cancel_requested/unknown` 的状态快照，且
  `app/jobs/manager.py` 不在本卡可改范围。硬造 label 会污染告警，故本期只做 WS + process。

---

## 2. Python `/metrics`（真实）

### 2.1 单元测试

命令（在 `ai-python/` 下）：

```bash
python -m pytest tests/test_metrics.py -q -p no:cacheprovider
```

结果：**4 passed, 13 warnings in 0.89s**。

回归（连接管理相关既有用例）：

```bash
python -m pytest tests/test_ws_auth.py tests/test_v2a6_ws_ticket.py tests/test_health.py tests/test_ws_job_events.py -q
```

结果：**96 passed, 14 warnings in 1.65s**。

### 2.2 进程实跑

`uvicorn app.main:app --host 127.0.0.1 --port 18080` 启动后：

```text
GET /metrics  -> http=200  type=text/plain; version=1.0.0; charset=utf-8  bytes=2097
python_info{implementation="CPython",...,version="3.14.7"} 1.0
verbot_python_ws_connections 0.0
process_virtual_memory_bytes 5.92986112e+08
process_resident_memory_bytes 1.09129728e+08
process_start_time_seconds 1.796055915515102e+09
process_cpu_seconds_total 1.109375
process_num_threads 25.0
process_open_fds 246.0
```

说明：`prometheus_client` 0.26 的 `CONTENT_TYPE_LATEST` 为 `text/plain; version=1.0.0; charset=utf-8`
（新标准格式）；本次实际抓取用的 Prometheus 3.16.0 可正常解析（见 §3）。

---

## 3. Prometheus 实载

镜像：`prom/prometheus:latest` 拉取成功（Prometheus **3.16.0**）。

### 3.1 规则校验

```bash
docker run --rm --entrypoint /bin/promtool \
  -v <repo>/deploy/monitoring/prometheus:/rules:ro \
  prom/prometheus:latest check rules /rules/alerts.yml
```

```text
Checking /rules/alerts.yml
  SUCCESS: 9 rules found
```

### 3.2 最小实例加载（规则 + 自抓 + Python 真实 target）

临时配置：`.run/wavec/prometheus.yml`（`rule_files` 挂载真实 `alerts.yml`；self-scrape；
`job=verbot-ai-python` 抓 `host.docker.internal:18080/metrics`）。容器名 `verbot-w6-live-prometheus`，
端口 19090。

```text
/-/ready -> "Prometheus Server is Ready."（启动约 2s）
/api/v1/rules?type=alert:
  3 个 group（verbot-availability / verbot-harness-jobs / verbot-tool-cache）
  9 条 alerting 规则，全部 health=ok，file=/etc/prometheus/rules/alerts.yml
  VerbotJavaDown, VerbotPythonDown, VerbotHarnessJobUnknown, VerbotHarnessLeaseExpired,
  VerbotHarnessQueueBacklog, VerbotHarnessCancelStuck, VerbotHarnessRetryRejected,
  VerbotHarnessSpoolCleanupFailing, VerbotToolCacheHitRatioLow
/api/v1/targets:
  prometheus          http://127.0.0.1:9090/metrics          health=up
  verbot-ai-python    http://host.docker.internal:18080/metrics health=up
/api/v1/query:
  up{job="verbot-ai-python"} = 1
  verbot_python_ws_connections{job="verbot-ai-python"} = 0
  process_resident_memory_bytes{job="verbot-ai-python"} = 109637632
```

容器已清理（`docker rm -f`；`docker ps` 无 `verbot-w6-live-*`）。

---

## 4. Grafana 导入（API 实载）

镜像：`grafana/grafana:latest` 拉取成功（Grafana **13.3.2**）。容器 `verbot-w6-live-grafana`，
端口 13000，匿名 Admin（一次性测试容器，未使用任何真实凭据）。

```text
GET /api/health -> {"database":"ok","version":"13.3.2",...}
POST /api/datasources（uid=w6-prom, url=http://host.docker.internal:19090）-> 200 Datasource added
GET  /api/datasources/uid/w6-prom/health -> 200 "Successfully queried the Prometheus API."
POST /api/dashboards/import（inputs: DS_PROMETHEUS -> w6-prom）-> 200
  {"uid":"verbot-harness-w6","title":"Verbot Harness & Tool Cache","imported":true,...}
GET  /api/dashboards/uid/verbot-harness-w6 -> 200
  title=Verbot Harness & Tool Cache, uid=verbot-harness-w6, version=1, panels=9
  数据源引用解析为 w6-prom；响应中不存在未解析的 ${DS_PROMETHEUS}
```

**结论：API 导入通过；未做像素渲染/截图**（Grafana 未装 image renderer，不以 API 结果冒充视觉验证）。
容器已清理。

---

## 5. Spring Boot JSON 日志启动验证（阻塞：jar 过期）

事实：

| 项 | 值 |
|---|---|
| jar | `backend-java/target/verbot-backend-0.0.1-SNAPSHOT.jar` |
| jar 时间 | 2026-11-30 19:33:09 |
| HEAD 提交时间 | 2026-12-01 00:18:35（`f713cf0` W6 JSON 日志） |
| jar 内 `BOOT-INF/classes/logback-json.xml` | **不存在** |
| jar 内 `BOOT-INF/classes/com/verbot/common/logging/JsonLogEncoder.class` | **不存在** |
| `target/classes/` 对应文件 | 存在（2026-12-01 00:11/00:13，晚于 jar） |

结论：当前 jar 是 W6 JSON 日志提交**之前**的产物，`--logging.config=classpath:logback-json.xml`
会因资源缺失失败。**未启动 Spring、未伪造 JSON 日志**；标记「**待主控打包后启动**」。
按约束未运行 Maven（另一 Lane 占用构建）。

---

## 6. 环境/网络阻塞

- Docker 镜像拉取：`prom/prometheus`、`grafana/grafana` 均成功，无网络阻塞。
- Python 环境补充：向 Python314 安装了 `prometheus-client 0.26.0`（测试/实跑依赖）。
  **`ai-python/environment.yml`（conda 主清单）未同步**（不在本卡可改范围），需主控补登。
- 未使用任何真实密钥；Grafana 用匿名 Admin 临时容器，Prometheus 临时配置无凭据。

---

## 7. 未验证项 / 需主控处理

1. **Spring JSON 日志运行时**：主控已用新 jar 实际启动（随机端口 18084），
   `java-json.log` **28 行**全部 JSON 可解析、9 字段齐全，health 200。
2. **`/metrics` 的 WS 连接数在真实握手下的变化**：仅单测覆盖 connect/disconnect/close_all 的幂等增减，
   未在真实 ticket 握手链路上做压测。
3. **告警触发行为**：9 条规则已验证加载且 `health=ok`，但未构造真实异常数据触发 firing。
4. **Grafana 像素渲染**：主控已用 Playwright + 系统 Edge 打开真实 Grafana 看板并截图
   `.run/wavec/grafana-dashboard.png`（Python 面板 **UP**；Java 面板 No data，因未起 Java scrape）；
   导入/回读仍为 200，面板 DOM 正常。
5. **Java `/actuator/prometheus` 与 blackbox_exporter**：本次未起 Java scrape，`up{job="verbot-java"}` 未实测；
   Python 已改用 `/metrics` + `up{job="verbot-ai-python"}`（主控已同步 README/告警并重跑 promtool 9 rules）。
6. **文档已同步（主控）**：`deploy/monitoring/README.md` 与 `alerts.yml` 已改为
   scrape `/metrics`、`VerbotPythonDown` 使用 `up{job="verbot-ai-python"}`；
   blackbox 保留为外部探测可选。`promtool check rules` 通过 9 rules。
7. **conda 主清单**：`ai-python/environment.yml` 已补 `prometheus-client`。

---

## 8. 证据文件（`.run/wavec/`）

| 文件 | 内容 |
|---|---|
| `prometheus.yml` | 临时 Prometheus 配置 |
| `promtool-check.txt` | `SUCCESS: 9 rules found` |
| `python-metrics.txt` | 实跑 `/metrics` 原文 |
| `prom-rules.json` / `prom-targets.json` | 规则与 target 状态 |
| `prom-query-{up,ws,rss}.json` | 抓取后查询结果 |
| `prom-buildinfo.json` | Prometheus 3.16.0 |
| `grafana-datasource.json` / `grafana-import.json` / `grafana-import-response.json` | 导入请求/响应 |
| `grafana-dashboard-read.json` / `grafana-ds-health.json` | 导入后回读与数据源健康 |