# SE-3 执行报告 · 输入框两态自适应（Wave1 · 纯设计）

- 卡：`doc/电子规划/se/cards/SE-3-COMPOSER-2STATE.md`
- 交付：`doc/电子规划/se/design/SE-3-输入框两态.md`（新建，唯一设计交付）+ 本报告（新建）
- 状态：**纯设计完成；本卡零源码/零代码/零 CSS；未 commit；未起真壳/未重启服务**。
- 声明：设计文档中的状态图、时序、时延、像素、伪码均为「设计示意，非实测」；源码现状为只读符号核对。源码证据只用于 grounding，不冒充浏览器/真壳实测。

---

## 0. 结论

两态设计已按卡 §3 的章节顺序交付：哲学 → 状态机（states/events/transitions/guards）→ 两态信息架构（目标态 vs 现状差异）→ 时序/防抖/优先级 → B1–B10 → T1–T12。核心裁决：

1. 逻辑状态只有 `collapsed` / `expanded`；高度 easing 只是视觉过渡，不引入第三逻辑态。
2. 收起必须同时满足 `noContent` 与 `BLUR ∨ SCROLL_HISTORY ∨ OUTSIDE_CLICK`；内容/附件/上下文/活跃工具/IME 是硬 guard，永不真正收敛。
3. 运行态不改变两态逻辑；`can_stop` 时主键在两种态下都显示 stop（`RUN_STATE_CHANGE` 只更新主键）。
4. 有草稿/全元数据的恢复只消费 SE-2 `hasContent(sid)` / `loadDraft` / `clearContentKeepPrefs` / `cursor`，**不另立草稿真源**。
5. `deep-think / web / quota / 独立 model 下拉` 是**目标态**；现状仅 `model` 可由 Agent select 承接；不把目标态写成现状，不伪造 backend 字段。
6. 阅读信号 `at_bottom` 与高度补偿需要跨组件出口（`ConversationPanel` 当前内部持有），作为 SE-5/G2 的扩展点交给实现卡；这是依赖，不是停手。

---

## 1. 工作树证据（V-1 支撑）

### 1.1 开工快照（本卡第一条命令，按 `--untracked-files=all`）

```
$ git status --short --untracked-files=all | grep -E "doc/电子规划/se/(design|report)/"
?? doc/电子规划/se/design/SE-2-草稿状态模型.md
?? doc/电子规划/se/design/SE-4-Minimap.md
?? doc/电子规划/se/report/SE-1-报告.md
?? doc/电子规划/se/report/SE-2-报告.md
```

开工时 SE 目录**没有 SE-3 设计/报告**。更早的 `git status --short` 还显示 SE-1 的 Java/scripts 改动与 `.gitignore`（并行 Lane SE-1，本卡未触碰）。

### 1.2 本卡产物

```
$ git status --short --untracked-files=all | grep -E "SE-3"
?? doc/电子规划/se/design/SE-3-输入框两态.md
?? doc/电子规划/se/report/SE-3-报告.md
```

本卡只新建上述两个 `.md`。SE 目录里同时出现的 `SE-4-Minimap.md` / `SE-4-报告.md` 属并行 Lane SE-4，非本卡。

### 1.3 零源码 / 零 CSS 证据

```
$ git diff --stat -- frontend ai-python contracts database
（无输出：本卡未改任何 .vue/.ts/.css/.py/.java/契约/数据库文件）
```

并行 Lane SE-1 的 tracked diff（`AgentServiceImpl.java` / `CryptoConfig.java` / `AesUtils.java` / `scripts/verify-runtime.ps1`）在开工快照中已存在，**不属本卡**。设计文档内没有 Vue/React 模板、没有样式规则块、没有组件实现；只含文字、状态表、判定谓词、伪码与设计示意。

---

## 2. 验收（卡 §4，V-1 ~ V-8，逐条贴设计原文）

> 原文均摘自 `doc/电子规划/se/design/SE-3-输入框两态.md`（下称「设计文档」）。

### V-1 零源码 / 零代码 / 零 CSS

**判据**：`git status` 只多 design/SE-3-*.md + report；文档无框架代码/CSS 实现（伪码/状态表允许）；贴快照。

**证据**：§1.1 开工无 SE-3；§1.2 本卡只新建两个 md；§1.3 `git diff --stat` 在 `frontend/ai-python/contracts/database` 为空，设计文档无模板/样式实现。设计文档头部原文：

> 声明：**文中所有状态图、时序、时延、像素阈值均为设计示意，非实测**。现状为源码只读符号核对（按符号名，行号为近似锚点），不是真壳/浏览器实测。本卡不写任何源码、框架代码或 CSS 实现。
>
> 交付边界：只产 `design/SE-3-输入框两态.md` 与 `report/SE-3-报告.md`；实现由未来实现卡消费 SE-2 store + SE-5 基座完成。

### V-2 一句话哲学

**判据**：章节 1 含意图驱动/内容优先/空间稳定/态可恢复/运行态 stop；贴原文。

**设计文档 §1 原文**：

> **意图驱动、内容优先：阅读历史时收敛让位，输入意图出现时展开承载；有内容（草稿/附件/上下文）永不真正收敛；高度平滑补偿保空间稳定；态可恢复、运行态保 stop。**

五条原则表（原文摘要）：

| 原则 | 设计含义 |
|---|---|
| **意图驱动** | 展开不是「点了一个开关」，而是对焦点/光标/键入/工具意图的响应；收起只在明确的阅读或离开意图下发生 |
| **内容优先** | 有草稿/附件/@引用/未消费 slash 时，任何收起理由都不成立；内容不因态切换丢失 |
| **空间稳定** | 两态高度变化只通过补偿滚动与短时 easing 完成；历史消息视觉锚点不跳 |
| **态可恢复** | 切会话/刷新后按 SE-2 `hasContent(sid)` 恢复 expanded/collapsed；光标与全元数据由 SE-2 恢复 |
| **运行态保 stop** | `can_stop` 为真时主键始终是 stop；收起态也保留 stop；两态切换不改变停止语义 |

### V-3 状态机完整（states / events / transitions / guards）

**判据**：章节 2 含 states/events/transitions/guards 完整转移表 + 硬 guard（有内容禁收敛）+ 运行态 guard；贴原文。

**States（§2.1 原文）**：

| 状态 | 逻辑定义 | 视觉形态 |
|---|---|---|
| `collapsed` | 输入条收为单行；不渲染 textarea 与完整工具栏；保留 `+`、可交互 placeholder、主键（send/stop/voice） | 单行 bar（设计目标高度 48–56 CSS px，非实测） |
| `expanded` | 输入条展开；渲染多行 textarea + 完整工具栏 + 既有上下文 chips | 多行输入面 + 底部工具栏（textarea 上限沿用 `MAX_HEIGHT_PX=200`） |

**Events（§2.2 原文）**：

| 事件 | 语义 |
|---|---|
| `FOCUS` / `CARET` | 输入意图进入 / 光标进入编辑面 |
| `INPUT` | 用户键入/粘贴/听写落地（最高优先级） |
| `DRAFT_PRESENT` / `ATTACH_PRESENT` / `CONTEXT_PRESENT` | 草稿 / 附件 / @引用或未消费命令出现 |
| `TOOL_CLICK` / `BAR_CLICK` | 工具意图 / 点收敛条明确要输入 |
| `BLUR` / `SCROLL_HISTORY` / `OUTSIDE_CLICK` | 可能离开 / 阅读历史 / 明确离开 |
| `RUN_STATE_CHANGE` | 运行态变化（只更新主键，不改变逻辑态） |

**完整转移表（§2.3 原文，28 行）**：

| # | From | Event | Guard / 条件 | To | 副作用 / 说明 |
|---|---|---|---|---|---|
| 1 | collapsed | FOCUS | — | expanded | 聚焦编辑器；恢复 SE-2 cursor |
| 2 | collapsed | CARET | — | expanded | 光标进入；恢复 cursor |
| 3 | collapsed | INPUT | — | expanded | 内容输入优先；立即展开；无防抖 |
| 4 | collapsed | DRAFT_PRESENT | — | expanded | 恢复/预填/听写出现内容 |
| 5 | collapsed | ATTACH_PRESENT | — | expanded | 附件出现 |
| 6 | collapsed | CONTEXT_PRESENT | — | expanded | @引用/命令意图出现 |
| 7 | collapsed | TOOL_CLICK | — | expanded | 展开并进入工具会话 |
| 8 | collapsed | BAR_CLICK | — | expanded | 展开 + 聚焦；光标到 SE-2 cursor |
| 9 | collapsed | BLUR | — | collapsed | no-op |
| 10 | collapsed | SCROLL_HISTORY | — | collapsed | no-op |
| 11 | collapsed | OUTSIDE_CLICK | — | collapsed | no-op |
| 12 | collapsed | RUN_STATE_CHANGE | — | collapsed | 主键更新；stop 可见；不自动展开 |
| 13 | expanded | FOCUS | — | expanded | 取消 pending 收起 |
| 14 | expanded | CARET | — | expanded | 取消 pending |
| 15 | expanded | INPUT | — | expanded | 取消 pending；输入 > 阅读 |
| 16 | expanded | DRAFT_PRESENT | — | expanded | 取消 pending；硬 guard |
| 17 | expanded | ATTACH_PRESENT | — | expanded | 取消 pending；硬 guard |
| 18 | expanded | CONTEXT_PRESENT | — | expanded | 取消 pending；硬 guard |
| 19 | expanded | TOOL_CLICK | — | expanded | 取消 pending；进入工具会话 |
| 20 | expanded | BAR_CLICK | — | expanded | no-op；可聚焦编辑器 |
| 21 | expanded | BLUR | `collapseEligible` | expanded → 200ms → collapsed | 防抖 200ms；guard 失效则取消 |
| 22 | expanded | SCROLL_HISTORY | `collapseEligible ∧ 用户主动滚动` | expanded → 250ms → collapsed | 防抖 250ms；回到底部/输入取消 |
| 23 | expanded | OUTSIDE_CLICK | `collapseEligible` | expanded → collapsed（0ms） | 点在消息流/滚动条上改按 #22；点在工具浮层上按 TOOL_CLICK |
| 24 | expanded | RUN_STATE_CHANGE | — | expanded | 主键更新；不自动收起 |
| 25 | expanded | 任一展开事件 | pending 存在 | expanded | 取消 pending；输入/工具优先 |
| 26 | expanded | pending 到期 | `collapseEligible` 仍成立 | collapsed | 焦点转移 + 高度补偿 |
| 27 | expanded | pending 到期 | `!collapseEligible` | expanded | 硬 guard 胜出，取消 pending |
| 28 | collapsed | pending 到期 | — | collapsed | 防御性 no-op；无跨态 timer |

**硬 Guard 与运行态 Guard（§2.4 原文）**：

| Guard | 条件 | 效果 | 解除条件 |
|---|---|---|---|
| **G-Content** | `draftTextPresent ∨ attachmentPresent ∨ contextPresent` | **永不收敛** | 清空/发送接受/删除全部内容 |
| **G-Tool** | `activeTool`：菜单/选择器/上传/听写/内联编辑 | **永不收敛** | 工具会话结束或 30s 安全超时 |
| **G-IME** | `is_composing` 或 `IME_GRACE_MS=500` 内 | **永不收敛、永不提交** | compositionend + 宽限期结束 |
| **G-Run** | `runActive`（`can_stop`） | **不阻止合法收起**；主键必须为 stop；`RUN_STATE_CHANGE` 不改变两态 | run 结束 |
| **焦点（非 guard）** | `focusedInEditor` | SCROLL_HISTORY 在无内容时仍可收起；焦点转移到收敛触发器 | 下一次 BAR_CLICK/FOCUS |
| **G-Outbox** | SE-7F 队列存在 | 独立 QueueBar；不强制 expanded；零位移归 SE-7F | 队列清空/发送/撤回 |

**关键含义（§2.4 原文）**：

> 1. 有草稿/附件/上下文时，`BLUR`、`SCROLL_HISTORY`、`OUTSIDE_CLICK` 三者任意组合都**不能**把输入条收成 collapsed；这是硬 guard，不是提示。
> 2. 收起只在 `collapseEligible = noContent ∧ !activeTool ∧ !imeBusy` 时发生；`runActive` 不在这个交集里，因此**运行中无内容仍可收起**，但收起后主键是 stop。
> 3. `RUN_STATE_CHANGE` 永远不直接产生 collapsed/expanded 迁移；运行开始不会把已收起输入条强制展开，运行结束也不会把已展开输入条强制收起。
> 4. 收起发生时若焦点仍在编辑器，焦点必须转移到收敛触发器（B5），否则键盘/读屏用户会丢焦点。

### V-4 两态信息架构 + 目标态 vs 现状差异

**判据**：章节 3 collapsed（+/placeholder/send-stop）vs expanded（多行+全工具栏）清单 + 目标态 vs 现状差异表；贴原文。

**collapsed（§3.1 原文）**：

> **只保留三类元素**：`+` 工具/附件入口；placeholder / 展开触发器（单行提示、`aria-expanded=false`、`aria-controls`）；主键（send-stop-voice 三态，`can_stop` → stop，有文本 → send，空 → 语音）。
>
> **collapsed 不渲染**：textarea、完整工具栏（工作区按钮/Agent select/plan-goal/mic/模型等）、上下文 chips、草稿编辑器。它们不是靠视觉隐藏，而是从可 Tab 顺序/可访问树中移除。
>
> **与卡面的差异（保留既有能力）**：卡面写 collapsed「只 +/placeholder/send-stop」。本设计把主键第三态（空文本 → 语音听写）保留在 collapsed；独立 mic 在 collapsed 不渲染；语音页入口通过主键在语音态的右键/长按保留。这是能力保留，不是新增按钮。

**expanded（§3.2 原文摘要）**：

| 区域 | 元素 | 现状 | 目标态 |
|---|---|---|---|
| 输入面 | 多行 textarea | auto_resize ≤ `MAX_HEIGHT_PX=200` | 沿用；两态只改变是否渲染 |
| 上下文 | 工作区/附件 chips | 有则显示 | 沿用 |
| 左工具栏 | `+` / 工作区 / Agent / plan-goal | 有 | 沿用 |
| 左工具栏 | deep-think / web / 独立 model | **无** | **目标态**（见差异表） |
| 右工具栏 | quota | **无** | **目标态** |
| 右工具栏 | mic + 主键 send-stop-voice | 有 | 沿用；stop 优先 |

**目标态 vs 现状差异表（§3.3 原文）**：

| 控件 | 现状（真实符号） | 目标态 | 处置 |
|---|---|---|---|
| **deep-think** | 无 composer 控件；后端全局 `bailian_enable_thinking` 不是按消息字段 | 展开态开关 | **目标态，现状零承接**；plan/goal 不是 deep-think |
| **web** | 无 composer 控件；`web_search` 是 Agent 工具 | 展开态开关 | **目标态，现状零承接**；需 SE-0 定义语义 |
| **model** | 无独立下拉；真实选择物是 Agent（`agent_id`，Agent 含 `model_name`） | 独立模型选择器 | **现实映射：Agent select 承接**；独立下拉为目标态，需 SE-0 |
| **quota** | composer 无实时额度；只有 `composer_hint` 的预算叫停文案与 `budget_stopped` | 展开态额度显示 | **目标态，现状零承接**；需 SE-0 数据源 |
| **send** | 主键三态 stop > send（有文本）> voice（空） | 发送主键 | **沿用** |
| `+` / 工作区 / Agent / plan-goal / mic | 现有真实控件 | 展开态保留 | 沿用 |
| 独立 model 下拉 | 无 | 目标态 | 需 SE-0 字段；不伪造 |

**结论（§3.3 原文）**：

> 现状能承接的是 `model → Agent select` 与既有 `+ / 工作区 / plan-goal / mic / send-stop-voice`；`deep-think / web / quota / 独立 model 下拉` 是**目标态**，本设计只定义它们应在 expanded 出现，不定义数据/契约，也不在 collapsed 出现。若未来实现卡要求它们「功能可用」，必须先过 SE-0 G1；本设计不阻塞两态本身。

### V-5 时序 / 防抖 / 优先级

**判据**：章节 4 含防抖窗口 + 输入>阅读仲裁 + 高度补偿 + 态恢复 + 三条关键时序；贴原文。

**常量（§4.1 原文）**：

| 常量 | 设计值 | 说明 |
|---|---|---|
| `BLUR_COLLAPSE_MS` | 200ms | blur 防抖；范围 150–250ms |
| `SCROLL_COLLAPSE_MS` | 250ms | 阅读收起防抖；范围 200–300ms |
| `OUTSIDE_COLLAPSE_MS` | 0ms | 明确点外部/显式关闭 |
| `INPUT_EXPAND_MS` | 0ms | 输入优先，禁止延迟 |
| `HEIGHT_TRANSITION_MS` | 200ms | 范围 180–240ms |
| `ANCHOR_TOLERANCE_PX` | ≤2px | 历史视觉锚点 |
| `IME_GRACE_MS` | 500ms | 沿用现有 `useImeEnter` |
| `TOOL_SESSION_SAFETY_MS` | 30000ms | native 选择器取消无法感知时的 guard 安全超时 |

**输入 > 阅读（§4.2 原文摘要）**：

> 1. **输入类事件最高**：FOCUS/CARET/INPUT/DRAFT_PRESENT/ATTACH_PRESENT/CONTEXT_PRESENT/TOOL_CLICK/BAR_CLICK；任一到达立即取消 pending，保持/进入 expanded。
> 2. **阅读事件可被输入抢占**：SCROLL_HISTORY 只创建可取消 pending；防抖窗内输入 → 取消收起、expanded、光标就位。
> 3. **离开事件**：BLUR/OUTSIDE_CLICK 也受内容/工具/IME 硬 guard；OUTSIDE_CLICK 0ms，但点在消息流/滚动条上按 SCROLL_HISTORY 处理。
> 4. **阅读结束**：`at_bottom: false → true` 移除 pending 的 SCROLL 理由。
> 5. **运行态不参与优先级**：RUN_STATE_CHANGE 只更新主键；stop 永远优先于 send。

**高度补偿（§4.3 原文摘要）**：

| 场景 | 锚点 | 补偿 |
|---|---|---|
| 贴底（`at_bottom=true`） | 视口底部最后一条可见消息 | 展开 Δ>0：`scrollTop += Δ`；收起 Δ<0：`scrollTop -= |Δ|`（clamp） |
| 阅读历史（`at_bottom=false`） | 视口顶部当前阅读内容 | `scrollTop` 不变；底部被输入条占用 |
| 内容不足一屏 / clamp | 无滚动 | 不调整；自然 ≤2px |
| reduced-motion | 同场景 | 无高度 easing；补偿同帧完成，仍 ≤2px |

原文关键约束：

> - `ComposerBar` 拥有自身两态与高度；持有 `stream_ref`/`useStreamFollow` 的一侧负责滚动补偿；**ComposerBar 不直接操作消息流 DOM**。
> - 补偿滚动必须标记为「程序化」：复用 `useStreamFollow` 的 `programmatic` 语义，避免补偿被误判为用户上滑。
> - `html` 已有 `scroll-behavior: smooth`；补偿必须用**非平滑**滚动，否则会滞后、锚点漂移。
> - 布局桥必须**逐帧**按当前高度差补偿，不能只在 transitionend 补偿一次。
> - QueueBar 的增删高度由 SE-7F 保证零位移，不计入本设计的 Δ。

**态恢复（§4.4 原文摘要）**：

| 时机 | 规则 | SE-2 接口 |
|---|---|---|
| 首次挂载 / 刷新 | `hasContent(sid)` 真 → expanded；否则 collapsed；prefs 不单独展开 | `loadDraft`/`hasContent` |
| 切会话 | 先 `flushDraft(old)`，再 `setActiveSession(new)`；按新桶定态 | `flushDraft`/`setActiveSession` |
| 光标 | expanded 后按 cursor 恢复；越界 clamp；刷新不自动抢焦点 | `DraftCursor` |
| 预填 | 写入当前桶 → DRAFT_PRESENT → expanded；光标末尾 | SE-2 写入入口 |
| 发送接受 | `clearContentKeepPrefs`；焦点仍在 → 保持 expanded；之后 BLUR/SCROLL/OUTSIDE 才收起 | `clearContentKeepPrefs` |
| 发送失败 | 内容保留；态保持 expanded；不因失败清空/收起 | SE-2 §5.4 |

**三条关键时序（§4.5 原文摘要）**：

1. **点工具按钮 → blur → 防抖 → 活跃工具 → 取消收敛**：pointerdown 先置 `activeTool`（早于 blur）；BLUR 只记录 pending；防抖到期时工具仍活跃 → 取消；工具会话结束不自动收起，等下一次 BLUR/SCROLL/OUTSIDE。
2. **滚动历史 → 防抖 → 期间键入 → 取消收敛**：t0 上滑 → pending SCROLL @250ms；t0+120 键入/聚焦 → 取消 pending、expanded、光标就位；无输入则在 250ms 收起。
3. **发送 → 清草稿留偏好 → 无内容 → blur 收敛**：t0 submit 被接受 → `clearContentKeepPrefs`；焦点仍在 → expanded；t0+? 点外部/失焦 → 200ms 后 collapsed；prefs 保留。

### V-6 边界 B1–B10（逐项）

**判据**：章节 5 逐项覆盖；贴原文（以下为各条核心原文摘要）。

| 边界 | 设计原文核心 | Guard / 验证 |
|---|---|---|
| **B1 滚动收敛 vs 键入优先级** | 「FOCUS/CARET/INPUT/DRAFT_PRESENT/... 任一到达立即取消 pending，保持 expanded；INPUT 立即生效；光标按 SE-2 cursor/末尾」 | 输入 > SCROLL；T3 |
| **B2 blur 误收敛** | 「pointerdown 先置 `activeTool`，BLUR 只记录 pending；到期时 activeTool 仍真 → 取消；工具会话结束后仍不自动收起，等下一次 BLUR/SCROLL/OUTSIDE」 | G-Tool；30s 安全超时；T4 |
| **B3 防抖抖动** | 「只保留一个 pending 记录（理由集合 + 最早 deadline）；重复理由合并；输入类事件清空；同一防抖窗内逻辑状态最多一次 collapsed」 | pending 单例；T5 |
| **B4 移动软键盘** | 「键盘弹起是输入意图 → expanded；键盘收起不自动收起；仅视口 resize 不得触发收起；高度补偿使用视觉视口高度」 | 输入优先；T7（设计示意，无真机） |
| **B5 a11y** | 「`+`、placeholder、主键按视觉顺序可 Tab；`aria-expanded` 精确反映两态；收起后焦点转移到收敛触发器；Enter/Space 展开并聚焦 textarea；`aria-live` 每次用户切换只播报一次；reduced-motion 即时/≤50ms」 | T8 |
| **B6 与 SE-2 草稿持久联动** | 「态恢复只看 `hasContent(sid)`；全元数据由 SE-2 `loadDraft` 恢复；发送接受后 `clearContentKeepPrefs`；发送失败内容保留；旧全局键只由 SE-2 迁移」 | 不另立真源；T9 |
| **B7 运行态** | 「现状 `composer_send_blocked` 只禁发送不禁输入；两态照常工作；主键 stop；SE-7F 后输入进入 outbox；QueueBar 独立且零位移；RUN_STATE_CHANGE 不改变逻辑态」 | G-Run；T10 |
| **B8 IME** | 「`is_composing` 或 `IME_GRACE_MS=500` 内：不收起、不提交；候选窗 blur 不触发收起；compositionend 后按新状态重新求值」 | G-IME；T11 |
| **B9 附件 / 活跃工具永不收敛** | 「以上任一存在时，BLUR/SCROLL/OUTSIDE 均不能收起；删除最后一个附件/引用、清空 slash、关闭工具后 guard 解除；下一次 BLUR/SCROLL/OUTSIDE 才可收起」 | G-Content/G-Tool；T12 |
| **B10 空间稳定** | 「只对 composer 自身 Δ 做补偿；贴底锚最后可见消息，阅读锚顶部内容；非平滑补偿；逐帧补偿；QueueBar 变化不计入；短会话 clamp 自然 ≤2px」 | 锚点 ≤2px；T6 |

### V-7 可测 T1–T12（逐项）

**判据**：章节 6 逐项可测（断言点/阈值）；贴原文表。

| # | 场景 | 断言 / 阈值 | 测试层 |
|---|---|---|---|
| **T1** | 展开触发（任一） | 8 类触发逐项执行后 `state==='expanded'`；BAR_CLICK 后焦点在编辑器、光标=SE-2 cursor（越界末尾） | reducer + DOM 焦点 |
| **T2** | 收敛条件矩阵 | 无内容 × 三理由：防抖后 collapsed（BLUR 200/SCROLL 250/OUTSIDE 0）；有文本/附件/@引用/slash/工具：100% expanded 且无跨态 timer | reducer 矩阵 3×6 |
| **T3** | 输入 > 阅读 | SCROLL 后 120ms 键入 → 250ms 仍 expanded；collapsed 计数 0；光标正确；500ms 后 BLUR 才可收 | reducer + fake timers |
| **T4** | blur 防误收敛 | pointerdown 工具 → 5ms blur → 200ms 仍 expanded；工具结束不自动收起；再点外部（无内容）→ 0ms collapsed | reducer + 源码门禁 |
| **T5** | 防抖抖动 | 1s 内 10 次 focus/blur、20 次滚动：同一窗内 collapsed 迁移 ≤1 次；无收起→展开→收起抖动；过渡不叠加 | reducer + 视觉测量 |
| **T6** | 高度补偿 | 长会话贴底/阅读两锚点：锚点 `getBoundingClientRect().top` 位移 ≤2px（开始/中段/结束）；过渡 180–240ms；reduced-motion 0/≤50ms 且 ≤2px | 浏览器/真壳（G2/G3，非实测） |
| **T7** | 移动软键盘 | `visualViewport` -300px：弹起→expanded；收起有草稿→仍 expanded；仅 resize 不 collapsed；锚点 ≤2px | 浏览器模拟（设计示意，无真机） |
| **T8** | a11y | `aria-expanded` 正确；收起焦点在收敛触发器（非 body）；Enter/Space 展开并聚焦 textarea；`aria-live` 每用户切换 1 次；reduced-motion 无长动画 | DOM/源码门禁 + G2/G3 |
| **T9** | 草稿联动（SE-2） | 有草稿（text+cursor+2附件+1@ref+prefs）→ expanded 全恢复；cursor 不越界；发送接受→内容空/prefs 留/焦点在→expanded；blur 200ms→collapsed；发送失败内容保留；无第二草稿源 | reducer + store 单测 |
| **T10** | 运行态 | stop 在 collapsed 可见；点 stop 不展开/不收起；键入→expanded；SE-7F enqueue spy（非 lock）；RUN_STATE_CHANGE 不改态；run 结束回 send/voice | reducer + 组件/spy（G3） |
| **T11** | IME | composing/500ms 宽限内不收起、不提交；候选窗 blur 不收；compositionend 后重新求值；听写文本结束后落地并展开 | reducer + fake timers |
| **T12** | 永不收敛 guard | 附件/@ref/slash/工具 × BLUR/SCROLL/OUTSIDE 全部 expanded；移除最后内容后 BLUR 200ms→collapsed；工具取消不自动收、下一次外部点击可收 | reducer 矩阵 |

**统一阈值（§6 原文）**：blur 200ms±20；scroll 250ms±20；outside 0ms；高度 200ms（180–240）；锚点 ≤2px；IME grace 500ms（沿用）；高频抖动逻辑迁移 ≤1/窗；过渡不叠加。

### V-8 grounded + 非实测

**判据**：引用真实符号；差异标「目标态 vs 现状」；示意标「设计示意，非实测」。

**真实符号（§0.1 原文节选）**：

| 符号 | 现状事实 |
|---|---|
| `ComposerBar.vue` `auto_resize` / `MAX_HEIGHT_PX` | 单态 auto-resize，`min(...,200)`；超过内部滚动 |
| `ComposerBar.vue` `DRAFT_KEY` / `watch(text)` / `onMounted` | 全局单例纯文本草稿；每键写；挂载仅恢复纯文本 |
| `ComposerBar.vue` `submit` / `primary_action` / `primary_label` | 主键三态 stop > send > voice；mic 右键 `/voice` |
| `ComposerBar.vue` `send_blocked` / `can_stop` / `stop_phase` | 发送锁与停止两瞬间 |
| `ComposerBar.vue` 工具栏（约 `:750-869`） | `+` / 工作区 / Agent / plan-goal / mic / 主键；无 deep-think/web/model/quota |
| `Dashboard.vue` `composer_send_blocked` / `SESSION_BLOCKING` | `planning/executing/retrying` 提前禁发送；输入框未禁用 |
| `Dashboard.vue` `composer_disabled` / `composer_hint` | 未选 Agent/预算用尽禁发送；hint 解释提交语义 |
| `ConversationPanel.vue` `stream_ref` / `useStreamFollow` | `at_bottom`/`show_jump` 当前在组件内部；`html` 有 smooth scroll |
| SE-2 `composerDraft` | `hasContent/loadDraft/clearContentKeepPrefs/cursor`；键形 session_id |
| SE-7F 卡 | 解锁 send_blocked 为 outbox；QueueBar 在 composer 上方、零位移 |

**目标态标注（§3.3 原文）**：`deep-think / web / quota / 独立 model 下拉` 均标为「**目标态，现状零承接**」；`model` 的现实承接是 Agent select；`plan/goal` 明确**不等于** deep-think。

**非实测声明（§8 原文）**：

> **设计示意，非实测**：本设计没有起服务、没有跑真壳、没有浏览器自动化截图；源码现状是只读符号核对。所有时延（200/250/500ms）、高度（200px）、像素（≤2px）、过渡（180–240ms）都是设计目标值；实现卡与主控 G2/G3 真壳测量后才能声称达成。

---

## 3. 跨卡差异与停手核对

| 项 | 结论 | 证据 / 去向 |
|---|---|---|
| **目标态工具与现状映射** | 不触发停手 | `model` 映射 Agent select；`deep-think/web/quota/独立 model` 明确目标态，交 SE-0；不冒充现状 |
| **卡面 collapsed 只 +/placeholder/send-stop** | 能力保留说明 | 主键第三态（空文本→语音）保留；独立 mic 只在 expanded；语音页入口由主键语音态右键承接；不新增按钮 |
| **SE-2 草稿 store** | 不冲突 | 只消费 `hasContent/loadDraft/clearContentKeepPrefs/cursor`；不另立真源 |
| **SE-7F outbox / 运行态锁输入** | 不冲突 | 两态与 outbox 正交；run 中 stop 保留；SE-7F 前/后都成立 |
| **`waiting_input` 主键 stop 优先** | 现状观察，交 G3 | 当前 `can_stop` 含 `waiting_input`；两态不改优先级；若 G3 调整发送入口需复测 T10 |
| **阅读信号/布局桥** | 依赖，不是停手 | `ConversationPanel` 的 `at_bottom` 与 `stream_ref` 需在 SE-5/G2 暴露；设计给出接口语义（§7.2） |
| **章节/可测性** | 不触发停手 | §1–§6 全覆盖；T1–T12 有断言/阈值/测试层 |

---

## 4. 未实测与已知限制

1. **全部时延/像素/过渡为设计目标**：200/250/0ms、200px、≤2px、180–240ms 均未在真壳测量；实现卡/主控 G2/G3 才能标「达成」。
2. **未起服务/未起真壳/未跑浏览器自动化**：按纪律，本卡只做源码只读核对与设计。
3. **移动软键盘 B4/T7**：当前为 Tauri 桌面壳，无真机/软键盘实测；该条为响应式目标态设计。
4. **目标态工具未实现**：deep-think/web/quota/独立 model 只是信息架构中的目标位；本卡不定义 backend 字段、不提供数值/接口。
5. **阅读信号与布局桥未实现**：`at_bottom` 当前在 `ConversationPanel` 内部；需要 SE-5/G2 的扩展点，否则 T3/T6 的实现不可测。
6. **`waiting_input` 主键 stop 优先**：现状观察；两态不改，交 G3 与 SE-7F 一并复核。

---

## 5. 交付清单

| 文件 | 性质 |
|---|---|
| `doc/电子规划/se/design/SE-3-输入框两态.md` | 新建 · 设计基线（本卡唯一设计交付） |
| `doc/电子规划/se/report/SE-3-报告.md` | 新建 · 本报告 |

- 未修改任何 `.vue/.ts/.css/.py/.java`、`contracts/**`、`database/**`、`scripts/**`。
- 未重启/kill 服务、未起真壳、未读取/回显密钥、未引用 L3、未 commit。
- 工作区并行的 SE-1 Java/scripts 改动与 SE-4 产物不属本卡，未触碰。