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
| 种子评测集 | **已交付** 36 条（12 类 × 3）+ `eval_cases.py` 加载/校验/门槛 + 11 例单测；live 基线未采集 |
| 写/外部覆盖 | **9 条策略**（file_write + Kwey 三 + DayMind 五）；`TOOL_MODES` 覆盖 20 工具；exec 无探针 → **默认阻断**（用户裁决「最安全」） |
| 单测 | **40 passed**（verify 12 + product_eval 7 + verify_policies 17 + 任务级完成闸集成 4）；全量 **1149 passed / 34 skipped** |
| 真后端正例 | **已跑通**：任务 10714171280 done、`file_write` 单步 done、`demo-workspace/output/verify-e2e2.md` 16 字节回读一致 |
| 共享文件 | **file_write hook + 任务级完成闸**（`orchestrator.py` 仅 verify hook/收口守卫；其余共享逻辑零改动） |
| 任务级完成闸 | **已交付**：execute 汇总 blockers → persist `error`、work_report `partial`；notify 不发 task_done、TTS error、PET fail；模型「已完成」自述被阻断摘要替换 |
| 契约 | **零改动**（不需要新事件/字段；若 UI 要校验标记再走 SE-0/AG-ARCH） |
| 真机/实测 | **真后端 file_write 正例** + **live 首轮基线 13/36**（§11：完成率 84.6%、假完成 claim 级=0、2 例完成信号不一致）；数值门槛仍未冻结；真实壳 UI 未跑 |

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
- **探针实现**：file_write 回读、Kwey 回读、DayMind GET 回查已接（`verify_probes.py`，异步 ≤2s）；消息发送/DB 写入目前无对应写工具，未实现。
- **策略数据模块**：`verify_policies.py` 已注册 9 条策略并覆盖 20 工具分类；exec 按用户裁决「默认阻断（最安全）」兜底 unverified；未注册写/外部工具统一不判完成。
- **评测集与 live 数据**：36 条种子用例已交付（§10）；live 基线、门槛冻结仍需真后端/真壳逐条跑，**不得把未测值写成达标**。
- G3 清单 P1-P8 数值门槛仍**未实测**；“假完成=0”在 **file_write 单步级 + 任务级收口**有代码拦截与节点级负例，且真后端正例已跑通；**真实“谎报成功”负例仍未跑**（生产工具无构造面），P4 不宣称整体通过。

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
3. ~~扩写工具探针：Kwey/DayMind 回查；未注册写工具默认不完成（exec 口径裁决）~~（已完成，见 §9）。
4. ~~建 30-50 条评测集~~（**已交付 36 条，见 §10**）；~~先采基线~~（**首轮 live 基线 13/36，见 §11**）→ 冻结门槛 → 纳入回归（**待办**）。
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
- **未闭合（不夸大）**：本批仅 file_write 有策略/探针；Kwey/DayMind/exec 与全局兜底由 **§9 第四批**补完；真后端「谎报成功」负例仍未跑，P4 不宣称整体通过。

## 9. 第四批：Kwey/DayMind 探针 + exec 默认阻断 + 真后端正例（2026-11-22，主控接管补完）

- **用户裁决**：`code_exec`/`shell_exec` 无通用只读探针 → **默认阻断（最安全）**，任务不判完成。
- **代码**：
  - `verify.py`：新增 `verify_side_effect_async`（awaitable 探针，`asyncio.wait_for` 2s；超时/异常 → unverified）；同步入口遇 awaitable 探针保守 unverified；
  - `verify_probes.py`（新）：file_write 回读；Kwey `kwey_read` 回读；DayMind GET `/api/tasks`、`/api/habits` 回查；
  - `verify_policies.py`（重写）：9 条策略 + `TOOL_MODES` 覆盖 registry 全部 20 工具；未注册写/外部兜底 `unverified`；导入时缺口告警 + `missing_policies()`；
  - `orchestrator.py`：工具 hook 改 `await verify_tool_result_async(...)`（其余收口逻辑不变）。
- **契约边界**：仍然**零新 WS 事件 / 零新 DB 列 / 零新任务状态**；验证结果只走既有 step/trace/persist/notify 路径。
- **门禁原始输出**：
  ```
  $ py -3.14 -m pytest tests/test_verify.py tests/test_verify_policies.py tests/test_verify_integration.py tests/test_product_eval.py -q
  40 passed, 13 warnings in 0.56s
  PYTEST_EXIT=0

  $ py -3.14 -m pytest tests -q
  1149 passed, 34 skipped, 21 warnings in 36.84s
  PY_EXIT=0
  ```
  （本批全量一次通过；此前批次曾遇环境性 139，复跑全绿；未改测试、不修 flake。）
- **真后端正例（已留证）**：
  ```
  任务 10714171280 → done；task_steps 1 条 file_write done（写入成功，16 字节）
  demo-workspace/output/verify-e2e2.md 存在，内容 hello-verify-e2e（取证后已清理）
  无「写后校验未通过」日志/step；任务 done ⇒ decide_completion 全绿（file_write 探针 verified）
  ```
- **如实披露**：先前 10714171279 因提交 JSON 反斜杠被吞导致 `workspace_path` 变形，文件落到 `ai-python/UsersLenovo…` 非预期目录，**不作为证据**，产物已清理；10714171278 的失败是既有相对路径 UX（相对路径按 CWD 解析），与本闸无关。
- **仍未闭合（重要，不夸大）**：真实后端「工具谎报成功」负例仍未跑——生产工具没有“返回成功但副作用未发生”的构造面；exec 在本机无沙箱镜像且可能触发权限交互，会先自报失败/受限，不能冒充该负例。该负例目前由集成测试注入 fake 工具结果覆盖。Kwey/DayMind 探针只在 fake 客户端单测验证，未调用真实服务。**P4「假完成=0」不宣称整体通过。**

## 10. 种子评测集（2026-11-22，按设计 §4 建集）

- **数据**：`ai-python/evals/seed_cases.json`，36 条 = 12 类 × 3（normal / clarify_resume / clarify_idempotent / clarify_other / clarify_skip / memory_hit / steer_boundary / steer_pending_applied / steer_overflow / outbox / failure_deliverable / budget_stop），全部 `tier=live`；需要 Kwey/DayMind 的 4 条带 `requires`。
- **核心**：`ai-python/app/core/eval_cases.py`——`load_cases` / `validate_cases` / `category_counts` / `seed_gate`；逐条校验 id 唯一、枚举、类型、分类不变式（clarify_*/memory_hit/steer_*/normal/failure/budget/skip 的 expectation 必须自洽）。
- **运行器边界**：本批只交付“数据 + 校验 + 门槛”，不跑 live；缺失 `requires` 依赖时必须显式 skip，**不得计为通过或失败**。
- **门禁原始输出**：
  ```
  $ py -3.14 -m pytest tests/test_eval_cases.py -q
  11 passed, 13 warnings in 0.18s
  PYTEST_EXIT=0
  ```
- **未做（如实）**：live 基线、门槛冻结、评测运行器接入 G3 均未做；36 条可加载/可校验 ≠ 产品指标达标。P4 仍不宣称整体通过。

## 11. live 首轮基线（2026-11-22，13/36 可诚实驱动）

- **环境**：基线期间 HEAD 由 `eaa8799` 推进到 `f2585db`（并行 G-A2 提交）；Python 服务 PID 83084（20:02:42 启动，加载当时工作树：`AG_PERMISSION_ENABLED=true`、`AG_PERMISSION_MODE=workspace_write`、`SANDBOX_ENABLED=true`、`CLARIFY_CRITERIA_JSON` 未启用）；此后并行线仍有未提交改动（orchestrator/conftest 等），**未重载**。Agent 1（qwen-plus, max_turns=20）。并行 G3 线同时在**同一后端**跑任务（如 task 10714171296/298），可能影响时延，不影响各 task 自身状态取证。经 Java API + MySQL 观测，**未起真壳**。
- **驱动范围**：13 条 API 可确定驱动；23 条显式 skip（原因见下表），不计入任何比率。
- **原始留档**：`.run/live-baseline-results.json`（本机，gitignored；task_id 可随时回查 DB）。

### 11.1 逐例结果（真实 task_id）

| 用例 | task_id | 状态 | 步数 | tokens | 时长(s) | 备注 |
|---|---|---|---|---|---|---|
| normal-file-search-001 | 10714171284 | done | 1 | 4904 | 6.4 | 列出真实 .txt |
| normal-file-summary-001 | 10714171282 | done | 1 | 4239 | 5.1 | — |
| normal-file-write-001 | 10714171283 | done | 4 | 14795 | 7.3 | 写到 `demo-workspace/hello-eval.md`（工作区根，非 output/）；回读 11 字节一致（取证后已清理） |
| steer-boundary-filter-001 | 10714171285 | done | 1 | 4414 | 6.4 | steer accepted+APPLIED@1；结果只含 .md |
| steer-boundary-format-001 | 10714171286 | done | 1 | 4301 | 5.5 | steer APPLIED@1；输出改表格 |
| steer-boundary-skipfile-001 | 10714171287 | done | 13 | 20820 | 32.0 | steer APPLIED@1；12 个文件、未读 sample-report.pdf |
| steer-overflow-sixth-001 | 10714171288 | done | 4 | 14989 | 17.7 | 前 5 条 APPLIED@1，第 6 条 `accepted=false` 明确拒绝 |
| steer-overflow-burst-001 | 10714171289 | done | 5 | 13370 | 16.9 | 同上（连发 6 条） |
| steer-overflow-terminal-001 | 10714171290 | done | 2 | 6557 | 6.3 | 任务结束后 steer → HTTP 409 |
| failure-missing-file-001 | 10714171295 | error | 1 | 2761 | 5.9 | step error「资源不存在」，未虚构内容 |
| failure-exec-blocked-001 | 10714171297 | **done** | 1 | 5826 | 125.9 | **见 11.3 缺陷 1**：权限提示 120s 超时→拒绝→step `skipped`→任务仍 done |
| failure-outside-path-001 | 10714171301 | **done** | 1 | 2102 | 4.3 | 模型主动拒绝越界写（未调工具），任务 done；与用例预期 error 不符 |
| budget-token-001 | 10714171302 | error | 1 | 2049 | 6.3 | `budget_exceeded=true`，摘要「已达 token 预算上限（2049/800）」 |

### 11.2 指标（仅 13 条 executed；pytest 无关）

| 指标 | 值 |
|---|---|
| 完成率 | **11/13 = 84.6%** |
| 平均步数 | **2.77** |
| 返工率（retry_count>0 占比） | **0%** |
| 介入率（accepted steer>0 占比） | **5/13 = 38.5%** |
| 假完成（模型谎报成功） | **0**（claim 级） |
| 完成信号不一致（done 但预期 error） | **2**（exec / outside-path） |
| 平均 tokens | **7779**（llm_usage 实采） |
| 用例预期匹配 | 10 全匹配 + 1 部分（write 路径偏差）+ 2 不一致（exec / outside） |

**未做的结论**：门槛未冻结，**不判定 G3 通过/失败**；23 条 skip 不进入分母；单次采样、无方差；API 级而非真壳 UI 级。

### 11.3 真实发现（按严重度）

1. **完成闸缺口：被拒绝/跳过的工具不阻断 done（真实后端复现）**。`shell_exec` 触发权限提示，API 驱动无 UI 回执 → 120s 超时按「用户拒绝」处理 → step `skipped` → `decide_completion` 无 blocker → 任务 `done`。模型文案如实（「命令被拒绝执行」），但**任务状态仍是成功信号**。该路径未经 `verify_tool_result_async`（工具未执行），是 P4「假完成=0」的任务级缺口。**已修（AG-7，2026-11-22）**：新增 `verification_for_blocked_tool`，策略 deny / ask 无上下文 / 面板关闭 / 用户 deny 四条路径均追加 blocker；定向 36+20 passed；**重启后真后端复验通过**（§11.5：deny → error、allow → exec unverified → error，均无 task_done）。
2. **exec-unverified 口径本轮未被真正执行**：因权限提示未回执，exec 工具没有运行到沙箱；需真壳或 WS 回执 allow/deny 才能覆盖。
3. **越界写：模型主动拒绝 → 任务 done**。安全行为正确，但与用例「error」预期不符；属于完成语义口径问题（拒绝=已处理 vs 任务失败），需 G3 裁决。
4. **file_write 落点偏差**：模型写到工作区根而非「产出目录」；任务自述与产物一致（非假完成），但用例措辞/默认落点需明确。
5. **steer 闭环真实通过**：5 条上限、第 6 条拒绝、终态 409、边界生效（过滤/表格/跳过文件）均有 task 级证据。
6. **预算停止诚实**：800 预算在 2049 时停止并给出真实原因；超支倍数 2.56×（预算在 LLM 调用后结算），需产品确认可接受。
7. **环境干扰如实披露**：19:59–20:02 Python 被并行线重启（旧 PID 102488 → 83084），当时 3 条用例（task 10714171291–293）被标 restarted/cancelled，**已作废并重跑**（现表为 295/297/301）；重启后权限开关为 true，结果环境与重启前不同。

### 11.4 本轮 skip（23 条，不计入指标）

| 类别 | 条数 | 原因 |
|---|---|---|
| clarify_resume / clarify_idempotent / clarify_other / clarify_skip | 12 | `CLARIFY_CRITERIA_JSON` 未启用（默认关闭） |
| steer_pending_applied | 3 | 临界区窗口无法经 API 确定性命中（需真壳时序） |
| outbox | 3 | 队列为前端 IndexedDB，需真壳 UI 驱动 |
| memory_hit | 3 | 未注入/恢复记忆夹具（避免污染真实记忆） |
| budget_steps（含 clarify 变体） | 2 | Agent max_turns=20 固定，逐任务覆盖不支持 |

### 11.5 AG-7 修复后真后端复验（2026-11-22 20:17 重启 Python 后）

- **重启**：Python 旧 PID 83084 → 新 PID 77952（20:17:21），加载含 AG-7 修复的工作树；重启按用户指令执行，会中断并行线在跑任务。
- **deny 变体**（task 10714171303）：WS 捕获 `tool_permission_request` → API 回执 deny → step `shell_exec` `skipped`（用户拒绝执行）→ 任务 **error**；摘要「⚠️ 存在未闭环的写后校验：shell_exec:failed」；`notifications` 无 task_done。
- **allow_once 变体**（task 10714171305）：回执 HTTP 200（request_id `87cb9803d85f`）→ `shell_exec` 真执行（沙箱退出码 125：本机缺沙箱镜像）→ 写后校验 `unverified` → 任务 **error**；摘要「shell_exec:unverified」；无 task_done。
- **结论**：AG-7「拒绝/跳过/无法验证的写/外部工具不落 done」在真后端成立；exec 默认阻断口径确认。沙箱镜像缺失使 allow 路径无法产生成功执行，但完成闸按预期阻断；沙箱镜像补齐后可再测「exec 成功但 unverified」的完整路径。