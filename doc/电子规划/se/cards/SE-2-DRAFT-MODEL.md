# SE-2 · 设计文档：sessionId 分桶草稿状态模型（Wave1 · 纯设计，零源码）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P2 / §3；用户 portfolio #2；`doc/架构决策记录.md` **D56**（Session 一等实体，thread_id=session_id）；SE-0 动作 6（草稿键形冻结）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：`doc/电子规划/se/design/SE-2-草稿状态模型.md`（新建）+ `doc/电子规划/se/report/SE-2-报告.md`（新建）
- **本卡只产设计文档，不改任何源码**。实现并入 SE-5（基座）/ SE-7F（outbox payload 对齐）。

---

## 0. 前置事实（先读）

1. **现状 = 全局单例纯文本草稿**。`ComposerBar.vue:635` `DRAFT_KEY='verbot.composer.draft'`（**无 sessionId 分桶**）；`watch(text):637-645` 每次写 localStorage（**只有 text，无光标/附件/模型偏好**）；`onMounted:647-657` 仅 `!text.value` 时恢复；`submit():467-474` emit 后 `text=''` 但 watch 随即 `removeItem`（发送后草稿清，但**模型偏好/附件不独立保留**）。无多标签同步。
2. **会话切换清空消息**。`session.ts:174-183 openSession`：`current_session_id` 变 → `messages/tasks=[]` 重新拉取。**草稿不在 store**，在组件内 → 切会话/刷新组件重建即丢分桶上下文。
3. **全局 prefill 单例**。`ui.ts:40,183 composer_prefill ref<string>` 是全局预填，非分桶。
4. **D56**：session_id VARCHAR(64) 是会话主键；切换 Agent/工作区**必须新建 Session**（绑定不可变）。⇒ 草稿分桶键 = **session_id**（用户规格称 threadId，Verbot 映射为 session_id）。
5. **消息/运行态服务端持久**：用户消息 Java 落 conversation_logs（D56），运行态 tasks/task_runs + Redis breadcrumb。草稿是**客户端**持久（用户规格），不进 backend contracts。
6. **背景任务**：Verbot 用 **WebSocket**（非 SSE/worker event-stream），`ws/client.ts` 单连接重连全量恢复；任务切走仍跑（后端 LangGraph + checkpointer），回来靠 openSession 重拉 + WS 增量。设计须映射到** WS 现实**，不虚构 worker。
7. **技术栈裁决**：改造进 **Vue3+TS+Pinia**（非原生 JS）。设计给 **TS 类型 + Pinia store/持久化伪码**，纯函数可 vitest 单测；不新增第三方依赖。
8. 只读引用：`ComposerBar.vue`/`session.ts`/`ui.ts`/`api/task.ts`/`ws/client.ts`。定位按符号名。

## 1. 可写路径（白名单）

- `doc/电子规划/se/design/SE-2-草稿状态模型.md`（**新建**，唯一设计交付）
- `doc/电子规划/se/report/SE-2-报告.md`（新建）

## 2. 禁止

- **改任何源码**（.ts/.vue/.py/.java/.css/.sql/contracts）；本卡纯设计。
- 虚构 Verbot 不存在的机制（SSE/worker event-stream/threadId 路由）当现状；须映射到 WS + session_id + LangGraph 现实，差异处标注「用户规格 vs Verbot 现实」。
- 重新定义 backend 契约字段（草稿是客户端，键形引用 SE-0 动作 6 / D56）。
- 读取/回显密钥；重启服务；commit；引用 L3 编码。
- 把设计示意当实测（截图/数据须标「设计示意，非实测」）。

## 3. 动作（设计文档必含章节，逐项落地）

### 章节 1 · 一句话哲学 + 范围
「草稿是**会话级、含全元数据、存于组件外 store** 的客户端持久态；切会话『存旧读新』，发送『清草稿留偏好』，背景任务靠 WS+服务端持久跨切走/刷新恢复。」明确本草稿模型与 SE-3 两态、SE-7F outbox 的边界（草稿=未发送输入；outbox=运行中排队已提交项）。

### 章节 2 · TS 类型（交付物核心）
给出完整 TS interface/type：
- `ComposerDraft { text:string; cursor:{start,end}; attachments:AttachmentRef[]; mentions:MentionRef[]; slashCommand?:SlashCmd; workspace:string; model:string; mode:Mode; permission:Perm; updatedAt:number }`（字段名对齐 SE-0 动作 6 / SE-7F payload）。
- `DraftBucket = Record<session_id, ComposerDraft>`；`DraftPrefs`（模型/模式/权限/工作区等**发送后保留**的偏好子集）与 `DraftContent`（text/cursor/attachments/mentions/slash **发送后清**）分离。
- `AttachmentRef/MentionRef/SlashCmd` 结构（引用既有 ComposerBar defineModel :88-94 的 attachments/agent_id/workspace_path/mode 形状，不重造）。
- store state 类型：`{ buckets:DraftBucket; activeSessionId:string|null; prefs:DraftPrefs }`。

### 章节 3 · Pinia store + 持久化伪码（交付物核心）
- store 定义（`stores/composerDraft.ts` 设计，**非实现**）：state/getters/actions 伪码。
  - `saveDraft(sessionId, patch)`：写 bucket + 持久化（防抖见章节 5）。
  - `loadDraft(sessionId)`：读 bucket → 恢复全元数据 + 光标。
  - `clearContentKeepPrefs(sessionId)`：发送后清 DraftContent，保留 DraftPrefs。
  - `deleteBucket(sessionId)`：会话删除时清理。
  - `setActiveSession(sessionId)`：**存旧读新**（见章节 4）。
- **持久化层裁决**：localStorage（小文本/偏好）vs IndexedDB（附件 blob/大草稿）——给权衡表 + 推荐（附件大 → IndexedDB；纯文本偏好 → localStorage；给降级：隐私模式不可写时仅失持久不阻断输入，沿用 ComposerBar:641-643 catch 语义）。
- 键形：`verbot.composer.draft.{session_id}`（SE-0 冻结）；旧全局键 `verbot.composer.draft` 的**迁移策略**（一次性读旧→并入当前 session bucket→删旧键）。
- **状态在 store 外于组件**：组件只读写 store，禁止组件内 ref 当草稿真源；**禁止全局单例输入**（现状 DRAFT_KEY 单例须废）。

### 章节 4 · 切换时序「存旧读新」（交付物核心）
给时序图/伪码：
1. 切会话前：`saveDraft(oldSessionId, 当前组件全态含光标)`（存旧）。
2. `setActiveSession(newSessionId)`：store 切 active。
3. 切会话后：`loadDraft(newSessionId)` → 组件恢复 text/cursor/attachments/model/mode/workspace（读新）。
4. 与 `session.ts openSession:174-183`（清 messages/tasks）的**协同**：草稿恢复独立于消息拉取，互不阻塞；openSession 清消息**不清草稿 bucket**。
5. **刷新恢复**：onMounted 从持久层读 activeSession bucket（含光标）；背景任务进度靠 openSession 重拉 tasks + WS 增量恢复（映射 Verbot WS 现实，非 worker）。
6. **窗口切换**（Tauri 主窗↔pet 窗 / 浏览器标签）：草稿存 store+持久层，切回读 bucket；pet 窗不承载主输入草稿（边界）。

### 章节 5 · 防抖 / 多标签同步 / 删除清理 / 发送语义
- **防抖**：text 高频输入 → 持久化写防抖（建议 300-500ms，给权衡：太短 IO 频繁、太长刷新丢字）；光标/附件变更即时写或合并防抖。
- **多标签同步**：`storage` event（localStorage 跨标签）/ `BroadcastChannel`（IndexedDB 无 storage event）——给通道裁决 + 冲突策略（last-write-wins by updatedAt，或 active 标签优先）；同 session 多标签编辑同一草稿的合并规则。
- **删除清理**：会话删除 → `deleteBucket` + 持久层删键 + 广播其他标签清理；防孤儿草稿。
- **发送语义**：`clearContentKeepPrefs`——清 text/cursor/attachments/mentions/slash，**保留** model/mode/permission/workspace 偏好（用户规格「clear-draft-keep-prefs」）；与现状 submit:467-474（只清 text）的差异表。
- **背景任务跨切走**：任务运行中切走会话 → 后端继续（LangGraph checkpointer + WS）；切回 → openSession 重拉 + WS 增量恢复进度；草稿 bucket 不受任务运行影响（草稿≠运行态）。

### 章节 6 · 可测验收标准（逐项，交付物核心）
给**可测**行为标准（未来实现卡据此验收，本卡只定标准不实现）：
- A1 切会话存旧读新：A 输入含光标/附件→切 B→切回 A，text/cursor/attachments/model 全恢复（给断言点）。
- A2 刷新恢复：刷新后 activeSession 草稿全元数据恢复（含光标位置）。
- A3 发送清草稿留偏好：发送后 text/attachments 空，model/mode/workspace 保留。
- A4 多标签同步：标签 1 改草稿→标签 2 同 session 可见（给通道 + 时延上限）。
- A5 删除清理：删会话→bucket+持久键+其他标签均清，无孤儿。
- A6 禁全局单例：两不同 session 草稿互不串（现状单例 bug 的反例断言）。
- A7 隐私模式降级：localStorage 不可写→输入照常，仅失持久（不抛错）。
- A8 背景任务跨切走：运行中切走→切回进度恢复（WS+重拉，给恢复路径断言）。
- A9 旧键迁移：旧全局草稿一次性并入当前 session，旧键删除。
- A10 防抖：高频输入持久化写次数 ≤ 预期（给防抖窗口 + 计数断言）。

### 章节 7 · 与 SE-3/SE-5/SE-7F 的接口边界
- SE-3 两态 composer 消费本草稿 store（展开/收敛态恢复草稿）；SE-5 基座接线 store；SE-7F outbox payload 字段名与 ComposerDraft 对齐（撤回恢复全元数据 = loadDraft 语义）。给字段对照表，确保三卡一致。

## 4. 验收（设计文档完整性，每条贴文档章节原文）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 零源码改动 | `git status` 只多 design/SE-2-*.md + report/SE-2-报告.md；贴快照 |
| V-2 | TS 类型完整 | 章节 2 含 ComposerDraft/DraftBucket/DraftPrefs/DraftContent/AttachmentRef 等完整类型；贴原文 |
| V-3 | store+持久化伪码 | 章节 3 含 saveDraft/loadDraft/clearContentKeepPrefs/deleteBucket/setActiveSession + 持久层裁决 + 键形 + 旧键迁移；贴原文 |
| V-4 | 存旧读新时序 | 章节 4 含切换 6 步时序 + 与 openSession 协同 + 刷新/窗口恢复；贴原文 |
| V-5 | 防抖/同步/删除/发送 | 章节 5 四项全覆盖 + 权衡；贴原文 |
| V-6 | 可测验收 A1-A10 | 章节 6 逐项可测（给断言点，非「通过」空话）；贴原文 |
| V-7 |  grounded | 全文引用 Verbot 真实符号（DRAFT_KEY/openSession/composer_prefill/D56/WS），差异处标「规格 vs 现实」；无虚构 SSE/worker 当现状 |
| V-8 | 接口边界 | 章节 7 与 SE-3/5/7F 字段对照表；贴原文 |
| V-9 | 非实测标注 | 任何示意/数据标「设计示意，非实测」；无密钥值 |

## 5. 上报 / 停手

- 发现 Verbot 现实与用户规格冲突无法两全（如附件持久化 IndexedDB 与既有 attachments 形状不兼容）→ 贴证据交主控裁决，不自行改源码。
- 发现需改 backend 契约才能成立（草稿本应客户端）→ 停，交主控（越设计边界）。
- 设计文档章节缺失/不可测 → 补齐再交，不交半成品。
- 本卡产出供 SE-0 动作 6 冻结键形 + SE-5/7F 实现引用；不自行实现。