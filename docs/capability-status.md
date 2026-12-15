# 能力开关状态表

> 真源：`ai-python/app/core/config.py`（字段默认值）与 `ai-python/.env.example`（部署模板）。
> 更新时间：2026-12-15。改默认值或新增开关时请同步本表与 `tests/test_demo_baseline.py`。

## 开箱即用演示基线

本地演示配置（`ai-python/.env.example`）默认 `VERBOT_DEMO_BASELINE=true`，
一键打开下表的 4 项基线能力；单独开关若被显式配置（环境变量 / `.env` / 构造参数），
以显式值为准，可用于单项回滚。部署模板 `deploy/.env.example` 保持 `false`。

| 开关 | 默认（代码） | 演示基线 | 说明 |
|---|---|---|---|
| `memory_extraction_enabled` | off | **on** | 任务收尾抽取私有/共享长期记忆（每轮额外一次 LLM 调用；失败 fail-soft） |
| `memory_recall_enabled` | off | **on** | 任务开始时召回私有/共享长期记忆并注入 system prompt |
| `context_compression_enabled` | off | **on** | 模型调用前按 token 水位压缩更早的 assistant/tool 正文（system/user/最近 N 条不动） |
| `ag_subagent_delegate_enabled` | off | **on** | 父 Agent 可经 `delegate` 工具派发子 run（上下文隔离默认开） |

## 当前 off / shadow 能力状态

| 能力 | 配置键 | 默认 | 状态 | 影响 / 启用方式 |
|---|---|---|---|---|
| 权限策略 | `ag_permission_enabled` / `ag_permission_enforce_mode` | `true` / `enforce` | **on** | 只收紧不替代 guard；回滚 `AG_PERMISSION_ENFORCE_MODE=shadow`（只记录不拦截） |
| 真实 token 计量 | `app.context.tokenizer`（Qwen tokenizer） | 启用 | on | 压缩/预算/配方 manifest 按真实 Qwen token 计数，替代 chars/4；缺词表回退 CJK 启发式 |
| 工具账本 + 水合 | `tool_ledger_enabled` / `context_ledger_hydration_enabled` | `true` | on | 折叠/滑出/压缩产生的负债可用 `tool_result_read` 偿还 |
| 上下文配方 | `context_recipe_enabled` | `true` | on | 只记录 manifest/recipe hash，不改写 prompt |
| 补账提示 | `context_debt_hint_mode` | `shadow` | **shadow** | 只计量与记录，不注入提示；可切 `inject` |
| Context Lint | `context_lint_mode` | `shadow` | **shadow** | 只读 finding 与指标；`block` 仅对白名单码生效（默认未开） |
| 工作区上下文 AG-2 | `ag_context_enabled` | `false` | **off** | Rules/AGENTS.md + 工作区索引注入；按需开启 |
| MCP 运行时 | `ag_mcp_enabled` | `false` | **off** | 需配置 `ag_mcp_servers_json`；无 server 时不空转 |
| 工作区快照 | `ag_snapshot_enabled` | `false` | **off** | 仅 `file_write` 写 `<output>/.verbot/snapshots` |
| 写类子 run worktree | `ag_subagent_worktree_enabled` | `false` | **off** | delegate 请求 `isolation=worktree` 时启用独立 git worktree |
| 团队方案 | `ag_team_enabled` | `false` | **off** | team-plan / team-run 端点；关闭时返回 `team_disabled` |
| 上下文交接 | `context_handoff_enabled` | `false` | **off** | Handoff 契约生产/消费（≤16KB）；Gate 通过后再开 |
| 工具执行账本 | `tool_exec_ledger_enabled` | `false` | **off** | 写 Java `tool_executions`（幂等键/attempt/终态） |
| 只读瞬态重试 | `tool_readonly_retry_enabled` | `false` | **off** | 只读且 transient 错误最多 3 次；exec/delegate/MCP/写不重试 |
| Effect resume | `VERBOT_EFFECT_RESUME_ENABLED` | `false` | **off** | 恢复重挂先落 resume Effect 再执行（H3-03） |
| Autonomy Kernel | `autonomy_enabled` | `false` | **off** | 关闭时 inbox/outbox 内部端点 503，outbox 投递器不启动 |
| DayMind 到期入队 | `daymind_inbox_enabled` | `false` | **off** | 到期事件 → Autonomy Inbox |
| DayMind CRUD 变更 | `VERBOT_DAYMIND_CHANGES_ENABLED` | `false` | **off** | ChangeLog/Webhook → Autonomy Inbox |
| 主动提醒 | `proactive_enabled` | `true` | on | 任务结束小结 + 18~48 分钟后回顾 |
| 主动提醒走 outbox | `proactive_use_outbox` | `false` | **off** | true 时写 Java `agent_outbox` 由投递器发送 |
| 本地语音通道 | `asr_local_base_url` | 空 | off | 留空 = 本地通道未配置，给出明确不可用错误 |
| 本地兜底模型 | `local_llm_enabled` | `false` | **off** | llama.cpp / Gemma 本地兜底 |
| 向量化 | `bailian_embedding_enabled` | `false` | **off** | 记忆中/向量检索需要；缺 key 时显式报错 |

## 说明与边界

- 演示基线只改「是否启用」，不改任何安全门禁（权限 enforce、工具确认、沙箱策略保持原样）。
- `shadow` 不等于 off：`context_debt_hint_mode=shadow` / `context_lint_mode=shadow` 会计量、记录与上报，
  但不改变 prompt / 不阻断任务。
- 记忆抽取开启后会额外调用 LLM；若在意用量，可单独显式 `MEMORY_EXTRACTION_ENABLED=false` 回滚。
- 修改默认值或新增开关时：同步本表、`.env.example` 与回归测试。
