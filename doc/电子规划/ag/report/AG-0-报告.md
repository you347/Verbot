# AG-0 执行报告 · Wave A 基线冻结

- 日期：2026-11-22
- 执行：主控（G-A2 前置）
- 授权：用户 2026-11-22「授权 AG-0 commit/tag」
- 结论：基线冻结完成；tag `ag-baseline-2026-11-22` 指向本次 AG 同步提交（父提交 `f3dfe17`，含 AG-1 两批）。AG-4/G-A2 未跟踪报告**未纳入**；AG-3/5/6 保留各自 worktree 作为待集成输入；AG-2 已补派。

---

## 0. 基线信息

| 项 | 值 |
|---|---|
| 基线 commit | 本次 `chore(ag): freeze Wave A baseline`（父 `f3dfe17`） |
| 父提交 | `f3dfe17 feat(ag): AG-1 第二批 — Kwey/DayMind 异步探针 + exec 默认阻断 + 真后端正例` |
| tag | `ag-baseline-2026-11-22` |
| 纳入 | AG-1 两批（verify/eval/policies/probes/orchestrator 收口）、AG 规划文档、G3/写后校验文档、本报告与 AG 派发说明同步段 |
| 未纳入 | AG-4 模块/报告（主工作树未跟踪，待 G-A2）、G-A2 阻塞报告（历史）、AG-3/5/6 worktree 产物（待集成） |

## 1. 当前输入状态

| Lane | 状态 | 位置 |
|---|---|---|
| AG-1 | ✅ 已提交两批（f3dfe17） | master |
| AG-2 | 本次补派（`feat/ag2-context` worktree） | 待交付 |
| AG-3 | ✅ 模块/测试/报告（未提交） | `Verbot-worktrees/a3` @ `4879f5a` |
| AG-4 | ✅ 模块/测试/报告（未跟踪） | 主工作树 |
| AG-5 | ✅ 模块/测试/报告（未提交） | `Verbot-worktrees/ag5` @ `4879f5a` |
| AG-6 | ✅ 设计/报告（未提交） | `Verbot-worktrees/ag6` @ `4879f5a` |

## 2. 基线测试（原始输出）

AG-1 定向：

```text
$ py -3.14 -m pytest tests/test_verify.py tests/test_verify_policies.py tests/test_verify_integration.py tests/test_product_eval.py tests/test_orchestrator.py -q
56 passed, 14 warnings in 3.75s
```

全量（去重已知环境 139 用例）：

```text
$ py -3.14 -m pytest -q --deselect tests/test_ws_auth.py::test_endpoint_rejects_when_jwt_secret_missing
1148 passed, 34 skipped, 1 deselected, 21 warnings in 38.70s
```

被 deselect 的用例单独跑：

```text
$ py -3.14 -m pytest tests/test_ws_auth.py::test_endpoint_rejects_when_jwt_secret_missing -q
1 passed, 13 warnings in 0.66s
```

**已知环境问题（不修）**：全量不加 deselect 时在 `test_ws_auth` 最后一条结束后、`effects.py` 的 claim 线程收尾处触发 Windows access violation（139）；AG-1 报告已记录同款。本报告不把它归因于 AG 代码；基线数字采用「全量去掉该条 + 单跑该条」的双证据。

## 3. worktree 清单（现采）

```
C:/Users/Lenovo/Desktop/Verbot                <baseline> [master]
C:/Users/Lenovo/Desktop/Verbot-worktrees/a1   63ba023 [fix/p6a1-tool-result-ledger]
C:/Users/Lenovo/Desktop/Verbot-worktrees/a3   4879f5a [fix/ag3-permission-policy]
C:/Users/Lenovo/Desktop/Verbot-worktrees/ag5  4879f5a [feat/ag5-mcp]
C:/Users/Lenovo/Desktop/Verbot-worktrees/ag6  4879f5a [feat/ag6-eventlog]
```

AG-3/5/6 未提交产物保留在各自 worktree；G-A2 集成时按报告复制/复核，不直接合并旧基分支。

## 4. 主控同步的决策

- exec：无通用只读探针 → 默认 `unverified`、不自动完成（已批准）。
- AG-3/4/5：feature flag 默认 false，G-A3 验证后再开（已同意）。
- AG-6：Java MySQL `task_events` canonical + Python 只读投影（已批准，需 SE-0/AG-ARCH L1 流程）。
- AG-2：补派 `feat/ag2-context`，等交付后进 G-A2。

## 5. 未纳入/后续

- AG-4 未跟踪产物：保留，G-A2 集成时处理；本基线不动。
- G-A2 集成阻塞报告：保留为历史；不纳入基线。
- 真后端/真壳 E2E 仍待 G-A3；本基线只有 pytest 证据。
- 未 push；tag 本地。

## 6. 交付

- 本报告 + `AG-派发说明.md` 的 2026-11-22 同步段。
- commit + tag `ag-baseline-2026-11-22`。
- 未改 contracts/DB/前端/PET/SE；未重启服务；未读/回显密钥。