# H3A-G 报告：Gate 3A 验收

- 卡：`doc/电子规划/ag/cards/H3A-G-GATE.md`
- 日期：2026-11-28
- 环境：Java 8082（新代码 + `VERBOT_HARNESS_JOBS_ENABLED=true` + 真实内部密钥）、Python 独立 Gate 进程、MySQL 3307、Docker
- 结论：**A-D PASS；真实 Job E2E 14/14 PASS**；公共用户 API 真实 JWT 未执行（由 Java 测试覆盖）；全量 CI 结果见 §6

## 1. 真实 E2E

脚本：`scripts/gate3a_e2e.py`（内部 API + 独立 JobManager + Docker/DB 校验）。
命令：

```text
py -3.14 scripts/gate3a_e2e.py --task-id 10758102666
```

结果：

```text
[PASS] submit-success
[PASS] success-state / success-spool / success-bytes / success-container-gone
[PASS] submit-cancel / cancel-state / cancel-container-gone
[PASS] submit-timeout / timeout-state / timeout-flag / timeout-container-gone
[PASS] lease-unknown
[PASS] stale-token-rejected http=409
[gate3a] PASS=14 FAIL=0
```

覆盖：
1. `shell_exec background` → `succeeded`，spool 内容 `gate-a\ngate-b\n`，stdout_bytes=14，容器已清理。
2. running → `cancel_requested` → Python kill → `cancelled`，`cancelled=1`，容器已清理。
3. `timeout=2s` + `sleep 30` → `timed_out`，exit=137，容器已清理。
4. claim 后不心跳 → 租约清扫 `unknown`，旧 fencing token 回写 409。
5. `success/cancel/timeout` 均无重复终态事件（DB `task_events` 单一）。

## 2. 过程中发现并修复的问题

| # | 问题 | 修复 | 证据 |
|---|---|---|---|
| 1 | Harness 局部异常 advice 被全局 `GlobalExceptionHandler` 抢先，`HarnessJobException` 409 被映射成 500 | `HarnessExceptionHandler` 加 `@Order(HIGHEST_PRECEDENCE)` | 修复后旧 token 回写 409；Java 日志 `status=409 reason=FENCING_STALE` |
| 2 | Gate 脚本用同步 MySQL 轮询阻塞 asyncio，Manager claim loop 饿死，新 Job 停留 queued | `wait_state` 改 async + `asyncio.to_thread`，所有 DB/Docker 轮询不阻塞事件循环 | 修复后 14/14 PASS |
| 3 | 手动启动 Java 未注入 `VERBOT_INTERNAL_KEY`，内部 API 401 | 启动命令从 `ai-python/.env` 注入 `VERBOT_INTERNAL_KEY`（不打印） | 内部列表/claim 200 |
| 4 | Manager claim 对 429 配额沿用 3 次重试，可能占住 claim loop | `_try_claim` 固定 `max_attempts=1` | 代码 + 回归 |
| 5 | 模型写 workspace 相对 `output/` 必失败（B25-04 发现） | system prompt + 工具描述声明 `/workspace` 只读、写 `/output/...` | 未改变执行语义；UI 成功路径未复测 |

## 3. 契约与单元

- Java：`HarnessJob*Test` 53 项 + `EventRegistryContractTest` 2 项（修复 advice 后重跑见 §6）。
- Python：`test_harness_job_manager/background_tool/ws_job_events/spool/runner_stream` + mandate/tool kernel 等 111 项通过（P2 合并回归 350 passed, 1 skipped）。
- `scripts/check_contracts.py`：FAIL=0（WARN 为既有 additive 待补项）。

## 4. 真实/模拟边界

| 项 | 状态 |
|---|---|
| Python 心跳→kill→cancel 回报 | 真实 |
| 用户公共取消 HTTP | **未真实执行**（demo 账号密码不可用；不伪造 JWT）。Java `HarnessJobContractTest/RealDbTest` 覆盖状态机与归属 |
| 公共输出游标 HTTP | 同上；Java `HarnessJobOutputServiceTest` 覆盖 UTF-8/410/空 chunk |
| WS `job_status/job_output_available` | 真实 WS 未执行（独立 Manager 无 WS 服务）；builder/枚举测试覆盖 |
| kill 未确认 → cancel_failed | Python 单测覆盖，真实 Docker 难以稳定注入 |
| 服务重启孤儿容器清理 | 3A 明确不做（3B reconciler）；租约 unknown 已验证 |

## 5. 观察项（P3）

- Gate 第 4 轮日志出现一次 timeout Job 的 `result` 409（“终态回写失败”）；DB 仅一条 `job_timed_out` 事件、最终状态正确。单 Job 超时复现未复现重复上报；`_claim_report` 有原子 guard。**登记为待观察**：若后续复现，需查同一 Job 是否被两个 Manager 实例领取或 `_wait_and_finish`/`_finish_timeout` 竞态。
- 首轮 Gate 失败后遗留 queued Job 被后续 Manager 领取执行；属测试脚本未清理，不是产品行为。

## 6. CI

```text
[PASS] Environment      1.5s
[PASS] Contracts        0.5s
[PASS] Secrets          4.7s
[PASS] Python         423.6s
[PASS] Java            53.3s
[PASS] Frontend        18.8s
[PASS] Migrations       0.2s
总耗时: 502.8s / 预算: 15 min
[PASS] 全部门禁通过
```

## 7. 结论与回滚

- 3A 控制面/执行面/数据面最小闭环真实可用；开关默认关闭。
- 回滚：`VERBOT_HARNESS_JOBS_ENABLED=false` + `HARNESS_JOBS_ENABLED=false`；新表保留，不删数据。
- 未 commit/push；工作树含前序 3A/2.5 改动。