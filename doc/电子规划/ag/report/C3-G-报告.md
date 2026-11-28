# C3-G 报告：Gate 3C（工具账本/只读重试/stop）

- 日期：2026-11-28
- 环境：Java 8082（`TOOL_EXEC_LEDGER_ENABLED=true`）、Python 8000（`TOOL_EXEC_LEDGER_ENABLED=true`、enforce）、MySQL 3307、Docker
- 结论：**契约/Java/Python 单测全绿；真实 Java 账本 API 联调 PASS；真实任务写入 tool_executions/attempts PASS；只读重试为单元验证（无真实网络故障注入）**

## 1. 契约

- C3-C：迁移两表已应用到 verbot/verbot_test；OpenAPI 5 内部端点、2 事件；YAML/OpenAPI 解析通过。
- C3-J：`EventRegistryContractTest` 2/2；`ToolLedger*Test` 31/31（Contract 4、Controller 6、StateMachine 6、RealDb 13，RealDb 连 verbot_test）。

## 2. Python

- C3-P：22/22（fake transport；幂等/失败/fail-soft/4xx 不重试）。
- C3-R：98/98（分类/策略/退避/取消/授权/预算）。
- C3-P2：20 新测 + 317 定向回归全绿；开关默认 false，关闭时零额外 HTTP/sleep。
- 修复：原 C3-P 用 16 位 `args_fingerprint` 当 `args_hash`，与 Java 64 位契约不符导致真实 create 400；已改为完整 SHA-256，22 项回归通过。

## 3. 真实联调

### 3.1 直接客户端（真实 Java）

```text
create1 58840a50-f125-4658-a371-c8c17a0f08a6 pending 0
idempotent_same True
attempt_start 1 running
attempt_finish succeeded
execution_finish succeeded
query_count 1 found True
```

### 3.2 真实任务（enforce + 账本开启）

`gate_enforce_e2e.py` 两任务均 `done`（`.env` policy ask / 普通 file_write allow）。DB：

```text
task 10758210129 file_write succeeded attempt_count=1 finished=1
task 10758210130 file_write succeeded attempt_count=1 finished=1
attempts: 3b95812d... #1 succeeded 39ms; 8ecc7443... #1 succeeded 62ms
```

账本未改变工具结果/任务终态；`tool_executions`/`attempts` 与真实调用一一对应。

## 4. 真实/模拟边界

| 项 | 状态 |
|---|---|
| Java 账本 API/幂等/attempt/终态 | 真实 |
| 真实任务账本写入 | 真实 |
| 只读 429/503/连接失败重试 | 单测模拟（无真实网络故障注入） |
| exec/unknown 不重试 | 单测 |
| stop 确认语义 | 3B 观测 + 3C 未改状态机；真实 stop 仍受 JWT 阻塞 |
| 账本 Java/Python 默认开关 | **均 false**；Gate 用 env 临时开启 |

## 5. 残余风险

1. 账本写失败 fail-soft；取消/撤权路径已 best-effort 收口（2s），极端超时/进程退出仍可能停留 running（需对账/TTL）。
2. 只读重试未在真实网络瞬态下验证；`Retry-After`/full jitter 仅单测。
3. `tool_execution_attempts` 无自动清理/TTL；后续运维卡。
4. Stop 确认语义仍为 3B 观测，未改成“确认后才收口”。

## 6. CI

```text
[PASS] Environment      1.7s
[PASS] Contracts        0.5s
[PASS] Secrets          4.9s
[PASS] Python         427.9s
[PASS] Java            69.8s
[PASS] Frontend        19.8s
[PASS] Migrations       0.2s
总耗时: 525.1s / 预算: 15 min（含 P1 stop/WS 与账本取消收口后的最终 CI）
[PASS] 全部门禁通过
```