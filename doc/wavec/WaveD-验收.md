# Wave D 验收汇总（2026-12-01）

- 基线：`4598a61`（已推送）
- 范围：H3-02 恢复资格判定、W6 告警规则与日志保留
- 状态：**未提交/未推送**

## 1. 交付

### H3-02 · 恢复资格判定

- 新增 `com.verbot.harness.recovery.eligibility`：
  - `RecoveryEligibilityPorts`（task/run/mandate/checkpoint/history 只读端口）
  - `RecoveryEligibilityService`（无状态纯评估器）
  - `RecoveryDecision`（allowed/reasonCode/policy/evidence；不生成 target_run_id）
- 规则：task `waiting_input`、源 run `ended`、无其它 active run、Mandate 有效、
  checkpoint 恰 1 个中断且边界 clean/waiting_input、无 unknown/未完成非幂等写、
  同源/同原因最多自动恢复 1 次、策略仅 `waiting_input_rehang`。
- 证据：`RecoveryEligibilityServiceTest` **19/19**；随 Java 全量 1256 通过。
- 未做：执行层、H3-01 create 接线、真实 checkpoint/MySQL ports、事件/Controller。

### W6 · 告警与日志保留

- `deploy/monitoring/prometheus/alerts.yml`：3 组 9 条规则（Java/Python 存活、
  unknown、租约过期、queued 积压、cancel 卡住、retry 拒绝、spool 清理失败、缓存命中率）。
- `deploy/monitoring/grafana/verbot-dashboard.json`：9 面板。
- `deploy/monitoring/blackbox/blackbox.yml` + README：Python `/health` 用
  `probe_success{job="verbot-python-health"}`，不把 `/health` 当 metrics。
- `JsonLogEncoder` + `logback-json.xml`：可选 JSON Lines，100MB×7，默认文本日志不变。
- `scripts/prune-logs.ps1`：默认 dry-run，`-Confirm` 才删轮转文件，活动日志白名单。
- 证据：YAML/JSON/blackbox/PowerShell AST 通过；Java 全量编译 1256/0/0/3。
- 未验证：Prometheus 实载/Grafana 渲染、Spring Boot 实际启用 JSON 配置、Python metrics。

## 2. 门禁

| 项 | 结果 |
|---|---|
| Java 全量 | **1256 tests / 0 failures / 0 errors / 3 skipped** |
| H3-02 定向 | 19/19 |
| 告警/看板/blackbox | PyYAML/JSON 解析通过（9 规则） |
| prune 脚本 | PowerShell AST 解析通过 |
| 静态 | `git diff --check` clean |

## 3. 风险 / 下一步

- H3-02 需真实 ports（task_runs、mandate、checkpoint、history）接线后再做 H3-03。
- 告警需 `promtool`/Prometheus 实载；Grafana 未渲染。
- Python 仍无 `/metrics`；当前只有 blackbox 存活告警。
- Java JSON 日志未在 Spring Boot 启动中验证 `logging.config` 交互。