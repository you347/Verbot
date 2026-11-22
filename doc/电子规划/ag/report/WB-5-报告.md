# WB-5 报告 · 工作台事件 Trace UI v1（工具 / 权限 / 校验 / 子 Agent 下钻）

> 卡面：`doc/电子规划/ag/cards/WB-5-TRACE-UI.md`
> 已签口径：W-D9（`AG-WaveB2-派发说明.md` §3/§5）
> 工作区：`C:/Users/Lenovo/Desktop/Verbot-worktrees/wb5`（分支 `feat/wb5-trace-ui`，基线 `94c4155`）
> 日期：2026-11-22
> 状态：**代码 + 测试 + 源码门禁已交付；未 commit/stage；未重启服务、未起真壳、未改后端/契约/WS。**
> 真实性边界：WB-3c/3d 未合并、Java 未重启，当前无真实事件 API/真实事件数据；本卡按已签契约 + **fixture** 实现与验证，**V-1/V-2/V-4 的 E2E 与截图未实测，待 G-B2**。

---

## 0. 结论摘要

1. 新增 `frontend/src/api/events.ts`：按 WB-3c OpenAPI 封装
   `GET /api/v1/tasks/{task_id}/events`、`GET /api/v1/sessions/{session_id}/events`，支持
   `after/limit/types`；沿用 `{code,message,data}` 信封；结构异常抛错（由 UI 降级），空结果可见。
2. 新增 `frontend/src/stores/eventTrace.ts`：纯 reducer（游标/去重/分页/降级）+ 纯投影
   （步骤/工具/权限/校验/checkpoint/完成判定/错误/通用卡）+ Pinia 按 task 分桶 store；
   `event_id` 去重（null 时回退 `stream_id+seq`）、任务切换重置、加载更多、失败降级冷却。
3. 右栏 `TaskTrackerPanel.vue` 新增「事件 Trace」时间线：工具卡复用 `ToolCallCard`（参数/结果/耗时
   只取关联的真实 `TaskStep` 或事件 `duration_ms`，缺失只渲染骨架）；权限/校验/checkpoint/完成/
   错误/未知事件均有卡；完成后自动折叠、失败/拒绝/未验证保持展开；支持 cursor「加载更多」与刷新。
4. `MultiAgentPanel.vue` 保留 `parent_task_id` 父分组/状态，新增每行「查看 Trace」：选中 worker 后按其
   `task_id` 加载事件并内嵌下钻工具 trace（事件带 `agent_id` 时按 worker 过滤）；**不做发消息/停止/Worktree**。
5. `Dashboard.vue` 仅接线：任务切换 `activate/deactivate`；`task_progress`/状态变化触发 cursor 续拉
   （终态 force 收尾）；WS 重连 force 补拉；追踪面板隐藏时也在中栏显示全局降级提示 + 重试。
6. 事件 API 不可用/失败时：保留已加载事件，显示明确降级条（右栏 + 中栏 + worker 内嵌），**回退现有
   WS/TaskStep 时间线，聊天与执行不阻塞**；自动重试冷却 15s，手动「刷新/重试」立即重试。
7. 测试：新增 `frontend/tests/wb5-*.spec.ts` 3 份 43 条全过；`vue-tsc`（src + tests）无错误；
   全量 vitest 456 passed / 1 failed（唯一失败为 `pet-idle-emit` 的 CRLF 环境问题，见 §5.5，与本卡无关）；
   排除该文件后 448 passed。
8. 零 `contracts/**`、`backend-java/**`、`ai-python/**`、`database/**`、`frontend/src/ws/client.ts` 改动；
   未新增依赖、未改 `package.json`/锁文件；未 commit/push。

---

## 1. 真实性与集成状态（必须先读）

| 项 | 状态 |
|---|---|
| WB-3c Java 端点 | 代码在 `wb3c` worktree，未合并；Java :8082 未重启 → 当前**无真实事件 API** |
| WB-3d Python 事件 | 代码在 `wb3d` worktree，未合并；**无真实 canonical 事件数据** |
| 本卡验证依据 | 已签契约（OpenAPI/W-D8）+ WB-3d payload 约定 + **手工 fixture**（测试内已标注） |
| 真实 task_id / 事件条数 / 截图 / V-1 / V-2 / V-4 | **未实测**，留 G-B2（见 §7） |
| 服务/真壳 | **未重启/kill Java/Vite、未起真壳、未连接真实事件写入** |
| 视觉验收 | 未做；本卡只做最小接线，不做视觉大重构 |

> fixture 只用于 reducer/投影/adapter 单测，**不冒充真后端**；报告与测试注释均标明 FIXTURE。

---

## 2. 实现

### 2.1 `frontend/src/api/events.ts`（新，204 行）

- 类型：`EventItem`（event_id/stream_id/seq/type/actor/task_id/session_id/run_id/agent_id/
  correlation_id/occurred_at/payload）、`EventPageData { events, next_cursor }`。
- 端点：
  - `listTaskEvents(task_id, query, options)` → `GET /api/v1/tasks/{id}/events`
  - `listSessionEvents(session_id, query, options)` → `GET /api/v1/sessions/{id}/events`
- 参数：`build_event_query()` 只带非空 `after`；`limit` 夹到 1..500；`types` 去空白/去重/逗号拼接。
- 信封：由 `api/request.ts` 统一拆包 `{code,message,data}`；事件请求默认 `silent: true`，避免降级路径弹全局错误。
- 错误/空态：
  - `data.events` 缺失/非数组、事件项不是对象 → 抛错（接口异常，UI 显示降级，不静默成空）；
  - 空页面 `{events:[],next_cursor:null}` 正常返回；
  - 未知/缺失 `type` 保留为 `unknown`（不丢事件）；payload 字符串（后端解析失败降级形态）保留。
- **不新增 WS**；session 端点已提供但 v1 UI 的主任务/worker 均按 task 端点加载（session 级 trace 留后续）。

### 2.2 `frontend/src/stores/eventTrace.ts`（新，1093 行）

#### 纯 reducer / 游标（可单测，不依赖 Pinia）

- `event_key()`：优先 `event_id`；运营事件 `event_id=null` 时回退 `stream_id + seq`。
- `merge_events()`：追加 + 去重，不改入参。
- `cursor_of_event()`：按 W-D8 文档口径 `base64url(stream_id + ":" + seq)` 合成尾游标；
  仅在服务端 `next_cursor=null` 后再刷新时使用；若服务端拒绝（400/40001）自动回退从头拉一页并 merge 去重。
- `next_request_cursor()`：优先 `next_cursor`；末页用最后一条已知事件合成尾游标（事件只追加，不漏页）。
- `apply_event_page()`：追加、推进 cursor、维护 `has_more/loaded_once`、清空降级。
- `apply_event_error()`：保留已加载事件与 cursor，置 `degraded/error/retry_at`，不阻塞聊天。
- `should_skip_request()`：loading 跳过；降级冷却内跳过自动请求；`force` 永远放行。
- 请求代际（`request_generation`）：任务切换/重置时递增，迟到响应按代际丢弃（Pinia 会把写入对象包成
  proxy，不能用对象身份判等）。

#### Pinia store

- `state_of(task_id)`：按 task 分桶读取，主任务与 worker 下钻互不覆盖。
- `load/load_more/refresh`：默认 `after=cursor` 续拉；`load_more` 仅在 `has_more` 时请求；`refresh` 忽略冷却。
- `activate(task_id)`：Dashboard 选中任务时切换；**删除旧任务事件流（切换重置）**并加载新任务。
- `deactivate()`：新建会话/空态清空当前任务事件流。
- 降级冷却：`TRACE_RETRY_COOLDOWN_MS = 15_000`，避免事件 API 不可用时被 WS 触发打成请求风暴；
  错误文案对 404/400/401 给出稳定中文提示（`describe_event_error`）。

#### 事件 → 时间线投影 `project_trace(events, steps)`

| 事件 | 卡片 | 规则 |
|---|---|---|
| `tool_call_started` / `tool_call_blocked` / `tool_result_recorded` | 工具卡（合并） | 按 `tool_call_id`（缺失按 `step_order+tool`）合并；拦截优先；关联 TaskStep 取参数/结果/耗时；状态以真实 step 为准（blocked/失败优先） |
| `task_step_started` / `task_step_finished` | 步骤卡（合并） | 按 `step_order`；状态/耗时取事件或 TaskStep |
| `permission_requested` / `permission_decided` | 权限卡（合并） | 按 `request_id`；allow_once/allow_task→允许、deny→拒绝、timeout→超时（按拒绝）；风险/request_id 外露 |
| `verification_result` | 校验卡 | verified/failed/unverified/skipped 徽标；failed/unverified 需注意 |
| `checkpoint_saved` / `checkpoint_resumed` | checkpoint 卡 | 已保存（interrupted→等待恢复）/已恢复（resume_kind） |
| `completion_decided` | 完成判定卡 | completed=false 外露「未完成」+ blockers |
| `error_raised` | 错误卡 | phase/error_code/error_class/message_chars/message_sha256，不含正文 |
| clarify/steer/run 生命周期等 | 通用卡 | 友好标签 + payload 顶层引用；`rejected/dropped/degraded` 标记需注意 |
| 未知类型 | 通用卡 | 保留原 `type` + 「未识别事件类型（原始事件已保留）」 |

- **真实耗时**：只取事件 `payload.duration_ms` 或关联 `TaskStep.duration_ms`；缺失为 `null`（不显示/骨架），
  **不使用定时器/时间差造耗时**。
- **不造步骤/不造事件**：投影只消费 API 事件与已有 TaskStep；空就是空。
- 展示排序：按 `occurred_at`（缺失保持接口顺序并置后）；仅展示，不作为审计顺序（契约不承诺跨 stream 全序）。
- 敏感字段防御：通用卡引用过滤 `secret/password/token/api_key/authorization/command/content` 等键，
  值截断 64 字符；不展开嵌套对象；错误只显示长度/hash。

### 2.3 `TaskTrackerPanel.vue`（右栏事件时间线）

- 新增「事件 Trace」分区（`data-wb5-trace`）：
  - 来源提示（canonical 事件 · `/tasks/{id}/events`）、刷新、加载更多（`data-wb5` 语义）；
  - 工具事件 → 复用 `ToolCallCard`（参数/结果来自关联 `item.step`；缺失只骨架；失败结果不折叠）；
  - 其他事件 → 紧凑 `trace-card`（状态点/徽标/真实耗时/时间/引用）；
  - **完成折叠**：任务终态且无「需注意」事件时自动收起；失败/拒绝/未验证保持展开；
    用户手动点过后不再自动切换（与思考链同一规则）。
- **降级**：`data-wb5-degraded` 明确显示「事件接口不可用，已降级…已回退到 WebSocket / 任务步骤
  时间线…聊天不阻塞」；已加载事件继续展示（不是失败即清空）。
- 滚动：不调用 `scrollIntoView`/不改 `scrollTop`，续拉只在底部追加，用户滚动位置不被抢。

### 2.4 `MultiAgentPanel.vue`（worker 子 trace 下钻）

- 保留原有 `parent_task_id` 分组、父任务状态/汇总进度/worker 状态与刷新节奏。
- worker 表新增「Trace」列：选中后按其 `task_id` 调 `event_trace.load(task_id)`，在父分组下内嵌
  `data-wb5-worker-trace` 面板：工具卡（复用 `ToolCallCard`）+ 权限/校验/checkpoint/错误等紧凑行。
- 事件带 `agent_id` 时按 worker 的 `agent_id` 过滤（无归属事件保留，不丢证据）；支持刷新/加载更多；
  降级时显示 `data-wb5-worker-degraded`，并说明以任务步骤/实时状态为准、聊天不受影响。
- WS 重连成功时，已展开的 worker trace 会 force 续拉一次。
- **无发消息/停止/审批/Worktree 入口**（W-D9）。

### 2.5 `Dashboard.vue`（仅接线，79 行）

- 引入 `useEventTraceStore`：
  - `watch(selected_task_id)`：null → `deactivate()`；切换 → `activate(id)`（重置旧任务事件流 + 加载）。
  - 监听 `task_progress.task_id/step_order` 与当前任务 `status`：只作为「触发刷新」；终态时
    `load(active,{force:true})` 拉收尾事件。
  - 监听 `agent_store.realtime_connected`：重连成功 force 续拉（忽略降级冷却）。
  - 中栏新增全局降级条（`data-wb5-degraded-global`）+「重试」：追踪面板隐藏/窄屏抽屉关闭时也能看到；
    不改变 Composer/发送路径。
- 未改 `ConversationPanel.vue`、`ComposerBar.vue`、`ws/client.ts`、`stores/session.ts`、`Agents.vue`。

### 2.6 为什么事件时间线在右栏/worker 内嵌，而不是直接改中栏 ThinkingChain

- 本卡白名单**不含 `ConversationPanel.vue`**（中栏唯一渲染 `ThinkingChain/ToolCallCard` 的父组件），
  因此无法把事件投影直接作为 `ThinkingChain` 的输入而不改父组件。
- 本卡选择：保持中栏 `ThinkingChain` 的 WS/TaskStep 行为**原样作为回退路径**，把事件时间线作为
  右栏同级证据面（+ worker 内嵌下钻）；两者共用同一 store/投影，刷新/去重/降级口径一致。
- 若 G-B2 要求事件卡进入中栏 ThinkingChain，需要主控批准扩展 `ConversationPanel.vue` 白名单（本卡未擅自改）。

---

## 3. 降级 / 回退说明

1. 事件 API 404/401/400/网络异常 → store `degraded=true`，保留已加载事件与 cursor；UI 显示明确降级条
   （右栏 / 中栏全局 / worker 内嵌），文案说明「已回退到 WebSocket / 任务步骤，聊天与执行不受影响」。
2. 自动刷新冷却 15s；「刷新 / 重试」按钮 `force` 立即重试；WS 重连也 force 一次。
3. 事件请求全部异步、`silent:true`；不 await 在聊天提交路径上，**不阻塞聊天**；不弹全局错误 toast。
4. 未改变任何现有 WS/TaskStep/任务状态逻辑；`ConversationPanel` 继续按 TaskStep 渲染思考链/工具卡。

---

## 4. 测试（原始输出来源与边界）

### 4.1 命令与结果

工作目录：`C:/Users/Lenovo/Desktop/Verbot-worktrees/wb5/frontend`
Node/npm：`node v26.13.0` / `D:/Nodejs/npm.cmd 11.20.0`（按卡要求使用 npm.cmd）。

```text
$ D:/Nodejs/npm.cmd run type-check
> vue-tsc --noEmit
（无输出错误，退出码 0）

$ D:/Nodejs/npm.cmd run type-check:tests
> vue-tsc --noEmit -p tsconfig.test.json
（无输出错误，退出码 0）

$ D:/Nodejs/npm.cmd run test:run -- tests/wb5-events-api.spec.ts tests/wb5-event-trace.spec.ts tests/wb5-wiring.spec.ts
 ✓ tests/wb5-wiring.spec.ts (14 tests) 5ms
 ✓ tests/wb5-events-api.spec.ts (9 tests) 9ms
 ✓ tests/wb5-event-trace.spec.ts (20 tests) 18ms
 Test Files  3 passed (3)
      Tests  43 passed (43)
```

全量（现有 test/source gate 一起跑）：

```text
$ D:/Nodejs/npm.cmd run test:run
 Test Files  1 failed | 25 passed (26)
      Tests  1 failed | 456 passed (457)

FAIL tests/pet-idle-emit.spec.ts > PET-24 · 待机周期上报间隔 > 周期注册在 setup_observer() + 首次 schedule_emit() 之后（挂载顺序）
AssertionError: expected -1 to be greater than -1
```

排除该文件：

```text
$ D:/Nodejs/npm.cmd run test:run -- --exclude "tests/pet-idle-emit.spec.ts"
 Test Files  25 passed (25)
      Tests  448 passed (448)
```

### 4.2 关于 `pet-idle-emit` 唯一失败（环境问题，与本卡无关）

- `frontend/src/views/PetWindow.vue` 在 `git status` 中**未修改**；`git diff --stat` 为空。
- 该 worktree 检出的文件为 CRLF（`git ls-files --eol` → `i/lf w/crlf`，`core.autocrlf=true`），
  而该门禁用 `SOURCE.indexOf('setup_observer()\n  schedule_emit()')`（硬编码 LF）定位：
  - 原始内容：`raw_crlf=true raw_index=-1`
  - 归一化 CRLF→LF 后：`lf_index=16404`（断言可命中）
- 结论：这是 check-out 行尾环境导致的既有源码门禁失败，不是 WB-5 代码回归；未改该文件（不在白名单）。

### 4.3 新增用例覆盖

- `wb5-events-api.spec.ts`（9）：参数构造（after/limit/types 夹取/去重）、空页、结构异常抛错、
  未知 type/字符串 payload 保留、task/session 端点路径编码、`silent:true`、异常不静默成空。
- `wb5-event-trace.spec.ts`（20）：event_id/stream+seq 去重；WB-3c 报告 cursor 向量对拍；
  末页尾游标；apply page/error；冷却；工具+TaskStep 关联（参数/结果/真实耗时）、缺 TaskStep 骨架、
  blocked 优先、权限 allow/deny/timeout/未决定、校验四态、checkpoint、完成判定、error_raised、
  未知类型、敏感键过滤、agent 过滤；store cursor 续拉/去重/任务切换重置/降级/迟到响应。
- `wb5-wiring.spec.ts`（14）：API 只读/无 WS、store 游标/投影、右栏 Trace/折叠/降级/加载更多/无假定时器、
  MultiAgent worker 下钻/降级/无发消息/停止/Worktree、Dashboard 接线/全局降级/不改 WS 客户端。

> 所有用例内的事件对象均为 **FIXTURE**；HTTP adapter 用例用 `vi.spyOn(http,'get')` 桩掉网络；
> store 用例用 `vi.mock('@/api/events')` 桩掉 adapter。**不是真实后端/真实任务证据。**

---

## 5. 文件清单 / 白名单 / git 证据

### 5.1 新增（均在白名单）

| 文件 | 行数 | 说明 |
|---|---:|---|
| `frontend/src/api/events.ts` | 204 | 事件只读 API client + 参数/响应 adapter |
| `frontend/src/stores/eventTrace.ts` | 1093 | 纯 reducer + 投影 + Pinia cursor store |
| `frontend/tests/wb5-events-api.spec.ts` | 138 | API adapter 单测（FIXTURE） |
| `frontend/tests/wb5-event-trace.spec.ts` | 518 | reducer/投影/store 单测（FIXTURE） |
| `frontend/tests/wb5-wiring.spec.ts` | 151 | 组件/接线源码门禁 |
| `doc/电子规划/ag/report/WB-5-报告.md` | 本文件 | 交付报告 |

### 5.2 修改（均在白名单）

| 文件 | diff | 说明 |
|---|---:|---|
| `frontend/src/components/workbench/TaskTrackerPanel.vue` | +418 / −2 | 事件 Trace 时间线/折叠/降级/加载更多 |
| `frontend/src/components/MultiAgentPanel.vue` | +309 / −1 | worker 子 trace 下钻/降级/重连续拉 |
| `frontend/src/views/Dashboard.vue` | +79 / −0 | 切换/续拉/重连接线 + 全局降级提示 |

### 5.3 `git status --short`（交付时）

```text
 M frontend/src/components/MultiAgentPanel.vue
 M frontend/src/components/workbench/TaskTrackerPanel.vue
 M frontend/src/views/Dashboard.vue
?? frontend/src/api/events.ts
?? frontend/src/stores/eventTrace.ts
?? frontend/tests/wb5-event-trace.spec.ts
?? frontend/tests/wb5-events-api.spec.ts
?? frontend/tests/wb5-wiring.spec.ts
?? doc/电子规划/ag/report/WB-5-报告.md
```

### 5.4 禁止项核查

- 未改 `contracts/**`、`backend-java/**`、`ai-python/**`、`database/**`；
- 未改 `frontend/src/ws/client.ts`、`ComposerBar.vue`、`ConversationPanel.vue`、`stores/session.ts`、
  `views/Agents.vue`、`PET/语音链`；
- 未新增依赖、未改 `package.json`/锁文件；未 commit/push/stash/checkout/reset/clean；
- 未读/回显 `.env`/token/密钥；未重启/停服务、未起真壳。
- 环境说明：worktree 的 `frontend/node_modules` 原本不存在；为运行现成 npm scripts，创建了指向主检出
  `frontend/node_modules` 的 junction（仅工具链，未改依赖/锁文件，git 不可见、不在 diff 内）。

---

## 6. 已知限制 / 风险

1. 事件 API 的真实 HTTP 行为（JWT/404/400/游标）未实测；`silent:true` + 降级路径按契约/单元测试实现。
2. 末页「合成尾游标」依赖 W-D8 文档口径；若服务端改为完全 opaque 且编码变化，store 已有 400 回退从头拉取，
   但该回退未在真服务验证。
3. 事件跨 stream 仅按 `occurred_at` 展示排序，不作为审计顺序；同一 step_order 跨重试/run 可能合并为一张卡
   （按卡面「按 step_order/tool_call_id 分组」），真实数据待 G-B2 观察。
4. 工具参数/结果只有在存在 `tool_call_*` 事件并关联到 TaskStep 时展示；只有 Java step 事件的历史任务
   降级为步骤卡（不造参数）。
5. 右栏 Trace 首屏 100 条（契约默认），更多需「加载更多」；未做虚拟滚动/自动滚底（尊重滚动位置）。
6. 中栏 ThinkingChain 仍由 WS/TaskStep 驱动（见 §2.6）；事件卡进入中栏需扩展白名单。

---

## 7. 未实测项 / 待 G-B2（不得当已通过）

| 卡面 V | 状态 | 待办 |
|---|---|---|
| V-1 真实任务事件逐条渲染、工具参数/结果/状态与 API 一致 | **未实测（无真实 API/任务）** | G-B2 重启 Java 后用真实 task_id 对照接口/截图 |
| V-2 权限 allow/deny、verification failed/unverified、checkpoint saved/resumed 可见 | **未实测（fixture 已覆盖状态映射）** | 真实事件样本 + 截图 |
| V-3 分页 cursor 无重复/漏页、刷新/切换去重、滚动保持 | reducer/store vitest 已过；**手工滚动未实测** | G-B2 手工 + 真接口分页 |
| V-4 worker 下钻工具 trace、父分组/状态不回归 | **未实测（无真实 worker 事件）** | 真后端 supervise + 截图 |
| V-5 失败展开/完成折叠/真实耗时、无假计时器 | 源码门禁 + vitest 已过；真实 UI 未截图 | G-B2 视觉/DOM 复核 |
| V-6 事件 API 不可用回退旧行为、提示可见、不阻塞聊天 | 代码路径 + 门禁已实现；**未做停服/故障注入实测** | G-B2 停服前测试 |
| V-7 零后端/契约/WS diff、不影响 SE-5/6/7 | `git status` 仅白名单；全量回归见 §4 | G-B2 复核 |

其他未实测：
- 真实 `GET /tasks/{id}/events` 的 401/404/400 响应体与 `silent` 降级文案；
- WB-3d `permission_decided.timeout`、`verification_result.unverified`、`checkpoint interrupted` 的真实 payload；
- `agent_id` 过滤在真实 worker 事件上的效果（当前任务端点已按 task_id 过滤，过滤为防御性）；
- 真机滚动位置保持、窄屏抽屉/隐藏追踪面板下的全局降级条布局；
- HTTP 400「合成尾游标被拒 → 从头拉取」回退路径（仅单测模拟）。

---

## 8. 停手检查

- 未需要新 WS/契约/后端接口；未改后端、DB、contracts、WS；
- 未需要重启服务/起真壳；未把 mock/fixture 当真实后端验收；
- 未与 AG-FE-CORE 未合并改动冲突（本 worktree 开工干净，修改仅白名单文件）；
- 无真实 API 时仍保持明确降级与回退，未阻塞聊天；
- **未 commit / 未 push / 未 stage。**