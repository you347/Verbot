# WB-11 · worktree 隔离 + unique-writer（Stage B）

- 类型：Python 核心 + delegate 接线；additive，flag 默认 false。
- 依赖：WB-8 delegate、WB-10 权限；WB-6 D6 已签。
- 目标：写类子 run 在独立 Git worktree/branch 中执行，只读子 run 共享工作区；unique-writer 作用域冲突默认拒绝；不自动合并；清理/审计显式。

## 1. 目标 / 非目标

### 目标

1. 新增工作区模块（建议 `app/workspace/worktrees.py` / `write_scope.py`）：
   - `WorktreeManager`：基于 `git worktree add -b <branch> <path> <base>` 创建/列出/清理；worktree 根由调用方注入（默认不得在工作区内；建议 `%LOCALAPPDATA%/Verbot/worktrees` 或 settings additive）；
   - 分支命名稳定：`agent/<parent_task>-<child_task>-<run8>`；不自动 merge、不删除用户分支；
   - 失败/部分创建回滚；不跟随 symlink/越界；不新增依赖（subprocess git）。
2. `UniqueWriter` 作用域：
   - 每个子 run 声明 `write_scope`（目录/文件/glob 列表）；重叠且都在运行 → 默认拒绝（`workspace_conflict`），不自动排队/合并；
   - 只读子 run 不占写 scope；release 幂等；进程内 registry + 显式清理。
3. delegate 接线：
   - delegate 参数 additive：`isolation: shared|worktree`（默认 shared）、`write_scope`、`base_ref`；写类 worktree 子 run 使用独立 workspace_path；
   - 只读子任务可共享；worktree 失败时 delegate 拒绝或按 flag 降级（默认拒绝，不静默共享）；
   - 子 run 结果引用 worktree/branch/diff，不自动合并。
4. flag `ag_subagent_worktree_enabled` 默认 false；关闭时行为与 WB-8 完全一致。
5. 审计：记录 worktree 创建/清理、scope 冲突（日志/现有事件引用；不新增事件类型）。

### 非目标

- 不做自动 merge/PR/评审 UI；不做远程/云 worktree；不做控制面/UI；不改 DB/WS/事件类型。

## 2. 可写白名单

- `ai-python/app/workspace/worktrees.py`（新）、`ai-python/app/workspace/write_scope.py`（新）
- `ai-python/app/tools/delegate_tool.py`、`ai-python/app/core/orchestrator.py`（delegate 接线）、`app/core/config.py`（additive flags/root）
- `backend-java/**/task/**`（delegate 请求 additive isolation/write_scope；不执行 git）
- `contracts/openapi/java-api.yaml`（internal delegate additive 字段）
- `tests/**`（Python/Java 定向）、`doc/电子规划/ag/report/WB-11-报告.md`
- **不改** database/WS/events/frontend/现有 supervisor 语义；不新增依赖。

## 3. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 临时 git repo 创建 worktree/branch，子 run 写入隔离，主工作区不变 | 单测 |
| V-2 | 清理/失败回滚；symlink/越界/非 git 仓库拒绝 | 单测 |
| V-3 | 写 scope 重叠拒绝（workspace_conflict）；只读共享；release 幂等 | 单测 |
| V-4 | delegate 默认 shared 零差异；worktree flag 开启后子 run 使用独立路径 | 单测/真实临时任务 |
| V-5 | 不自动 merge/branch 删除；结果含 worktree/branch/diff 引用 | 测试/报告 |
| V-6 | 无 DB/WS/事件/前端 diff；无新依赖 | git diff |

## 4. 停手

- 需要自动 merge、远程/云 worktree、DB/WS/事件/前端、新依赖 → 停。
- 工作区不是 git 仓库 / worktree 根在工作区内无法安全隔离 → 停并报告（flag 默认关）。
- 与 WB-8/10 的 delegate/orchestrator 文件冲突 → 停。

## 5. 交付

- 代码+测试+`doc/电子规划/ag/report/WB-11-报告.md`：worktree 生命周期、冲突矩阵、原始测试、git status/白名单 diff、未实测项。**不 commit；Stage B 全部完成统一提交。**