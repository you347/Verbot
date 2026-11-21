# SE Wave2 · 新智能体接管提示词（单泳道基座，可直接粘贴）

配套：`SE-派发说明.md`（编排/所有权/门禁/前提核定）+ `cards/SE-5-TIMELINE.md` + **ADR D58（§16.8，G1 已冻结）** + `report/SE-0-契约冻结.md`

使用方式：**开一个新智能体**，把下方整段提示词原样粘进去。Wave2 只有 SE-5 一条泳道（基座独占，无并行）。主检出路径固定 `C:\Users\Lenovo\Desktop\Verbot`，branch `master`。

粘贴前主控需知：
- **G1 已通过**（2026-11-20）：D58 冻结 + AG-ARCH APPROVE_WITH_NOTES（N1/N2 已落实），批准记录见 ADR §16.8 末与 SE-0 报告 §3。Wave1+G1 已 commit+push（`cfcf56e`），工作区干净基线。
- **契约真源 = D58 + contracts/****。派发说明 §4 G1 段的新事件候选（clarify_request 等）是**冻结前规划语言**，实际裁决**零新 WS 事件**；卡面与冻结不一致处以 D58 为准（SE-0 报告 §1 五项 G1 精化裁决）。
- Java(:8082) 已用持久用户 env 密钥重启（keyFp=f75aa599，SE-1 新代码生效），真后端可供 G2 使用；真壳（CDP 9222 WebView2）验收**只由主控 G2 跑**。
- SE-5 是**实现卡**（Vue3+TS+Pinia 新模块 + 最小接线），不是设计卡；SE-2/3/4 设计文档只作参考，其中草稿/outbox 实现属 SE-7F（Wave3），本卡只留扩展点。

---

## Lane SE-5 · 连续时间线 + 双仓 + 可寻址任务卡 + 详情抽屉 + 轮次导航（基座）

```
你是本卡执行智能体。仓库：C:\Users\Lenovo\Desktop\Verbot（branch master）。本波是 SE Wave2，你负责 Lane SE-5（前端基座，单泳道）。

开工前按顺序读完（不要跳）：
1. doc/电子规划/se/SE-派发说明.md（§0 P5/P6/P9/P10 前提核定、§2 SE-5 行、§3 全局硬约束、§6 停手）
2. doc/电子规划/se/cards/SE-5-TIMELINE.md（你的任务书，白名单/动作/验收/停手以此为准）
3. doc/架构决策记录.md §16.8 D58（双仓映射/草稿键形/wire 裁决/承载通道，冻结契约）+ D56（session_id 一等实体）
4. contracts/ws/events.md §5.2（task_progress 字段，无 version/eventId）+ §5.3（conversation_message.metadata 开放 Object + PET-14 注记 + SE 扩展注记）
5. doc/电子规划/se/report/SE-0-契约冻结.md §1（G1 精化裁决 5 项）+ §4（SE-2 客户端提议复核，扩展点命名参考）
6. 只读参考：doc/电子规划/se/design/SE-4-Minimap.md（锚点 data-round/data-message-id 协同，未来 minimap 消费你的锚点）
7. 源码定位（按符号名，不照行号，开工现采）：router/index.ts chat/:session_id 路由 + PET-33 redirect-honor 守卫；Dashboard.vue messages computed / composer_send_blocked / handle_submit / 工作台消息组件（卡 :1115 所指，现采名）；session.ts messages/tasks/task_map/latest_task/id>0 去重/openSession/loadOlderMessages；task.ts applyProgress（step_order 单调）；ws/client.ts WsEventType/TaskProgressEventData/ConversationMessageEventData；frontend/tests/pet-idle-emit.spec.ts（源码门禁体例参照）

你的目标：会话已连续（chat/:session_id 单页流，非 round-as-route），你在其上补基座五件：① sessionCards.ts 双仓 store（messages append-only + cards Map，reduceEvent/patchCard/buildTurnIndex/restoreFromSnapshot 纯函数零 IO）；② TaskCard.vue 内联折叠/展开任务卡（superseded 灰显保留不删）；③ TaskDrawer.vue 右侧非模态抽屉（query ?task= 驱动，overlay 不挤主布局宽度）；④ useTurnNav.ts ↑↓ 轮次锚点导航 + isJumping 锁 + stick-to-bottom；⑤ session.css（走既有 CSS 变量暗/亮）。并为 Wave3 预留扩展点（只留位不实现）。不改路由语义、不改发送锁、不改 PET-33 守卫。

冻结契约速查（引用 D58，不自行定义/改名）：
  - card.version = 本地单调计数（task_progress 无 version，每接受一次 patch +1）；幂等键 = (task_id, step_order, status) 元组去重集（无 eventId，重连全量恢复不重复 +version）；乱序丢弃 version<=current；step_order 单调沿用 task.ts applyProgress。
  - superseded 派生自 tasks.status（cancelled/retrying/mandate-revoked）+ 可选 metadata.supersededBy={newTaskId,newRound}；无 ROUND_SUPERSEDED 事件，不新增任何 WS 事件。
  - restoreFromSnapshot 按仓重建，禁从 messages 反推任务态；任务消息只 {role:'task',cardId,round} 引用不内联。
  - buildTurnIndex(messages) 只 role==='user' → {turnId,round,title,ts}；title strip Markdown/code → collapse whitespace → truncate 28 → empty="第 N 轮"。
  - metadata 子字段命名按 SE-0 冻结：cardId/queueId/atStep（camelCase）与 steer_pending（snake_case）并存，不受 R11 线格式约束，不得自行改名（D58 wire 裁决行 N1 补注）。

纪律（违反即判不合格）：
  - 只动卡 §1 白名单：sessionCards.ts / TaskCard.vue / TaskDrawer.vue / useTurnNav.ts / session.css / tests/se5-*.spec.ts（均新建）+ Dashboard.vue / 工作台消息组件 / session.ts / router/index.ts（仅基座接线+扩展点，最小 import/挂载 diff）+ report/SE-5-报告.md。
  - 禁：整页路由切换；任务事件 append 新消息（只 patchCard）；删历史轮/卡；缓存 offsetTop 当持久锚点（绑 message-id）；背景完成偷滚动焦点；改 WS 归一化层外部接口/12 事件字段语义；改 composer_send_blocked/handle_submit 发送锁（SE-7F 负责）；改 PET-33 守卫/PET 链；从 messages 反推任务态；全列表重渲染（card:changed 按 cardId 局部）。
  - 不新增第三方依赖；不新增 LLM 调用；测试禁 import .vue（组件用 readFileSync+regex 源码门禁，纯函数用 vitest 单测）；颜色走既有 CSS 变量；抽屉/浮标 z-index 不得盖过 PET 浮窗与 .menu-scrim（79）层级。
  - 不重启/kill 服务、不起真壳；不 commit/push/stash/checkout/reset/clean；不读取/回显密钥值、不 stage .env；不修 test_wake.py flake；不重建 gen/schemas/capabilities.json；不引用 L3。
  - 不碰 Wave3 文件（ClarifyCard/clarify store/QueueBar/messageQueue/steerBridge）——只预留扩展点，不实现。
  - 开工现采 git status --short 作快照，白名单判定相对快照。

扩展点交付规格（供主控 G3 接线 + Wave3 卡引用，报告必含「扩展点接线规格」节）：
  - TaskCard 内联 clarify-card 插槽：位置/prop 或 inject key/触发条件（metadata.clarify 存在时），SE-6F 即插。
  - composer 上方 queue-bar 挂载点：Dashboard 中的位置/挂载方式，SE-7F 即插。
  - sessionCards patch 通道：函数签名（如 patchCard(cardId, patch) / reduceEvent 入口），clarify/queue 事件只 patch 不 append，SE-6F/7F 复用。
  - 主控 G3 集成只加 import + 挂载，不重写——你的扩展点必须做到这一点，报告给出精确挂载位置与签名。

验收（卡 §4 十项，每条贴原始输出/真值，不许只写「通过」）：
  V-1 11 轮单页可见可滚无整页路由切换；V-2 同 TASK_PROGRESS×3 → messages 长度不变 card.version 只+1；V-3 乱序 version 回退丢弃；V-4 抽屉开关 L1 clientWidth & scrollTop delta=0；V-5 ↑↓ 落点误差≤8px 无中间轮闪烁；V-6 30s 流式非当前卡 re-render=0 scroll 不变；V-7 superseded 旧卡灰+按钮 disabled+内容可展开；V-8 刷新快照一致；V-9 500 轮压测首屏/单 patch/内存增量三实测值；V-10 console errors=0 暗+亮截图。
  门禁：纯函数单测 + 源码门禁全绿（vitest 按 frontend/package.json scripts 现采命令跑）；既有测试不回归（≥ 开工现采计数）；vue-tsc --noEmit clean；工作区相对快照只多白名单。
  真壳部分（V-1/4/5/6/8/9/10 真机取证）由主控 G2 跑（CDP 9222）；你只交 vitest + 源码门禁 + 浏览器态自测，浏览器态证据一律标「非真壳」，不冒充真机。live :5175 HMR 可用但不得重启它。

停手上报（立即停、保留现场、回报主控，不自行扩）：
  - 需改 WS 归一化层外部接口/新增 WS 事件/改发送锁/改 PET-33 守卫/碰 Wave3 文件 → 停（越白名单/越相位）。
  - 前提被推翻（step_order 非单调 / metadata 不可扩展 / id 去重失效）→ 贴证据交主控，不蒙混。
  - 抽屉零位移实测无法达成（布局挤占）→ 停，贴布局证据交主控裁决 overlay 方案。
  - 500 轮压测不达标 → 贴三实测值交主控，不自行引第三方虚拟滚动库。
  - 需改 D58 冻结契约 → 停交主控（回 AG-ARCH 报批），不自行改 contracts/ADR。

交付：doc/电子规划/se/report/SE-5-报告.md（取证原文 + 10 项实测表 + 扩展点接线规格 + 每条验收原始输出 + 浏览器态/非真壳标注）。不 commit。
```

---

## Wave2 收口后（主控，不粘给子智能体）

1. 主控逐条 verify SE-5 报告（白名单 diff / 纯函数单测复跑 / 源码门禁 / vue-tsc / 扩展点规格可接线）。
2. **Gate G2 · 真壳验收**（主控独占，CDP 9222 WebView2）：10 项实测真机取证（11 轮单页 / 幂等×3 / 乱序丢弃 / 抽屉零位移 / ↑↓≤8px / 流式局部重渲=0 / superseded / 刷新快照 / 500 轮压测三值 / console errors=0 暗+亮截图）；真后端已就绪（Java keyFp=f75aa599 稳定密钥）。
3. G2 出口（基座绿 + 扩展点就绪）→ 放行 **Wave3（SE-6F/6B/7F/7B 四泳道并行）**；Wave3 投递包裹在 G2 后另出（含 D58 引用 + SE-5 扩展点接线规格 + BE hook 规格要求）。
4. Wave3 收口 → G3 共享文件集成 + 联合真壳 E2E → 索引份数同步 + 统一 commit（**需用户新授权**）。