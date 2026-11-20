# SE-3 设计基线 · 输入框两态自适应（collapsed / expanded）

- 卡：`doc/电子规划/se/cards/SE-3-COMPOSER-2STATE.md`（Wave1 · 纯设计，零源码）
- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P3 / §3 / §6；SE-2 设计基线；SE-7F outbox 卡
- 状态：**设计基线（L2 附件 · 派生设计，非真源）**。跨卡契约只引用 `contracts/**`；本文不新增/不改动任何 backend 字段。
- 声明：**文中所有状态图、时序、时延、像素阈值均为设计示意，非实测**。现状为源码只读符号核对（按符号名，行号为近似锚点），不是真壳/浏览器实测。本卡不写任何源码、框架代码或 CSS 实现。
- 交付边界：只产 `design/SE-3-输入框两态.md` 与 `report/SE-3-报告.md`；实现由未来实现卡消费 SE-2 store + SE-5 基座完成。

---

## 0. 现状取证、术语与设计边界

### 0.1 只读符号核对（源码现状，非实测）

| 符号 / 位置 | 现状事实 | 对两态设计的意义 |
|---|---|---|
| `ComposerBar.vue` `auto_resize`、`MAX_HEIGHT_PX` | 单态 auto-resize：`height='auto'` 后取 `scrollHeight`，`min(..., 200)`；超过 200 内部滚动 | expanded 沿用 200px 上限；两态不新增另一套高度算法 |
| `ComposerBar.vue` `textarea_ref`、`rows="1"` | 唯一 textarea，单行起、随内容增高 | expanded 的多行同一 textarea；collapsed 不渲染它 |
| `ComposerBar.vue` `defineModel` | `agent_id` / `workspace_path` / `mode` / `text` / `attachments` 五个双向模型 | 两态只消费，不改绑定；草稿真源迁到 SE-2 store 后仍由父级绑定 |
| `ComposerBar.vue` `DRAFT_KEY`、`watch(text)`、`onMounted` | 全局单例纯文本草稿；每次按键写 localStorage；挂载恢复纯文本 | **SE-2 将替换**；SE-3 只读 `hasContent(sid)` 与 `cursor`，不读/不写 localStorage |
| `ComposerBar.vue` `slash_items` | `/plan` `/goal` `/file` `/workspace` `/clear`；即时动作，不进入正文 | 两态不新增 slash 命令；展开后仍可用 |
| `ComposerBar.vue` `on_keydown`、`useImeEnter`、`is_composing`、`on_composition_start/end` | IME 回车守卫 + composition 期禁止写 text；`IME_GRACE_MS=500` | 两态的收起/提交都必须服从既有 IME guard |
| `ComposerBar.vue` `submit`、`primary_action`、`primary_label`、`has_text` | 主键三态：`can_stop` → stop；有字 → send；空 → 语音听写；mic 右键打开 `/voice` | 两态保留三态；collapsed 隐藏独立 mic 后，语音入口由主键第三态承接 |
| `ComposerBar.vue` `send_blocked` / `can_stop` / `stop_phase` | 发送锁与停止两瞬间（idle/requested/stopped）由父级真实状态驱动 | 两态不改停止语义；状态切换不得隐藏 stop |
| `ComposerBar.vue` 工具栏模板（约 `:750-869`） | 左：`+` 附件、工作区、Agent select、plan/goal；右：mic、主键 | expanded 的「既有工具栏」基线；无 deep-think/web/model/quota 独立控件 |
| `ComposerBar.vue` `composer__ctx`（约 `:699`） | 工作区/附件 chips，有才显示 | expanded 保留；collapsed 不显示 chips，但保留绑定 |
| `Dashboard.vue` `composer_send_blocked`、`SESSION_BLOCKING` | `planning/executing/retrying` 时发送被提前禁用；输入框本身未禁用 | 两态在「运行中键入」上与 SE-7F 协同；本设计不把输入锁死 |
| `Dashboard.vue` `composer_disabled`、`composer_hint` | 未选 Agent/预算用尽禁用发送；hint 解释当前提交语义 | expanded 继续显示 hint；collapsed 只保留 placeholder 级提示 |
| `ConversationPanel.vue` `stream_ref`、`useStreamFollow` | 消息流滚动容器与智能跟随；`at_bottom`/`show_jump` 当前在组件内部，未向父级暴露；`html` 有 `scroll-behavior: smooth` | `SCROLL_HISTORY` 信号与高度补偿需要暴露/桥接，见 §7 |
| SE-2 设计 `composerDraft` | `hasContent(sid)`、`loadDraft(sid)`、`clearContentKeepPrefs(sid)`、`cursor`、`DraftPrefs`；键形 `verbot.composer.draft.{session_id}` | 两态态恢复的唯一草稿真源；SE-3 不另立 ref/键 |
| SE-7F 卡 | 运行中把 `composer_send_blocked` 解锁为 outbox；QueueBar 挂在 composer 上方，承诺队列增删零位移 | 两态与 outbox 正交；运行态主键仍为 stop |

### 0.2 现状结论

1. 现状是**单态**：一个 textarea + 常驻工具栏；`auto_resize` 只解决高度，不解决「阅读时让位」。
2. 现状的**主键不是单一 send**：停止态优先于发送态，空文本态是语音；两态设计必须保留这个三态，否则会丢语音能力。
3. 现状的**草稿是组件内全局单例**；两态的「有草稿 → 展开」不能读它，必须消费 SE-2 的会话分桶 store。
4. 现状的**阅读滚动信号没有跨组件出口**：`useStreamFollow.at_bottom` 只在 `ConversationPanel` 内部；两态需要一个新的布局/滚动桥（设计契约见 §7）。
5. 现状运行中**只锁发送、不锁输入**：`composer_send_blocked` 只影响发送按钮与 submit；textarea 仍可输入。SE-7F 会把发送锁改为 outbox；两态在两种阶段都必须成立。

### 0.3 术语与判定谓词

| 谓词 | 定义（设计口径） | 真源 / 说明 |
|---|---|---|
| `draftTextPresent` | `text.length > 0`（含纯空白；内容优先，不用 trim 判定「有草稿」） | SE-2 `ComposerDraft.text`；与现有发送 `has_text`（trim）不同，后者只决定主键是否可发送 |
| `attachmentPresent` | `attachments.length > 0` | SE-2 `attachments` |
| `contextPresent` | `mentions.length > 0` 或 `slashCommand != null` | SE-2 `mentions` / `slashCommand` |
| `hasContent` | `draftTextPresent ∨ attachmentPresent ∨ contextPresent` | 对齐 SE-2 `hasContent(sid)`（`is_empty_content` 取反） |
| `noContent` | `!hasContent` | 收敛的唯一内容前提 |
| `activeTool` | 工具会话进行中：菜单打开、文件选择器/工作区选择器打开、上传中、听写相位非 idle、工作区内联编辑中 | 由现有 `menu_kind` / `picker_open` / `uploading` / `dictation_phase` / `ws_editing` 等状态聚合；native 文件选择器取消不可可靠感知时，工具会话以 30s 安全超时兜底 |
| `imeBusy` | `is_composing` 或 `useImeEnter` 的 500ms 宽限期内 | 现有 IME guard |
| `runActive` | `can_stop === true`（created/planning/executing/waiting_input/retrying；当前 `Dashboard.can_stop`） | 只决定主键为 stop，不决定收起 |
| `collapseEligible` | `noContent ∧ !activeTool ∧ !imeBusy` | 三个硬 guard 的交集 |
| `readingHistory` | 用户主动离开消息流底部：`at_bottom === false`（程序化跟随/补偿不算） | `useStreamFollow.at_bottom`；需跨组件出口，见 §7 |
| `focusedInEditor` | 焦点在 textarea（仅 expanded 存在） | DOM `activeElement`；收起后焦点转移到收敛触发器 |

> **预置偏好不算内容**：`workspace` / `model` / `mode` / `permission` 来自 SE-2 `DraftPrefs`，发送后保留；它们**不**触发 `hasContent`，也不阻止收敛。附件、@引用、未消费 slash 意图才算内容。

### 0.4 设计边界

- 本文只设计**展示状态机、信息架构、时序、边界、可测标准**；不设计具体 CSS 数值实现、不设计 Vue 组件代码。
- 目标态工具（deep-think / web / model / quota）只在 §3 的差异表出现；**现状没有的控件不写成现状**。
- 两态不改动：发送接口、任务状态机、WS 事件、草稿键形（归 SE-2）、outbox 队列（归 SE-7F）、停止语义（归现有 `can_stop`/`stop_phase`）。

---

## 1. 一句话哲学

> **意图驱动、内容优先：阅读历史时收敛让位，输入意图出现时展开承载；有内容（草稿/附件/上下文）永不真正收敛；高度平滑补偿保空间稳定；态可恢复、运行态保 stop。**

五条原则的展开：

| 原则 | 设计含义 | 否决的反例 |
|---|---|---|
| **意图驱动** | 展开不是「点了一个开关」，而是对焦点/光标/键入/工具意图的响应；收起只在明确的阅读或离开意图下发生 | 不能用固定计时器无条件收起 |
| **内容优先** | 有草稿/附件/@引用/未消费 slash 时，任何收起理由都不成立；内容不因态切换丢失 | 不能因为 blur/滚动把有内容的输入藏起来 |
| **空间稳定** | 两态高度变化只通过补偿滚动与短时 easing 完成；历史消息视觉锚点不跳 | 不能让消息流因输入条变高而整体上冲/下坠 |
| **态可恢复** | 切会话/刷新后按 SE-2 `hasContent(sid)` 恢复 expanded/collapsed；光标与全元数据由 SE-2 恢复 | 不能在组件里另存一份草稿/态 |
| **运行态保 stop** | `can_stop` 为真时主键始终是 stop；收起态也保留 stop；两态切换不改变停止语义 | 不能因收敛把停止藏进「更多」菜单 |

**非目标**：本文不改变「运行中输入是否可发送」的现状锁（SE-7F 解锁为 outbox），不改变主键三态优先级，不新增任何模型/联网/深度思考的 backend 契约。

---

## 2. 状态机

### 2.1 States

| 状态 | 逻辑定义 | 视觉形态 | 进入条件 |
|---|---|---|---|
| `collapsed` | 输入条收为单行；不渲染 textarea 与完整工具栏；保留 `+`、可交互 placeholder、主键（send/stop/voice） | 单行 bar（设计目标高度 48–56 CSS px，非实测） | 初始无内容；或无内容且满足收起理由；或态恢复判定无草稿 |
| `expanded` | 输入条展开；渲染多行 textarea + 完整工具栏 + 既有上下文 chips | 多行输入面 + 底部工具栏（textarea 上限沿用 `MAX_HEIGHT_PX=200`） | 任一展开触发；或态恢复判定有草稿 |

**过渡子态**：不设第三个逻辑状态。高度 easing 是一个**视觉过渡标记** `transitioning`（仅用于动画/测量），逻辑状态在事件到达时立即切换；过渡期间到达事件按 §4 的仲裁即时重定向，不排队。这样测试只需断言两个逻辑状态，动画时长单独测。

### 2.2 Events

| 事件 | 来源 | 语义 | 备注 |
|---|---|---|---|
| `FOCUS` | textarea / 收敛条编程聚焦 | 输入意图进入 | 展开即取消任何 pending 收起 |
| `CARET` | textarea 内点击/选区/键盘定位 | 光标进入编辑面 | 展开；恢复 SE-2 cursor |
| `INPUT` | 用户键入/粘贴/听写落地 | 内容输入意图（最高优先级） | 立即展开，无防抖；取消 pending |
| `DRAFT_PRESENT` | SE-2 `hasContent(sid)` 由假变真（恢复/预填/听写） | 草稿出现 | 展开；硬 guard |
| `ATTACH_PRESENT` | `attachments.length` 由 0 变正 | 附件出现 | 展开；硬 guard |
| `CONTEXT_PRESENT` | `mentions`/`slashCommand` 出现 | @引用/未消费命令出现 | 展开；硬 guard |
| `TOOL_CLICK` | 点 `+`/工作区/Agent/模式/mic/目标态工具等非主键控件 | 工具意图 | 展开并进入工具会话；在 pointerdown 阶段先于 blur 置位 |
| `BAR_CLICK` | 点收敛条 placeholder | 明确要输入 | 展开 + 聚焦 textarea（光标到 SE-2 cursor 或末尾） |
| `BLUR` | textarea 失焦 | 可能离开编辑面 | 仅「可能」：进入 200ms 防抖，再由 guard 决定是否收起 |
| `SCROLL_HISTORY` | 消息流用户主动离开底部（`at_bottom: true → false`） | 阅读意图 | 进入 250ms 防抖；回到底部取消 |
| `OUTSIDE_CLICK` | 点 composer 与所有工具浮层之外的区域；或显式 Esc 关闭工具浮层且焦点不在编辑面 | 明确离开意图 | 无内容时立即收起；点在消息流/滚动条上按 `SCROLL_HISTORY` 处理 |
| `RUN_STATE_CHANGE` | `can_stop`/`stop_phase`/`send_blocked`（SE-7F 后为 outbox 态）变化 | 运行态变化 | **不改变** collapsed/expanded；只更新主键与可用性 |

> `activeTool` 不是公开 UI 事件，而是由上述工具状态聚合的 guard。工具会话结束只清 guard，不单独触发收起（见 B2/B9）：收起仍需 `BLUR`/`SCROLL_HISTORY`/`OUTSIDE_CLICK` 三者之一。

### 2.3 完整转移表

> 设计示意，非实测。`—` 表示 no-op；`[guard]` 为发生条件。

| # | From | Event | Guard / 条件 | To | 副作用 / 说明 |
|---|---|---|---|---|---|
| 1 | collapsed | FOCUS | — | expanded | 聚焦编辑器（编程/恢复路径）；恢复 SE-2 cursor |
| 2 | collapsed | CARET | — | expanded | 光标进入；恢复 cursor |
| 3 | collapsed | INPUT | — | expanded | 内容输入优先；立即展开；无防抖 |
| 4 | collapsed | DRAFT_PRESENT | — | expanded | 恢复/预填/听写出现内容；硬 guard 建立 |
| 5 | collapsed | ATTACH_PRESENT | — | expanded | 附件出现；硬 guard 建立 |
| 6 | collapsed | CONTEXT_PRESENT | — | expanded | @引用/命令意图出现；硬 guard 建立 |
| 7 | collapsed | TOOL_CLICK | — | expanded | 展开并进入工具会话；先置 `activeTool`，再执行工具动作 |
| 8 | collapsed | BAR_CLICK | — | expanded | 展开 + 聚焦；光标到 SE-2 cursor（越界则末尾） |
| 9 | collapsed | BLUR | — | collapsed | no-op（已收敛） |
| 10 | collapsed | SCROLL_HISTORY | — | collapsed | no-op（已收敛，不打断阅读） |
| 11 | collapsed | OUTSIDE_CLICK | — | collapsed | no-op（已收敛） |
| 12 | collapsed | RUN_STATE_CHANGE | — | collapsed | 主键随 `can_stop`/`stop_phase` 更新；stop 可见；不自动展开 |
| 13 | expanded | FOCUS | — | expanded | 取消 pending 收起；保持 expanded |
| 14 | expanded | CARET | — | expanded | 取消 pending；保持 expanded |
| 15 | expanded | INPUT | — | expanded | 取消 pending；立即（输入 > 阅读） |
| 16 | expanded | DRAFT_PRESENT | — | expanded | 取消 pending；硬 guard |
| 17 | expanded | ATTACH_PRESENT | — | expanded | 取消 pending；硬 guard |
| 18 | expanded | CONTEXT_PRESENT | — | expanded | 取消 pending；硬 guard |
| 19 | expanded | TOOL_CLICK | — | expanded | 取消 pending；进入工具会话；不收起 |
| 20 | expanded | BAR_CLICK | — | expanded | no-op（已展开）；可聚焦编辑器 |
| 21 | expanded | BLUR | `collapseEligible` | expanded →（200ms 后）collapsed | 防抖 200ms；guard 失效则取消；焦点离开后才收起 |
| 22 | expanded | SCROLL_HISTORY | `collapseEligible ∧ 用户主动滚动` | expanded →（250ms 后）collapsed | 防抖 250ms；回到底部/输入/工具意图取消 |
| 23 | expanded | OUTSIDE_CLICK | `collapseEligible` | expanded → collapsed（0ms） | 点在消息流/滚动条上改按 #22；点在工具浮层上按 TOOL_CLICK |
| 24 | expanded | RUN_STATE_CHANGE | — | expanded | 主键更新（send/stop），不自动收起；收起必须另满足 #21-#23 |
| 25 | expanded | 任一展开事件（#13-#19） | pending 收起存在 | expanded | 取消 pending；态不闪；输入/工具优先 |
| 26 | expanded | pending 到期 | `collapseEligible` 仍成立 | collapsed | 逻辑切换；焦点若在编辑器则转移到收敛触发器；执行高度补偿 |
| 27 | expanded | pending 到期 | `!collapseEligible`（内容/工具/IME） | expanded | 取消 pending；硬 guard 胜出 |
| 28 | collapsed | pending 到期（不应存在） | — | collapsed | 防御性 no-op；不得跨态残留 timer |

**展开触发的「任一」**：`FOCUS` / `CARET` / `INPUT` / `DRAFT_PRESENT` / `ATTACH_PRESENT` / `CONTEXT_PRESENT` / `TOOL_CLICK` / `BAR_CLICK`。满足任一即 `expanded`，无额外确认。

**收起触发的「同时」**：`noContent`（无草稿 ∧ 无附件 ∧ 无上下文）**AND**（`BLUR`（防抖后且焦点确实离开）**OR** `SCROLL_HISTORY`（用户主动离开底部）**OR** `OUTSIDE_CLICK`（非消息流/工具浮层））。

### 2.4 硬 Guard 与运行态 Guard

| Guard | 条件 | 效果 | 解除条件 |
|---|---|---|---|
| **G-Content** | `draftTextPresent ∨ attachmentPresent ∨ contextPresent` | **永不收敛**；任何 BLUR/SCROLL/OUTSIDE 都不移除内容 | 用户清空/发送接受/删除全部内容（SE-2 `clearContentKeepPrefs` 或编辑清空） |
| **G-Tool** | `activeTool`：菜单/选择器/上传/听写/内联编辑进行中 | **永不收敛**；防 blur 误收敛 | 工具会话结束（选择/取消/上传结束/听写停止），或 30s 安全超时 |
| **G-IME** | `is_composing` 或 `IME_GRACE_MS=500` 宽限期内 | **永不收敛、永不提交**；候选窗 blur 不触发收起 | compositionend + 宽限期结束；随后按新状态重新求值 |
| **G-Run** | `runActive`（`can_stop`） | **不阻止合法收起**；但主键必须是 stop；收起态也保留 stop；`RUN_STATE_CHANGE` 不改变两态 | run 结束（主键回 send/voice）；两态仍按内容/工具/IME guard 判定 |
| **焦点（非 guard）** | `focusedInEditor` | **不是硬 guard**：SCROLL_HISTORY 在无内容时仍可收起（阅读让位）；收起后焦点转移到收敛触发器，不能丢焦点 | 下一次 BAR_CLICK/FOCUS 展开 |
| **G-Outbox** | SE-7F 后运行中队列存在 | 队列是独立 QueueBar，不强制 expanded；队列增删由 SE-7F 保证零位移 | 队列清空/发送/撤回；不改变两态逻辑 |

**关键含义（逐字）**：

1. 有草稿/附件/上下文时，`BLUR`、`SCROLL_HISTORY`、`OUTSIDE_CLICK` 三者任意组合都**不能**把输入条收成 collapsed；这是硬 guard，不是提示。
2. 收起只在 `collapseEligible = noContent ∧ !activeTool ∧ !imeBusy` 时发生；`runActive` 不在这个交集里，因此**运行中无内容仍可收起**，但收起后主键是 stop。
3. `RUN_STATE_CHANGE` 永远不直接产生 collapsed/expanded 迁移；运行开始不会把已收起输入条强制展开，运行结束也不会把已展开输入条强制收起。
4. 收起发生时若焦点仍在编辑器（典型：滚动阅读触发），焦点必须转移到收敛触发器（B5），否则键盘/读屏用户会丢焦点。

### 2.5 状态图（设计示意，非实测）

```text
                       ┌──────────────── 展开事件（任一）────────────────┐
                       │ FOCUS / CARET / INPUT                          │
                       │ DRAFT_PRESENT / ATTACH_PRESENT / CONTEXT_PRESENT│
                       │ TOOL_CLICK / BAR_CLICK                         │
                       ▼                                                │
                 ┌───────────┐                         ┌─────────────┐  │
                 │ collapsed │                         │  expanded   │──┘
                 └───────────┘                         └─────────────┘
                       ▲                                      │
                       │                                      │ BLUR 200ms
                       │                                      │ SCROLL_HISTORY 250ms
                       │   收起（三者任一，且 collapseEligible）│ OUTSIDE_CLICK 0ms
                       └──────────────────────────────────────┘
                              （G-Content / G-Tool / G-IME 任一成立则取消）

RUN_STATE_CHANGE：两态各自 no-op，只更新主键（stop 优先）。
任意 moment：G-Content ∨ G-Tool ∨ G-IME → 禁止 collapsed（stay expanded）。
```

图中的箭头是逻辑迁移；高度 easing 是视觉过渡，不改变逻辑状态。

### 2.6 仲裁伪码（设计示意，非实现）

```text
state = collapsed
pending_collapse = none          # {reasons: set, deadline_ms}
transitioning = false            # 仅视觉

on_event(e):
  if e in {FOCUS, CARET, INPUT, DRAFT_PRESENT, ATTACH_PRESENT, CONTEXT_PRESENT, TOOL_CLICK, BAR_CLICK}:
      cancel(pending_collapse); state = expanded
      if e == INPUT: apply_input_immediately()
      if e == TOOL_CLICK: active_tool = true
      return

  if e == RUN_STATE_CHANGE:
      update_primary(can_stop, stop_phase, send_mode)
      return                      # 不改 state，不取消/不创建 pending

  if state == collapsed:
      return                      # BLUR/SCROLL/OUTSIDE 已收敛，no-op

  if e in {BLUR, SCROLL_HISTORY, OUTSIDE_CLICK}:
      if !collapse_eligible(): cancel(pending_collapse); return
      if e == OUTSIDE_CLICK and target_in_stream_or_tool(): e = SCROLL_HISTORY
      add_reason(pending_collapse, e, deadline(e))
      schedule(evaluate_pending, deadline(e))
      return

evaluate_pending():
  if !collapse_eligible(): pending = none; return
  if e == SCROLL_HISTORY and reading_stopped(): remove_reason(SCROLL_HISTORY)
  if pending.reasons empty: return
  if now < pending.deadline: return
  collapse_to_collapsed()
```

`deadline` 取值：`OUTSIDE_CLICK=0ms`、`BLUR=200ms`、`SCROLL_HISTORY=250ms`。多个理由并存时按最早到期者求值；`FOCUS/CARET/INPUT/DRAFT/ATTACH/CONTEXT/TOOL_CLICK` 任一到达即清空 pending。`reading_stopped` 指用户回到底部（`at_bottom: false → true`）。

---

## 3. 两态信息架构清单

### 3.1 collapsed（收敛态）

**只保留三类元素**：

| 元素 | 内容 | 行为 | 无内容时 |
|---|---|---|---|
| `+` 工具/附件入口 | 图标按钮；有工作区时带状态点（不新增控件） | 展开 + 打开附件选择器；进入工具会话 guard | 可点 |
| placeholder / 展开触发器 | 单行提示文本（设计目标：动态后缀 `· Agent X · 工作区 Y`，截断）；`aria-expanded=false`、`aria-controls` 指向编辑区 | 点击/Enter/Space → 展开 + 聚焦 textarea；光标到 SE-2 cursor（越界则末尾） | 可点 |
| 主键（send-stop-voice 三态） | `can_stop` → stop；有文本（trim）→ send；空 → 语音听写；停止两瞬间沿用 `stop_phase` 文案 | 停止不展开/不收起；发送在可发时提交；语音在空态进入听写 | 可用（语音） |

**collapsed 不渲染**：textarea、完整工具栏（工作区按钮/Agent select/plan-goal/mic/模型等）、上下文 chips、草稿编辑器。它们不是靠视觉隐藏，而是从可 Tab 顺序/可访问树中移除；避免「看不见但能 Tab 到」。

**与卡面的差异（保留既有能力）**：卡面写 collapsed「只 +/placeholder/send-stop」。本设计把主键的第三态（空文本 → 语音听写）保留在 collapsed：`ComposerBar` 头注释明确「语音入口一个都不能丢」，且独立 mic 在 collapsed 不渲染。语音页入口通过主键在语音态的右键/长按（与现有 mic 右键打开 `/voice` 同语义）保留。这是对卡面的**能力保留说明**，不是新增按钮。

**上下文可见性**：工作区/Agent/mode 是 SE-2 偏好，不阻塞收敛；collapsed 通过 placeholder 动态后缀与 `+` 状态点提示当前上下文，不恢复 chips（chips 属于 expanded）。

### 3.2 expanded（展开态）

| 区域 | 元素 | 现状 | 目标态 |
|---|---|---|---|
| 输入面 | 多行 textarea | 单行起、auto_resize ≤ `MAX_HEIGHT_PX=200`、超出内部滚动 | 沿用；两态只改变「是否渲染」，不改 200 上限 |
| 上下文 | 工作区/附件 chips | 有则显示（`composer__ctx`） | 沿用；@引用按 SE-2 独立数组 |
| 左工具栏 | `+` 附件 | 有 | 沿用 |
| 左工具栏 | 工作区选择（`WorkspacePicker`） | 有；会话可锁 | 沿用 |
| 左工具栏 | Agent select | 有；会话可锁 | 沿用；作为 model 的现实映射（见 §3.3） |
| 左工具栏 | plan / goal 模式 | 有 | 沿用；**不等于 deep-think** |
| 左工具栏 | deep-think 开关 | **无** | **目标态**：本设计不定义 backend 字段；若实现需 SE-0 裁决 |
| 左工具栏 | web 联网开关 | **无** | **目标态**：同上 |
| 左工具栏 | model 选择 | **无独立控件**（Agent 决定 `model_name`） | **目标态/现实映射**：Agent select 承接；独立 model 下拉需新字段，SE-0 裁决 |
| 右工具栏 | quota 额度显示 | **无** | **目标态**：composer 无实时额度数据源；需 SE-0/后端接口，禁止伪造 |
| 右工具栏 | mic 听写 | 有；左键听写、右键 `/voice` | 沿用 |
| 右工具栏 | 主键 send-stop-voice | 有；stop 优先 | 沿用；expanded 仍保留 stop 优先 |
| 底部 | hint 脚注 | 有（`composer_hint`） | 沿用；可追加模式/模型提示（目标态文案，未实现） |

### 3.3 目标态 vs 现状差异表（不虚构现状）

| 控件（用户规格） | 现状（Verbot 真实符号） | 目标态 | 处置 |
|---|---|---|---|
| **deep-think（深度思考）** | 无 composer 控件；后端存在全局配置 `bailian_enable_thinking`，**不是**按消息/按任务字段 | 展开态可见开关，按消息生效 | **目标态，现状零承接**。禁止把 plan/goal 当 deep-think（plan/goal 是执行策略，不是推理深度）。若要做，需 SE-0 定义请求字段/后端语义；本设计不发明 |
| **web（联网）** | 无 composer 控件；`web_search` 是 Agent 工具，不是消息级开关 | 展开态可见开关 | **目标态，现状零承接**。需 SE-0/后端定义「本任务允许联网」的语义与工具策略 |
| **model（模型选择）** | 无独立模型下拉；真实选择物是 Agent（`agents` + `agent_id`；Agent 配置含 `model_name`） | 独立模型选择器 | **现实映射**：Agent select 即模型/执行者的选择入口；展示名可写「模型 / Agent」。独立下拉为**目标态**，需 SE-0 增字段；不伪造 |
| **quota（额度显示）** | composer 无实时额度；仅有 `composer_hint` 的预算叫停文案与 `budget_stopped` | 展开态显示额度/剩余 | **目标态，现状零承接**。需 SE-0 定义数据源（task token_budget / usage）；本设计不虚构数值 |
| **send（发送）** | 主键三态：stop > send（有文本）> voice（空） | 发送主键 | **沿用**；两态不改优先级 |
| **+ / 附件** | `pick_files` + `file_input`；上传后引用 | 展开态保留 | 沿用 |
| **工作区** | `pick_workspace` + `WorkspacePicker`；可锁 | 展开态保留 | 沿用 |
| **Agent** | `agent_id` select；可锁 | 作为 model 现实映射 | 沿用；独立 model 目标态另议 |
| **plan/goal** | `mode` 双按钮 | 目标态可保留 | 沿用；不与 deep-think 混同 |
| **🎤 听写** | mic 左键听写、右键 `/voice` | 展开态保留 | 沿用；collapsed 由主键第三态承接 |

**结论**：现状能承接的是 `model → Agent select` 与既有 `+ / 工作区 / plan-goal / mic / send-stop-voice`；`deep-think / web / quota / 独立 model 下拉` 是**目标态**，本设计只定义它们应在 expanded 出现，不定义数据/契约，也不在 collapsed 出现。**若未来实现卡要求它们「功能可用」，必须先过 SE-0 G1；本设计不阻塞两态本身。**

---

## 4. 切换时序、防抖与优先级

> 以下时延/像素均为**设计目标值，非实测**。实现卡可在 150–250ms 范围微调 blur，但必须保持相对顺序与开关条件。

### 4.1 常量与阈值

| 常量 | 设计值 | 说明 |
|---|---|---|
| `BLUR_COLLAPSE_MS` | 200ms | blur 防抖，避开「点工具按钮先 blur 后 click」；范围 150–250ms |
| `SCROLL_COLLAPSE_MS` | 250ms | 阅读收起防抖，避开惯性滚动；范围 200–300ms |
| `OUTSIDE_COLLAPSE_MS` | 0ms | 明确点外部/显式关闭，无内容立即收起 |
| `INPUT_EXPAND_MS` | 0ms | 输入优先，禁止延迟展开 |
| `HEIGHT_TRANSITION_MS` | 200ms | 高度 easing；范围 180–240ms |
| `ANCHOR_TOLERANCE_PX` | ≤ 2px | 历史视觉锚点允许偏差 |
| `IME_GRACE_MS` | 500ms | 沿用 `useImeEnter` 常量，不改 |
| `TOOL_SESSION_SAFETY_MS` | 30000ms | native 选择器取消无法感知时的 guard 安全超时 |

### 4.2 优先级铁律：输入 > 阅读 > 离开

1. **输入类事件最高**：`FOCUS` / `CARET` / `INPUT` / `DRAFT_PRESENT` / `ATTACH_PRESENT` / `CONTEXT_PRESENT` / `TOOL_CLICK` / `BAR_CLICK`。任一到达立即取消 pending 收起，保持/进入 expanded。
2. **阅读事件可被输入抢占**：`SCROLL_HISTORY` 只创建「可取消的 pending」；防抖窗内出现上述任一输入类事件 → 取消收起、expanded、光标就位。
3. **离开事件**：`BLUR` / `OUTSIDE_CLICK` 也受内容/工具/IME 硬 guard 约束；`OUTSIDE_CLICK` 0ms，但点在消息流/滚动条上按 `SCROLL_HISTORY` 处理，避免「想滚动却收起」。
4. **阅读结束**：用户回到底部（`at_bottom: false → true`）时，移除 pending 中的 `SCROLL_HISTORY` 理由；若没有 BLUR/OUTSIDE 理由，收起取消。
5. **运行态不参与优先级**：`RUN_STATE_CHANGE` 只更新主键；stop 永远优先于 send；它不能取消/创建收起 pending。

**仲裁伪码（与 §2.6 同源，摘要）**：

```text
如果 pending 存在:
    FOCUS/CARET/INPUT/DRAFT/ATTACH/CONTEXT/TOOL_CLICK → pending = none; state = expanded
    at_bottom 回到底部 → 只移除 SCROLL_HISTORY 理由
    pending 到期 && collapseEligible() → collapsed
```

### 4.3 高度补偿（空间稳定）

**目标**：expanded ↔ collapsed 的高度变化（Δ）不改变用户正在看的历史消息的屏幕位置；锚点偏差 ≤2px。

**职责划分（设计契约）**：

- `ComposerBar` 拥有自身两态与高度；在切换的**同一帧**给出 `height_before`、`height_after`（或差值 `delta`）与 `phase`。
- 持有 `stream_ref`/`useStreamFollow` 的一侧（Dashboard 经 ConversationPanel 暴露的布局桥，或共享布局 composable）负责滚动补偿。**ComposerBar 不直接操作消息流 DOM**。
- 补偿滚动必须标记为「程序化」：`useStreamFollow.on_scroll` 里已有 `programmatic` 标记，布局桥必须复用同一语义，避免补偿被误判为「用户上滑」而把 `at_bottom` 置 false。**这是实现硬要求。**
- `html` 已有 `scroll-behavior: smooth`；补偿必须用**非平滑**滚动（直接设置 `scrollTop` 或 `behavior:'auto'`），否则补偿会滞后、锚点漂移。

**补偿策略**：

| 场景 | 锚点 | 补偿 |
|---|---|---|
| 贴底（`at_bottom=true`） | 视口底部最后一条可见消息 | 展开 Δ>0：`scrollTop += Δ`；收起 Δ<0：`scrollTop -= |Δ|`（clamp 到 [0, scrollHeight-clientHeight]） |
| 阅读历史（`at_bottom=false`） | 视口顶部当前阅读内容 | `scrollTop` 不变；只让底部被新输入条占用，不移动阅读内容 |
| 内容不足一屏 / clamp 生效 | 无滚动 | 不调整；锚点自然 ≤2px（短会话） |
| reduced-motion | 同场景 | 无高度 easing，即时切换；补偿在同一帧完成，仍 ≤2px |

**过渡方式**：切换时逻辑状态立即更新；视觉高度在 `HEIGHT_TRANSITION_MS` 内 easing（设计目标 ease-out，具体曲线实现卡定）。若高度是逐帧变化，布局桥必须**逐帧**按当前高度差补偿，而不是只在 transitionend 补偿一次；否则中段会出现 >2px 漂移。若实现选择「布局立即切换 + 只对工具栏做淡入/位移动画」，也必须保证流区高度变化与 scrollTop 补偿同帧。**设计只约束不变量，不写 CSS 实现。**

**QueueBar（SE-7F）**：QueueBar 在 composer 上方；其增删高度变化由 SE-7F 保证零位移，不计入本设计的 Δ。两态高度补偿只处理 composer 自身高度差。

### 4.4 态可恢复（消费 SE-2 store）

| 时机 | 规则 | SE-2 接口 |
|---|---|---|
| 首次挂载 / 刷新 | 取当前 `session_id` 对应草稿：`hasContent(sid)` 为真 → expanded；否则 collapsed。不因 `DraftPrefs`（workspace/model/mode/permission）单独展开 | `loadDraft(sid)` / `hasContent(sid)` |
| 切会话 | 先 `flushDraft(old)`，再 `setActiveSession(new)`；按 `hasContent(new)` 定态；旧草稿不串入新会话；新会话无草稿 → collapsed + 默认 prefs | `flushDraft` / `setActiveSession` / `loadDraft` |
| 恢复光标 | expanded 后用 `cursor` 恢复选区；越界 `clamp(0, text.length)`；**页面刷新不自动抢焦点**，首次 FOCUS/CARET 时应用 | `ComposerDraft.cursor` |
| 预填（`ui.composer_prefill`） | 预填写入当前 session 桶（SE-2），触发 `DRAFT_PRESENT` → expanded；光标末尾 | SE-2 写入入口 |
| 发送被接受 | `clearContentKeepPrefs(sid)`：清 text/cursor/attachments/mentions/slash，保留 prefs；无内容但焦点仍在编辑器 → **保持 expanded**（FOCUS 是展开意图）；之后 BLUR/SCROLL/OUTSIDE 才可收起 | `clearContentKeepPrefs` |
| 发送失败 | 内容保留（SE-2 目标语义），态保持 expanded；不得因失败清空/收起 | SE-2 §5.4 |
| 旧全局键 | 只由 SE-2 一次性迁移；SE-3 不读 `verbot.composer.draft` | SE-2 §3.3 |

**实现期兼容**：SE-2 store 尚未落地时，实现卡可以先以现有 `text`/`attachments` 计算等价谓词，但**不得**新建第二个草稿真源；SE-2 落地后必须切到 `hasContent(sid)`。

### 4.5 三条关键时序

> 设计示意，非实测；时间点为逻辑顺序，不代表真实毫秒测量。

**时序 1 · 点工具按钮 → blur → 防抖 → 活跃工具 → 取消收敛**

| 时刻 | 事件 | 状态 / guard | 结果 |
|---|---|---|---|
| t0 | pointerdown `+` | 先置 `activeTool`（早于 blur） | 取消任何 pending；state=expanded |
| t0+ε | textarea BLUR | pending BLUR @200ms | 记录理由，不立即收起 |
| t0+50 | 文件选择器打开 | `activeTool=true` | 防抖到期时 `collapseEligible=false` → 取消 |
| t0+X | 选择/取消 | 工具会话结束；`activeTool=false` | **不自动收起**；等下一次 BLUR/SCROLL/OUTSIDE |
| t0+X+? | 点外部/失焦/滚动 | `noContent` 时 | 按对应防抖收起；有内容则永不收起 |

要点：`activeTool` 必须在 pointerdown 捕获阶段置位；若等 click 才置位，blur 的 200ms 可能先到而产生误收敛。

**时序 2 · 滚动历史 → 防抖 → 期间键入 → 取消收敛**

| 时刻 | 事件 | 状态 | 结果 |
|---|---|---|---|
| t0 | 用户上滑消息流，`at_bottom: true→false` | expanded | 记录 pending SCROLL @250ms |
| t0+120 | 用户点击/键入输入框（FOCUS/INPUT） | expanded | **取消 pending**；立即展开；光标就位 |
| t0+300 | 防抖本应到期 | expanded | 无 pending；不收起 |
| 反例 | 若 t0+250 前无输入 | expanded→collapsed | 收起；阅读锚点不变；焦点若在编辑器 → 转移到收敛触发器 |

**时序 3 · 发送 → 清草稿留偏好 → 无内容 → blur 收敛**

| 时刻 | 事件 | 状态 | 结果 |
|---|---|---|---|
| t0 | submit 被接受（SE-2 目标：接受后清） | expanded | `clearContentKeepPrefs(sid)`：内容清空、prefs 保留 |
| t0+ε | 焦点仍在编辑器 | expanded | FOCUS 不触发收起；不自动收起 |
| t0+? | 用户点击消息区/外部 | expanded | BLUR/OUTSIDE 进入防抖（0/200ms） |
| t0+?+200 | 无内容、无工具、无 IME | collapsed | 收起；焦点转移到收敛触发器；下次展开 prefs 仍在 |

**注意**：若实现仍沿用现状「submit 时立即 `text=''`」，时序相同；但 SE-2 目标语义是「接受后清、失败保留」，本设计按后者。

---

## 5. 边界 / 异常清单（B1–B10）

### B1 · 滚动收敛 vs 键入优先级

- 场景：用户在 expanded 且无内容，阅读滚动触发 250ms 收起窗；窗内点击/键入输入框。
- 行为：`FOCUS/CARET/INPUT/DRAFT_PRESENT/...` 任一到达立即取消 pending，保持 expanded；`INPUT` 立即生效；光标按 SE-2 cursor/末尾。
- Guard：输入类事件 > SCROLL_HISTORY；`at_bottom` 回到 true 也取消 SCROLL 理由。
- 验证：T3。

### B2 · blur 误收敛（工具按钮/菜单/附件选择器）

- 场景：点 `+`、工作区、Agent、模式、mic 或任何目标态工具，textarea 先 blur 后 click。
- 行为：pointerdown 先置 `activeTool`，BLUR 只记录 pending；到期时 `activeTool` 仍真 → 取消；工具会话结束后仍不自动收起，等下一次 BLUR/SCROLL/OUTSIDE。
- Guard：G-Tool；native 文件选择器取消无法感知时用 30s 安全超时清除 guard，避免永久卡在 expanded。
- 验证：T4。

### B3 · 防抖抖动（高频 focus/blur / 惯性滚动）

- 场景：1 秒内多次 focus/blur，或滚动惯性持续事件。
- 行为：只保留一个 pending 记录（理由集合 + 最早 deadline）；重复理由合并；输入类事件清空；同一防抖窗内逻辑状态最多一次 collapsed；视觉过渡合并，不叠加。
- Guard：pending 单例；`transitioning` 只影响视觉，不排队事件。
- 验证：T5。

### B4 · 移动软键盘（响应式/未来场景）

- 场景：软键盘弹起/收起，`visualViewport` 高度变化。
- 行为：键盘弹起是输入意图 → expanded；键盘收起不自动收起（可能只是切回桌面）；若键盘收起导致 BLUR 且无内容 → 按 200ms 防抖收起；有内容/工具/IME → 保持 expanded。仅视口 resize 不得触发收起。
- Guard：输入意图优先；高度补偿使用视觉视口高度，锚点 ≤2px。
- 说明：当前 Verbot 是 Tauri 桌面壳，无软键盘实测；本条为响应式目标态设计，不冒充真机。
- 验证：T7（浏览器模拟/未来真机，标非实测）。

### B5 · a11y（焦点顺序 / 可再达 / aria-expanded / reduced-motion）

- 收敛态：`+`、placeholder 展开触发器、主键按视觉顺序可 Tab；placeholder 触发器带 `aria-expanded=false`、`aria-controls` 指向编辑区；不可见控件不进入可访问树/Tab 顺序。
- 展开态：工具栏全部可 Tab；主键/停止可聚焦；编辑器有可读 label（placeholder 不能替代 label）。
- 收起时可再达：若焦点在编辑器，收起后焦点转移到收敛触发器（不落到 body）；Tab/Enter/Space 可再次展开，焦点回到 textarea 的 SE-2 cursor 位置。
- 态变化：`aria-expanded` 精确反映 collapsed/expanded；用户主动切换时用 `aria-live=polite` announce 一次；程序化恢复（刷新/切会话）不重复播报，避免噪音。
- reduced-motion：`prefers-reduced-motion: reduce` 时高度过渡降为即时（0ms 或 ≤50ms），滚动补偿同帧完成；无眩晕动画。
- 验证：T8。

### B6 · 与 SE-2 草稿持久联动

- 场景：切会话、刷新、预填、发送、发送失败。
- 行为：态恢复只看 `hasContent(sid)`；全元数据由 SE-2 `loadDraft` 恢复；发送接受后 `clearContentKeepPrefs`；发送失败内容保留；旧全局键只由 SE-2 迁移。
- Guard：SE-3 不新建草稿 ref/键；workspace/model/mode/permission 不单独触发展开。
- 验证：T9。

### B7 · 运行态（stop / outbox）

- 现状（SE-7F 前）：`composer_send_blocked` 只禁发送，不禁输入；两态在 run 中照常工作；主键为 stop，stop 文案沿用 `stop_phase` 两瞬间。
- SE-7F 后：输入仍可；发送意图进入 outbox 队列；QueueBar 独立于两态；队列增删零位移；不强制 expanded。
- Guard：G-Run；`RUN_STATE_CHANGE` 不改变逻辑态；stop 在 collapsed/expanded 都可见。
- 观察（交主控 G3）：现状 `can_stop` 包含 `waiting_input`，主键一直是 stop；`waiting_input` 的回复依赖 `submit`/Ctrl+Enter。两态不改变该优先级，若 G3 调整发送入口需同步复测 T10。
- 验证：T10。

### B8 · IME

- 场景：中文选字/候选窗/回车提交/听写文本落地。
- 行为：`is_composing` 或 `IME_GRACE_MS=500` 内：不收起、不提交；候选窗导致的 blur 不触发收起；compositionend 后按新状态重新求值；听写文本在 composition 期排队，结束后落地并触发 `INPUT/DRAFT_PRESENT`。
- Guard：G-IME；沿用 `useImeEnter.is_ime_busy`，不另造一套判定。
- 验证：T11。

### B9 · 附件 / 活跃工具永不收敛

- 场景：有附件、@引用、未消费 slash、菜单/选择器/上传/听写在活跃。
- 行为：以上任一存在时，BLUR/SCROLL/OUTSIDE 均不能收起；删除最后一个附件/引用、清空 slash、关闭所有工具后，guard 解除；下一次 BLUR/SCROLL/OUTSIDE 才可收起。
- Guard：G-Content / G-Tool；两者是硬 guard，不是「提示/建议」。
- 验证：T12。

### B10 · 空间稳定

- 场景：展开/收起、reduced-motion、QueueBar 出现/消失、短会话/长会话。
- 行为：只对 composer 自身 Δ 做补偿；贴底锚最后可见消息，阅读锚顶部内容；非平滑补偿；逐帧补偿；QueueBar 变化不计入；短会话 clamp 自然 ≤2px。
- Guard：锚点偏差 ≤2px；过渡 180–240ms；reduced-motion 即时；不产生中间滚动条闪烁/布局抖动。
- 验证：T6。

---

## 6. 逐项可测行为标准（T1–T12）

> 这是给未来实现卡的验收规格，不是本轮实测。纯逻辑项用 reducer 单测（fake timers，不 import `.vue`）；DOM/布局项用浏览器/真壳测量（主控 G2/G3）。阈值是设计目标值。

| # | 场景 | 操作 | 断言 / 阈值 | 测试层 |
|---|---|---|---|---|
| **T1** | 展开触发（任一） | 分别执行 FOCUS、CARET、INPUT、DRAFT_PRESENT、ATTACH_PRESENT、CONTEXT_PRESENT、TOOL_CLICK、BAR_CLICK | 每项执行后 `state==='expanded'`（7+1 组合逐项断言）；BAR_CLICK 后编辑器获得焦点且光标=SE-2 cursor（越界则末尾） | reducer 单测 + DOM 焦点断言 |
| **T2** | 收敛条件矩阵 | 无内容时分别 BLUR/SCROLL_HISTORY/OUTSIDE_CLICK；有文本/附件/@引用/未消费 slash/活跃工具时重复三种 | 无内容三理由：防抖后 `collapsed`（BLUR 200ms、SCROLL 250ms、OUTSIDE 0ms）；有任一内容/工具：100% `expanded`，且 pending 被清空（断言无跨态 timer） | reducer 单测（矩阵 3×6） |
| **T3** | 输入 > 阅读 | expanded 无内容，t0 触发 SCROLL，t0+120 键入/聚焦 | t0+250 仍 `expanded`；`collapsed` 迁移计数=0；光标在键入位置；t0+500 后 BLUR 才可收起 | reducer 单测（fake timers） |
| **T4** | blur 防误收敛 | expanded 无内容，pointerdown `+`，t0+5 textarea blur，t0+50 工具会话活跃 | t0+200 仍 `expanded`（G-Tool）；工具会话结束后不自动收起；再点外部（无内容）→ 0ms `collapsed` | reducer + 源码门禁（pointerdown 置 guard） |
| **T5** | 防抖抖动 | 1s 内 10 次 focus/blur；另测 20 次滚动事件 | 同一防抖窗内逻辑 `collapsed` 迁移 ≤1 次；无「收起→展开→收起」抖动；视觉过渡不叠加（transition 计数≤1/窗） | reducer 单测 + 视觉测量 |
| **T6** | 高度补偿 | 长会话贴底/阅读两种锚点；记录锚点元素 `getBoundingClientRect().top`；展开与收起 | 锚点位移 ≤2px（开始/中段/结束各测）；过渡时长 180–240ms；reduced-motion 下时长 0 或 ≤50ms 且位移 ≤2px | 浏览器/真壳（主控 G2/G3；标非实测） |
| **T7** | 移动软键盘 | 模拟 `visualViewport` 高度 -300px（弹起）→ 收起；有草稿/无草稿两态 | 弹起 → `expanded`；收起有草稿 → 仍 `expanded`；仅 resize 不触发 `collapsed`；锚点 ≤2px | 浏览器视觉视口模拟（设计示意；无真机） |
| **T8** | a11y | 键盘 Tab/Enter/Space；收起后焦点；`aria-expanded`；reduced-motion | 收敛态 `aria-expanded=false`、展开 `true`；收起时焦点落在收敛触发器（非 body）；Enter/Space 展开并聚焦 textarea 且光标正确；`aria-live` 每次用户切换只播报 1 次；reduced-motion 无长动画 | DOM/源码门禁 + 真壳（G2/G3） |
| **T9** | 草稿联动（SE-2） | seed 草稿（text+cursor+2附件+1@ref+prefs）→ 挂载/切会话；发送接受；发送失败 | 有草稿 → `expanded` 且全元数据恢复；cursor 不越界；发送接受后 `clearContentKeepPrefs` → 内容空、prefs 保留、焦点仍在 → `expanded`；blur 后 200ms `collapsed`；发送失败内容保留且不收起；SE-3 无第二草稿源 | reducer + store 单测（fake storage；不 import .vue） |
| **T10** | 运行态 | `can_stop=true`（含 stop_phase 两瞬间）；收起态检查 stop；键入；run 结束；SE-7F 后输入 enqueue | 收起态主键可见且为 stop；点 stop 不展开/不收起；键入 → `expanded`；SE-7F 下 enqueue spy 被调用（非 lock）；`RUN_STATE_CHANGE` 不改变 collapsed/expanded；run 结束主键回 send/voice | reducer + 组件/spy（G3 真后端） |
| **T11** | IME | compositionstart → BLUR/SCROLL；compositionend + 500ms 内 Enter；听写文本组合期到达 | composing/宽限期内不收起、不提交；候选窗 blur 不收起；compositionend 后按内容/guard 重新求值；听写文本结束后落地并触发展开 | reducer + 纯函数单测（fake timers） |
| **T12** | 永不收敛 guard | 有附件/@ref/slash/活跃工具时分别执行 BLUR/SCROLL/OUTSIDE；移除最后内容后再 BLUR | 前 3×4 组合全部 `expanded`；移除最后内容后下一条 BLUR 200ms → `collapsed`；工具取消不自动收起、下一次外部点击可收 | reducer 单测（矩阵） |

**统一阈值表**：blur 200ms ±20；scroll 250ms ±20；outside 0ms；高度过渡 200ms（允许 180–240）；锚点 ≤2px；IME grace 500ms（沿用，不改）；高頻抖动逻辑迁移 ≤1/窗；过渡动画不叠加。

**测试分层（实现卡约束）**：

- **纯 reducer**（不 import `.vue`）：T1–T5、T9–T12 的态/guard/防抖矩阵；用 fake timers 与可注入的 `hasContent/cursor`。
- **DOM/源码门禁**：T8 的 aria/焦点属性；若 vitest 禁止 import `.vue`，用源码门禁 + 浏览器 harness（或主控 G2/G3 真壳）。
- **浏览器/真壳实测**：T6/T7 的布局/锚点/视觉视口，由主控 G2/G3 跑；本设计只给阈值，不冒充实测。

---

## 7. 跨卡接口、依赖与停手核对

### 7.1 SE-2（草稿真源）

| 需求 | SE-2 接口 | SE-3 用法 |
|---|---|---|
| 判断有无内容 | `hasContent(sid)` | 决定恢复态与收起 guard |
| 恢复全元数据 | `loadDraft(sid)`（text/cursor/attachments/mentions/slashCommand/prefs） | 展开后由父级/实现卡回灌；SE-3 不另存 |
| 发送清内容留偏好 | `clearContentKeepPrefs(sid)` | 发送接受后；无内容且焦点仍在 → 保持 expanded |
| 态恢复时机 | `setActiveSession` / `flushDraft` | 切会话先存旧读新；刷新按 active sid |
| 光标 | `DraftCursor` | 展开后恢复；越界 clamp；刷新不抢焦点 |

**禁止**：SE-3 新建 `ref` 草稿、新 localStorage 键、或从 `DRAFT_KEY` 直接读。

### 7.2 SE-5 / ConversationPanel（滚动与布局桥）

- `ConversationPanel` 当前持有 `stream_ref` 与 `useStreamFollow`（`at_bottom` 在内部），且 `html` 有 `scroll-behavior: smooth`。两态需要两个**跨组件出口**：
  1. **阅读信号**：用户主动 `at_bottom: true→false` 时通知 composer 层（prop/emit/共享 composable 三选一，由实现卡定）；程序化跟随/高度补偿不得触发。
  2. **高度补偿**：composer 层把高度差交给持有 `stream_ref` 的一侧；该侧按 `at_bottom` 决定底部锚/顶部锚，并复用/扩展 `programmatic` 标记，确保补偿不被计为用户上滑；补偿用非平滑滚动。
- 这两个出口是 SE-5 基座的扩展点；SE-3 只定义接口语义，不改 `ConversationPanel` 源码。

### 7.3 SE-7F（outbox / QueueBar）

- 运行中发送锁解锁：`Dashboard.composer_send_blocked` 从「拦截」改为「入队」；两态不参与该判断。
- QueueBar 位于 composer 上方：其高度变化不计入本设计的 Δ；SE-7F 承诺队列增删零位移。
- 运行态主键：两态都保留 stop；队列存在不强制 expanded；run 结束恢复 send/voice。
- 现状兼容：SE-7F 未落地前，run 中只锁发送不锁输入；两态照常工作，T10 分「SE-7F 前/后」两档断言。

### 7.4 目标态工具（deep-think / web / model / quota）

- **现状零承接**：`ComposerBar` 没有 deep-think/web/quota 控件，也没有 composer 级实时额度；`model` 的现实承接是 Agent select。
- **本设计不新增 backend 字段**；若实现卡要求这些控件「功能可用」，必须先由 SE-0 G1/AG-ARCH 定义请求/数据语义；否则只能作为视觉占位（本设计不推荐伪造）。
- **plan/goal ≠ deep-think**：plan/goal 是执行策略（`CommandMode`），不是推理深度；不得用 mode 冒充 deep-think。
- 这是交给主控/SE-0 的**目标态差异**，不阻塞两态设计本身。

### 7.5 停手核对

| 停手条件 | 本设计结论 |
|---|---|
| 目标态工具与现状映射冲突无法两全 | **不触发停手**：`model` 映射到 Agent select；deep-think/web/quota 明确标为目标态、无现状承接，交 SE-0 裁决；不冒充现状 |
| 与 SE-2 store 矛盾 | **不触发**：只消费 `hasContent/loadDraft/cursor/clearContentKeepPrefs`，不另立真源 |
| 与 SE-7F outbox / 运行态锁输入矛盾 | **不触发**：两态与 outbox 正交；run 中 stop 保留；SE-7F 前/后都成立；`waiting_input` 主键 stop 优先为现状观察，交 G3 复测 |
| 与 scroll/高度补偿无接口 | **不是停手，是依赖**：`ConversationPanel` 的阅读信号与布局桥是 SE-5/G2 的扩展点；本文给出所需接口语义；实现卡必须落实，否则 T3/T6 不可测 |
| 章节缺失/不可测 | **不触发**：§1–§6 全覆盖，T1–T12 有断言/阈值/测试层 |

---

## 8. 非实测声明与交 G1 确认项

**设计示意，非实测**：本设计没有起服务、没有跑真壳、没有浏览器自动化截图；源码现状是只读符号核对。所有时延（200/250/500ms）、高度（200px）、像素（≤2px）、过渡（180–240ms）都是设计目标值；实现卡与主控 G2/G3 真壳测量后才能声称达成。

**交 SE-0 G1 确认（客户端设计提议，不阻塞本卡）**：

1. 两态事件是否需要作为正式事件/埋点进入契约（本文按纯客户端 UI 态设计，不新增 WS/HTTP 字段）。
2. `deep-think` / `web` / `quota` / 独立 `model` 的下拉是否需要 backend 字段；若需要，先冻结再实现。
3. `ConversationPanel` 的 `at_bottom` 出口与高度补偿布局桥由 SE-5 还是 G3 实现（本文只定义语义与不变量）。
4. `waiting_input` 下主键 stop 优先与「回复」发送入口的现状关系，是否在 G3 与 SE-7F 一并调整（本文不改）。

**已确认不做的**：不新增草稿真源、不改后端契约、不改停止语义、不写框架/CSS、不引入第三方依赖、不引用 L3、不读/回显密钥、不重启服务、不 commit。