# SE-6F · 实现：clarify 澄清卡前端 + 其他输入归一化 + clarify store slice（Wave3 · FE）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P7/P9 / §2 所有权 / §4 G3；用户 portfolio #6（8.2 工程）；**SE-0 动作 1/2/3（clarify 走 conversation_message.metadata.clarify + POST /tasks/{id}/clarify）+ D58**；SE-5（双仓 + 任务卡插槽扩展点）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：新模块 + 源码门禁/纯函数单测 + **10 项实测表（前端可测部分）** + hook/接线规格 + `doc/电子规划/se/report/SE-6F-报告.md`
- 相位：Wave3 FE 泳道（SE-0+SE-5 后）。**只新建模块 + 单测**；`Dashboard.vue`/`sessionCards.ts` 接线由**主控 G3** 按本卡规格做（SE-5 已留插槽）。
- 技术栈：Vue3+TS+Pinia；纯函数零 IO 可 vitest；不新增依赖；不新增 LLM；颜色走 CSS 变量暗/亮。

---

## 0. 前置事实（先读）

1. **clarify 承载通道（SE-0 冻结）**：`conversation_message` role=assistant `metadata.clarify={cardId,round,slots[],questions[],resumeToken,allowOther:true,defaultIfSkipped,status:"awaiting_input",assumptionNote?}`。**无新 WS 事件**。前端见 `metadata.clarify` 渲染 ClarifyCard。
2. **resume 端点（SE-0 冻结）**：`POST /api/v1/tasks/{id}/clarify` body `{resumeToken,slotPatch?,otherText?,skip}` → `{ok,cardVersion,newIntents?}`；同 resumeToken 幂等。
3. **评估器在后端**（SE-6B）：defects→gaps→routes（TOOL_RESOLVABLE>SAFE_DEFAULT>ASK_USER>UNRESOLVABLE）+ 记忆去重 + questions≤3 由 **Python clarify_evaluator** 产出，经 metadata.clarify 下发。**前端不重造评估器**，只渲染 questions + 归一化其他输入。
4. **双仓复用**（SE-5）：clarify 事件**只 patchCard**（更新卡 status=awaiting_input/resolved/superseded），**禁 append 新消息**（clarify 卡是 assistant message 的 metadata 渲染，不是独立 message append）。复用 sessionCards patchCard + card:changed 局部重渲。
5. **SE-5 扩展点**：任务卡内联插槽（clarify 卡挂载点）+ store patch 通道。本卡 ClarifyCard 即插该插槽。
6. **非阻塞**：clarify 挂起期间**会话输入仍可用**（用户规格）；clarify 卡 status=awaiting_input badge「等待确认」，不锁 composer（与 SE-7F outbox 协同：挂起时输入可发→排队或新轮）。
7. **newIntents 新轮**：其他输入不可映射部分 → 后端 append 为新轮（新 task/round），前端渲染**显式时间线通知「已新增需求：…」**（禁静默丢弃）。前端只渲染通知，新轮创建由后端（SE-6B）。
8. **测试禁 import .vue** → ClarifyCard 源码门禁；normalizeOther/clarify reducer 纯函数单测。
9. 密钥/服务/git 铁律同派发说明 §3。真壳验收主控 G3；浏览器态自测标非真壳。开工现采 git status；定位按符号名。

## 1. 可写路径（白名单）

- `frontend/src/components/workbench/ClarifyCard.vue`（**新建**：选项 + 其他补充内联 textarea + 跳过）
- `frontend/src/stores/clarify.ts`（**新建**：clarify slice，复用 sessionCards patchCard；状态 awaiting_input/resolved/superseded/expired）
- `frontend/src/utils/clarifyResume.ts`（**新建**：`normalizeOther(text,ctx)→{slotPatch,newIntents}` 纯函数 + resume payload 构造 + resumeToken 客户端幂等去重）
- `frontend/src/api/clarify.ts`（**新建**：`postClarify(taskId,{resumeToken,slotPatch,otherText,skip})` 调 SE-0 端点）
- `frontend/tests/se6f-clarify-resume.spec.ts`（**新建**：normalizeOther 纯函数单测）
- `frontend/tests/se6f-clarify-card.spec.ts`（**新建**：源码门禁）
- `doc/电子规划/se/report/SE-6F-报告.md`（新建，含**主控 G3 接线规格**：ClarifyCard 挂 SE-5 哪个插槽 / clarify slice 如何接 sessionCards patch 通道 / import 行）

## 2. 禁止

- 直接改 `Dashboard.vue`/`sessionCards.ts`/`ComposerBar.vue`/工作台消息组件（共享文件 = **主控 G3** 接线；本卡只交规格）。
- clarify 事件 **append 新消息**（只 patchCard）；前端重造评估器（defects→gaps→routes 是 SE-6B）；前端直写记忆（三层回写是 SE-6B）。
- 弹模态框承载「其他补充」（须**内联 textarea**）；强制选选项才能提交其他（须允许只开输入不选）；静默丢弃 newIntents。
- 新增 WS 事件 / 改 metadata.clarify 字段语义（SE-0 冻结）；新增依赖/LLM；测试 import .vue。
- 起 mock/伪造真壳/浏览器态冒充真机；重启/kill 服务、起真壳；commit/push/stash/checkout/reset/clean；读取/回显密钥；引用 L3；碰 PET 链/SE-7F 文件。

## 3. 动作

### 动作 1 · ClarifyCard.vue（内联渲染于时间线最后回答卡）
- 渲染于 SE-5 任务卡内联插槽（**不跳转/不新页**），数据源 = `metadata.clarify`。
- **questions≤3**，每问 options 列表 + **末尾固定「其他补充…」** → 点击展开**内联 textarea**（**非模态**）。
- **允许只开其他输入不选选项**提交（allowOther 恒 true）。
- **「跳过」按钮** → 用 `defaultIfSkipped` 安全默认 + 显示 `assumptionNote`（「已按默认假设：…」）。
- **status badge**：awaiting_input→「等待确认」；resolved→「已确认」；superseded/expired→灰显 + 按钮 disabled + **内容保留可展开**。
- **非阻塞**：卡显示期间 composer 仍可用（不锁输入）。
- 提交 → `clarifyResume` 构造 payload → `api/clarify.postClarify` → 成功后 patchCard status=resolved（局部重渲）。
- 颜色走 CSS 变量暗/亮；源码门禁断言内联 textarea/非模态/允许只其他/跳过默认+assumptionNote/badge/superseded 灰禁保留/非阻塞。

### 动作 2 · clarifyResume.ts（纯函数核心）
- **`normalizeOther(text, ctx) → {slotPatch, newIntents}`**（零 IO 可单测）：
  - 可映射到已知 slot → `slotPatch`（结构化补槽）。
  - 不可映射 → `newIntents`（数组，后端 append 为新轮）；**禁静默丢弃**（任何非空其他输入必落 slotPatch 或 newIntents）。
  - ctx = 当前 clarify slots/questions 上下文（供映射判定）。
- **resume payload 构造**：`{resumeToken, slotPatch?, otherText?, skip}`；skip=true 时带 defaultIfSkipped 语义。
- **resumeToken 客户端幂等**：同 token 重复提交去重（防抖/禁重复点击），权威幂等在后端（SE-6B Redis SETNX）。
- 纯函数单测：空其他输入 / 可映射→slotPatch / 不可映射→newIntents / 多意图拆分 / 同 token 去重。

### 动作 3 · clarify.ts store slice
- 复用 sessionCards **patchCard**（clarify 事件只 patch 卡 status，不 append message）。
- state：`clarifyByCardId Map<cardId,{resumeToken,status,questions,slotPatch,assumptionNote}>`。
- actions：`applyClarify(metadata)`（从 conversation_message.metadata.clarify 入态 + patchCard awaiting_input）/ `resolveClarify(cardId,result)`（patchCard resolved）/ `supersedeClarify(cardId)`（灰禁保留）。
- getters：`activeClarify`（当前 awaiting_input 卡）。
- **不另立消息真源**（clarify 卡是 assistant message metadata 渲染）。

### 动作 4 · api/clarify.ts
- `postClarify(taskId, body)` → `POST /api/v1/tasks/{id}/clarify`（SE-0 端点）；沿用既有 api/request 鉴权/错误码处理；silent 选项按需。

### 动作 5 · 主控 G3 接线规格（报告必含）
- ClarifyCard 挂 SE-5 任务卡内联插槽的确切位置（组件名/插槽名/props）。
- clarify slice 接 sessionCards patch 通道的方式（import 行 + applyClarify 调用点：WS conversation_message 归一化后见 metadata.clarify → applyClarify）。
- newIntents 新轮通知「已新增需求：…」的渲染挂载点（时间线 notice，后端 append 新轮后前端渲染）。
- import/挂载 diff 草案（主控据此接线，本卡不直接改共享文件）。

## 4. 验收（10 项，前端可测部分贴原始输出；真后端 E2E 主控 G3）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 全工具可解→无卡 | metadata 无 clarify（needClarify=false）→ 不渲染 ClarifyCard；贴源码门禁/单测（后端判定 SE-6B，前端只断言无 clarify 不渲染） |
| V-2 | 记忆命中→不重复问 | 前端断言：同 slot 已 resolved 不再渲染问（权威去重 SE-6B，前端渲染层断言）；贴门禁 |
| V-3 | questions≤3 allowOther | 渲染 questions≤3，每问 allowOther=true + 末尾「其他补充…」；贴源码门禁 |
| V-4 | 仅其他输入提交 | 不选选项只填其他 textarea → 可提交；normalizeOther 不可映射→newIntents；贴纯函数单测真值 |
| V-5 | newIntents 新轮通知 | 不可映射其他输入 → 渲染「已新增需求：…」通知（不静默丢弃）；贴门禁 + 单测 |
| V-6 | resumeToken 幂等 | 同 token 客户端去重（重复点击不重复发）；贴单测（权威×3 幂等 SE-6B/G3） |
| V-7 | 跳过→默认+assumptionNote | 点跳过 → defaultIfSkipped + 显示 assumptionNote；贴门禁 |
| V-8 | superseded/expired | 灰显 + 按钮 disabled + 内容可展开；贴门禁 |
| V-9 | 非阻塞 | clarify awaiting_input 期间 composer 不锁（send 可用）；贴门禁（与 SE-7F 协同 G3 复核） |
| V-10 | 零错+双主题+门禁 | console errors=0；暗+亮截图（浏览器态标非真壳，真壳 G3）；纯函数单测+源码门禁全绿；vue-tsc clean；既有测试不回归 |

## 5. 上报 / 停手

- 需直接改 Dashboard/sessionCards/ComposerBar（共享文件）→ 停，交主控 G3 接线（本卡只交规格）。
- 需前端重造评估器 / 直写记忆 / 新增 WS 事件 / 改 metadata.clarify 语义 → 停（越界/改契约）。
- normalizeOther 映射规则与后端 slot 定义不一致 → 贴证据交主控（SE-6B/6F 契约对齐）。
- 真后端 E2E（V-1/2/6 权威部分 + 挂起续跑）由**主控 G3** 跑；子智能体只交前端单测/门禁/浏览器态自测（标非真壳）。
- 与 SE-7F outbox 非阻塞协同冲突 → 贴证据交主控 G3 裁决。