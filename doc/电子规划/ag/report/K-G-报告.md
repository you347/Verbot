# K-G 报告：Kernel Gate（AA-07~AA-12 第一切片）

- 日期：2026-11-29
- 基线：`f58082c` + Kernel 工作树（未 commit）
- 结论：**Kernel K1 契约/API/账本隔离/前端/调度器/proactive 适配完成；真实 API E2E 18/18 PASS；全量 CI 待回填**
- 范围：AA-07 goals、AA-08 inbox、AA-09 调度器（只读/提案切片）、AA-10 outbox、AA-11 Autonomy Center、AA-12 proactive Outbox

## 1. 交付

- K-C：4 表 + `agent_events`（K-EVENT 增补）；OpenAPI autonomy 17 路径/33 schema；14 事件；迁移 verbot/verbot_test。
- K-J1：goals CRUD/状态机/乐观锁/上限；23 测试。
- K-J2A：inbox 去重/租约/ack/决策 + policies；26 测试。
- K-J2B：outbox 入队/去重/due/mark-sent/mark-failed/死信；15 测试。
- K-S：策略评估（DND/预算/频率/并发/过期）+ 调度器（PROPOSE/DROP/DEFER/EXECUTE→outbox，不创建任务）；31 测试。
- K-EVENT：`agent_events` 按 user 隔离，替换 task_id=0 哨兵；4 测试 + 全量 Kernel 回归。
- K-F：Autonomy Center `/autonomy`（目标/待审核/Outbox/策略/暂停全部）；前端 733 测试全绿。
- K-A12：proactive 开关式入 Outbox + dispatcher（DayMind→WS、mark-sent/failed）；36 测试。

## 2. 真实 API E2E（18/18 PASS）

脚本 `scripts/gate_kernel_e2e.py`（真实 Java autonomy.enabled）：
- goal create/list/pause/resume；
- inbox 同 dedupe 事件只落一行；claim/ack；
- proposal 创建 + 用户 list + approve；
- outbox 入队去重 + mark-sent + 用户历史；
- `agent_events` 有 goal/inbox/outbox 事件且 user_id=1；
- `task_events` 的 `task_id=0` 哨兵计数 **0**。

```text
KERNEL RESULT PASS=18 FAIL=0
```

## 3. 真实/模拟边界

| 项 | 状态 |
|---|---|
| Goal/Inbox/Outbox/Policies API | 真实 HTTP |
| agent_events 用户隔离 | 真实 DB |
| Autonomy Center 前端 | 733 测试；真浏览器未测（登录阻塞） |
| Scheduler | RealDb/单测；未跑真实定时周期 |
| proactive Outbox 投递 | 36 测试；未真实 Java/DayMind/WS |
| L3 自动外部写 | **不做**（第一切片） |

## 4. 残余风险

1. K-S `EXECUTE` 只写 Outbox 通知，不创建任务/外部写；AA-09 完整“低风险自动执行”未闭环。
2. `agent_events` 语义键幂等为先查后插（无 DB 唯一索引），并发同键可能双行。
3. 调度器真实定时/DND 时段未在 E2E 跑（仅策略/RealDb）。
4. proactive dispatcher 真实 DayMind/WS 未联调。
5. 前端 Autonomy Center 真浏览器未复测。

## 5. CI

```text
[PASS] Environment      1.7s
[PASS] Contracts        0.6s
[PASS] Secrets          5.3s
[PASS] Python         429.4s
[PASS] Java            67.1s
[PASS] Frontend        19.6s
[PASS] Migrations       0.2s
总耗时: 524.1s / 预算: 15 min
[PASS] 全部门禁通过
```