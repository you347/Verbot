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
