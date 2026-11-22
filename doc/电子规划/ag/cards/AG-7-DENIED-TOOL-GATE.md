# AG-7 · 被拒绝/跳过的工具调用纳入完成闸

- 来源：2026-11-22 live 首轮基线（`se/report/SE-VERIFY-EVAL-报告.md` §11.3 发现 1）
- 复现：task `10714171297`，`shell_exec` 触发权限提示；无 UI 回执 → 120s 超时按「用户拒绝」处理 → step `skipped` → 任务仍 `done`
- 用户裁决（2026-11-22）：**立卡+修缺口**

## 1. 问题

权限拒绝/策略拒绝/许可面板关闭导致的“工具未执行”路径只写 ToolMessage/trace/step（`status=skipped`），**没有进入 `verifications`**；`decide_completion` 看不到 blocker，任务照常 `done`，通知照发 `task_done`。模型文案可能如实（“命令被拒绝”），但任务状态是成功信号。

## 2. 目标 / 非目标

### 目标

- 写/外部工具被拒绝或跳过时，追加 `VerificationResult(tool, "failed", reason)` → 任务 `error`、work_report `partial`、不发 `task_done`（沿用既有收口）。
- 覆盖 4 条路径：策略 deny、策略 ask 但无任务上下文、策略 ask 但许可面板关闭、用户 deny（含 120s 超时拒绝）。
- 读类工具被拒绝时不阻断（无副作用可验证，且可由模型换路）。

### 非目标

- 不改 AG-3 权限策略语义、不改 `permission_policy.py`；
- 不改契约/WS/DB/状态枚举；不加新字段（复用 `verification_blockers`）；
- 不处理路径越界（`PathNotAllowedError`）——那里是“回灌纠正后重试”的既有语义，另案。

## 3. 可写白名单

- `ai-python/app/core/verify_policies.py`：新增 `verification_for_blocked_tool(tool, reason)`（写/外部→failed；读类→None）
- `ai-python/app/core/orchestrator.py`：4 处拒绝/跳过分支追加 blocker（insert-only）
- `ai-python/tests/test_verify_policies.py` / `test_verify_integration.py` / `test_orchestrator.py`：新增测试
- 本卡 + 报告/SE 文档同步

## 4. 禁止

- 禁止放宽权限策略、禁止把 deny 改成 allow；
- 禁止改 `verify.py` 的状态枚举或 `decide_completion` 规则；
- 禁止 stage 并行线未完成文件；P1 阶段的只读门禁不变。

## 5. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 用户 deny（write/外工具）→ `verification_blockers` 非空，任务 error、无 task_done | 集成测试 + 原始输出 |
| V-2 | 策略 deny / ask 无上下文 / 面板关闭 → 同样进入 blocker | 集成测试或节点测试 |
| V-3 | 读类工具被拒绝 → 不产生 blocker（不误伤） | 单元测试 |
| V-4 | 全量 pytest 绿（若并行线改共享文件导致失败，单独披露不甩锅） | 原始输出 |
| V-5 | live 复验：deny → 任务 error；allow → exec 未注册探针 → unverified | **通过（2026-11-22 重启后）**：task 10714171303/10714171305 |

## 6. 停手条件

- 与并行线未提交的 orchestrator 改动冲突 → 停手，报告冲突点；
- 需要改权限策略/契约/WS/DB → 停手；
- 需要重启 Python 做 live 复验 → 先与主线协调（会中断并行任务）。

## 7. 主控接管记录（2026-11-22）

- 用户选定「立卡+修缺口」；按本卡在白名单内实现并补测试。
- **实现**：`verification_for_blocked_tool`（写/外部→failed；读类→None）；orchestrator 4 条路径（策略 deny / ask 无上下文 / 面板关闭 / 用户 deny）追加 `verifications`；不新增状态/字段/事件。
- **测试**：`test_verify_policies.py` 1 例（写阻断/读不误伤）；`test_verify_integration.py` 2 例（用户 deny、面板关闭）；同步更新 `test_orchestrator.py` 策略 deny 断言（原断言“无 blocker”改为“有 blocker + 文案被替换”）。
- **原始输出**：
  ```
  $ py -3.14 -m pytest tests/test_verify.py tests/test_verify_policies.py tests/test_verify_integration.py -q
  36 passed
  $ py -3.14 -m pytest tests/test_orchestrator.py -q
  20 passed
  ```
- **全量**：1406 passed / 35 skipped，1 个已知 `test_wake` flake（单独复跑仍失败，非本卡改动面，按纪律不修），另一次环境性 139 复跑——如实披露。
- **live 复验（2026-11-22 20:17 重启 Python，PID 77952）**：
  - deny：WS 捕获 `tool_permission_request` → API 回执 deny → step `shell_exec` `skipped`（用户拒绝执行）→ 任务 **error**，摘要「⚠️ 存在未闭环的写后校验：shell_exec:failed」，`notifications` 无 task_done（task 10714171303）。
  - allow_once：回执 HTTP 200（request_id `87cb9803d85f`）→ `shell_exec` 真执行（沙箱退出码 125，镜像缺失）→ 校验 `unverified` → 任务 **error**，摘要「shell_exec:unverified」，无 task_done（task 10714171305）。
  - 结论：拒绝/未验证的写/外部工具均不再落 done；exec 默认阻断口径真后端确认。沙箱镜像缺失导致 allow 路径无法得到成功执行结果，但完成闸按预期阻断。