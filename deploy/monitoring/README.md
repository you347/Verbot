# Verbot 监控与日志（W6）

> 范围：Prometheus 抓取配置示例、告警规则与 runbook、Grafana 看板、日志轮转/保留与清理脚本。
> 本文与 `doc/wavec/W6-告警日志报告.md` 配套；后者记录验证结果与未验证项。
> 所有指标名均来自仓库代码（`HarnessMetrics.java` / `ToolCacheMetricsRecorder.java`），
> 未在代码中注册的指标一律未写入规则与看板。

---

## 1. 文件清单

| 文件 | 用途 |
|---|---|
| `prometheus/alerts.yml` | Prometheus rule file（9 条启用规则 + 1 条注释的可选 5xx 规则） |
| `grafana/verbot-dashboard.json` | Grafana 看板（9 个面板，数据源用导入变量 `${DS_PROMETHEUS}`） |
| `../../scripts/prune-logs.ps1` | 按天清理 `.run/logs` 下的**轮转**文件，默认 dry-run |

---

## 2. Prometheus 抓取配置示例

### 2.1 Java（:8082，需显式暴露 actuator 端点）

`/actuator/prometheus` **默认不可达**（`management.endpoints.web.exposure.include` 只有 `health`，
见 `application.yml` §可观测性）。启用方式（二选一，改完必须重启）：

```bash
# 方式 A：环境变量（推荐，不改文件）
set MANAGEMENT_ENDPOINTS_WEB_EXPOSURE_INCLUDE=health,prometheus
# 方式 B：启动参数
java -jar backend-java.jar --management.endpoints.web.exposure.include=health,prometheus
```

> 启用后必须同时做访问控制（反向代理限制内网 / 网关 Basic-Token / 内网网段 ACL）。
> Sa-Token 与 InternalKeyInterceptor **都不覆盖** `/actuator/**`，不能假设「已有鉴权会保护它」。

```yaml
# prometheus.yml 片段
scrape_configs:
  - job_name: verbot-java
    metrics_path: /actuator/prometheus
    scrape_interval: 30s
    static_configs:
      - targets: ["127.0.0.1:8082"]
        labels:
          env: local
    # 如接入网关鉴权，凭据放独立文件，不要写进本仓库：
    # basic_auth:
    #   username: prometheus
    #   password_file: /etc/prometheus/verbot-java.pass
```

### 2.2 Python（:8000，已有 `/metrics`）

W6 已给 `ai-python` 增加 `GET /metrics`（prometheus-client；process_* 与
`verbot_python_ws_connections`）。直接 scrape：

```yaml
  - job_name: verbot-ai-python
    metrics_path: /metrics
    scrape_interval: 30s
    static_configs:
      - targets: ["127.0.0.1:8000"]
```

> 若从外部网络探测（不经内网 scrape），可选 blackbox_exporter
> `deploy/monitoring/blackbox/blackbox.yml`；当前 `VerbotPythonDown` 使用
> `up{job="verbot-ai-python"} == 0`，不依赖 blackbox。

### 2.3 加载规则

```yaml
# prometheus.yml
rule_files:
  - /etc/prometheus/rules/verbot-alerts.yml
```

```bash
# 语法/表达式校验（Prometheus 发行包自带）
promtool check rules alerts.yml
```

---

## 3. 告警规则与阈值

| 告警 | 表达式（简） | for | 严重度 | 阈值依据 |
|---|---|---|---|---|
| `VerbotJavaDown` | `up{job="verbot-java"} == 0` | 2m | critical | 一次 scrape 失败可能只是重启，2 分钟连续失败才算 down |
| `VerbotPythonDown` | `up{job="verbot-ai-python"} == 0` | 2m | critical | scrape `/metrics` 失败；health 仍可人工 curl |
| `VerbotHarnessJobUnknown` | `verbot_harness_jobs{state="unknown"} > 0` | 1m | critical | unknown = 租约过期/执行方失联，副作用不确定，0 容忍 |
| `VerbotHarnessLeaseExpired` | `increase(verbot_harness_job_lease_expired_total[10m]) > 0` | 5m | warning | 租约 30s/心跳 5s，正常不应过期；任意增长即异常 |
| `VerbotHarnessQueueBacklog` | `verbot_harness_jobs{state="queued"} > 20` | 10m | warning | 单用户 queued 上限 20；全局 >20 持续 10m 说明消费不足 |
| `VerbotHarnessCancelStuck` | `verbot_harness_jobs{state="cancel_requested"} > 3` | 10m | warning | 取消正常应在 ≤1 个租约周期（30s）内收口 |
| `VerbotHarnessRetryRejected` | `increase(verbot_harness_job_retry_rejected_total{reason=~"quota\|depth_exceeded"}[15m]) > 10` | 5m | warning | 15 分钟 10 次避免单次误触；not_retryable 属正常拒绝，不计入 |
| `VerbotHarnessSpoolCleanupFailing` | `increase(verbot_harness_job_spool_cleanup_total{result="failure"}[30m]) > 0` | 10m | warning | 清理失败会累积磁盘占用，出现即告警 |
| `VerbotToolCacheHitRatioLow` | `hit/(hit+miss) < 0.10 and rate > 0.01` | 30m | warning | 只有 lookups 一个指标；bypass 不计入分母，缓存关闭不会误报 |

说明：

- `verbot_harness_jobs` 只导出 4 个非终态（queued/running/cancel_requested/unknown），
  终态计数不在指标里，不要按 `state="succeeded"` 之类查询（会永远无数据）。
- 计数器的 Prometheus 名带 `_total`（Micrometer 自动加后缀），如
  `verbot_harness_job.lease.expired` → `verbot_harness_job_lease_expired_total`；
  `verbot_tool_cache.lookups` → `verbot_tool_cache_lookups_total`。测试
  `HarnessMetricsTest#prometheusExportNames` 已锁定这些导出名。
- summary 类指标没有分位数（未开 histogram），看板只用 `_sum/_count` 求均值。
- **5xx 率**：`alerts.yml` 末尾有一段注释规则。本仓库（Spring Boot 4.0.8）尚未实测
  Micrometer 导出的 HTTP 指标是否仍叫 `http_server_requests_seconds_count`，因此默认不启用。
  确认命令：暴露端点后 `curl -s http://localhost:8082/actuator/prometheus | Select-String http_server`。

---

## 4. 告警处置 runbook

### 4.1 VerbotJavaDown

1. `Invoke-RestMethod http://localhost:8082/actuator/health` 是否 200/UP；
2. 进程/容器是否存活（`docker ps` 或 `Get-Process java`）；
3. 若健康但抓取失败：检查 `MANAGEMENT_ENDPOINTS_WEB_EXPOSURE_INCLUDE` 是否含 `prometheus`，
   以及反代 ACL 是否放行了 Prometheus 的源 IP；
4. 启动失败看 `.run/logs/java.log`：端口占用（8082）、MySQL 3307、Redis 6380/密码；
5. 恢复后确认 `up` 回到 1，并检查 `VerbotHarnessJobUnknown` 是否被伴随触发。

### 4.2 VerbotPythonDown

1. `Invoke-RestMethod http://localhost:8000/health`；
2. 看 `.run/logs/ai.jsonl`（JSON Lines）最后若干行：模型密钥缺失、Redis 连接、依赖导入错误；
3. 若只是 `/health` 超时：`/health` 在就绪阶段会读 skills/DB，检查 MySQL/Redis 是否先于 Python 恢复；
4. 恢复后注意：Python 重启可能造成 Harness Job 租约过期 → 关注 `VerbotHarnessLeaseExpired` / `unknown`。

### 4.3 VerbotHarnessJobUnknown（P0，禁止直接重跑）

1. 查询 DB：`SELECT id, state, retry_depth, lease_expires_at, spool_ref FROM harness_jobs WHERE state='unknown';`
2. 对照 `tool_executions` / `tool_execution_attempts` 账本与 `.run/harness-spool/<job_id>/` 输出，
   判断命令是否已产生副作用；
3. 有副作用或无法判断 → 人工标记失败并通知用户，**不要自动重试**；
4. 确认无副作用后可人工重试（会产生 `retry_depth+1` 的新 Job，受 `depth_exceeded` 上限约束）；
5. 若短时间大量 unknown：优先查 Python 进程是否被 OOM/重启、心跳线程是否被长任务阻塞。

### 4.4 VerbotHarnessLeaseExpired

1. 看 `from_state`：`running` 多为执行方卡死/被杀，`cancel_requested` 多为取消失败；
2. 看板「心跳间隔偏差均值」是否同步抬升；
3. 检查 Python 日志中 claim/heartbeat 报错、GC/CPU 饱和、是否多 worker 共用同一 Job；
4. 与 unknown 告警联动：过期清扫的下一站就是 unknown。

### 4.5 VerbotHarnessQueueBacklog

1. 看板确认 `running` 是否已达 `max-concurrent=8`（或单用户 2）；
2. 检查 Python 是否在 claim（内部接口 `/api/v1/internal/harness/jobs/claim` 日志）；
3. 是否有长任务占满槽位（默认 900s，硬上限 3600s），必要时取消低优先级 Job；
4. 持续积压时新提交会被 `max-queued-per-user=20` 拒绝，属于预期保护。

### 4.6 VerbotHarnessCancelStuck

1. 查这些 Job 的 `cancel_requested_at` 与执行方最后心跳；
2. Python 侧 `kill` 是否确认（容器/进程是否真的退出）；
3. 前端在 Java 未确认 Job 终态前不得展示「已停止」（stop_error=harness_jobs_not_confirmed 时提示"停止未确认"）；
4. 手工将长期无心跳的 Job 置 unknown/失败，并记录审计。

### 4.7 VerbotHarnessRetryRejected

1. `reason="quota"`：并发配额耗尽，先消化积压/失联 Job，再让用户重试；
2. `reason="depth_exceeded"`：重试深度已达契约上限 3，引导用户新建任务而不是继续重试；
3. `not_retryable` 不在告警范围内（业务上本就不允许重试）。

### 4.8 VerbotHarnessSpoolCleanupFailing

1. 检查 `.run/harness-spool` 磁盘余量与目录权限（容器内 `/spool`）；
2. 是否有文件被其它进程占用（Windows 上用 `handle.exe` 或资源监视器）；
3. 清理失败只保留 spool_ref（不丢 Job 行），修复权限后下轮自动重试；
4. 长期失败会触发磁盘告警，必要时手工删除过期 Job 目录并记录。

### 4.9 VerbotToolCacheHitRatioLow

1. 确认只读工具缓存开关与 TTL（`harness.cache.tool-results.*`）；
2. 看 bypass 占比：若 bypass 占绝大多数，说明大量调用不满足缓存条件（非只读/含权限上下文）；
3. 检查缓存键是否包含时间戳、随机数或整段提示词，导致永远 miss；
4. 缓存本来关闭时不会触发（分母只含 hit|miss）。

---

## 5. Grafana 导入

1. Grafana → Dashboards → Import → 上传 `grafana/verbot-dashboard.json`；
2. 导入页选择 `DS_PROMETHEUS`（文件使用 `${DS_PROMETHEUS}` 变量，不硬编码数据源 UID）；
3. 面板：Java/Python UP、缓存命中率、Jobs by state、重试/拒绝、租约过期、
   心跳偏差均值、spool 清理、缓存 lookups；
4. **JVM/HTTP 面板未内置**：`jvm_*` / `http_server_requests_*` 在本仓库未实测导出名，
   确认后再自行添加，避免看板长期 "No data"。

---

## 6. 日志保留策略

| 日志 | 文件 | 轮转 | 上限估算 | 产生方 |
|---|---|---|---|---|
| Java 文本 | `.run/logs/java.log` | 100MB × 7（`java.1.log`~`java.7.log`） | ≈800MB | `logback-spring.xml`（默认） |
| Java JSON | `.run/logs/java-json.log` | 100MB × 7（`java-json.1.log`~`java-json.7.log`） | ≈800MB | `logback-json.xml`（显式启用） |
| Python JSON | `.run/logs/ai.jsonl` | 50MB × 5（`ai.jsonl.1`~`ai.jsonl.5`） | ≈300MB | `app/core/logging_config.py` |
| 外部/脚本日志 | `.run/logs/*.log` | 不轮转，按天清理 | 取决于跑批 | e2e/CI/手工重定向 |

说明：

- 前三种由应用自身轮转，**不需要**脚本删除；`prune-logs.ps1` 只处理轮转备份
  （`java.[n].log`、`java-json.[n].log`、`ai.jsonl.[n]`），永远跳过活动文件
  （`java.log` / `java-json.log` / `ai.jsonl`）。
- 外部日志（`java.out.log`、`e2e-*.log` 等）按天清理：默认保留 14 天，每日 03:30 执行。
- 日志目录可用环境变量 `VERBOT_LOG_DIR` 覆盖（两侧一致），容器内不要把日志写进只读层。

### 6.1 清理脚本用法

```powershell
# 预演（默认，仅打印，不删除）
.\scripts\prune-logs.ps1
.\scripts\prune-logs.ps1 -Days 7

# 真正删除（必须显式 -Confirm）
.\scripts\prune-logs.ps1 -Days 7 -Confirm

# 指定目录 / 自定义轮转模式（-like 通配符）
.\scripts\prune-logs.ps1 -LogDir D:\verbot\.run\logs -Days 30 -Confirm
.\scripts\prune-logs.ps1 -Patterns 'java.[0-9]*.log','ai.jsonl.[0-9]*' -Confirm
```

安全语义：

- 默认 dry-run，退出码 0；只有 `-Confirm` 才调用 `Remove-Item`；
- 活动日志白名单硬编码（`java.log` / `java-json.log` / `ai.jsonl` / `ai.log`），即使匹配模式也不会删除；
- 默认只匹配应用轮转文件；要按天清理外部脚本日志（`java.out.log`、`e2e-*.log` 等），
  显式传 `-Patterns '*.log'`（活动文件仍在白名单内）；
- 只删除 `LastWriteTime` 早于 `now - Days` 的**文件**，不递归、不删目录；
- 删除失败逐条报告并返回退出码 1，便于计划任务告警。

### 6.2 每日计划任务（Windows）

```powershell
schtasks /Create /SC DAILY /ST 03:30 /TN "Verbot\PruneLogs" /TR ^
 "powershell -NoProfile -ExecutionPolicy Bypass -File C:\path\to\Verbot\scripts\prune-logs.ps1 -Days 14 -Confirm"
```

Linux 可用 cron：`30 3 * * * /usr/bin/pwsh -NoProfile -File /opt/verbot/scripts/prune-logs.ps1 -Days 14 -Confirm`。

---

## 7. Java JSON 日志（可选，默认不启用）

默认 `logback-spring.xml` 保持可读文本格式不变。需要 JSON（采集到 Loki/ES）时显式切换：

```bash
java -jar backend-java.jar --logging.config=classpath:logback-json.xml
# 或环境变量
set LOGGING_CONFIG=classpath:logback-json.xml
```

- 输出文件 `${VERBOT_LOG_DIR:-.run/logs}/java-json.log`，100MB × 7；
- 每行固定字段：`time` / `level` / `logger` / `message` / `run_id` / `task_id` / `tool` / `event` / `exception`；
  MDC 缺失时为空串；不输出线程名、参数数组、MDC 全量等额外字段；
- 编码器：`com.verbot.common.logging.JsonLogEncoder`（使用项目已有 Jackson，无新增 Maven 依赖）；
- 已知限制：使用 `logging.config` 后，Spring Boot 对 `logging.level.*` 的自动覆盖行为与默认
  `logback-spring.xml` 不完全一致；需要时在 `logback-json.xml` 中显式声明 `<logger>` 级别。

---

## 8.1 崩溃上报与远程可观测性（2026-12-21）

| 能力 | 说明 |
|---|---|
| 本地崩溃包 | Java/Python 未处理异常、线程未捕获异常、前端错误 → 脱敏 JSON 写入 `${VERBOT_CRASH_REPORT_DIR:-.run/crash}`（默认保留 100 个）；含 `report_id/timestamp/source/kind/message/stack/context`，不含请求体/记忆正文/Token |
| Prometheus 指标 | Java `verbot_crash_total{source,kind}`（需暴露 `/actuator/prometheus`）；Python `verbot_python_crashes_total{kind}`（`/metrics` 已有） |
| 前端入口 | `POST /api/v1/telemetry/crash`（免登录，按 IP 60 次/分限流，DTO 长度上限，服务端再次脱敏）；客户端 10 秒去重、每分钟最多 8 条 |
| 可选远端上报 | 配置 `VERBOT_CRASH_REPORT_URL`（+可选 `VERBOT_CRASH_REPORT_TOKEN`）后 Java/Python 异步 POST 到收集端；**默认关闭**（留空 = 仅本地），失败静默不阻断业务 |
| 建议告警 | `increase(verbot_python_crashes_total[15m]) > 0` 或 `increase(verbot_crash_total[15m]) > 0` 触发排查；重新打开 `alerts.yml` 时按实际暴露指标加入 |

---

## 8. 未验证项 / 限制

1. 未启动 Prometheus 实际加载 `alerts.yml`；仅做 YAML 解析与表达式静态检查，
   `promtool check rules` 需在部署环境执行。
2. `http_server_requests_seconds_count` 名称未在本仓库实测，5xx 规则默认注释。
3. Python 无 `/metrics`，`VerbotPythonDown` 只代表 `/health` 不可达，不代表业务指标异常。
4. Grafana 看板未在真实 Grafana 实例导入渲染；JSON 仅做结构校验。
5. `prune-logs.ps1` 只做 dry-run 验证，未在真实轮转文件上执行删除。