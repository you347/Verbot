# SE-5 · 实现：连续时间线 + 双仓 + 可寻址任务卡 + 详情抽屉 + 轮次导航（Wave2 · 基座）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P5/P6/P9 / §2 所有权 / §4 G2；用户 portfolio #5；**SE-0 动作 5（双仓映射契约）+ D58 + D56**；`contracts/ws/events.md` §5.2/5.3
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：新模块 + import/挂载 diff + **10 项实测表** + 纯函数单测 + `doc/电子规划/se/report/SE-5-报告.md`
- 相位：Wave2 单泳道基座（SE-0 冻结后）。**为 SE-6F/7F 预留扩展点**；Wave3 共享文件接线由主控 G3 做。
- 技术栈：**Vue3+TS+Pinia**（用户裁决改造进现有栈，非原生 JS）；纯函数 reducer 零 IO 可 vitest 单测；不新增第三方依赖；颜色走既有 CSS 变量跟随暗/亮。

---

## 0. 前置事实（先读，读错白干一轮）

1. **会话已连续，非 round-as-route**。`router/index.ts:50 chat/:session_id → Dashboard.vue`（单页连续流）；只有任务详情是整页 `tasks/:task_id → Tasks.vue`(:73)。**本卡不是改路由**，是在已连续会话上补双仓/任务卡/抽屉/导航。抽屉走 **query `?task=xxx`**（非路径级），刷新可恢复。
2. **消息源 = session store**。`Dashboard.vue:163-164` `messages computed` 映射 `session_store.messages`（跨 task 合并 + before_id 翻页 + WS 增量）→ `WorkbenchMessage[]`，:1115 传给工作台消息组件渲染。`session.ts:78 messages` / `:87 tasks` / `:96 task_map Map<number,TaskListItem>` / `:101 latest_task`。
3. **WS 非 SSE**。`ws/client.ts` 单 WebSocket，重连全量恢复；`WsEventType`(:26-34) / `TaskProgressEventData`(:70-85) / `ConversationMessageEventData`(:101-109)。**不改归一化层外部接口**（用户规格「不改 SSE 归一化层」映射到此）。
4. **task_progress 无 version/eventId**（events.md §5.2）。`task.ts:185 applyProgress` 已按 step_order 单调（标前序步 done）。`session.ts:52` 已按 conversation_message id>0 去重（实时 id=0 占位→落库替换）。**双仓 version/幂等/乱序由 SE-0 动作 5 定义**，本卡实现引用。
5. **无 ROUND_SUPERSEDED 事件**。SE-0 裁决：superseded **派生**自 tasks.status（cancelled/retrying/mandate-revoked）+ 可选 `conversation_message.metadata.supersededBy`。**不新增事件**。
6. **运行态锁输入**：`Dashboard.vue:371 composer_send_blocked`（planning/executing/retrying）+ `handle_submit:875` 拦截。SE-7F 将解锁为 outbox；**本卡不改发送锁**（基座只建时间线/双仓/卡/抽屉/导航），但预留 queue-bar 挂载点。
7. **既有去重/单调勿重造**：复用 session.ts id 去重 + task.ts step_order 单调；双仓在其上加 cards Map + version 派生 + 幂等集。
8. **测试禁 import .vue**（vitest 配置）→ 组件用**源码门禁**（readFileSync+regex，参照 pet-idle-emit.spec.ts）；纯函数（reduceEvent/patchCard/buildTurnIndex/compareAndSet）用**纯函数单测**。
9. **密钥/服务/git 铁律**同派发说明 §3。改前端后 live :5175 热更（HMR），但**真壳验收主控跑**；子智能体浏览器态自测须标「非真壳」。开工现采 git status；定位按符号名。

## 1. 可写路径（白名单）

- `frontend/src/stores/sessionCards.ts`（**新建**：cards 仓 + reduceEvent/patchCard/buildTurnIndex 纯函数 + 幂等集 + version 派生 + restoreFromSnapshot）
- `frontend/src/components/workbench/TaskCard.vue`（**新建**：内联折叠/展开任务卡）
- `frontend/src/components/workbench/TaskDrawer.vue`（**新建**：右侧非模态抽屉）
- `frontend/src/composables/useTurnNav.ts`（**新建**：↑↓ 轮次锚点导航 + isJumping 锁 + stick-to-bottom）
- `frontend/src/styles/session.css`（**新建**：时间线/卡/抽屉样式，走既有 CSS 变量）
- `frontend/tests/se5-session-cards.spec.ts`（**新建**：纯函数单测）
- `frontend/tests/se5-task-card.spec.ts`、`se5-task-drawer.spec.ts`、`se5-turn-nav.spec.ts`（**新建**：源码门禁）
- `frontend/src/views/Dashboard.vue`（**仅**：挂载 TaskCard/TaskDrawer/useTurnNav + 预留 clarify/queue 扩展点 + import 行；不改发送锁/handle_submit 语义）
- 工作台消息组件（`Dashboard.vue:1115` 所指，开工现采名）（**仅**：任务消息渲染 TaskCard + data-round/data-message-id 锚点 + scroll-margin-top）
- `frontend/src/stores/session.ts`（**仅**：messages 仓 append-only 语义对齐 + 任务消息只 {role:'task',cardId,round} 引用 + restoreFromSnapshot 协同；不改 openSession 清消息语义/id 去重）
- `frontend/src/router/index.ts`（**仅**：chat 路由支持 query `?task=` 恢复抽屉；不改 PET-33 redirect-honor 守卫 :179-197）
- `doc/电子规划/se/report/SE-5-报告.md`（新建）

## 2. 禁止

- 任何 round/task **整页路由切换**（抽屉走 query，时间线单页）；任务事件 **append 新消息**（任务事件只 patchCard）；删除历史轮/卡（superseded 保留不删）。
- 缓存 offsetTop 当持久锚点（绑 message-id，像素只缓存）；背景完成**偷滚动焦点**。
- 改 WS 归一化层外部接口（WsEventType/EventData 形状）；改既有 12 事件字段语义；新增 WS 事件（SE-0 默认零）。
- 改发送锁 composer_send_blocked / handle_submit 语义（SE-7F 负责）；改 PET-33 守卫 redirect-honor；改 PET 链。
- 从 messages **反推任务态**（restoreFromSnapshot 按仓重建）；全列表重渲染（card:changed 按 cardId 局部重渲）。
- 新增第三方依赖；新增 LLM 调用；测试 import .vue；起 mock/伪造真壳/浏览器态冒充真机。
- 重启/kill 服务、起真壳；commit/push/stash/checkout/reset/clean；读取/回显密钥；stage .env；修 test_wake.py flake；引用 L3。
- 碰 Wave3 文件（ClarifyCard/clarify store/QueueBar/messageQueue/steerBridge）——本卡只**预留扩展点**，不实现它们。

## 3. 动作

### 动作 1 · 双仓 store（sessionCards.ts，纯函数核心）
- **messages 仓**：append-only（复用 session.ts messages）；任务消息只 `{role:'task', cardId, round}` 引用，**不内联任务内容**。
- **cards 仓**：`Map<cardId, CardState>`，`CardState={version,status,round,title,progress,steps,supersededBy,traceId}`。一轮→多卡，一卡可跨轮存活。
- **reduceEvent(state, event) 纯函数**（零 IO，可单测）：
  - `MESSAGE_APPENDED`/`TASK_CREATED` → 触 messages 仓（append）。
  - `TASK_PROGRESS`/`STEP_DONE`/`FAILED`/`SUCCEEDED` → **只 patchCard**（不 append message）。
  - `ROUND_SUPERSEDED`（映射 tasks.status cancelled/retrying/mandate-revoked + metadata.supersededBy）→ 标同轮所有卡 superseded（**保留不删**）。
- **patchCard 幂等 + version 单调**（SE-0 动作 5）：
  - 幂等键 `(task_id, step_order, status)` 去重集；重复事件（WS 重连全量恢复）→ 不重复 +version、不重复 message。
  - card.version 本地单调计数，每接受 patch +1；**丢弃 version<=current**（乱序回退）。
  - step_order 回退沿用 task.ts:185 单调语义。
- **restoreFromSnapshot(snapshot)**：按 messages 仓 + cards 仓重建，**禁止从 messages 反推任务态**。
- **buildTurnIndex(messages) 纯函数**：只 `role==='user'` → `{turnId, round, title, ts}`；title 清洗 strip Markdown/code→collapse whitespace→truncate 28→empty="第 N 轮"。
- **card:changed 事件**：按 cardId 通知局部重渲（禁全列表重渲）。
- Pinia store 包装纯函数（state=cards Map + 幂等集；actions=reduceEvent/patchCard/restore；getters=turnIndex/cardById）。

### 动作 2 · TaskCard.vue（内联折叠/展开）
- **折叠态单行**：状态点 + 标题 + 进度 x/y + 耗时 + 展开箭头。
- **标题** = "第 N 轮 · 意图摘要 · 关键实体"（**禁用户原始首句**；用 buildTurnIndex title + 卡 title）。
- **展开**：原地长高显示 steps（**不跳转/不换页**）；failed 内联错误摘要 + 「查看完整堆栈」→ 开抽屉。
- **superseded**：灰显 + 「已作废」badge + 按钮 disabled + **内容保留可展开**。
- **局部重渲**：card:changed 按 cardId 重渲本卡（禁全列表）。
- 颜色走 CSS 变量暗/亮；源码门禁断言折叠/展开/superseded/局部重渲/标题清洗。

### 动作 3 · TaskDrawer.vue（右侧非模态抽屉）
- 非模态右侧抽屉，**可 pin**，**Esc 关闭**。
- **开关 L1 clientWidth & scrollTop MUST 不变**（抽屉 overlay 不挤占主布局宽度；用 fixed/absolute overlay，不改主容器 width）。
- 路由 **query `?task=xxx`**（非路径级）；刷新恢复抽屉 + 时间线正常渲染。
- 完整 steps/logs **懒加载**（打开才拉），summary 态**不预取**。
- 源码门禁断言 query 路由/Esc/pin/懒加载/clientWidth-scrollTop 不变策略（overlay 定位）。

### 动作 4 · useTurnNav.ts（轮次导航 + stick-to-bottom）
- 节点 `data-round`/`data-message-id`，`scroll-margin-top=header 高度`。
- **↑/↓** = 跳上/下一轮锚点，`scrollIntoView smooth` + **flash 1.2s**。
- **isJumping 锁**：程序跳转期间锁，`scrollend`（或 600ms 超时）解锁；跳转期间抑制 scroll-writeback（防 cursor/锚点抖动）。
- **stick-to-bottom**：仅当视口在底部 ±80px 内才自动吸底；否则显「↓ 新消息 N 条」浮标（点击跳底）。
- **删除**「同一会话共 N 轮，用 ↑↓ 切换」整页提示（用户规格禁）。
- 背景完成**不偷滚动焦点**（非吸底态不强制跳）。
- 纯函数部分（锚点选择/吸底判定/锁状态机）可单测；DOM 交互源码门禁。

### 动作 5 · 基座接线 + 扩展点（Dashboard/工作台消息组件/router/session）
- Dashboard：挂载 TaskDrawer（query 驱动）+ useTurnNav；工作台消息组件任务消息渲染 TaskCard + 锚点属性。
- **预留扩展点**（供 Wave3 主控 G3 接线，本卡只留位不实现）：
  - 任务卡内联**插槽**（clarify-card 挂载点，SE-6F）。
  - composer 上方 **queue-bar 挂载点**（SE-7F）。
  - sessionCards store **patch 通道**（clarify/queue 事件只 patch 不 append，SE-6F/7F 复用）。
- router：chat 路由读 query `?task=` 恢复抽屉；**不改 PET-33 守卫**。
- session.ts：messages append-only 对齐 + 任务消息引用化 + restoreFromSnapshot 协同；**不改 openSession 清消息/id 去重**。
- import/挂载 diff 最小化（用户规格「index.html 只加 import 行」映射到 Vue：只加 import + 挂载，不重写组件）。

### 动作 6 · 单测 + 源码门禁
- **纯函数单测**（se5-session-cards.spec.ts）：空输入 reduceEvent / 重复 eventId（幂等键）×3 → messages 长度不变 version+1 / 乱序 version 回退丢弃 / 跨轮卡存活 / ROUND_SUPERSEDED 标 superseded 保留 / restoreFromSnapshot 按仓重建 / buildTurnIndex 只 user + title 清洗 28 + empty 兜底。
- **源码门禁**（se5-task-card/drawer/turn-nav.spec.ts，readFileSync+regex 不 import .vue）：折叠/展开/superseded/局部重渲/标题禁首句；抽屉 query/Esc/pin/懒加载/overlay 不挤 width；导航 data-round/data-message-id/scroll-margin-top/isJumping 锁/scrollend-or-600ms/±80px 吸底/浮标/删整页提示/不偷焦点。
- 既有测试不回归（≥ 现有计数，开工现采）；`vue-tsc --noEmit` clean。

## 4. 验收（10 项实测，每条贴原始输出/真值，不许只写「通过」）

| # | 判据 | 证据要求（真值） |
|---|---|---|
| V-1 | 11 轮单页 | 11 轮会话单页可见可滚，**无整页路由切换**；贴轮次数 + 路由未变断言（浏览器态自测标非真壳，真壳主控 G2） |
| V-2 | 幂等 | 同 TASK_PROGRESS 注入×3 → messages 长度**不变**，card.version **只+1**；贴单测原始输出（长度/version 真值） |
| V-3 | 乱序丢弃 | version 回退事件被丢弃，状态不回退；贴单测真值 |
| V-4 | 抽屉零位移 | 抽屉开/关 L1 clientWidth & scrollTop **delta=0**；贴实测前后真值（真壳主控 G2 复核） |
| V-5 | ↑↓ 锚点 | 落点误差 **≤8px**，无中间轮高亮闪烁；贴实测 px + isJumping 锁断言 |
| V-6 | 流式局部重渲 | 30s 流式 → 非当前卡 re-render 计数 **=0**，scroll 不变；贴计数真值 |
| V-7 | superseded | ROUND_SUPERSEDED（映射终态）→ 旧卡灰 + 按钮 disabled + 内容可展开；贴源码门禁 + 态断言 |
| V-8 | 刷新一致 | 刷新 → 轮/卡与刷新前**快照一致**（restoreFromSnapshot）；贴快照对比真值 |
| V-9 | 500 轮压测 | 首屏时间 / 单 patch 时间 / 内存增量 **三实测值**；贴真值（浏览器态/真壳标注） |
| V-10 | 零错+双主题 | console errors **=0**；暗+亮截图（真壳主控 G2；子智能体浏览器态截图标非真壳） |

+ 门禁：纯函数单测 + 源码门禁全绿；既有测试不回归；vue-tsc clean；工作区相对快照只多白名单。

## 5. 上报 / 停手

- 需改 WS 归一化层外部接口 / 新增 WS 事件 / 改发送锁 / 改 PET-33 守卫 / 碰 Wave3 文件 → 停（越白名单/越相位）。
- 发现 task_progress step_order 非单调 / metadata 不可扩展 / id 去重失效等前提被推翻 → 贴证据交主控，不蒙混。
- 抽屉零位移（clientWidth/scrollTop delta=0）实测无法达成（布局挤占）→ 停，贴布局证据交主控裁决 overlay 方案。
- 500 轮压测性能不达标 → 贴三实测值交主控，不自行引第三方虚拟滚动库（需主控裁决）。
- 真壳验收（V-1/4/5/6/8/9/10 真机部分）由**主控 G2** 跑；子智能体只交 vitest+源码门禁+浏览器态自测（标非真壳），不冒充真机。
- 本卡基座绿 + 扩展点就绪 → 主控 G2 放行 Wave3。