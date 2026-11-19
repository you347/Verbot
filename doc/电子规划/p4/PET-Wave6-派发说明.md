# PET-Wave6 派发说明 · Router 缺口补齐（三轴路由 + 规则快速通道 + 评测集）

> 主控起草。本波次只补 `agent-system-design-review.md` 指出的 **Router 缺口**，不顺手改其它缺陷。
> 四张卡：PET-25（A 三轴分类器）/ PET-26（B 规则 + route 入口）/ PET-27（C 评测集 + harness）/ PET-28（D orchestrator 接线）。
> 卡面是**草案**，派发前由用户过目；主控负责冻结契约、逐卡 verify、统一 commit、真壳集成验收。

---

## 0. 为什么是这四张卡（缺口核定，先看代码不看报告）

评审文档 `doc/电子规划/agent-system-design-review.md`（**活文档，非 L3 归档**）§0.2#1 / §0.3(1) / §1.1–1.6 指出 Router 缺口。主控对当前代码逐条核定，**已存在的不重建，真缺的才立卡**：

| 评审建议 | 当前代码实况（file:line 现采） | 判定 |
|---|---|---|
| 三轴 `mode/depth/risk` 标签 | `intent.py:101-152` 只有 7 个 `IntentLabel` + `command_mode(plan/goal)`，**无三轴** | **真缺 → PET-25** |
| L0 控制指令 / L1 确定性规则快速通道 | 每条输入都直进 `classify()`→云端 LLM（`intent.py:298-386`）；`_select_model_role` 只按长度/流程词选 chat/reasoning **档位**，不做规则路由 | **真缺 → PET-26** |
| 路由评测集（先建评测集再谈训练） | `tests/test_intent.py` 是 mock 单测，**无黄金样本集、无召回/精确率/澄清率指标** | **真缺 → PET-27** |
| 三轴驱动算力路由 + 权限控制 | `_route_after_intent`（`orchestrator.py:1174-1181`）**只按 command_mode 分支**；chitchat 仍走完整 ReAct `execute_node`，只在 `_chitchat_metadata` 挂情绪 | **轴算了却没用 → PET-28 接线** |
| 多 Agent 调度（intent→哪个 agent） | `run_supervisor_task` / `build_worker_graph`（`orchestrator.py:954`）**已实现**（M1-E/P2） | **已存在，不立卡** |
| 任务延续 / 停止 / 确认 | LangGraph `interrupt` + `Command(resume)`（`await_confirmation_node:485`）、`stop_task` 经 `Task.cancel()`、`plan_review` 确认门**已实现** | **API 级已存在**；L0 只是把这些控制词的**自然语言入口**前移到规则层，不重建状态机 |
| 高危工具门 / 副作用确认 | `_HIGH_RISK_TOOLS={shell_exec,code_exec}`（`orchestrator.py:135`）+ `_pending_permissions` + `sandbox_guard.guard_tools` + plan 模式确认**已实现** | **已存在**；PET-28 用 `risk` 轴**强化**既有门，不另造确认链路 |

### 0.1 关键前提适配（评审假设 ≠ 当前栈，必须改）

- **评审头部假设「本地 llama.cpp / 16GB 显存」**（`agent-system-design-review.md:4`）。**当前栈是云端百炼**：架构决策记录 **D10**（默认 `qwen3.8-flash`，推理 `qwen3.8-max`）、**D11**（本地 llama.cpp + Gemma 兜底**默认不启用**，断网演示才手动开）。
- 因此评审的 **L2「CPU 向量分类器 5–20ms」/ L3「0.5–1.5B 小模型 + GBNF」/ 动态量化**等**本地专属**建议**本波次不落地**。阶梯适配为：
  - **L0** 控制指令（规则，零模型）→ **L1** 确定性规则（零模型）→ **L2** 云端 LLM 结构化输出（**复用既有 `intent.classify`**，扩三轴）→ **L4** 澄清。
  - 评审的「向量分类器 / BERT」是 `intent.py:9` 记载的 **P4 后期可选升级**，**需要先有评测集喂数据**——所以本波次**先建评测集（PET-27），不训练分类器**。训练卡留待评测集积累真实负样本后另立。
- **D29 铁律：智能体禁止引用 L3 内容编码。** `doc/电子规划/_L3归档_md/P4_多Agent编排阶段规划.md` §2.3 的「Agent Router→bailian/claude/browser」是 **L3 归档**，**禁止据此编码**；且 intent→agent 调度已由 `run_supervisor_task` 覆盖。本波次 Router 是**意图三轴路由**，不是「选哪个云厂商 Agent」。

### 0.2 本波次不做（边界）

- 不训练向量/BERT 分类器（先评测集）；不引入本地小模型/GBNF/量化档位（D11 默认不启用）。
- 不做 intent→bailian/claude/browser 的多 Agent 派发路由（L3 归档 + 已有 supervisor）。
- 不改摄像头/视觉链路（评审 §2 是独立排期）；不改 TTS/播报；不改 Composer/听写。
- **不碰 `emotion.py`**：PET-14 铁律「为情绪识别增加任何 LLM 调用是停手条件」仍生效。Router 的 L2 LLM 是**意图分类**，与情绪分类是两条链路，互不混用。
- 不改前端 UI（三轴是后端内部契约；情绪链 PET-14 保持原样）。

---

## 1. 冻结契约（所有泳道据此编码，不得各自发挥）

### 1.1 `RouterDecision`（PET-25 新建 `ai-python/app/core/router_schema.py`，源码逐字冻结如下）

```python
"""Router 三轴决策契约（PET-Wave6 冻结）。依据 agent-system-design-review.md §1.2，适配云端栈 D10/D11。"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Literal
from app.schemas.internal import CommandMode

RouterMode = Literal["answer", "act", "clarify"]
RouterDepth = Literal["fast", "standard", "deep"]
RouterRisk = Literal["read", "write", "destructive"]
RouterSubIntent = Literal[
    "system_ops", "doc_processing", "vision", "info_query", "writing", "media", "unknown"
]

MODES: tuple[str, ...] = ("answer", "act", "clarify")
DEPTHS: tuple[str, ...] = ("fast", "standard", "deep")
RISKS: tuple[str, ...] = ("read", "write", "destructive")
SUB_INTENTS: tuple[str, ...] = (
    "system_ops", "doc_processing", "vision", "info_query", "writing", "media", "unknown"
)

@dataclass
class RouterDecision:
    mode: RouterMode
    depth: RouterDepth
    risk: RouterRisk
    sub_intent: RouterSubIntent
    intent: str                      # 保留既有 IntentLabel，向后兼容 orchestrator / PET-14
    command_mode: CommandMode        # 保留既有 plan/goal
    confidence: float = 0.0
    continuation: bool = False
    capabilities: list[str] = field(default_factory=list)
    needs_clarify: bool = False
    source: str = "llm"              # control | rule | llm | clarify | degraded（哪一层决策）

# IntentLabel → 三轴基线映射（LLM 缺轴时的规则兜底；risk 偏保守，见 §1.5 代价不对称）
INTENT_AXIS_BASELINE: dict[str, tuple[str, str, str, str]] = {
    # intent: (mode, depth, risk, sub_intent)
    "file_query":   ("act", "fast",     "read",        "info_query"),
    "file_read":    ("act", "fast",     "read",        "doc_processing"),
    "file_write":   ("act", "standard", "write",       "doc_processing"),
    "web_query":    ("act", "fast",     "read",        "info_query"),
    "system_query": ("act", "fast",     "read",        "system_ops"),
    "chitchat":     ("answer", "fast",  "read",        "unknown"),
    "complex_task": ("act", "deep",     "write",       "unknown"),
}
```

**硬约束**：`intent` / `command_mode` 字段**必须保留**（orchestrator `_route_after_intent`、PET-14 `_chitchat_metadata` 依赖它们）。三轴是**新增**，不是替换。`INTENT_AXIS_BASELINE` 是兜底，LLM 给了合法三轴就以 LLM 为准。

### 1.2 `route()` 入口签名（PET-26 新建 `ai-python/app/core/router.py`，冻结）

```python
async def route(
    input_text: str,
    *,
    task_state: str = "idle",          # idle|running|paused|waiting_confirm|failed
    agent_config: "AgentConfig | None" = None,
    explicit_command_mode: "CommandMode | None" = None,
    recent_summary: str = "",          # 最近 3-5 轮摘要（可选，评审 §1.3）
) -> RouterDecision: ...
```

阶梯顺序（**短路**，命中即返回，不再往下）：
1. **L0 控制**：`task_state` + 控制词（继续/停/取消/暂停/确认/重试/好/可以/不对）→ `source="control"`，`continuation=True`，按评审 §1.3 状态表给 mode（多为 `act` 或 `clarify`），**不调 LLM**。
2. **L1 规则**：显式命令（打开X/扫描Y/查Z）、否定词典（不用/别/不是让你）翻转意图、文件路径/应用名 → `source="rule"`，高置信直出三轴，**不调 LLM**。
3. **L2 云端 LLM**：调既有 `intent.classify`（PET-25 已扩三轴）→ `source="llm"`。
4. **L4 澄清**：低置信 / 高风险且信息不足 / Router 不可用 → `mode="clarify"`, `needs_clarify=True`, `source="clarify"`（评审 §1.6 单点故障默认澄清/只读，**不默认执行**）。

### 1.3 评测样本契约（PET-27，冻结 JSONL 行结构）

```json
{"id":"r0001","text":"帮我写一封请假邮件","task_state":"idle","expect":{"mode":"act","depth":"standard","risk":"read","sub_intent":"writing"},"category":"writing_no_tool","note":"纯文本任务，不需工具，不得误判为闲聊"}
```

`category` 必覆盖评审 §1.5 八类：`explicit_task` / `explicit_chitchat` / `ambiguous` / `negation` / `multi_intent` / `continuation` / `asr_error` / `attachment`。

---

## 2. 泳道划分与依赖图（尽量并行，诚实标注串行点）

| 泳道 | 卡 | 可写文件（非重叠） | 依赖 |
|---|---|---|---|
| **A** | PET-25 | `router_schema.py`(新)、`intent.py`、`prompts/intent.py`、`tests/test_intent.py` | 无（契约源由本说明 §1.1 冻结，A 逐字建 schema） |
| **B** | PET-26 | `router_rules.py`(新)、`router.py`(新)、`tests/test_router_rules.py`(新)、`tests/test_router.py`(新) | import A 的 `router_schema`（契约已冻结，可并行编码；运行期需 A 的 schema 文件就位） |
| **C** | PET-27 | `eval/routing/**`(新)、`tests/test_routing_eval.py`(新)、`report/PET-27-报告.md`(新) | 数据集**完全独立**可并行；runner 打分需 B 的 `route()` |
| **D** | PET-28 | `orchestrator.py`（仅 `classify_intent_node` / `_route_after_intent` 接线段）、`tests/test_router_wiring.py`(新) | 需 A 三轴 + B `route()`；可先按冻结签名写接线，集成在 A/B 后 |

**并行策略**：
- **Phase 1（真并行）**：A ∥ B ∥ C-数据集 ∥ D-接线草稿。四者写**互不重叠**的文件；B/C/D 按 §1 冻结契约编码，import 路径已定。
- **Phase 2（集成）**：A 的 `router_schema.py` 就位后，B/C/D 跑各自 pytest；C-runner 与 D 接线在 B 的 `route()` 就位后联调。
- **主控**：冻结契约（本说明）→ 逐卡 verify（相对开工快照只多白名单文件）→ 统一 commit → 真壳集成验收（重启 Python 需另行授权，见 §4）。
- **降串行可选**：若用户希望 B/C/D 立即能跑，主控可在派发前**预建** `router_schema.py`（§1.1 逐字），则 A 只扩 `intent.py`，四泳道全程真并行。是否预建由用户定。

---

## 3. 全局硬约束（每卡都适用，违反即停手上报）

1. **密钥**：`ai-python/.env` 的 `DASHSCOPE_API_KEY` / `JWT_SECRET` 为空值，真实值在 Windows 用户环境变量。**只允许判断有没有，禁止读取或回显值**。**任何 token/密钥不得写进 `.run/` 或报告**。评测 runner 调云端 LLM 用的是服务既有 env 密钥，不得打印其值。
2. **git**：子代理**禁止** commit / push / stash / checkout / reset / clean。提交由主控统一做。**永不 stage `ai-python/.env`**。
3. **服务**：**禁止重启或 kill 任何服务**；**禁止起真壳**（`npm run tauri dev` 与 Alt+Space 是单实例资源，真壳验收只由主控跑）。web / Vite / MySQL / Redis 及无关进程不许动。子代理改 `intent.py` 后** live :8000 不会热更**——验收以 **in-process pytest** 为准，真壳集成是主控的事。
4. **不 mock / 不伪造**：禁止起 mock / 替身服务、伪造真壳数据、用浏览器态截图冒充真机。评测 runner 是**独立 in-process 脚本**（import `route()`），不碰运行中的 :8000。
5. **D29**：禁止引用 `_L3归档_md/**` 内容编码（尤其 `P4_多Agent编排阶段规划.md` §2.3）。
6. **PET-14 铁律**：不碰 `emotion.py`，不为情绪识别加任何 LLM。Router L2 的 LLM 只用于**意图**。
7. **不重建既有能力**：`run_supervisor_task` / `build_worker_graph` / `interrupt` 确认门 / `stop_task` / `sandbox_guard` / `_HIGH_RISK_TOOLS` 全部保留；PET-28 只**强化**，不重写。`gen/schemas/capabilities.json` 已是 `["main","pet"]`，**禁止为对齐文档跑 cargo build 重写它**。
8. **不修 `test_wake.py` flake**（计时敏感，已知 flake，只披露不修）。
9. **定位按符号名，不按行号**（行号随并行泳道漂移）。开工前**现采** `git status --short` 作快照，白名单判定相对快照，不照抄卡内 HEAD。
10. **云端 LLM 成本**：PET-27 评测全量 300–500 条 × L2 调用有真实 API 成本。runner **必须带缓存 + rules-only/full 双模式**，先跑 rules-only 与子集 smoke，全量 LLM 跑要**披露调用条数**；不得无缓存反复全量重跑。

---

## 4. 主控集成验收（子代理不做，主控独占）

- 四卡 pytest 全绿 + 白名单自查后，主控统一 commit。
- 真壳集成：重启 Python(:8000) 加载新 router（**需用户另行授权重启**，本说明不预授权），经真后端发任务，取证 `route()` 三轴决策日志 + `mode=answer` 跳过工具 + `risk=destructive` 触发确认 + chitchat 情绪链（PET-14）未断。
- 评测指标门槛（评审 §1.5，**代价不对称**）：任务召回 ≥ 98%、闲聊精确率 ≥ 90%、澄清率 5–15%；任务误判为闲聊（用户可见失败）比闲聊误判为任务（多花算力）更严重，阈值偏任务/澄清。**未达标只记录事实，不许擅自改口径或伪造指标**。

---

## 5. 停手条件（任一命中即停，如实上报主控，不许绕过）

- 发现必须改 Rust / 前端 / `emotion.py` / `ws_events.py` 字段结构才能成立 → 停，交主控裁决。
- 发现必须重建 `run_supervisor_task` / 确认门 / 工具门 → 停（本波次只强化不重写）。
- 评测必须无缓存反复全量调云端 LLM 才能跑 → 停，上报成本，交主控定子集规模。
- 真壳起不来 / 需重启服务 → 停，写「环境阻塞，未联调」，不许浏览器态冒充。
- 三轴与既有 `command_mode` / PET-14 情绪链冲突无法两全 → 停，贴冲突证据，交主控裁决。