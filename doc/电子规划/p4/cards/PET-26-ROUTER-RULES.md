# PET-26 · Router L0/L1 规则快速通道 + route() 阶梯入口（Lane B）

- 依据：`doc/电子规划/agent-system-design-review.md` §1.1（L0 控制/L1 规则）/§1.3（任务延续状态表）/§1.6（单点故障默认澄清）
- 派发说明：`doc/电子规划/p4/PET-Wave6-派发说明.md` §1.1（RouterDecision 冻结）/§1.2（route 签名冻结）/§3（全局硬约束）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/p4/report/PET-26-报告.md`（新建）
- 本卡只做「规则快速通道 + 阶梯入口」，**L2 云端分类器复用 PET-25 的 `intent.classify`，不自己造分类器**。

---

## 0. 前置事实

1. **现状每条输入直进云端 LLM**。`intent.classify`（`intent.py:298-386`）无规则前置；`_select_model_role` 只选 chat/reasoning 档位，不路由。**本卡新增 L0/L1 规则层，命中即短路，省一次 LLM 调用**。
2. **控制状态机已存在，不重建**。任务延续/停止/确认由 `orchestrator.py` 的 LangGraph `interrupt`+`Command(resume)`（`await_confirmation_node`）、`stop_task`（`Task.cancel()`）、`plan_review` 实现。**L0 只是把控制词的自然语言入口前移到规则层**，产出 `RouterDecision(continuation=True, source="control")`，**由调用方（D/PET-28）决定如何接既有 stop/resume API**——本卡不直接调 stop_task/resume，不重建状态机。
3. **契约冻结**。`RouterDecision` 由 PET-25 建 `app/core/router_schema.py`（派发说明 §1.1 逐字）。本卡 `from app.core.router_schema import RouterDecision, INTENT_AXIS_BASELINE, MODES, DEPTHS, RISKS`。**若 A 尚未合并导致 import 失败 → 按 §1.1 冻结源码本地参照编码，运行期集成在 A 后；不得自造第二份 schema**。
4. **L2 复用既有 classify**。`route()` 的 L2 调 `intent.classify`（PET-25 已扩三轴），把 `IntentResult` 摊平成 `RouterDecision`（`source="llm"`）。**不改 intent.py**（那是 A 的白名单）。
5. **纯规则零 LLM**。`router_rules.py` 只允许 `re`/内置类型，**禁止 import llm/http/db/service**（参照 `emotion.py:12-18` 硬边界写法）。L0/L1 命中**不调任何模型**。
6. **否定词必须翻转意图**（评审 §1.1）。「不用打开」「别扫描」「不是让你执行」必须能把 act 翻成 answer/clarify，不能命中动词就判 act。
7. **单点故障默认澄清/只读**（评审 §1.6）。`route()` 在 L2 抛 `UpstreamError` 或低置信时 → `mode="clarify"`, `needs_clarify=True`, `source="clarify"`，**不默认执行 act**。
8. **密钥/服务/git/D29/PET-14 铁律**同派发说明 §3（禁止读取/回显密钥；禁止重启/起真壳；禁止 commit；禁引用 L3；不碰 emotion.py）。开工现采快照，按符号名定位。

## 1. 可写路径（白名单）

- `ai-python/app/core/router_rules.py`（**新建**：L0 控制词 + L1 显式命令/否定词典，纯规则零 LLM）
- `ai-python/app/core/router.py`（**新建**：`route()` 阶梯入口 L0→L1→L2(classify)→L4(clarify)）
- `ai-python/tests/test_router_rules.py`（**新建**）
- `ai-python/tests/test_router.py`（**新建**）
- `doc/电子规划/p4/report/PET-26-报告.md`（新建）

## 2. 禁止

- 改 `intent.py`/`prompts/intent.py`/`router_schema.py`（A 白名单）、改 `orchestrator.py`（D 白名单）、改 `emotion.py`、新建 `eval/**`（C 白名单）
- 自造第二份 `RouterDecision` schema（必须 import A 的冻结契约）
- 在 `router_rules.py` import 任何 llm/http/db/service（纯规则零 LLM 是硬边界）
- L0 直接调 `stop_task`/`submit_user_input`/重建 interrupt 状态机（只产出决策，接线是 D）
- 自造云端分类器替代 `intent.classify`；引入本地模型/向量分类器
- 引用 L3 编码；起 mock/伪造真壳/浏览器态冒充；重启/kill/起真壳；commit/push/stash/checkout/reset/clean；stage `.env`；读取/回显密钥；修 `test_wake.py`

## 3. 动作

### 动作 1 · L0 控制指令规则（`router_rules.py`）
- `match_control(text, task_state) -> RouterDecision | None`：控制词表（继续/接着/停/停止/取消/暂停/确认/好/可以/重试/不对/改成）+ `task_state`（idle/running/paused/waiting_confirm/failed）按评审 §1.3 状态表产出决策：
  - running+「停/取消」→ `mode="act"`, `continuation=True`, `source="control"`, 语义=中断（交 D 接 stop_task）。
  - paused+「继续」→ `continuation=True`, 语义=恢复检查点。
  - waiting_confirm+「好/确认」→ `continuation=True`, 语义=执行待确认；+「不对/改成」→ `mode="clarify"`, 语义=回参数修改不执行。
  - failed+「继续」→ `mode="clarify"`, 语义=问「重试上一步/从头重跑」。
  - **idle 状态下的控制词不命中 L0**（无任务可延续）→ 返回 None 落 L1/L2。
- 控制词匹配要**整句短指令**优先（「停」「继续」），避免把「停止思考的人生」这种长句误命中（加长度/边界守卫）。

### 动作 2 · L1 确定性规则（`router_rules.py`）
- `match_rule(text) -> RouterDecision | None`：
  - 显式命令「打开X/启动X/扫描Y/查Z/读文件/写文件」动词+明确对象 → 直出三轴（打开/启动→act/fast/write/system_ops；扫描→act/standard/read/vision；查→act/fast/read/info_query），`source="rule"`, 高置信。
  - **否定词典前置翻转**：「不用/别/不要/不是让你/无需」+ 动词 → 翻成 `mode="answer"` 或 `clarify`，`risk="read"`，不判 act。
  - 文件路径/应用名命中 → 结构化任务（sub_intent 按扩展名/应用名）。
  - 未命中 → None（落 L2）。
- 规则表整张贴进报告，说明「规则只保证高置信快速通道，模糊请求仍交 L2」。

### 动作 3 · `route()` 阶梯入口（`router.py`）
- 按派发说明 §1.2 冻结签名实现 `async route(...)`：L0 `match_control` → L1 `match_rule` → L2 `intent.classify`（摊平 IntentResult→RouterDecision，`source="llm"`）→ L4 澄清。
- **短路**：任一层命中即返回，不往下。L2 抛 `UpstreamError` → 捕获转 L4 澄清（`source="clarify"`，记 warn，**不默认 act**）。低置信（< 阈值，阈值写进报告并说明依据）+ 高风险 → L4 澄清。
- `recent_summary`/`task_state` 透传给 L0（延续判定）；L2 可选把 recent_summary 作为语境（不改 classify 签名，必要时本卡内拼接，**不越白名单改 intent.py**）。

### 动作 4 · 单测
- `test_router_rules.py`：L0 各状态×控制词矩阵（含 idle 不命中、长句守卫）；L1 显式命令/否定翻转/路径；纯规则零 LLM（断言无 llm import）。
- `test_router.py`：mock `intent.classify` 验证阶梯短路（L0 命中不调 classify、L1 命中不调、未命中落 L2、UpstreamError→澄清、低置信高风险→澄清）；`source` 字段正确。
- 贴 pytest 原始输出。

## 4. 验收

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 契约 import 不自造 | `router.py`/`router_rules.py` 从 `router_schema` import；grep 无第二份 RouterDecision 定义 |
| V-2 | L0 状态表 | 评审 §1.3 七行状态×输入矩阵的 `match_control` 输出原文；idle 不命中、长句守卫各一条 |
| V-3 | L1 否定翻转 | 「不用打开X」「别扫描」→ 非 act；「打开X」→ act；贴输出原文 |
| V-4 | 纯规则零 LLM | `router_rules.py` import 清单原文（无 llm/http/db/service）；L0/L1 命中时 classify 调用计数=0（mock 断言） |
| V-5 | 阶梯短路 + 单点故障 | mock 证明 L0/L1 命中不调 classify；UpstreamError→clarify 不默认 act；贴输出 |
| V-6 | 向后兼容 | `route()` 产出的 RouterDecision 含合法 intent/command_mode（与既有语义一致）；贴一条 L2 路径输出 |
| V-7 | 测试全绿 | `pytest tests/test_router_rules.py tests/test_router.py` 原始输出 EXIT=0 |
| V-8 | 工作区自查 | 相对开工快照只多白名单文件；不提交不 push |

## 5. 上报主控（停手条件）

- A 的 `router_schema.py` 未就位导致无法运行 pytest → 按冻结契约编码完成，如实写「集成待 A」，**不自造 schema 蒙混**。
- 发现 L0 必须直接调 stop_task/resume 才能成立 → 停（接线是 D，本卡只产出决策）。
- 控制词/否定规则与既有 chitchat 情绪链冲突 → 停，贴证据。
- 规则覆盖率低到不可用 → 只记录事实，不擅自改成 LLM 规则（突破零 LLM 边界）。