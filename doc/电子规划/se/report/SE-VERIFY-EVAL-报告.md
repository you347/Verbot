# SE 执行报告 · 写后校验 + 产品评测（按主控「按建议来」落地）

- 触发：用户 2026-11-20「可以，按建议来」——执行上一轮建议：
  ① 把 Agent 产品三思路转成 **G3 产品验收清单**（不新增功能卡）；
  ② 先做「写后校验 + 产品评测集」的第一块。
- 依据：`doc/电子规划/se/G3-产品验收清单.md`（本批新建）、`design/SE-写后校验与产品评测.md`、ADR D58/D56、`SE-派发说明.md` §4/§6。
- 边界：第一批只新增**纯核心模块 + 单测 + 设计/清单/报告**；第二批按主控批准接了 **orchestrator 一处 file_write hook（+22 行，insert-only）**；**2026-11-22 主控接管补完**追加**任务级完成闸**（execute 汇总 blockers → persist error → notify 不报 task_done / PET fail），并修复旧夹具、补集成测试；**未改** contracts / WS / PET / 其它共享逻辑；**未新增** LLM/依赖；未起服务/真壳；未读/回显密钥；未 commit。

## 0. 结论速览

| 项 | 结果 |
|---|---|
| G3 产品验收清单 | **已交付** 8 项（完成率/澄清闭环/插话闭环/假完成=0/可追溯/成本步长/失败可交付/评测回归） |
| 写后校验纯核心 | **已交付** `app/core/verify.py`：工具自报成功 ≠ 完成；缺探针 unverified；探针只读/异常保守 |
| 产品评测纯核心 | **已交付** `app/core/product_eval.py`：完成率/步数/返工/介入/假完成/token + 阈值门禁 |
| 单测 | **31 passed**（verify 10 + product_eval 7 + verify_policies 10 + 任务级完成闸集成 4）；全量 **1098 passed / 33 skipped** |
| 共享文件 | **file_write hook + 任务级完成闸**（`orchestrator.py` 仅 verify hook/收口守卫；其余共享逻辑零改动） |
| 任务级完成闸 | **已交付**：execute 汇总 blockers → persist `error`、work_report `partial`；notify 不发 task_done、TTS error、PET fail；模型「已完成」自述被阻断摘要替换 |
| 契约 | **零改动**（不需要新事件/字段；若 UI 要校验标记再走 SE-0/AG-ARCH） |
| 真机/实测 | **未跑**；G3 清单数值门槛均为「设计建议，未实测」 |

## 1. 交付物

### 1.1 代码（新增，纯函数零 IO）

| 文件 | 内容 |
|---|---|
| `ai-python/app/core/verify.py` | `ToolOutcome` / `VerificationSpec` / `ProbeResult` / `verify_side_effect` / `decide_completion` / `register_policy` / `get_policy` |
| `ai-python/app/core/product_eval.py` | `EvalCaseResult` / `EvalMetrics` / `EvalThresholds` / `compute_metrics` / `evaluate_gate` / `validate_case_result` |
| `ai-python/app/core/verify_policies.py` | 第一批策略：`file_write` 只读回读（存在/大小/内容哈希；mode=w|a）；未注册工具返回 None（行为不变） |

硬规则（代码级）：

1. 写/外部动作 **必须**有只读探针；没有 → `unverified` 且阻断完成（防假完成第一原则）。
2. 工具自报失败时**不调探针**，避免二次副作用；探针异常 → `unverified`（不把无法确认当成功）。
3. `decide_completion` 任一 `failed/unverified` → 不得宣称完成，并列出 blockers。
4. 评测非法用例（空 id/负步数/负 token）显式报错，不静默缩分母。

### 1.2 测试（新增）

| 文件 | 用例数 | 覆盖 |
|---|---|---|
| `ai-python/tests/test_verify.py` | 10 | 只读跳过 / 缺探针 / 工具失败优先 / 探针 true/false/异常 / 返回形态归一 / 完成聚合 / 策略注册 |
| `ai-python/tests/test_product_eval.py` | 7 | 空集 / 混合指标 / 非法用例 / 门槛通过 / 门槛失败（含假完成）/ 校验错误汇总 / 假完成口径不变式 |
| `ai-python/tests/test_verify_policies.py` | 10 | file_write 回读 verified/failed/append/失败优先/未注册/缺路径 + orchestrator 接线源码门禁 |
| `ai-python/tests/test_verify_integration.py` | 4 | execute 阻断假完成文案 / 无写工具不误伤 / persist 报 error+partial / notify 抑制 task_done + PET fail |
| `ai-python/tests/test_orchestrator.py` | 1 改 | `test_execute_reports_output_after_file_write` 夹具改为真实临时文件 + `mode=w`（原先假路径/非法 overwrite 会被新探针正确拦截） |

### 1.3 文档（新增）

| 文件 | 用途 |
|---|---|
| `doc/电子规划/se/G3-产品验收清单.md` | 8 项产品级 G3 判据（含建议门槛、取证方式、放行规则） |
| `doc/电子规划/se/design/SE-写后校验与产品评测.md` | 模块 API、orchestrator hook 规格、探针契约、评测集 schema/两层执行/门槛 |
| `doc/电子规划/se/report/SE-VERIFY-EVAL-报告.md` | 本报告 |

## 2. 测试原始输出

```
$ py -3.14 -m pytest ai-python/tests/test_verify.py ai-python/tests/test_product_eval.py -q
................                                                         [100%]
=============================== warnings summary ===============================
..\..\AppData\Local\Programs\Python\Python314\Lib\site-packages\langsmith\_internal\_beta_decorator.py:92: 13 warnings
  DeprecationWarning: 'asyncio.iscoroutinefunction' is deprecated ...
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
16 passed, 13 warnings in 0.25s
PYTEST_EXIT=0

# 2026-11-22 主控接管补完后（含任务级完成闸）
$ py -3.14 -m pytest tests/test_verify.py tests/test_product_eval.py tests/test_verify_policies.py tests/test_verify_integration.py -q
31 passed, 13 warnings in 0.78s
PYTEST_EXIT=0

$ py -3.14 -m pytest -q        # 全量
1098 passed, 33 skipped, 21 warnings in 37.91s
PY_EXIT=0
（首次全量在 test_ws_auth 段 effects.py close 处遇到环境性 139 崩溃，复跑全绿；未改测试、不修 flake，如实披露。）
```

（warnings 为第三方 langsmith DeprecationWarning，与本批代码无关。）

## 3. 给项目的直接帮助

1. **防“假完成”有了可执行的判定**：不再是“工具返回 200 就算成功”，而是“写后只读回查通过才算完成”；任务级收口已接 `decide_completion`，可直接支撑 G3-P4（file_write 批次）。
2. **产品验收不再只看 UI**：`product_eval` 把完成率、平均步数、返工率、介入率、假完成数变成可复算指标，G3 可贴真值而不是印象。
3. **给 SE-6/7 的 G3 提供硬门槛**：clarify/steer 契约项 100%、假完成=0、失败可交付——与现有 pytest/vitest/真壳门禁互补。
4. **不搅动现有契约**：纯核心先行，G3 再接线；无需新事件/新列，避免为“校验”再造第二真源。

## 4. 未交付 / 待主控 G3

- **orchestrator 接线**：file_write 第一批**已交付**（工具结果后回读 + 失败降级 + 任务级 `decide_completion` 收口：persist error / 不发 task_done / PET fail）；其余写工具的探针未接。
- **探针实现**：file_write 回读已接（存在/大小/哈希；append 仅大小）；消息回查/任务创建回查/DB SELECT/外部回执未实现。
- **策略数据模块**：`verify_policies.py` 已为 file_write 注册；其余写/外部工具（Kwey/DayMind/exec）待注册；未注册写工具的“默认 unverified”尚未做全局兜底（需工具分类 + exec 口径裁决）。
- **评测集与 live 数据**：30-50 条种子用例、基线、门槛冻结；需真后端/真壳，本批未跑，**不得把未测值写成达标**。
- G3 清单 P1-P8 全部**未实测**；“假完成=0”目前在 **file_write 单步级 + 任务级收口**有代码拦截与节点级负例，真后端负例与其余写工具尚未闭环。

## 5. 停手检查

| 条件 | 状态 |
|---|---|
| 新增第三方依赖 / 新增 LLM | **否**（仅标准库） |
| 改 contracts / ADR / WS 事件 / PET 链 | **否**（零改动） |
| 碰 orchestrator / 共享文件 | **获主控批准的第一批 file_write hook + 任务级完成闸**（insert-only，其余共享逻辑未碰） |
| 读取/回显密钥 / 起服务/真壳 / commit | **否** |
| 探针需要新外部权限、或验证必须加 L1 字段 | **未触发**；如接线时出现按设计 §6 停手上报 |

## 6. 下一步（建议顺序）

1. ~~file_write 回读接线~~（已完成，见 §7）。
2. ~~**任务级完成门禁**：在 ReAct 收口/持久化前用 `decide_completion` 阻断 done 与成功通知~~（已完成，见 §8）。
3. 扩写工具探针：消息发送回查、任务/日程创建回查、DB 写回读；未注册写工具默认不完成（exec 口径待裁决）。
4. 建 30-50 条评测集，先采基线 → 冻结门槛 → 纳入模型/提示词/工具变更回归。
5. 每条验收贴原始真值（VerificationResult / 状态 / 字节 / tokens / 截图），不接受只写“通过”。

## 7. 第二批：file_write 写后回读接线（2026-11-22）

- **新增** `ai-python/app/core/verify_policies.py`：`file_write` 策略 + 只读回读探针（存在/大小；mode=w 再比对内容哈希；mode=a 仅大小）；未注册工具返回 `None`。
- **修改** `ai-python/app/core/orchestrator.py`（+22 行，insert-only）：工具结果后调用 `verify_tool_result`；`blocks_completion` 时用 `ToolResult.model_copy(ok=False)` 降级，后续 trace/step/ledger/模型消息走既有失败路径，并跳过 `_report_output`。
- **新增** `ai-python/tests/test_verify_policies.py`（10 例）：回读一致/缺失/大小不符/同大小内容不符/append 仅大小/工具失败/未注册工具/缺路径/策略/接线源码门禁。

测试原文：

```
$ py -3.14 -m pytest ai-python/tests/test_verify.py ai-python/tests/test_verify_policies.py ai-python/tests/test_product_eval.py -q
26 passed, 13 warnings in 0.25s
PYTEST_EXIT=0

$ py -3.14 -m pytest ai-python/tests/test_health.py -q
41 passed, 14 warnings in 1.34s
HEALTH_EXIT=0
```

（首次 health 运行为环境瞬时 139，复跑 41 passed；未改测试、未修 flake，如实披露。）

**第二批仍未闭合（§8 已补）**：当时只在**工具步级**阻断“成功”；任务最终状态/成功通知仍可能由后续收口决定。**§8 已接任务级 `decide_completion` 并补集成测试**；仍未闭合的是其余写工具（Kwey/DayMind/exec）与真实后端负例。

## 8. 第三批：任务级完成闸（2026-11-22，主控接管补完）

- **执行链**：`execute_node` 建 `verifications` 列表 → `_call_llm_for_reply` 追加 `verify_tool_result` 结果 → `execute_node` 用 `decide_completion` 汇总 blockers：
  - 有 blocker 时用「⚠️ 阻断摘要 + 补救建议」替换模型自述（防「已完成」假文案），`TaskGraphState.verification_blockers` 回传；
  - `persist_node`：`final_status=error`（与 budget_exceeded 并列）、work_report `partial`、跳过成功摘要记忆；
  - `notify_node`：**不发 `task_done`**；TTS `scene=error`；PET `pet_state=fail`；进度文案「任务未通过写后校验」。
- **测试**：新增 `tests/test_verify_integration.py`（4 例：execute 阻断/无误伤、persist error+partial、notify 抑制 task_done+PET fail）；修复 `test_orchestrator.py` 旧夹具（真实临时文件 + `mode=w`）；`product_eval` 增加假完成口径不变式（fake 仅允许 completed=true）。
- **原始输出**：
  ```
  $ py -3.14 -m pytest tests/test_verify_integration.py tests/test_verify_policies.py tests/test_orchestrator.py::test_execute_reports_output_after_file_write -q
  15 passed
  $ py -3.14 -m pytest -q
  1098 passed, 33 skipped
  ```
- **未闭合（不夸大）**：仅 `file_write` 有策略/探针；Kwey/DayMind/exec 未注册（行为不变）；未注册写工具的全局“默认 unverified”兜底与 exec 完成口径待 AG-1 后续裁决；真后端「谎报成功」负例未跑，P4 不宣称整体通过。