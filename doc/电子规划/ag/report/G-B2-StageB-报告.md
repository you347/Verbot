# G-B2 · Stage B 收口报告（AgentRun/delegate/权限/worktree/控制面/UI/预算）

- 日期：2026-11-23
- 工作区：`Verbot-worktrees/wb7`（`feat/wb7-agentrun-readmodel`，基线 `823573d`）
- 状态：WB-7/8/9/10/11/12/13 全部完成；按用户要求**统一提交**（主检出补卡 + wb7 代码/报告，合并 master，不 push）。
- 范围：Stage B D1-D10 已签口径；未做 handoff、异步后台控制面、自动 merge/远程 worktree、Teams。

## 0. 卡片状态

| 卡 | 交付 | 验证 |
|---|---|---|
| WB-7 | AgentRun 读模型 + 事件读侧归属 | Maven 全量 532/0/1；真库 task 10714171343 对账 |
| WB-8 | L1-C3 delegate + manager-as-tools + D3/D4 | 定向 Java/Python；真 delegate E2E task 10714171624 |
| WB-9 | run detail + stop（复用现有 stop） | 定向 103/0/1；真库 run detail；既有 stop 71 例 |
| WB-10 | 工具交集/模式 min/审批/审计 | Python 194；Java 任务域含真库 |
| WB-11 | WorktreeManager + UniqueWriter + delegate 接线 | Python 76 定向；Java 12；真临时 git repo |
| WB-12 | AgentRun UI（MultiAgentPanel） | type-check；全量 vitest 494/1（既有 CRLF）；真 DOM 显示 run 短码 |
| WB-13 | 子预算/配额/评测 | Python 全量 1609/14；Java 任务域 103 |

## 1. 全量门禁（Stage B）

```text
Python: 1609 passed, 14 skipped
Java:   572 run, 0 fail, 0 error, 1 skip, BUILD SUCCESS
前端:   type-check / type-check:tests 通过；494 passed / 1 failed
        （唯一失败为既有 pet-idle-emit CRLF 环境问题，PetWindow 未改）
```

## 2. 真后端 E2E

- 服务：Java/Python 从 `wb7` 重启；Python `AG_SUBAGENT_DELEGATE_ENABLED=true`；干净 `NO_PROXY`。
- delegate：parent `10714171624` → child `10714171625`，parent `done`，2 agent runs（父 `4eeec01b…`、子 `806182fb…`），`delegate` 工具真实调用，27 事件，child summary 157 字。
- 控制面：`GET /agent-runs/{run_id}` 200 返回 task/run；随机 UUID 404/40401；非法 id 400/40001。
- UI：wb7 Vite + 真实会话 `85585e5d…`，MultiAgentPanel 显示父 `4eeec01b`、子 `806182fb#1`、run_state/attempt、summary；DOM 实测。
- 证据（主检出 `.run/g-b2/`，未入库）：`delegate-evidence.json`、`wb9-check.py`；UI 截图因 in-app browser hidden 未产出，DOM 实测已核。

## 3. 未实测 / 已知限制

- worktree 真 LLM E2E 已跑通（task `10714171750` → 子 `10714171751`，分支 `agent/10714171750-10714171751-b4076da7`；子 run 仅在 worktree 写 `notes/wb11.txt`，主区干净、未自动合并）；delegate 默认 shared。权限开启时 `delegate` 被按未知工具拒绝的缺口已修（EXTERNAL，`cad942a`/`7126739`）。
- 异步 send/wait 未实现；send 复用现有 input/steer，wait 客户端轮询。
- 父预算不回收；父 1800s 仅准入；`task_step_*` run_id 已回填（29796de）：真回放 task `10714171748` 的 `task_step_finished.run_id=45aff43f…`，与 `task_runs` 一致。
- fail-closed 未切换（W-D7 产品裁决）。
- 已提交并合并 master（Stage B `e31c2d0`；后续 `ebbffe7`/`29796de`）；**未 push**；无密钥/Token 输出。

## 4. 最终提交

- 主检出：Stage B 剩余卡（WB-9/10/11/12/13）；
- wb7：WB-7..13 代码 + 测试 + 报告统一提交；
- 合并到本地 master；不 push。