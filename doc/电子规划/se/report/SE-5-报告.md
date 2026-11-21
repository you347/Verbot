# SE-5 报告 · 连续时间线 + 双仓 + 可寻址任务卡 + 详情抽屉 + 轮次导航（Wave2 · 基座）

- 卡：`doc/电子规划/se/cards/SE-5-TIMELINE.md`（Wave2 单泳道基座）
- 依据：`SE-派发说明.md` §0 P5/P6/P9/P10、§2 SE-5 行、§3、§6；ADR **D58**（§16.8）/ **D56**；`contracts/ws/events.md` §5.2/§5.3；`report/SE-0-契约冻结.md` §1/§4；`design/SE-4-Minimap.md` §7.2（锚点协同）
- 开工快照 HEAD：`cfcf56e feat(se): Wave1 四卡（SE-1~4）+ G1 契约冻结（SE-0/D58）`
- 交付：5 个新基座文件 + 3 个既有文件最小接线（含主控指令的一次性边界处理：Tasks.vue 去违规提示）+ 5 份测试 + 本报告；**未 commit**；未重启/kill 服务；未起真壳；未读/回显密钥。
- 真壳/浏览器态：**本卡未跑真壳**；V-1/4/5/6/8/9/10 的真机取证由主控 G2 执行。本轮只交 vitest + 源码门禁 + 代码级证据（不冒充真机）。

## 0. 结论速览

| 判据 | 子卡结果 | 证据 |
|---|---|---|
| 门禁 | **通过** | `Test Files 16 passed (16)` / `Tests 270 passed (270)`（基线 211 + 新增 59）；`SRC_EXIT=0`；`TESTS_EXIT=0` |
| 既有测试不回归 | **通过** | 基线 11 文件 211 例 → 现 16 文件 270 例；除新增 5 文件外全部原样通过 |
| 双仓映射（D58） | **通过（纯函数）** | 同 TASK_PROGRESS ×3 → version 只 +1；step_order 回退丢弃；version<=current 丢弃；superseded 派生保留；restore 无 messages 入参 |
| buildTurnIndex | **通过（纯函数）** | 只 user；title strip/collapse/truncate 28/empty 兜底；`msg:` / `tmp:` 前缀 |
| 任务卡 | **通过（源码门禁）** | 折叠单行/展开/ superseded 灰显+disabled+可展开/局部按 cardId 读 |
| 抽屉 | **通过（源码门禁）** | query ?task= 驱动、Esc、pin、懒加载、fixed overlay、z-index 40 |
| 轮次导航 | **通过（源码门禁）** | data-message-id/round、scrollIntoView smooth、flash 1.2s、isJumping(scrollend/600ms)、±80px、prepend 不计数 |
| 白名单 | **通过（含主控指令边界处理）** | 相对快照只多 8 个前端文件（7 个原白名单 + 主控指令下的 Tasks.vue 两行删改）+ 本报告；冻结文件 diff 空；W-1 已闭环（§7.1） |
| 真壳 10 项 | **未跑（主控 G2）** | V-1/4/5/6/8/9/10 真机部分本卡不作声称；V-9 性能无实测值 |

## 1. 开工/收尾快照（原始输出）

### 1.1 开工现采

```
$ git status --short
 M doc/文档索引与效力等级.md
 M doc/电子规划/se/SE-派发说明.md
 M doc/电子规划/se/report/SE-0-契约冻结.md
?? doc/电子规划/se/SE-Wave2-新智能体接管提示词.md
```

（以上均为主控 G1/Wave2 准备的既有改动，非本卡；本卡未触碰。）

基线测试（改动前现采）：`Test Files 11 passed (11)` / `Tests 211 passed (211)` / `TEST_EXIT=0`。

### 1.2 收尾现采

```
$ git status --short
 M doc/文档索引与效力等级.md
 M doc/电子规划/se/SE-派发说明.md
 M doc/电子规划/se/report/SE-0-契约冻结.md
 M frontend/src/components/workbench/ConversationPanel.vue
 M frontend/src/views/Dashboard.vue
 M frontend/src/views/Tasks.vue
?? doc/电子规划/se/SE-Wave2-新智能体接管提示词.md
?? doc/电子规划/se/report/SE-5-报告.md
?? frontend/src/components/workbench/TaskCard.vue
?? frontend/src/components/workbench/TaskDrawer.vue
?? frontend/src/composables/useTurnNav.ts
?? frontend/src/stores/sessionCards.ts
?? frontend/src/styles/session.css
?? frontend/tests/se5-session-cards.spec.ts
?? frontend/tests/se5-task-card.spec.ts
?? frontend/tests/se5-task-drawer.spec.ts
?? frontend/tests/se5-turn-nav.spec.ts
?? frontend/tests/se5-wiring.spec.ts

$ git diff --stat
 doc/文档索引与效力等级.md                          |   2 +-
 doc/电子规划/se/SE-派发说明.md                     |   1 +
 doc/电子规划/se/report/SE-0-契约冻结.md            |   1 +
 .../src/components/workbench/ConversationPanel.vue | 108 ++++++++++++++-------
 frontend/src/views/Dashboard.vue                   |  82 +++++++++++++++-
 frontend/src/views/Tasks.vue                       |   3 +-
 6 files changed, 160 insertions(+), 37 deletions(-)
```

- 3 个 doc 改动与 1 个未跟踪提示词为**开工快照既有**（主控资产），本卡零触碰。
- 本卡实际改动 = `ConversationPanel.vue`（M）/ `Dashboard.vue`（M）/ `Tasks.vue`（M，主控指令边界处理）+ 5 个新模块 + 5 份测试 + 本报告。
- 处理后复跑：`Tests 270 passed (270)` / `SRC_EXIT=0` / `TESTS_EXIT=0`（2026-11-20）。

### 1.3 冻结点零 diff（原始）

```
$ git diff -- frontend/src/stores/session.ts frontend/src/router/index.ts frontend/src/ws/client.ts \
    frontend/src/components/workbench/types.ts frontend/package.json frontend/vitest.config.ts
（空）
```

⇒ WS 归一化层外部接口/12 事件字段语义、发送锁所在文件、router/PET-33 守卫、types/依赖/测试底座均零改动。

## 2. 双仓映射（D58）· 纯函数证据

实现：`frontend/src/stores/sessionCards.ts`

- messages 仓仍 `stores/session.ts`（append-only / id>0 去重，未改）；本仓**结构上只有 `{cards, seen}`**，`MESSAGE_APPENDED` 是 no-op，任务事件只 patchCard。
- **card.version** = 本地单调计数；每次接受 patch +1。
- **幂等键** = `(task_id, step_order, status)`；TASK_PROGRESS 的 status 取 `"running"`；见 `reduceEvent`（:214）。
- **乱序**：`step_order < lastStepOrder` 丢弃；`patchCard` 的 `version <= current.version` 丢弃。
- **superseded**：`SUPERSEDED_STATUSES = ['cancelled','retrying','mandate-revoked']` + 可选 `supersededBy`；卡片保留不删（`is_superseded`）。
- **restoreFromSnapshot**（:329）只吃 `CardsSnapshot{cards, seen}`，**没有 messages 入参**（结构上禁止从消息反推任务态）。
- **buildTurnIndex**（:151）只 `role==='user'` → `{turnId, round, title, ts}`；title `strip Markdown/code → collapse whitespace → truncate 28 → empty="第 N 轮"`。
- 事件源适配（`bind_feed` :400）：`session.tasks` 快照 + `task.live_progress` / `task.current_task` 实时 patch；**不改 ws/client.ts**。

`tests/se5-session-cards.spec.ts` 19 例原始摘要：

```
✓ 同 TASK_PROGRESS 注入 ×3 → version 只 +1，步骤不重复（无 message 可增）
✓ step_order 回退（2 → 1）被丢弃，状态不倒退
✓ version<=current 的 patch 被丢弃
✓ superseded 由 tasks.status 派生（cancelled/retrying/mandate-revoked 保留不删）
✓ restoreFromSnapshot 只吃 cards 快照（无 messages 入参），同 id 低版本丢弃
✓ title：strip Markdown/code → collapse → truncate 28 → empty="第 N 轮"
```

**V-2 真值（纯函数）**：同一条 TASK_PROGRESS 连发 3 次后 `card.version = 1`、`steps.length = 1`、`seen.size = 1`（messages 不在本仓，长度变化恒为 0）。
**V-3 真值**：step 2 后再来 step 1，`reduceEvent` 返回**同一引用**（`expect(state).toBe(before)`），version 仍为 1。
**V-8 真值（纯函数部分）**：同 cardId 版本 5/3 同快照恢复 → 取 5；seen 同步恢复；空快照 → 空仓。

## 3. 基座模块

| 文件 | 行数 | 责任 |
|---|---|---|
| `frontend/src/stores/sessionCards.ts` | 460 | cards 仓 + reduceEvent/patchCard/buildTurnIndex/restoreFromSnapshot + 薄 Pinia 包装 |
| `frontend/src/components/workbench/TaskCard.vue` | 323 | 轮次任务卡：折叠单行（状态点/标题/进度/耗时/箭头）、展开步骤、superseded 灰显保留、clarify 插槽 |
| `frontend/src/components/workbench/TaskDrawer.vue` | 368 | 右侧非模态抽屉：query 驱动、Esc、pin、懒加载 steps、fixed overlay |
| `frontend/src/composables/useTurnNav.ts` | 313 | ↑/↓ 锚点导航、isJumping 锁（scrollend/600ms）、flash 1.2s、±80px 吸底/new_count |
| `frontend/src/styles/session.css` | 60 | 锚点 scroll-margin-top、1.2s 高亮、新消息浮标、Wave3 挂载位 |

## 4. 10 项验收表（子卡证据 / 主控待跑，不冒充真机）

| # | 子卡本轮证据 | 真机归属 |
|---|---|---|
| **V-1** 11 轮单页 | 路由零改动（`chat/:session_id → Dashboard`）；`ConversationPanel` 在单一 `.stream` 内 `v-for` 渲染全部 messages/tasks；TaskCard 只在任务边界内联渲染，无跳转/换页。源码门禁 `se5-wiring` 断言无 `/tasks/` 路径跳转。 | **主控 G2**（真壳；本轮未跑） |
| **V-2** 幂等 | 纯函数真值：×3 → version=1（§2）；重连重复事件同一路径。 | 纯函数已闭环 |
| **V-3** 乱序 | 纯函数真值：回退返回同一引用，version 不变（§2）。 | 纯函数已闭环 |
| **V-4** 抽屉零位移 | `TaskDrawer` `position: fixed; right:0; top:0; bottom:0` + `Teleport`；不读 `clientWidth`、不写 `scrollTop`（源码门禁）；无全屏遮罩。 | **主控 G2**（L1 clientWidth/scrollTop delta=0 实测） |
| **V-5** ↑↓ ≤8px | `scrollIntoView({behavior:'smooth', block:'start'})` + `.se-anchor{scroll-margin-top:72px}` + isJumping 锁（scrollend/600ms）+ flash 1.2s；锚点绑 `data-message-id`，round 兜底。 | **主控 G2**（px 实测） |
| **V-6** 流式局部重渲 | 每卡只读 `cards.get(cardId)`（Map 按 key 响应）；`syncTasks` 引用不变则跳过；流式 progress 只 patch 当前卡；非当前卡无依赖变化。源码门禁断言无全列表 `v-for card in`。 | **主控 G2**（re-render 计数/scroll 真值） |
| **V-7** superseded | 纯函数：cancelled → `is_superseded=true` 且卡保留；源码门禁：`is-superseded` 灰显 + `已作废` badge + `:disabled` + `v-show` 展开保留。 | 源码/纯函数已闭环；真壳外观主控 |
| **V-8** 刷新一致 | 纯函数 `restoreFromSnapshot` 按仓重建（无 messages 入参），高版本优先（§2）。刷新后真实数据由 `openSession` 重新拉取。 | **主控 G2**（真壳刷新快照对比） |
| **V-9** 500 轮压测 | **无实测值**（未起浏览器/真壳；不做性能推断冒充实测）。代码侧：摘要/高度缓存不涉及本轮；锚点缓存 + scroll rAF；TaskCard 按 key 局部。 | **主控 G2**（首屏/单 patch/内存三实测值） |
| **V-10** console/双主题 | **未跑**（不重启服务、无真壳/浏览器会话；不伪造截图）。颜色只走既有 CSS 变量（session.css/SFC）。 | **主控 G2**（暗+亮截图、console errors=0） |

## 5. 门禁原始输出

```
$ npm run test:run          # frontend/
 ✓ tests/se5-session-cards.spec.ts (19 tests)
 ✓ tests/se5-task-card.spec.ts (9 tests)
 ✓ tests/se5-task-drawer.spec.ts (9 tests)
 ✓ tests/se5-turn-nav.spec.ts (12 tests)
 ✓ tests/se5-wiring.spec.ts (10 tests)
（其余 11 个既有 spec 全绿 = 开工基线 211 例）
 Test Files  16 passed (16)
      Tests  270 passed (270)
TEST_EXIT=0

$ npm run type-check
SRC_EXIT=0
$ npm run type-check:tests
TESTS_EXIT=0
```

（新增 59 例 = 19 + 9 + 9 + 12 + 10；基线 211 → 270，无 skipped 行=0 skipped。）

## 6. 扩展点接线规格（供主控 G3 + Wave3 卡引用）

### 6.1 TaskCard 内联 clarify-card 插槽（SE-6F）

- **位置**：`TaskCard.vue:153-155`，展开体底部、动作行之后；`data-se-slot="clarify"`。
- **触发条件**：父级传入 `clarify` prop 非空（当前由 `ConversationPanel` 的 `clarify_by_task` 计算：该 task 下任一消息 `metadata.clarify != null`；见 `ConversationPanel.vue:297-311`）。
- **插槽签名**：`name="clarify"`，slot props `{ clarify, card, task }`。
- **G3 接线（只加 import + 模板块）**：Dashboard 的 `<ConversationPanel>` 增加：

```vue
<template #task-clarify="{ clarify, card, task }">
  <ClarifyCard :clarify="clarify" :card="card" :task="task" />
</template>
```

`ConversationPanel.vue:345-347` 已把 `#task-clarify` 转发到 `TaskCard #clarify`；无需改 ConversationPanel。

### 6.2 composer 上方 queue-bar 挂载点（SE-7F）

- **位置**：`Dashboard.vue:1232`，`.wb__composer` 内、`<ComposerBar>` 紧前。
- **挂载位**：`<div class="se-queue-slot" data-se-slot="queue-bar" aria-hidden="true" />`（`:empty` 时不占高度）。
- **G3 接线**：在该 div 内挂 `<QueueBar v-if="..." />`（保留外层 div，位置不动）；仅加 import + 一行组件。

### 6.3 sessionCards patch 通道（SE-6F/7F 共用）

- **纯函数**：`patchCard(state: CardsState, cardId: string, patch: CardPatch): CardsState`（`sessionCards.ts:280`）。
- **Store action**：`patch_card(cardId: string, patch: CardPatch): void`（:375）；`cardId = card_id_of(task_id)`。
- **CardPatch**：`{status?, progress?, title?, round?, steps?, supersededBy?, traceId?, version?}`；带 `version` 时 `<=current` 丢弃。
- **纪律**：clarify/queue 事件只 patch 不 append；本仓没有 messages 写入路径（`MESSAGE_APPENDED` no-op）。读侧：`get_card_for_task(task_id)`（:367）/ `card(cardId)`，组件只读自己的 key（局部重渲）。

### 6.4 轮次锚点 / 抽屉（SE-4 minimap 消费同一锚点）

- DOM：所有消息根节点带 `data-message-id`（落库 id>0）与 `data-round`（`ConversationPanel.vue:382/401/409/425`），`.se-anchor` 提供 `scroll-margin-top:72px`。
- 跳转：`useTurnNav`（`jump_to_round/jump_to_message/next_turn/prev_turn`）；isJumping 锁/flash 1.2s/≤8px 与 SE-4 设计 §7.2 一致。
- 任务卡「查看详情/完整堆栈」→ `open-drawer` → ConversationPanel `open-task` → Dashboard `open_task_drawer(task_id)`（`router.replace` query `?task=`）；抽屉关闭删除该 query。

## 7. 白名单边界与披露

### 7.1 W-1 · Tasks.vue 的「同一会话共 N 轮，用 ↑↓ 切换」提示 —— 已按主控指令处理

- 处置：主控指令「处理停手/边界披露」（2026-11-20）后，删除该提示行；
  `has_siblings` **保留**（仍用于页头 ↑/↓ 切换按钮的 disabled 判定），未动任何切换逻辑。
- diff 原文（`frontend/src/views/Tasks.vue`，主控一次性扩权，仅模板 2 行）：

```diff
         <p class="sess">
           会话 <span class="mono">{{ current_task.session_id || '—' }}</span>
-          <span v-if="has_siblings" class="sess__hint">同一会话共 {{ sibling_tasks.length }} 轮，用 ↑ ↓ 切换</span>
-          <span v-else class="sess__hint">当前会话仅此一轮</span>
+          <span v-if="!has_siblings" class="sess__hint">当前会话仅此一轮</span>
         </p>
```

- 复核：`grep -rn "同一会话共|轮，用 ↑|↑ ↓ 切换" frontend/src` → **零命中**。
- 说明：Tasks.vue 不在 SE-5 原卡白名单，本次系主控明确指令下的一次性边界处理；按钮/路由/其它逻辑零改动。

### 7.2 W-2 · `components.d.ts` 的 HMR 自动生成（已恢复）

- 新增两个 SFC 后，运行中的 Vite（:5175，未重启）由 unplugin-vue-components **自动**向 `frontend/src/components.d.ts` 追加 `TaskCard`/`TaskDrawer` 两行类型注册。
- 该文件不在白名单、也非本卡手写改动；已将其**恢复为开工快照内容**（移除两行自动生成项），收尾 `git diff -- components.d.ts` 为空。若主控后续新增组件，dev server 可能再次自动写入，属工具行为。

### 7.3 W-3 · C-1 乐观消息重复轮 —— 取证闭环（当前代码不成立）

- 取证 1（前端）：`append_local_message` 全前端**零调用点**——仅 `session.ts:302` 定义、`:365` 导出；`grep -rn append_local_message frontend/src` 无调用方。
- 取证 2（后端）：user 消息的 WS 回显仅 Python 一处——`ai-python/app/core/orchestrator.py:705-706` `_emit_conversation_message(state, role="user", content=input_text)`；`backend-java/src/main/java` grep `conversation_message` **零命中**（D3：WS 仅 Python 提供）。
- 结论：同一时刻消息流里一个 user turn 只有一条 user 消息（实时 WS 消息 id=0）；刷新后 `GET /sessions/{id}/messages` 以落库 id>0 覆盖消息流 → **不产生重复 turn**。id=0 轮导航走 `data-round` 兜底锚点，刷新后自动转持久 `data-message-id`。
- 残余约束：若未来有卡启用 `append_local_message`（本地乐观 + WS 回声并存），去重必须在 buildTurnIndex/SE-5 索引层统一裁决（本卡不私自加，避免 tick/↑↓ 与索引不同源）。

### 7.4 其它披露

- 浏览器态自测**未跑**：真壳/登录态与 :5175 服务归主控；未 mock、未重启、未用浏览器态冒充真机。V-1/4/5/6/8/9/10 真机部分一律留 G2。
- **stick-to-bottom 的可见出口**：本卡在 composer 上方提供「↓ N 条新消息」浮标（±80px 外计数）；`ConversationPanel` 既有「跳至最新」浮层（useStreamFollow，40px/120px）**原样保留**，两者并存但位置不同（前者在输入区上方，后者在流内右下）。未替换既有跟随逻辑，避免改动既有滚动行为。
- `isJumping` 为 `useTurnNav` 单一实现；SE-4 minimap 后续实现应消费本锚点/锁语义，不另建第二套（设计 §7.2 已对齐）。

## 8. 停手检查

| 条件 | 状态 |
|---|---|
| 改 WS 归一化层外部接口 / 新 WS 事件 / 改发送锁 / 改 PET-33 / 碰 Wave3 文件 | **否**（冻结点 diff 空；Dashboard 发送锁行原样保留；无 Wave3 import） |
| 前提被推翻（step_order 非单调 / metadata 不可扩展 / id 去重失效） | **否**（D58 与 `task.ts applyProgress` 单调语义按契约实现） |
| 抽屉零位移无法达成 | **未实测**；代码为 fixed overlay，不参与布局宽度，预期 delta=0（留主控测） |
| 500 轮压测不达标 | **未测**（未起浏览器/真壳，不以推断冒充） |
| 需改 D58 冻结契约 | **否**；本卡零 contracts/ADR 改动 |
| 白名单越界 | **已闭环**；W-1 经主控指令一次性扩权（Tasks.vue 仅删提示 2 行）；其余零越界 |

## 9. 文件清单

| 路径 | 类型 |
|---|---|
| `frontend/src/stores/sessionCards.ts` | 新 |
| `frontend/src/components/workbench/TaskCard.vue` | 新 |
| `frontend/src/components/workbench/TaskDrawer.vue` | 新 |
| `frontend/src/composables/useTurnNav.ts` | 新 |
| `frontend/src/styles/session.css` | 新 |
| `frontend/src/components/workbench/ConversationPanel.vue` | M（TaskCard + 锚点 + clarify 转发 + scroll_el 暴露） |
| `frontend/src/views/Dashboard.vue` | M（抽屉/导航/双仓接线 + queue 挂载位） |
| `frontend/src/views/Tasks.vue` | M（主控指令边界处理：删除违规轮次提示；↑/↓ 切换按钮与逻辑未动） |
| `frontend/tests/se5-session-cards.spec.ts` | 新（19 例纯函数） |
| `frontend/tests/se5-task-card.spec.ts` | 新（9 例源码门禁） |
| `frontend/tests/se5-task-drawer.spec.ts` | 新（9 例源码门禁） |
| `frontend/tests/se5-turn-nav.spec.ts` | 新（12 例源码门禁，含 Tasks.vue 违规提示零残留） |
| `frontend/tests/se5-wiring.spec.ts` | 新（10 例源码门禁） |
| `frontend/tests/se5-session-merge.spec.ts` | 新（11 例纯函数：扇出归并/排序/去重） |
| `doc/电子规划/se/report/SE-5-报告.md` | 新（本报告） |

## 10. 主控 G2 · 真壳 DOM 验收（2026-11-21，补 §0/§4 中「主控 G2」项）

- 环境：Tauri WebView2 真壳（CDP :9222，`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9222`），Vite :5175，Java :8082，Python :8000 在线；被测会话 `3bf293d1-167b-469d-8ce0-04ae35889cb5`（「我叫什么」，11 轮任务，状态 cancelled/error）。
- 方法：CDP `Runtime.evaluate` DOM 实测 + `Page.captureScreenshot`；错误观测 = `Runtime.exceptionThrown` + `Runtime.consoleAPICalled(error)` + `Log.entryAdded(error/warn)` + 页面注入钩子，覆盖冷加载与 outline 交互全程。

### 10.1 九项验收实测表

| # | 验收项 | 实测值 | 结论 |
|---|---|---|---|
| 1 | 用户气泡 = 轮次卡 = `[data-round]` = 11 | `userBubbles=11`，`taskCards=11`，`distinctRounds=11`（roundSet=[1..11]） | **PASS**（自检一行流 `u===11&&c===11&&r===11` 为 true） |
| 2 | 单滚动容器，第 1→11 轮零点击可达 | 唯一 `.stream`（`scrollHeight=2159 > clientHeight=512`），无分页/无轮次切换；长图同框第 1/11 轮 | **PASS** |
| 3 | 会话级单快照取数 | 后端无 `/sessions/{id}/snapshot`，按手术卡第②条「无接口则扇出归并」执行：`GET sessions/{id}/messages?limit=50`×1 + `GET tasks?session_id=…&size=100`×1 + `GET tasks/{id}`×11（+1 次当前任务刷新） | **偏差（卡内已放行）**；提议后端卡 SE-8B：`GET /api/v1/sessions/{id}/snapshot` 合并 messages+tasks，消除 11 次扇出 |
| 4 | outline 点击：scrollTop 变、URL 不变、DOM 数不变、flash 1.2s | before `scrollTop=4407` → settled `0`；url 恒 `/chat/3bf293d1-…`；userBubbles 11→11、taskCards 11→11、`.stream__inner.childElementCount` 23→23；`[data-task-id="1"]` 带 `se-anchor-flash`，1.5s 后 flashNodes=0 | **PASS（6/6 不变量）** |
| 5 | URL 恒会话页 + 刷新恢复 11 轮 | 冷导航与 `Page.reload` 后均 `u=c=r=11`；路由为契约既定 `/chat/:session_id`（手术卡写的 `/session/:id` 与既有契约不符，未改名） | **PASS** |
| 6 | 第 12 轮增量 append，前序节点身份保留（WeakRef） | 代码侧键稳定（synthetic `id=-task_id`、`round_instructions` 同会话持久、keyed `v-for`）；**未做真发送**：当前 api_keys 行密文不可解（50001），无法产生第 12 轮真实任务 | **未闭合**（等 API Key 重录后补测） |
| 7 | superseded 轮次可见灰显不消失 | 7 张卡 `data-superseded="true"` 且 computed `opacity=0.62`、`filter=grayscale(0.4)`、`已作废` badge、抽屉入口 disabled；4 张活跃卡 opacity=1 | **PASS** |
| 8 | console errors = 0 | 冷加载 + outline 展开/点击/收起：0 `exceptionThrown`、0 `console.error`、0 `Log.entry`（error/warn），无 vite overlay | **PASS** |
| 9 | 长截图含第 1 与第 11 轮 | `.run/se5-g2-long.png`（2567px 全页；为同框取证临时展开内部滚动容器高度，截后已还原，不改数据） | **PASS** |

### 10.2 外科手术卡 8 项对照

| 手术项 | 状态 |
|---|---|
| ① 删 `/tasks/:task_id` 整页路由，legacy → 会话页抽屉 | 已删 `Tasks.vue` 与整页路由；legacy URL redirect 到 `/chat/:session_id?task=…`（抽屉） |
| ② 会话级快照取数 | 无后端端点，按卡内放行做**扇出归并**（见 10.1-3），提议 SE-8B |
| ③ 删 `messages.filter(round/task)` 单 pass 全量渲染 | **前提不成立**：代码中不存在按轮过滤（`grep activeRound/currentRound/setActiveRound` 0 命中）；`ConversationPanel` 本就单 pass |
| ④ 删 activeRound/setActiveRound + `:key` 容器重挂 | **前提不成立**：上述符号在代码库中不存在 |
| ⑤ 顶部「本会话任务」11 行 → outline 锚点导航 | 已实现：默认收起（`display:none`、caret ▸）、11 项、点击滚动 + flash、不换视图/不改路由/不增删 DOM（10.1-4） |
| ⑥ 停止/重试下沉任务卡，页头改会话标题 | 页头实测 `topbarTitle="我叫什么"`、`共 11 轮`、页头停止/重试按钮数=0；TaskCard 内 live-acts 仅对「当前且未作废」轮渲染（源码门禁）。**本会话当前轮为作废态，无运行中任务，live-acts 运行时外观未观测**（诚实披露） |
| ⑦ superseded 灰显保留 | 7/7 实测通过（10.1-7） |
| ⑧ 新消息增量 append | 代码侧 key 稳定；真发送补测**未闭合**（同 10.1-6） |

### 10.3 根因更正（与用户诊断的差异，必须披露）

1. **「渲染层按轮过滤」不成立**：全库无 `activeRound`/`currentRound`/`selectRound`/`setActiveRound`；`ConversationPanel` 无 round/task 过滤；截图中「任务详情页」是独立路由 `Tasks.vue`（已按用户要求整页删除），不是会话页渲染逻辑。
2. **只渲染 1 轮的真实根因**：会话 11 个任务的 conversation 表**为空**（`GET /sessions/{id}/messages` 返回 `items=[]`，per-agent conversations=0），全部任务在产生助手回复前已 cancelled/error；旧 Dashboard 只为**当前**任务合成 1 条用户气泡 → 1/11 轮。修复 = 纯函数 `mergeRoundInstructions` + `ensureRoundInstructions` 扇出 `getTask.input_text` 归并为每轮用户气泡（`merged_messages`），不改渲染管线；单测见 `se5-session-merge.spec.ts`。
3. **任务全部失败的上游原因**：`api_keys` id=1（2026-11-07 `sk-demo-****`）的密文由**已丢失的历史随机密钥**加密；当前服务密钥正确（`CryptoConfig keyFp=f75aa599`），但旧密文不可解（`AesUtils` WARN `keyFp=f75aa599 cipherFp=5f874405`）→ Agent start 50001「API Key 解密失败」→ 任务 cancelled/error。属 SE-1 报告 §322 已预判的「既有行需重建」。恢复路径（用户已裁决「UI 重新录入」）：个人中心 → API Key 管理 → 新建真实 Key（新行用当前稳定密钥加密）→ 智能体管理 → 百炼助手改绑新 Key。
4. 契约小漂移：`GET /sessions/{id}/messages` 实际只返回 `items + has_more`，无 `next_before_id`（前端已兼容 null）。

### 10.4 G2 门禁（2026-11-21 现采）

```
$ npm run test:run        # frontend/
 Test Files  17 passed (17)
      Tests  287 passed (287)
TEST_EXIT=0
$ npm run type-check            -> SRC_EXIT=0
$ npm run type-check:tests      -> TESTS_EXIT=0
```

（287 = 基线 211 + SE-5 新增 59 + 扇出归并新增 11 + 既有增量；0 skipped。）

### 10.5 G2 结论

基座绿：九项验收 7 项 PASS、1 项按卡内放行偏差、1 项未闭合（受 API Key 阻塞）。**G2 放行 Wave3**；第 12 轮 append 身份验证作为 G3 前补测项，与 API Key 重录联动。

**未 commit。** 真壳 G2 由主控执行；本卡不声称 V-1/4/5/6/8/9/10 真机通过。