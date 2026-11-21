# SE-G3 集成报告 · Wave3 四卡接线 + 门禁 + 真壳前端检查

- 依据：`SE-派发说明.md` §4 G3；四卡报告 G3 规格（SE-6F §5、SE-7F §5、SE-6B §5、SE-7B §4）
- 日期：2026-11-21；基线 HEAD：`d55f7dd`（Wave2 已提交）；Wave3 四卡交付 + 本报告均**未 commit**
- 结论：**代码级集成完成、门禁全绿**；真后端联合 E2E **未跑**（需重启 Python/Java + API Key 恢复 + 澄清判据决策），不冒充

## 0. 结论速览

| 判据 | 结果 | 证据 |
|---|---|---|
| 四卡交付齐备 | 通过 | SE-6F/6B/7F/7B 各自报告 + 全部白名单文件（§6） |
| 共享文件集成（主控 G3） | 完成 | Dashboard / ConversationPanel / orchestrator / internal 路由（§1） |
| 前端门禁 | **通过** | 23 files / 412 tests；SRC_EXIT=0；TESTS_EXIT=0 |
| Python 门禁 | **通过** | 1058 passed / 33 skipped（与 7B 基线一致，0 failed） |
| Java 门禁 | **通过** | MVN_EXIT=0；surefire 433 tests / 0 failures / 0 errors / 0 skipped |
| 真壳前端增量检查 | **通过** | u=c=r=11、队列空态槽高 0、0 console error、无 overlay（§4） |
| 真后端联合 E2E | **通过（含 3 项披露）** | Key 修复后真实任务跑通、12 轮 append 身份、outbox 零位移、steer pending→APPLIED（§7） |

## 1. 集成改动（主控 G3，按卡内规格）

### 1.1 Python

| 文件 | 改动 |
|---|---|
| `ai-python/app/schemas/internal.py` | 新增 `TaskClarifyRequest` / `TaskSteerRequest`（snake_case，D58） |
| `ai-python/app/routers/internal.py` | 新增 `POST /tasks/{id}/clarify`、`POST /tasks/{id}/steer`；clarify 续跑注入 `ClarifyDeps(schedule_resume=orchestrator.schedule_clarify_resume)`（6B §5.4 方案 A） |
| `ai-python/app/core/orchestrator.py` | ① `clarify_node` 入图：classify→（plan→）clarify→（plan?await_confirmation:execute），`TaskGraphState` 增 11 个 clarify 键；② clarify interrupt 识别（`resumeToken`+`status`）与 `TaskRunContext.waiting_clarify` 保活；③ `_resume_task_graph` 支持 clarify 再挂起与「clarify 后落到计划确认」（`_park_for_plan_confirmation` 抽取共用）；④ `resume_task_graph_for_clarify` / `schedule_clarify_resume`（mandate 守卫 + run 心跳）；⑤ steer：`submit_task`/`_resume_task_graph` `ensure_run`、ReAct turn 边界 `inject_at_boundary` + `consume_replan_hint`、LLM 调用与工具 handler 包 `critical_section`、5 个 run 释放点 `end_run`（幂等） |

### 1.2 前端

| 文件 | 改动 |
|---|---|
| `frontend/src/views/Dashboard.vue` | ① ClarifyCard 挂 `#task-clarify` 插槽；② `metadata.clarify` 回放入 clarify slice + 作废态 `supersedeClarify`；③ QueueBar 挂载（去 `aria-hidden`）；④ 运行中 `handle_submit` 改为 `enqueue_outbox`，40001 竞态兜底入队；⑤ 撤回/ flush / composer 键盘 / run 结束降级 / steered APPLIED 感知；⑥ 移除主 ComposerBar 的 `:send_blocked`；⑦ hint 文案改「发送将加入队列」 |
| `frontend/src/components/workbench/ConversationPanel.vue` | clarify 取该任务**最新**一条（去掉 `!map.has`）；steered user 气泡渲染 `data-se-steered-badge`（「已插话·第N步」） |
| `frontend/tests/se5-wiring.spec.ts` | 3 条断言随 G3 更新：发送锁已由 SE-7F 解锁；Wave3 组件已挂载 |
| `frontend/tests/se-g3-wiring.spec.ts` | **新增** 11 例源码门禁（Dashboard/Panel/Python 路由/orchestrator 接线） |
| `frontend/src/components.d.ts` | Vite 自动注册 ClarifyCard/QueueBar（非手改） |

## 2. 设计裁决（主控）

1. **澄清判据默认 = 空数组**：`clarify_criteria: []` → `clarify_node` 直通（零行为变化、零卡）。理由：6B 卡明确「业务判据由主控/用户裁决」；判据一旦启用即会改变所有任务的交互。启用与否待用户裁决（§5-3）。
2. **clarify 续跑走方案 A**（复用 `_assert_mandate_active` + `_start_run_heartbeat_for`），不采用无心跳的最小实现；plan 模式下「澄清后再确认」两个挂起点各自保活。
3. **steer 仅 ReAct turn 边界注入**（`_call_llm_for_reply` 循环顶、两次 `ainvoke` 之间）；LLM 生成与工具执行包临界区，受理回 `pending`，离开边界才 APPLIED。
4. **多 worker 会话粘性不扩**：steer 缓冲为进程态（与 `_running_tasks` 同生命周期）+ Redis 幂等/计数；D51 默认镜像关闭，多进程插话不在支持范围（与 SE-7B §7 一致）。

## 3. 门禁原始输出（2026-11-21 现采）

```
$ cd frontend && npm.cmd run test:run
 Test Files  23 passed (23)
      Tests  412 passed (412)
TEST_EXIT=0

$ npm.cmd run type-check          -> SRC_EXIT=0
$ npm.cmd run type-check:tests    -> TESTS_EXIT=0

$ cd ai-python && py -3.14 -m pytest -q
 1058 passed, 33 skipped, 21 warnings in 37.68s
PY_EXIT=0
（中途一次 -x 命中既有已知 flake tests/test_wake.py::test_streaming_loop_can_wake_twice_in_one_asr_session；
  按纪律不修、复跑全绿。首次全量曾以 exit 139 崩溃于 effects.py 段（SE-6B 已披露的并发环境抖动），
  修复 1 个真实缺陷后串行复跑全绿。）

$ cd backend-java && "D:/apache-maven-3.9.16/bin/mvn.cmd" -q test
MVN_EXIT=0；surefire 汇总：tests 433 / failures 0 / errors 0 / skipped 0
```

G3 集成期间修复的真实缺陷：`_first_interrupt_value` 未兼容测试桩的布尔 `__interrupt__`（`TypeError: 'bool' object is not subscriptable`）→ 已兼容 list/tuple/单对象/布尔。

## 4. 真壳前端增量检查（Tauri WebView2，CDP :9222，会话 3bf293d1）

冷导航 + 交互后实测：

```
userBubbles=11  taskCards=11  rounds=11
clarifyCards=0  steeredBadges=0        （数据中无 clarify/steered，符合预期）
queueSlot: {h:0, children:0}  queueBar=false   （空队列不渲染 → composer/chat 零位移）
stream: {scrollHeight:2159, clientHeight:584}
outlineCollapsed=true
protocolEvents=[]  hookErrs=[]  overlay=false
```

结论：Wave3 接线未破坏 Wave2 的 11 轮单页渲染；空队列的 `height:0` 槽位满足零位移结构前提；无控制台错误。
**队列非空时的零位移 delta 与真机 fps 属真后端 E2E**（需要运行中任务），本报告不冒充。

## 5. 未闭合项 / 待用户裁决

1. ~~API Key 恢复~~ → **已收口**（用户新建行 `id=10` 并改绑 agent 1；50001 消失，见 §7）。
2. ~~重启授权~~ → **已收口**（用户授权，Python/Java 已重启；新路由 `/clarify` `/steer` 均校验存在，见 §7 环境）。
3. **澄清默认判据（产品裁决·已裁决）**：用户选择**保持默认关闭**（空判据直通，零行为变化）；后续若要启用，需确认最小判据集（如 `workspace_path` 缺失、`output_format` 未指定）与追问上限（卡已实现 ≤3 问 / 2 轮降级）。
4. ~~真后端联合 E2E~~ → **已跑（含披露）**，见 §7；clarify 真机 E2E 因判据关闭未跑（预期）。
5. **SE-8B 提议（后端卡）**：`GET /api/v1/sessions/{id}/snapshot` 合并 messages+tasks，消除 Wave2 的 11 次 `getTask` 扇出（当前按放行方案执行）。
6. **遗留风险（转引各卡，不重复展开）**：SE-6F 报告中 TaskCard 状态 chip 可能显示英文 clarify 状态（G3 未改 TaskCard）；SE-7B 多 worker 需粘性；SE-6B §7 记忆升级判据需真实数据校准。
7. ~~commit / push 需新授权~~ → **已授权**（用户：E2E 绿后直接 commit Wave3+G3；本次仅 commit，不含 push 授权）。

## 6. 文件清单（相对 HEAD d55f7dd）

新增（24）：`ai-python/app/core/{clarify,clarify_evaluator,steer}.py`、`ai-python/tests/test_{clarify,clarify_evaluator,steer}.py`、`backend-java/.../task/{dto/request/{ClarifyResumeRequest,SteerRequest},dto/response/{ClarifyResumeData,SteerResponse},service/{ClarifyPythonClient,HttpClarifyPythonClient,HttpSteerPythonClient,SteerPythonClient,TaskClarifyService,TaskSteerService}}.java`、`backend-java/src/test/.../{TaskClarifyControllerTest,TaskSteerControllerTest,HttpSteerPythonClientTest,TaskClarifyServiceTest,TaskSteerServiceTest}.java`、`frontend/src/{api/{clarify,steer}.ts,components/workbench/{ClarifyCard,QueueBar}.vue,stores/{clarify,messageQueue}.ts,utils/{clarifyResume,steerBridge}.ts,styles/queue.css}`、`frontend/tests/{se-g3-wiring,se6f-clarify-card,se6f-clarify-resume,se7f-message-queue,se7f-queue-bar,se7f-steer-bridge}.spec.ts`、四份卡报告 + 本报告。

修改（8）：`ai-python/app/core/orchestrator.py`、`ai-python/app/routers/internal.py`、`ai-python/app/schemas/internal.py`、`backend-java/.../task/controller/TaskController.java`、`frontend/src/{components.d.ts,components/workbench/ConversationPanel.vue,views/Dashboard.vue,tests/se5-wiring.spec.ts}`。

## 7. 真后端联合 E2E（2026-11-21 14:00–14:15 实测）

**环境**：Python PID 93128（:8000）、Java PID 94984（:8082，`keyFp=f75aa599`）、真壳 WebView2 + 会话 `3bf293d1-…`。
**API Key**：用户按「新建」重建行 `api_keys.id=10`（14:56 前后）并改绑 agent 1；旧 `sk-demo` 行保留未删。真实任务 LLM 调用全部 200，**不再出现 50001「API Key 解密失败」**。

| E2E 项 | 实测 | 结果 |
|---|---|---|
| 解密修复 | 新行绑定时 Java `UPDATE agent_configs`；任务 10714171242/243/244/245/246 均进入 LLM（无 50001）；工具回调 `/callback/tasks/{id}/steps|tool-results` 200 | **通过** |
| 第 12 轮 append 身份 | 追加第 12 轮后 `u=c=r=12`；追加前 11 个 user 节点的 `WeakRef.deref().isConnected` 全部为真（11/11），`data-message-id` 顺序不变 | **通过** |
| 真实任务执行 | 第 13 轮（10714171243，done）：`file_search` + 12×`file_read` 步骤落库，assistant 回复落库；第 14/15/16 轮继续 done/executing | **通过** |
| outbox 入队 | 运行中 Ctrl+Enter → toast「已加入队列（第 N 条）」；队列浮层出现；`slot height=0`、composerTop 643→643、streamTop delta=0 | **通过** |
| run 失败保留 | 任务停止后队列显示「任务已停止，N 条待发送 + 继续发送」；点继续 → 队列项作为下一轮发出，队列清空 | **通过** |
| 刷新恢复 | 刷新后队列项从 IndexedDB 恢复；无运行任务时 ∧ disabled（「当前无运行中任务」） | **通过** |
| steer pending | 点 ∧ → 项 `is-steering` + badge「将在当前步骤后生效」；∧ 变「取消插话」，✎/🗑 disabled | **通过** |
| steer APPLIED | 下一个 ReAct turn 边界注入：时间线出现 steered user 气泡 + badge「已插话·第1步」（同轮内，不新增任务卡）；队列项转 `is-applied`（三按钮禁用） | **通过** |
| 边界语义（负向） | 在「最后一步生成中」提交的插话：无后续边界 → 不注入；run 结束降级 queued（`auto_resend=false`，日志 `degraded_queueIds`）→ 前端按序作为新一轮发出 | **符合设计** |

### 7.1 E2E 中发现并修复的 3 个问题

1. **运行中真源滞后（前端）**：`session_latest`（会话任务列表项）在新建/选中任务后滞后，导致 `QueueBar ∧` 误判「无运行中任务」、发送预检失效（只能靠 40001 兜底）。修：`session_run_status = task_store.current_task?.status ?? session_latest?.status`，`run_active`/`queue_task_id`/`queue_run_status`/run 结束 watcher 全部跟随实时任务。
2. **APPLIED 感知只看最后一条消息（前端）**：steer 的 steered user 消息到达后若同批还有其他消息，队列项滞留在 `steering`。修：改为全量扫描 `messages` 中 `metadata.steered` 的 user 消息 + `seen_steered` 去重。
3. **Python 启动环境（运维）**：本次重启继承了 `NO_PROXY=[::1],::1`，httpx 解析 IPv6 条目崩溃（`invalid literal for int(): ':1]'`），persist 回调 Java 失败。修：`.run/relaunch-ai.ps1` 启动前清洗 `NO_PROXY=localhost,127.0.0.1`（该文件 gitignored，不入库）。

### 7.2 未闭合 / 披露

- **steered APPLIED 消息仅 WS 下发、未落 `conversation_logs`**：刷新后该气泡不回放（队列项仍保留 `injected` 状态）。属 D58「无新 WS 事件/无新列」下的最小实现代价，建议后续卡：APPLIED 同步 Java 回调落库或前端本地持久化渲染。
- **clarify 真机 E2E 未跑**：用户裁决默认判据关闭（空判据直通），属预期；纯函数与节点单测已覆盖。
- **maxSteerPerRun=5 第 6 次拒绝未真机打满**：仅单测覆盖（需长 run 连续 6 次插话）。
- **零位移**：enqueue 瞬间 composer/stream delta=0 已实测；assistant 流式增高期间由 useStreamFollow 负责，未做同帧测量。
## 8. 收尾修复与未闭合项闭环（2026-11-21 第二轮，用户指令「修复问题并完成未闭合项」）

### 8.1 代码修复

| # | 问题 | 修复 |
|---|---|---|
| 1 | steered APPLIED 只走 WS，刷新不回放 | `_persist_steered_messages`：注入后同步回调 Java `/callback/conversations` 落 `conversation_logs`；`request_id` 用 `sha1(client_message_id)[:16]`（**≤36 字符，匹配 `callback_dedup.request_id CHAR(36)`**，同项重放只落一次）；Java `ConversationMetadata` + `contracts/openapi/java-api.yaml` additive 增 `steered / queue_id / at_step`，历史回放可解析 |
| 2 | WS 用 camelCase（queueId/atStep）、历史用 snake_case（queue_id/at_step） | 前端 `normalize_steered_metadata` 统一归一；`steered_badge_text` 双键兼容；Dashboard 全量扫描 + 去重键兼容 snake_case |
| 3 | 澄清挂起时从输入框发消息 → `/input` 400 | `submit_user_input` 增 SE-6B §5.4 守卫：clarify awaiting 且非 plan 确认 → 按「其他补充」`resume_clarify(other_text)`，不再 400 |
| 4 | 续跑后 Java 状态停在 waiting_input → 前端继续走回复分支、outbox/steer 无法接管 | clarify 续跑前回调 `task_status=executing`（复用 active run + 心跳） |
| 5 | 枚举判据自由文本「用表格」映射为「输出 表格」→ enum 校验失败、重复追问 | `normalizeOther` 优先匹配合法 option（兼容字符串与 `{value,label}` 形式），命中即精确补槽 |
| 6 | 澄清 resolved 后卡片状态依赖 POST 成功本地 patch；守卫路径不更新 | clarify_node 解决后下发 resolved 卡（同 cardId 幂等）；Dashboard 在任务 done/error/failed 时自动 resolve 挂起卡、作废终态 supersede |
| 7 | clarify 判据无法按部署启用/停用 | 新增 `CLARIFY_CRITERIA_JSON`（pydantic settings，默认空 = 不启用），`_load_clarify_criteria()` 解析 JSON 数组；**代码默认仍为关闭** |
| 8 | 运行中真源滞后（上轮已修） | 保留：`session_run_status` 取当前任务实时状态；QueueBar/发送预检/run 结束 watcher 全部跟随 |

### 8.2 闭环 E2E（真后端 + 真壳）

| 项 | 实测 |
|---|---|
| steered 落库 | task 10714171274：`conversation_logs.id=17`，`metadata={"at_step":3,"steered":true,"queue_id":"q-c2eda…"}`；**刷新后时间线回放**「已插话·第3步」badge（snake_case 路径） |
| maxSteerPerRun=5 | task 10714171275：连续 6 次 `/steer` → 前 5 `accepted=true`，**第 6 次 `accepted=false, reason=建议新建任务`**；随后 stop 200 |
| 澄清卡渲染 | task 10714171272：`[data-se-clarify] status=awaiting_input`，1 问 `output_format`，选项 表格/列表/其他补充…，任务 `waiting_input` |
| 澄清提交续跑 | 选「表格」→ 提交 → 卡片 `resolved/已确认` → 任务执行（file_search/file_read）→ done；knowledge 层回写 `global_memories.id=6` |
| 会话输入守卫 | clarify awaiting 时输入「输出格式用表格，并在汇总里包含每个文件的行数。」→ 无 400，按其他补充续跑；枚举补槽修复后一次即 resolved |
| 续跑状态回推 | 续跑前 `task_status=executing` 回调 200（状态由 waiting_input 回 executing） |
| 零位移（折叠/展开/删除/撤销/收起） | slot 高恒 0；composerTop 679、streamTop 5999 全程 delta=0；6 条折叠「还有 1 条」↔「收起」；删除 5s undo 恢复原序 |
| 刷新恢复 | 队列项 IndexedDB 持久；历史 steered 消息经 Java DTO 解析后回放 badge |

**会话处置披露**：原验收会话 `3bf293d1…` 在 E2E 间隙被 **soft-delete（is_deleted=1，非本次 E2E 脚本所为，疑似 UI 删除）**；本轮全部 E2E 改用新会话完成，旧证据保留在 §7 与本报告历史段落。

### 8.3 门禁（第二轮收尾现采）

```
py -3.14 -m pytest -q        -> 1065 passed, 33 skipped (EXIT=0)
npm run test:run             -> 23 files / 414 tests passed (EXIT=0)
npm run type-check           -> SRC_EXIT=0
npm run type-check:tests     -> TESTS_EXIT=0
mvn -q test                  -> MVN_EXIT=0；surefire 433 tests / 0 / 0 / 0（Java DTO 改动后已复验）
```

### 8.4 剩余披露

- **澄清默认仍关闭**：`CLARIFY_CRITERIA_JSON` 未设置（当前运行进程为默认空判据）；E2E 使用受控判据临时启用后已恢复默认。
- **contracts 变更**：`java-api.yaml#ConversationMetadata` 新增 3 个可选字段（D52 additive）；按 SE 流程属 L1 变更，建议在下次 AG-ARCH 复核时追认。
- **push 未执行**（需用户显式授权）。

## 9. 通知中心「角标有、列表空」修复（2026-11-21 第三轮）

- **症状**：通知面板显示「暂无通知」，但角标 1 / 底部「1 条未读」。
- **根因**：`_emit_persistent_notify` 只发 WS（+ effect 队列），**从未调用 Java `/callback/notifications`**；
  通知只存在前端 WS 临时列表，面板打开时 `fetchNotifications` 用 REST（DB 为空）覆盖 → 列表空、计数残留。
  次要问题：`build_notification` 返回 WS **信封**（`{type,data:{...}}`），落库需取 `data` 内字段。
- **修复**：notify 成功后回调 Java 落库（信封取 data；`request_id=notify:{task_id}:{sha1(key)[:16]}` ≤36 匹配
  `callback_dedup CHAR(36)`，同 10 分钟桶重放幂等）；落库失败只 WARN，不回滚已送达的 WS。
- **E2E**：任务 10714171277 完成 → `notifications` 落库 `id=2`（task_done / 任务完成）；
  面板显示 1 条 + 角标 1；点「全部已读」→ 角标 0、DB `is_read=1/read_at` 已写。
  证据截图 `.run/notif_fixed2.png`（已清理探针行）。
- **门禁**：pytest 1067 passed / 33 skipped（EXIT=0）；frontend 414 / tsc 双 0 / mvn 433 未再改动。
