# SE-3 · 设计文档：输入框两态自适应（收敛/展开）（Wave1 · 纯设计，零源码）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P3 / §3；用户 portfolio #3；SE-2（草稿分桶 store，两态恢复草稿）；SE-0（契约冻结）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/se/design/SE-3-输入框两态.md`（新建）+ `doc/电子规划/se/report/SE-3-报告.md`（新建）
- **本卡只产设计文档，不改任何源码 / 不写框架代码 / 不写 CSS**。实现留未来卡（消费 SE-2 store + SE-5 基座）。

---

## 0. 前置事实（先读）

1. **现状 = 单态 auto-resize**。`ComposerBar.vue:624-631 auto_resize`，`MAX_HEIGHT_PX=200`；无「收敛/展开」两态切换，工具栏常驻。
2. **工具栏现状**（:750-869）：+附件 / 工作区 / Agent select / plan-goal / 🎤语音 / 主按钮（send-stop-voice 三态）。slash 命令 `/plan /goal /file /workspace /clear`；IME guard（composition 期间不提交）。
3. **defineModel**（:88-94）：agent_id / workspace_path / mode / text / attachments。草稿现状全局单例纯文本（:635），**SE-2 将改为 sessionId 分桶含元数据 store**——两态设计须消费 SE-2 store，不另立草稿真源。
4. **运行态锁输入**：`Dashboard.vue:369-385 composer_send_blocked`（planning/executing/retrying）；SE-7F 将解锁为 outbox。两态设计的 send/stop 按钮须与运行态 + SE-7F outbox 协同（运行中主按钮=stop，输入仍可→排队）。
5. **技术栈裁决**：设计面向 Vue3+TS+Pinia 实现，但**本卡不写代码**——状态机/时序/信息架构用文字+伪码+表表达，可测标准供未来实现卡验收。
6. 只读引用：`ComposerBar.vue`/`Dashboard.vue`/`ui.ts`/SE-2 设计文档。定位按符号名。

## 1. 可写路径（白名单）

- `doc/电子规划/se/design/SE-3-输入框两态.md`（**新建**）
- `doc/电子规划/se/report/SE-3-报告.md`（新建）

## 2. 禁止

- **改任何源码 / 写框架代码 / 写 CSS**（用户规格 #3 明确「DESIGN ONLY, no code, no framework/CSS」）。
- 另立草稿真源（须消费 SE-2 sessionId 分桶 store）；虚构 Verbot 不存在的工具按钮当现状（deep-think/web/quota 是用户规格目标态，须标「目标态 vs 现状工具栏」差异）。
- 把设计示意当实测；读取/回显密钥；重启服务；commit；引用 L3。

## 3. 动作（设计文档必含章节，按用户规格顺序）

### 章节 1 · 一句话哲学
「**意图驱动、内容优先**：阅读历史时收敛让位，输入意图出现时展开承载；有内容（草稿/附件/活跃工具）永不真正收敛；高度平滑补偿保空间稳定；态可恢复、运行态保 stop。」

### 章节 2 · 状态机（states / events / transitions / guards，交付物核心）
- **States**：`collapsed`（收敛单行）/ `expanded`（展开多行+全工具栏）/（可选 `transitioning` 过渡子态）。
- **Events**：`FOCUS`/`CARET`（聚焦/光标入）、`INPUT`（键入）、`DRAFT_PRESENT`（有未发送草稿）、`ATTACH_PRESENT`（有附件）、`CONTEXT_PRESENT`（有 @context）、`TOOL_CLICK`（点任一工具按钮）、`BAR_CLICK`（点收敛条意图输入）、`BLUR`（失焦）、`SCROLL_HISTORY`（滚动历史=阅读意图）、`OUTSIDE_CLICK`（点外部）、`RUN_STATE_CHANGE`（运行态变）。
- **Transitions + Guards**（给完整转移表）：
  - collapsed→expanded（**任一**触发）：FOCUS/CARET；DRAFT_PRESENT∨ATTACH_PRESENT∨CONTEXT_PRESENT；TOOL_CLICK；BAR_CLICK。
  - expanded→collapsed（**须同时**）：`noContent`（无草稿∧无附件∧无活跃工具）**AND**（BLUR 且无草稿/附件/活跃工具 **OR** SCROLL_HISTORY 阅读意图 **OR** OUTSIDE_CLICK）。
  - **硬 guard**：DRAFT_PRESENT∨ATTACH_PRESENT∨CONTEXT_PRESENT∨活跃工具 → **禁止收敛**（永不真正收敛）。
  - **运行态 guard**：run 进行中 → 主按钮=stop（不因收敛隐藏 stop）；输入仍可（→SE-7F outbox）。
- 给状态图（文字/mermaid 示意，标「设计示意」）。

### 章节 3 · 两态信息架构清单（交付物核心）
- **collapsed 收敛态**：单行 bar，**只**含 `+`（附件/工具入口）/ placeholder（提示语）/ send-stop（运行态主按钮）。隐藏：多行 textarea、底部全工具栏。
- **expanded 展开态**：多行 textarea + **完整底部工具栏**：deep-think（深度思考开关）/ web（联网开关）/ model（模型选择）/ quota（额度显示）/ send（发送）+ 既有 +附件/工作区/Agent/plan-goal/🎤。
- **目标态 vs 现状差异表**：现状工具栏（:750-869）无 deep-think/web/quota 独立按钮 → 标「用户规格目标态，实现卡需新增；现状 Agent select/mode 可映射 model/deep-think」。信息分层：收敛态只露最常用（+/placeholder/send），展开态露全部。

### 章节 4 · 切换时序 / 防抖 / 优先级（交付物核心）
- **防抖**：BLUR→收敛 加防抖（建议 150-250ms），避免点工具按钮/菜单瞬间 blur 误收敛（见章节 5）；SCROLL_HISTORY→收敛 加防抖（避免惯性滚动抖动）；INPUT→展开 即时（输入优先，无防抖延迟）。
- **优先级铁律**：**输入 > 阅读**。SCROLL_HISTORY 欲收敛时，若期间有 FOCUS/CARET/INPUT/DRAFT_PRESENT → **取消收敛**（输入意图压过阅读意图）。给优先级仲裁伪码。
- **高度补偿（空间稳定）**：collapsed↔expanded 高度变化用 easing 平滑过渡（建议 180-240ms ease），**补偿历史区滚动位置**使消息不跳（给补偿策略：展开增高的像素由历史 scrollTop 同步调整，保视觉锚点）；过渡期间禁止布局抖动。
- **态可恢复**：切会话/刷新后，按 SE-2 store 草稿态决定初始态（有草稿→expanded；无→collapsed）；恢复光标位置（SE-2 cursor）。
- **时序图**：给「点工具按钮→blur→防抖→发现活跃工具→取消收敛」「滚动历史→防抖→期间键入→取消收敛」「发送→清草稿留偏好→无内容→blur 收敛」三条关键时序。

### 章节 5 · 边界 / 异常清单（交付物核心，逐项）
- **B1 滚动收敛 vs 键入优先级**：阅读滚动触发收敛防抖窗口内用户键入 → 输入优先，取消收敛、展开、光标就位。
- **B2 blur 误收敛**：点工具按钮/下拉菜单/附件选择器导致 textarea blur → **不收敛**（活跃工具 guard / 防抖窗口内检测到工具交互）；菜单关闭后若无内容再收敛。
- **B3 防抖抖动**：高频 focus/blur 或惯性滚动 → 防抖合并，态不闪烁；给防抖窗口 + 取消条件。
- **B4 移动端软键盘**：软键盘弹起=输入意图→expanded；键盘收起≠必然收敛（有草稿/附件仍 expanded）；viewport resize 时高度补偿不跳；给 mobile 判定（visualViewport / resize）。
- **B5 a11y**：焦点顺序（收敛态 +/placeholder/send 可 Tab；展开态工具栏全可 Tab）；收敛后**可再达展开**（Tab/Enter/点 bar 重新展开，焦点不丢）；aria-expanded 标注态；屏幕阅读器 announce 态变化；reduced-motion 时高度过渡降级（即时切换，不晕）。
- **B6 与 SE-2 草稿持久联动**：两态恢复消费 SE-2 store（有草稿→expanded 恢复全元数据+光标）；发送清草稿留偏好后→无内容→可收敛；切会话存旧读新时态随草稿态恢复。
- **B7 运行态**：run 中收敛态仍露 stop；输入→SE-7F outbox 排队（不锁输入）；run 结束态恢复。
- **B8 IME**：composition 期间（既有 IME guard）不触发收敛/提交；候选窗交互不误判 blur。
- **B9 附件/活跃工具永不收敛**：有附件或活跃工具（如已选 plan-goal）→ 硬 guard 禁收敛，即使 blur/滚动。
- **B10 空间稳定**：展开/收敛高度变化补偿历史 scrollTop，消息视觉锚点不跳；过渡 easing 平滑无抖动。

### 章节 6 · 逐项可测行为标准（交付物核心）
给**可测**标准（未来实现卡据此验收）：
- T1 展开触发：focus/caret/草稿/附件/@context/工具点击/bar 点击 任一 → expanded（逐项断言）。
- T2 收敛条件：无内容 ∧（blur∨阅读滚动∨点外部）→ collapsed；有内容时任一触发 → 仍 expanded（硬 guard 断言）。
- T3 输入>阅读：滚动收敛防抖窗内键入 → 取消收敛、expanded（断言态 + 光标）。
- T4 blur 防误收敛：点工具按钮/菜单 → 不收敛（防抖窗 + 活跃工具 guard 断言）。
- T5 防抖：高频 focus/blur 态切换次数 ≤ 预期（给窗口 + 计数）。
- T6 高度补偿：展开/收敛前后历史视觉锚点位移 ≤ 阈值（给 px 上限，如 ≤2px）；过渡 easing 时长在区间。
- T7 移动软键盘：键盘弹起→expanded；收起有草稿→仍 expanded；viewport resize 不跳。
- T8 a11y：aria-expanded 正确；收敛后 Tab/Enter 可再展开焦点不丢；reduced-motion 即时切换。
- T9 草稿联动：有草稿切回/刷新→expanded 恢复光标（消费 SE-2）；发送清草稿留偏好→可收敛。
- T10 运行态：run 中收敛态露 stop；输入→outbox；run 结束态恢复。
- T11 IME：composition 期间不收敛/不提交。
- T12 永不收敛 guard：有附件/活跃工具时 blur/滚动/点外部均不收敛。

## 4. 验收（设计文档完整性，每条贴章节原文）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 零源码/零代码/零 CSS | `git status` 只多 design/SE-3-*.md + report；文档无框架代码/CSS 实现（伪码/状态表允许）；贴快照 |
| V-2 | 一句话哲学 | 章节 1 含意图驱动/内容优先/空间稳定/态可恢复/运行态 stop；贴原文 |
| V-3 | 状态机完整 | 章节 2 含 states/events/transitions/guards 完整转移表 + 硬 guard（有内容禁收敛）+ 运行态 guard；贴原文 |
| V-4 | 两态信息架构 | 章节 3 collapsed（+/placeholder/send-stop）vs expanded（多行+全工具栏）清单 + 目标态 vs 现状差异表；贴原文 |
| V-5 | 时序/防抖/优先级 | 章节 4 含防抖窗口 + 输入>阅读仲裁 + 高度补偿 + 态恢复 + 三条关键时序；贴原文 |
| V-6 | 边界 B1-B10 | 章节 5 逐项覆盖（滚动 vs 键入/blur 误收敛/防抖/软键盘/a11y/草稿联动/运行态/IME/永不收敛/空间稳定）；贴原文 |
| V-7 | 可测 T1-T12 | 章节 6 逐项可测（给断言点/阈值，非空话）；贴原文 |
| V-8 | grounded + 非实测 | 引用真实符号（auto_resize/MAX_HEIGHT_PX/工具栏/composer_send_blocked/IME guard/SE-2 store）；差异标「目标态 vs 现状」；示意标「设计示意，非实测」 |

## 5. 上报 / 停手

- 发现目标态工具（deep-think/web/quota）与现状工具栏映射冲突无法两全 → 贴差异交主控裁决，不自行改源码。
- 发现两态与 SE-2 草稿 store / SE-7F outbox / 运行态锁输入协同有矛盾 → 贴证据交主控（跨卡边界）。
- 设计章节缺失/不可测 → 补齐再交。
- 本卡纯设计，供未来实现卡 + SE-0 参考；不实现、不写代码/CSS。