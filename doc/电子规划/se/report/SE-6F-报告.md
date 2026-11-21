# SE-6F 报告 · clarify 澄清卡前端 + 其他输入归一化 + clarify store slice（Wave3 · FE）

- 卡面：`doc/电子规划/se/cards/SE-6F-CLARIFY-FE.md`
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`；开工 HEAD=`d55f7dd`（Wave2 已提交）
- 依据：SE-0 动作 1/2/3 + ADR D58（§16.8）；SE-5 扩展点（`TaskCard #clarify` + `sessionCards.patch_card`）；`contracts/ws/events.md` §5.3；`contracts/openapi/java-api.yaml` `/tasks/{task_id}/clarify`
- 边界：**只新建 6 个前端模块/测试 + 本报告**；`Dashboard.vue`/`sessionCards.ts`/`ComposerBar.vue`/`ConversationPanel.vue` 等共享文件**零改动**（接线规格见 §5，主控 G3 执行）
- 未 commit / 未 push / 未起真壳 / 未重启任何服务

---

## 0. 结论速览

| 项 | 结果 |
|---|---|
| 交付 | 4 个新模块（ClarifyCard.vue / clarify store / clarifyResume 纯函数 / api clarify）+ 2 个新 spec + 本报告 |
| 定向测试 | **2 files / 56 tests 全绿**（`TARGETED_EXIT=0`） |
| 全量测试 | **22 files / 401 tests 全绿**（`TEST_EXIT=0`；含并行泳道 SE-7F/6B 已落盘文件） |
| src 类型检查 | `SRC_EXIT=0` |
| tests 类型检查 | `TESTS_EXIT=0`（13:06 曾因并行 SE-7F 的 `se7f-message-queue.spec.ts(227) TS2367` 短暂报红；SE-7F 修复后复跑为 0，时序见 §4.4） |
| 真壳 / 浏览器态 | **未做、不冒充**（无浏览器自动化工具；真后端 E2E、console errors、暗/亮截图归主控 G3） |
| 关键决策 | ① normalizeOther 确定性规则 + 「非空输入必落 slotPatch 或 newIntents」不变量；② 客户端 newIntents = 后端 `new_intents` ∪ 本地归一化（防静默丢弃）；③ 同 resumeToken 客户端 guard（权威幂等仍 SE-6B Redis）；④ ClarifyCard 状态优先读 clarify slice（WS 后续 resolved/superseded 可覆盖 stale prop）；⑤ 契约 409(40901) → 本地 supersede 灰禁保留 |
| 需主控注意 | ① `patchCard(status=awaiting_input/resolved/…)` 是卡面明示行为，但 `status_meta` 无这些键 → TaskCard 自身状态 chip 会显示英文原文（ClarifyCard 内 badge 为中文）；② `ConversationPanel.clarify_by_task` 当前「每 task 取第一条」clarify，需 G3 改为「取最新」；③ `components.d.ts` 被运行中的 Vite dev server 自动追加 ClarifyCard/QueueBar（非手工修改） |

---

## 1. 开工 / 收尾 git status（原始）

### 1.1 开工现采（HEAD=d55f7dd）

```text
$ git status --short
（空输出）
EXIT=0
```

### 1.2 收尾现采（含并行泳道文件；收尾快照）

```text
$ git status --short
 M backend-java/src/main/java/com/verbot/task/controller/TaskController.java
 M frontend/src/components.d.ts
?? ai-python/app/core/clarify.py
?? ai-python/app/core/clarify_evaluator.py
?? ai-python/tests/test_clarify.py
?? ai-python/tests/test_clarify_evaluator.py
?? backend-java/src/main/java/com/verbot/task/dto/request/ClarifyResumeRequest.java
?? backend-java/src/main/java/com/verbot/task/dto/response/ClarifyResumeData.java
?? backend-java/src/main/java/com/verbot/task/service/ClarifyPythonClient.java
?? backend-java/src/main/java/com/verbot/task/service/HttpClarifyPythonClient.java
?? backend-java/src/main/java/com/verbot/task/service/TaskClarifyService.java
?? backend-java/src/test/java/com/verbot/task/controller/TaskClarifyControllerTest.java
?? backend-java/src/test/java/com/verbot/task/service/TaskClarifyServiceTest.java
?? doc/电子规划/se/report/SE-6F-报告.md
?? doc/电子规划/se/report/SE-7F-报告.md
?? frontend/src/api/clarify.ts
?? frontend/src/api/steer.ts
?? frontend/src/components/workbench/ClarifyCard.vue
?? frontend/src/components/workbench/QueueBar.vue
?? frontend/src/stores/clarify.ts
?? frontend/src/stores/messageQueue.ts
?? frontend/src/styles/queue.css
?? frontend/src/utils/clarifyResume.ts
?? frontend/src/utils/steerBridge.ts
?? frontend/tests/se6f-clarify-card.spec.ts
?? frontend/tests/se6f-clarify-resume.spec.ts
?? frontend/tests/se7f-message-queue.spec.ts
?? frontend/tests/se7f-queue-bar.spec.ts
?? frontend/tests/se7f-steer-bridge.spec.ts

$ git diff --stat
 .../com/verbot/task/controller/TaskController.java | 36 ++++++++++++++++++++++
 frontend/src/components.d.ts                       |  2 ++
 2 files changed, 38 insertions(+)
```

- 说明：`SE-7F-报告.md`、`TaskController.java`、`backend-java/**/Clarify*`、`ai-python/**/clarify*` 均为并行泳道产物，本卡未写入。

- **本卡白名单内新增**：`ClarifyCard.vue`、`stores/clarify.ts`、`utils/clarifyResume.ts`、`api/clarify.ts`、`tests/se6f-clarify-{resume,card}.spec.ts`、本报告。
- **非本卡（并行泳道）**：`ai-python/app/core/clarify*.py`、`ai-python/tests/test_clarify*.py`、`backend-java/**/Clarify*`、`TaskController.java`（仅 `/clarify` 端点）= SE-6B；`api/steer.ts`、`QueueBar.vue`、`stores/messageQueue.ts`、`styles/queue.css`、`utils/steerBridge.ts`、`tests/se7f-*.spec.ts`（SE-7F）。未触碰、未计入本卡验收。
- **共享/生成文件**：`frontend/src/components.d.ts` 被运行中的 Vite dev server 自动追加两行（`ClarifyCard`、`QueueBar`），**非手工编辑**；`TaskController.java` 的 modified 属 SE-6B，本卡未碰。两者均未回滚（回滚会被并行泳道/dev server 再次写回）。披露即可。

---

## 2. 交付文件与职责

| 文件 | 职责 |
|---|---|
| `frontend/src/utils/clarifyResume.ts` | 纯函数核心：`normalizeOther` / `parseClarifyMetadata` / `buildClarifyPayload` / `mapClarifyResult` / `formatAssumptionNote` / `visibleQuestions` / `createResumeGuard` / `dedupeStrings`；零 IO、零 Vue/Pinia/api 依赖 |
| `frontend/src/stores/clarify.ts` | clarify slice：纯 reducer（`reduceClarify` / `questionsFor` / `activeClarifyEntry` / `allNewIntents`）+ Pinia 薄包装（`applyClarify` / `resolveClarify` / `supersedeClarify` / `expireClarify` / `activeClarify` / `all_new_intents`）；只调 `sessionCards.patch_card`，无消息写入路径 |
| `frontend/src/api/clarify.ts` | `postClarify(taskId,{resumeToken,slotPatch,otherText,skip})` → `POST /api/v1/tasks/{task_id}/clarify`；复用 `api/request` 鉴权/错误码/静默续期；默认 `silent:true`（错误内联显示） |
| `frontend/src/components/workbench/ClarifyCard.vue` | 内联澄清卡：questions≤3、选项 + 每问末尾「其他补充…」→ 内联 textarea、跳过、四态中文 badge、灰禁保留、newIntents 通知、409 失效处理；不锁 composer |
| `frontend/tests/se6f-clarify-resume.spec.ts` | 34 个纯函数/reducer 用例（真值断言） |
| `frontend/tests/se6f-clarify-card.spec.ts` | 22 个源码门禁用例（readFileSync + regex，**不 import .vue**） |
| `doc/电子规划/se/report/SE-6F-报告.md` | 本报告（含 G3 接线规格） |

### 2.1 normalizeOther 规则（确定性、可单测）

1. 空白输入 → `{slotPatch:{}, newIntents:[]}`；
2. 按换行 / 中英文分号拆段（句号、逗号不拆，避免拆碎自然语言）；
3. 逐段尝试：`slot：value` / `slot=value`（slot 名或 ctx.aliases 口语别名）→ 选项精确命中（label/value）→ 该段写入 `slotPatch`（同槽首段优先）；
4. 其余段全部写入 `newIntents`（去重保序）——**不变量：任何非空输入，每一段不是进 slotPatch 就是进 newIntents（禁静默丢弃）**。

### 2.2 clarify slice 状态

`clarify_by_card_id: Map<cardId, ClarifyEntry>`，entry 含 `cardId/taskId/round/resumeToken/status/questions/slots/defaultIfSkipped/assumptionNote/resolvedSlots/slotPatch/newIntents/skipped`。
- `APPLY`：metadata → entry，并按 status `patch_card`（awaiting_input/resolved/superseded/expired）；**同 token 的终态回放不回退**（仅补 assumptionNote）；新 resumeToken 允许进入新一轮（已 resolved 槽位仍过滤）。
- `RESOLVE`：status=resolved、`newIntents` 合并去重、assumptionNote/slotPatch 保留、所有问题槽位记 resolved。
- `SUPERSEDE` / `EXPIRE`：status 变更、**问题内容与 slotPatch 保留**（灰显可展开）；不作废槽位（避免把未回答内容标成已确认）。
- getters：`activeClarify`（第一张 awaiting_input）、`all_new_intents`、`entry`、`questions_for`。

---

## 3. 10 项验收（前端可测部分逐项证据）

> 真后端 E2E / 真壳部分归主控 G3；下表只列本卡真实执行过的 vitest 真值与源码门禁断言，**不冒充真机**。

| # | 判据 | 本卡证据（原始真值/断言） | 结论 |
|---|---|---|---|
| V-1 | 全工具可解→无卡 | `parseClarifyMetadata(undefined/null/'clarify'/缺 cardId/缺 resumeToken)` 全部 `=null`（spec `V-1：缺 cardId / resumeToken / 非对象 → null`）；门禁：ClarifyCard 根节点 `v-if="meta"`，TaskCard 仅 `v-if="clarify && $slots.clarify"` 才渲染 `data-se-slot="clarify"`。后端 needClarify=false 判定在 SE-6B/G3 | 前端 PASS（后端 G3） |
| V-2 | 记忆命中→不重复问 | 单测：`visibleQuestions(QUESTIONS,['tone']) → ['workspace']`；resolved 后再次 APPLY 同卡新 token → `questionsFor(state,'card-1') === []`（spec `V-2：同 slot 已 resolved 后…`）；门禁：store 用 `visibleQuestions(item.questions, item.resolvedSlots)`，组件只调 `questions_for` | 渲染层 PASS（权威去重 SE-6B） |
| V-3 | questions≤3 allowOther | 单测：5 问 metadata → `parsed.questions.length===3`，`questions.every(q=>q.allowOther===true)`，`parsed.allowOther===true`；门禁：`MAX_CLARIFY_QUESTIONS=3` + 解析 `questions.length >= MAX_CLARIFY_QUESTIONS` break + 组件 `slice(0, MAX_CLARIFY_QUESTIONS)` + 每问 options 后固定 `data-se-clarify-other-toggle`（index 断言：options 循环 < 其他按钮 < textarea） | PASS |
| V-4 | 仅其他输入提交 | 单测：`normalizeOther('帮我加一个导出功能') → {slotPatch:{}, newIntents:['帮我加一个导出功能']}`；门禁：`can_submit = … (has_selection.value \|\| has_other_text.value)`（不强制选项）、内联 `<textarea data-se-clarify-other>`、无 `ElDialog/el-dialog/Teleport/modal`、提交走 `normalizeOther(other_text.value…)` | PASS（真实 API 调用 G3） |
| V-5 | newIntents 新轮通知 | 单测：`'帮我加导出；顺便把标题改成周报\n再来一个图表' → newIntents ['帮我加导出','顺便把标题改成周报','再来一个图表']`；接口/工具 `new_intents`；门禁：`data-se-clarify-new-intents` + `已新增需求：` + `dedupeStrings([...result.newIntents, ...normalized.newIntents])`；store RESOLVE 保留并跨卡汇总 | PASS（新轮创建 SE-6B/G3） |
| V-6 | resumeToken 幂等 | 单测：`guard.begin('rt-1')→true`、重复 `→false`；`fail` 后可重试、`succeed` 后永久锁；空 token 拒绝；门禁：端点 `` `/api/v1/tasks/${task_id}/clarify` `` + `http.post` + `guard.begin/succeed/fail` 接线 | 客户端 PASS（×3 权威幂等 SE-6B/G3） |
| V-7 | 跳过→默认+assumptionNote | 单测：`formatAssumptionNote('按默认语气',null) → '已按默认假设：按默认语气'`；`formatAssumptionNote('',{tone:'简洁'}) → '已按默认假设：tone=简洁'`；空 → `''`；门禁：`data-se-clarify-skip`、`submit(true)`、`formatAssumptionNote(current.assumptionNote, current.defaultIfSkipped)`、`data-se-clarify-assumption` | PASS |
| V-8 | superseded/expired | 单测：`SUPERSEDE → status='superseded'`、questions 仍 2 条、`questionsFor` 仍 2 条；`EXPIRE → 'expired'`；门禁：四态中文 badge（等待确认/已确认/已作废/已过期）、`is-inactive` + `opacity:0.62` + `grayscale(0.4)`、`:disabled="locked || submitting"`、body `v-show="expanded"`（非 v-if 删除）；40901 → `supersedeClarify` | PASS |
| V-9 | 非阻塞 | 门禁：ClarifyCard/store/utils/api 四文件均无 `ComposerBar`/`send_blocked`/`composer_`；Dashboard `SESSION_BLOCKING = ['planning','executing','retrying']` 且不含 clarify 状态；卡内提示「待确认期间仍可继续发消息」 | 前端 PASS（与 SE-7F 协同 G3 复核） |
| V-10 | 零错+双主题+门禁 | 纯函数单测 + 源码门禁全绿；`SRC_EXIT=0`；全量 401 tests 绿；颜色只用 `var(--…)`（style 块无 hex，门禁断言）；无新增依赖（import 仅 vue/pinia/@ 内部）。console errors=0 与暗/亮截图属浏览器/真壳，**未做，归 G3** | 可测部分 PASS；真机项未闭合 |

---

## 4. 门禁原始输出

### 4.1 定向 spec（先跑）

```text
$ cd frontend && npm.cmd run test:run -- tests/se6f-clarify-resume.spec.ts tests/se6f-clarify-card.spec.ts
> verbot-frontend@0.1.0 test:run
> vitest run tests/se6f-clarify-resume.spec.ts tests/se6f-clarify-card.spec.ts

 ✓ tests/se6f-clarify-card.spec.ts (22 tests) 7ms
 ✓ tests/se6f-clarify-resume.spec.ts (34 tests) 12ms

 Test Files  2 passed (2)
      Tests  56 passed (56)
TARGETED_EXIT=0
```

### 4.2 全量（节选：本卡相关行 + 总计）

```text
$ cd frontend && npm.cmd run test:run
 ✓ tests/se6f-clarify-card.spec.ts (22 tests) 13ms
 ✓ tests/se6f-clarify-resume.spec.ts (34 tests) 14ms
 ...
 Test Files  22 passed (22)
      Tests  401 passed (401)
TEST_EXIT=0
```

对照基线：SE-5 G2 收口为 17 files / 287 tests；本卡新增 2 files / 56 tests。SE-7F/6B 并行落盘后当前全量 22 files / 401 tests 仍全绿。

### 4.3 src 类型检查

```text
$ cd frontend && npm.cmd run type-check
> vue-tsc --noEmit
SRC_EXIT=0
```

### 4.4 tests 类型检查（最终绿；含并行泳道时序披露）

最终复跑（SE-7F 修复其 spec 后）：

```text
$ cd frontend && npm.cmd run type-check:tests
> vue-tsc --noEmit -p tsconfig.test.json
TESTS_EXIT=0
```

时序（诚实披露）：13:03 本卡文件已全部存在时 `type-check:tests` 为 `TESTS_EXIT=0`；此后 SE-7F 新增
`tests/se7f-message-queue.spec.ts`，其第 227 行 `TS2367`（`'"sent"' 与 '"recalled"' 无重叠`）使整体 gate
一度为 `TESTS_EXIT=2`；SE-7F 修复后复跑恢复 `TESTS_EXIT=0`。**本卡文件自始至终无类型错误**。

---

## 5. 主控 G3 接线规格（本卡未改任何共享文件）

### 5.1 ClarifyCard 挂载（Dashboard → ConversationPanel → TaskCard 插槽）

SE-5 已预留：`ConversationPanel.vue` 把 `#task-clarify` 转发到 `TaskCard #clarify`（`v-if="clarify && $slots.clarify"`，`data-se-slot="clarify"`）。G3 在 `Dashboard.vue` 的 `<ConversationPanel …>` 内新增模板块：

```vue
<!-- Dashboard.vue：import 行 -->
import ClarifyCard from '@/components/workbench/ClarifyCard.vue'

<!-- Dashboard.vue：<ConversationPanel> 内（@retry 之后） -->
<template #task-clarify="{ clarify, card, task }">
  <ClarifyCard :clarify="clarify" :card="card" :task="task" />
</template>
```

- props 与 SE-5 slot props 完全一致（`{clarify, card, task}`），无需改 TaskCard/ConversationPanel 的插槽签名。
- ClarifyCard 自己会在 `watch(props.clarify, immediate)` 调 `applyClarify` 兜底入态，因此仅挂载即可显示；但 **WS 后续状态（resolved/superseded/expired）必须由 G3 调 store 才能实时反映**（见 5.2）。

### 5.2 clarify slice ↔ sessionCards patch 通道（调用点）

**已内置**：clarify store 的 `patch_card_status()` 调 `useSessionCardsStore().patch_card(card_id_of(taskId), {status})`；仅当卡已存在且 status 不同才 patch（不产生 version 空转）。本卡不修改 `sessionCards.ts`。

G3 需要在 WS 归一化后把 `metadata.clarify` 灌入 slice。**推荐挂在 Dashboard（避免 `session.ts → clarify → sessionCards → session` 的循环 import）**：

```ts
// Dashboard.vue：import 行
import { useClarifyStore } from '@/stores/clarify'

// Dashboard.vue：setup 内（session_store 已存在）
const clarify_store = useClarifyStore()
const seen_clarify = new Set<string>()

watch(
  () => messages.value, // Dashboard 已把 session_store.merged_messages 映射为 WorkbenchMessage[]
  (list) => {
    for (const m of list) {
      const clarify = (m.metadata as Record<string, unknown> | undefined)?.clarify
      if (m.task_id == null || clarify == null || typeof clarify !== 'object') continue
      const token = String((clarify as Record<string, unknown>).resumeToken ?? '')
      const key = `${m.task_id}:${token}`
      if (token && seen_clarify.has(key)) continue
      if (token) seen_clarify.add(key)
      clarify_store.applyClarify(clarify, m.task_id)
    }
  },
  { immediate: true } // 历史首屏/刷新恢复：messages 计算属性变化即回放
)
```

要点：
- `messages` 是 Dashboard 的 computed（源 `session_store.merged_messages`），WS append / 历史加载都会产生新数组 → `watch` 触发；**不需要 deep**。
- 同一 `(taskId,resumeToken)` 只 APPLY 一次；新 token = 新一轮澄清。
- `applyClarify` 幂等：终态后同 token 迟到回放不回退；重复调用不会重复 bump card.version。

**ConversationPanel 需 G3 一处小修（共享文件，本卡未动）**：当前 `clarify_by_task` 每 task 只保留**第一条** clarify：

```diff
- if (m.task_id != null && meta?.clarify != null && !map.has(m.task_id)) {
+ if (m.task_id != null && meta?.clarify != null) {
    map.set(m.task_id, meta.clarify as Record<string, unknown>)
  }
```

消息按升序（历史 + WS append），覆盖后即「该 task 最新一条 clarify」。不改也能提交首卡，但同一 task 多轮澄清会显示旧卡。

### 5.3 newIntents 新轮通知「已新增需求：…」挂载点

- **主展示（本卡已实现，无需 G3）**：ClarifyCard 内联 `<ul data-se-clarify-new-intents>`，resolved 后常驻展示每条 `已新增需求：…`（不是 toast、不静默丢弃）。
- **可选全局 notice（G3，如需跨卡可见）**：`Dashboard.vue` 既有 `.wb__notices`（执行失败 notice 同一容器）内加：

```vue
<div v-if="clarify_store.all_new_intents.length" class="notice" data-se-new-intents-notice>
  <span v-for="i in clarify_store.all_new_intents" :key="i">已新增需求：{{ i }}</span>
</div>
```

新轮（新 task/round）创建与落库由后端 SE-6B；前端只渲染通知，不 append 消息、不伪造任务卡。

### 5.4 supersede / expire 钩子（G3）

- 后端在后续 `metadata.clarify.status=superseded|expired` 下发时，5.2 的 `applyClarify` 自动处理（灰禁保留）。
- 前端派生兜底（`tasks.status` 为 cancelled/retrying/mandate-revoked 时）：

```ts
import { is_superseded_status } from '@/stores/sessionCards'

watch(
  () => session_store.tasks.map((t) => `${t.id}:${t.status}`).join('|'),
  () => {
    for (const t of session_store.tasks) {
      if (!is_superseded_status(t.status)) continue
      for (const entry of clarify_store.snapshot()) {
        if (entry.taskId === t.id && entry.status === 'awaiting_input') {
          clarify_store.supersedeClarify(entry.cardId)
        }
      }
    }
  },
  { immediate: true }
)
```

- 40901（resume_token 失效/卡已作废）已由 ClarifyCard 自行 `supersedeClarify` + 内联提示，无需 G3。

### 5.5 非阻塞（V-9）

- **不要**把 clarify 相关状态加入 `SESSION_BLOCKING`（现为 `['planning','executing','retrying']`）；clarify 挂起复用 `waiting_input` 语义，composer 保持可用。
- ClarifyCard 不读不写 composer、不 emit 发送锁事件；与 SE-7F outbox 无共享状态。

### 5.6 接线后 G3 应跑的真后端 E2E（本卡不冒充）

1. 全工具可解 → 无卡；2. 记忆命中 → 不重复问；3. 卡 ≤3 问 allowOther；4. 仅其他输入 → `new_intents` 新轮 + notice；5. 同 resumeToken ×3 → 只续跑一次 + card.version 只 +1；6. 挂起期间会话仍可发；7. worker 退出 → token 续跑；8. 跳过 → 默认 + assumptionNote；9. 409 失效 → 灰禁保留；10. console errors=0 + 暗/亮截图。

---

## 6. 白名单自查

| 检查项 | 结果 |
|---|---|
| 只写白名单 6 文件 + 报告 | **是**（见 §1.2；`git status` 其余文件均为并行泳道） |
| 改 `Dashboard.vue`/`sessionCards.ts`/`ComposerBar.vue`/`ConversationPanel.vue`/其他共享文件 | **否**。本卡 diff 只含 6 个白名单新文件 + 报告；`components.d.ts` 为 dev server 自动生成；`TaskController.java` modified 属 SE-6B 并行泳道 |
| 改 `contracts/**` | **否** |
| 新增依赖 / 新增 LLM / 新 WS 事件 | **否**（门禁断言：无 `clarify_request`/`run_superseded`/`@/ws/client`/openai；import 仅 vue/pinia/@ 内部） |
| append 消息 | **否**（门禁：store 无 `messages.value`/`messages.push`/`MESSAGE_APPENDED`/`apply_event`；只 `patch_card`） |
| 模态框承载「其他补充」 | **否**（内联 textarea；门禁断言无 Dialog/Teleport/modal） |
| 强制选选项才能提交其他 | **否**（`has_selection \|\| has_other_text`；单测仅其他输入） |
| 静默丢弃 newIntents | **否**（后端 ∪ 本地归一化，UI 常驻通知） |
| 读取/回显密钥；起真壳；重启/kill 服务；commit/push/stash/checkout/reset/clean；引用 L3 | **否** |
| 测试 import `.vue` | **否**（readFileSync + regex） |

---

## 7. 未闭合项与风险（交主控）

1. **`TESTS_EXIT` 抖动（已闭合，披露时序）**：并行 SE-7F 曾使 `tests/se7f-message-queue.spec.ts(227,41)` 报 `TS2367`（`'"sent"' 与 '"recalled"' 无重叠`），整体 gate 一度 `TESTS_EXIT=2`；SE-7F 修复后复跑 `TESTS_EXIT=0`，全量 22 files / 401 tests 绿。本卡文件无类型错误。
2. **浏览器态 / 真壳未做**：无浏览器自动化工具，未产出 console errors、暗/亮截图；V-10 的真机部分、V-1/2/6 权威部分全部归主控 G3。**未用任何 mock/截图冒充**。
3. **TaskCard 状态 chip 英文原文**：按卡面要求 `patchCard(status=awaiting_input/resolved/superseded/expired)`，但 `utils/status.ts` 的 `status_meta` 未映射这些键 → TaskCard 自身状态 chip 会显示英文；ClarifyCard 内 badge 为中文。若主控不接受该视觉，可在 G3 给 `status_meta` 加映射（共享文件，或后续卡），或让 clarify 只 patch 任务卡 `waiting_input`/`done` 语义（需改卡面口径）。本卡按卡面字面执行。
4. **同一 task 多轮澄清 prop 陈旧**：`ConversationPanel.clarify_by_task` 取「第一条」；需 G3 按 §5.2 diff 改为「最新」。不改时 ClarifyCard 仍能通过 store 显示最新状态（status 读 slice），但首挂载 props 可能是旧卡。
5. **V-2 去重粒度 = cardId**：`resolvedSlots` 存在 entry 内，同 cardId 新 metadata 会过滤；若后端为同一 task 换新 cardId 再问同一 slot，前端无法跨卡去重（权威记忆去重是 SE-6B）。G3 真机需验证后端不重复下发。
6. **newIntents 文案取自并集**：后端 `new_intents` 是权威；本地 `normalizeOther` 结果并集用于「防静默丢弃」。若两端规则漂移，可能出现「前端提示已新增需求、后端未开轮」的偏差。SE-6B 实现后需比对两端规则（本卡规则见 §2.1，可作对齐输入）。
7. **skip 的 assumptionNote 依赖 metadata**：resume 响应不含 assumptionNote；跳过后的「已按默认假设：…」优先取后续 `metadata.clarify.assumptionNote`，缺失时用 `defaultIfSkipped` 渲染；两者都空则不造文本（不显示该行）。
8. **taskId 兜底链**：`entry.taskId ?? props.task?.id ?? props.card?.taskId`；三者皆空时提交按钮旁会内联提示「缺少任务标识」。G3 的 `applyClarify(clarify, m.task_id)` 能保证 entry 带 taskId。
9. **`metadata.cardId` 形状未知**：本卡按不透明字符串作为 entry key；patchCard 目标优先 `card_id_of(task_id)`（`task:{id}`），因此不依赖 cardId 与 sessionCards key 同形。若 SE-6B 用其他形状，不影响本卡。
10. **components.d.ts 自动变更**：Vite dev server 已把 `ClarifyCard`/`QueueBar` 加入全局组件声明；本卡未手改。若主控收口要求零生成文件 diff，需在停掉 dev server 后决定是否回滚（属 G3 决策）。
11. **报告未含任何密钥/令牌**；`.run/*.log` 仅命令输出（门禁日志），无环境变量值。

---

## 8. 停手检查

- [x] 未直接改共享文件（Dashboard/sessionCards/ComposerBar/ConversationPanel）
- [x] 未重造评估器、未直写记忆、未新增 WS 事件、未改 `metadata.clarify` 语义
- [x] 未静默丢弃 newIntents；未用模态框承载其他补充；未强制选选项
- [x] 未起 mock/真壳、未重启/kill 服务、未 commit/push/stash/checkout/reset/clean
- [x] 未读/回显密钥；未引用 L3；未碰 PET 链 / SE-7F 文件
- [ ] 真后端 E2E / 真壳 / 浏览器态截图 → 主控 G3