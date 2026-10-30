# Design

<!-- impeccable:design-schema 1 -->

**World:** 高指定制（Quiet Precision）—— 2026-10-22 起替代「工程制图」
**Mode:** Operate —— 用户来把活干完，视觉必须让位于扫读与状态判断。

## 一句话

控制台是一套安静而精确的仪表：区块靠 1%–3% 背景色差与分层阴影分级，状态是圆角色底的章，
动效有性格 —— 拖拽过阻尼咬死，确认微回弹，反馈自熄。

## 裁决记录

依据《高定UI前端开发规范 v1.0》与用户裁决「以新规范为准，重构世界」：
旧「工程制图」的反模式清单（禁玻璃 / 禁回弹 / 禁大圆角 / 强制直角滚动条）**整体废止**；
主动装置（引线 / 印章 / 编号圆 / 图框 / 尺寸链 / 方格底纹）**保留身份、柔化重制**。
「科技黑 / 高级白」双主题命名与状态色语义（PRODUCT.md 品牌承诺）不变。

## 两套世界

| | 科技黑（dark） | 高级白（light） |
|---|---|---|
| 底 | `#0b0b0a` 微偏高级灰（禁纯黑） | `#fafafa` 暖中性纸白 |
| 表面 | `#151515` / `#1a1a19` / `#20201e` | `#fcfcfb` / `#f5f5f3` / `#efefec` |
| 分层 | 色阶差 1%–3%，区块不画 border | 同 |
| 主色 | `#60a5fa`  Precision 蓝 | `#3b82f6` 品牌蓝 |
| 主色上的字 | `#0b1220`（亮蓝底必须配深字） | `#ffffff` |
| 文字 | `#f0f0ef` / `#b4b4b3` / `#8b8b8a` / `#6b6b6a` | `#1a1a19` / `#4a4a49` / `#6a6a69` / `#858584` |
| 对比 | `--text-3` ≥ 4.5:1（承载可读元信息）；`--text-4` ≥ 3:1（只给装饰读数与发丝线） | 同 |
| 字重 | **补偿档**：normal 400 / medium 450 / semibold 550 / bold 600 | 标准档 400/500/600/700 |

## 令牌（theme.css 唯一真源）

```css
/* 圆角体系：外层 ≥ 内层（旧 2–9px 直角版退役）
   同心公式：子元素贴容器四角时，外圆角 = 子圆角 + 容器 padding；
   结果落在两档之间时优先下调内圆角到精确档（如 wp__list 12 = wp__item 4 + padding 8） */
--radius-xs: 4px;   /* 滚动条滑块、贴角列表项（井 padding 8 / 菜单 padding 4 下） */
--radius-sm: 6px;   /* 按钮、Tag、印章 */
--radius-md: 8px;   /* 输入框、小卡片 */
--radius-lg: 12px;  /* 中等卡片、下拉、表格 */
--radius-xl: 16px;  /* 大面板、弹窗 */
--radius-2xl: 24px; /* 页面级容器（按需） */

/* 三层阴影（禁单层硬阴影） */
--shadow-card; --shadow-card-hover; /* 悬浮上浮 2px + 品牌色淡影 */
--shadow-sm / --shadow-md / --shadow-lg;

/* 玻璃（解禁，但只给导航/弹窗/浮动面板，blur ≤ 24px） */
--glass-bg / --glass-border / --glass-highlight / --glass-shadow / --glass-blur: 20px;

/* 间距：4px 基数，禁止 13px/17px 野值 */
--sp-1: 4px … --sp-16: 64px;

/* 字号：正文 14px 底线；大标题 clamp 平滑缩放 */
--fs-xs: 12px … --fs-2xl: clamp;  --fs-display / --fs-h2 / --fs-h3;

/* 动效：基础档 + 两种性格 */
--dur-fast/mid/slow;
--ease-out: cubic-bezier(.215,.61,.355,1);
--ease-over: cubic-bezier(.1,.9,.2,1);    /* 拖拽：过阻尼零回弹 */
--ease-spring: cubic-bezier(.34,1.56,.64,1); /* 确认：欠阻尼微回弹 */
```

## 字体

| 角色 | 字体 | 用途 |
|---|---|---|
| 界面 | **Barlow** | 标题、正文、按钮（字重走 `--fw-*` 补偿变量） |
| 标签 | **Barlow Semi Condensed** 全大写 + 拉开字距 | 区块标题、状态章、字段名 |
| 数值 | **JetBrains Mono** + `tabular-nums` 全局锁定 | 编号、时间、路径、计数 |
| 中文 | 系统栈（Microsoft YaHei / PingFang SC） | 所有中文 |

自托管 `frontend/public/fonts/`，不依赖 CDN。**没有字体的世界换不了世界，先换令牌。**

## 签名装置（柔化重制版）

| 装置 | 旧形态 | 新形态 |
|---|---|---|
| 状态印章 `.stamp` | 1.5px 硬描边方框、直角 | 6px 圆角、色底 tint + 1px 描边；盖章动画改欠阻尼微回弹（scale 1.35→0.97→1） |
| 引线 `.leader` + 编号圆 `.callout` | 实线发丝 | 保留悬停重画（`leader-draw`），描边降 1px，圆底 surface |
| 图框 `.frame` | 直角一圈 + 方角刻线 | **整圈描边删除**（全视口 border 正是反模式），只留两枚角标，`z-index` 沉到玻璃层之下 |
| 方格底纹 `.sheet-grid` | 测量表面主角 | 降为微纹理（透明度 ≈ 2.5%/4.5%），分层靠色阶；**高级白只留 40px 主格**，8px 细格在白底读成噪点 |
| 尺寸链 `.dim-chain` | 制图标注 | 保留，用于时间轴 |

## 顶栏窄屏让位

顶栏可读优先级只有三档：**导航 > 搜索 > 其余**。`min-width:0` + `.nav` 自身横向滚动
（滚动条隐藏）保证任何宽度下导航都不会被压成逐字竖排；再往下按两档收起：

- `≤1180px`：隐藏 `CONSOLE` 副标与「实时在线」读数（状态栏已有等价信息）、搜索框收窄。
- `≤960px`：返回按钮只留箭头（**不能整个隐藏——那是回工作台的路**）、导航内边距收紧、
  搜索框只留图标 + `Ctrl K`。

## 动效层（motion.css）

**主张更新：新内容是"晕染显影"的，线状装置仍是"画出去"的。**

| 动效 | 落点 | 规格 |
|---|---|---|
| 显影 `plot-draw` / `.draw-in` | 思考链步骤、新到的助手/用户消息 | blur(6px)→0 + 2px 位移，260ms（替代旧硬裁切 clip-path） |
| 未落定 `.tail-settling` | ASR 增量识别的句尾 8 字（唯一真逐字流） | blur(1.6px) + 0.72 不透明度，说清后过渡到实 |
| 换图纸 `sheet-reveal` | 主题切换 | View Transitions 圆形揭开 380ms，从点击位置扩张；不支持时 160ms 交叉淡化 |
| 标尺 `.scroll-dimension` | main 顶部 2px 线 | 滚动进度 scaleX（信息不是装饰，reduced-motion 下保留） |
| 准星 `.xhair` | 英雄区空态 | 跟随指针两缕主色线 + 等宽读数，压在内容上自动隐藏 |
| 盖章 `stamp-press` | 状态变化时刻 | `--ease-spring` 欠阻尼微回弹（真源 theme.css） |
| 引线 `leader-draw` | 悬停重画 | 保留（theme.css） |

**已随旧世界删除**（新规范下无消费者或语义被取代，不留死规则）：
`text-reveal` 逐字打字、`plot-rule` 墨线、`.drag-item`、`.anim-spring`、`.feedback-icon` 自熄、
`.collapsible`、`.snap-scroll`、`.fade-up`、`vb-shimmer`。抽屉/浮层的过阻尼手感直接写在组件
transition 里（用 `--ease-over`），不再需要工具类。

**实现纪律**：落笔/显影只给"真正新到的"（挂载基准不变）；动画由真实状态驱动；
动画元素声明 `will-change`；`prefers-reduced-motion` 全局兜底在 theme.css §11。

## 字号的两段世界

令牌阶梯 `--fs-*` 从 12px 起，**正文 14px 是底线**。阶梯之下另设两档受控微读数：
`--fs-micro: 10px`、`--fs-nano: 9px` —— 只留给**拉丁记号与纯数字**（键帽 `ESC`、`⌘K`、
编号圆、状态码 `ACT/GO/T`、坐标读数），不再允许 8.5/9.5/10.5/11/11.5px 这类散装值。
判据只有一条：**承载决策信息的文字必须 ≥ 12px**（含错误原文、当前任务摘要、版本号下拉、
折叠按钮、数据出处注）。

汉字一律 12px 起，没有例外。批次三把这条落到运行时：`--font-cond` 的眉标、`.stamp` 状态章、
面板标题、抽屉标签、空态说明句此前都沉在 9–10px，中文在那个尺寸会糊成一团，全部提到 `--fs-xs`。
提字号后原本的 `.14em/.16em` 字距会散架，同批收到 `.06–.08em` —— 字距是字号的函数，不是常量。
唯一的中文例外是登录页右侧那台"桌面终端"插图：它画的是另一个界面，属于图形，不算界面标签。

11/11.5px 是死区 —— 汉字在这个尺寸既不算小也不算清楚，一律上提到 `--fs-xs`。

两条机器检查（都在 `frontend/scripts/`，随批次跑）：
`tokenize.mjs` 把散装 px 间距/字号吸附进网格（预览默认，`--apply` 才写盘）；
`audit-micro.mjs` 找出"装饰字号 × 中文字面量"的残留，动态文案要再靠浏览器实测补。

## 浏览器表面（theme.css）

| 表面 | 处理 |
|---|---|
| `::selection` | 品牌蓝 25%（color-mix），`color: inherit` |
| 光标 | 主色笔尖（保留） |
| 滚动条 | 8px、圆角 4px 滑块、hover 加深；`scrollbar-gutter: stable` 防抖 |
| 全局滚动 | `html { scroll-behavior: smooth }` |
| 数字 | `.mono/.num/.numeric/.count/.time/.price/td/th/output` 全 `tabular-nums` |
| 段落 | `text-wrap: pretty` + 0.01em 字距 |

## 交互层

指令在 `src/directives/interaction.ts`，规则在 `src/styles/interactions.css`：
`v-ripple` / `v-magnetic` / `v-tilt` / `v-glow` / `v-press`（五条全部保留）。
`stamp-press` 关键帧真源在 theme.css，interactions.css 不得重复定义（后声明会覆盖）。

### 六条交互铁律（2026-10-24 落地）

| # | 铁律 | 落点 |
|---|---|---|
| 1 | IME 安全回车：`isComposing / keyCode 229` 拦截 + compositionend 后 500ms 宽限（用时间戳而非 setTimeout，防后台标签页计时器节流拉长封锁） | `composables/useImeEnter.ts`，接入 ComposerBar / Tasks 回复 / Search / CommandPalette / WorkspacePicker / Memory |
| 2 | 消息流跟随：贴底 40px 内自动跟随（`behavior:'auto'`，防 html 的 smooth 打断判定）；离底 >120px 显示「跳至最新」，点击平滑滚回；ResizeObserver 盯内容层（流式增高不产生 scroll 事件） | `composables/useStreamFollow.ts` + `.jump-latest`（theme.css）；Messages 会话流与 workbench ConversationPanel 接入，通知流刻意不接（新通知 unshift 顶置，跟底语义会拽走阅读者） |
| 3 | 零布局抖动边框：`:hover/:active` 禁加 border；审计脚本 `frontend/scripts/audit-hover-border.mjs`（当前 0 硬违规） | 审计固化 |
| 4 | 同心圆角：贴角子元素满足 `外圆角 = 子圆角 + 容器 padding`；两档之间优先下调内圆角到精确档；侧贴中间块不受约束 | theme.css 令牌注释；修正 WorkspacePicker 列表井、WorkbenchSidebar 右键菜单、MultiAgentPanel 组内表格（原内>外反转） |
| 5 | 分屏交互：拖拽中透明遮罩蒙对侧；手柄双击 50/50；手柄聚焦时 Escape 复位初始宽（stopPropagation，不抢面板自己的 Esc 关闭）；松手占比 >82% 自动收起；上限按视口比例（92%）而非定值 | `composables/useSplitPane.ts`，Tasks 抽屉接入 |
| 6 | 文件名后缀保真：`grid minmax(0,1fr) auto`，基础段省略、后缀列永不截断（点号留在后缀里，故不需 8px 间隔） | `components/FileName.vue` + `utils/filename.ts`；Outputs / OutputDiff / 附件 chip 接入 |

## 状态语义（不可改，PRODUCT.md 承诺）

| 状态 | 深色 | 浅色 | 语义 |
|---|---|---|---|
| 空闲 | `#667c8d` | `#7e8a96` | 灰 |
| 执行中 | `#2fd08a` | `#0f8a5f` | 绿 |
| 等待 | `#e3a72f` | `#a86a0b` | 黄 |
| 完成 | `#5b9bff` | `#1b5fa8` | 蓝 |
| 错误 | `#ff5a47` | `#c8372d` | 红 |

## 反模式（新清单，替代旧「工程制图」清单）

- 纯黑 `#000000` 背景 → 必须微色偏高级灰
- 单层硬阴影 → 三层分层阴影
- 区块用 border 分隔 → 背景色差 + 阴影（border 只给输入类控件与表格线）
- 随意野值间距（13px/17px） → 4px 基数
- 内层圆角 > 外层圆角
- 贴角子块不满足同心公式（外 = 内 + padding）→ 内圆角下调一档补齐；
  侧贴（非贴角）的中间块不受公式约束，不必硬套
- `outline: none` 后不给 focus 环 → 必须 `box-shadow` 咬合环
- 数字区漏 `tabular-nums`（布局抖动）
- 动效无 `prefers-reduced-motion` 回退
- 玻璃拟态进列表项/卡片内（只准导航/弹窗/浮动面板，blur ≤ 24px）
- 回弹缓动用在不该回弹的地方（拖拽必须过阻尼零回弹）
- 同色嵌套（子块与父卡都是 `--surface`，分层归零）→ 子块沿色阶走一档；
  **阴影表示"浮起"，色阶差表示"嵌在里面"**，二者别同时用在同一个内层块上
- `font-size` 散装值（8.5/9.5/10.5/11/11.5px）→ 可读文字 `--fs-xs` 起，装饰读数只准 `--fs-micro`/`--fs-nano`
- 批量 CSS 值重写用 `perl -0pi` 一把梭（本仓曾因此把 129 条间距声明清空并顺带覆盖掉相邻声明）
  → 一律走行级映射、行数不变、可 diff 预览的脚本；先预览再 `--apply`

## 4px 网格的两条例外

吸附脚本只认 `padding/margin/gap`（含单侧变体）与 `font-size`，其余是几何不是间距：

1. **1–2px 的光学微调**保留原值 —— 发丝分隔、chip 的上下内边距、图框表格的 1px 缝。
   它们靠"差一点"成立，硬上 4px 反而散。`.btn` 这类横向内边距禁止向 12px 靠拢：
   横向 ≤ 纵向的按钮不像可以按的东西，需要反向吸附时手改，改完脚本不会再动它。
2. **UA 默认值要显式归零**：`button` 在 theme.css 的重置里带 `padding: 0`，
   否则没写内边距的图标按钮会继承 `1px 6px`，网格在这一刻就破了。
   Element Plus 的内部件（`.el-select__*` 的 6px gap、`.el-radio-button__inner` 的 15px 横内边距）
   在 `index.css` 桥接层收进网格，并且把它自带的常驻 outline 换成 `box-shadow` 焦点环。

## 框架元件

| 元件 | 文件 | 新世界适配 |
|---|---|---|
| 命令面板 | `components/CommandPalette.vue` | 玻璃浮层 `--radius-xl`，focus 咬合环，过阻尼开合 |
| 状态栏 | `components/AppLayout.vue` | 26px，玻璃底，服务健康点保留 |
| 通知中心 | `components/NotificationPanel.vue` | 右侧栏玻璃面板，条目 hover 色阶 |
| 任务详情抽屉 | `views/Tasks.vue` | 过阻尼拖宽（`--ease-over`），`--radius-xl` |
| 计划会签 | `components/PlanReviewDialog.vue` | 弹窗 `--radius-xl`，确认按钮 `.anim-spring` |
| 骨架屏 | `components/Skeleton.vue` | 扫光渐变（规范 §11） |
| 空态 | `components/EmptyState.vue` | 主行动按钮保留 |
| 产出对比 | `components/OutputDiff.vue` | 行号等宽，变更标柔化为圆角 4px |
| 工作简报 | `views/Reports.vue` | 清单行（№ + 状态章 + 摘要两行）+ 右侧详情面板；证据链用编号 + 成功/失败章，失败也照样展示 |
| 用量与成本 | `views/Usage.vue` | 四读数条（色阶分层，不加边框）+ flex 柱状趋势（基线代替格子底色）+ 按 Agent/模型两张表 |
| 个人中心 | `views/Profile.vue` | 顶部四格概览（任务/产出/简报/30 天 token）+ 任务预算 + 我的用量（读数 + Agent 占比条）；预算与用量限宽 640px，避免进度条像页面级进度 |
| 任务预算条 | `views/Tasks.vue` | 4px 三段色阶（主色 / 预警黄 / 超限红）+ 百分比读数；超限时给出「去个人中心调预算」的具体指引 |
| 操作许可 | `components/ToolPermissionDialog.vue` | 居中弹层（z 高于计划会签）；命令原文用 mono 块完整展示；三档按钮权重刻意不同——拒绝描边、允许一次主色、「本任务内允许」次级；Esc 与超时都按拒绝 |
| 定时任务 | `views/Schedules.vue` | 清单行（名称 + 频率胶囊 + 提示词两行 + 下次/上次）+ 操作默认半显；频率表单按时段/间隔切换字段 |

## 文件

| 文件 | 职责 |
|---|---|
| `src/styles/fonts.css` | 自托管 @font-face |
| `src/styles/theme.css` | 令牌 + 基础 + 元件 + 装置 + 无障碍兜底（唯一真源） |
| `src/styles/index.css` | 页面骨架 + Element Plus 对齐（6px 按钮 / 8px 输入 / 12 下拉 / 16 弹窗） |
| `src/styles/motion.css` | 显影 / 未落定 / 换图纸 / 标尺 / 准星 |
| `src/styles/interactions.css` | 五个交互指令的手感规则 |
| `public/fonts/` | woff2 字体文件 |
| `scripts/tokenize.mjs` | 把散装 px 间距/字号吸附进 4px 网格（预览默认，`--apply` 写盘） |
| `scripts/audit-micro.mjs` | 扫"装饰字号 × 中文字面量"残留，出候选行 |

## 页面批次进度

- [x] 令牌层 + index/motion/interactions（2026-10-22）
- [x] 全局框架：AppLayout / 命令面板 / 状态栏 / 通知中心（2026-10-22，双主题浏览器实测）
- [x] 批次一：Dashboard 工作台 + Tasks（2026-10-22，双主题浏览器实测；含文字对比度四级灰整体压深）
- [x] 批次二：Outputs / Agents / Memory / Skills（2026-10-22，双主题浏览器实测；字号收口为
      `--fs-micro`/`--fs-nano` 两档受控微读数，间距全部上 4px 网格，legacy `--verbot-*` 令牌清零）
- [x] 批次六：操作许可 / 定时任务（2026-10-24，双主题实测；新页 0 反模式）
- [x] 批次五：Profile 个人中心扩充（账号概览 / 任务预算 / 我的用量，2026-10-24，双主题实测）
- [x] 批次四：Reports 工作简报 / Usage 用量与成本（2026-10-24，双主题浏览器实测；新页 0 反模式）
- [x] 批次三：Messages / Search / Profile / Help / Login / Voice + 全量回归（2026-10-22；
      间距与字号全量吸附（`tokenize.mjs` 累计 345 条声明）、中文 12px 地板落到运行时、
      UA `button { padding: 0 }` 归零、EP 内部件在 `index.css` 桥接、`.stamp` 组件重复定义删除、
      状态色改走令牌（`Voice.vue` 的 `#22c55e` 一类写死 hex 会让浅色主题拿到深色配色）。
      双主题 × 10 路由 + 浮层实测：0 脱网格 / 0 亚 12px 中文 / 0 裸 outline / 0 未解析 var。
      Login 因会话已认证无法重新实测，只做了静态复核 + 桌面终端插图豁免）

## 已知取舍

- Barlow 为静态字重，暗色"降一档"通过 `--fw-*` 变量就近取整（450→无 450 时浏览器插值）。
- `data-theme` 属性驱动主题（非 `prefers-color-scheme`），规范中的媒体查询模板已按此适配。
- 主题切换动效依赖 View Transitions；Firefox 退回 160ms 颜色过渡。
- 旧「直角滚动条」是刻意的世界特征，现按新规范改回圆角 —— 这是有意为之的世界迁移，不是回退。
- **饱和底 + 白墨够不到 AA**：浅色 `--accent: #3b82f6` 上的白字只有 3.68:1（需 4.5:1），影响主按钮、
  头像、EP 选中态、登录 CTA 这一整类。等比加深主色到 `#2563eb` 可到 5.16:1，或按暗色那套
  「亮底配深墨」让实底改走 `--accent-contrast`。两条都会动每一页的主行动色，留给用户拍板。
  同理 `--st-idle/--st-running/--st-waiting` 在白纸上分别是 3.37 / 4.17 / 4.25:1，只在被当文字
  用时才破线（色点/描边不受 1.4.3 约束）。
- 产出版本快照 / 内容接口等后端取舍不变，见 `doc/电子规划/前端升级规划-2026-10-20.md`。
- 工作简报的 `conclusions` 当前为空：让模型"总结几条结论"很容易产出听起来对、实际无来源的话。
  宁可空着，也不给交接的人假依据；要补就得同时补「结论 → 证据」的绑定，否则不如不做。
- 用量页不折算金额：本机没有维护模型单价表，任何"估算成本"都会是编的。
- 操作许可只覆盖 `shell_exec` / `code_exec`；`file_write` 已由沙箱白名单约束，不再叠一层确认
  （否则每次落盘都要点一次，人会条件反射地点"允许"）。
- 预算护栏是**硬停**不是**挂起续跑**：超限后任务置 `waiting_input`、本轮直接结束，
  调高预算需要重新发起任务。做成"原地续跑"要保住 ReAct 的 messages 局部状态，
  当前节点结构做不到 —— 与其假装能续，不如说清楚要重跑。
- **浏览器实测的一个坑**：应用内浏览器标签处于 `visibilityState=hidden`，不产出渲染帧，
  因此 CSS `transition` 永远停在起始值 —— `getComputedStyle` 会读到**旧主题的颜色**，看起来像
  换肤失效。结构性验证时先注入 `*, *::before, *::after { transition: none !important }` 再取值。
