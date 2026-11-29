# R-Batch5 规划：AutoAgent Phase 2（AA-13/14/15/16/17）

- 日期：2026-11-29
- 基线：`d117278`（Kernel K1 已推送）
- 定位：让事件触发自主任务、记忆可召回注入、桌面可通知深链；默认关闭，先影子运行
- 纪律：单写者；不 commit/push（等用户确认）；真实 E2E + CI

## 1. 范围

| 卡 | 任务 | 交付 | 依赖 |
|---|---|---|---|
| K2-TRIGGER | AA-15 + AA-09 执行 | task_done/timer 事件入 Inbox；scheduler EXECUTE 创建任务（失败降级 PROPOSE） | K1 |
| K2-MEMORY | AA-13 + AA-16 | 任务开始召回私有/共享记忆、注入 system prompt、`memory_recalled` 事件、预算上限 | K1 |
| K2-TAURI | AA-17 | Tauri notification 插件 + 前端通知命令/深链打开任务 | K1 |
| K2-LOOP | AA-14 | Goal-aware run 停止条件/证据（后续切片） | K2-TRIGGER/MEMORY |
| K2-G | Gate | 单测/真实 E2E/CI/影子运行手册 | 全部 |

## 2. 裁定

| # | 裁定 |
|---|---|
| 1 | K2-TRIGGER 只消费任务终态与目标 `next_action_at`；DayMind 事件源未就绪 → 适配口保留，不伪造第三类 |
| 2 | Scheduler EXECUTE 创建任务必须复用 `TaskService.createAndDispatch`，不得新建执行器；无 agent/workspace 时降级 PROPOSE |
| 3 | 自主创建的任务必须带 `goal_id/source` 可追溯；默认开关关闭 |
| 4 | 记忆召回 fail-soft；无 key/Chroma 不可用不阻断任务；注入 ≤1500 字符、去重、标注来源 |
| 5 | 记忆只读注入，不因模型输出自动改写长期记忆 |
| 6 | Tauri 通知仅在应用未聚焦/后台时使用；非紧急遵守 DND/频率；点击深链打开对应任务 |
| 7 | 不做 L3 外部写；不做自动重试 shell/delegate/MCP 写 |

## 3. 配置

```text
verbot.autonomy.execution.enabled=false       # scheduler EXECUTE→任务
verbot.autonomy.trigger.task-scan-ms=30000
verbot.autonomy.trigger.timer-scan-ms=30000
memory.recall.enabled=false                   # Python
memory.recall.top-k=5 / shared-top-k=3
memory.recall.max-chars=1500
desktop.notifications.enabled=false           # Tauri/前端
```

## 4. 卡与泳道

```text
Wave 0 并行：
  K2-TRIGGER  Java trigger/scheduler 执行
  K2-MEMORY   Python 记忆召回/注入
  K2-TAURI    desktop + frontend 通知
Wave 1：
  K2-LOOP（若时间） / K2-G Gate
```

## 5. Gate

- task_done/timer 各触发一次完整闭环（inbox→proposal/execute→task/outbox），重复事件不重复；自主任务可追溯/取消。
- 记忆召回命中/空/无 key 降级；注入预算/去重/来源标签；用户可删除记忆后不再召回。
- Tauri 通知权限/未聚焦/点击深链；DND/频率不违规。
- 全量 CI；影子运行 24-48h 手册（不实际等待）。