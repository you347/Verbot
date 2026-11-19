# PET-28 · Router 三轴接线 orchestrator + 风险确认门强化（Lane D）

- 依据：`doc/电子规划/agent-system-design-review.md` §0.3(1)（三轴驱动算力路由+权限）/§0.3(3)（副作用回退先确认）/§1.4（只读可静默回退）
- 派发说明：`doc/电子规划/p4/PET-Wave6-派发说明.md` §0（已存在能力不重建）/§1（契约）/§3（全局硬约束）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/p4/report/PET-28-报告.md`（新建）
- 本卡只做「把三轴决策接进既有图，让轴真的改变行为」，**只强化不重写**；是 A/B 的消费者，集成在 A/B 后。

---

## 0. 前置事实（接线点全部现采，按符号名定位）

1. **路由 seam 现状**。`orchestrator.py` `_route_after_intent`（约 :1174-1181）**只按 command_mode** 返回 `"plan"|"execute"`；`classify_intent_node`（约 :384-425）调 `intent.classify` 摊平成 `intent_payload` dict 存 `state["intent_result"]`。图边 `build_worker_graph`（约 :993-1000）`add_conditional_edges("classify_intent", _route_after_intent, {"plan":"plan","execute":"execute"})`。
2. **chitchat 现状不单独分支**。chitchat 与任务**都走 `execute_node`**（ReAct 循环，约 :673-746）；chitchat 只在 `_emit_conversation_message` 经 `_chitchat_metadata`（约 :1864-1886，仅 `intent=="chitchat"`）挂情绪 metadata。**PET-14 情绪链依赖 `intent=="chitchat"` 判据，接线后必须保留**。
3. **确认门已存在**。plan 模式 `plan_node`→`await_confirmation_node`（`interrupt`，约 :485-506）→用户经 `POST /tasks/{id}/input` `Command(resume)` 续跑。`_HIGH_RISK_TOOLS={shell_exec,code_exec}`（约 :135）+ `_pending_permissions`/`_task_permission_grants` 工具级许可 + `sandbox_guard.guard_tools`。**risk 轴强化既有门，不另造确认链路**。
4. **多 Agent 已存在**。`run_supervisor_task`/`build_worker_graph`（约 :954/:4243）是 worker 子图参数化复用。**接线不得破坏 worker 子图**（worker 也走 classify_intent→_route_after_intent）。
5. **三轴来源**。A/PET-25 让 `intent.classify` 产出三轴；B/PET-26 的 `route()` 是阶梯入口（L0/L1 规则 + L2 classify + L4 澄清）。**本卡决定 orchestrator 调 `route()` 还是继续调 `classify`**：建议 `classify_intent_node` 改调 `route()`（拿完整 RouterDecision 含 source/continuation），把三轴摊平进 `intent_result`；**保留 command_mode/intent 字段不变**。
6. **向后兼容硬约束**。`intent_result` dict 既有键（command_mode/intent/confidence/suggested_skills/requires_plan_review）**必须保留**；三轴是**新增键**。`_route_after_intent` 既有 plan/goal 语义保留，三轴只做**增量分支**。
7. **密钥/服务/git/D29/PET-14 铁律**同派发说明 §3。**禁止重启/起真壳**——改 orchestrator 后 live :8000 不热更，验收以 in-process pytest 为准；真壳集成是主控的事（需另行授权重启）。开工现采快照，按符号名定位。

## 1. 可写路径（白名单）

- `ai-python/app/core/orchestrator.py`（**仅**：`classify_intent_node` 改调 `route()` + 摊平三轴进 `intent_result`；`_route_after_intent` 增三轴增量分支；如需新增「answer-only 轻量回复」辅助函数可加，但**不改 execute_node 的 ReAct 主体 / 不改 _chitchat_metadata 判据 / 不改 await_confirmation / 不改 stop_task / 不改 run_supervisor_task / build_worker_graph 图结构**）
- `ai-python/tests/test_router_wiring.py`（**新建**）
- `doc/电子规划/p4/report/PET-28-报告.md`（新建）

## 2. 禁止

- 改 `intent.py`/`router_schema.py`/`router.py`/`router_rules.py`/`emotion.py`/`eval/**`（他卡白名单）
- 重写 `_route_after_intent` 既有 plan/goal 语义、重建确认门/工具门/stop_task/interrupt 状态机、改 `build_worker_graph` 图节点链（只增量强化）
- 改 `_chitchat_metadata` 的 `intent=="chitchat"` 判据（PET-14 情绪链断不得）
- 删除 `intent_result` 既有键；改 `command_mode` 枚举；改 `ws_events.py` 字段结构 / 新增 WS 事件类型
- `mode=="answer"` 时**完全跳过** execute_node 导致 chitchat 情绪 metadata 不发（必须保留情绪链——answer 分支仍要发 assistant 消息 + `_chitchat_metadata`）
- 引用 L3；起 mock/伪造真壳/浏览器态冒充；重启/kill/起真壳；commit/push/stash/checkout/reset/clean；stage `.env`；读取/回显密钥；修 `test_wake.py`；为对齐文档跑 cargo build 重写 `gen/schemas/capabilities.json`

## 3. 动作

### 动作 1 · classify_intent_node 接 route()
- 改调 `router.route(input_text, task_state=..., agent_config=..., explicit_command_mode=command_mode)`（task_state 从 ctx/既有状态取，缺省 idle）。
- 把 `RouterDecision` 摊平进 `intent_result`：**保留** command_mode/intent/confidence/suggested_skills/requires_plan_review，**新增** mode/depth/risk/sub_intent/continuation/needs_clarify/source。
- `route()` 抛异常/澄清 → 安全降级：`mode="clarify"` 时图走「问一个问题」分支（动作 3），**不默认 execute act**（评审 §1.6）。
- 保留既有 `NotImplementedYetError` 降级兜底语义。

### 动作 2 · _route_after_intent 三轴增量分支
- 既有：command_mode==plan→"plan"，否则→"execute"。**保留**。
- 增量（在既有基础上叠加，不替换）：
  - `mode=="answer"`（纯文本回答，含 chitchat）→ 走 **answer-only 轻量回复**（动作 4），不进 ReAct 工具循环（省算力，评审 §0.3(1)「写周报不误送闲聊链路」反向：闲聊/纯问答不必跑工具循环）。
  - `mode=="clarify"` / `needs_clarify` → 走澄清分支（动作 3）。
  - `mode=="act"` → 既有 plan/execute 路径；`risk in {write,destructive}` 且非 plan → **强化确认**（动作 5）。
- 路由返回值若新增分支目标（如 "answer"/"clarify"），**必须同步 `build_worker_graph` 的 conditional_edges 映射**——但这是图结构改动，属白名单内 orchestrator.py，**只增映射条目不改既有节点链**；若发现必须改图节点才能成立 → 停手上报（§5）。

### 动作 3 · 澄清分支（只问一个问题，不猜）
- `mode=="clarify"` → 发一条 assistant 澄清消息（经既有 `_emit_conversation_message`），问**一个**问题（评审 §1.1 L4），任务收尾为 waiting_input/clarify，**不执行工具**。
- 复用既有 interrupt/waiting_input 机制（不重建）；若需新节点，最小化并贴报告说明。

### 动作 4 · answer-only 轻量回复（保留情绪链）
- `mode=="answer"` → 调既有 `_call_llm_for_reply`（或更轻的纯问答路径）生成回复，**不跑 ReAct 工具循环**（无工具选择）。
- **仍经 `_emit_conversation_message(role="assistant", metadata=_chitchat_metadata(...))`**：chitchat 情绪链（PET-14）不断。非 chitchat 的 answer（如纯文本写作）不带 emotion（既有判据）。
- 仍走 persist→notify（落库/通知不变）。

### 动作 5 · risk 强化既有确认门（不另造链路）
- `risk=="destructive"`（删除/发送/支付）→ **强制 plan 确认**（即便模型给 goal）：把 command_mode 提升 plan 或触发既有工具级许可（`_HIGH_RISK_TOOLS`/`_pending_permissions`），**副作用执行前必须用户确认**（评审 §0.3(3)）。
- `risk=="write"` → 倾向 plan（参考既有 `INTENT_PREFERS_PLAN`），强化既有 `requires_plan_review`。
- `risk=="read"` → 可静默直答/回退（评审 §1.4 只读可静默回退）。
- **不得静默执行副作用回退**；强化是叠加在既有 plan_review/工具门之上，不重写它们。

### 动作 6 · 单测
- `test_router_wiring.py`：mock route() 产各三轴组合 → 断言 `_route_after_intent` 分支正确（answer→answer-only、clarify→澄清、act+destructive→强制确认、act+read→execute、plan 保留）；断言 chitchat answer 仍发 `_chitchat_metadata` 情绪；断言 `intent_result` 既有键保留 + 三轴新增；断言 worker 子图路由不被破坏。
- 贴 pytest 原始输出 + 既有 orchestrator 相关测试仍绿。

## 4. 验收

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 接线不重写 | `classify_intent_node` 调 route()；`intent_result` 既有键 git diff 保留 + 三轴新增；贴摊平代码原文 |
| V-2 | 三轴分支 | mock 各组合的 `_route_after_intent` 返回值原文（answer/clarify/act×risk/plan） |
| V-3 | answer 省算力且情绪链不断 | answer-only 不进 ReAct 工具循环（mock 断言工具调用=0）；chitchat answer 仍发 emotion metadata（贴 `_chitchat_metadata` 输出） |
| V-4 | 副作用强制确认 | act+destructive → 强制 plan/工具许可（贴决策原文）；read 可静默；**无静默副作用执行** |
| V-5 | 澄清不猜 | clarify → 一条问题 + 不执行工具（贴输出） |
| V-6 | 既有能力未破坏 | plan_review/interrupt/stop_task/run_supervisor_task/worker 子图相关既有测试全绿；贴 pytest 原始输出 |
| V-7 | 测试全绿 | `pytest tests/test_router_wiring.py` + orchestrator 既有用例 EXIT=0 |
| V-8 | 工作区自查 | 相对开工快照只多白名单文件（orchestrator.py 仅接线段 hunk）；不提交不 push |

## 5. 上报主控（停手条件）

- A 三轴 / B route() 未就位 → 按冻结契约写接线，如实写「集成待 A/B」，不自造 route/schema。
- 发现 answer-only/澄清必须**改图节点链**（而非只增 conditional_edges 映射）才能成立 → 停，贴图结构证据，交主控裁决（本卡默认只增映射不改节点链）。
- 发现 risk 强化必须重建确认门/工具门 → 停（只强化不重写）。
- 发现接线断了 PET-14 情绪链 / worker 子图 / plan_review → 停，贴回归证据，交主控裁决。
- 真壳集成需重启 Python → 停，写「in-process 验收完成，真壳集成待主控授权重启」，不擅自重启、不浏览器态冒充。