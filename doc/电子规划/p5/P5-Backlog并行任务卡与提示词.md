# P5 Backlog 并行任务卡与提示词（2026-11-15）

## 0. 现状

- R1–R9 九张卡已全部合并到 master（`74ae27f`）并 push，无遗留卡。
- 本文件把 Backlog 里的残余风险开成新卡，供多个执行智能体并行推进。
- B5「扫描缺 LIMIT、整轮单事务、release 与 DB 不一致」已由 R4 覆盖（`LIMIT 200`、逐条 try/catch、UPDATE 时间守卫、先 release 后写事件），**不再开卡**。
- D4-x「排队子任务豁免无时长上限」需产品先裁决语义，**暂不开卡**。

## 1. 并行编排

同一工作树不能并行改代码，已按卡建好三个隔离工作树（均以 master `74ae27f` 为基线）：

| 泳道 | 工作树 | 分支 | 第一波卡 | 第二波卡（第一波合并后再派） |
|---|---|---|---|---|
| A（Java·任务核心） | `C:\Users\Lenovo\Desktop\Verbot-worktrees\b1` | `fix/p5b1-supervise-slot` | B1 | B8 |
| B（Java·回调/运维） | `C:\Users\Lenovo\Desktop\Verbot-worktrees\b3` | `fix/p5b3-callback-order` | B3 | B6 |
| C（Python·副作用队列） | `C:\Users\Lenovo\Desktop\Verbot-worktrees\b4` | `fix/p5b4-effect-lease` | B4 | B9 |

规则：

1. 启动新智能体时，**工作目录指向对应工作树**（不是 `Verbot` 主目录）。
2. 三条泳道互斥文件：A 只动 `task/service/TaskWriteTxService.java`、`TaskServiceImpl.java`；B 只动 `callback/**`、`TaskMandateBackfillRunner.java`；C 只动 `ai-python/app/core/effects.py`、`app/main.py`。
3. 合并由主控（我）串行执行 `--no-ff`，**执行智能体不得合并、不得 push、不得切换/提交 master**。
4. 每卡一个分支；第二波分支在第一波合并后从新 master 拉出，工作树复用。
5. 执行智能体**不要修改** `P5-风险修复任务卡.md` 与 `P5-欠账攻坚-验收记录.md`（避免多分支冲突）；验收写到 `doc/电子规划/p5/验收/<卡号>.md`，合并后由主控并档。

## 2. 所有执行智能体共用的事实

- 仓库：Verbot；分支基线 master `74ae27f`。
- Java 测试：`D:\apache-maven-3.9.16\bin\mvn.cmd -o test`；定向 `-Dtest="A,B"`（引号必填）。
- 环境：PowerShell 5.1，命令分隔用 `;`（不支持 `&&`）。
- realDb：本地 MySQL `localhost:3307`（root/verbot123，容器 `verbot-mysql`）；容器未起时测试会被 Assumption 跳过，跳过不算通过，须启动后重跑并贴 Skipped=0 的输出。
- Python 测试：`C:\Users\Lenovo\Desktop\Verbot\.venv\Scripts\python.exe -m pytest -q`，工作目录为工作树内 `ai-python`。
- 禁止 mock DB 层；只允许 Mockito 打外部客户端/HTTP。
- 未实测项必须如实写进验收；不得用「应该」「理论」代替原始输出。

## 3. 第一波

### B1 supervisor 建 run 未占并发槽（Java）

- 问题：`prepareSupervise` 直接为父/子 run 调 `startRun`，未走 `TaskDispatchLimiter.tryAcquire`；这些 run 结束走 `markEnded → release`，会凭空扣减不属于自己的许可，使其他任务的并发上限被放大。
- 证据：`TaskWriteTxService.java#L159`、`#L166`（父/子 `startRun`）；对照单 Agent 路径 `TaskServiceImpl.java#L992`、`#L1097` 有 `tryAcquire`。
- 方案：先定槽位语义（建议父任务占 1 槽、子任务不单独占槽，按 Agent 配额口径与 `prepareSupervise` 里 `parent_task_id IS NULL` 的统计保持一致），在 `prepareSupervise` 事务内 acquire，失败即整单回滚；让 release 与 acquire 一一对应（幂等，重复 release 不扣减）；`failSupervise` 补偿路径同样归还原占槽。
- 验收：realDb 断言 supervise 前后槽位计数守恒；父+子 run 全部 ends 后无泄漏、无负数；supervise 回滚后无残留许可；既有 326 用例全绿。
- 不做：不改 supervisor 并发上限配置项，不引入分布式锁。

**提示词（复制给执行智能体）**

```text
你是 Verbot 项目的执行智能体。工作目录：C:\Users\Lenovo\Desktop\Verbot-worktrees\b1（git worktree，分支 fix/p5b1-supervise-slot，基线 master 74ae27f）。仓库主目录 c:\Users\Lenovo\Desktop\Verbot 只读参考，不要在那边改文件。

任务：修复 P5 Backlog B1 —— supervisor 建 run 未占并发槽。
现象：TaskWriteTxService.prepareSupervise 为父/子 run 直接调 taskRunService.startRun（约 L159、L166），没有走 TaskDispatchLimiter.tryAcquire；而 run 结束时 markEnded 会 release，等于凭空扣减别人的许可，其他任务的并发上限被放大。
对照单 Agent 派发路径：TaskServiceImpl 约 L992、L1097 有 tryAcquire。

要求：
1. 先读代码确认语义：TaskDispatchLimiter 的 acquire/release 是否按 taskId 幂等、supervise 父/子 run 各自的生命周期、配额统计口径（TaskWriteTxService 约 L278 注释说明只统计 parent_task_id IS NULL 的顶层任务）。
2. 给出并落实槽位方案：建议父任务占 1 槽、子任务不单独占槽（与配额口径一致）。acquire 必须在 prepareSupervise 事务内完成，失败整单回滚（不留下已插入的子任务行与 run）；release 与 acquire 一一对应，重复 release 不得扣减；failSupervise 补偿时归还已占槽。
3. 补测试：realDb 断言 supervise 前后槽位守恒、父+子 run 结束后无泄漏无负数、失败回滚无残留；另外补 1 个 Mockito 用例覆盖 acquire 失败即回滚。
4. 验收文档写到 doc/电子规划/p5/验收/B1.md，含改动文件、原始测试输出、未实测项。不要修改 P5-风险修复任务卡.md 和 P5-欠账攻坚-验收记录.md。
5. 测试命令：D:\apache-maven-3.9.16\bin\mvn.cmd -o test（定向用 -Dtest="..." 带引号）。realDb 需要本地 MySQL localhost:3307（root/verbot123）；若被跳过必须启动容器重跑并贴 Skipped=0。PowerShell 5.1 用 ; 分隔命令。
6. 禁止 mock 数据库层；未实测的必须写明。
7. 完成后只在本分支 commit（消息格式 fix(p5b1): ...）。严禁合并、push、切换 master。
8. 汇报格式：分支名、commit hash、改动文件清单、测试原始输出（定向 + Java 全量）、未实测项与风险。
```

### B3 回调乱序与 run 缺失仍改 tasks.status（Java）

- 问题：`callbackTaskStatus` 无条件 `set(Task::getStatus, status)`（`CallbackServiceImpl.java#L257-L285`）；`applyRunStatus` 在 run_id 不匹配时只 WARN（`#L254`）不阻断。迟到/乱序回调可把 `done`/`cancelled` 改回 `executing`；R9 软删除的任务也会被回调改写状态。
- 方案：终态不可逆（done/cancelled/error 不被非终态请求覆盖）；带 `run_id` 时须命中 active run 才允许推进，否则忽略并记 WARN + `task_events`；无 `run_id` 的旧协议按「非终态 → 合法后继」白名单迁移；更新语句追加 `is_deleted = 0`；复用 `50001`/现有错误码，不新增。
- 验收：单测覆盖 done 后 executing 被拒、cancelled 后 done 被拒、软删除任务回调不复发、合法推进仍生效、幂等键不被无效请求消耗；Java 全量绿。
- 不做：不改 Python 回调协议字段，不改 HTTP 状态码语义。

**提示词（复制给执行智能体）**

```text
你是 Verbot 项目的执行智能体。工作目录：C:\Users\Lenovo\Desktop\Verbot-worktrees\b3（git worktree，分支 fix/p5b3-callback-order，基线 master 74ae27f）。仓库主目录 c:\Users\Lenovo\Desktop\Verbot 只读参考。

任务：修复 P5 Backlog B3 —— 回调乱序与 run 缺失仍改 tasks.status。
证据：CallbackServiceImpl.callbackTaskStatus（约 L242-L290）无条件 set(Task::getStatus, status)；applyRunStatus（约 L254）在 run_id 对不上时只 WARN 不阻断；没有任何「终态不可逆」判断；R9 之后 tasks 可能已 is_deleted=1，回调仍会改状态。

要求：
1. 读 CallbackServiceImpl、TaskRunService（markEnded/findActiveRun）、Task 实体与状态枚举，确认现有状态集合与迁移语义。
2. 落实规则：终态（done/cancelled/error）不被非终态回调覆盖；带 run_id 时必须命中该任务 active run，否则拒绝推进（WARN + task_events 记录）；无 run_id 的旧协议只允许「非终态 → 合法后继」白名单；更新条件追加 is_deleted = 0。身份校验仍沿用 R8 的 resolveOwner，不要改动它。
3. 注意幂等顺序：被拒绝的回调不应消耗 request_id（参考 R8 的做法，claim 放在校验之后或按现有顺序论证安全性）。
4. 补测试：done 后收到 executing 不改库；cancelled 后收到 done 不改库；已软删除任务回调不复活；合法 executing→done 仍生效；被拒时不写事件以外的数据。沿用真实库测试（realDb）。
5. 验收文档写到 doc/电子规划/p5/验收/B3.md。不要修改 P5-风险修复任务卡.md 和 P5-欠账攻坚-验收记录.md。
6. 测试命令：D:\apache-maven-3.9.16\bin\mvn.cmd -o test；定向 -Dtest="CallbackServiceImplTest,CallbackIdempotencyTest" 带引号。realDb 需要 localhost:3307（root/verbot123）。PowerShell 5.1 用 ; 分隔。
7. 禁止 mock DB；未实测必须标注。
8. 只在本分支 commit（fix(p5b3): ...）。严禁合并、push、切换 master。
9. 汇报格式：分支、commit、改动文件、定向与全量测试原始输出、未实测项与风险。
```

### B4 effects 单进程假设（Python）

- 问题：`_recover_running_sync`（`effects.py#L610`）启动时把**所有** `running` 行回退为 `pending`，前提是「单进程模型，无其他消费者」；多 worker 部署时会把别的进程正在执行的 effect 重新入队，造成重复副作用。`_drain_lock` 只是进程内锁（`#L205-L207`）。
- 方案：给 effect 行加租约（owner + `lease_expires_at` 或 claim_token 列，幂等 ALTER 迁移）；claim 时写 owner/租约；启动回退只处理租约过期行；`(kind,key,generation,state)` claim 条件追加租约校验；不引入 Redis 等新依赖。
- 验收：单测覆盖「未过期租约不被回退」「过期租约被回退」「两个 store 实例不重复 claim 同一行」；Python 全量（当前 894 passed / 27 skipped 基线）全绿。
- 不做：不改 effect 表既有状态枚举，不引入外部锁服务。

**提示词（复制给执行智能体）**

```text
你是 Verbot 项目的执行智能体。工作目录：C:\Users\Lenovo\Desktop\Verbot-worktrees\b4（git worktree，分支 fix/p5b4-effect-lease，基线 master 74ae27f）。仓库主目录 c:\Users\Lenovo\Desktop\Verbot 只读参考。

任务：修复 P5 Backlog B4 —— effect 队列的单进程假设。
证据：ai-python/app/core/effects.py 的 _recover_running_sync（约 L610）启动时把所有 state='running' 回退为 pending，注释写明「单进程模型」；claim 的 UPDATE（约 L344）没有租约；_drain_lock（约 L205）只在进程内互斥。多 worker 部署下会把别的进程正在执行的 effect 重新入队，产生重复副作用。

要求：
1. 先读 effects.py 全貌（schema/migration、claim_due、drain、_recover_running_sync、dead/retry 逻辑）与 tests/test_effect_queue.py，确认现有迁移风格（项目用幂等 ALTER 兼容旧库）。
2. 加租约：effect 表补 owner + lease_expires_at（或等价 claim_token + 过期时间），claim 时写入，回退只处理租约已过期（或租约为空）的 running 行；关键 UPDATE 的 WHERE 追加租约条件，避免两个进程重复 claim 同一行。保持 dead/replay 与 R6 的 _drain_lock 语义不被破坏。
3. 补测试（真实 SQLite，不 mock）：未过期租约的 running 不被回退；过期租约被回退；两个 store 实例并发 claim 同一批行不重复；旧库幂等迁移可重复执行。
4. 验收文档写到 doc/电子规划/p5/验收/B4.md。不要修改 P5-风险修复任务卡.md 和 P5-欠账攻坚-验收记录.md。
5. 测试命令：在 ai-python 目录下用 C:\Users\Lenovo\Desktop\Verbot\.venv\Scripts\python.exe -m pytest -q；定向先跑 tests/test_effect_queue.py、tests/test_notify_convergence.py，最后跑全量。PowerShell 5.1 用 ; 分隔。
6. 只在本分支 commit（fix(p5b4): ...）。严禁合并、push、切换 master。
7. 汇报格式：分支、commit、改动文件、定向与全量 pytest 原始输出（passed/skipped 数）、未实测项与风险。
```

## 4. 第二波（第一波合并后再派）

### B8 重复 supervise 累积旧子任务与 run（Java，泳道 A）

- 问题：同一父任务再次 supervise 时新建一批子任务行与新 run，旧子任务/旧 run 既未收口也未标记，父任务结果汇总、配额统计、看门狗扫描都会被放大。
- 方案：`prepareSupervise` 同一事务内先把该父任务下旧子任务的 active run `markEnded("superseded")` 并收敛旧子任务状态（保留行，不物理删除），再插新一批；子任务表若有 `superseded` 语义缺口用现有状态值 + `ended_reason` 表达，不新增枚举。
- 验收：realDb 连续两次 supervise 后仅新一批子任务有 active run；旧 run `ended_reason='superseded'`；父任务子任务列表不出现重复活跃项；全量绿。

### B6 Mandate 补发扫描无状态过滤（Java，泳道 B）

- 问题：`TaskMandateBackfillRunner.java#L46` 的扫描条件只有 `mandate_id IS NULL AND is_deleted = 0`，终态任务也会被补发 Mandate，产生无意义事件与历史噪音。
- 方案：扫描限定非终态（created/planning/executing/waiting_input/retrying）；补发仍幂等；同步修改 `TaskMandateBackfillRunnerTest`（D2 里明确断言过「无状态过滤」，需随行为更新）；不改历史数据。
- 验收：realDb 断言终态任务不被补发、非终态仍补发、重复执行不重复签发。

### B9 启动期串行 drain 阻塞与首轮异常跳过 dead 补偿（Python，泳道 C）

- 问题：`main.py` 启动期串行执行 drain，首轮若抛错则 R6 的 dead 补偿被跳过；长队列会拖慢启动就绪。
- 方案：dead 补偿与 drain 解耦并各自兜底（异常只 warning）；启动 drain 改为后台任务或加超时，明确 `/health` 暴露字段语义（已补 `effects_dead`）；保持「每进程只补一次」。
- 验收：单测覆盖首轮 drain 抛错仍执行 dead 补偿、启动不被阻塞、health 字段正确；Python 全量绿。

## 5. 合并流程（主控执行）

1. 执行智能体汇报后，人工批准。
2. 主控串行合并：`git checkout master` → `git merge --no-ff <分支>` → 把 `验收/<卡号>.md` 并入 `P5-欠账攻坚-验收记录.md` → `git push origin master`。
3. 第一波三张卡合并完成后，再按 A→B→C 顺序派第二波；第二波分支从新 master 拉出。