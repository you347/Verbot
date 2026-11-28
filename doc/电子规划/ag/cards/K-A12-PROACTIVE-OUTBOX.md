# K-A12 proactive 适配 Outbox（AA-12）

## 前置

- K-J2B outbox API 完成；Python `proactive.py` 仍直接 DayMind/WS。

## 目标

把 proactive 提醒改为“先入 Outbox，再由投递器发送”，保留现有 DayMind→WS 回退、去重与不重复发送；开关默认旁路（旧路径）。

## 允许修改

- `ai-python/app/services/proactive.py`
- 新增 `ai-python/app/services/kernel_outbox.py`（Java internal outbox client + dispatcher）
- `ai-python/app/main.py`（仅 lifespan 启停 dispatcher）
- `ai-python/tests/test_proactive_outbox.py`、必要时 `test_proactive.py`
- 报告 `doc/电子规划/ag/report/K-A12-报告.md`

## 禁止修改

- Java/契约/DB/前端；不改 Task/Job 语义

## 实现

- 开关 `proactive_use_outbox`（默认 false）；开启时提醒先写 internal outbox（dedupe_key 稳定），不再直接发送。
- Dispatcher（开关开、autonomy 开）：轮询 due outbox；DayMind 优先、WS 回退；成功 mark-sent，失败 mark-failed（退避/死信由 Java）；过期丢弃。
- 旧路径默认保持不变；去重键含 task_id/run_id/reminder kind，重复轮询不重复发送。
- 测试 fake outbox client：入队/去重/发送成功/回退/失败标记；开关关旧路径。
- 不重启 8000（测试）；不 commit/push。

## Gate

`py -3.14 -m pytest tests/test_proactive_outbox.py tests/test_proactive.py -q`；报告未实测真实 DayMind/WS（K-G）/回滚。