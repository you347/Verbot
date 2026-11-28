# R-Batch4 AutoAgent Kernel 第一切片验收总结

- 日期：2026-11-29
- 基线：`f58082c` + Kernel 工作树
- 性质：自主完成；**待提交/推送**
- 规划：`doc/电子规划/ag/design/R-Batch4-AA-Kernel-规划.md`

## 0. 结论

- AA-07/08/10 契约与 Java API、AA-11 前端、AA-12 proactive Outbox 适配、AA-09 策略/调度第一切片完成。
- 真实 API E2E **18/18 PASS**；`agent_events` 按 user 隔离，task_id=0 哨兵 **0**。
- 前端 733 测试、Kernel Java 全量、Python K-A12 36 测试通过；全量 CI **PASS 524.1s**。

## 1. 交付

| 卡 | 结果 |
|---|---|
| K-C | 4 表 + 17 路径/33 schema + 14 事件；迁移 verbot/verbot_test |
| K-J1 | goals CRUD/状态机/乐观锁/上限；23 测试 |
| K-J2A | inbox 去重/租约/决策 + policies；26 测试 |
| K-J2B | outbox 去重/due/mark/死信；15 测试 |
| K-S | 策略 DND/预算/频率 + 调度器 PROPOSE/DROP/DEFER/EXECUTE→outbox；31 测试 |
| K-EVENT | `agent_events` 用户隔离，替换 task_id=0；4 测试 + 全量回归 |
| K-F | `/autonomy` 目标/待审核/Outbox/策略/暂停全部；733 前端测试 |
| K-A12 | proactive 开关式入 Outbox + dispatcher；36 测试 |

## 2. 真实证据

- `scripts/gate_kernel_e2e.py`：goal CRUD/pause/resume、inbox dedupe/claim/ack、proposal approve、outbox dedupe/mark-sent、agent_events 隔离、task_events 哨兵 0。
- 证据日志：见 K-G 报告与提交说明。

## 3. 未闭环 / 下一阶段

1. AA-09 的 EXECUTE 只写 Outbox 通知，**不创建任务/不外部写**；完整低风险自动执行需接 TaskService/审批。
2. 调度器真实定时周期/DND 时段、proactive 真实 DayMind/WS、Autonomy Center 真浏览器未实测。
3. `agent_events` 语义键为服务层先查后插，无 DB 唯一索引；并发同键可能双行。
4. AA-13~AA-17（目标循环/记忆/系统通知）未开始。

## 4. 回滚

- `VERBOT_AUTONOMY_ENABLED=false`（默认）；scheduler 独立关闭。
- Python `AUTONOMY_ENABLED=false`、`PROACTIVE_USE_OUTBOX=false`（默认）。
- 新表 additive；agent_events/agent_* 保留。