# 前端改动交接报告（供 Rust 改造智能体避冲突）

- 基线提交：`82ec730 fix(ci): use project subfolder as e2e workspace`
- 改动范围：仅 `frontend/`，全部为**未提交**状态
- 未改动：`backend-java/`、`ai-python/`、`contracts/`、`database/`、`scripts/`、`frontend/src/api/`、`frontend/src/router/`、`package.json`
- 结论：
  1. 如果 Rust 改造只替换后端：前端不需要跟着改，按第 3 节保留 HTTP/WS 字段即可。
  2. 如果 Rust 改造同时重写前端：按第 2 节的行为契约复刻，尤其是审批状态机、命令面板快捷键、移动端 44px 断点和主题 portal。

---

## 0. 先看这里：冲突处理规则

1. 下列 `frontend/` 文件处于未提交修改或新增状态，**不要执行全量 `git checkout` / `git stash` / 格式化回写**，否则会丢掉本报告描述的行为。
2. `frontend/src/components.d.ts` 是 `unplugin-vue-components` 自动生成文件；如果构建重新生成，可以接受其内容变化，但不要手改。
3. 本次没有修改任何 API 模块（`frontend/src/api/*`）和路由（`frontend/src/router/*`），所以 Rust 后端可以独立推进，只要接口字段不变。
4. 新增文件（未跟踪）：
   - `frontend/src/react/beui-host/adapters/ToolApprovalCard.tsx`
   - `frontend/src/react/beui-host/adapters/InlineToolApprovalCards.tsx`
   - `frontend/src/react/beui/lib/portal-root.ts`
   - `frontend/tests/command-palette-shortcut.spec.ts`

---

## 1. 文件改动清单

### 1.1 React / beUI 架构

| 文件 | 类型 | 改动内容 |
| --- | --- | --- |
| `frontend/src/react/beui-host/adapters/ToolApprovalCard.tsx` | 新增 | 全局工具审批适配器：Verbot `ToolPermissionRequest` → beUI `ToolApproval`；导出 `map_status`；根节点加 `vb-touch-actions` 供移动端放大按钮 |
| `frontend/src/react/beui-host/adapters/InlineToolApprovalCards.tsx` | 新增 | 内联审批列表适配器：逐条渲染 beUI `ToolApproval`，保留 `data-inline-*` 测试锚点、队列计数、失败重试、过期只读、其他任务提示 |
| `frontend/src/components/workbench/InlineToolApproval.vue` | 修改 | 模板缩为 `ReactIsland`；Vue 只保留唯一状态机（倒计时、排序、本地过期、回执、重试）；删除旧 `.ia` 卡片 DOM 与全部 CSS |
| `frontend/src/components/ToolPermissionDialog.vue` | 修改 | 弹窗主体与三按钮换成 `ReactIsland + ToolApprovalCard`；队列、`data-v2a1-status`、失败重试、过期提示、Esc 拒绝仍由 Vue 持有 |
| `frontend/src/components/react/ReactIsland.vue` | 修改 | 增加加载中 / 模块加载失败占位（`role="status"`、`data-react-island`）；错误可被调用方感知 |
| `frontend/src/react/tracker/TaskTrackerZone.tsx` | 修改 | 运行态接入 beUI `AgentProgress`，耗时从 `started_at` 计算；减少动态效果时渲染静态文案 |
| `frontend/src/react/zones/SideChatZone.tsx` | 修改 | 助手消息接入 beUI `StreamingResponse`；轮询改为 `running = task_running && polling`，连续失败 3 次或超过 120 秒自动暂停并给「重新同步」 |
| `frontend/src/react/zones/OutputZone.tsx` | 修改 | 接入 beUI `Alert` / `Loader`；补请求序列保护、HTML 加载失败态、ReactIsland 占位、减少动态效果下的文字提示 |
| `frontend/src/react/zones/WorkspaceZone.tsx` | 修改 | 标签页 roving tabindex、关闭按钮与 tab 改为合法兄弟节点、`tab`/`tabpanel` 关联、右键菜单键盘操作；移动端 44px |
| `frontend/src/react/zones/SpecZone.tsx` | 修改 | 主按钮文字从固定白色改为 `var(--accent-contrast)`，修浅色主题对比度 |
| `frontend/src/react/beui/components/motion/tooltip.tsx` | 修改 | Tooltip portal 从 `document.body` 改为 `get_beui_portal_root()`，避免逃出 `.vb-beui` 主题作用域 |
| `frontend/src/react/beui/lib/portal-root.ts` | 新增 | 常驻 `.vb-beui` portal 宿主（`#vb-beui-portal`），同步 `data-theme` 的 `.dark` |
| `frontend/src/styles/beui.css` | 修改 | 保持 `.vb-beui` 作用域令牌；新增移动端 16px 输入、审批按钮 44px；修正 `vb-*` 原始令牌映射 |
| `frontend/src/styles/theme.css` | 修改 | 新增 `--vb-border-raw` / `--vb-border-strong-raw` / `--vb-accent-raw`，供 beUI 作用域内保留 Verbot 原值 |

### 1.2 工作台行为

| 文件 | 类型 | 改动内容 |
| --- | --- | --- |
| `frontend/src/views/Dashboard.vue` | 修改 | 任务详情 loading/error 互斥；详情失败显示「加载失败」而不是一直「加载中」；停止/暂停/恢复状态机；窄屏抽屉 `role=dialog`、焦点圈定、Esc 关闭、`#app inert` 与关闭回焦 |
| `frontend/src/components/workbench/ComposerBar.vue` | 修改 | textarea combobox/listbox/option/`aria-activedescendant` 语义；发送失败恢复草稿；移动端弹层 `position: fixed`、输入 16px、主键/工具键 44px |
| `frontend/src/components/workbench/ConversationPanel.vue` | 修改 | 内联审批卡接线保持只读；消息复制/重试 44px；「跳至最新」44px |

### 1.3 外壳、侧栏与命令面板

| 文件 | 类型 | 改动内容 |
| --- | --- | --- |
| `frontend/src/components/AppLayout.vue` | 修改 | `100dvh` 动态视口；移动端顶栏按钮 44px；用户菜单项 44px |
| `frontend/src/components/shell/AppSidebar.vue` | 修改 | 移除 `.side--icons` 纯图标模式，恢复「图标 + 名称」；触屏下侧栏按钮/行 44px |
| `frontend/src/components/shell/SidebarNavItem.vue` | 修改 | 触屏导航行 36/32 → 44px |
| `frontend/src/components/shell/ProjectTree.vue` | 修改 | 触屏项目/会话行、菜单项 44px；「更多」按钮在触屏常显（原来 `opacity: 0` 只能 hover） |
| `frontend/src/components/CommandPalette.vue` | 修改 | 加固 Ctrl/Cmd+K：排除 Alt、忽略长按 repeat 与输入法组合；触屏结果行 44px |
| `frontend/src/components/NotificationPanel.vue` | 修改 | 触屏关闭与「全部已读」44px |

### 1.4 移动端 44px 扫尾（其余均为纯样式媒体查询）

`frontend/src/components/workbench/` 下：

- `ClarifyCard.vue`：选项/提交/跳过 44px，textarea 16px
- `InlinePlanCard.vue`：删除/新增/确认按钮 44px，输入 16px
- `TaskCard.vue`：卡内停止/重试 44px
- `QuickActionWheel.vue`：可访问性菜单改造（role/aria/tabindex/focus-visible）+ 触屏 44px 热区（圆环按钮保持 40px 视觉，热区外扩到 44px）
- `ComposerPlusMenu.vue`：菜单行与返回键 44px
- `SessionTopBar.vue`：侧栏/追踪器图标 44px，同步重试与胶囊一起长到 44px
- `WorkspaceFileView.vue` / `OutputFileView.vue`：刷新/下载/工作表标签 44px

另外：

- `frontend/src/styles/tracker.css`：追踪器关闭、模式切换、操作按钮 44px

统一断点：`@media (max-width: 767px), (pointer: coarse)`。桌面鼠标尺寸不变（移动端顶栏按钮除外，它只在移动端出现）。

### 1.5 测试

| 文件 | 类型 | 改动内容 |
| --- | --- | --- |
| `frontend/tests/inline-tool-approval.spec.ts` | 修改 | 内联审批 9 个行为用例改为等待 React island 异步挂载后按语义断言；新增 2 条「已迁移到 React 适配器」源码门禁 |
| `frontend/tests/command-palette-shortcut.spec.ts` | 新增 | Ctrl+K / ⌘K 开关、Esc 关闭、长按 repeat 与 Ctrl+Alt+K 不误触 |
| `frontend/tests/v2a1-approval.spec.ts` | 修改 | 全局审批弹窗改为断言 React adapter 接线（`ToolApprovalCard`、`ReactIsland`、三个回调、props 映射） |
| `frontend/tests/right-workspace.spec.tsx` | 修改 | 关闭按钮改为从 tab 的父级查询（关闭按钮与 tab 已是合法兄弟节点，不能嵌套） |

### 1.6 自动生成

- `frontend/src/components.d.ts`：`unplugin-vue-components` 生成的 `vLoading` 指令声明；可重新生成。

---

## 2. 行为契约（重写前端时必须保留）

### 2.1 工具审批（内联 + 全局）

- **唯一状态源在 Vue**：倒计时、排序、本地过期降级、回执、失败重试都在 `InlineToolApproval.vue` / `ToolPermissionDialog.vue` / `stores/task.ts`；React 适配器只渲染和转发回调，不能另建状态。
- **状态映射**（`map_status`）：

  | Verbot 状态 | beUI 状态 | 文案 |
  | --- | --- | --- |
  | `requested` | `pending` | 待审批 |
  | `submitting` | `approving` | 提交中 |
  | `approved` | `approved` | 已允许 |
  | `failed` | `error` | 提交失败 |
  | `denied` | `denied` | 已拒绝 |
  | `expired` | `denied` | 已过期（按真实状态覆盖文案） |

- **动作语义**：`allow_once` / `allow_task` / `deny`；失败后重试复用最近一次决定；`submitting` 与终态、本地过期不再发请求；`expired` 只读且明确「该命令不会执行」。
- **内联卡**：只展示当前任务；还有 N 个待审批、已过期 N 个；其他任务提示「见『需要我』」；不产生 `aria-modal`。
- **全局弹窗**：工作台且当前任务有内联卡时抑制全局弹窗；其他任务仍弹窗；Esc = 拒绝；`data-v2a1-status` 保留。

**测试锚点（不要改名）**：

- 容器 `[data-inline-approval]`
- 每张卡 `[data-request-id="<request_id>"]`、`data-inline-status`
- 命令原文 `[data-inline-args]`（`<pre>`）
- 失败 `[data-inline-error]`、重试 `[data-inline-retry]`
- 过期 `[data-inline-expired]`
- 队列 `[data-inline-count]`、`[data-inline-expired-count]`
- 其他任务 `[data-inline-other-hint]`

### 2.2 命令面板

- 全局 `Ctrl+K` / `⌘K` 开关；`Esc` 关闭（面板未聚焦时也生效）。
- `Ctrl+Alt+K` 不触发；长按 `repeat` 不反复开关；输入法组合期间不抢键；始终 `preventDefault()`。
- 面板 teleport 到 body，打开后聚焦搜索框；触屏结果行最小高度 44px。
- 数据来源：本地任务/智能体 + `GET /api/v1/search`（220ms 防抖）；最近访问存 `localStorage: verbot.palette.recent`。

### 2.3 工作台状态

- 任务详情 `loading` 与 `error` **互斥**：失败必须显示「加载失败：…」，不能继续显示「加载任务详情中…」。
- 选择任务：拉详情 → `openSession` → Agent 详情 → 产出；终态停止轮询，非终态启动轮询。
- 停止/暂停/恢复有独立阶段与错误提示；停止确认有倒计时；不要回退成单一布尔。
- 窄屏抽屉：`role="dialog"`、`aria-modal="true"`、Tab 圈定、Esc 关闭、关闭后回焦、`#app` inert。

### 2.4 侧边对话

- 独立会话 id：`side-<uuid>`，不写主会话 store；首次发送创建任务。
- 轮询 1.5s；`running = task_running && polling`；连续失败 3 次或超过 120 秒暂停，并显示「重新同步」。
- 停止按钮只暂停刷新，不假装任务结束；任务终态自动停轮询。
- 运行状态集合：`created/planning/executing/retrying/waiting_input/paused`；终态：`done/error/cancelled/failed`。

### 2.5 移动端 44px

- 断点：`(max-width: 767px), (pointer: coarse)`。
- 已覆盖：移动顶栏、用户菜单、侧栏按钮/导航/项目树、工作台顶栏、消息操作、跳至最新、澄清选项、计划按钮、任务卡停止/重试、快捷轮盘、Composer 菜单、右栏标签/工具栏/菜单、文件预览按钮/工作表标签、命令面板结果、通知关闭、追踪器按钮、beUI 审批按钮。
- 项目树「更多」在触屏常显；快捷轮盘动作钮视觉 40px、命中区 44px（保持 148px 舞台边界）。

### 2.6 主题与 portal

- beUI 令牌收在 `.vb-beui`；深色靠 `.vb-beui.dark`，不是 `prefers-color-scheme`。
- `theme.css` 的 `--vb-border-raw` / `--vb-border-strong-raw` / `--vb-accent-raw` 必须保留，`beui.css` 的 `--color-vb-*` 映射依赖它们。
- Tooltip/Popover 必须挂到 `get_beui_portal_root()`（`#vb-beui-portal`），不要直接 `document.body`。

---

## 3. Rust 后端替换时的接口契约

以下为本次改动实际消费的接口与字段；Rust 后端只要保持这些字段/枚举，前端无需改动。

### 3.1 HTTP

| 接口 | 关键字段 / 行为 |
| --- | --- |
| `GET /api/v1/sessions?page&size&status` | `records[]`：`session_id`、`title`、`pinned`、`task_count`、`last_task_status` |
| `PATCH /api/v1/sessions/{session_id}` | 请求 `title?`、`pinned?`；返回会话项 |
| `DELETE /api/v1/sessions/{session_id}` | 会话内仍有非终态任务时后端应拒绝 |
| `GET /api/v1/sessions/{session_id}/messages?limit=100` | `items[]`：`role`、`content`、`created_at`；前端过滤 `user/assistant/system` |
| `POST /api/v1/sessions/{session_id}/messages` | 请求：`content`、`input_type`、`agent_id`、`command_mode`、`workspace_path`、`permission_mode`、`attachments`；响应：`task_id`、`status` |
| `GET /api/v1/tasks?page&size` | 任务列表项：`id`、`title`、`status`、`stage` 等 |
| `GET /api/v1/tasks/{task_id}` | `TaskDetail`：`id`、`status`、`session_id`、`workspace_path`、`agent_id`、`attachments`、`steps`、`result_summary`、`error_message` |
| `POST /api/v1/tasks/{task_id}/permission` | 请求：`request_id`、`decision`（`allow_once` / `allow_task` / `deny`） |
| `GET /api/v1/tasks/{task_id}/permissions?status=pending` | 待审批补拉；字段含 `request_id`、`tool`、`risk`、`args`、`workspace_path`、`expires_at`、`status`、`reason`、`last_error` |
| `GET /api/v1/agents?page&size`、`GET /api/v1/agents/{id}` | 智能体列表/详情（`id`、`name`、`model_id`、`role_description`、`avatar_color` 等） |
| `GET /api/v1/agents/status` | WS 重连后的全量状态恢复 |
| `GET /api/v1/models` | 模型列表 |
| `GET /api/v1/search?q&page&size` | `outputs[]`、`skills[]`、`conversations[]` |
| `GET /api/v1/sessions/{session_id}/events` | 事件 Trace；失败时前端降级到 WS/步骤展示 |

### 3.2 WebSocket 事件

本次改动消费：`tool_permission_request`、`agent_status`、`task_progress`、`plan_review`、`notification`、`conversation_message`。

### 3.3 枚举

- 任务状态：`created`、`planning`、`executing`、`retrying`、`waiting_input`、`paused`、`done`、`error`、`cancelled`、`failed`
- 审批状态：`requested`、`submitting`、`approved`、`denied`、`failed`、`expired`
- 审批决定：`allow_once`、`allow_task`、`deny`

`contracts/` 仍是唯一真源；本报告只说明前端实际依赖，不替代契约。

---

## 4. 验证基线

在 `frontend/` 下执行：

```powershell
npm run type-check
npm run lint
npm run build
npm run test:run -- --reporter=dot
```

当前结果：

- `type-check`：通过
- `lint`：通过
- `build`：通过（Vite 5333 modules，约 23s）
- 全量 vitest：77 个文件通过、1 个跳过；1060 例通过、1 例跳过

新增/变更的门禁测试会直接检查上述行为；如果 Rust 改造替换了前端实现，请把这些测试一起迁移，而不是删除。

---

## 5. 冲突热点与建议

高风险文件（最可能被 Rust 改造智能体同时改动）：

1. `frontend/src/views/Dashboard.vue`
2. `frontend/src/react/zones/WorkspaceZone.tsx`
3. `frontend/src/components/workbench/ComposerBar.vue`
4. `frontend/src/components/shell/AppSidebar.vue`
5. `frontend/src/components/workbench/InlineToolApproval.vue`
6. `frontend/tests/inline-tool-approval.spec.ts`

建议：

- Rust 后端替换：只对齐第 3 节字段，不要动第 1 节前端文件。
- Rust 前端重写：先按第 2 节行为契约建验收用例，再替换实现；不要恢复旧的 Vue 内联审批 DOM，也不要把审批状态搬进 React。
- 合并前先确认以下新增文件仍在：`ToolApprovalCard.tsx`、`InlineToolApprovalCards.tsx`、`portal-root.ts`、`command-palette-shortcut.spec.ts`。
- 不要对 `frontend/` 跑全量格式化覆盖；本报告列出的文件均为有意改动。

---

# 附录 A：2026-12-13 追加批次（Alert / 失败折叠 / 生日 / 时间线）

本批次仍在同一未提交工作树上，包含前端、Java、MySQL 与 OpenAPI 契约改动。Rust 改造若只替换后端，请重点对齐 A.4 的 `birthday` 字段与 A.3 的 ElMessage/Alert 约定。

## A.1 新增文件

| 文件 | 作用 |
| --- | --- |
| `frontend/src/ui/message.ts` | 全局产品提示队列 + `ElMessage` 兼容壳 + `alert_session_expired()` |
| `frontend/src/react/ui/AlertHost.tsx` | 右上角 beUI Alert 宿主（成功/错误/警告/信息、动作、关闭、自动消失、上限 4） |
| `frontend/src/react/ui/mountAlertHost.ts` | 命令式把 AlertHost 挂到 body（登录页/所有路由可见） |
| `frontend/src/react/beui-host/adapters/TaskFailureNotice.tsx` | 任务失败：beUI Alert（友好摘要）+ Collapsible（原始错误/失败步骤/结果） |
| `frontend/src/components/workbench/TaskFailureNoticeHost.vue` | 失败提示 Vue 薄壳 |
| `frontend/src/react/beui-host/adapters/BirthdayPicker.tsx` | 生日单日选择器（beUI DateRangePicker，限制最晚 8 年前昨天） |
| `frontend/src/components/auth/BirthdayPickerHost.vue` | 生日选择器 Vue 薄壳 |
| `frontend/src/react/zones/RoundTimelineRail.tsx` | 每轮任务 Preview Rail + 右键菜单 + Timeline 抽屉 |
| `frontend/src/components/workbench/RoundTimelineRailHost.vue` | 窄屏右栏抽屉复用同一套轮次时间线的 Vue 薄壳 |
| `frontend/tests/global-alert.spec.tsx` | Alert 宿主/ElMessage 迁移门禁 |
| `frontend/tests/task-failure-notice.spec.ts` | 失败摘要与折叠详情门禁 |
| `frontend/tests/birthday-picker.spec.ts` | 生日边界/接线门禁 |
| `frontend/tests/round-timeline.spec.tsx` | 轮次刻度/右键菜单/Timeline 抽屉门禁 |
| `database/migrations/2026-12-13_users_birthday.sql` | `users.birthday DATE NULL` |
| `database/migrations/2026-12-13_users_birthday_rollback.sql` | 回滚脚本 |

## A.2 修改文件

| 文件 | 改动 |
| --- | --- |
| `frontend/vite.config.ts` | AutoImport 不再从 element-plus 解析 `ElMessage`，改为 `@/ui/message`；`ElMessageBox` 仍来自 element-plus |
| `frontend/src/main.ts` | 挂载全局 Alert 宿主；401 未授权回调先弹「登录已过期」再跳登录 |
| `frontend/src/api/request.ts` | 登录/注册/验证码入口的 401 仍显示具体错误；其他 401 交给全局会话过期提示；普通错误统一走 Alert |
| `frontend/src/views/Login.vue` | 成功/失败消息走 Alert，中性验证码提示保留页内 toast；注册表单新增可选生日与 8 岁校验 |
| `frontend/src/api/auth.ts` | `RegisterRequest.birthday?`、`UserProfile.birthday?` |
| `frontend/src/components/workbench/ConversationPanel.vue` | 旧 `.failure` 块替换为 `TaskFailureNoticeHost` |
| `frontend/src/react/zones/InsightsZone.tsx` | 新增「任务时间线」区块，渲染 `RoundTimelineRail` |
| `frontend/src/views/Dashboard.vue` | ≥1320 由洞察栏承载时间线；<1320 在任务追踪抽屉顶部复用同一套时间线 |
| `frontend/src/react/beui/components/motion/popover-morph.tsx` | Popover portal 改到 `get_beui_portal_root()`，避免日期面板丢失 `.vb-beui` 主题 |
| `database/schema.sql` | `users` 新增 `birthday DATE NULL` |
| `backend-java/.../auth/entity/User.java` | 新增 `LocalDate birthday` + getter/setter |
| `backend-java/.../auth/dto/request/RegisterRequest.java` | 新增 `@Past LocalDate birthday` |
| `backend-java/.../auth/service/AuthServiceImpl.java` | `applyBirthday`：早于今天、年龄严格 > 8、下限 1900-01-01 |
| `backend-java/.../user/dto/response/UserProfile.java` | 返回 `birthday` |
| `backend-java/.../user/service/UserService.java` | `toProfile` 填充 `birthday` |
| `contracts/openapi/java-api.yaml` | `RegisterRequest` 与 `UserProfile` 增加 `birthday: date, nullable` |

## A.3 必须保留的行为

- **ElMessage 全量迁移**：全项目 `ElMessage.success/error/warning/info` 现在都由 `@/ui/message` 兼容壳接管，渲染为右上角 beUI Alert。不要恢复 `ElementPlusResolver` 的 ElMessage 自动导入；否则会退回 Element Plus 样式。
- **Alert 队列**：最多 4 条；同标题同类型去重；错误默认 6s、警告 5s、其他 3.5s；自动消失后必须把整个节点移出 DOM（不能留下空壳）。
- **401**：登录/注册/验证码入口显示具体失败原因；其他接口显示常驻「登录已过期」并提供「重新登录」。
- **任务失败**：标题必须是用户能懂的归类（超时/网络/预算/权限/模型/工具/取消/兜底），原始 `error_message`、失败步骤与 `result_summary` 必须保留在 Collapsible 中，不能丢。
- **生日**：可选；填写时必须是 `YYYY-MM-DD`、早于今天、年龄严格大于 8 岁、不早于 1900-01-01；最晚可选日期为「今天 - 8 年 - 1 天」。
- **时间线**：`session_tasks` 每轮一个 tick；hover 预览；右键菜单「详细查看 / 跳到该轮」；「全部轮次」打开 Timeline 抽屉；点击刻度/「跳到该轮」复用 `select_task`。数据结构仍是 `WorkbenchTaskCard`，不要另造轮次。桌面（≥1320）在洞察右二栏，窄屏（<1320）在任务追踪抽屉顶部，二者共用 `RoundTimelineRail`。
- **Portal**：Tooltip、Popover（含生日日历）必须挂 `#vb-beui-portal`，保持 beUI 主题令牌。

## A.4 后端/契约（Rust 后端替换时）

- `POST /api/v1/auth/register` 新增可选 `birthday`（`YYYY-MM-DD`）；`GET /api/v1/users/profile` 在填写时返回 `birthday`，未填写不返回。
- 校验口径：`birthday < today`、`birthday + 8 years < today`（严格大于 8 岁）、`birthday >= 1900-01-01`；失败返回 `40001`。
- `users.birthday DATE NULL`；迁移文件 `2026-12-13_users_birthday.sql` 已在本地库应用并登记。
- 其余 HTTP/WS 契约与第 3 节一致；本批次未改任何 API 路径。

## A.5 验证基线（追加）

- 前端 `type-check` / `lint` / `build`：通过。
- 全量 vitest：81 个文件通过、1 个跳过；1077 例通过、1 例跳过。
- 真实浏览器：
  - 错误密码登录 → 右上角红色 Alert「账号或密码错误」；
  - 注册页生日选择器/日历/提示可见且最晚月份为 8 年前；
  - 会话洞察面板 →「任务时间线」→「全部轮次」→ Timeline 抽屉（2 轮）；
  - 窄屏任务追踪抽屉 →「任务时间线」→「全部轮次」→ Timeline 抽屉（2 轮）。
- 真实后端：
  - 未来生日注册 → HTTP 400；
  - 刚好 8 岁生日注册 → HTTP 400；
  - 10 年前生日注册 → 200，`GET /users/profile` 返回同一 `birthday`；
  - 测试用户与验证码已清理。
- Java 全量测试：1416 例，1 个与本批次无关的既有失败 `WorkspacePathResolverTest.resolve_hostRootItselfIsRejected`（工作区路径解析，不在本批次改动文件内）。

## A.6 新增冲突热点

1. `frontend/vite.config.ts`（ElMessage 自动导入映射）
2. `frontend/src/ui/message.ts` 与 `frontend/src/react/ui/AlertHost.tsx`
3. `frontend/src/views/Login.vue`（生日 + Alert）
4. `frontend/src/react/zones/InsightsZone.tsx` / `RoundTimelineRail.tsx`
5. `contracts/openapi/java-api.yaml` 与 `database/migrations/2026-12-13_users_birthday.sql`
6. `backend-java` 的 `User` / `RegisterRequest` / `AuthServiceImpl` / `UserProfile` / `UserService`

合并前确认：`AlertHost.tsx`、`mountAlertHost.ts`、`TaskFailureNotice.tsx`、`BirthdayPicker.tsx`、`RoundTimelineRail.tsx`、`2026-12-13_users_birthday.sql` 仍在；不要把 `ElMessage` 的自动导入指回 element-plus。



---

# 附录 B：beUI 全量组件升级（2026-12-14）

本批次只改前端表现层与一个全局样式作用域修复；不改任何 HTTP/WS 契约、数据库表结构与后端接口。

## B.1 组件落点（全部来自 vendored beUI）

| beUI 组件 | 落点 | 说明 |
|---|---|---|
| ChromaticTextReveal / TextReveal / AnimatedNumber | 登录页左侧品牌栏 `LoginHero.tsx` | 宽屏（≥1024px）显示；窄屏整体隐藏 |
| TextCascade | 登录页标题 `AuthTitle.tsx` | 登录/注册/找回密码/网页授权切换时逐字换标题 |
| Input | 登录/注册/找回密码字段 `AuthField.tsx` | 错误抖动 + 红框 + 成功勾线 + 右侧密码/验证码动作 |
| StatefulButton + Magnetic | 登录/注册/重置提交 `AuthSubmit.tsx` | idle→loading→success/error；Cta 用内联色保证两主题对比 |
| AnimatedNumber（倒计时） | 验证码发送按钮内 | 60s 倒计时按秒滚动 |
| Switch | 全局开关 `SwitchField.tsx` / `SwitchHost.vue` | 替换 Models/Agents/Schedules/Voice/Mcp/TaskDrawer 的 el-switch |
| ExpandingArrowButton | 统一空态 `EmptyState.vue` 的 action | 悬停展开点状箭头 |
| HoldActionButton | Memory 页两个「清空」 | 按住 1.2s 清空，跳过二次确认框 |
| SlideActionButton | Profile「注销账号」 | 拖动滑块到终点即确认注销 |
| AnimatedQrCode（swarm） | 部署站点 `DeploySitesZone.tsx` | 每个站点新增「二维码」，弹层扫码 |
| ActionSwap | 消息元信息 `MessageMeta.tsx` | 角色标识（你/Agent）+ 复制↔已复制图标互换 |
| PreviewRail | 聊天区右侧轮次 rail `ChatTurnRail.tsx` | 按用户消息打点，hover 摘要、点击滚回；<1180px 隐藏 |
| BottomSheet | 提问板 `ClarifySheet.tsx` | 抽屉内嵌 Vue ClarifyCard；可收起，提问不取消 |
| ArcPicker（side=right） | 对话栏模型列表 `ModelArcPicker.tsx` | 滚动经过即预览，Vue 侧 260ms 防抖后真正切换 |
| Combobox | 左侧项目树顶部 `ProjectSearch.tsx` | 分组（项目/对话）搜索 + 键盘选择 |
| FileTree | 右栏文件预览右侧 `WorkspaceFileTree.tsx` | 目录按需加载；当前文件祖先自动展开；可收起 |
| RangeSlider | 上下文预算 `ContextRangeSlider.tsx`、思考强度 `LevelRangeSlider.tsx` | 刻度点 + 胶囊拇指；思考档位离散 0..n-1 |
| AnimatedToastStack | 右下角智能体状态 `AgentStatusToasts.tsx` | 订阅真实 WS agent_status；每 Agent 一条原地变形的岛 |

## B.2 新增文件

- `frontend/src/react/beui-host/adapters/`：`AuthField.tsx`、`AuthSubmit.tsx`、`AuthTitle.tsx`、`LoginHero.tsx`、`SwitchField.tsx`、`ExpandingCta.tsx`、`HoldAction.tsx`、`SlideAction.tsx`、`MessageMeta.tsx`、`ClarifySheet.tsx`、`ClarifySkipConfirm.tsx`、`ModelArcPicker.tsx`、`ProjectSearch.tsx`、`ContextRangeSlider.tsx`、`LevelRangeSlider.tsx`
- `frontend/src/react/zones/`：`ChatTurnRail.tsx`、`WorkspaceFileTree.tsx`
- `frontend/src/react/ui/`：`AgentStatusToasts.tsx`、`mountAgentStatusToasts.ts`
- `frontend/src/components/auth/`：`AuthFieldHost.vue`、`AuthSubmitHost.vue`、`AuthTitleHost.vue`、`LoginHeroHost.vue`
- `frontend/src/components/ui/`：`SwitchHost.vue`、`ExpandingCtaHost.vue`、`HoldActionHost.vue`、`SlideActionHost.vue`
- `frontend/src/components/shell/ProjectSearchHost.vue`
- `frontend/src/components/workbench/`：`MessageMetaHost.vue`、`ChatTurnRailHost.vue`、`ClarifySheetHost.vue`、`ClarifySkipConfirmHost.vue`、`ModelArcPickerHost.vue`、`ContextRangeSliderHost.vue`、`ThinkingLevelSliderHost.vue`

## B.3 改动文件（含冲突热点）

1. `frontend/src/styles/theme.css`（**最高冲突热点**）：全局 `button` / `input,textarea,select` 重置增加 `:not(.vb-beui ...)` 与 `:not([data-react-island] ...)` 排除。原因：未分层的全局重置会压过 Tailwind 工具类，导致 beUI 按钮透明、输入框被套上 Verbot 边框/内边距。合并时不要移除这些排除。
2. `frontend/src/views/Login.vue`：双栏布局（左 hero/右表单）、字段级错误、提交四态、验证码倒计时；页面级 `:where(button/input)` 重置同样排除 React 岛。
3. `frontend/src/views/Dashboard.vue`：提问板改为 BottomSheet；新增「发送即跳过提问」：确认框（可勾选不再提醒，localStorage `verbot.clarify.skip_notice`）→ `POST /tasks/{id}/clarify {skip:true}` → `enqueue_outbox(text)` 排队。
4. `frontend/src/components/workbench/ComposerBar.vue`：模型列表换 ArcPicker；思考强度换 RangeSlider（不关闭面板）。
5. `frontend/src/components/workbench/ConversationPanel.vue`：消息元信息换 ActionSwap；新增右侧 ChatTurnRail；剪贴板 API 失败时回退 execCommand。
6. `frontend/src/components/workbench/ContextBudgetSlider.vue`：原生 range 换 RangeSlider 适配器。
7. `frontend/src/components/workbench/TaskDrawer.vue`、`views/Models.vue`、`views/Agents.vue`、`views/Schedules.vue`、`views/Voice.vue`、`views/settings/McpSettings.vue`：el-switch → SwitchHost。
8. `frontend/src/components/shell/ProjectTree.vue`：顶部新增项目/对话搜索。
9. `frontend/src/components/EmptyState.vue`：action 换 ExpandingArrowButton。
10. `frontend/src/views/Memory.vue`：两个清空入口换长按；handler 支持 `confirmed=true` 跳过确认框。
11. `frontend/src/views/Profile.vue`：注销账号换滑动确认；`handle_delete_account` 不再弹 ElMessageBox。
12. `frontend/src/react/zones/WorkspaceZone.tsx`：文件预览右侧接入文件树 + 收起按钮。
13. `frontend/src/react/zones/DeploySitesZone.tsx`：站点二维码弹层；发布按钮改用 vb 令牌对比色。
14. `frontend/src/main.ts`：`mountAgentStatusToasts`。

## B.4 vendored beUI 补丁（勿回滚）

- `frontend/src/react/beui/components/motion/bottom-sheet.tsx`：portal 目标改为 `get_beui_portal_root()`。
- `frontend/src/react/beui/components/motion/combobox/listbox-panel.tsx`：同上。
原因：portal 到 body 会脱离 `.vb-beui`，主题令牌与 `.dark` 全部丢失。

## B.5 重要发现（Rust 侧需保留）

- Java 的会话消息 DTO 目前只透出已知 metadata 字段；`GET /sessions/{id}/messages` 会把 `metadata.clarify` 过滤成 `{}`，导致刷新后提问板无法从历史恢复（仅靠 WS 实时事件可见）。Rust 迁移时请保留 `metadata` 原样透传，尤其是 `clarify`（cardId/resumeToken/questions/status/allowOther/defaultIfSkipped）。
- 消息排队复用既有 `stores/messageQueue`（draft→queued→steering→injected/sent）与 `flush_outbox`；本批次未改其状态机。

## B.6 验证基线

- `type-check` / `lint`：通过。
- 全量 vitest：81 文件通过、1 跳过；1077 例通过、1 例跳过（`agent-context-budget.spec.ts` 的滑杆门禁已改为断言 RangeSlider 适配器）。
- `npm run build`：通过；镜像 `verbot/frontend:local` 已用当前代码重建并重启（18082 构建参数）。
- 真实浏览器（1440×1000）：登录页双栏（hero/表单/实底按钮）、错误字段红框；会话页项目树顶部搜索框、消息角色 chip、模型面板中的弧形列表与思考滑杆、上下文滑杆 1M。
- 未完成的可视化验证：提问抽屉（种子数据被 Java DTO 过滤，见 B.5）与右栏文件树（窄视口下右栏整体不渲染）；两者已通过类型检查与源码接线，需在 Rust 历史 metadata 透传后按真实 clarify 再验一次。
