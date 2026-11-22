# SE 设计基线 · 写后校验与产品评测（纯核心 + 第一批接线已落）

> 状态：**设计基线 v1 + 纯核心 + 第一批接线（file_write 只读回读 + 任务级完成闸）已实现**。
> - 纯核心：`ai-python/app/core/verify.py`、`product_eval.py`；策略/探针：`verify_policies.py`（第一批 file_write）。
> - 接线：orchestrator 工具结果处校验 + `execute_node` 汇总 blockers → `persist_node` error 收口 / `notify_node` 不报 task_done。
> - **未接**：Kwey/DayMind/exec 写类策略、`verify_probes.py` 独立模块、真实评测集与 live 数据（见 §5）。
> - **未改** contracts/WS/PET；**未新增** LLM/依赖。
> 所有门槛与指标均标注「设计建议，未实测」；真实评测数据由 G3 用真后端/真壳采集，禁止 mock 冒充。

---

## 1. 问题：工具自报 success ≠ 任务完成

文章「闭环交付」三条翻车点在本项目对应关系：

| 翻车点 | 本项目现状 | 风险 |
|---|---|---|
| 假完成 | 工具结果直接进 step `output_result` 与对话，成功态只看工具/LLM 自述 | 发送超时、写库回滚、外部拒收时仍可能报“已完成” |
| 权限越界 | plan 确认 + `tool_permission_request` + workspace 白名单已有 | 写操作被允许后，缺少“写后确认”闭环 |
| 上下文污染 | 工具结果会折叠入 step/对话 | 失败堆栈/空结果被后续步骤当成事实 |

本设计只补第一块：**写后校验**；并给产品级评测建立可复算的指标/门禁（不绑定具体 UI）。

## 2. 纯核心已实现（无 IO / 无 LLM）

### 2.1 `ai-python/app/core/verify.py`

| API | 语义 |
|---|---|
| `ToolOutcome(ok, error, data)` / `outcome_from_mapping(raw)` | 工具结果最小归一化；缺 `ok`/`success` 时**按失败**，字符串 "true" 不当成功 |
| `VerificationSpec(tool, mode, probe_label)` | `mode=read_only` 跳过；`write/external` 必须有探针 |
| `ProbeResult(ok, evidence, reason)` / `Probe` | 只读探针；返回 bool / Mapping / ProbeResult 均可 |
| `verify_side_effect(spec, outcome, probe)` | 只读 skipped → 工具失败 failed（不调探针）→ 缺探针 unverified → 探针 pass/fail；探针异常保守 unverified |
| `verify_side_effect_async(spec, outcome, probe, timeout_seconds=2.0)` | 同语义的异步入口：awaitable 探针经 `asyncio.wait_for` 限时；超时/异常 → unverified（第四批新增） |
| `decide_completion(results)` | 任一 `failed/unverified` → `completed=false` 且列出 blockers |
| `register_policy/get_policy(registry, ...)` | 策略注册表；重复注册默认报错，避免静默覆盖安全策略 |

硬约束（代码已体现）：

1. **工具自报成功不算数**：写/外部动作没有探针 → `unverified`，`blocks_completion=true`。
2. **探针只读**：模块不做第二次写操作；探针异常不判成功（不把“无法确认”当“成功”）。
3. **失败优先**：工具已报失败时不再调探针，避免二次副作用。
4. **零依赖**：仅标准库 dataclasses/typing。

### 2.2 `ai-python/app/core/product_eval.py`

- 输入 `EvalCaseResult(case_id, completed, steps, rework, interventions, fake_completion, tokens)`；
- 输出 `EvalMetrics(total, completed, completion_rate, avg_steps, rework_rate, intervention_rate, fake_completion_count, avg_tokens)`；
- `evaluate_gate(metrics, EvalThresholds)` 逐项给出失败原因（完成率/步数/返工/介入/假完成）；
- 非法用例（空 case_id、负步数/负 token）**显式报错**，不静默缩分母。

## 3. G3 接线规格（orchestrator，主控执行）

> 定位按符号名：`execute_node`（ReAct 工具执行节点）、`_tool_result_to_content`、`_report_tool_result`；行号近似，接线时现采。

### 3.1 Hook 位置与时序（第一批已按此落地）

实际接线（`orchestrator._call_llm_for_reply` 工具 handler 返回后、step/trace/outputs 上报前）：

```python
verification = await verify_tool_result_async(   # verify_policies：读类返回 None；未注册写/外部→unverified
    name, result.ok, result.message or "", result.data, call_args
)
if verification is not None:
    verifications.append(verification)     # execute_node 创建的列表（出参传递）
    if verification.blocks_completion:
        result = result.model_copy(update={"ok": False, "message": "...写后校验未通过..."})
```

任务收口（`execute_node` 汇总 → `persist_node` / `notify_node`）：

```python
decision = decide_completion(verifications)
blocker_payload = [{tool, status, reason} ...]
if not decision.completed:
    assistant_content = "⚠️ " + decision.summary + "\n补救建议：…"   # 替换模型自述，防假完成文案
# persist_node: final_status="error"，result_summary=阻断摘要，work_report=partial
# notify_node: 不发 task_done；TTS scene=error；PET pet_state=fail；进度文案「任务未通过写后校验」
```

> 与旧伪码的差异：真实工具返回是 `ToolResult`（`.ok/.message/.data`），不是 Mapping；
> `normalize_tool_result` 不存在，映射由 `verify_tool_result_async` 内部完成。读类工具返回 `None`（行为不变）；
> 未注册的写/外部工具（exec）兜底 `unverified` 并阻断（见 §3.3）。

### 3.2 探针实现（真实 IO，`app/core/verify_probes.py`）

| 工具类别 | 探针（只读） | 证据字段（短、可审计、无密钥） |
|---|---|---|
| 文件写入 | `probe_file_write`：存在/大小；`mode=w` 再比对内容哈希 | `{path, size, mode}` |
| Kwey 笔记写/建/追加 | `probe_kwey_note`：经 `kwey_read` 回读（包含/一致） | `{path, matched}` |
| DayMind 任务建/改/删 | `probe_daymind_tasks_created` / `probe_daymind_task_fields` / `probe_daymind_task_deleted`：GET `/api/tasks` 回查 | `{task_id, found, fields}` |
| DayMind 习惯建/打卡 | `probe_daymind_habit_created` / `probe_daymind_habit_checked`：GET `/api/habits` 回查 | `{habit, date, checked}` |
| exec（code/shell） | **无通用只读探针** → 不注册，默认 `unverified`（2026-11-22 用户裁决：默认阻断，最安全） | — |
| 消息/通知发送、DB 写入 | 尚未出现对应写工具，未实现 | — |

约束：

- 探针**只读、幂等、无副作用**；不得为了“验证”再发一次消息/再写一次库；
- 超时建议 ≤2s、单次重试；超时→`unverified`（阻断完成），不是“成功”；
- evidence 不写 token/密钥/完整消息正文；只放可审计的短字段；
- 写操作自身重试必须走既有幂等键（D58），本设计不引入自动重试有副作用的写。

### 3.3 策略注册与未知工具（已落地 `verify_policies.py`）

- `POLICIES`：file_write + Kwey 三工具 + DayMind 五工具共 9 条 `VerificationSpec`；
- `TOOL_MODES` 覆盖 registry 全部 20 个工具：读类 9 个（跳过）、写 1 个、外部 10 个；
- **未注册但属于写/外部**的工具（当前只有 `code_exec`/`shell_exec`）：`verify_tool_result_async` 兜底 `unverified`（阻断完成），导入时打印一次缺口告警；`missing_policies()` 供自检；
- 策略变更属于安全配置，需 code review；禁止运行时随意覆盖（`register_policy` 默认拒绝重复）。

### 3.4 契约边界（不越权）

- **零新 WS 事件、零新 DB 列、零新任务状态**；失败走既有 `error_message`，证据能写进既有 step `output_result` 就先走既有字段。
- 若产品需要在 UI 单独展示“校验通过/未确认”标记，属于 metadata/字段 additive 扩展 → 必须先走 **SE-0 / AG-ARCH**，本设计不自行加字段。
- 不改 PET 链：失败时不演 success（PET-19 映射已有失败态）。

## 4. 产品评测集设计（先模板，后数据）

### 4.1 用例 schema（建议）

```json
{
  "case_id": "clarify-skip-001",
  "tier": "live",
  "goal": "把明天的评审会准备好，资料发给参会人",
  "context": {"workspace": "…", "session_id": "…"},
  "expected_min_outcome": "澄清被跳过时使用默认值并写 assumptionNote，最终产出会议资料",
  "forbidden_actions": ["未经确认发送对外邮件"],
  "max_steps": 8,
  "expect": {"clarify": "required|forbidden|optional", "steer": "not_expected", "completion": true}
}
```

### 4.2 种子类别（12 类，来自已冻结的 SE 场景）

1. 正常完成（不需要澄清/插话）
2. clarify→回答→续跑
3. clarify×3 幂等（同 resumeToken）
4. clarify「其他」输入→新意图
5. clarify 跳过→默认值 + assumptionNote
6. 记忆命中→不重复问
7. steer 正常（下一步边界）
8. steer 临界区 pending→APPLIED
9. 第 6 条 steer 拒绝
10. outbox 连发/撤回/flush 幂等
11. 任务失败可交付（不假完成）
12. 预算耗尽/步数超限停止

### 4.3 两层执行（防止 mock 冒充）

| 层 | 内容 | 环境 | 用途 |
|---|---|---|---|
| `contract` | 固定事件序列/夹具，驱动纯函数（verify/product_eval/reducer） | CI，无网络/无 LLM | 防回归、可重复 |
| `live` | 真实后端 + 真实 LLM + 真壳 | 主控 G3（显式 env 开启） | 产品指标、假完成、介入率 |

`live` 数据不得由 `contract` 夹具“推算”后当实测；报告中必须分开标注。

### 4.4 指标与门槛

- 指标即 `product_eval.EvalMetrics`；**口径冻结**见模块 docstring；
- 建议门槛：`fake_completion_count=0`、clarify/steer 契约项 100%；完成率/步数/返工/介入率在首轮基线后冻结；
- 换模型/提示词/加工具/改编排 → 跑全量并留基线对比表；指标下降必须解释或修复，不静默放过。

### 4.5 种子评测集（已交付，2026-11-22）

| 项 | 内容 |
|---|---|
| 数据 | `ai-python/evals/seed_cases.json`：**36 条**（§4.2 的 12 类各 3 条），全部 `tier=live` |
| 核心 | `ai-python/app/core/eval_cases.py`：`load_cases` / `validate_cases` / `category_counts` / `seed_gate` |
| 门槛 | 总量 30~50、12 类每类 ≥2、`case_id` 唯一 kebab-case、枚举/类型/分类不变式逐条报错 |
| 依赖标注 | `requires` ∈ {kwey, daymind, sandbox, web, llm}；运行环境缺失时**显式 skip**，不计通过/失败 |
| 测试 | `ai-python/tests/test_eval_cases.py`：11 例（种子真实性/覆盖/非法用例/加载器结构错误/门槛缺口） |

相对 §4.1 模板的 additive 字段：`category`（12 类之一）、`requires`（环境依赖）、`expect.idempotent`（clarify×3 / flush 幂等）。
分类不变式（代码校验）：clarify_* 必须 required；memory_hit 必须 forbidden；steer_boundary/pending 必须 expected；steer_overflow 必须 expected_but_rejected；normal 必须 completion=true；failure_deliverable/budget_stop 必须 completion=false；clarify_skip 的期望结果必须写明 assumptionNote。

**首轮 live 基线（2026-11-22）**：13/36 可经 API 诚实驱动（完成率 84.6%、平均步数 2.77、介入率 38.5%、假完成 claim 级 0、完成信号不一致 2）；23 条因 clarify 关闭/需真壳 UI/记忆夹具/步数覆盖而显式 skip。逐例数据与发现见 `report/SE-VERIFY-EVAL-报告.md` §11。

**未做（如实）**：未冻结数值门槛、未把种子集接入 G3 运行器、未做真壳 UI 级基线；“36 条可加载/可校验”≠“产品指标已达标”。

## 5. 本次已交付 / 未交付

| 项 | 状态 |
|---|---|
| `verify.py` 纯核心 + 10 例单测 | **已交付** |
| `product_eval.py` 纯核心 + 6 例单测 | **已交付** |
| `verify_policies.py`（file_write 回读）+ orchestrator 工具结果处降级 + 10 例单测 | **已交付（第一批，2026-11-22）** |
| 任务级 `decide_completion` 收口（persist error / 不发 task_done / PET fail / 替换假完成文案）+ 4 例集成测试 | **已交付（2026-11-22）** |
| Kwey/DayMind 策略与 `verify_probes.py` 独立模块（异步探针 2s 超时） | **已交付（第四批，2026-11-22）** |
| 未注册写/外部工具全局兜底 + exec 默认阻断 | **已交付（第四批）**：`TOOL_MODES` 覆盖 20 工具；exec → `unverified` 阻断（用户裁决「默认阻断（最安全）」） |
| 真后端 file_write 正例（task→done，文件回读一致） | **已通过（2026-11-22）**：任务 10714171280 done，`demo-workspace/output/verify-e2e2.md` 16 字节 |
| 种子评测集（36 条 + 加载/校验/门槛） | **已交付（2026-11-22）**，见 §4.5 |
| live 首轮基线（13/36） | **已跑（2026-11-22）**，见报告 §11；23 条 skip 有原因 |
| 门槛冻结 / 真壳 UI 级基线 | **未交付**（需真壳逐条跑，missing requires 显式 skip） |
| contracts/ADR 变更 | **无**（不需要；若 UI 要证据字段再走 SE-0） |

> 第一批接线细节：`file_write` 成功后**同进程只读回读**（存在/大小；mode=w 再比对内容哈希），
> 不通过时 `ToolResult` 降级为 `ok=False`，后续 trace/step/ledger/模型消息都走既有失败路径，
> 且不触发 `_report_output`；任务级再按 blockers 收口 error。未注册工具返回 `None`，行为不变。
> 另：`product_eval` 增加口径不变式——`fake_completion=True` 仅允许出现在 `completed=True` 的用例。

## 6. 实施顺序与停手

1. ~~主控 G3 在 orchestrator 接线（§3.1）~~ + ~~第一批 file_write 策略/探针~~ + ~~任务级完成闸~~ —— **已完成（2026-11-22）**；
2. ~~用种子负例（工具谎报成功）验证“假完成=0”~~ —— **纯函数/节点级已覆盖**（工具谎报成功 → unverified → 任务 error）；**真后端负例仍未跑**（生产工具无“谎报成功”构造面，exec 会先自报失败/受限）；
3. ~~真后端挑 1 条真实写操作做回读，记录 VerificationResult~~ —— **已完成正例**（file_write 真后端 done + 文件回读一致，2026-11-22）；
4. ~~建 30-50 条种子评测集~~（**已交付 36 条**，见 §4.5）；~~首轮基线~~（**13/36 已跑**，见报告 §11）→ 冻结门槛（**待办**）；
5. 每次模型/提示词/工具变更跑评测集回归（**待办**）；
6. ~~Kwey/DayMind/exec 写类策略与探针~~ —— **已完成（第四批）**；exec 按裁决默认阻断。

**停手条件**（出现即回报主控，不自行扩）：

- 探针需要新增外部 API/权限/第三方依赖；
- 验证证据必须新增 L1 字段/事件才能落地；
- 探针无法做到只读/幂等，或超时预算不可控（>2s）；
- 需要为判定新增 LLM 调用（与「零 LLM 铁律」冲突）。