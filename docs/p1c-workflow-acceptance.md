# P1-C 完整工作流验收（Windows 优先路线图）

> 验收日期：2026-12-22
> 范围：P1-C「完整工作流验收」——按场景逐项给出**后端状态 / UI 状态 / 用户能否理解 / 是否阻塞发布**，并记录本轮可执行证据与未执行缺口。
> 原则：只记录真实执行过的检查；自动化未覆盖或需实机/真实模型环境的项明确标注「待人工验收」，不记为通过。

## 一、本轮自动化证据（2026-12-22 实跑）

| 门禁 | 命令 | 结果 |
|---|---|---|
| 前端类型检查 | `cd frontend; npm run type-check` | 通过（exit 0） |
| 前端测试类型检查 | `cd frontend; npm run type-check:tests` | 通过（exit 0） |
| 前端 Lint | `cd frontend; npm run lint` | 通过（0 error，3 条既有 warning：`react/chat/types.ts`、`utils/voiceStream.ts`） |
| 前端全量测试 | `cd frontend; npx vitest run` | 90 passed / 1 skipped；1100 passed / 1 skipped（含 P3 Composer 拆分用例） |
| 前端生产构建 | `cd frontend; npm run build`（临时 `TEMP/TMP` 指向 `node_modules/.esbuild-tmp`，构建后清理） | 通过（exit 0） |
| Java 单测 | `cd backend-java; mvn -q "-Dtest=ModelConnectionServiceTest,SessionMessageServiceImplTest" test` | 通过（exit 0） |
| 契约检查 | `py scripts/check_contracts.py` | FAIL=0 WARN=16 |
| 本地服务健康 | Java `127.0.0.1:8082/health`、Python `8000/health`、Vite `5175`、Docker `verbot-mysql/verbot-redis` | 保持运行（本轮不关闭 Docker） |

> 说明：本轮未向运行中的本地服务写入任何伪造任务/产出数据；未用脚本伪造任务状态。

## 二、场景验收表

| # | 场景 | 后端状态（真实来源） | UI 状态（真实呈现） | 用户能否理解 | 是否阻塞发布 | 验证方式 / 证据与缺口 |
|---|---|---|---|---|---|---|
| 1 | 新建任务 → 默认工作区 → 计划/确认 → 工具/权限 → 产出/改文件 → 构建 → 完成摘要 → 差异 → 打开产出 | `TaskDetail.status` 由 `created/planning/executing → done/error/cancelled`；步骤 `TaskStep` 含 `tool_used/status/input_params/output_result/verification`；产出 `GET /outputs?task_id`；变更 `GET /tasks/{id}/changes`（snapshot/checkpoint 真实计数与文件明细）；写后校验来自 `verification_result` 事件 / `TaskStep.verification` | 空态（`WorkbenchEmptyState`）→ 会话流（`ConversationPanel`）→ 内联计划卡/工具审批卡 → 执行步骤与工具卡 → 终态 `TaskCompletionSummary`（产出/文件变更审查/验证结果/后续操作）→ `FileChangeReview` 差异可用性判断 → `open-preview`/右栏文件与差异标签 | 是：状态、产出、文件写入状态（已写入/失败/无法确认）、验证（通过/未验证）均分开表达；未验证不显示通过；无证据显示「未验证/无法确认」 | 否（自动化已覆盖；发布前建议 1 次真机全链路冒烟复核） | 自动化：`p1a-completion-summary.spec.ts`（15）、`p1b-file-review.spec.ts`（8）、`p1a-change-overview.spec.ts`（5）、`p3-workbench-structure.spec.ts`（10）、`permission-semantics.spec.ts`、`workspace-native-picker.spec.ts`；**缺口**：本轮未用真实模型账号跑完整在线任务（避免污染运行环境数据），发布前需在 Windows 实机跑 1 次真实任务 |
| 2 | 任务取消 | `POST /tasks/{id}/stop` 后以独立 `GET /tasks/{id}` 确认 `status=cancelled`；`result_summary` 可空 | 停止两瞬间（停止请求已发出 → 已安全停止）；终态摘要标题「任务已取消」+ 诚实兜底说明（「任务已取消，未返回结果摘要」） | 是：区分「请求已发出」与「服务端确认已取消」；取消不伪装成成功 | 否 | 自动化：`p1a-completion-summary.spec.ts` 取消终态用例；既有停止/取消相关组件测试通过 |
| 3 | 工具失败 / 任务失败 | 失败步骤 `status=error/failed` 原样返回；任务 `status=error/failed` 时 `error_message` 为根因；`budget_exceeded` 为独立布尔字段 | 会话流外露失败步骤与错误根因（不折叠进思考链）；`TaskFailureNotice` 失败指引；终态摘要「任务失败」/「任务失败 · 预算已用尽」；失败检查显示失败 | 是：失败原因直接展示，不把工具成功/步骤完成当任务成功 | 否 | 自动化：`p1a-completion-summary.spec.ts` 失败终态/工具失败用例、`task-failure-notice.spec.ts`（5）、`p3-workbench-structure.spec.ts` 失败终态投影 |
| 4 | WebSocket 断线恢复 | WS 重连与事件重放（`seq`/`before_id`）；事件 Trace 降级不阻断执行 | 重连后拉真实状态补齐；Trace 降级时在会话顶部显示全局降级提示并可重试；不伪造进度 | 是：降级原因与「聊天与执行不受影响」明示 | 否（自动化已覆盖；发布前实机冒烟复核） | 自动化：`v2a6-ws-reconnect-live.spec.ts`、`v2a6-ws-ticket.spec.ts`、`v2a3-event-replay.spec.ts`、`wb5-event-trace.spec.ts`；服务端脚本 `scripts/gate_ws_reconnect_e2e.py` 存在，**本轮未对运行服务执行**（缺口，发布前可跑） |
| 5 | 等待输入（waiting_input） | 任务进入 `waiting_input`；续写走 `POST /tasks/{id}/input` 并沿用原任务权限（忽略请求新权限） | 权限只读锁定并提示「当前任务权限运行中不可修改，继续回答沿用原权限」；不渲染终态摘要；澄清卡/计划卡内联展示 | 是：用户明确知道需要补充什么，且权限不会在续写时被偷偷改变 | 否 | 自动化：`permission-semantics.spec.ts` + `SessionMessageServiceImplTest`（waiting_input 忽略请求权限）+ `p1a-completion-summary.spec.ts`（非终态不生成摘要）+ `se6f-clarify-card.spec.ts` |
| 6 | 上下文预算 | `token_budget`/`tokens_used`/`budget_exceeded` 直接读任务字段；`POST /sessions/{id}/compact` 压缩上下文 | 输入条上下文设置滑杆（Agent 级、下一轮生效）；预算耗尽任务标题明确；会话压缩按钮与自动压缩接管提示 | 是：预算与压缩状态均为真实字段/接口结果 | 否 | 自动化：`agent-context-budget.spec.ts`、`p1a-completion-summary.spec.ts` 预算耗尽用例 |
| 7 | 运行中排队 | 队列项在入队时固化非危险权限快照（`read_only/workspace_write/auto`）；`danger_full_access` 不入队、不继承 | 队列条逐项显示固化的权限标签；完全访问任务下排队提示「完全访问不随队列继承」；排队项可撤回/恢复 | 是：用户知道排队消息会用什么权限执行，危险权限不会被静默继承 | 否 | 自动化：`permission-semantics.spec.ts`（快照/降级/round-trip）、`se7f-message-queue.spec.ts`、`se7f-queue-bar.spec.ts` |
| 8 | 深色 / 浅色主题 | 无后端状态 | 主题令牌（Obsidian / Porcelain）驱动状态色、品牌紫、边框与输入面；状态标签统一取 `status_meta` | 是：双主题下状态点/标签语义一致 | 否（发布前人工过目 1 次） | 代码/令牌检查：`frontend/src/styles/theme.css` 双主题令牌；**缺口**：无自动化视觉回归，发布前实机切换深浅主题检查关键页面 |
| 9 | 窄窗（<1320 右栏抽屉 / <768 侧栏抽屉） | 无后端状态 | 右栏在窄屏转抽屉、左侧栏由 `AppLayout` 转抽屉；会话流与输入条保持可用 | 是：窄屏仍可完成主流程 | 否（发布前实机过目） | 自动化：`se5-task-card.spec.ts`、`se5-wiring.spec.ts` 等相关用例；**缺口**：未做 768/1320 像素级截图验收，发布前实机确认 |
| 10 | Windows 桌面壳（Tauri 2） | 与浏览器同后端契约；工作区选择走原生目录选择器 `pick_directory_native` → `POST /workspaces/resolve`；桌面打开目录走 `desktop_open_in_explorer` | 桌面端原生文件夹选择器；失败明确报错不回退容器目录树；打开产出/目录使用系统能力 | 是：错误提示与浏览器降级路径明确 | **是（发布前必须实机验收安装包）** | 自动化：`k2-tauri-desktop.spec.ts`、`workspace-native-picker.spec.ts`、`p2-03-tauri-deeplink.spec.ts`；**缺口**：本轮未构建/安装 Windows 安装包并实机走完整流程（证书/更新源等发布配置见 `p4-release-readiness.md`） |

## 三、结论

1. **代码与自动化门禁**：P0/P1-A/P1-B/P2-A/P2-B/P3 相关前端、Java 单测、契约检查均通过（见第一节实跑记录）。
2. **发布阻塞项**：仅剩「Windows 安装包 + 真实模型完整任务 + 双主题/窄窗」的实机验收（场景 1/8/9/10 的缺口），均为发布前人工验收项，不涉及未完成的业务契约。
3. **后续动作**：按 `docs/p4-release-readiness.md` 的发布门槛清单逐项勾选；实机验收后在本表补填证据（截图/任务 ID/日志位置），再执行正式发版。
