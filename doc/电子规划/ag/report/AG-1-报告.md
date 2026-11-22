# AG-1 执行报告 · 写后校验接线与完成门禁（第一批：file_write + 任务级完成闸）

- 卡：`doc/电子规划/ag/cards/AG-1-VERIFY.md`
- 裁决：用户 2026-11-22「接管并补完」——**在本工作区直接接管**（未采用 AG-0 的 worktree 路径）；AG 规划文档一并接管。
- 状态：**第一批已交付**；本卡其余范围（Kwey/DayMind/exec 策略与探针、未注册写工具全局兜底、真实后端负例）**未交付**，`exec` 完成口径（卡 §6）仍待主控/产品裁决。

## 0. 结论速览

| 判据 | 结果 |
|---|---|
| file_write 写后回读 | **通过（真临时文件单测）**：存在/大小/mode=w 内容一致 → verified；缺失/大小不符/内容不符 → failed；append 仅大小 |
| 工具结果接线 | **通过**：`_call_llm_for_reply` 工具返回后校验；blocked 时 `ToolResult` 降级 ok=False（trace/step/ledger/模型消息走失败路径） |
| 任务级完成闸 | **通过（节点级集成测试）**：execute 汇总 blockers → persist `error` + work_report `partial`；notify 不发 task_done、TTS error、PET fail；模型自述被阻断摘要替换 |
| 无误伤 | 无写工具/闲聊：`verification_blockers=[]`，回复原样 |
| 契约/状态/WS/DB | **零改动** |
| 门禁 | 定向 31 passed；全量 **1098 passed / 33 skipped**（一次环境性 139 崩溃，复跑全绿） |

## 1. 交付物

| 文件 | 类型 | 说明 |
|---|---|---|
| `ai-python/app/core/verify.py` | 新增 | 纯决策核心（自报成功≠完成；缺探针 unverified；探针异常保守） |
| `ai-python/app/core/product_eval.py` | 新增 | 指标/门禁纯核心；新增假完成口径不变式（fake 仅允许 completed=true） |
| `ai-python/app/core/verify_policies.py` | 新增 | 第一批策略：file_write 只读回读；未注册工具返回 None |
| `ai-python/app/core/orchestrator.py` | 修改 | 工具结果校验 + `verification_blockers` 内部状态键 + execute/persist/notify 收口守卫（未重构其他逻辑） |
| `ai-python/tests/test_verify.py` / `test_product_eval.py` / `test_verify_policies.py` / `test_verify_integration.py` | 新增 | 10 + 7 + 10 + 4 例 |
| `ai-python/tests/test_orchestrator.py` | 修改 | file_write 夹具改为真实临时文件 + `mode=w`（旧夹具的假路径/非法 overwrite 会被新探针拦截） |

## 2. 完成口径与失败文案

- 工具成功 + 探针 verified → 正常；任务可 done。
- 探针 failed / 缺探针 unverified / 探针异常 → step 降级失败；任务级 blockers 非空 → `persist` 报 `error`，`notify` 不报 task_done，PET `pet_state=fail`。
- 模型最终自述被替换为：`⚠️ 存在未闭环的写后校验：<tool:status>…\n补救建议：确认失败步骤后重试；或调整计划 / 新建任务。`
- 纯闲聊/无写工具：零校验、完成口径不变。

## 3. 门禁原始输出

```
$ py -3.14 -m pytest tests/test_verify.py tests/test_product_eval.py tests/test_verify_policies.py tests/test_verify_integration.py -q
31 passed, 13 warnings in 0.78s
PYTEST_EXIT=0

$ py -3.14 -m pytest tests/test_orchestrator.py::test_execute_reports_output_after_file_write -q
1 passed

$ py -3.14 -m pytest -q
1098 passed, 33 skipped, 21 warnings in 37.91s
PY_EXIT=0
（首次全量在 test_ws_auth 段 effects.py close 处环境性 139 崩溃，复跑全绿；未改测试、未修 flake。）
```

## 4. 未闭合 / 风险（如实）

- **exec 口径未裁决**（卡 §6）：`code_exec`/`shell_exec` 无通用只读探针，当前**未注册**（行为不变，不额外阻断）；不做“默认放行”的宣称。
- Kwey/DayMind 写工具未注册策略/探针；未注册写工具的“默认 unverified”全局兜底未实现（需工具分类）。
- 真实后端「工具谎报成功」负例、真实写操作回读未跑（需 G3 主控/真后端，按纪律不冒充）。
- 本批仍可能被后续计划调整影响：任务级闸只覆盖已注册工具（file_write）；其他写工具的成功仍按原行为收口。
- P4「假完成=0」不宣称整体通过，仅 file_write 批次在节点级闭环。

## 5. 白名单/纪律

- 未改 contracts/ADR/WS/DB/前端/PET/registry/config；未新增依赖/LLM；未读/回显密钥；未起服务/真壳。
- 未 commit（由主控统一提交）。