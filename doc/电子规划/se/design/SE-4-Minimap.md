# SE-4 设计基线 · 对话 Minimap 侧边轴

> 状态：**设计基线 v1（DESIGN ONLY，未实现）**。本文不包含实现代码、组件代码与 CSS；文中所有坐标、像素、阈值、时序均为**设计示意，非实测**。
> 依据：`doc/电子规划/se/SE-派发说明.md` §0 P4 / §3；`cards/SE-4-MINIMAP.md`；`cards/SE-0-CONTRACT.md` 动作 5（buildTurnIndex 契约）；`cards/SE-5-TIMELINE.md`（时间线锚点 / useTurnNav / isJumping 锁）。
> 交付：设计文档 + 执行报告。实现留未来卡（依赖 SE-5 基座落盘）；本卡零源码、零 CSS、零依赖。

---

## 0. 前提接地（开工现采，符号定位不按行号）

### 0.1 现状事实

| # | 事实 | 证据（开工现采） | 对本设计的影响 |
|---|---|---|---|
| G1 | **当前不存在 minimap** | `frontend/src` 与 `frontend/tests` 全量 grep `minimap` 零命中 | 全新增设计；无兼容旧 UI 负担 |
| G2 | 会话是连续单页流 | `router/index.ts` `chat/:session_id → Dashboard.vue`；`Dashboard.vue` 的 `messages` computed 把 `session_store.messages` 映射为 `WorkbenchMessage[]` 并在 `:1115` 传给 `ConversationPanel` | minimap 消费同一消息流，不做路由级翻页 |
| G3 | 滚动容器是 `.stream`（全量渲染） | `ConversationPanel.vue` 模板 `div ref="stream_ref" class="stream"`；`template v-for="(m, idx) in messages" :key="\`${m.id}-${idx}\`"`；`useStreamFollow(stream_ref)`（40px 贴底阈值 + programmatic 滚动标记） | minimap 观察 `.stream` 的 `scrollTop/scrollHeight/clientHeight`；**当前没有虚拟滚动库**（`package.json` 依赖仅 axios/element-plus/pinia/vue/vue-router） |
| G4 | 消息 id 语义 | `session.ts` `messages`(:78)；`dedupe()` 只对 `id > 0` 去重（:52-63）；`append_local_message` 本地乐观消息 `id: 0`（:约300）；`Dashboard.vue` 旧任务兜底消息 `id: -1`（messages computed 内 unshift）；实时 `applyConversation` push `to_message(data)` | **锚点必须容忍 id≤0 的临时消息**：≥1 才是持久真源；id≤0 只作 provisional，不写持久缓存 |
| G5 | 会话生命周期 | `openSession`(:174-183) 切会话清空 messages/tasks/游标；`loadOlderMessages`(:205-223) 用 `before_id` 把更早一页 **prepend** 到流首 | 切会话清 minimap 缓存；prepend 后所有像素缓存失效、ratio 全量重算（摘要/高度缓存可复用） |
| G6 | 轮次枚举契约已冻结 | SE-0 动作 5：`buildTurnIndex(messages)` 只 `role==='user'` → `{turnId, round, title, ts}`；title 清洗 strip Markdown/code→collapse whitespace→truncate 28→empty="第 N 轮" | **本文不改该契约**；minimap 的 tick 必须与该函数产出的轮次一一对应 |
| G7 | 锚点/导航将由 SE-5 提供 | SE-5 动作 4：`data-round`/`data-message-id`、`scroll-margin-top=header 高度`、`scrollIntoView smooth` + **flash 1.2s**、**isJumping 锁**（`scrollend` 或 600ms 超时解锁）、落点 **≤8px**、↑/↓ 逐轮 | minimap 的 jump/键盘/高亮**必须复用** SE-5 的同一套实现，不建第二套锁或第二套高亮 |
| G8 | 当前消息节点尚无锚点属性 | `ConversationPanel.vue` 消息模板只有 `:key` 与 `class`，未见 `data-message-id` / `data-round` | **实现依赖**：SE-5 落盘锚点属性后 minimap 才能按 id 命中；在那之前只能按序估算（目标态） |
| G9 | 收藏（star）无现状 | 全前端 grep `favorite/bookmark/收藏` 无相关实现 | `flags.star` 是**目标态字段**：无数据源时恒 false、星标过滤入口不出现（不造假） |
| G10 | 无第三方虚拟滚动 | `package.json` 无 virtual-list 类依赖；`ConversationPanel` 全量渲染 | 虚拟滚动是**目标态设计，实现卡选型**；若实现需要新增第三方依赖 → 停手交主控（派发说明 §3.7「不新增依赖」） |
| G11 | 实时 id=0 与落库 id>0 的潜在重复 | 本地乐观 `append_local_message` push `id:0`；WS `applyConversation` 再 push 落库消息（若后端回声用户消息） | **跨卡协调项 C-1**（§7.3）：索引去重属于 buildTurnIndex/SE-5 层，minimap 不私自去重，保证 tick 与 ↑/↓ 导航同源 |

### 0.2 单一真源（minimap 只做视图 + 缓存，不造第二真源）

1. **轮次枚举**：`buildTurnIndex(messages)`（SE-0 冻结）。minimap 不重新定义 `turnId/round/title/ts` 语义。
2. **锚点与跳转**：`messageId`（用户消息落库 id）是真源；像素位置只作缓存。跳转统一走 SE-5 `useTurnNav`（含 isJumping 锁、flash、≤8px 落点）。
3. **滚动几何**：`.stream` 的 `scrollTop/scrollHeight/clientHeight`；不读取、不改写 `useStreamFollow` 的贴底判定。
4. **消息增量**：`session.ts` append-only 流（`applyConversation` / `openSession` / `loadOlderMessages`）。minimap 只订阅其派生结果，不碰消息本体。

### 0.3 术语

| 术语 | 含义 |
|---|---|
| turn（轮） | 一次用户提问开启的对话单元；由 `buildTurnIndex` 的 `role==='user'` 消息界定 |
| track | 右侧 1D 索引轴本体（整段会话的纵向映射） |
| tick | 轴上的一个轮次标记（可聚合成 cluster） |
| cursor | 表示当前视口覆盖范围的滑块（不是输入光标） |
| marker | tick 上的状态徽标（star/code/error） |
| preview-card | hover / 聚焦 / 长按 tick 时向内展开的预览卡（主=用户原话，辅=AI 前 N 字） |

---

## 1. 结构 + 一句话哲学

### 1.1 结构（五件套）

```
                       会话区（.stream 滚动容器）
  ┌──────────────────────────────────────────────┬─────────┐
  │  第 1 轮 …                                    │  ●  mark │  track：整段会话的 1D 轴
  │  第 2 轮 …                                    │  │       │  ticks：每轮一个（过密→cluster）
  │  第 3 轮 …                                    │  ▣◄──────┼─ cursor：视口覆盖（当前可见段）
  │  …                                           │  │  ┌───────────────┐
  │                                              │  │  │ 预览卡（向内） │
  └──────────────────────────────────────────────┴─────────┘
                                                     ↑ markers：star / code / error
```

- **track**：右侧纵向整轴，映射整段会话（不是滚动条替代品；滚动条仍由 `.stream` 原生提供）。
- **ticks**：一轮一个；位置按内容高度加权（§3）；过密时聚合为 cluster（§3.3）。
- **cursor**：表示当前视口覆盖区间，随 `SCROLL` 同步；可拖动擦洗（§2）。
- **markers**：tick 侧边的小徽标，`star`（收藏，目标态）/ `code`（本轮回复含代码）/ `error`（本轮任务失败）。
- **preview-card**：hover/聚焦 tick 时从右缘**向内（向左）**展开；集群 hover 展开子 tick。
- 放置：会话区右缘的 **overlay**，不参与主布局宽度计算（与 SE-5 抽屉「不挤占 clientWidth」同原则）；视觉轨道宽 8px、命中区 ≥24px（触控 ≥44px，见 B5）；层级不得盖过既有 `.menu-scrim`（79）与 PET 浮窗。

### 1.2 一句话哲学

> **右侧不是目录，而是这段对话的「记忆缩略轴」：每轮一个 tick，视口一段光标；hover 先把用户的提问原话还给用户，再用 AI 的一句话帮他确认「是不是这一轮」。**

### 1.3 预览主次（用户规格，逐字遵守）

| 区域 | 内容 | 样式/行为 |
|---|---|---|
| **主（上）** | **用户原话**：完整、**保留编号**（如 `1.` `2.`）、**保留换行**、不做 Markdown 渲染（按纯文本 pre-wrap 呈现）、高对比 | **深色卡**；用户原话是视觉主体；过长时卡片内部滚动，**不截断正文**（「完整」优先） |
| **辅（下）** | **AI 回复前 N 字**（推荐 **N=120**）：先 strip Markdown（去围栏/行内代码标记/标题井号/强调符/链接语法，围栏代码块替换为「〔代码〕」），再 collapse 空白，单段截断加省略号 | **灰色弱化**、最多 2 行（超出省略） |
| 页眉 | 「第 N 轮 · HH:mm」+ markers | 小字 |
| 无回复 | 任务未完成/失败时显示真实状态（如「执行中…」「本轮失败」），不编内容 | 灰色 |

**理由（用户回忆「我问了什么」）**：检索会话时，人的记忆锚点是**自己的提问**，不是 AI 的长回答。因此用户原话必须完整、保格式、可读；AI 回复只承担「消歧/补充上下文」，用前 N 字灰色摘要即可。将 AI 摘要做完整 Markdown 渲染会喧宾夺主，也让 hover 变重。

### 1.4 与既有 UI 的关系

- 不替代 `.stream` 原生滚动条；cursor 是「会话全貌中的视口位置」投影，滚动条是操作控件，两者并存。
- 不改变 `useStreamFollow` 的贴底逻辑：minimap 发起的跳转是**用户意图**，不触发「吸底」；跳到旧轮后贴底自然为 false，符合预期。
- `prefers-reduced-motion: reduce`：跳转用即时定位（借用 SE-5 同款降级），flash 改为静态高亮 1.2s，不播动画。

---

## 2. 状态机 / 时序（交付物核心）

### 2.1 States（五态，与卡面一致）

| 状态 | 含义 | UI 表现 |
|---|---|---|
| `hidden` | 轴不渲染 | 轮次 < 3，或会话未加载/加载失败；无 tab 停靠点、无监听（仅保留 TURNS_CHANGE 判断） |
| `idle` | 轴静止 | track + ticks + markers + cursor 可见；无预览卡 |
| `hovering` | 指针/焦点停在 tick 或 cluster（或卡上） | 预览卡显示；光标仍随 SCROLL 同步 |
| `jumping` | 程序跳转进行中 | SE-5 的 isJumping=true；目标轮 flash 1.2s；cursor **忽略**中途 SCROLL 写回 |
| `scrubbing` | 拖动 cursor 擦洗 | cursor 跟随指针；预览卡显示「最近轮」；滚动按最近轮步进；松手 settle |

### 2.2 Events

| 事件 | 来源 | 说明 |
|---|---|---|
| `TICK_HOVER` | pointerenter tick / cluster / keydown 聚焦 | 请求预览；走 hover 延迟门闩 |
| `TICK_LEAVE` | pointerleave tick | 进入 leave 宽限（mouse-safe） |
| `TICK_CLICK` | click / tap / Enter / Space | 触发 `useTurnNav` 跳转到该轮 messageId |
| `CURSOR_DRAG_START` | pointerdown on cursor | 指针捕获，进入 scrubbing |
| `CURSOR_DRAG_MOVE` | pointermove | 更新 cursor 位置 → 最近轮 |
| `CURSOR_DRAG_END` | pointerup / pointercancel | 松手 settle 到最近轮 |
| `SCROLL` | `.stream` 滚动 | 非 jumping/scrubbing 时同步 cursor |
| `TURNS_CHANGE` | messages/tasks 变化（追加/定稿/替换/翻页/task 状态） | 增量重算索引与映射；跨隐藏阈值切 hidden/idle |
| `RESIZE` | 容器/窗口尺寸变化 | 重新把 ratio 映射到像素；不重算摘要 |

### 2.3 状态图（设计示意，非实测）

```
                    TURNS_CHANGE(≥3 且已加载)
        ┌────────── hidden ◄────────────────────┐
        │              │                        │
        │              ▼ TURNS_CHANGE(≥3)       │ TURNS_CHANGE(<3) / 加载失败
        │            ┌──────┐                   │
        │   ┌───────►│ idle │◄──────────────┐   │
        │   │        └──┬───┘               │   │
        │   │  TICK_HOVER│ 180ms           │   │
        │   │           ▼                  │   │
        │   │      ┌──────────┐ TICK_LEAVE │   │
        │   └──────│ hovering │──120ms+通道─┘   │
        │          └──┬───┬───┘               │
        │  TICK_CLICK │   │ TICK_CLICK        │
        │             ▼   ▼                   │
        │        ┌─────────┐                  │
        │        │ jumping │──scrollend/600ms─┤
        │        └─────────┘                  │
        │             ▲                       │
        │ CURSOR_DRAG_END(settle)             │
        │        ┌───────────┐                │
        └────────│ scrubbing │                │
   CURSOR_DRAG_START─┘                       │
        （jumping/hovering 皆可发起跳转；状态互斥，指针仍悬停时解锁回 hovering）
```

### 2.4 转移表与时序参数（推荐值 + 允许区间）

| 转移 | 触发 | 时序/条件 | 结果 |
|---|---|---|---|
| idle → hovering | `TICK_HOVER` | **延迟 180ms**（卡面区间 **150-250ms** 内选值）；期间移出或移到另一 tick → 取消/重置 | 显示预览卡 |
| hovering → hovering' | 移到另一 tick | **复用同一预览卡 DOM**：只换内容与位置，不销毁重建（不重播入场、不闪） | 内容切换 |
| hovering → idle | `TICK_LEAVE` | **宽限 120ms**；指针进入「卡/轨道间安全通道（约 12px）」或卡内 → 取消隐藏 | 预览卡隐藏（节点保活） |
| idle/hovering → jumping | `TICK_CLICK` / Enter / Space | 调 `useTurnNav.jumpTo(messageId)`：`scrollIntoView smooth` + **flash 1.2s**（位于「1-2s 高亮衰减」规格内）；置 isJumping | 目标轮进入视口 |
| jumping → idle/hovering | scrollend 或 **600ms 超时**（SE-5） | 解锁 isJumping；强制同步一次 cursor | 状态按指针恢复 |
| idle → scrubbing | `CURSOR_DRAG_START` | 指针捕获；暂停 scroll→cursor 写回 | cursor 跟随指针 |
| scrubbing → scrubbing | `CURSOR_DRAG_MOVE` | rAF 合并：更新 cursor + 最近轮；**仅当最近轮变化时**即时滚动（不做 smooth 队列）；预览卡只换内容不改 DOM 节点 | 擦洗预览 |
| scrubbing → jumping | `CURSOR_DRAG_END` | **settle**：最近轮走 `useTurnNav`（reduced-motion 时即时）→ isJumping 锁 + flash | 落位 |
| any → any | `SCROLL` | jumping/scrubbing 时**不写回 cursor**；其余 rAF 合并同步 | cursor 跟随视口 |
| any → any | `TURNS_CHANGE` | **增量重算**（§4.4）；若 hover 轮消失 → 关预览；跨阈值 → hidden/idle | 映射更新 |
| any → any | `RESIZE` | 重排像素，不重算摘要；cursor 立即重同步 | 像素更新 |

> 设计示意，非实测。所有 ms 值均需实现卡以 fake timers / 浏览器态取证（T1/T6/T7）。

### 2.5 关键时序（文字版）

**hover（防误触 + 复用卡）**
1. `pointerenter tick` → 记录 pending tick，启动 180ms 计时（不建卡）。
2. 计时到点 → 若指针仍在同一 tick/cluster → 显示预览卡（若是本会话第一次 hover，创建唯一卡节点；之后始终复用）。
3. 移到相邻 tick（未离开轴）→ 直接换内容与位置（不重置 180ms，避免「每个 tick 都等一次」的迟滞；仅当从轴外重新进入才走延迟）。
4. 移出 tick → 若 120ms 内进入安全通道/卡内 → 保持；否则隐藏。
5. 隐藏只切可见性，**不卸载节点**；下一次 hover 复用。

**jump（点击 / 键盘）**
1. 解析目标 `messageId`（tick 真源）；若该轮仅供内部估算（id≤0 临时）→ 用「最近持久轮」或本轮 DOM 节点作为落点，并在索引更新后自愈。
2. 调 `useTurnNav`（**唯一跳转入口**）：isJumping=true → smooth scroll。
3. 锁内所有 `SCROLL` 只更新「真实视口位置备份」，不写 cursor（防抖）。
4. `scrollend`/600ms → isJumping=false → cursor 强制同步一次；flash 1.2s 由 useTurnNav 负责。
5. 落点判据：目标锚点元素相对滚动容器的落点误差 **≤8px**（与 SE-5 同判据）。

**scrub（拖 cursor）**
1. `pointerdown` 命中 cursor（命中区可大于视觉高度）→ 捕获指针，进入 scrubbing。
2. `pointermove`：y → 全局比例 ratio → 最近轮（按轮次起点比例，不是 tick 像素）→ 预览卡显示该轮；若最近轮索引变化 → `useTurnNav` 的**即时滚动**（behavior:auto）到该轮（reduced-motion 恒为 auto）。
3. `pointerup`：以当前最近轮调用 smooth jump（settle）并 flash；退出 scrubbing。
4. 全程 suppress scroll→cursor 写回（cursor 是输入源，不是跟随者）。

**SCROLL（同步 cursor）**
- `cursor_h = clamp(24px, (clientHeight / scrollHeight) × track_h, track_h)`；
- `cursor_top = (scrollTop / scrollHeight) × track_h`，并 clamp 到 `[0, track_h - cursor_h]`；
- rAF 合并，每帧最多一次 DOM transform；**设计示意，非实测**。

**TURNS_CHANGE（增量重算）**
- 追加（新用户消息）→ 只新增/更新末尾 turn，不动已有 startPos（内容总高变化 → 所有 ratio 重新归一，O(n) 纯算术，摘要/高度缓存复用）。
- assistant 定稿 → 只失效该轮 replySummary + 高度缓存。
- prepend（loadOlderMessages 更早一页）→ 全部 startPos 平移、ratio 全量重算；锚点（messageId）不变。
- 删除/编辑 → 失效对应轮并重算。
- 跨阈值 `<3` → hidden；`≥3` → idle。
- 合并窗口：rAF + **80-150ms trailing**（流式高频追加时避免每 token 重排）。

---

## 3. 映射策略与权衡（交付物核心）

### 3.1 映射输入

1. `turns = buildTurnIndex(messages)`：唯一轮次枚举（turnId/round/ts）。
2. 每轮 DOM 起点：该轮的 user 消息节点（SE-5 提供 `data-message-id`/`data-round`）。
3. 每轮内容高度：从本轮起点节点到下一轮起点节点之前的累计高度（任务卡 + 用户气泡 + 思考链 + 回复）。
4. `.stream` 的 `scrollTop/scrollHeight/clientHeight`。

> 当前 `ConversationPanel` 全量渲染，高度可直接测量；**虚拟滚动是目标态**（B1），当前不存在、不得假装存在。

### 3.2 高度加权 + 最小间距（推荐算法，伪码）

```
输入: turns（升序）、每轮 startPos 与 totalH（内容像素）
1) ratio_i = clamp(startPos_i / max(1,totalH), 0, 1)
2) y_i = pad + ratio_i × (trackH − 2·pad)            // pad = 8（设计示意）
3) 单调 + 最小间距：
     y'_i = max(y_i, y'_{i−1} + MIN_TICK_GAP)          // MIN_TICK_GAP = 6px（推荐）
4) 溢出处理（内容轴不够放）：
     若 y'_last > pad + trackH−2·pad → 先聚合（§3.3），
     仍溢出 → 对 y' 做整体等比压缩，但保证相邻 ≥ MIN_TICK_GAP；
     最后把末 tick 钉在轨道底缘（不越界）。
```

- **为什么加权**：60 字的追问和 20 屏的长任务不应占同样空间；按内容高度加权，tick 的位置与「用户滚到那一段要多久」一致，回忆定位更直觉。
- **为什么还要 min-spacing**：加权会让连续短轮挤成一条线，点不中；保底间距保证可点性。
- **代价**：加权依赖高度测量；高度会漂移（流式/图片/虚拟未渲染），因此**像素只缓存**、message-id 才是锚点（§3.4）。

### 3.3 过密聚合（cluster）与展开

- **聚合判据**（推荐）：投影后相邻 tick 间距 `< 4px`，或可见 tick 数将超 **80** 个 → 把连续过密轮合并为一个 cluster。
- **cluster 外观**：一个加高 tick + 「N 轮」小字（或渐变密度条）；位置取组内加权均值。
- **hover cluster**：预览卡旁/内展开**子 tick 列表**（flyout 列），每个子 tick 用其真实 y（可超出轨道，但整体做视口 clamp）；进入子 tick → 预览切换到该轮；点击子 tick → 跳转。
- **过滤模式**（star 过滤）：只显示 matched 轮，**聚合仍按过滤后集合重新计算**；无 matched 时显示「无匹配」并给退出过滤入口（目标态，依赖 star 数据源，见 G9/B4）。
- **cursor 不受聚合影响**：cursor 始终按真实滚动几何映射，避免「短轮 clumping 把光标带歪」。

### 3.4 锚点：message-id 是唯一真源，像素只是缓存

| 数据 | 角色 | 失效条件 |
|---|---|---|
| `messageId`（user 消息落库 id>0） | **持久真源**；跳转/键盘/分享定位均以它寻址 | 仅消息被删除时失效 |
| `startPos`（内容像素偏移） | 缓存；用于 tick y 与快速估算 | 高度变化、prepend、虚拟滚动估算变化、字体/窗口变化 |
| `startRatio`（startPos/totalH） | 缓存；光标与 tick 的归一化坐标 | 同上 + 总内容高度变化 |

- 跳转解析顺序：`messageId` → 直接 `querySelector('[data-message-id="…"]')`；不存在（虚拟未挂载/锚点未就绪）→ 用 `startRatio` 估算落点 → 到位后按真实节点**二次校正**（B1/B10）。
- id≤0（本地乐观/兜底历史消息）**不得写入持久缓存**；只作为本轮临时定位，落库 id 到达后替换锚点（跨卡协调 C-1）。
- 禁止把 `offsetTop`/`scrollTop` 等像素值当持久锚点：刷新、翻页、虚拟滚动都会让它说谎。

### 3.5 权衡表（推荐 + 理由）

| 决策 | 选项 | 推荐 | 理由 |
|---|---|---|---|
| tick 分布 | 等距 vs 内容高度加权 | **加权** | 与「滚到那段要多久」一致；等距会让长轮被严重低估。代价是依赖高度测量 → 用缓存+校正兜底 |
| 最小间距 MIN_TICK_GAP | 4 / **6** / 8 px | **6px** | 4px 仍难精准点中；8px 在 600px 轨道上 70 轮就溢出（会过度聚合） |
| 聚合间距阈值 | 2 / **4** / 6 px | **4px** | 低于 4px 视觉上已无法区分；更高阈值会丢细节 |
| 同屏 tick 上限 | 60 / **80** / 120 | **80** | DOM/命中成本可控；hover 仍能覆盖常识规模的会话 |
| cursor 映射 | scrollTop/maxScroll vs **scrollTop/scrollHeight** | **scrollHeight** | cursor 高度=视口占比，底端 top+h 恰好贴合，无「到底还差一截」 |
| 跳转寻址 | 像素缓存 vs **message-id 优先** | **id 优先** | 刷新/重排/翻页后像素失效，id 恒定 |
| 预览 reply 字数 N | 80 / **120** / 160 | **120** | 灰色 2 行内可读完，足够消歧；更短易误判轮次，更长则抢主内容 |
| hover 延迟 | 100 / **180** / 250 ms | **180ms** | 低于 150 易误触；高于 250 有「卡了」感（卡面区间 150-250） |
| 摘要生成时机 | hover 实时计算 vs **完成时生成+缓存** | **完成时** | hover 实时计算会卡顿且违反用户规格铁律；缓存后 hover 只有 O(1) 查找 |
| 虚拟滚动 | 现状全量 vs **目标态选型** | **目标态（实现卡选型）** | 当前无库；不新增第三方依赖；若实现必须引库 → 停手交主控 |

---

## 4. 字段清单与缓存时机（交付物核心）

### 4.1 per-turn 字段（类型草案，非实现）

```ts
// 类型草案（供实现卡/SE-0 参考，不是实现代码）
interface MinimapTurn {
  turnId: string            // 由 buildTurnIndex 提供，不重定义
  round: number             // 1-based；与 SE-5 轮次编号同源
  messageId: number         // 锚点真源 = 该轮 user 消息落库 id（>0）；id<=0 仅临时
  userSummary: string       // 用户原话：完整、保编号/换行、不 strip markdown
  replySummary: string | null // AI 最终回复前 N 字（N=120）strip markdown；未定稿=null
  startPos: number          // 内容像素偏移缓存（非真源）
  startRatio: number        // startPos / totalContentHeight 缓存
  flags: { star: boolean; code: boolean; error: boolean }
  timestamp: string         // 该轮 user 消息 created_at（ISO）
}

// 内部缓存元数据（与对外字段分离，避免污染契约）
interface MinimapCacheMeta {
  contentKey: string        // 内容指纹（长度+首尾+id），用于判失效
  heightKey: string         // 高度指纹（测量值+视口宽度），用于判漂移
  summaryStatus: 'pending' | 'streaming' | 'ready' | 'failed'
  builtAt: number           // 设计示意：单调时间戳
}
```

字段语义：

| 字段 | 来源/派生 | 规则 |
|---|---|---|
| `turnId` | `buildTurnIndex` | 原样使用；**不新增/不改名** |
| `round` | `buildTurnIndex` | 1-based；与 SE-5 导航编号一致 |
| `messageId` | turn 对应的 user 消息 `id` | `>0` 才可持久；`0/-1` 标 provisional |
| `userSummary` | user 消息 `content` | **完整原话**，保编号/换行；不做 markdown 解析、不截断（显示溢出用卡内滚动） |
| `replySummary` | 该轮 assistant 最终消息 `content` | 完成时生成一次：strip markdown → collapse → **前 120 字** + 省略号；无回复=`null` |
| `startPos` | 本轮起点相对 `.stream__inner` 的偏移 | 仅缓存；不参与锚点判定 |
| `startRatio` | `startPos / totalContentHeight` | 仅缓存；光标/比例定位用 |
| `flags.star` | 目标态收藏源（当前不存在） | 无数据源恒 false；过滤入口隐藏（G9） |
| `flags.code` | 本轮最终回复是否含围栏代码块 | 完成时扫描一次；流式中 false |
| `flags.error` | 本轮任务终态是否失败 | 取 `session.tasks` 中该轮任务 status ∈ {`error`,`failed`}；进行中 false |
| `timestamp` | user 消息 `created_at` | 页眉 HH:mm |

### 4.2 派生路径（不改 buildTurnIndex 契约）

```
messages ──buildTurnIndex()──► [{turnId, round, title, ts}]   // SE-0 冻结，原样
                │
                ├─ zip 用户消息序列 ──► messageId / userSummary / timestamp
                ├─ 轮内 assistant 最终消息 ──► replySummary / flags.code
                ├─ session.tasks[task_id].status ──► flags.error
                └─ DOM 测量（或虚拟估算） ──► startPos / startRatio
                                              │
                                              ▼
                                    MinimapTurn[] + 缓存元数据
```

- 若未来需要让 `buildTurnIndex` 直接产出 `messageId`，必须走 SE-0 契约修订（G1 之后），本设计不擅自扩展。

### 4.3 摘要生成与缓存时机（铁律）

| 内容 | 生成时机 | 缓存 | 禁用 |
|---|---|---|---|
| `userSummary` | **用户消息到达即生成**（用户消息天然完整；id≤0 也先生成，但缓存标 provisional） | 是，按 `messageId`（provisional 按临时键） | hover 时提取/清洗 |
| `replySummary` | **assistant 最终消息定稿时生成一次**（落库 id>0 / 该轮任务进入终态） | 是 | **hover 实时计算**；流式逐 token 计算 |
| `flags.code/error` | 与 replySummary 同批计算（error 也可在任务状态变化时更新） | 是 | hover 扫描全文 |
| 高度/位置 | 布局完成后测量（ResizeObserver / rAF 后） | 是 | hover 时测量（hover 只读缓存） |
| 流式中 | `replySummary=null`、`summaryStatus='streaming'`；预览显示「回复生成中…」 | 占位 | 每 token 重算/重排索引 |

- **hover 路径**：`pointerenter tick` → **只查缓存** → 组装显示。缓存未命中（极少数：定稿事件刚到、后台尚未补算）→ 显示「摘要生成中…」，由后台调度（idle/rAF）补算，**hover 不触发计算**。
- 切会话（`openSession` 换 session_id）→ 清空本会话缓存；同会话刷新（重新拉取）→ 按 `messageId` 复用，缺失项补算。
- 缓存容量：只保留**当前会话**（会话内 500 轮 ≈ 500 × 约 200B 文本 + 元数据，可忽略；不跨会话常驻）。

### 4.4 失效矩阵（增量重算，不全量重建）

| 事件 | 摘要缓存 | 高度/位置缓存 | 索引动作 |
|---|---|---|---|
| 新 user 消息追加 | 只算新轮 userSummary | 新轮测量 | 追加 turn；ratio 全量归一（O(n) 纯算术） |
| assistant 流式增量 | **不失效、不重算**（保持 streaming 占位） | 本轮高度失效（防抖） | 不改轮次；位置微调 |
| assistant 定稿（id>0/终态） | 失效并**重算一次** replySummary/flag.code | 本轮高度重测 | 该轮局部更新 |
| 任务 status 变化（失败/取消） | 只更新 `flags.error`（不算正文摘要） | 不变 | 该轮局部更新 |
| 消息编辑/删除 | 失效该轮摘要 | 失效该轮高度 → 之后全部 startPos 平移 | 删除/替换 turn；ratio 全量重算 |
| `loadOlderMessages` prepend | 复用已有 + 新页补算 | **全部 startPos 失效**（内容上移） | ratio 全量重算；messageId 锚点不变 |
| 流式/图片高度漂移 | 不失效 | 受影响轮之后的高度/位置失效（防抖 120-200ms） | 只重算 ratio；tick 平滑过渡（B2） |
| `openSession` 切会话 | 全清 | 全清 | 重建 |
| 窗口/容器 RESIZE | 不失效 | 位置缓存失效（像素） | 只重排像素 |

- **增量而非全量**：摘要/高度缓存按 `messageId` 留存，TURNS_CHANGE 只处理发生变化的轮；ratio 归一虽是 O(n) 算术（500 轮 <1ms 量级，**设计示意非实测**），但不重跑 Markdown 清洗与文本扫描。
- 合并窗口：高频增量以 rAF + 80-150ms trailing 合并，避免流式期间每帧重排。

### 4.5 预览卡内容结构（展示顺序）

1. 页眉：`第 N 轮 · HH:mm` + markers（star/code/error）。
2. 主区：用户原话（完整、pre-wrap、保编号换行、深色底高对比；超长卡内滚动）。
3. 辅区：AI 回复前 120 字（灰、最多 2 行、省略号；strip markdown；代码块以「〔代码〕」占位）。
4. 状态行（仅未定稿/无回复）：真实任务状态（执行中/失败/已取消），不编造。

---

## 5. 边界 / 异常清单（B1-B10，逐项）

### B1 · 虚拟滚动高度估算 + 二次校正
- **现象**：目标态虚拟滚动只渲染视口附近轮次，未渲染轮没有真实高度；加权坐标会错。
- **策略**：每轮估计高度 = 该轮「类型基线」（纯文本轮/含工具轮/长回复轮）的最近实测均值；渲染后 ResizeObserver 实测回填；`startRatio` 在更新后重算。
- **校正触发**：轮进入渲染窗口、滚动停止 150ms、字体加载完成、窗口 RESIZE。
- **平滑**：校正引起的 tick 位移 ≤2px 时静默；>2px 且用户未 hover/未拖拽时用 120ms 过渡（reduced-motion 直接跳变），拖拽/跳转中延后应用。
- **现状说明**：当前 `ConversationPanel` 全量渲染，无虚拟滚动库；本节是**目标态设计，实现卡选型**，若需新增第三方依赖 → 停手交主控。

### B2 · 流式 / 图片高度漂移
- **现象**：回复流式增高、图片加载、代码块渲染完成 → 内容总高与轮高变化，tick/ratio 漂移。
- **策略**：本轮及之后的高度缓存失效（防抖 120-200ms）；只重算 ratio 与像素，不重算摘要；cursor 立即按新几何同步；tick 位置平滑（同上 ≤2px 静默）。
- **约束**：不因高度变化偷滚动焦点；用户正在 hover/scrub/jump 时延后应用位移（交互结束再校正）。

### B3 · 轮次太少隐藏
- **阈值**：`turns < 3` → `hidden`（轴不渲染、无 tab 停靠点、无监听）。
- **附加**：加载中、加载失败、空会话同样 hidden；从 hidden 回到 idle 时不做戏剧性入场（对齐 reduced-motion）。
- **理由**：2 轮的轴没有信息增益，只增加视觉噪音与误触面。

### B4 · 长会话聚合 + star 过滤
- **聚合**：§3.3（间距 <4px 或 tick >80 → cluster）。
- **star 过滤**：目标态交互（过滤开关 + 只显 starred 轮 + 空态提示）。**当前前端无收藏数据源（G9）**：实现卡须先落 star 来源；在此之前 `flags.star` 恒 false、过滤入口不渲染——**不得用假数据撑 UI**。
- **过滤后**：cluster 重新按过滤集合计算；cursor 仍按真实滚动几何；cluster hover 展开子 tick 只含 matched 轮。

### B5 · 移动端无 hover 降级
- **无 hover**：点击 tick = 直接跳转（不显示预览卡）；**长按 400ms** = 打开预览（底部 sheet，或向内浮层）。
- **scrub**：触控拖动 cursor 擦洗（pointer events + 指针捕获）；命中区 ≥44px。
- **sheet 关闭**：点外/Esc/下滑关闭；打开 sheet 不改变滚动位置。
- **不依赖 hover-only 的 marker tooltip**：marker 信息并入 aria-label 与预览卡。

### B6 · 键盘逐轮跳转 + 屏幕阅读器
- **键盘**：↑/↓ 逐轮跳转由 **SE-5 `useTurnNav` 单一处理**（minimap 不注册第二套全局快捷键，避免双触发）；tick 可 Tab 聚焦，Enter/Space 跳转。
- **a11y**：track `role="navigation"` + `aria-label="会话轮次索引"`；每 tick `aria-label="第 N 轮：{userSummary 前 20 字}{markers}"`；跳转完成通过 `aria-live="polite"` announce「已跳至第 N 轮」；focus-visible 清晰；hidden 态零 tab 停靠。
- **焦点管理**：键盘跳转后焦点留在 tick（不抢消息区焦点），Esc 从预览卡返回 tick。

### B7 · jump 抑制 writeback（isJumping 锁）
- **单一锁源**：直接读 **SE-5 `useTurnNav` 的 isJumping**；minimap 不自建第二把锁。
- **行为**：锁内 `SCROLL` 不更新 cursor；解锁（`scrollend` 或 600ms 超时）后**强制同步一次** cursor；若解锁时用户已在 hover，预览按指针位置恢复。
- **矛盾检查**：本设计不改变 useTurnNav 的 1.2s flash / 600ms / ≤8px 落点语义；minimap 只是调用方与观察方（§7.2）。

### B8 · hover 复用卡（不销毁重建）
- **实现原则**：每个会话只有**一个**预览卡实例，`hovering` 期间常驻；移 tick 只更新内容/坐标；隐藏用可见性切换，不卸载。
- **性能/体验**：避免反复挂载的布局成本与入场动画闪烁；内容更新走同一渲染管线（文本 + 位置），无重建导致的焦点丢失。
- **安全通道**：track 与卡之间保留约 12px 的连续可命中区域（卡与 track 的「桥」）；指针经过桥进入卡内不触发 leave；leave 宽限 120ms 兜底。

### B9 · 预览卡垂直 clamp + 向内展开
- **垂直**：卡中心对齐 tick；`top` clamp 到 `[12px, viewportH - cardH - 12px]`（设计示意）；卡高于视口时卡内滚动，箭头（指向 tick）跟随 clamp 偏移。
- **水平**：从右缘**向左展开**（不遮消息区的右侧留白尽量小）；卡宽 ≤320px；若左侧空间不足（窄屏）→ 缩宽或以底部 sheet 代替（B5）。
- **不遮挡**：不覆盖输入框（Composer）与顶栏；z 层级低于 79 的既有 scrim，绝不盖 PET 浮窗。
- **触控**：sheet 模式同样做顶部/底部安全区。

### B10 · 锚点漂移校正
- **真源**：`messageId`；`startPos/startRatio` 仅缓存。任何「像素变了但 id 没变」都不改变锚点语义。
- **校正触发**：节点重挂载（虚拟滚动）、字体/图片高度变化、prepend 翻页、删除/编辑、窗口 RESIZE、id 0→>0 替换。
- **缺节点**：虚拟窗口外/尚未渲染 → 用 `startRatio` 估算 → 渲染后按真实节点二次校正；若目标轮已删除 → 跳到最近存在轮并提示。
- **provisional id**：id≤0（本地乐观 `append_local_message` / 旧任务兜底 `id:-1`）不落持久缓存；落库 id 到达后替换锚点并重算该轮。
- **跨卡协调 C-1**：若「本地乐观 id=0 + 落库 id>0」同时存在，`buildTurnIndex` 可能产出两个 user turn；去重策略必须在 **SE-0/SE-5 索引层**统一裁决，minimap 不私自合并（否则 tick 与 ↑/↓ 导航不同源）。

---

## 6. 逐项可测验收（T1-T14）

> 每项给出「断言点 / 阈值 / 证据方式」。实现卡用纯函数单测 + 源码门禁 + 浏览器态（标注非真壳）；真壳由主控跑。**设计示意，非实测**。

| # | 断言点 | 阈值 / 判据 | 证据方式（实现卡） |
|---|---|---|---|
| **T1** | hover 延迟 + 复用同卡 | `TICK_HOVER` 后 **150-250ms**（实现取 180ms）才显示；移 tick **同一 DOM 节点**（`isSameNode` 为 true，挂载计数不增） | fake timers 单测（状态机/计时器）+ 源码门禁（单实例卡）+ 浏览器态 DOM 断言 |
| **T2** | 预览主次 | 主区为用户原话：编号 `1.` 保留、换行保留、**不截断**、深色高对比；辅区为 AI 前 **120 字**、灰色、≤2 行、无 `**`/反引号/井号（strip 后）、代码块→「〔代码〕」 | 纯函数（strip/截断）单测 + 浏览器态快照断言（标非真壳） |
| **T3** | 摘要完成时缓存，hover 零计算 | 100 次 hover → summary 构建调用 **0**；每轮定稿 → 构建 **恰好 1 次**；二次 hover 命中缓存 | 构建器调用计数（spy/计数器）+ 缓存命中率断言 |
| **T4** | 映射正确 | 已知轮高下：tick y 单调、相邻 ≥ **6px**；投影间距 <4px 时成 cluster；滚动 300px → cursor top 比例误差 ≤1px | 纯函数单测（映射/聚合/cursor）+ 浏览器态 |
| **T5** | 锚点绑 id，像素只缓存 | 人为改变高度/插入图片 → `messageId` 不变；跳转仍命中同一消息节点；`startRatio` 重算 | 纯函数单测 + 浏览器态 DOM 断言 |
| **T6** | click jump | smooth scroll；isJumping=true 期间 cursor 不随 SCROLL 写回；`scrollend`/600ms 解锁；落点误差 **≤8px**；flash **1.2s**（与 SE-5 同值） | 集成/浏览器态；核对 useTurnNav 锁状态 |
| **T7** | scrub | 拖 cursor 期间预览随最近轮切换；滚动按最近轮步进（无 smooth 队列）；松手 settle 到最近轮并 flash | 状态机单测 + 指针事件浏览器态 |
| **T8** | 虚拟滚动估算+校正（目标态） | 未渲染轮估算落点误差 ≤ 阈值（实现卡定，建议 ≤24px）；渲染后二次校正后 ≤2px；校正次数可观测 | 纯函数（估算）+ 浏览器态（若实现虚拟） |
| **T9** | 流式/图片漂移 | 高度 +200px → ratio/位置重算、锚点不变；tick 单帧位移 >2px 时平滑；cursor 同步 | 纯函数单测 + 浏览器态 |
| **T10** | 隐藏/聚合/过滤 | `turns<3` → hidden（DOM 无 track、tab 不可达）；500 轮 → tick/cluster 数 ≤80；star 数据源缺失 → 过滤入口不存在且不造假 | 单测 + 源码门禁 + 浏览器态 |
| **T11** | 移动降级 | 无 hover：tap → 直接跳转（无预览卡）；长按 400ms → sheet；touch 拖 cursor 可擦洗；命中区 ≥44px | 指针事件浏览器态（标非真壳） |
| **T12** | 键盘 + a11y | Tab 可达 tick；Enter 跳转；↑/↓ 每次只触发一次（单一 handler）；aria-label 含轮次+摘要+flags；aria-live 播报「已跳至第 N 轮」 | 源码门禁（单一快捷键源/aria 属性）+ 浏览器态 |
| **T13** | clamp + 通道 | 首/末 tick 的卡均在视口内（top ≥12、bottom ≤vh−12）；指针经桥/入卡不消失；离开 120ms 后隐藏 | 浏览器态 DOM 几何断言 |
| **T14** | 性能（500 轮） | hover：摘要构建 0 次、缓存命中 100%（预热后）；滚动/hover 帧 p95 **≤16ms**；TURNS_CHANGE 增量处理 **<8ms**；DOM tick ≤80；本会话缓存内存增量 ≤2MB | 浏览器态 Performance 计时/计数（标注非真壳）；真壳由主控复核 |

补充判据（实现卡门禁）：
- 纯函数单测：映射/聚合/摘要清洗/失效矩阵/比例与 cursor。
- 源码门禁（不 import `.vue`）：无 hover 计算路径、单实例预览卡、锚点属性消费、无新依赖。
- 回归：既有前端测试不回归；`vue-tsc --noEmit` clean。

---

## 7. 与 SE-0 / SE-5 的协同（跨卡边界）

### 7.1 SE-0 · buildTurnIndex
- 本设计**只消费** `buildTurnIndex(messages)`，不修改其签名/输出。
- `messageId/userSummary/replySummary/flags/startPos/startRatio/timestamp` 均为 **minimap 内部派生**，不要求 L1 变更。
- 若实现中发现必须扩展 `buildTurnIndex`，需走 SE-0 契约修订（G1 之后），**不得**在本卡或实现卡私自扩。

### 7.2 SE-5 · 锚点 / useTurnNav / isJumping
| SE-5 提供物 | minimap 用法 | 禁止 |
|---|---|---|
| `data-round` / `data-message-id` | 锚点寻址、aria 信息 | 另造一套 id 映射 |
| `scroll-margin-top` | 跳转落点 | 改滚动容器的几何 |
| `useTurnNav.jumpTo` / ↑/↓ | 唯一跳转入口 | 第二套 jump 实现 |
| `isJumping`（scrollend/600ms） | 抑制 cursor 写回、延后高度校正 | 自建第二把锁 |
| flash 1.2s / ≤8px 落点 | 高亮与验收判据 | 另一套高亮时长 |

### 7.3 开放协调项（非停手，交主控/G1-G2 对齐）
- **C-1 乐观消息重复轮**：`append_local_message` 的 `id:0` 与 `applyConversation` 的落库消息可能形成重复 user turn（若后端回声用户消息）。minimap 不私自去重；需在 SE-0/SE-5 统一索引层裁决（或确认后端不回显用户消息）。证据：`session.ts` `dedupe()` 仅 id>0、`append_local_message` id=0、`applyConversation` push。
- **C-2 star 数据源缺失**：`flags.star`/过滤为目标态；实现卡需先有收藏源，否则不渲染入口（G9）。
- **C-3 虚拟滚动选型**：目标态无第三方依赖；若实现必须引库 → 停手交主控裁决（自研 vs 改需求）。

### 7.4 不变量（实现卡必须保持）
- 只读 `.stream` 几何与消息流；不改 `session.ts` 清空/翻页/去重语义。
- 不改变 `useStreamFollow` 的贴底规则；不偷滚动焦点。
- 不引入新依赖；颜色只用既有 CSS 变量（跟随暗/亮）；深色预览卡按用户规格。
- 不盖 `.menu-scrim`(79) 与 PET 浮窗；不新增全局遮罩。

---

## 8. 非目标（本卡与未来实现卡边界）

- 本卡**不实现**、不写组件/CSS/测试；不新增路由、不改 `Dashboard.vue`/`ConversationPanel.vue`/`session.ts`。
- 不替换原生滚动条；不做 round-as-route；不改 WS 契约；不做服务端搜索。
- 不虚构虚拟滚动库、不把设计示意当实测。
- 不引用任何归档编码；不读取/回显密钥；不重启服务；不 commit。

---

## 9. 设计交底清单（供实现卡 + SE-0/SE-5 参考）

1. 实现前置：SE-5 落盘 `data-message-id`/`scroll-margin-top`/`useTurnNav`（isJumping/flash/≤8px）。
2. 新模块建议（实现卡自定名）：`minimapIndex.ts`（纯函数：映射/聚合/摘要清洗/失效）+ `MinimapRail.vue`（视图）+ 缓存 Map（会话级）。
3. 首版取舍：先做 tick+cursor+click jump+hover 预览（T1-T7/T12/T13），再补 cluster/star/虚拟估算（T8/T10/T14）。
4. 验收对齐：T6 的 ≤8px 与 isJumping 判据与 SE-5 G2 同一口径；T14 的性能项由实现卡测、主控真壳复核。