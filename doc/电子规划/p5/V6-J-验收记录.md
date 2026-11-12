# P5 V6-J 验收记录（2026-11-12）

> 范围：V6-J stage 派生 + 通知收敛（V6 前半）。分支 `feat/runtime-v6-stage-java`，提交 `d69cdae`，合并 `86afcac`（用户批准）。**未 push**。

## 1. 交付

| 文件 | 改动 |
|---|---|
| `task/service/TaskStageService.java`（新） | 七条顺序派生（ended → person/answer → working/queued → working → person/recovery → person/recovery → idle）；心跳 `COALESCE(heartbeat_at, started_at, created_at)` 90s；列表批量两次查询避免 N+1 |
| `task/dto/response/{TaskDetail,TaskListItem,TaskCreateData}.java` | 仅加只读 `stage` 字段/getter/setter |
| `task/service/TaskServiceImpl.java` | 列表批量、详情单条、创建固定 `working/queued` 填充 stage |
| `ai-python/app/core/orchestrator.py` | `task_done` 仅在 final_output 非空且未 budget_exceeded；waiting_input 新增通知；error 通知保留；10 分钟桶去重（effects key，generation>1 跳过并标完成）；TTS scene 未改 |
| `ai-python/tests/test_notify_convergence.py`（新）+ `test_effect_queue.py` 适配 | 通知收敛/去重 6 用例 |
| `backend-java/.../TaskStageServiceTest.java`（新） | 七分支/心跳/批量 12 用例 |

## 2. 验收原始输出

```text
Java：COMPILE_EXIT=0；TaskStageServiceTest 12/12；全量 271/271
Python（conda verbot）：test_notify_convergence 6/6；全量 879 passed / 27 skipped
```

V6-J 执行时曾用系统 `py -3` 并按 requirements 安装包（环境侧副作用，未改仓库文件）；主控用 conda 环境复核，验收以 879/27 为准。

## 3. 关键口径

- stage 六值严格用契约枚举：`ended` / `person/answer` / `working/queued` / `working` / `person/recovery` / `idle`；不落库。
- 规则 2 要求 `waiting_input` **且有未撤销 Mandate**；无 Mandate 按后续规则落（可能 idle）。
- 通知三原则：done 且有 final_output（且非 budget 中止）/ waiting_input / error；同任务同类型 10 分钟桶只发一次。
- 前端分组留 V6-W；用户已选「Dashboard 分组 + Tasks 详情动作」。

## 4. 未实测/风险

1. `waiting_input` 无 Mandate 的边缘场景按规则表落 idle；存量任务由 BackfillRunner 补发。
2. 心跳新鲜度用 JVM 时钟与 DB 时间比较；生产需统一时钟源。
3. 10 分钟为固定桶，跨桶边界两侧各发一次属预期；notify 行按桶累积（启动 drop，无清理策略）。
4. 真实 WS 端到端未实测（服务未启动），V7 覆盖。
5. budget_exceeded 的 TTS 仍按 `final_output` 条件（V6 卡未要求改 scene）；如有「预算中止仍播报 done」观感问题，V7 验收时确认。
