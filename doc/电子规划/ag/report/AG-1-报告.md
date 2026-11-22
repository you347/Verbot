# AG-1 执行报告 · 写后校验接线与完成门禁（第一批 file_write/任务级闸 + 第二批 Kwey/DayMind/exec 兜底）

- 卡：`doc/电子规划/ag/cards/AG-1-VERIFY.md`
- 裁决：用户 2026-11-22「接管并补完」——**在本工作区直接接管**（未采用 AG-0 的 worktree 路径）；AG 规划文档一并接管。
- 状态：**第一批 + 第二批已交付**（file_write/任务级闸 + Kwey/DayMind 异步探针 + exec 默认阻断 + 未注册写工具全局兜底）；用户 2026-11-22 裁决 `exec`「**默认阻断（最安全）**」。真实后端 file_write 正例已跑通；真实后端「谎报成功」负例仍未跑（生产工具无构造面），不宣称 P4 整体通过。

## 0. 结论速览

| 判据 | 结果 |
|---|---|
| file_write 写后回读 | **通过（真临时文件单测）**：存在/大小/mode=w 内容一致 → verified；缺失/大小不符/内容不符 → failed；append 仅大小 |
| 工具结果接线 | **通过**：`_call_llm_for_reply` 工具返回后校验；blocked 时 `ToolResult` 降级 ok=False（trace/step/ledger/模型消息走失败路径） |
| 任务级完成闸 | **通过（节点级集成测试）**：execute 汇总 blockers → persist `error` + work_report `partial`；notify 不发 task_done、TTS error、PET fail；模型自述被阻断摘要替换 |
| Kwey/DayMind 探针 | **通过（fake 客户端单测）**：`verify_probes.py` 只读回读；异步入口 2s 超时；真实服务未调用（不读 token） |
| exec 口径 | **已裁决 + 已落地**：`code_exec`/`shell_exec` 无通用探针 → 默认 `unverified` 阻断（用户「默认阻断（最安全）」） |
| 未注册写工具兜底 | **已落地**：`TOOL_MODES` 覆盖 20 工具；未注册写/外部 → unverified；导入时缺口告警 + `missing_policies()` |
| 真后端正例 | **通过**：任务 10714171280 `done`，`file_write` 单步 done，`demo-workspace/output/verify-e2e2.md` 16 字节、内容一致（任务 done 即 `decide_completion` 全绿） |
| 无误伤 | 无写工具/闲聊：`verification_blockers=[]`，回复原样 |
| 契约/状态/WS/DB | **零改动** |
| 门禁 | 定向 40 passed；全量见 §3（环境性 139 一次即复跑，不修 flake） |

## 1. 交付物

| 文件 | 类型 | 说明 |
|---|---|---|
| `ai-python/app/core/verify.py` | 新增 | 纯决策核心（自报成功≠完成；缺探针 unverified；探针异常保守） |
| `ai-python/app/core/product_eval.py` | 新增 | 指标/门禁纯核心；新增假完成口径不变式（fake 仅允许 completed=true） |
| `ai-python/app/core/verify_policies.py` | 新增 | 策略表：file_write + Kwey 三工具 + DayMind 五工具；`TOOL_MODES` 20 工具分类；未注册写/外部兜底 unverified；缺口自检 |
| `ai-python/app/core/verify_probes.py` | 新增（第二批） | 只读探针：file_write 回读；Kwey `kwey_read` 回读；DayMind GET `/api/tasks`、`/api/habits` 回查 |
| `ai-python/app/core/verify.py` | 修改（第二批） | `verify_side_effect_async`（2s 超时）；同步入口对 awaitable 探针保守 unverified |
| `ai-python/app/core/orchestrator.py` | 修改 | 工具结果校验（async）+ `verification_blockers` 内部状态键 + execute/persist/notify 收口守卫（未重构其他逻辑） |
| `ai-python/tests/test_verify.py` / `test_product_eval.py` / `test_verify_policies.py` / `test_verify_integration.py` | 新增 | 12 + 7 + 17 + 4 例（含 exec 默认 unverified、Kwey/DayMind fake 回读、异步超时） |
| `ai-python/tests/test_orchestrator.py` | 修改 | file_write 夹具改为真实临时文件 + `mode=w`（旧夹具的假路径/非法 overwrite 会被新探针拦截） |

## 2. 完成口径与失败文案

- 工具成功 + 探针 verified → 正常；任务可 done。
- 探针 failed / 缺探针 unverified / 探针异常 → step 降级失败；任务级 blockers 非空 → `persist` 报 `error`，`notify` 不报 task_done，PET `pet_state=fail`。
- 模型最终自述被替换为：`⚠️ 存在未闭环的写后校验：<tool:status>…\n补救建议：确认失败步骤后重试；或调整计划 / 新建任务。`
- 纯闲聊/无写工具：零校验、完成口径不变。

## 3. 门禁原始输出

```
# 第二批完成后（2026-11-22）
$ py -3.14 -m pytest tests/test_verify.py tests/test_verify_policies.py tests/test_verify_integration.py tests/test_product_eval.py -q
40 passed, 13 warnings in 0.56s
PYTEST_EXIT=0

$ py -3.14 -m pytest tests/test_orchestrator.py::test_execute_reports_output_after_file_write -q
1 passed

$ py -3.14 -m pytest tests -q
1149 passed, 34 skipped, 21 warnings in 36.84s
PY_EXIT=0
（本批全量一次通过；此前批次曾遇环境性 139，复跑全绿；未改测试、不修 flake。）
```

### 3.1 真后端正例（主控，2026-11-22）

```
提交：POST /api/v1/sessions/{uuid}/messages（agent=1, goal, workspace=C:/Users/Lenovo/Desktop/Verbot/demo-workspace）
任务：10714171280 → done；task_steps 1 条 file_write done（写入成功，16 字节）
文件：demo-workspace/output/verify-e2e2.md 存在，内容 hello-verify-e2e（取证后已清理）
阻塞：无「写后校验未通过」日志/step；任务 done ⇒ decide_completion 全绿（file_write 探针 verified）
```

说明（如实）：先前一次 10714171279 的 `workspace_path` 因提交 JSON 反斜杠被吞而变形，虽任务 done 且文件 16 字节，但落到了非预期目录（`ai-python/UsersLenovo…`），**不作为证据**，产物已清理；本次以正斜杠工作区路径重跑并留证。10714171278 的失败是既有相对路径 UX（相对路径按 CWD 解析），与本闸无关。

（本批全量一次通过；此前批次曾遇环境性 139，复跑全绿；未改测试、不修 flake。）

## 4. 未闭合 / 风险（如实）

- **真实后端「工具谎报成功」负例仍未跑**：生产工具里没有一个“返回成功但副作用未发生”的构造面；exec 在本机没有沙箱镜像且可能触发权限/高风险交互，会先自报失败或受限，不能当成“谎报成功”负例。该负例目前在集成测试用注入的 fake 工具结果覆盖（工具 ok=True + 探针失败/缺探针 → 任务 error、无 task_done）。
- **Kwey/DayMind 探针只在 fake 客户端单测中验证**：未调用真实 Kwey/DayMind 服务（不读 token、不起外部应用），真实回读结果未实测。
- **exec 默认阻断是安全口径，不是产品闭环**：需要 exec 的任务会一律 unverified 失败；若未来要放开，必须先给出“任务显式验证命令/可验证交付”的产品方案（卡 §6 选项①/②）。
- **评测集与 live 指标**：36 条种子用例（12 类 × 3）+ 加载/校验/门槛已交付；**首轮 live 基线 13/36 已跑**（报告 §11：完成率 84.6%、claim 级假完成 0、完成信号不一致 2）。门槛冻结、G3 运行器接入仍未做。P4「假完成=0」不宣称整体通过。
- **基线暴露的完成闸缺口（已修，AG-7）**：`shell_exec` 权限提示超时被判「用户拒绝」→ step `skipped` → 任务仍 `done`（task 10714171297）。该路径未经 `verify_tool_result_async`，`decide_completion` 无 blocker。**已按 AG-7 卡修复**：`verification_for_blocked_tool` + 4 条拒绝/跳过路径进入 `verifications`；定向 36+20 passed。**重启后真后端复验通过**：deny → error（task 10714171303）、allow_once → exec unverified → error（task 10714171305），两例均无 task_done 通知。
- 提交路径 UX（相对路径按 CWD 解析）为既有行为，本次 E2E 遇到一次；未在本卡修，建议单独立卡。

## 5. 白名单/纪律

- 未改 contracts/ADR/WS/DB/前端/PET/registry/config；未新增依赖/LLM；未读/回显密钥；未起服务/真壳。
- 未 commit（由主控统一提交）。