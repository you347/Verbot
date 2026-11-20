# SE-4 · 设计文档：对话 Minimap 侧边轴（Wave1 · 纯设计，零源码）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P4 / §3；用户 portfolio #4；SE-0 动作 5（buildTurnIndex 契约）；SE-5（时间线基座，minimap 消费其轮次锚点）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/se/design/SE-4-Minimap.md`（新建）+ `doc/电子规划/se/report/SE-4-报告.md`（新建）
- **本卡只产设计文档，不改任何源码 / 不写框架代码 / 不写 CSS**。实现留未来卡（消费 SE-5 时间线 + buildTurnIndex）。

---

## 0. 前置事实（先读）

1. **现状无 minimap**。`Dashboard.vue` 是连续会话流（router `chat/:session_id`），右侧无 1D 索引轴。
2. **轮次索引契约**（SE-0 动作 5 冻结）：`buildTurnIndex(messages)` 只 `role==='user'` → `{turnId, round, title, ts}`；title 清洗 strip Markdown/code→collapse whitespace→truncate 28→empty="第 N 轮"。minimap 的 tick = 一个 turn（用户消息锚点）。
3. **消息流**：`session.ts:78 messages`（跨任务流），id>0 去重（:52），实时 id=0 占位→落库替换；`openSession:174-183` 切会话清空重拉；向上翻页 `loadOlderMessages`（before_id 游标）。
4. **锚点绑定 message-ID 非像素**（用户规格）：Verbot 消息有 id（落库 id>0），minimap 锚点须绑 message-id，像素位置只作缓存（虚拟滚动/流式高度漂移时重算）。
5. **技术栈裁决**：面向 Vue3+TS+Pinia，但**本卡不写代码**——状态机/映射/字段/边界用文字+伪码+表表达。
6. 只读引用：`Dashboard.vue`/`session.ts`/SE-0 动作 5 / SE-5 卡。定位按符号名。

## 1. 可写路径（白名单）

- `doc/电子规划/se/design/SE-4-Minimap.md`（**新建**）
- `doc/电子规划/se/report/SE-4-报告.md`（新建）

## 2. 禁止

- **改任何源码 / 写框架代码 / 写 CSS**（用户规格 #4「DESIGN ONLY, no code」）。
- hover 时实时计算摘要（用户规格**禁止**）；锚点绑像素当持久真源（须绑 message-id，像素只缓存）。
- 虚构 Verbot 不存在的虚拟滚动库当现状（须标「目标态设计，实现卡选型」）；把设计示意当实测。
- 读取/回显密钥；重启服务；commit；引用 L3。

## 3. 动作（设计文档必含章节，按用户规格顺序）

### 章节 1 · 结构 + 一句话哲学
「右侧 1D 索引轴：**track**（整段会话）/ **ticks**（每轮一个）/ **cursor**（视口覆盖）/ **markers**（star/code/error）/ **preview-card**（hover 展开向内）。预览**主=用户原话**（保编号/换行、深色、完整），**辅=AI 回复前 N 字**（灰色截断、strip markdown）——理由：用户回忆的是『我问了什么』。」

### 章节 2 · 状态机 / 时序（交付物核心）
- **States**：`idle`（轴静止）/ `hovering`（预览卡显示）/ `jumping`（点击跳转中）/ `scrubbing`（拖 cursor 擦洗）/ `hidden`（轮次太少隐藏）。
- **Events**：`TICK_HOVER`/`TICK_LEAVE`/`TICK_CLICK`/`CURSOR_DRAG_START`/`CURSOR_DRAG_MOVE`/`CURSOR_DRAG_END`/`SCROLL`（视口滚动同步 cursor）/`TURNS_CHANGE`（消息增删/流式）/`RESIZE`。
- **Transitions + 时序**：
  - idle→hovering：TICK_HOVER **延迟 150-250ms** 显示预览卡（防误触）；移 tick **复用同一卡**（不销毁重建，只换内容+位置）。
  - hovering→idle：TICK_LEAVE 经 **mouse-safe 通道**（卡与 track 间留安全通道，鼠标移入卡不消失）延迟隐藏。
  - idle/hovering→jumping：TICK_CLICK → smooth scroll 到 message-id 锚点 + **1-2s 高亮衰减** + **跳转期间抑制 scroll-writeback**（isJumping 锁，防 cursor 抖动；scrollend 或超时解锁，对齐 SE-5 useTurnNav）。
  - idle→scrubbing：CURSOR_DRAG_START → 拖 cursor 擦洗（实时预览对应轮），DRAG_END settle 落位。
  - SCROLL → cursor 同步视口覆盖（jumping/scrubbing 时抑制或特殊处理）。
  - TURNS_CHANGE → 重算映射（增量，非全量重建）；轮次 < 阈值 → hidden。
- 给状态图 + 关键时序（hover 延迟/复用卡/jump 抑制 writeback/scrub settle）。

### 章节 3 · 映射策略与权衡（交付物核心）
- **内容高度加权**：tick 位置 = 该轮内容高度占全会话比例（非等距），长轮占更多轴空间。
- **最小间距**：相邻 tick 保底 min-spacing（防短轮挤在一起）；给 min-spacing 取值权衡。
- **过密聚合**：tick 过密（超阈值）→ 聚合成 cluster，hover cluster 展开子 tick；cursor 同步滚动避免短轮 clumping。
- **锚点绑 message-id**：位置像素只缓存；虚拟滚动高度估算 + 二次校正（见章节 5）；流式/图片高度漂移 → 重算缓存。
- **权衡表**：等距 vs 高度加权（加权更真实但需高度测量）；min-spacing 大小（太小挤、太大失真）；聚合阈值（太松乱、太紧丢细节）；给推荐 + 理由。

### 章节 4 · 字段清单与缓存时机（交付物核心）
- **per-turn 字段**：`{turnId, userSummary, replySummary, startPos, startRatio, flags:{star,code,error}, timestamp, messageId}`（messageId 是锚点真源，startPos/startRatio 是缓存）。
- **摘要生成 + 缓存时机**：消息**完成时**生成 userSummary（用户原话保编号/换行）+ replySummary（AI 回复前 N 字 strip markdown 截断），**缓存**；**禁止 hover 时实时计算**（用户规格铁律）。流式未完成 → 占位/增量更新，完成时定稿缓存。
- **缓存失效**：消息编辑/删除/流式定稿/高度漂移 → 失效对应缓存重算；切会话 → 清缓存。
- **预览卡内容**：主=userSummary（深色完整保编号换行），辅=replySummary（灰截断）；给 N 字取值建议。

### 章节 5 · 边界 / 异常清单（交付物核心，逐项）
- **B1 虚拟滚动高度估算**：未渲染轮高度估算 → 滚动到附近二次校正（实测高度回填缓存）；给估算策略 + 校正触发。
- **B2 流式/图片高度漂移**：流式增量/图片加载使高度变 → 重算 startRatio + cursor 同步；防 tick 跳变（平滑过渡）。
- **B3 轮次太少隐藏**：turns < 阈值（如 <3）→ hidden 轴（避免无意义 UI）；给阈值。
- **B4 长会话聚合 + star 过滤**：超长会话 → cluster 聚合；star 过滤模式只显 starred tick；给聚合/过滤交互。
- **B5 移动端无 hover 降级**：无 hover → 点 tick 直接跳转（长按预览或底部 sheet）；touch scrub；给降级方案。
- **B6 键盘逐轮跳转 + 屏幕阅读器**：键盘 ↑/↓（或 J/K）逐轮跳（对齐 SE-5 useTurnNav）；aria-label 每轮 + announce 跳转；焦点可达 tick。
- **B7 jump 抑制 writeback**：跳转期间 isJumping 锁，cursor 不被中途 scroll 事件写回（防抖动）；scrollend/超时解锁（对齐 SE-5）。
- **B8 hover 复用卡**：移 tick 复用同一预览卡 DOM（只换内容/位置），不销毁重建（性能 + 防闪烁）；mouse-safe 通道防移入卡消失。
- **B9 预览卡垂直 clamp**：卡在视口内垂直夹紧（不溢出顶/底）；水平向内展开（不遮消息）。
- **B10 锚点漂移校正**：message-id 锚点像素缓存失效（删除/翻页/高度变）→ 重定位；翻页 loadOlderMessages prepend → 重算 ratio。

### 章节 6 · 逐项可测验收（交付物核心）
- T1 hover 延迟：TICK_HOVER → 150-250ms 后显卡（给区间断言）；移 tick 复用同卡（DOM 不重建断言）。
- T2 预览主次：主=用户原话（保编号/换行/深色/完整），辅=AI 前 N 字（灰/截断/strip markdown）；贴内容断言。
- T3 摘要缓存：消息完成时生成缓存；hover **零实时计算**（给计算时机断言 + hover 路径无 compute）。
- T4 映射：高度加权 + min-spacing + 过密聚合；cursor 同步滚动；给位置断言。
- T5 锚点绑 id：锚点=message-id，像素只缓存；高度漂移重算（断言锚点不随像素漂）。
- T6 click jump：smooth scroll + 1-2s 高亮衰减 + jump 期间抑制 writeback（isJumping 锁断言）；落点误差 ≤ 阈值（对齐 SE-5 ≤8px）。
- T7 scrub：拖 cursor 实时预览，release settle 落位。
- T8 虚拟滚动：估算 + 二次校正（滚动到附近实测回填断言）。
- T9 流式/图片漂移：高度变 → ratio 重算 + cursor 同步，tick 平滑不跳。
- T10 隐藏/聚合/过滤：turns<阈值 hidden；长会话 cluster；star 过滤只显 starred。
- T11 移动降级：无 hover 点 tick 跳转 / touch scrub（给降级断言）。
- T12 键盘+a11y：↑/↓ 逐轮跳；aria-label + announce；焦点可达。
- T13 clamp+通道：预览卡视口内垂直夹紧 + mouse-safe 通道移入不消失。
- T14 性能：长会话（如 500 轮）hover/scroll 帧率 + 缓存命中（给实测指标项，实现卡测）。

## 4. 验收（设计文档完整性，每条贴章节原文）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 零源码/零代码/零 CSS | `git status` 只多 design/SE-4-*.md + report；贴快照 |
| V-2 | 结构+哲学 | 章节 1 track/ticks/cursor/markers/preview-card + 主用户原话辅 AI 前 N 字 + 理由；贴原文 |
| V-3 | 状态机/时序 | 章节 2 states/events/transitions + hover 延迟/复用卡/jump 抑制/scrub settle 时序；贴原文 |
| V-4 | 映射+权衡 | 章节 3 高度加权/min-spacing/聚合/锚点绑 id + 权衡表；贴原文 |
| V-5 | 字段+缓存时机 | 章节 4 per-turn 字段 + 完成时生成缓存 + 禁 hover 实时计算 + 失效策略；贴原文 |
| V-6 | 边界 B1-B10 | 章节 5 逐项覆盖；贴原文 |
| V-7 | 可测 T1-T14 | 章节 6 逐项可测（断言点/阈值/指标项）；贴原文 |
| V-8 | grounded+非实测 | 引用真实符号（buildTurnIndex/session.ts messages/id 去重/openSession/loadOlderMessages/SE-5 useTurnNav）；示意标「设计示意，非实测」；无虚构库当现状 |

## 5. 上报 / 停手

- 发现 minimap 与 SE-5 时间线锚点/useTurnNav/isJumping 锁协同矛盾 → 贴证据交主控（跨卡边界）。
- 发现虚拟滚动选型需新增第三方依赖（与「不新增依赖」冲突）→ 停，交主控裁决（自研 vs 既有）。
- 设计章节缺失/不可测 → 补齐再交。
- 本卡纯设计，供未来实现卡 + SE-0/SE-5 参考；不实现、不写代码/CSS。