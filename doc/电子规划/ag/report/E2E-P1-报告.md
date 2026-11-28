# E2E-P1 报告：Task stop + WS 真实补测

- 日期：2026-11-28
- 脚本：`scripts/gate_p1_stop_ws.py`
- 证据：`doc/电子规划/ag/evidence/p1/p1-stop-ws.log`
- 环境：Java 8082（Harness 开、stop-wait 默认 5s）、Python 8000、MySQL、Docker
- 方法：临时重置 demo 密码取得 JWT（测试后恢复原哈希、删除 token），DB task/run 夹具 + 独立 JobManager 驱动真实后台 Job；未打印 token。

## 结果（8/8 PASS）

```text
[PASS] submit-confirmed-job
[PASS] job-running running
[PASS] stop-job-cancelled elapsed=2.45s state=cancelled
[PASS] stop-within-8s 2.45s
[PASS] stop-wait-about-5s 5.09s
[PASS] stop-error-unknown-jobs harness_jobs_not_confirmed
[PASS] ws-ticket-roundtrip-1
[PASS] ws-ticket-roundtrip-2
P1 RESULT PASS=8 FAIL=0
```

## 边界

- Python stop 返回 404 是 DB 夹具没有真实 Python 运行上下文的预期结果；Job 级联/等待由 Java 实测。
- 已确认：Job running → stop → 2.45s cancelled；未确认：无 Manager → 5.09s 超时 + `harness_jobs_not_confirmed`；`stop_confirmed_at` 保持 null，不伪造安全停止。
- WS：两次合法 ticket + Origin 连接成功（一次性 ticket）；前端 store 重连由 7 项单测覆盖；真实浏览器断线未复测。
- demo 密码已恢复；任务/会话软删；未 commit/push。

## 关联修复

- 账本取消/撤权/越界路径新增 best-effort 收口（2s），新增 `test_cancel_finalizes_ledger`。
- 修复 P1 脚本同步 DB 轮询阻塞事件循环（改为 `asyncio.to_thread`）。
EOF