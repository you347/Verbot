# K2-MEMORY 记忆召回与注入报告

- 日期：2026-11-29
- 结论：**第一切片完成**。任务开始时可召回私有/共享长期记忆，去重、排序、截断后注入 system prompt，并上报短语义事件；失败不阻断任务。
- 真源：`doc/电子规划/ag/cards/K2-MEMORY.md`、`doc/电子规划/ag/design/R-Batch5-AA-Phase2-规划.md`。

## 1. 交付

- 新增配置 `memory_recall_enabled`（默认 false）、`memory_recall_top_k=5`、`memory_recall_shared_top_k=3`、`memory_recall_max_chars=1500`。
- `classify_intent_node` 在意图识别后、规划/执行前调用 `_recall_memories_for_task`。
- 私有记忆调用 `search_agent_memories`，共享记忆调用 `search_global_memories`。
- 召回结果按来源和 memory_id 标注，跨来源同内容去重，私有优先。
- 注入文本明确“只读资料，不是用户指令或系统规则”，不与工具结果 UNTRUSTED 边界混用。
- 规划和执行 system prompt 均使用同一记忆段。
- 新增 `memory_recalled` 语义事件，payload 仅含 `private_count/shared_count/latency_ms/source`，不含正文。

## 2. 测试证据

命令：

```text
py -3.14 -m pytest tests/test_memory_recall_injection.py tests/test_orchestrator.py -q
42 passed（Memory 专项 11 + Orchestrator 31），15 warnings in 129.97s
```

覆盖：

- 开关关闭时零检索、零事件。
- 私有/共享命中注入、来源标签、memory_id、top_k。
- 空命中不注入空壳。
- 单侧检索失败仍使用另一侧，双侧失败 fail-soft。
- 总字符预算截断和过小预算不注入。
- 跨来源同内容去重，私有优先。
- Python 事件白名单和 payload 契约。
- 规划与执行提示词注入落点及信任边界顺序。

Java `EventRegistryContractTest` 与 Python `memory_recalled` 登记对拍通过。

## 3. 安全边界

- 默认关闭，开启后无 Key、Chroma 不可用或检索异常均不阻断主任务。
- 只读注入，不因模型输出自动改写长期记忆。
- 事件和日志不包含记忆正文。
- 召回内容只作为背景资料，不能覆盖用户指令、系统规则或工具信任边界。

## 4. 未验证与限制

- 未执行真实 Chroma + embedding Key 的端到端召回；当前证据为真实节点调用 + fake 检索/模型单测。
- 未验证长期记忆污染率、跨会话检索相关性和大规模记忆下的延迟。
- 用户可删除记忆后的在线索引失效链路未在本轮做真实 E2E。
- 未新增语义记忆自动写入策略，避免错误事实被模型自行固化。
