# PET-25 · Router 三轴契约 + 云端分类器扩展（Lane A）

- 依据：`doc/电子规划/agent-system-design-review.md` §0.3(1)/§1.2（三轴 mode/depth/risk）、`doc/架构决策记录.md` D10（云端百炼）/D11（本地兜底默认不启用）/D29（禁引用 L3）
- 派发说明：`doc/电子规划/p4/PET-Wave6-派发说明.md` §1.1（**契约逐字冻结**）/§2（泳道）/§3（全局硬约束）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/p4/report/PET-25-报告.md`（新建）
- 本卡只做「三轴契约 + 让云端意图分类器产出三轴」，**不建规则层（B）、不建评测集（C）、不接 orchestrator（D）**。

---

## 0. 前置事实（先读，读错白干一轮）

1. **现状无三轴**。`ai-python/app/core/intent.py` 的 `IntentResult`（符号定位，约 :144-152）只有 `command_mode/intent/confidence/suggested_skills/requires_plan_review`；`_IntentLLMOutput`（约 :155-170）是云端 LLM 结构化 schema，同样无三轴。
2. **云端栈，不是本地**。`intent.py` 头部依据 D10「P1 用 LLM，P4 换 BERT」；`_invoke_intent_llm` 走 `app.core.llm.build_chat_model`（百炼）。**本卡复用既有云端 LLM 链路扩三轴，不引入本地模型/向量分类器/GBNF**（评审 §1.1 的 L2 CPU 向量分类器是 P4 后期可选，需先有评测集，见 PET-27）。
3. **结构化输出方式已定**。`_STRUCTURED_METHOD="function_calling"` + `include_raw=True`（约 :125），实测对枚举下发约束有效（`intent.py:27-33` 注释）。**新增三轴字段必须用 `Literal` 枚举**，让 function_calling 下发取值约束；不得改回 json_mode（实测越界）。
4. **降级铁律**。解析失败重试 `_MAX_ATTEMPTS=2` 次→降级 `chitchat/confidence=0.0`（`_degraded_result`），**绝不抛异常中断、绝不伪造高置信度**；上游彻底失败抛 `UpstreamError`(50001/502)。扩三轴后**降级路径必须给三轴合法兜底值**（用 §1.1 `INTENT_AXIS_BASELINE["chitchat"]` = answer/fast/read/unknown）。
5. **向后兼容是硬约束**。`orchestrator.classify_intent_node` 把 `IntentResult` 摊平成 `intent_payload` dict（含 command_mode/intent/confidence/suggested_skills/requires_plan_review）；`_route_after_intent` 按 command_mode 分支；PET-14 `_chitchat_metadata` 按 `intent=="chitchat"` 挂情绪。**保留 intent/command_mode 字段语义不变**，三轴是新增字段。
6. **prompt 与 schema 必须同步**。`app/core/prompts/intent.py` 的 `INTENT_LABEL_DESCRIPTIONS` 由 `tests/test_intent.py` 断言与 `INTENT_LABELS` 同步；`build_intent_system_prompt` 的【输出要求】段列字段。新增三轴要**同时**改 schema 与 prompt 输出要求，否则模型不知道要输出三轴。
7. **密钥**：`ai-python/.env` 的 `DASHSCOPE_API_KEY`/`JWT_SECRET` 空值，真实值在用户环境变量。**只判断有没有，禁止读取/回显值**；不得写进 `.run/` 或报告。
8. **服务**：8000 FastAPI / 8082 Java / 5175 Vue / 3307 MySQL / 6380 Redis。**禁止重启/kill 任何服务、禁止起真壳**。改 `intent.py` 后 live :8000 不热更，验收以 in-process pytest 为准。
9. 开工前**现采** `git status --short` 作快照；白名单判定相对快照，不照抄卡内 HEAD。定位**按符号名**不按行号。

## 1. 可写路径（白名单，除此之外一行不动）

- `ai-python/app/core/router_schema.py`（**新建**，§1.1 契约**逐字**落地，含 `RouterDecision`/枚举/`INTENT_AXIS_BASELINE`）
- `ai-python/app/core/intent.py`（仅：`IntentResult` 增三轴字段、`_IntentLLMOutput` 增三轴 `Literal` 字段、`classify` 填充三轴 + 缺轴兜底、`_degraded_result` 给三轴兜底、`__all__` 导出）
- `ai-python/app/core/prompts/intent.py`（仅：`build_intent_system_prompt` 的【输出要求】增三轴字段说明 + 三轴判定规则段；`INTENT_LABEL_DESCRIPTIONS` 如需补三轴语义可增，但**不得改既有 7 标签取值**）
- `ai-python/tests/test_intent.py`（仅：增三轴相关断言；保留既有 mock 单测语义）
- `doc/电子规划/p4/report/PET-25-报告.md`（新建）

## 2. 禁止

- 改 `orchestrator.py`（接线是 D/PET-28）、改 `emotion.py`（PET-14 铁律）、新建 `router.py`/`router_rules.py`（B/PET-26）、新建 `eval/**`（C/PET-27）
- 改既有 7 个 `IntentLabel` 取值、改 `command_mode` 枚举（plan/goal，契约 `contracts/openapi/python-internal.yaml` 冻结）
- 引入本地模型 / 向量分类器 / BERT / GBNF / 量化档位（D11 默认不启用；评审本地假设不适用于当前云端栈）
- 改 `_STRUCTURED_METHOD` 回 json_mode；改降级铁律（伪造高置信度 / 抛异常中断）
- 引用 `_L3归档_md/**` 编码（D29）；起 mock / 伪造真壳数据 / 浏览器态冒充真机
- 重启/kill 服务、起真壳、改端口；commit/push/stash/checkout/reset/clean；stage `ai-python/.env`；读取/回显密钥值
- 修 `test_wake.py` flake

## 3. 动作

### 动作 1 · 落地冻结契约
- 新建 `router_schema.py`，**逐字**照派发说明 §1.1（`RouterMode/Depth/Risk/SubIntent` 枚举、`MODES/DEPTHS/RISKS/SUB_INTENTS`、`RouterDecision` dataclass、`INTENT_AXIS_BASELINE`）。`intent`/`command_mode` 字段保留。

### 动作 2 · 扩 `IntentResult` 与 LLM schema
- `IntentResult` 增 `mode/depth/risk/sub_intent`（默认值取 `INTENT_AXIS_BASELINE` 兜底，保证旧调用方不崩）；可选增 `continuation/needs_clarify/source`（与 `RouterDecision` 对齐，便于 D 摊平）。
- `_IntentLLMOutput` 增 `mode: RouterMode` / `depth: RouterDepth` / `risk: RouterRisk` / `sub_intent: RouterSubIntent`，**用 Literal 枚举**让 function_calling 下发约束；给 Field description 写清取值语义（照评审 §0.3(1)：answer 纯文本回答 / act 需工具或副作用 / clarify 信息不足；fast 闲聊简单问答 / standard 写作分析 / deep 多步；read 只读 / write 有副作用 / destructive 删除发送支付）。

### 动作 3 · `classify` 填充三轴 + 缺轴兜底
- LLM 返回合法三轴 → 直接用；**模型漏给/越界** → 用 `INTENT_AXIS_BASELINE[intent]` 兜底（不伪造高置信度，记一条 warn）。
- `risk` 兜底偏保守：`complex_task`/`file_write` 基线 `write`（评审 §1.5 代价不对称，偏任务/确认）。
- 三轴与 `command_mode` 一致性：`mode=="act"` 且 `risk in {write,destructive}` 时**倾向** plan（参考既有 `INTENT_PREFERS_PLAN`），但**最终 command_mode 仍由模型/显式指定决定**，不强行覆盖（避免破坏既有 plan/goal 语义）。
- 降级路径 `_degraded_result`：三轴取 `INTENT_AXIS_BASELINE["chitchat"]`（answer/fast/read/unknown），`source="degraded"`。

### 动作 4 · prompt 同步
- `build_intent_system_prompt` 的【输出要求】增 `mode/depth/risk/sub_intent` 四字段 + 取值范围；增一段【三轴判定规则】（照评审 §0.3(1) 的「写邮件=纯文本任务不需工具→mode=act,depth=standard,risk=read」「查天气=只读任务」「你能打开文件吗=能力询问→clarify/answer」）。
- **不得改既有 7 标签的中文语义**（`INTENT_LABEL_DESCRIPTIONS`），只增三轴说明。

### 动作 5 · 单测
- 扩 `tests/test_intent.py`：mock LLM 返回三轴 → 断言 `IntentResult` 三轴正确；mock 漏轴 → 断言基线兜底；mock 越界 → 兜底 + warn；降级 → answer/fast/read；**保留既有 command_mode/intent/降级/UpstreamError 断言不删**。
- 贴 pytest 原始输出（含既有用例仍绿）。

## 4. 验收（每条贴原始输出，不许只写「通过」）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 契约逐字落地 | `router_schema.py` 与派发说明 §1.1 diff 为空（或仅注释/格式）；`RouterDecision` 含 intent/command_mode |
| V-2 | 三轴枚举约束 | `_IntentLLMOutput` 三轴用 Literal；贴 schema 字段原文 |
| V-3 | 三轴填充 + 兜底 | mock 三组（合法/漏轴/越界）的 `classify` 输出原文 + 兜底 warn 日志 |
| V-4 | 降级三轴合法 | 降级路径输出 answer/fast/read/unknown，confidence=0.0，贴原文 |
| V-5 | 向后兼容 | 既有 `tests/test_intent.py` 用例全绿（command_mode/intent/UpstreamError 语义不变）；贴 pytest 原始输出 |
| V-6 | prompt 同步 | `build_intent_system_prompt` 渲染原文含三轴字段说明；7 标签语义未改 |
| V-7 | 类型/导入 | `python -c "import app.core.intent, app.core.router_schema"` 无错；相关 lint/mypy（如项目有）原始输出 |
| V-8 | 工作区自查 | 相对开工快照 `git status --short` 只多白名单文件；不提交不 push |

## 5. 上报主控（停手条件）

- 发现 function_calling 对三轴 Literal **不下发约束**（实测越界）→ 停，贴 raw 输出，交主控裁决（不得改回 json_mode 蒙混）。
- 发现三轴与既有 command_mode/PET-14 情绪链冲突无法两全 → 停，贴冲突证据。
- 发现必须改 orchestrator/emotion/ws_events 才能成立 → 停（越白名单）。
- 云端 LLM 实测需大量调用才能验证 → 用 mock 单测为主，真实调用只取少量 smoke 并披露条数；不得无缓存反复全量调。