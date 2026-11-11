# runtime baseline（V0 只读勘察报告）

> 日期：2026-11-11 · 执行范围：**仅 V0（只读勘察）**，未改任何 `.java` / `.py` / `.sql` / `.yaml` / `.vue` / `.ts`
> 基线：`master` @ `dde5507`，`git status --short` **108 行**未提交（`git -C . rev-parse --short HEAD`、`git -C . status --short`）
> 被校准文件：`ds-superAgent/AGENT-EXECUTION-SPEC.md`（40615 B，2026-11-11 22:39:52）
> 权威顺序：`doc/架构决策记录.md`(ADR) > `contracts/` > `database/` > 现有已做实代码 > 本规格 > L3（`AGENT-EXECUTION-SPEC.md:32`）
> 方法：三路只读核查（Java/DB、Python 执行链、L1 契约）+ 主控抽查（`doc/架构决策记录.md:19/249/264-275/482/515/577-587`、`doc/安全沙箱设计.md:33-41`、`git status`、关键代码行）+ **补读机制来源 `ds-superAgent/dsh-superagent-拆解.md`（338 行，首轮 V0 遗漏，见 §6.1）**
> **所有路径相对仓库根；每条结论均附 `文件:行号`。行号以 2026-11-11 实际工作区代码为准。**

## 0. 停工状态与上报条件判定

| V0 上报条件（`AGENT-EXECUTION-SPEC.md:357`） | 判定 | 证据 |
|---|---|---|
| 发现本文件与 ADR 冲突 | **成立（3 处）** | 见 §6 偏差 D-1（D1/R1 回调通道，`doc/架构决策记录.md:19,249,264-275`）、D-2（D52 只增闸门与 §6.1-6.3 流程，`doc/架构决策记录.md:515`、`doc/文档索引与效力等级.md:169-183`）、D-3（D56 已冻结主图 `thread_id = session_id`，`doc/架构决策记录.md:584`） |
| 发现受保护文件必须改 | **待定，未自行决定** | V4 若沿用 `orchestrator.py:859-864` 的硬编码 `data/` 路径可避开受保护的 `ai-python/app/core/config.py`；但 V4⑥「`GET /health` 增 `effects_pending`」（`AGENT-EXECUTION-SPEC.md:399`）若落在 Java `common/web/HealthController.java`（`doc/文档索引与效力等级.md:210-214`）则命中 `AGENT-EXECUTION-SPEC.md:34` 禁止改动区 |
| `master` 工作区未提交改动涉及本范围 | **成立** | `git status --short`：`RM database/2026-10-17_task_manage.sql -> database/migrations/2026-10-17_task_manage.sql`、`M frontend/src/api/task.ts`、`M frontend/src/stores/task.ts`、`M frontend/src/views/Dashboard.vue` |
| 元指令 #2「禁止在脏工作区直接开工」 | **成立，需人裁决** | `AGENT-EXECUTION-SPEC.md:23`；当前 `master` 有 108 行未提交改动 |

**结论：V0 到此为止，等人批准；不进入 V1-V7，不建分支，不改代码，不提交。** 另需人裁决：先确认基线提交或从 `master` 新建 `feat/runtime-*` 分支（`AGENT-EXECUTION-SPEC.md:23`）。**补报**：规格 `:4` 声明机制来源为上游 A 层，首轮 V0 遗漏 `dsh-superagent-拆解.md`，现已补读并在 §6.1 完成核对；其中 M-1/M-2 与上游不变量直接冲突，需与 L1 冲突一并裁决。

---

## 1. 证据复核

> 规格 §2.1 称「11 个证据点」，实际表格有 **12 行**（`AGENT-EXECUTION-SPEC.md:76-89`），下表按实际 12 行逐条核对。

| # | 本文断言 | 实际 `文件:行号` | 是否一致 |
|---|---|---|---|
| 1 | 任务模型 `tasks`/`task_steps`/`task_snapshots` 含 `session_id`/`parent_task_id`/`plan_steps`/`token_budget` | `database/schema.sql:215-246`（`:217 session_id`、`:226 token_budget`、`:228 plan_steps`、`:235 parent_task_id`）、`:252`(task_steps)、`:278`(task_snapshots) | **一致** |
| 2 | 会话模型 `sessions` 表 + `SessionController` + P4.5 `thread_id` 规则 | `database/schema.sql:781-802`；`backend-java/src/main/java/com/verbot/task/controller/SessionController.java:43-45,106-126`；`doc/架构决策记录.md:577-587`(D56)；`ai-python/app/core/orchestrator.py:956-957` | **一致** |
| 3 | 多 Agent `run_supervisor_task` + worker 子图 + `tasks.parent_task_id` | `ai-python/app/core/orchestrator.py:3407-3409`(run_supervisor_task)、`:766`(worker 子图)、`:3303`(build_worker_graph)、`:3500`(gather)、`:3533`(_report_parent_status)；`database/schema.sql:235` | **一致** |
| 4 | 回调重试「`java_callback.py:74-83`：1 首发 + 3 次，1s/3s/9s」 | 常量 `ai-python/app/services/java_callback.py:74,77,80,83`；**实际重试循环** `:186-227`、退避计算 `:207`、docstring `:162-165` | **行号漂移**（74-83 只是常量定义，非重试逻辑） |
| 5 | 回调死信「`java_callback.py:222-226`，落 `output/deadletter/*.jsonl`」 | 触发 `:222-226`；实现 `:443-483`、写盘 `:476`、目录 `:438-440`；实际文件名 `callback-YYYY-MM-DD.jsonl`，根由 `ai-python/app/core/config.py:151,240-242` 指向仓库根 `output/` | **一致（触发点）/ 路径表述偏差**（见 §6 D-8） |
| 6 | 回调幂等键「`java_callback.py:180` 生成 `request_id`，重试复用」 | `ai-python/app/services/java_callback.py:180-181`、`:421-435`(`_with_request_id` 已存在不覆盖)、`:168-170` | **一致** |
| 7 | 运行态注册「`state.py:467-663` 的 `RunningTaskRegistry`」 | 类定义 `ai-python/app/core/state.py:524`；相关段 `:461-663`；方法 `:548/570/580/585/588/591/595/598/602/617/633/641`；单例 `:655-660`；`:467-471` 自承镜像默认关闭 | **一致但行号漂移**（`:467` 是注释行；规格 §2.2 F2 又写 `state.py:524`，规格自身不一致） |
| 8 | 检查点落盘「`orchestrator.py:851-911`，`data/checkpoints.sqlite`」 | `ai-python/app/core/orchestrator.py:851-864`(路径 `:864`)、`:867-911`(建连 `:908`)、`:926`(注入共享图) | **一致**（但「已解决跨重启续跑」评价过高，见 §6 D-10） |
| 9 | 上下文面包屑「`orchestrator.py:1451-1512`，Redis 7 天」 | `ai-python/app/core/orchestrator.py:1448-1452`(键 `:1451`、TTL `:1452`)、`:1455-1512`(写/恢复)、调用点 `:1042/:1405-1413` | **一致** |
| 10 | 工具许可「`orchestrator.py:1601-1650`，120s 超时按拒绝」 | `ai-python/app/core/orchestrator.py:1601-1640`（120s `:1623`、超时 deny `:1636-1638`、无上下文 `allow_once` `:1615-1617`）、`:1643-1650`；`contracts/ws/events.md:423-459` | **一致** |
| 11 | 结构化报告 `work_reports` 表 + `report_work_report` | `database/schema.sql:604-624`；`ai-python/app/services/java_callback.py:285-297`；`backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java:569-605`；`contracts/ws/events.md:393-419` | **一致** |
| 12 | Agent 间消息 `agent_messages.dedup_key` | `database/schema.sql:578-601`（`:587 dedup_key`、`:600 KEY idx_agent_messages_dedup_key`，**普通索引非 UNIQUE**）；`ai-python/app/services/java_callback.py:271-283` | **一致**（去重字段存在，索引非唯一） |

补充：规格 §V1② 写「9 个回调方法」（`AGENT-EXECUTION-SPEC.md:366`），实际 Java 侧 `CallbackService.java:36,44,52,55,58,61,71,78,81,84` 与 `CallbackServiceImpl.java:197,227,303,363,421,454,485,537,582,619` 为 **10 个**；Python 侧 `ai-python/app/services/java_callback.py:231,241,251,261,271,285,299,315,349,370` 同为 10 个。`CallbackService.java:17` 注释仍写「6 个回调」（过时）。

---

## 2. 缺陷复核（F1-F5）

| 缺陷 | 是否成立 | 证据 | 影响面 |
|---|---|---|---|
| **F1 回调判重没有唯一约束** | **成立** | `backend-java/src/main/java/com/verbot/callback/service/CallbackServiceImpl.java:711-725`（先查后写、`:707-709` 自承竞态窗口）、`:728-733`(markProcessed)、`:740-744`(writeSystemLog)；`database/schema.sql:432-445`（`:442` 只有主键，`:438 message TEXT` 无索引、无 UNIQUE）；12 个 migrations 全文 Grep `system_logs`/`UNIQUE` 无命中 | 10 类回调全部受影响（`CallbackServiceImpl.java:191-646`）：`task_steps`/`tasks`/`conversation_logs`/`outputs`/`notifications`/`global_memories`/`agent_messages`/`work_reports`/`llm_usage` 重复落库；前端步骤重复渲染 `frontend/src/views/Tasks.vue:571-600`、消息重复 `frontend/src/views/Dashboard.vue:158-183`、通知未读重复 +1 `contracts/ws/events.md:196-198` |
| **F2 运行态有两套真源** | **成立** | `ai-python/app/core/orchestrator.py:122`(`_running_tasks` 进程内 dict)、`:1022`(submit_task 只查它判重)、`:1040`(写入)、`:1054`(create_task)；`ai-python/app/core/state.py:524`(RunningTaskRegistry)、`:540`(内存权威)、`:535`(mirror_to_redis=False)、`:470-471`(注释默认关闭)；`doc/架构决策记录.md:211,514`(D51，镜像默认关闭) | 重启/多进程后 `:1022` 判重必然失效；`submit_user_input` 无面包屑返回 404（`ai-python/app/core/orchestrator.py:1405-1413`）；前端「该任务已无法续写」`frontend/src/views/Tasks.vue:386-389`、`Dashboard.vue:818-820`；重复 execute 产生重复 run |
| **F3 状态三写** | **成立（但有一处需修正）** | `tasks.status`：`CallbackServiceImpl.java:232-260`、`TaskServiceImpl.java:791-796,417-421,495-500,511-517`、`TaskWatchdog.java:96-99`；`agent_configs.status`：`AgentServiceImpl.java:334,421,470,482`；Redis `agent:status:*`：`ai-python/app/core/state.py:57,158-185` + `orchestrator.py:219-221,316-318,727-750,1172-1175,1235-1238,3393-3395`；读取 `AgentServiceImpl.java:493-504` | 前端自承「WS 只推增量，没有终态事件，任务结束后会一直停在 executing」，靠 4s 轮询兜底 `frontend/src/views/Dashboard.vue:460-463,474-513`；停止按钮常驻 `Dashboard.vue:317-321`；状态点错色 `frontend/src/utils/status.ts:32-45`。**修正**：规格 §5.3 措辞暗示 `agent_configs.status` 由 Python 直接驱动，实际 `ai-python/app/core/state.py:35` 声明 Python 只读、全 `ai-python/app` Grep `UPDATE agent_configs` 零命中，该列**仅 Java 写**（见 §6 D-9） |
| **F4 没有持久副作用队列** | **成立** | `ai-python/app/core/orchestrator.py:1054`(`asyncio.create_task`)、`:137`(_task_handles)、`:122`(_running_tasks) 全内存；`ai-python/app/services/java_callback.py:186-227`(内存重试)、`:443-483`(死信文件)；全 `ai-python/**` Grep `effects\|EffectQueue\|drain\|replay` 零命中；`ai-python/data/` 仅有 `checkpoints.sqlite{,-shm,-wal}` 与 `chroma/`；`.gitignore:8` 覆盖 `ai-python/data/` | 进程退出后排队任务、未发回调、未处理追问全丢；`orchestrator.py:851-911` 的 checkpoint 只存图状态且**无启动重放**；用户可见任务停在 executing（`Dashboard.vue:460-463`）、追问 404（`Tasks.vue:386-389`）、`plan_review` 丢失（`Dashboard.vue:880-886`） |
| **F5 没有注意力预算** | **部分成立（3 条子断言中 2 条不成立/部分不成立）** | 成立部分：`ai-python/app/core/orchestrator.py:714-758`（`notify_node` 无条件发 `task_done` `:736-743`）、`:1187-1195`(error high 通知)、`:1199-1208`(error TTS)、`:1133-1139`(waiting_input TTS)；全 `ai-python/app/**` 无通知去重；重试链路 `TaskServiceImpl.java:504-520` 重跑整图 | 不成立部分：①「`tts_request(scene=done)` 无条件」→ `orchestrator.py:745-747` 有 `if final_output:`；②「面板按 status 分组」→ `Tasks.vue:5-8` 任务中心已下线只做详情、`Dashboard.vue:190-217` 按 session 聚合、`AppSidebar.vue:427-480` 按 session、`TaskTrackerPanel.vue:62-71` 按 step status，无按 status 的任务列表面板；③「没有『等人』这一层」→ `stores/task.ts:86-88` 有 `waitingTasks`、`Tasks.vue:214-217`、`Dashboard.vue:255-261`，但**无「待你处理」分组**；④「error 与 cancelled 混在一起」→ 色/标签不混 `utils/status.ts:39-40`，但终态/可重试语义混 `stores/task.ts:33-35` |

**F1 的事务边界核实结果**（规格 §F1 要求 V0 核实）：`CallbackServiceImpl.java:78` 类级 `@Transactional` **无传播属性**，全仓 `REQUIRES_NEW` 仅命中 `SessionMessageServiceImpl.java:124`，故为默认 `REQUIRED`；`skipIfDuplicate`/`markProcessed`/`writeSystemLog` 均为 `private`（`:711/:728/:740`），同类内部直调不经过 AOP 代理，但共享外层方法开启的类级事务，`jdbcTemplate`(`:155-156`) 与 MyBatis mapper 同 `DataSource` → **规格担心的「标记成功、业务回滚」当前未发生**（`AGENT-EXECUTION-SPEC.md:99` 的假设不成立），真正缺陷仍是**先查后写无唯一约束**。

---

## 3. 任务生命周期时序图（含异常分支）

```mermaid
flowchart TD
    U[用户 POST /api/v1/tasks] --> C[TaskController.java:74-76]
    C --> CR[TaskServiceImpl.create:295 @Tx :294<br/>findOwnedAgent:298 / ensureTaskQuota:864<br/>resolveSessionId:339 / ensureSessionIdle:887<br/>setWorkspacePath:314 无校验 / insert:325]
    CR --> EX[TaskController.java:98 → execute:223 → :371 @Tx :370]
    EX --> DS[dispatchExecution:769 无 @Tx<br/>loadOwnedApiKey:848<br/>组装 payload:778-787]
    DS --> PC[pythonInternalClient.executeTask:788]
    PC --> ST[Python submit_task:1009<br/>判重 _running_tasks:1022<br/>写入:1040 / create_task:1054]
    ST --> GR[_run_task_graph:1060<br/>try:1095 / ainvoke:1110]
    GR --> NODES[classify_intent → plan → execute → persist:590 → notify:714-758<br/>graph.add_edge persist→notify:817]
    NODES --> CB[report_task_status:660 / :1216<br/>java_callback.py:315-347<br/>1首发+3重试:186-227]
    CB --> JAVA[CallbackServiceImpl.callbackTaskStatus:220-284<br/>skipIfDuplicate:227 → 业务写:232-260 → markProcessed:283]
    JAVA --> FE[前端 4s 轮询 Dashboard.vue:474-513]

    PC -.->|下发后才写库| EJ[TaskServiceImpl.java:794 set status=executing]
    EJ -.竞态: 可覆盖先到的 done/error 回调.-> JAVA

    GR -->|__interrupt__ plan 挂起| WI[orchestrator.py:1112-1129<br/>waiting_input 回调失败仅 warn]
    GR -->|Exception| ERR[_run_task_graph:1152 → _handle_task_error:1166<br/>notification high:1187 / tts error:1207 / status error:1216]
    GR -->|CancelledError| CAN[orchestrator.py:1146-1151 → _mark_task_cancelled:1229<br/>只写 Redis agent status:1238 不回调 cancelled]
    CB -->|4 次全失败| DL[java_callback.py:222-226 → 死信:443-483<br/>output/deadletter/callback-YYYY-MM-DD.jsonl:476<br/>全仓无重放读取方]
    DL --> STUCK[(tasks.status 停在 executing)]
    WI --> STUCK
    ERR -->|error 回调失败:1221-1224 仅记日志| STUCK
    CAN -->|非 stop 发起的取消| STUCK
    GR -->|kill -9 / 进程退出| KILL[checkpoints.sqlite 有图状态<br/>但无启动 drain/replay] --> STUCK
    STUCK --> WD[TaskWatchdog.java:63-64 每 120s 扫<br/>ACTIVE_STATUSES:46 仅 planning/executing/retrying<br/>15min 后置 error:96-99]
    WD -.->|不含 waiting_input / created| STUCK
```

图例：实线为正常链路，虚线为异常/竞态分支。`executing` 由 Java 写入（`TaskServiceImpl.java:794`），Python **无** `status=executing` 上报点（生产代码 `report_task_status` 仅 5 处：`orchestrator.py:660,1124,1216,3369,3619`）。

---

## 4. 可能永久停在 executing 的分支清单

**已有兜底（不是缺口）**：Python `orchestrator.py:1152 except Exception` 统一兜底 → `_handle_task_error:1166`；Java `TaskWatchdog.java:46` 状态集合 `'planning','executing','retrying'`、`:55` 15 分钟、`:63-64` 每 120s（初始 45s）、`:96-99` 置 error；`TaskServiceImpl.java:495-500` 在 stop 端点无条件写 cancelled。

| # | 分支 | 触发条件 | 证据（`文件:行号`） | 为何回不到终态 | 已有兜底 |
|---|---|---|---|---|---|
| 1 | done 回调 4 次全失败进死信 | Java 5xx/超时 | `java_callback.py:222-227`；`orchestrator.py:659-667`(persist 吞 ApiError)、`:680-681`(吞 Exception)、`:1142-1145`(正常分支不补写状态)、`:1162-1163`(释放 ctx)；死信 `:476` 全仓无读取方 | 图结束但 `tasks.status` 停在 executing | 4 次重试 + 死信；15 分钟看门狗 |
| 2 | error 回调 4 次全失败 | 图异常 + 回调全败 | `orchestrator.py:1212-1224`（`:1221-1224` 失败仅 `logger.warning`）、`:1225-1226` finally 仍释放 ctx | 异常被吞、ctx 已释放、死信无重放 | 同上 |
| 3 | plan 挂起 `waiting_input` 回调失败 | `__interrupt__` + 回调失败 | `orchestrator.py:1112-1129`（`:1115 waiting_confirmation=True`、`:1124` 回调、失败仅 warn）、`:1162 if not waiting_confirmation` 因此保留 ctx | Python 认为等人、Java 仍 executing；`waiting_input` **不在** `TaskWatchdog.java:46` 巡检集合 | 15 分钟看门狗（会把「等人」误判为失败） |
| 4 | 进程 `kill -9` / 崩溃 | 图执行中进程消失 | `orchestrator.py:1054`(纯内存)、`:137`/`:122`(内存态)、`:859-864`(checkpoint 落盘但无 drain/replay)、`:1405-1413`(面包屑仅由 `submit_user_input` 触发)；`TaskServiceImpl.java:788` 下发后 `:794` 才写 executing | 排队任务、未发回调、挂起图状态无人接管 | 15 分钟看门狗；7 天面包屑只覆盖「用户回来点确认」窄路径 |
| 5 | supervisor 后台编排异常 | `ManagerAgent.aggregate` 抛错 | `ai-python/app/routers/internal.py:250-253`（异常被后台任务吞）、`orchestrator.py:3529`(aggregate 无 try/finally)、`:3531-3533`(父任务终态在其后)、`:3619`(_report_parent_status 不执行)、`TaskServiceImpl.java:551`(父任务 executing) | 父任务终态回调不执行 | 15 分钟看门狗；`:3369-3378` 子任务回调自身 `:3374` 也吞异常 |
| 6 | 被取消但非 stop 触发 | event loop 关闭 / 外部 cancel | `orchestrator.py:1146-1151`、`_mark_task_cancelled:1229-1247`（`:1238-1245` 只写 Redis+WS，**无 `report_task_status(cancelled)`**；`:1232-1233` 注释把责任交 Java）；Java 只在 `TaskServiceImpl.java:495-500` stop 端点写 cancelled | 非 stop 的取消无人写 cancelled | 仅 stop 端点 + 15 分钟看门狗 |
| 7 | interrupt 挂起无确认 | plan 模式用户永不回复 | `orchestrator.py:347-353`(interrupt)、`:1115`(waiting_confirmation)、`:1162`(因此不释放 ctx)、`:1405-1415`(无调用即不续跑)；`TaskWatchdog.java:46` 不含 `waiting_input` | 图永久挂起、ctx 常驻；看门狗永不处理；7 天后面包屑也消失 | **无** |
| 8 | checkpoint 残留 / 串状态 | 同 `session_id` 连续多任务 | `orchestrator.py:956-957`（主图 thread_id 不含 task_id）、`:843-849`(全局共享 checkpointer)、`:903-904`(adelete_thread 定义但全仓无调用)、`:931-940`(_reset_task_graph 仅 `tests/conftest.py:54/56` 用)、`:847-848` 注释自述「静默从 START 重跑并再次命中 interrupt」 | 新任务命中旧挂起点，状态回调错乱 | 未见实现 |
| 9 | 回调与 Java 写库竞态 | 终态回调早于 Java 写 executing | `TaskServiceImpl.java:788`(executeTask) **先于** `:794`(set executing)；`orchestrator.py:1054`(create_task)、`:1057`(立即返回)；二者无同步/版本号 | Java 的 executing 可覆盖先到的 done/error 回调 | 仅 15 分钟看门狗 |
| 10 | 工具许可等待挂起（120s 窗口内被 kill） | `shell_exec`/`code_exec` 且用户不回应 | `orchestrator.py:125`(_HIGH_RISK_TOOLS)、`:1622`(_pending_permissions)、`:1635`(wait_for)、`:2123-2129`(ReAct 内 await 阻塞)；`TaskWatchdog.java:25-31` 心跳取 `task_steps` 最后写入 | 窗口内无新 step；若此时被 kill 落入 #4 | `:1636-1638` 超时返回 deny（正常情况有兜底） |

---

## 5. 回调幂等现状

**事务边界**：`CallbackServiceImpl.java:78` 类级 `@Transactional`（默认 `REQUIRED`，无 `REQUIRES_NEW`）；`skipIfDuplicate`/`markProcessed`/`writeSystemLog` 为 private（`:711/:728/:740`），同类内部直调不经过 AOP 代理，但共享外层方法事务；`jdbcTemplate:155-156` 与 MyBatis 同 `DataSource` → **业务写入与标记当前在同一事务**。`skipIfDuplicate` 查 `system_logs.message` 文本匹配（`:715-717`），`markProcessed` 在业务成功后写标记（`:728-733`），`system_logs` 无唯一索引（`database/schema.sql:432-445`）。

| # | 回调方法 | 定义行 | `skipIfDuplicate` | `markProcessed` | DTO `requestId` | 事务边界 |
|---|---|---|---|---|---|---|
| 1 | `callbackTaskPlan` | `CallbackServiceImpl.java:191-217` | `:197`(op=task_plan) | `:216` | `callback/dto/CallbackTaskPlanRequest.java:21` | 同事务（业务 `:211-214` 写 `tasks.plan_steps`） |
| 2 | `callbackTaskStatus` | `:220-284` | `:227`(task_status) | `:283` | `CallbackTaskStatusRequest.java:23` | 同事务（`:232-260` 写 status、`:270-281` 收口 steps） |
| 3 | `callbackTaskStep` | `:291-352` | `:303`(task_step) | `:351` | `CallbackTaskStepRequest.java:29` | 同事务（`:329` update / `:348` insert） |
| 4 | `callbackConversation` | `:359-384` | `:363`(conversations) | `:383` | `CallbackConversationRequest.java:23` | 同事务（`:379` insert + `:403-409` touchSession） |
| 5 | `callbackOutput` | `:417-443` | `:421`(outputs) | `:442` | `CallbackOutputRequest.java:21` | DB 部分同事务（`:436` insert）；`:439` 文件快照非 DB |
| 6 | `callbackNotification` | `:450-471` | `:454`(notifications) | `:470` | `CallbackNotificationRequest.java:21` | 同事务（`:468` insert） |
| 7 | `callbackMemory` | `:478-504` | `:485`(memories) | `:500` | `CallbackMemoryRequest.java:21` | 同事务（`:497` insert）；幂等命中走 `:486`→`:513-523` 回查 |
| 8 | `callbackMessage` | `:530-562` | `:537`(messages) | `:561` | `CallbackMessageRequest.java:31` | 同事务（`:557` insert） |
| 9 | `callbackReport` | `:569-605` | `:582`(reports) | `:604` | `CallbackReportRequest.java:28` | 同事务（`:601` insert） |
| 10 | `callbackUsage` | `:612-646` | `:619`(usage) | `:645` | `CallbackUsageRequest.java:23` | 同事务（`:642` insert） |

结论：**10/10 回调都有 `request_id` 且都做了「先查后写」判重**，V1 上报条件「某个回调没有 `request_id` 字段」不成立；但 10/10 都依赖无唯一索引的 `system_logs` 文本匹配，F1 成立。契约偏差：`contracts/openapi/java-api.yaml:5644-5654` 的 `CallbackTaskPlanRequest` 只定义 `steps`、无 `request_id`，而 Java DTO 有该字段并参与判重（`:197`）。

---

## 6. 与本文的偏差

> 规格要求「与本文冲突处单独列偏差小节」（`AGENT-EXECUTION-SPEC.md:356`），并按元指令 `:22/:24` 停下上报、不自行选择。

### 6.1 机制来源核对（V0 补做：首轮遗漏 `dsh-superagent-拆解.md`）

规格 `AGENT-EXECUTION-SPEC.md:4` 声明机制来源为上游 A 层并指向同目录拆解文档；首轮 V0 未读该文档，**本节补齐**。上游 A 层共 12 条不变量（`ds-superAgent/dsh-superagent-拆解.md:238-251`），规格覆盖约 5 条，其余为明示取舍或简化。

| # | A 层机制（拆解文档） | 拆解:行号 | 规格落点 | 规格:行号 | 判定 |
|---|---|---|---|---|---|
| M-1 | 幂等键**由输入决定（哈希）**，不能由数据库自增或时间戳决定；否则重放/重试会重复建单 | `dsh-superagent-拆解.md:105,240` | `idempotency_key` 注释为「用户消息ID/定时任务ID **+ 时间片**」 | `AGENT-EXECUTION-SPEC.md:272` | **直接冲突**（违反不变量 #1，时间片会让同一输入在不同时间生成不同键） |
| M-2 | Mandate 不可变；Policy 变更时**活 Ticket 不动、只收 `policy-changed` Input**，恢复时用当前 Policy 重校验；「直接撤销正在做的工作会留下半成品」 | `dsh-superagent-拆解.md:115-123` | 撤销写 `revoked_at`，「运行中的 run 必须被停止」并调 `stop_task` | `AGENT-EXECUTION-SPEC.md:169,192-198,388` | **偏离 A 层核心取舍**（实时撤销 vs 通知+延迟重校验） |
| M-3 | Effects 6 类 kind，`seq` 保序、`generation` 防覆盖、`Later` 推迟不计失败、`quiet` 不污染面板 | `dsh-superagent-拆解.md:58,157-164,217-219` | `effect` 表 8 列、3 类 kind（callback/notify/resume），无 seq/generation/Later/quiet | `AGENT-EXECUTION-SPEC.md:288-302,397-399` | **简化**：V4 队列无法保序，也无法处理「行在执行期间被新 payload 替换」 |
| M-4 | Outbox：所有对外消息先落 outbox 再发，按 (ticket, conversation) 保序 | `dsh-superagent-拆解.md:220-221,247` | 「只对回调做 outbox；**WS 不补发**」 | `AGENT-EXECUTION-SPEC.md:139,304` | **明示取舍**，不变量 #8 未满足（与本报告 §4 分支 1/2 的死信无重放相呼应） |
| M-5 | `followupOwners`：一条人消息最多一个决策者，是多 agent 重复响应的标准答案 | `dsh-superagent-拆解.md:125-135,243` | V5 只做 per-user slot +1「人优先」，未定义消息所有权 | `AGENT-EXECUTION-SPEC.md:410,412` | **缺机制**（slot 只解决容量，不解决「谁响应」） |
| M-6 | 超时从候选**送达**才起算，送达前不过期、暂停顺延，过期重排队 2 次 | `dsh-superagent-拆解.md:148-153` | 工具许可 120s 从请求算、run 心跳 90s；无「候选送达」概念 | `AGENT-EXECUTION-SPEC.md:223,236` | **缺机制**（注意力预算未技术化） |
| M-7 | 持久 Session 是身份而非任务：`worker-<ticketId>` 固定，至少持久化 `{session_id, workspace, branch, pr}` 四元组 | `dsh-superagent-拆解.md:166-174` | `task_runs` 是一次执行实例 `(task_id, attempt_no)`，不复用 Session/目录 | `AGENT-EXECUTION-SPEC.md:207-237` | **简化** |
| M-8 | `noWait` 是**工具层硬守卫**：拒 `sleep`、`timeoutMs>30s`、job wait>5s | `dsh-superagent-拆解.md:176-180` | 无对应条款 | — | **未复刻** |
| M-9 | `ticketStage` 纯函数派生，状态不落库 | `dsh-superagent-拆解.md:137-141` | `TaskStageService.derive` + 附录 C | `AGENT-EXECUTION-SPEC.md:314-326,589` | **一致** ✓ |
| M-10 | 消息只在三种时刻发出；外部文本永远是数据 | `dsh-superagent-拆解.md:182-186,251` | §9.1 三原则 / §9.3 外部文本是数据 | `AGENT-EXECUTION-SPEC.md:491-499,511-513` | **一致，但均为提示词级**（对照 `agent-system-audit-2026-11-11.md` §2 #3「无 `<untrusted>` 代码级隔离」） |
| M-11 | 单写者 + 角色化只读切片（用类型收窄写权限，比 prompt 可靠一个数量级） | `dsh-superagent-拆解.md:85-91` | 边界铁律「Java 是业务真源、Python 只回调」 | `AGENT-EXECUTION-SPEC.md:168,333-340` | **部分一致**（有边界铁律，无类型级只读切片） |
| M-12 | 三层准入 gate→assessment→再校验（模型只输出逐条布尔+证据，由代码聚合） | `dsh-superagent-拆解.md:107-113` | §1.3 非目标、附录 A 标「本期不实施」 | `AGENT-EXECUTION-SPEC.md:64,134,580` | **明示非目标**（不算缺陷，但 A 层核心未纳入） |
| M-13 | 授权由**宿主代码强制执行**，「不是靠提示词『请遵守权限』」；`blockedCommands` 只是包装器不是安全边界 | `dsh-superagent-拆解.md:30,89,299` | §9.2「Worker 范围的自我复核（**写入 worker 提示词**）」；V3③ 另有 Python 执行前 mandate 校验 | `AGENT-EXECUTION-SPEC.md:502-508,388` | **部分偏离**：代码校验与提示词并存，§9.2 措辞与 A 层原则有张力；与 `agent-system-audit-2026-11-11.md` §2 #1/#7 呼应 |

**A 层 12 条不变量覆盖度**（`dsh-superagent-拆解.md:238-251`）：已覆盖/部分覆盖约 5 条（#1 部分、#5、#7 部分、#9、#10、#12）；**缺** #2（同 Thread 单 Eval）、#4（一条人消息一个 owner）、#6（恢复前当前 Policy 重校验）、#8（outbox）、#11（前台命令超时转后台）等。

**结论**：规格是「有选择的简化」，不是完整复刻 A 层。其中 **M-1（幂等键含时间片，违反上游不变量 #1）** 与 **M-2（实时撤销 vs 通知+延迟重校验）** 属于与上游机制**直接冲突**，需在批准 V1 前一并裁决；M-3/M-4/M-5/M-7/M-8 为可接受简化但应写入验收口径，避免后续被当成「已复刻 A 层」。

### 6.2 与规格条文的偏差

| # | 偏差 | 证据 | 性质 |
|---|---|---|---|
| D-1 | **heartbeat 端点违反 D1/R1 且规格自相矛盾**：§7.1 写 `PUT /api/v1/tasks/{task_id}/runs/{run_id}/heartbeat` 并归到 `python-internal.yaml`，V2④ 写 `PUT /callback/tasks/{id}/runs/{run_id}/heartbeat`；两者都不是 `/api/v1/callback/**`，且 `python-internal.yaml` 的 servers 是 Python :8000（心跳语义却是 Python→Java） | `AGENT-EXECUTION-SPEC.md:447` vs `:377`；`doc/架构决策记录.md:19`(D1)、`:249`(R1)、`:264-275`(回调路径对照表 + 「两条通道彻底分离」)、`:150`(callback 模块路径)；`contracts/openapi/python-internal.yaml:18,42,53` | **L1 冲突，必须停下** |
| D-2 | **§4 只写「三处同改」，未纳入 L1 的 §6.1/6.2/6.3 与 D52 只增闸门**：新增 `UNIQUE KEY uk_tasks_idempotency` 会改变既有 `INSERT tasks` 语义 | `AGENT-EXECUTION-SPEC.md:174-176,268-282`；`doc/文档索引与效力等级.md:59,169-183`；`doc/架构决策记录.md:515`(D52)、`:523`(后续仍按只增)、`:593-614`(schema.sql 真源已分裂为 schema.sql + migrations) | **L1 硬约束 + 流程遗漏** |
| D-3 | **D56 已冻结「主图 `thread_id = session_id`」**，与「按 `task_id` 隔离状态/工作区」的改造方向冲突；`agent-system-audit-2026-11-11.md` 曾把 `orchestrator.py:956-957` 判为高危 #2，属「审计结论 vs L1」 | `doc/架构决策记录.md:577-587`(D56，`:584` 原文)、`ai-python/app/core/orchestrator.py:956-957`、`doc/电子规划/agent-system-audit-2026-11-11.md` §2 #2 | **L1 冲突，需新增 ADR 决策号** |
| D-4 | §7.2 要改 `TaskListItem`，但契约中**无具名 `TaskListItem` schema**，列表项是内联 object；`mandate_id` 落到 `POST /tasks` 响应实为 `TaskCreateData` | `AGENT-EXECUTION-SPEC.md:330,449-456`；`contracts/openapi/java-api.yaml:5840-5927`(TaskDetail)、`:1104,1159-1163`(内联列表项)、`:5588-5606`(TaskCreateData)；`frontend/src/api/task.ts:140-161` | 断言不成立，需校准命名 |
| D-5 | V1 按「9 个回调」设计，实际 **10 个**；`java_callback.py:426` 注释也写 9 | `AGENT-EXECUTION-SPEC.md:366`；`CallbackService.java:17,36-84`；`CallbackServiceImpl.java:197..619`；`ai-python/app/services/java_callback.py:231..370` | 覆盖清单需校准 |
| D-6 | §7.1 把 `TaskStatusCallback` 列为 `python-internal.yaml` 现有模型，`contracts/` 全目录检索 **No matches found**；实际在 `java-api.yaml` | `AGENT-EXECUTION-SPEC.md:446`；`contracts/openapi/java-api.yaml:6711-6757`(`CallbackTaskStatusRequest`、`:6719 request_id`、无 `run_id`) | 契约归属错误 |
| D-7 | 多处行号漂移 / 规格自身不一致 | `AGENT-EXECUTION-SPEC.md:84` 写 `state.py:467-663`、`:105` 写 `state.py:524`；`java_callback.py:74-83` 只是常量（重试在 `:186-227`）；`orchestrator.py:1162` 实际 `:1163`；`submit_task` 定义 `:1009`（判重在 `:1022`） | 已在 §1 逐条校准 |
| D-8 | 死信路径表述偏差：实际 `output/deadletter/callback-YYYY-MM-DD.jsonl`（非通配 `*.jsonl`），且**全仓无读取/重放方** | `ai-python/app/services/java_callback.py:438-440,476`；`ai-python/app/core/config.py:151,240-242`；全仓 Grep `deadletter` 无读取方 | 保留为审计，不参与恢复 |
| D-9 | F3/§5.3 措辞暗示 `agent_configs.status` 由 Python 直接驱动；实际该列**仅 Java 写** | `ai-python/app/core/state.py:35`(Python 只读)、`AgentServiceImpl.java:334,421,470,482`；全 `ai-python/app` Grep `UPDATE agent_configs` 零命中 | 描述偏差，不影响 F3 成立 |
| D-10 | §2.1 称检查点「已解决跨重启续跑的核心问题」评价过高：无启动 drain/replay，恢复只由用户主动 `submit_user_input` 触发；`adelete_thread` 定义未接线 | `ai-python/app/core/orchestrator.py:851-911,956-957`、`:903-904`、`:931-940`、`:1405-1413`；全 `ai-python/**` Grep `drain\|replay\|重放` 零命中 | 结论需下调 |
| D-11 | F5 三条子断言不成立/部分不成立（TTS 有条件、无按 status 分组面板、已有 `waitingTasks`） | `orchestrator.py:745-747`；`frontend/src/views/Tasks.vue:5-8,214-217`、`Dashboard.vue:190-217,255-261`、`stores/task.ts:86-88`、`utils/status.ts:39-40` | F5 降级为「部分成立」 |
| D-12 | V5 上报条件「必须先裁决追问是新建任务还是续跑原任务」——**L1 已裁决**：D56 `waiting_input` 续写复用同一 Session | `AGENT-EXECUTION-SPEC.md:412`；`doc/架构决策记录.md:577-587`；`SessionController.java:114-126`；`frontend/src/api/task.ts:196-226` | 前置决策已存在，不需再裁决 |
| D-13 | §0.1「禁止改动区」是 L1 清单的子集，**遗漏** `ai-python/.env.example` 与 `contracts/ws/events.md` 冻结节；§0.2 写「沙箱三层防护」，L1 实为「两层 + 独立联网沙箱」 | `AGENT-EXECUTION-SPEC.md:34,41`；`doc/多Agent执行计划.md:345-357`；`doc/安全沙箱设计.md:33-41`；`doc/文档索引与效力等级.md:212-214` | 禁止清单需补齐 |
| D-14 | 规格 §2.1 表格实际 12 行、正文称「11 个证据点」；`contracts/ws/events.md:72-91` 实际 12 条事件，而 `doc/文档索引与效力等级.md:57` 仍写「6 类」 | `AGENT-EXECUTION-SPEC.md:72-89,355`；`contracts/ws/events.md:76-87`；`doc/文档索引与效力等级.md:57`；`doc/架构决策记录.md:648`(写「L81-87 冻结 12 条」，行号漂移) | 计数/口径偏差 |

---

## 7. V1-V6 改动预估、风险清单与建议顺序

### 7.1 逐卡预估

| 卡 | 目标 | 预估改动文件数 | 风险 | 前置 / 阻塞 |
|---|---|---|---|---|
| **V1** 回调幂等原子化 | 新增 `callback_dedup` + 10 个回调统一 `claim` | Java 4~6（`CallbackServiceImpl.java`、新增 Mapper/实体、迁移、测试）+ 契约 1（`AG-ARCH`）+ `database/schema.sql` 1 + migrations 1 | **中** | 依赖 D-2（D52/§6.1-6.3 流程）与 D-5（10 个而非 9 个）先校准；`CallbackServiceImpl.java:78` 事务已为 `REQUIRED`，无需改传播 |
| **V2** `task_runs` 真源 | 新表 + run_id 贯通 + 心跳 + Java 扫描 | Java 6~8、Python 2（`orchestrator.py`、`app/schemas/internal.py`）、契约 2、迁移 1、测试 2 | **高** | **被 D-1 阻塞**（heartbeat 端点路径/契约归属未裁决）；另 D-3（D56 thread_id）需人裁决是否连带调整 |
| **V3** Mandate 签发/撤销 | `task_mandates` + issue/revoke + Python 校验 | Java 6~8、Python 1~2、契约 1~2、迁移 1、测试 1 | **中高** | 依赖 V2；`TaskServiceImpl.java:314,786` 的 `workspace_path` 零校验会被写进 `scope_json`，须与 `agent-system-audit-2026-11-11.md` §2 #1 的 P0 修复合并考虑；§4.1 要求 `policy_version` 为 scope+工具清单哈希，需确定工具清单版本来源 |
| **V4** 本地 Effect 队列 | `effects.sqlite` + 启动重放 | Python 3（新增 `app/core/effects.py`、`orchestrator.py`、`java_callback.py` 适配层）+ 测试 1~2 | **中高** | 依赖 V1（重放必须幂等）、V2；**上报条件待定**：若新增 `settings.effects_db_path` 则必须改受保护的 `config.py`（`AGENT-EXECUTION-SPEC.md:401`）；`/health` 若落 Java `common/**` 则命中禁止改动区（`doc/文档索引与效力等级.md:210-214`） |
| **V5** 并发槽与人优先 | `TaskDispatchLimiter` + 排队补位 | Java 3~5、`application.yml` 1、测试 1 | **中** | 依赖 V2；D-12 已由 D56 裁决追问语义，V5③ 的「二选一」不存在；`TaskServiceImpl.java:872` 的 8 是「每 Agent 未终止顶层任务数」不是并发数（`TaskServiceImpl.java:100,858-872`），新信号量不得复用该常量语义 |
| **V6** 低打扰与阶段投影 | `TaskStageService.derive` + `stage` + 前端分组 | Java 4~6、Python 1(`notify_node`)、契约 1(`AG-ARCH`)、前端 3 | **中高** | 依赖 V2/V3；**D-11 阻塞**：现状无「按 status 分组的任务列表面板」（`Tasks.vue:5-8`），V6④ 的分组落点需重新指定；`frontend/src/views/Dashboard.vue`(M，177+/212-)、`frontend/src/api/task.ts`(M)、`frontend/src/stores/task.ts`(M，且未列入 V6 可写路径) 均为脏文件 |

**建议顺序**：维持规格 §10 的 `V1 → V2 → V3 → V4 → V5 → V6 → V7`（`AGENT-EXECUTION-SPEC.md:534-540`），理由仍成立（V1 是 V4 前提、V2 是 V3/V5 前提）。**但 V1 开工前必须先完成「人裁决」四项**：① D-1 heartbeat 端点归属；② D-2/D-3 是否新增 ADR 决策号；③ 脏工作区基线提交或新建 `feat/runtime-*` 分支；④ §6.1 M-1/M-2 的机制来源冲突（幂等键时间片、实时撤销）。

### 7.2 风险清单

| # | 风险 | 证据 | 等级 |
|---|---|---|---|
| R1 | 与 L1 冲突即开工 → 返工或违反已冻结裁决 | `AGENT-EXECUTION-SPEC.md:22,24,32`；`doc/架构决策记录.md:19,249,264-275,515,584` | **高** |
| R2 | 脏工作区直接改 V6 前端文件，覆盖既有 P4 未提交改动 | `git status --short`（`M frontend/src/views/Dashboard.vue` 177+/212-、`M frontend/src/api/task.ts`、`M frontend/src/stores/task.ts`）；`AGENT-EXECUTION-SPEC.md:23` | **高** |
| R3 | 新增唯一索引改变既有 `INSERT tasks` 语义，违反 D52 只增闸门 | `AGENT-EXECUTION-SPEC.md:276`；`doc/架构决策记录.md:515,523` | 中高 |
| R4 | `workspace_path` 零校验被带进 Mandate 的 `scope_json`，把高危项固化进授权 | `TaskServiceImpl.java:314,786`；`AGENT-EXECUTION-SPEC.md:189,388`；`doc/电子规划/agent-system-audit-2026-11-11.md` §2 #1 | **高** |
| R5 | V4 需改受保护文件（`config.py` 或 Java `common/**`） | `AGENT-EXECUTION-SPEC.md:34,399,401`；`doc/文档索引与效力等级.md:210-214` | 中高 |
| R6 | 契约/计数/命名漂移导致 V1、V6 覆盖清单错漏 | §6 D-4/D-5/D-6/D-14；`contracts/openapi/java-api.yaml:1159-1163,5644-5654,6711-6757` | 中 |
| R7 | 现有 15 分钟看门狗会把「等人」误判为失败；`waiting_input` 不在巡检集合 | `TaskWatchdog.java:46,55,63-64,96-99`；`orchestrator.py:1112-1129,1162` | 中 |
| R8 | 死信文件全仓无重放方，V4 之前无法自愈 | `ai-python/app/services/java_callback.py:443-483`；全仓 Grep `deadletter` 无读取方 | 中 |
| R9 | 规格自检口径与 L1 不一致（「9 回调 / 11 证据点 / 6 类 WS 事件 / 三层沙箱」） | §6 D-5/D-13/D-14；`doc/安全沙箱设计.md:33-41`；`contracts/ws/events.md:76-87` | 低 |
| R10 | **`idempotency_key` 含时间片**，违反上游不变量 #1「键由输入决定」，重放/重试会重复建单，V7 幂等用例（`:474`）可能假通过 | `AGENT-EXECUTION-SPEC.md:272,474`；`ds-superAgent/dsh-superagent-拆解.md:105,240` | **高** |
| R11 | Mandate 实时撤销会留下半成品，偏离 A 层「通知 + 延迟重校验」 | `AGENT-EXECUTION-SPEC.md:169,388`；`dsh-superAgent/dsh-superagent-拆解.md:115-123` | 中高 |
| R12 | V4 队列缺 `seq`/`generation`/`Later`/`quiet` 无法保序与防覆盖；无 Outbox 使 WS 离线事件永久丢失 | `AGENT-EXECUTION-SPEC.md:288-302,139,304`；`dsh-superAgent/dsh-superagent-拆解.md:157-164,220-221,247`；本报告 §4 分支 1/2 | 中高 |
| R13 | 未定义消息所有权（`followupOwners`），多 agent 重复响应未解决；§9.2/§9.3 只做提示词级授权与隔离 | `dsh-superAgent/dsh-superagent-拆解.md:125-135,30,89`；`AGENT-EXECUTION-SPEC.md:410,502-513`；`doc/电子规划/agent-system-audit-2026-11-11.md` §2 #3 | 中 |

---

**V0 结束（含 §6.1 机制来源核对补做）。等待人批准：① 确认基线提交 / 新建分支；② 裁决 §6.2 D-1~D-3 的 L1 冲突；③ 裁决 §6.1 M-1（`idempotency_key` 时间片）/ M-2（实时撤销）的机制来源冲突；④ 确认 V4 受保护文件处理口径。批准后再按波次领取 V1。本报告未修改任何代码，未创建分支，未提交。**
