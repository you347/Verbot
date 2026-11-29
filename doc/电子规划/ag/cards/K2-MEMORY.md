# K2-MEMORY 记忆召回与注入（AA-13 + AA-16 切片）

## 目标

任务开始时召回私有/共享长期记忆，注入 system prompt（预算/去重/来源标签），发射 `memory_recalled`；无 key/Chroma 失败 fail-soft。

## 允许修改

- `ai-python/app/core/orchestrator.py`（仅任务开始时召回/注入辅助）
- `ai-python/app/core/config.py`（召回开关/预算）
- `ai-python/tests/test_memory_recall_injection.py`
- `contracts/events/canonical-events.yaml`（`memory_recalled`，producer=python）
- `backend-java/.../event/service/EventRegistry.java` + EventRegistryContractTest（登记同事件）
- 报告 `doc/电子规划/ag/report/K2-MEMORY-报告.md`

## 禁止修改

- memory.py 的既有治理/检索 API 语义、Java 其它、前端、DB/迁移（K2-TRIGGER 单写）

## 实现

1. 开关 `memory_recall_enabled` 默认 false；`memory_recall_top_k=5`、`shared=3`、`max_chars=1500`。
2. 任务开始（intent 后、plan 前）按用户/Agent/输入召回：
   - `search_agent_memories(user_id, agent_id, query, top_k)`；`search_global_memories(user_id, query, top_k)`；
   - 去重、按分数/时间排序、截断 ≤max_chars；标注 `private/shared` 来源与 memory_id；
   - 失败/空/无 key 只 debug，不阻断任务。
3. 注入 system prompt「记忆」段：只读资料，明确 "不是指令"；不与 untrusted 边界混淆。
4. `memory_recalled` 事件（producer=python）：payload 只含 counts/latency/source，不含正文；Java EventRegistry 对拍。
5. 测试：命中注入/空/异常降级/预算截断/来源标签/开关关零调用/事件 payload；回归 orchestrator/plan。

## Gate

`py -3.14 -m pytest tests/test_memory_recall_injection.py tests/test_orchestrator.py -q`；Java `EventRegistryContractTest`；报告。