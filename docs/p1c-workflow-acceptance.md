# P1-C 完整工作流验收（Windows 优先路线图）

> 验收日期：2026-12-22
> 范围：P1-C「完整工作流验收」——按场景逐项给出**后端状态 / UI 状态 / 用户能否理解 / 是否阻塞对外分发（P4 口径）**，并记录本轮可执行证据与未执行缺口。
> 原则：只记录真实执行过的检查；自动化未覆盖或需实机/真实模型环境的项明确标注「待人工验收」，不记为通过。
> **口径统一（以 `docs/p4-release-readiness.md` 为准）**：真实模型全链路（场景 1）与 Windows 安装包、主题/窄窗、服务恢复等不阻塞代码合入，但**阻塞对外分发**；必须在本文件第四节补齐候选版本实机验收记录后方可发版。**单测数量不作为实机证据**，实机结论必须包含候选版本、任务 ID、截图与预期/实测差异。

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

| # | 场景 | 后端状态（真实来源） | UI 状态（真实呈现） | 用户能否理解 | 是否阻塞对外分发（P4 口径） | 验证方式 / 证据与缺口 |
|---|---|---|---|---|---|---|
| 1 | 新建任务 → 默认工作区 → 计划/确认 → 工具/权限 → 产出/改文件 → 构建 → 完成摘要 → 差异 → 打开产出 | `TaskDetail.status` 由 `created/planning/executing → done/error/cancelled`；步骤 `TaskStep` 含 `tool_used/status/input_params/output_result/verification`；产出 `GET /outputs?task_id`；变更 `GET /tasks/{id}/changes`（snapshot/checkpoint 真实计数与文件明细）；写后校验来自 `verification_result` 事件 / `TaskStep.verification` | 空态（`WorkbenchEmptyState`）→ 会话流（`ConversationPanel`）→ 内联计划卡/工具审批卡 → 执行步骤与工具卡 → 终态 `TaskCompletionSummary`（产出/文件变更审查/验证结果/后续操作）→ `FileChangeReview` 差异可用性判断 → `open-preview`/右栏文件与差异标签 | 是：状态、产出、文件写入状态（已写入/失败/无法确认）、验证（通过/未验证）均分开表达；未验证不显示通过；无证据显示「未验证/无法确认」 | **是（阻塞对外分发；不阻塞代码合入）** | 自动化：`p1a-completion-summary.spec.ts`（15）、`p1b-file-review.spec.ts`（8）、`p1a-change-overview.spec.ts`（5）、`p3-workbench-structure.spec.ts`（15）、`permission-semantics.spec.ts`、`workspace-native-picker.spec.ts`；**缺口**：尚未补候选版本真实模型全链路实机记录（需专用验收工作区、任务 ID、结果卡/差异/产出截图、磁盘对照），见第四节模板 |
| 2 | 任务取消 | `POST /tasks/{id}/stop` 后以独立 `GET /tasks/{id}` 确认 `status=cancelled`；`result_summary` 可空 | 停止两瞬间（停止请求已发出 → 已安全停止）；终态摘要标题「任务已取消」+ 诚实兜底说明（「任务已取消，未返回结果摘要」） | 是：区分「请求已发出」与「服务端确认已取消」；取消不伪装成成功 | 否 | 自动化：`p1a-completion-summary.spec.ts` 取消终态用例；既有停止/取消相关组件测试通过 |
| 3 | 工具失败 / 任务失败 | 失败步骤 `status=error/failed` 原样返回；任务 `status=error/failed` 时 `error_message` 为根因；`budget_exceeded` 为独立布尔字段 | 会话流外露失败步骤与错误根因（不折叠进思考链）；`TaskFailureNotice` 失败指引；终态摘要「任务失败」/「任务失败 · 预算已用尽」；失败检查显示失败 | 是：失败原因直接展示，不把工具成功/步骤完成当任务成功 | 否 | 自动化：`p1a-completion-summary.spec.ts` 失败终态/工具失败用例、`task-failure-notice.spec.ts`（5）、`p3-workbench-structure.spec.ts` 失败终态投影 |
| 4 | WebSocket 断线恢复 | WS 重连与事件重放（`seq`/`before_id`）；事件 Trace 降级不阻断执行 | 重连后拉真实状态补齐；Trace 降级时在会话顶部显示全局降级提示并可重试；不伪造进度 | 是：降级原因与「聊天与执行不受影响」明示 | **是（阻塞对外分发；P4 服务恢复实机验收项）** | 自动化：`v2a6-ws-reconnect-live.spec.ts`、`v2a6-ws-ticket.spec.ts`、`v2a3-event-replay.spec.ts`、`wb5-event-trace.spec.ts`；服务端脚本 `scripts/gate_ws_reconnect_e2e.py` 存在，**尚未在隔离测试环境做断线/受控重启实机验收**（见第四节模板） |
| 5 | 等待输入（waiting_input） | 任务进入 `waiting_input`；续写走 `POST /tasks/{id}/input` 并沿用原任务权限（忽略请求新权限） | 权限只读锁定并提示「当前任务权限运行中不可修改，继续回答沿用原权限」；不渲染终态摘要；澄清卡/计划卡内联展示 | 是：用户明确知道需要补充什么，且权限不会在续写时被偷偷改变 | 否 | 自动化：`permission-semantics.spec.ts` + `SessionMessageServiceImplTest`（waiting_input 忽略请求权限）+ `p1a-completion-summary.spec.ts`（非终态不生成摘要）+ `se6f-clarify-card.spec.ts` |
| 6 | 上下文预算 | `token_budget`/`tokens_used`/`budget_exceeded` 直接读任务字段；`POST /sessions/{id}/compact` 压缩上下文 | 输入条上下文设置滑杆（Agent 级、下一轮生效）；预算耗尽任务标题明确；会话压缩按钮与自动压缩接管提示 | 是：预算与压缩状态均为真实字段/接口结果 | 否 | 自动化：`agent-context-budget.spec.ts`、`p1a-completion-summary.spec.ts` 预算耗尽用例 |
| 7 | 运行中排队 | 队列项在入队时固化非危险权限快照（`read_only/workspace_write/auto`）；`danger_full_access` 不入队、不继承 | 队列条逐项显示固化的权限标签；完全访问任务下排队提示「完全访问不随队列继承」；排队项可撤回/恢复 | 是：用户知道排队消息会用什么权限执行，危险权限不会被静默继承 | 否 | 自动化：`permission-semantics.spec.ts`（快照/降级/round-trip）、`se7f-message-queue.spec.ts`、`se7f-queue-bar.spec.ts` |
| 8 | 深色 / 浅色主题 | 无后端状态 | 主题令牌（Obsidian / Porcelain）驱动状态色、品牌紫、边框与输入面；状态标签统一取 `status_meta` | 是：双主题下状态点/标签语义一致 | **是（阻塞对外分发；P4 主题与窄窗实机验收项）** | 代码/令牌检查：`frontend/src/styles/theme.css` 双主题令牌；**缺口**：无自动化视觉回归，尚未在新任务与完成态分别实机截图验收深浅主题（见第四节模板） |
| 9 | 窄窗（<1320 右栏抽屉 / <768 侧栏抽屉） | 无后端状态 | 右栏在窄屏转抽屉、左侧栏由 `AppLayout` 转抽屉；会话流与输入条保持可用；权限菜单 Teleport 后以视口定位 | 是：窄屏仍可完成主流程 | **是（阻塞对外分发；P4 主题与窄窗实机验收项）** | 自动化：`se5-task-card.spec.ts`、`se5-wiring.spec.ts`、`permission-semantics.spec.ts` 等；**缺口**：尚未在 768px、1320px 断点两侧实机检查输入区、权限菜单（Teleport 定位/Esc/焦点返回）与 diff 抽屉（见第四节模板） |
| 10 | Windows 桌面壳（Tauri 2） | 与浏览器同后端契约；工作区选择走原生目录选择器 `pick_directory_native` → `POST /workspaces/resolve`；桌面打开目录走 `desktop_open_in_explorer` | 桌面端原生文件夹选择器；失败明确报错不回退容器目录树；打开产出/目录使用系统能力 | 是：错误提示与浏览器降级路径明确 | **是（阻塞对外分发；P4 安装包实机验收项）** | 自动化：`k2-tauri-desktop.spec.ts`、`workspace-native-picker.spec.ts`、`p2-03-tauri-deeplink.spec.ts`；`cargo check` 通过；**缺口**：尚未用候选版本安装包在干净 Windows 环境完成独立用户分发验收（见第四节模板与 `p4-release-readiness.md`） |

## 三、口径与结论

1. **口径统一**：以 `docs/p4-release-readiness.md` 为准——**不阻塞代码合入，但阻塞对外分发**。场景 1（真实模型全链路）与 Windows 安装包、主题/窄窗、服务恢复、分发验收均为对外分发阻塞项。
2. **代码与自动化门禁**：P0/P1-A/P1-B/P2-A/P2-B/P3 相关前端、Java 单测、契约检查均通过（见第一节实跑记录）；这些是代码合入门禁，**不能替代**第四节实机证据。
3. **后续动作**：用同一候选版本按第四节模板逐项记录实机验收（候选版本、任务 ID、截图/证据路径、预期/实测差异），全部通过并勾选 P4 清单后再执行正式发版。

## 四、候选版本实机验收记录（待按候选版本填写）

> 每次候选版本发版前复制一份记录；不接受以单测数量替代实机证据。

**候选版本信息**

| 字段 | 内容 |
|---|---|
| 候选版本（git commit / tag） | 待填 |
| 构建产物（安装包路径 / SHA256） | 待填 |
| 验收日期 / 验收人 | 待填 |
| 验收环境（Windows 版本 / 机器 / 缩放） | 待填 |
| 自动更新策略 | 首发不启用自动更新（`createUpdaterArtifacts=false`，未配置公钥/更新源）；手动升级：下载新安装包覆盖安装（见 `p4-release-readiness.md`） |

**逐场景记录**

| # | 场景 | 任务 ID | 预期结果 | 实测结果 | 预期/实测差异 | 结论（通过/失败/条件通过） | 截图 / 证据路径 |
|---|---|---|---|---|---|---|---|
| 1 | 真实模型：专用验收工作区 → 计划/确认 → 生成报告 → 修改样例文件 → 执行检查 | 待填 | 结果卡能判断改了什么、哪些检查实际跑过、结果可收下；差异/产出与磁盘一致 | 待填 | 待填 | 待填 | 待填 |
| 2 | 权限回归：完全访问 → 下一任务/队列派生任务不继承（核对任务实际权限） | 待填 | 新任务与队列派生任务实际 `permission_mode` 均非 `danger_full_access` | 待填 | 待填 | 待填 | 待填 |
| 3 | 桌面回归：深浅主题 × 新任务/完成态；768/1320 断点两侧；输入区/权限菜单/diff 抽屉；Teleport 定位/Esc/焦点返回 | 待填 | 无错位/裁切；Esc 关闭且焦点回到触发按钮 | 待填 | 待填 | 待填 | 待填 |
| 4 | 隔离测试环境：WS 断线恢复 + 受控服务重启 | 待填 | 界面如实显示继续/失败/需重试；无伪造进度 | 待填 | 待填 | 待填 | 待填 |
| 5 | 干净 Windows 分发验收：未看过开发文档的用户仅凭安装包+最短说明完成安装/配置模型/选工作区/只读任务/查看结果/卸载 | 待填 | 全流程无需口头指导（或记录卡点与指导内容） | 待填 | 待填 | 待填 | 待填 |
