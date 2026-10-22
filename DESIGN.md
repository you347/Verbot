# Design

<!-- impeccable:design-schema 1 -->

**World:** 工程制图（Technical Drawing）
**Mode:** Operate —— 用户来把活干完，视觉必须让位于扫读与状态判断。

## 一句话

控制台是一张正在绘制的图纸：结构靠线的粗细分级，信息靠引线标注定位，状态是一枚盖在记录上的章。

## 两套世界

| | 科技黑（dark） | 高级白（light） |
|---|---|---|
| 底 | `#060b12` 深蓝黑（蓝图） | `#f5f6f7` 冷纸白（绘图纸） |
| 表面 | `#0a1119` / `#0e1721` / `#13202c` | `#ffffff` / `#f2f4f6` / `#e9edf0` |
| 线 | `rgba(110,175,215,.13)` 蓝调发丝 | `rgba(16,26,38,.11)` 蓝墨发丝 |
| 主色 | `#4fc3e8` 蓝图青 | `#1b5fa8` 制图蓝 |
| 主色上的字 | `#04121a`（亮青底必须配深字） | `#ffffff` |
| 强调 | 状态色是唯一高饱和 | 同 |
| 性格 | 夜间绘图台，线在暗底上发蓝光 | 白天绘图桌，纸冷、墨细 |

两套不是反色映射：深色的线偏青（蓝图晒图），浅色的线偏蓝墨（绘图笔）。状态色语义在两套里一致。

## 令牌

```css
/* 线宽分级：这是本世界唯一的层级手段 */
--line-hair: 1px;   /* 分隔、网格 */
--line-main: 2px;   /* 分区、页头收口 */

/* 圆角：制图是直角世界，只留消解生硬的量 */
--radius-xs: 2px;  --radius-sm: 3px;  --radius-md: 5px;
--radius-lg: 7px;  --radius-xl: 9px;

/* 字号：正文 14px 是底线 */
--fs-xs: 12px;  --fs-sm: 13px;  --fs-base: 14px;  --fs-md: 15px;
--fs-lg: 17px;  --fs-xl: 21px;  --fs-2xl: 26px;

/* 间距：4px 基数，模块只跨整数格 */
--sp-1: 4px; --sp-2: 8px; --sp-3: 12px; --sp-4: 16px;
--sp-5: 20px; --sp-6: 24px; --sp-8: 32px; --sp-10: 40px;

/* 网格（图纸方格） */
--grid-line: rgba(...);         /* 8px 细格 */
--grid-line-strong: rgba(...);  /* 40px 粗格 */
--ink-line: rgba(...);          /* 制图主线：比正文弱、比边框强 */
--hatch: rgba(...);             /* 剖面斜线填充 */

/* 动效：短、准、不弹 */
--dur-fast: 110ms; --dur-mid: 190ms; --dur-slow: 300ms;
--ease-out: cubic-bezier(.16,1,.3,1);
--ease-stamp: cubic-bezier(.16,1,.3,1);  /* 盖章：纯减速，不用弹性 */
```

## 字体

| 角色 | 字体 | 用途 |
|---|---|---|
| 界面 | **Barlow** | 标题、正文、按钮 |
| 标签 | **Barlow Semi Condensed** 600，`letter-spacing: .14–.16em`，全大写 | 区块标题、状态章、字段名 |
| 数值 | **JetBrains Mono** | 编号、时间、路径、计数 |
| 中文 | 系统栈（Microsoft YaHei / PingFang SC） | 所有中文 |

全部自托管在 `frontend/public/fonts/`（36 个 woff2 子集，458 KB），`src/styles/fonts.css` 声明。**不依赖任何 CDN。**

## 签名装置

### 1. 引线标注（Leader callout）
编号圆（`.callout`，20px 圆形描边 + 等宽数字）用一条发丝线（`.leader`）连到它标注的内容。悬停整行时，引线从圆点重新"画"出去（`scaleX(0)→(1)`，300ms），编号圆同时转主色。

```css
.rec-row:hover .leader { animation: leader-draw 300ms var(--ease-out) both; background: var(--accent); }
```

### 2. 状态印章（Status stamp）
状态不是圆点，是一枚盖上去的章：`1.5px` 描边方框、全大写、字距拉开、`opacity: .94`。

**状态变化时真的会盖章**：`StatusDot` / `StatusBadge` 内 `watch(() => props.status)`，变化后下一帧加 `.is-stamping`，播放 `stamp-press`（`scale(1.45) → 1` + 旋转归零，300ms 纯减速），`animationend` 时移除类。首次渲染不触发 —— 一进页面满屏盖章是噪音。

```html
<span class="stamp is-running is-stamping">执行中</span>
```

### 3. 尺寸链（Dimension chain）
时间轴用制图标注表示：一条主线 + 向下的刻度 + 等宽时间标签（`.dim-chain`）。

### 4. 图框与标题栏
视口内一圈 `1px` 细线 + 四角刻线（`.frame`）。工作台右下角是标题栏：记录数 / 视图 / 通道 / 日期，2×2 细线格。

### 5. 图纸方格
页面底、中间区、登录页左栏都铺 8px/40px 双级方格。这是**测量表面**的网格，不是装饰性背景 —— 本世界本身就是蓝图。

## 框架元件（2026-10-20 第一期）

| 元件 | 文件 | 规格 |
|---|---|---|
| **命令面板** | `components/CommandPalette.vue` | `Ctrl/⌘+K` 唤起；680px 居中、`border-top: 2px 主线`；结果分组（动作 / 页面 / 最近 / 任务 / 智能体 / 产出 / 技能 / 对话）；`↑↓` 选择、`↵` 打开、`ESC` 关闭；本地实体即时过滤，远端内容走 `/search` 防抖 220ms；最近访问存 `localStorage` |
| **状态栏** | `components/AppLayout.vue` | 26px 高；`API`（20s 探针 + 往返延迟）/ `实时通道` / `执行中 N` / `未读 N`；右侧 `Ctrl K 命令面板` + 用户 + `LOCAL` |
| **通知中心** | `components/NotificationPanel.vue` | 380px 右侧栏，`top: 54px / bottom: 26px`；未读在前 + 左侧主色条；类型角标 `ERR / DONE / WAIT`；点条目标记已读并跳任务；`ESC` 关闭 |
| **任务详情抽屉** | `views/Tasks.vue` | 440px（可拖 360–720，宽度存 localStorage）；`↑↓` 上一条/下一条、`ESC` 关闭；关闭时路由退回 `/tasks`，URL 与界面一致；抽屉内字段栏自动降到 2 列 |

新增令牌依赖：无（全部复用既有令牌）。

## 动效层：绘图机落笔（2026-10-22）

**主张：内容是被画上去的，不是淡入的。**

技术制图的过程是先落笔再成形 —— 一条发丝线从左到右划过纸面，被它划过的部分才显出内容。
所以本项目所有"新内容出现"都用 `clip-path` 从左向右揭开，前面带一条墨线，
而不是通用的 fade + translateY。规则在 `src/styles/motion.css`。

| 动效 | 落点 | 规格 | 为什么不是装饰 |
|---|---|---|---|
| **落笔** `plot-draw` | 思考链步骤、新到的会话消息 | `inset(0 100% 0 0)` → `inset(0)`，260ms | 产品的核心价值是"过程可见"；流式到达的过程本身该有形态 |
| **换图纸** `sheet-reveal` | 主题切换按钮 | View Transitions，从按钮位置 `circle(0)` → `circle(最远角)`，380ms | 用户每天切主题；两张纸是两套世界，该有"换"的动作 |
| **标尺** `scroll-dimension` | `main` 顶部 2px 线 | `scaleX` = 滚动进度，rAF 节流 | 长清单里回答"我在哪"，是信息不是动效 |
| **准星** `xhair` | 工作台英雄区空白方格 | 两缕 26% 主色线 + 等宽坐标读数 | CAD 里指针就是测量工具；只在空白处出现，压在内容上就是噪音 |
| **数值落定** `numeral-settle` | 状态栏读数 | 140ms 纵向 0.5em | 只是确认，不是叙事 |

**两条实现纪律**：

1. **落笔只给"真正新到的"**。打开历史任务时整屏消息同时挂载 —— 那时全部播放是噪音。
   `ConversationPanel` 记录挂载时的最后一条 id，只有 id 变化的那条才播动画；切任务时重置基准。
2. **动画必须由真实状态驱动**。主题动效由 `startViewTransition` 包住真实的 `toggleTheme()`，
   不伪造中间态；盖章同理（见上文）。做不到的事就不假装 —— 不支持 VT 的浏览器退回 160ms 颜色过渡。

**减弱动效**：`prefers-reduced-motion` 下去掉裁切与准星、保留标尺与状态色 —— 减少的是运动，不是信息。

## 浏览器表面

这些是"你没画但会一起出货"的部分，默认值属于任何设计系统，唯独不属于本项目。
规则在 `theme.css` 的「浏览器表面」段。

| 表面 | 处理 |
|---|---|
| 文字选中 `::selection` | 主色 26% 薄墨 + 正文色 |
| 光标 `caret-color` | 主色（笔尖） |
| 滚动条 | **直角**滑槽 + 发丝描边（原先 999px 胶囊属于上一个世界，已改）；Firefox 走 `scrollbar-width: thin` |
| 链接下划线 | `text-underline-offset: 2px` + 1px 粗细 |
| 数字 | `.mono / td / th / output` 全部 `tabular-nums`，数值变化不左右抖 |

## 交互层（"明显有手感"）

指令在 `src/directives/interaction.ts`，规则在 `src/styles/interactions.css`，`main.ts` 全局注册。

| 指令 | 效果 | 参数 |
|---|---|---|
| `v-ripple` | 点击从落点扩散一圈，像墨点落在纸上 | — |
| `v-magnetic` | 指针在元素内时元素朝指针偏移 | 偏移上限 px（默认 6） |
| `v-tilt` | 卡片朝指针轻微翻转（3D） | 角度上限 deg（默认 3） |
| `v-glow` | 一圈很淡的主色光跟着指针走 | — |
| `v-press` | 按下时给元素加 `.is-pressed` | — |

**实现约束（踩过的坑）**：
1. JS 只写 CSS 变量（`--fx-mx` / `--fx-ry` / `--fx-gx`），`transform` 留给 CSS —— 否则与 `:active` 打架。
2. 清理函数必须存**数组**：同一元素常同时挂 `v-tilt` 与 `v-glow`，单函数存储会让后挂的销毁前者的监听（倾斜静默失效）。
3. 带 `v-tilt` 的元素不能用位移动画：`animation` 的 `fill` 会永久压住 `transform`。用 `.anim-fade-only`（只动 opacity）。
4. 带 `v-tilt` 的元素不要在 `:hover` 里写 `transform`（如 `translateY(-1px)`），会压住倾斜。

## 状态语义（不可改）

| 状态 | 深色 | 浅色 | 语义 |
|---|---|---|---|
| 空闲 | `#667c8d` | `#7e8a96` | 灰 |
| 执行中 | `#2fd08a` | `#0f8a5f` | 绿 |
| 等待 | `#e3a72f` | `#a86a0b` | 黄 |
| 完成 | `#5b9bff` | `#1b5fa8` | 蓝 |
| 错误 | `#ff5a47` | `#c8372d` | 红 |

## 反模式（本项目禁止）

- 胶囊圆角（`999px`）—— 属于上一个视觉世界
- 弥散光晕、玻璃拟态、旋转渐变边框
- 渐变文字
- 弹性 / 回弹缓动
- 主色实底 + 白字（深色主题下对比度仅 1.8:1，必须用 `--accent-contrast`）
- 圆点当状态图标（用印章或方形色标）
- 组件里直接写动画类名而不走 `watch`：盖章必须由状态变化驱动，不能由挂载驱动

## 文件

| 文件 | 职责 |
|---|---|
| `src/styles/fonts.css` | 自托管 @font-face |
| `src/styles/theme.css` | 令牌 + 基础 + 通用元件 + 图框/标注/印章 |
| `src/styles/index.css` | 页面骨架 + Element Plus 对齐 |
| `src/styles/interactions.css` | 点击与指针反馈 |
| `src/directives/interaction.ts` | 五个交互指令 |
| `public/fonts/` | woff2 字体文件（含 fonts.css 副本） |

## 三页清单的形态

| 页面 | 形态 | 签名装置落点 |
|---|---|---|
| 任务（Tasks） | **图纸式清单**：`44px` 编号圆 + 引线 + 标题 + 等宽元信息 + 状态章 + 操作 | 编号圆与引线；悬停整行时引线重画、编号圆转主色 |
| 智能体（Agents） | **图幅卡**：顶部角标条（`№ 011` + 状态章）、中段身份、当前任务（左侧 2px 引线）、底部字段栏 | 角标条 + 2px 引线块 |
| 产出（Outputs） | **图纸式清单**：类型角标（代替编号圆，文件的身份就是类型）+ 引线 + 文件名 + 等宽字段 + 操作 | 类型角标 + 引线 |
| 任务详情 | **执行剖面**：标题 + 状态章 → 字段栏（1px 网格，像标题栏）→ 剖面线进度 → 步骤链（编号圆 + 工具标签 + 状态章）→ 结果摘要（左 2px 引线块） | 字段栏 + 编号圆 |
| 工作台（Dashboard） | 三栏 + 英雄区（方格纸 + 中心定位十字 + 右下标题栏） | 标题栏 |

三页都**不再是表格，也不是圆角卡片堆**：行与行之间只有一条发丝线，状态是一枚章，元信息是等宽小字。

## 已知取舍

- 检测器对 `.verbot-page::before` / `.hero` / 登录页网格报 `codex-grid-background`（advisory）。这是刻意的测量表面网格，规则本身豁免 blueprint 表面，保留。
- Element Plus 已统一改造（`styles/index.css` 的「制图风格覆盖」段）：输入/选择 32px 高、3px 直角、发丝边、聚焦 3px 方环；按钮直角；分页方形、当前页用主色浅底；标签方形等宽大写；弹窗直角 + 2px 主线下划线；`ElConfigProvider` 配 `zh-cn`。
- 产出预览/对比依赖后端 `GET /api/v1/outputs/{id}/content`（本次新增，仅文本类、上限 512 KB）；图片/PDF 仍直接拿 `file_path` 当 URL，开发环境下会被浏览器安全策略拦截，此时提示改用下载。
- 对比默认取同名上一版；没有同名版本时退回"最近的其他产出"，所以空态只在产出总数 ≤ 1 时出现。
- **产出版本快照**：`outputs` 表存的是路径不是内容，Agent 就地改写同一路径会让历史版本消失。
  `OutputSnapshotStore` 在**登记产出时**复制一份到 `output/versions/{id}.snap`（上限 512 KB），
  `readContent` 优先读快照。快照之前的历史记录没有副本，此时对比弹窗显示"旧版本已被覆盖，无法对比"，
  而不是给一个假的"完全一致"。
- 工作台（Dashboard）三栏宽度尚不可拖（第三期 N 项保留）。
- 任务详情里的步骤链来自**实际工具调用**（"执行工具 file_read"），而不是计划里的语义步骤
  （"读取 README.md 的完整内容"）。计划目前只在确认弹窗出现一次、不落库，
  两者尚未对齐 —— 让执行步骤带上计划语义是下一步。
- `@` 引用只能引用**产出与技能**（后端 `GET /files/browse` 只列目录，列不到工作区内的普通文件）；要支持 `@文件` 需要后端补一个列文件接口。
- 主题切换动效依赖 View Transitions（Chrome/Edge）；Firefox 退回 160ms 颜色过渡。
- 产出页最初做成文件卡网格，但只有 1–2 个文件时会空掉三分之二屏；改成清单后密度稳定，且与任务页同构。
- 产出页最初做成文件卡网格，但只有 1–2 个文件时会空掉三分之二屏；改成清单后密度稳定，且与任务页同构。
- 工作台英雄区没有用引线标注 —— 那里没有"多条记录需要标注"，硬加会变成装饰。
