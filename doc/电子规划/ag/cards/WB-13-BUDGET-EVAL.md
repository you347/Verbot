# WB-13 · 子 run 预算/配额与评测回归

- 类型：Python/Java additive + 测试；不新增 DB/WS。
- 依赖：WB-8 delegate、WB-10 权限、WB-11 worktree。
- 目标：子 run 预算 ≤ 父剩余；预算耗尽/超时/取消/假完成有可复现用例；不新建表。

## 1. 目标

1. delegate 子预算：
   - 请求 `budget`/父剩余预算校验；子 task `token_budget` 设置；Python 子 worker state 使用该预算；
   - 预算耗尽走现有 error 收口，不伪造 done；未使用预算回收策略明确（首版不回收，文档注明）。
2. 配额：
   - 4 children/父、4 并发、单 agent≤1、depth≤2、600s/子、父总 1800s；拒绝 reason_code；
   - 复用现有 SchedulerLimits/TaskDispatchLimiter，不新造并发器。
3. 评测/回归用例：
   - 子预算超父剩余拒绝；子预算耗尽 error；
   - delegate 超时/取消级联；子失败父 partial；
   - fake completion 不得成功；旧 supervisor 回归。
4. 不新增 DB/WS/事件类型/前端；不新增依赖；flag 默认 false。

## 2. 可写白名单

- `ai-python/app/tools/delegate_tool.py`、`app/core/orchestrator.py`（预算/收口）、`app/core/state.py`、tests/**
- `backend-java/**/task/**`（delegate budget/limits additive）、对应测试
- `doc/电子规划/ag/report/WB-13-报告.md`
- 不改 database/contracts/ws/events/frontend；不新增依赖。

## 3. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 子 budget ≤ 父剩余；超限拒绝 | 单测/真库 |
| V-2 | 子预算耗尽 error、无 task_done；usage 可核对 | 测试 |
| V-3 | 4/4/1/2/600/1800 拒绝矩阵 | 单测 |
| V-4 | 超时/取消级联；子失败父 partial | 测试 |
| V-5 | 假完成=0；旧 supervisor 回归 | 测试 |
| V-6 | 无 DB/WS/事件/前端 diff | git diff |

## 4. 停手

需要新表/列/WS/事件/前端/新并发器/新依赖 → 停。

## 5. 交付

代码+测试+报告；**不 commit；Stage B 全部完成统一提交。**