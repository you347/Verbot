# SE-4 报告 · 对话 Minimap 侧边轴（Wave1 · Lane SE-4 · 纯设计）

- 卡片：`doc/电子规划/se/cards/SE-4-MINIMAP.md`（Wave1 · 纯设计，DESIGN ONLY）
- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P4 / §3 / §6；`cards/SE-0-CONTRACT.md` 动作 5；`cards/SE-5-TIMELINE.md`
- 交付物：`doc/电子规划/se/design/SE-4-Minimap.md`（新建，497 行）+ 本报告（新建）
- 纪律：只新建上述 2 个文档；**零源码改动、零实现代码、零 CSS 规则**；不新增依赖；不重启服务；未起真壳；未读取/回显密钥；未 commit/stash/checkout/reset/clean。
- 真壳/实测：**本卡不跑**。设计文档中坐标、像素、时序、阈值均标注「设计示意，非实测」（全文 7 处标注 + T 表头声明）。

## 0. 结论速览

| # | 判据 | 结果 | 证据 |
|---|---|---|---|
| V-1 | 零源码/零代码/零 CSS | **通过** | 收尾 `git status --short` 相对开工快照只多 2 个新文档（`design/SE-4-Minimap.md`、`report/SE-4-报告.md`）；`git diff --stat` 与开工一致（仅其他 Lane 的既有改动，非本卡）；贴原文见 §1/§3 |
| V-2 | 结构 + 哲学 | **通过** | design §1（:47）：track/ticks/cursor/markers/preview-card + 主=用户原话/辅=AI 前 N 字 + 理由；原文见 §4.2 |
| V-3 | 状态机 / 时序 | **通过** | design §2（:93）：5 states + 9 events + 转移表 + hover 180ms/复用卡/mouse-safe/jump isJumping 锁/scrub settle/SCROLL 同步/TURNS_CHANGE/隐藏；原文见 §4.3 |
| V-4 | 映射 + 权衡 | **通过** | design §3（:202）：高度加权 + min-spacing 6px + cluster + 锚点 message-id（像素仅缓存）+ 10 行权衡表；原文见 §4.4 |
| V-5 | 字段 + 缓存时机 | **通过** | design §4（:268）：per-turn 字段清单 + 完成时生成缓存 + 禁止 hover 实时计算 + 失效矩阵；原文见 §4.5 |
| V-6 | 边界 B1-B10 | **通过** | design §5（:367）：B1-B10 全部逐项（标题 + 现象/策略/阈值）；原文见 §4.6 |
| V-7 | 可测 T1-T14 | **通过** | design §6（:427）：T1-T14 全表（断言点/阈值/证据方式 + 性能指标）；原文见 §4.7 |
| V-8 | grounded + 非实测 | **通过** | design §0（:9）逐条符号取证（buildTurnIndex/session.ts/dedupe/openSession/loadOlderMessages/ConversationPanel/useStreamFollow/SE-5 useTurnNav）；虚拟滚动明确标注「目标态设计，实现卡选型」；无虚构库当现状；原文见 §4.8 |

**停手条件**：未触发。**跨卡协调项 C-1/C-2/C-3** 已登记（§6），均不需要改冻结契约、不碰白名单外文件。

## 1. 工作区快照（原始输出）

### 1.1 开工快照（本卡第一步现采）

```
$ git status --short
 M .gitignore
 M backend-java/src/main/java/com/verbot/agent/service/AgentServiceImpl.java
 M backend-java/src/main/java/com/verbot/common/config/CryptoConfig.java
 M backend-java/src/main/java/com/verbot/common/util/AesUtils.java
 M scripts/verify-runtime.ps1
?? backend-java/src/test/java/com/verbot/common/
?? doc/电子规划/se/
?? scripts/provision-api-key-secret.ps1
```

- 上述改动属其他 Lane（SE-1 等）在 Wave1 的并行施工，**非本卡**；本卡未触碰其中任何文件。
- `doc/电子规划/se/` 在开工时已是 untracked 目录（已含 `SE-2-草稿状态模型.md` 等并发产物）。

### 1.2 收尾快照

```
$ git status --short
 M .gitignore
 M backend-java/src/main/java/com/verbot/agent/service/AgentServiceImpl.java
 M backend-java/src/main/java/com/verbot/common/config/CryptoConfig.java
 M backend-java/src/main/java/com/verbot/common/util/AesUtils.java
 M scripts/verify-runtime.ps1
?? backend-java/src/test/java/com/verbot/common/
?? doc/电子规划/se/
?? scripts/provision-api-key-secret.ps1

$ git status --short --untracked-files=all -- doc/电子规划/se/design doc/电子规划/se/report
?? doc/电子规划/se/design/SE-2-草稿状态模型.md
?? doc/电子规划/se/design/SE-4-Minimap.md
?? doc/电子规划/se/report/SE-1-报告.md
?? doc/电子规划/se/report/SE-2-报告.md
```

（本报告落盘后，同一过滤命令会多出 `?? doc/电子规划/se/report/SE-4-报告.md`。）

## 2. 交付与纪律自检

| 项 | 检查 | 结果 |
|---|---|---|
| 白名单 | 只新建 `design/SE-4-Minimap.md` + `report/SE-4-报告.md` | **满足** |
| 源码 | `frontend/`、`backend-java/`、`ai-python/`、`scripts/` 无本卡改动（`git status --short` 逐条比对快照） | **满足** |
| 实现代码 | 文档内仅「类型草案」「伪码」「表格」；无组件/Store/函数实现（卡片 §0.5 明确允许文字+伪码+表） | **满足** |
| CSS | 全文无 CSS 规则/选择器；只引用既有设计语义（深色卡、既有变量名、层级约束） | **满足** |
| 依赖 | 未新增任何依赖；虚拟滚动明确目标态选型（见 §4.8） | **满足** |
| 服务/真壳 | 未重启/kill、未起真壳、未起 mock、未用浏览器态冒充真机 | **满足** |
| git | 未 commit/push/stash/checkout/reset/clean | **满足** |
| 密钥 | 未读取/回显任何密钥；未写 `.run/` | **满足** |
| 归档编码 | 全文无归档编码引用 | **满足** |

## 3. V-1 · 零源码/零代码/零 CSS（证据）

- 开工→收尾的 `git status --short` 集合差：**只多 2 个新文档**（见 §1）；其余条目逐字一致。
- `git diff --stat` 收尾输出（仅其他 Lane 既有改动；本卡零 tracked 文件变更）：

```
$ git diff --stat
 .gitignore                                         |  4 ++
 .../com/verbot/agent/service/AgentServiceImpl.java |  9 ++-
 .../com/verbot/common/config/CryptoConfig.java     | 13 +++-
 .../main/java/com/verbot/common/util/AesUtils.java | 69 ++++++++++++++++++++--
 scripts/verify-runtime.ps1                         | 35 +++++++++--
 5 files changed, 118 insertions(+), 12 deletions(-)
```

- 归属说明：以上 5 个 tracked 文件在**开工快照中已存在同样改动**（SE-1 运维修复面），本卡全程只使用新建文档写入，未编辑任何源码/样式/脚本。

## 4. 验收逐条（贴设计原文）

### 4.1 V-1

见 §3。

### 4.2 V-2 · 结构与哲学（design §1，:47）

> **track**：右侧纵向整轴，映射整段会话（不是滚动条替代品；滚动条仍由 `.stream` 原生提供）。
> **ticks**：一轮一个；位置按内容高度加权（§3）；过密时聚合为 cluster（§3.3）。
> **cursor**：表示当前视口覆盖区间，随 `SCROLL` 同步；可拖动擦洗（§2）。
> **markers**：tick 侧边的小徽标，`star`（收藏，目标态）/ `code`（本轮回复含代码）/ `error`（本轮任务失败）。
> **preview-card**：hover/聚焦 tick 时从右缘**向内（向左）**展开；集群 hover 展开子 tick。

> **右侧不是目录，而是这段对话的「记忆缩略轴」：每轮一个 tick，视口一段光标；hover 先把用户的提问原话还给用户，再用 AI 的一句话帮他确认「是不是这一轮」。**

> | **主（上）** | **用户原话**：完整、**保留编号**（如 `1.` `2.`）、**保留换行**、不做 Markdown 渲染（按纯文本 pre-wrap 呈现）、高对比 | **深色卡**；用户原话是视觉主体；过长时卡片内部滚动，**不截断正文**（「完整」优先） |
> | **辅（下）** | **AI 回复前 N 字**（推荐 **N=120**）：先 strip Markdown（去围栏/行内代码标记/标题井号/强调符/链接语法，围栏代码块替换为「〔代码〕」），再 collapse 空白，单段截断加省略号 | **灰色弱化**、最多 2 行（超出省略） |

> **理由（用户回忆「我问了什么」）**：检索会话时，人的记忆锚点是**自己的提问**，不是 AI 的长回答。因此用户原话必须完整、保格式、可读；AI 回复只承担「消歧/补充上下文」，用前 N 字灰色摘要即可。将 AI 摘要做完整 Markdown 渲染会喧宾夺主，也让 hover 变重。

### 4.3 V-3 · 状态机/时序（design §2，:93）

States（§2.1 原文要点）：

> `hidden` 轴不渲染（轮次 < 3，或会话未加载/加载失败）
> `idle` 轴静止；track + ticks + markers + cursor 可见；无预览卡
> `hovering` 指针/焦点停在 tick 或 cluster（或卡上）；预览卡显示
> `jumping` 程序跳转进行中；SE-5 的 isJumping=true；目标轮 flash 1.2s；cursor **忽略**中途 SCROLL 写回
> `scrubbing` 拖动 cursor 擦洗；cursor 跟随指针；预览卡显示「最近轮」；滚动按最近轮步进；松手 settle

Events（§2.2）：`TICK_HOVER` / `TICK_LEAVE` / `TICK_CLICK` / `CURSOR_DRAG_START` / `CURSOR_DRAG_MOVE` / `CURSOR_DRAG_END` / `SCROLL` / `TURNS_CHANGE` / `RESIZE`。

转移与时序（§2.4 原文摘录）：

> | idle → hovering | `TICK_HOVER` | **延迟 180ms**（卡面区间 **150-250ms** 内选值）；期间移出或移到另一 tick → 取消/重置 | 显示预览卡 |
> | hovering → hovering' | 移到另一 tick | **复用同一预览卡 DOM**：只换内容与位置，不销毁重建（不重播入场、不闪） | 内容切换 |
> | hovering → idle | `TICK_LEAVE` | **宽限 120ms**；指针进入「卡/轨道间安全通道（约 12px）」或卡内 → 取消隐藏 | 预览卡隐藏（节点保活） |
> | idle/hovering → jumping | `TICK_CLICK` / Enter / Space | 调 `useTurnNav.jumpTo(messageId)`：`scrollIntoView smooth` + **flash 1.2s**（位于「1-2s 高亮衰减」规格内）；置 isJumping | 目标轮进入视口 |
> | jumping → idle/hovering | scrollend 或 **600ms 超时**（SE-5） | 解锁 isJumping；强制同步一次 cursor | 状态按指针恢复 |
> | scrubbing → jumping | `CURSOR_DRAG_END` | **settle**：最近轮走 `useTurnNav`（reduced-motion 时即时）→ isJumping 锁 + flash | 落位 |
> | any → any | `SCROLL` | jumping/scrubbing 时**不写回 cursor**；其余 rAF 合并同步 | cursor 跟随视口 |
> | any → any | `TURNS_CHANGE` | **增量重算**（§4.4）；若 hover 轮消失 → 关预览；跨阈值 → hidden/idle | 映射更新 |

时序段落（§2.5）：hover 防误触/复用卡、jump 唯一入口 useTurnNav + isJumping 抑制 writeback + ≤8px 落点、scrub 拖拽即时滚动 + 松手 settle、SCROLL 同步 cursor、TURNS_CHANGE 增量重算，均已逐条给出。

### 4.4 V-4 · 映射与权衡（design §3，:202）

> **为什么加权**：60 字的追问和 20 屏的长任务不应占同样空间；按内容高度加权，tick 的位置与「用户滚到那一段要多久」一致，回忆定位更直觉。
> **为什么还要 min-spacing**：加权会让连续短轮挤成一条线，点不中；保底间距保证可点性。

> - **聚合判据**（推荐）：投影后相邻 tick 间距 `< 4px`，或可见 tick 数将超 **80** 个 → 把连续过密轮合并为一个 cluster。
> - **hover cluster**：预览卡旁/内展开**子 tick 列表**（flyout 列），每个子 tick 用其真实 y（可超出轨道，但整体做视口 clamp）；进入子 tick → 预览切换到该轮；点击子 tick → 跳转。

> | `messageId`（user 消息落库 id>0） | **持久真源**；跳转/键盘/分享定位均以它寻址 | 仅消息被删除时失效 |
> | `startPos`（内容像素偏移） | 缓存；用于 tick y 与快速估算 | 高度变化、prepend、虚拟滚动估算变化、字体/窗口变化 |
> | `startRatio`（startPos/totalH） | 缓存；光标与 tick 的归一化坐标 | 同上 + 总内容高度变化 |

权衡表（§3.5，10 行完整表；推荐值摘录）：

> | tick 分布 | 等距 vs 内容高度加权 | **加权** | … |
> | 最小间距 MIN_TICK_GAP | 4 / **6** / 8 px | **6px** | … |
> | 聚合间距阈值 | 2 / **4** / 6 px | **4px** | … |
> | 同屏 tick 上限 | 60 / **80** / 120 | **80** | … |
> | cursor 映射 | scrollTop/maxScroll vs **scrollTop/scrollHeight** | **scrollHeight** | … |
> | 跳转寻址 | 像素缓存 vs **message-id 优先** | **id 优先** | … |
> | 预览 reply 字数 N | 80 / **120** / 160 | **120** | … |
> | hover 延迟 | 100 / **180** / 250 ms | **180ms** | … |
> | 摘要生成时机 | hover 实时计算 vs **完成时生成+缓存** | **完成时** | … |
> | 虚拟滚动 | 现状全量 vs **目标态选型** | **目标态（实现卡选型）** | … |

### 4.5 V-5 · 字段与缓存时机（design §4，:268）

字段（§4.1 类型草案原文）：

> `turnId` / `round` / `messageId` / `userSummary` / `replySummary` / `startPos` / `startRatio` / `flags{star,code,error}` / `timestamp`

> | `userSummary` | user 消息 `content` | **完整原话**，保编号/换行；不做 markdown 解析、不截断（显示溢出用卡内滚动） |
> | `replySummary` | 该轮 assistant 最终消息 `content` | 完成时生成一次：strip markdown → collapse → **前 120 字** + 省略号；无回复=`null` |

缓存时机（§4.3 原文）：

> | `userSummary` | **用户消息到达即生成**（用户消息天然完整；id≤0 也先生成，但缓存标 provisional） | 是，按 `messageId`（provisional 按临时键） | hover 时提取/清洗 |
> | `replySummary` | **assistant 最终消息定稿时生成一次**（落库 id>0 / 该轮任务进入终态） | 是 | **hover 实时计算**；流式逐 token 计算 |

> **hover 路径**：`pointerenter tick` → **只查缓存** → 组装显示。缓存未命中（极少数：定稿事件刚到、后台尚未补算）→ 显示「摘要生成中…」，由后台调度（idle/rAF）补算，**hover 不触发计算**。

失效矩阵（§4.4）：新 user 消息 / assistant 流式增量 / 定稿 / 任务状态变化 / 编辑删除 / `loadOlderMessages` prepend / 高度漂移 / 切会话 / RESIZE 共 9 行，逐行给出摘要缓存、高度缓存与索引动作；并声明「增量而非全量：摘要/高度缓存按 `messageId` 留存」。

### 4.6 V-6 · 边界 B1-B10（design §5，:367）

十项标题与核心策略原文摘录：

> **B1 · 虚拟滚动高度估算 + 二次校正**：估计高度 = 该轮「类型基线」的最近实测均值；渲染后 ResizeObserver 实测回填；…**目标态设计，实现卡选型**，若需新增第三方依赖 → 停手交主控。
> **B2 · 流式 / 图片高度漂移**：本轮及之后的高度缓存失效（防抖 120-200ms）；只重算 ratio 与像素，不重算摘要；cursor 立即按新几何同步；tick 位置平滑（同上 ≤2px 静默）。
> **B3 · 轮次太少隐藏**：`turns < 3` → `hidden`（轴不渲染、无 tab 停靠点、无监听）。
> **B4 · 长会话聚合 + star 过滤**：聚合 §3.3；star 过滤为目标态交互；**当前前端无收藏数据源**：在此之前 `flags.star` 恒 false、过滤入口不渲染——**不得用假数据撑 UI**。
> **B5 · 移动端无 hover 降级**：点击 tick = 直接跳转；**长按 400ms** = 打开预览（底部 sheet）；触控拖动 cursor 擦洗；命中区 ≥44px。
> **B6 · 键盘逐轮跳转 + 屏幕阅读器**：↑/↓ 由 **SE-5 `useTurnNav` 单一处理**（minimap 不注册第二套全局快捷键）；tick 可 Tab 聚焦，Enter/Space 跳转；aria-live 播报。
> **B7 · jump 抑制 writeback（isJumping 锁）**：直接读 **SE-5 `useTurnNav` 的 isJumping**；minimap 不自建第二把锁；锁内 `SCROLL` 不更新 cursor。
> **B8 · hover 复用卡（不销毁重建）**：每个会话只有**一个**预览卡实例；移 tick 只更新内容/坐标；隐藏用可见性切换，不卸载；track 与卡之间保留约 12px 安全通道。
> **B9 · 预览卡垂直 clamp + 向内展开**：`top` clamp 到 `[12px, viewportH - cardH - 12px]`；从右缘**向左展开**；z 层级低于 79 的既有 scrim，绝不盖 PET 浮窗。
> **B10 · 锚点漂移校正**：`messageId` 真源；校正触发（节点重挂载/字体图片高度/prepend/删除编辑/RESIZE/id 0→>0）；缺节点用 `startRatio` 估算后二次校正；provisional id≤0 不落持久缓存。

### 4.7 V-7 · 可测 T1-T14（design §6，:427）

完整表已在 design §6 落地（14 行）。关键阈值摘录：

> **T1** `TICK_HOVER` 后 **150-250ms**（实现取 180ms）才显示；移 tick **同一 DOM 节点**（`isSameNode` 为 true，挂载计数不增）。
> **T2** 主区编号 `1.` 保留、换行保留、**不截断**、深色高对比；辅区 AI 前 **120 字**、灰色、≤2 行、无 Markdown 标记残留。
> **T3** 100 次 hover → summary 构建调用 **0**；每轮定稿 → 构建 **恰好 1 次**。
> **T4** tick y 单调、相邻 ≥ **6px**；投影间距 <4px 时成 cluster；滚动 300px → cursor top 比例误差 ≤1px。
> **T5** 改变高度 → `messageId` 不变；跳转仍命中同一消息节点。
> **T6** isJumping 锁内 cursor 不随 SCROLL 写回；**≤8px** 落点；flash **1.2s**（与 SE-5 同值）。
> **T7** 拖 cursor 预览随最近轮切换；松手 settle 并 flash。
> **T8** 虚拟估算落点误差（实现卡定，建议 ≤24px）；渲染后二次校正 ≤2px。
> **T9** 高度 +200px → ratio/位置重算、锚点不变；tick 单帧位移 >2px 时平滑。
> **T10** `turns<3` → hidden；500 轮 → tick/cluster 数 ≤80；star 缺源 → 过滤入口不存在且不造假。
> **T11** tap → 直接跳转；长按 400ms → sheet；命中区 ≥44px。
> **T12** Tab 可达 tick；Enter 跳转；↑/↓ 每次只触发一次（单一 handler）；aria-live 播报。
> **T13** 首/末 tick 的卡均在视口内（top ≥12、bottom ≤vh−12）；指针经桥/入卡不消失。
> **T14** hover 摘要构建 0 次、缓存命中 100%（预热后）；滚动/hover 帧 p95 **≤16ms**；TURNS_CHANGE 增量处理 **<8ms**；DOM tick ≤80；会话缓存内存增量 ≤2MB。

### 4.8 V-8 · grounded + 非实测（design §0，:9）

> | G1 | **当前不存在 minimap** | `frontend/src` 与 `frontend/tests` 全量 grep `minimap` 零命中 |
> | G3 | 滚动容器是 `.stream`（全量渲染） | `ConversationPanel.vue` `div ref="stream_ref" class="stream"`；**当前没有虚拟滚动库**（`package.json` 依赖仅 axios/element-plus/pinia/vue/vue-router） |
> | G4 | 消息 id 语义 | `session.ts` `dedupe()` 只对 `id > 0` 去重；`append_local_message` 本地乐观消息 `id: 0`；`Dashboard.vue` 旧任务兜底 `id: -1` |
> | G5 | 会话生命周期 | `openSession` 切会话清空；`loadOlderMessages` 用 `before_id` **prepend** |
> | G6 | 轮次枚举契约已冻结 | SE-0 动作 5：`buildTurnIndex(messages)` 只 `role==='user'` → `{turnId, round, title, ts}`；**本文不改该契约** |
> | G7 | 锚点/导航将由 SE-5 提供 | SE-5：`data-round`/`data-message-id`、`scroll-margin-top`、`scrollIntoView smooth` + flash 1.2s、**isJumping**（scrollend/600ms）、落点 **≤8px** |
> | G10 | 无第三方虚拟滚动 | `package.json` 无 virtual-list 依赖；**目标态设计，实现卡选型**；若需新增依赖 → 停手交主控 |

非实测标注：`grep -c "设计示意，非实测\|设计示意（非实测）\|标非真壳"` = **7**；T 表头另有「设计示意，非实测」声明。

与 SE-5 对齐（design §7.2 原文）：

> | SE-5 提供物 | minimap 用法 | 禁止 |
> | `useTurnNav.jumpTo` / ↑/↓ | 唯一跳转入口 | 第二套 jump 实现 |
> | `isJumping`（scrollend/600ms） | 抑制 cursor 写回、延后高度校正 | 自建第二把锁 |
> | flash 1.2s / ≤8px 落点 | 高亮与验收判据 | 另一套高亮时长 |

## 5. 章节—验收对照（行号现采）

| 章节 | 行号 | 对应验收 |
|---|---|---|
| §0 前提接地 | :9 | V-8 |
| §1 结构 + 哲学 | :47 | V-2 |
| §2 状态机 / 时序 | :93 | V-3 |
| §3 映射策略与权衡 | :202 | V-4 |
| §4 字段清单与缓存时机 | :268 | V-5 |
| §5 边界 B1-B10 | :367 | V-6 |
| §6 可测 T1-T14 | :427 | V-7 |
| §7 与 SE-0/SE-5 协同 | :455 | V-8 / 协同 |
| §8 非目标 | :484 | 纪律 |
| §9 设计交底清单 | :493 | 实现卡参考 |

## 6. 停手检查与跨卡协调

### 6.1 停手条件

| 条件 | 是否触发 | 说明 |
|---|---|---|
| 需改 SE-0 冻结契约 / 新事件 / 新依赖 | **否** | 只消费 `buildTurnIndex`；未新增依赖；虚拟滚动选型留给实现卡，若届时需第三方依赖则按派发说明 §3.7 停手 |
| 与 SE-5 锚点/useTurnNav/isJumping 矛盾 | **否** | 设计明确复用其 jump/flash/isJumping/≤8px；未定义第二套锁或第二套高亮 |
| 需碰白名单外文件 | **否** | 只新建 2 个文档 |
| 需读取/回显密钥 / 重启服务 / 起真壳 | **否** | 全程未做 |
| 章节缺失 / 不可测 | **否** | §1-§6 完整；T1-T14 均有断言点/阈值/证据方式 |

### 6.2 跨卡协调项（非停手，交主控/G1-G2 对齐）

- **C-1 乐观消息重复轮**：`append_local_message` 的 `id:0` 与 WS 落库回声可能形成重复 user turn；`dedupe()` 仅处理 id>0。设计规定：minimap 不私自去重，须与 SE-5 `buildTurnIndex` 输出同源；若需去重，在 SE-0/SE-5 索引层统一裁决。
- **C-2 star 数据源缺失**：`flags.star` 与 star 过滤为目标态；实现卡需先落收藏源，否则不渲染入口（不以假数据撑 UI）。
- **C-3 虚拟滚动选型**：当前无库、全量渲染；目标态若必须引第三方 → 停手交主控（自研 vs 改需求）。

## 7. 交付物校验

| 文件 | 状态 | 备注 |
|---|---|---|
| `doc/电子规划/se/design/SE-4-Minimap.md` | 新建 | 497 行；§1-§6 齐全；7 处非实测标注 |
| `doc/电子规划/se/report/SE-4-报告.md` | 新建 | 本文件 |

**不 commit。**