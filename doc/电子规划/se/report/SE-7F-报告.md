# SE-7F 报告 · 运行中 outbox 队列 + steer/recall/delete 前端（Wave3 · FE）

- 卡：`doc/电子规划/se/cards/SE-7F-OUTBOX-FE.md`
- 依据：`SE-派发说明.md` §0 P8/P9、§2 所有权、§3 全局硬约束、§4 G3；SE-0 契约冻结（ADR D58、`contracts/ws/events.md` §5.3、`contracts/openapi/java-api.yaml#/tasks/{task_id}/steer`）；SE-5 报告 §6.2/§6.3/§10；SE-2 草稿状态模型
- 开工 HEAD：`d55f7dd feat(se): Wave2 会话时间线基座（SE-5）+ 单页全对话 + G2 真壳验收`
- 交付：5 个新模块 + 3 份测试 + 本报告；**未改共享文件**；未 commit/push/stash/checkout/reset/clean；未重启/kill 服务；未起真壳；未读/回显密钥。
- 真实性声明：本卡只交 vitest + 源码门禁 + Node 计算值；**未跑真后端 E2E / 真壳 / 浏览器截图**，V-1/2/3/12 的真机部分与 V-13/V-15 真壳项一律留主控 **G3**，本报告不作冒充。

## 0. 结论速览

| 判据 | 子卡结果 | 证据 |
|---|---|---|
| 定向测试 | **通过** | `Test Files 3 passed (3)` / `Tests 58 passed (58)`（messageQueue 25 + steerBridge 16 + QueueBar 17） |
| 全量测试 | **通过（含并行泳道）** | `Test Files 22 passed (22)` / `Tests 401 passed (401)`（收尾现采；并行泳道在门禁期间新增 1 例）；基线 G2 287 + 本卡 58 + SE-6F 56 = 401 |
| 类型检查 | **通过** | `SRC_EXIT=0` / `TESTS_EXIT=0` |
| 白名单 | **通过** | 相对开工快照只新增 8 个前端文件 + 本报告；共享/契约/PET 链零 diff；`components.d.ts` 为运行中 Vite 自动改写（披露 §7.2） |
| 15 项验收（前端可测部分） | **9 项闭环 / 6 项留 G3** | 见 §3 |
| 真后端 / 真壳 | **未跑（主控 G3）** | 不声称通过 |

## 1. 开工 / 收尾快照（原始输出）

### 1.1 开工现采（2026-11-21 派发时）

```
$ git status --short
（空）
$ git log --oneline -2
d55f7dd feat(se): Wave2 会话时间线基座（SE-5）+ 单页全对话 + G2 真壳验收
cfcf56e feat(se): Wave1 四卡（SE-1~4）+ G1 契约冻结（SE-0/D58）
```

### 1.2 收尾现采（本卡完成时；含并行泳道 SE-6F/6B 文件，非本卡改动）

```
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
```

### 1.3 冻结点零 diff（原始）

```
$ git diff -- frontend/src/views/Dashboard.vue frontend/src/components/workbench/ComposerBar.vue \
    frontend/src/stores/sessionCards.ts frontend/src/ws/client.ts frontend/src/api/task.ts \
    frontend/src/api/request.ts frontend/package.json frontend/vitest.config.ts \
    contracts/ doc/架构决策记录.md
（空）
```

⇒ 发送锁所在 Dashboard、ComposerBar、sessionCards patch 仓、WS 归一化层、既有 API、契约、依赖、测试底座均零改动。

## 2. 交付模块

| 文件 | 行数 | 责任 |
|---|---|---|
| `frontend/src/stores/messageQueue.ts` | 1139 | 状态机 reducer / CAS / reorder / merge / steer 响应与 APPLIED 纯函数 + Pinia 薄包装 + IndexedDB 持久端口 |
| `frontend/src/components/workbench/QueueBar.vue` | 452 | composer 上方浮层、>5 折叠、⠿/∧/✎/🗑、5s undo、拖拽暂停 flush、键盘、a11y |
| `frontend/src/utils/steerBridge.ts` | 241 | 原子 drain + 边界协议客户端 + maxSteer 预检 + pending/APPLIED + run 结束降级 |
| `frontend/src/api/steer.ts` | 111 | `postSteer` → `POST /api/v1/tasks/{id}/steer`，camelCase↔snake_case 边界映射 |
| `frontend/src/styles/queue.css` | 269 | 队列浮层 / 零位移布局 / 暗亮变量 / steered badge |
| `frontend/tests/se7f-message-queue.spec.ts` | 596 | 25 例纯函数 |
| `frontend/tests/se7f-steer-bridge.spec.ts` | 330 | 16 例纯函数 + 源码门禁 |
| `frontend/tests/se7f-queue-bar.spec.ts` | 170 | 17 例源码门禁 |
| `doc/电子规划/se/report/SE-7F-报告.md` | 本文件 | 报告 + G3 接线规格 |

### 2.1 关键设计

1. **稳定 queueId**：`q-<uuid>`（crypto.randomUUID 兜底），全部 Map 按 queueId 索引；`seq` 是队列序，`injectedAt` 记实际注入步，二者分离（steer 乱序取）。数组 index 从未参与 id/key。
2. **CAS 语义**：`compareAndSet(state, queueId, expectedVersion, nextStatus)` 要求 version 严格相等；flush→sent 与 recall→recalled/dropped 后到者失败并返回中文可读 reason。状态转移表 `ALLOWED_TRANSITIONS` 是唯一真源；终态不可逆；`UNDO_DROP` 是 5s 窗口显式例外（不进转移表）。
3. **run fail 不清队列**：`RUN_END`（任意状态）只把 steering 降级 queued（version+1），queued 原样保留；flushPlan 仍可重试。
4. **APPLIED 唯一信号**：`conversation_message role=user metadata{steered:true,queueId,atStep}`；`applySteeredMetadata` 幂等，已 injected 重复消息返回原引用；assistant / steered=false / 错 queueId 一律拒绝。
5. **零位移**：QueueBar 是 `.se-queue-slot` 内绝对定位浮层（slot 自身 `position:relative` 且恒 `height:0`；条 `bottom: calc(100% + 8px)`），空队列 `v-if` 不渲染 → 队列增删/展开不参与文档流，不写 `scrollTop`，也不改共享 `.wb__composer` 类。
6. **持久层可注入**：`QueuePersistencePort{read,write}`；默认真实 IndexedDB（`verbot.outbox/queue/state`），不可用降级内存；`serialize` 只存 queued/steering 且 steering 落盘即降级 queued。

## 3. 15 项验收（前端可测部分；真机归属 G3）

| # | 判据 | 本卡证据（原始真值） | 归属 |
|---|---|---|---|
| **V-1** | 运行中连发 5→queue5；run 结束按 seq flush | 纯函数：`items.size=5`、seq `[1,2,3,4,5]`、status 全 queued；`RUN_END(error)` 后仍 5 条 queued；`flushPlan` 顺序 `q-1..q-5` | 前端闭环；**真后端 flush 序 G3** |
| **V-2** | 第 3 条 steer，其余 4 保持 queued | 纯函数：CAS `q-3→steering` 后 statuses=`[queued,queued,steering,queued,queued]`、size=5、seq 不变；QueueBar 源码门禁含 ∧/取消插话/badge | 前端闭环；**边界注入 G3/SE-7B** |
| **V-3** | 临界区 steering+「将在当前步骤后生效」，离开临界区才 APPLIED | 纯函数：`accepted+pending=true` → status=steering、pending=true、injectedAt=null；metadata 到达 → injected、injectedAt=3、badge=`已插话·第3步`；重复 metadata 幂等 | 前端闭环；**真机时序 G3** |
| **V-4** | flush+recall 100× 无既 sent 又 recalled | 100 轮交替先后手：`accepted=100`、`reject_count=100`、全部 reason 含「版本冲突」；失败返回原 state 引用；单项单 status 结构排他 | 前端闭环 |
| **V-5** | 同 clientMessageId×3 → 1 项 | 纯函数：`items.size=1`、`byClientId.size=1`、version=1、seq=1、nextSeq=1 | 前端闭环；timeline 1 条由后端 append（G3） |
| **V-6** | 2 附件+1@ref+workspace 全元数据撤回 | 纯函数 fill：attachments=2、mentions=`[{type:'skill',id:3}]`、workspace=`C:/ws`、model=`agent:7`、mode=`goal`、permission=`auto`、cursor=末位、strategy=`fill` | 前端闭环；写回 composer 由 G3 接线 |
| **V-7** | 非空草稿 append 不覆盖 | 纯函数：`strategy='append'`、text=`我正在写的草稿\n\n队列第一条\n\n队列第二条`、原偏好保留、附件并集去重 | 前端闭环；G3 合并 |
| **V-8** | 删除 5s undo 恢复原 seq；5s 后不可恢复 | 纯函数：drop→undo 后 status=queued、seq 原值；再 drop→purge 后 item 消失、undo 失败 reason 含「5 秒」；源码门禁 `UNDO_MS = 5000` / `purge_drop` / `撤销` / 无确认弹窗 | 前端闭环；真机计时 G3 |
| **V-9** | run fail 队列保留 + 提示 + 手动继续 | 纯函数：run error 后 3 条全 queued、seq 不变、flushPlan=3；QueueBar 源码门禁 `任务已停止，N 条待发送` + `继续发送` + `resume-flush` | 前端闭环；真机外观 G3 |
| **V-10** | 刷新恢复项+序，steering→queued | 纯函数：serialize 后 items `[q-2,q-3]` 全 queued；restore 后 statuses 全 queued、seq `[2,3]`、nextSeq=3；损坏 payload→空队列；fake IDB factory 注入 write→read→restore 等价（真实浏览器 IDB 留 G3） | 前端闭环（端口单测） |
| **V-11** | 拖拽暂停 flush，release 按新序 | 纯函数：reorder 后 seq `q-3=1,q-1=2,q-2=3`；`flushPlan(state,true)=[]`；false 顺序 `[q-3,q-1,q-2]`；steering 项 seq 不动、queueId 稳定 | 前端闭环；真机拖拽 G3 |
| **V-12** | 5 steer 后第 6 拒绝 +「建议新建任务」 | 纯函数 bridge：前 5 次 accepted/pending，`post` 调用 5 次、`steer_count=5`；第 6 次 `ok=false reason=建议新建任务` 且不再 POST；后端 accepted=false 亦回退 queued 并上浮 reason | 前端闭环；**Redis 权威 G3/SE-7B** |
| **V-13** | 队列增删/展开→chat scrollTop & composer 位置 delta=0 | 代码级：QueueBar 绝对浮层 + `.se-queue-slot{height:0}` + 空队列 `v-if` + 组件零 `scrollTop`/`scrollIntoView`（源码门禁）；**未做真机像素实测** | **G3 真壳实测**（本卡不冒充） |
| **V-14** | 200 项压测三实测值 | 见 §3.1（Node 计算值；真机拖拽 FPS 未测，归 G3） | 前端计算值 |
| **V-15** | console errors=0 + 暗/亮截图 + 单测/门禁全绿 + vue-tsc clean | 单测/源码门禁/`vue-tsc` 全绿（§4）；**未起浏览器/真壳，无 console/截图证据** | **G3**（本卡不伪造截图） |

### 3.1 V-14 三实测值（定向测试原始 stdout）

```
[V-14] 200项: reduceQueueEvent avg=0.0134ms/次；拖拽重排 avg=0.0815ms/move
        （折算≈12262fps，计算值非渲染FPS）；内存增量=7865.3KB（队列态序列化 117.1KB）
```

- ① reduceQueueEvent：200 项 state 逐项 sent，200 次总耗时 / 200 = **0.0134ms/次**（多轮复跑区间约 0.011–0.023ms/次，随机器抖动）。
- ② 拖拽重排：200 次 dragover 重排纯计算 / 200 = **0.0815ms/move** → 折算 **≈12262fps**（**计算值，不是渲染 FPS**；真机拖拽帧率归 G3）。
- ③ 内存增量：逐份持有 200 项 state 取单次 heapUsed 增量最大值 = **7865.3KB**（含 V8 堆扩张噪声）；同队列态 JSON 序列化体积 **117.1KB**（稳定参照）。

## 4. 门禁原始输出（收尾现采）

```
$ cd frontend && npm.cmd run test:run -- tests/se7f-message-queue.spec.ts \
    tests/se7f-steer-bridge.spec.ts tests/se7f-queue-bar.spec.ts
 ✓ tests/se7f-queue-bar.spec.ts (17 tests)
 ✓ tests/se7f-message-queue.spec.ts (25 tests)
 ✓ tests/se7f-steer-bridge.spec.ts (16 tests)
 Test Files  3 passed (3)
      Tests  58 passed (58)
TARGET_EXIT=0

$ npm.cmd run test:run            # 全量（含并行泳道 SE-6F 55 例）
 Test Files  22 passed (22)
      Tests  401 passed (401)
FULL_EXIT=0

$ npm.cmd run type-check          # vue-tsc --noEmit
SRC_EXIT=0

$ npm.cmd run type-check:tests    # vue-tsc --noEmit -p tsconfig.test.json
TESTS_EXIT=0
```

说明：收尾全量 401 = G2 基线 287 + 本卡 58 + 并行泳道 SE-6F 56（SE-6F 在本次门禁期间新增 1 例；数字为现采，主控复核时以其现采为准）；0 skipped。本卡未因并行泳道失败做任何豁免。

## 5. 主控 G3 接线规格（本卡未改共享文件，以下为精确草案）

> 所有片段以符号名为锚点（行号仅供参考）。G3 只加 import + 挂载 + 两个 handler + 一个 watch；不改本卡模块。

### 5.1 import 行（Dashboard.vue）

```ts
import QueueBar from '@/components/workbench/QueueBar.vue'
import {
  mergeIntoComposer,
  useMessageQueueStore,
  type QueueItem,
  type QueuePayload
} from '@/stores/messageQueue'
import { steer_bridge } from '@/utils/steerBridge'
// 样式：QueueBar.vue 内已 `import '@/styles/queue.css'`；若需 badge 在挂载前生效可再加
// import '@/styles/queue.css'
```

### 5.2 queue-bar 挂载点（SE-5 §6.2 预留位）

现模板（`Dashboard.vue` 的 `.wb__composer` 内、`<ComposerBar>` 紧前）：

```vue
<div class="se-queue-slot" data-se-slot="queue-bar" aria-hidden="true" />
```

G3 改为（**保留外层 div 与位置**；**移除 `aria-hidden`**，否则 role=list 的交互子节点对读屏不可见）：

```vue
<div class="se-queue-slot" data-se-slot="queue-bar">
  <QueueBar
    ref="queue_bar_ref"
    :task_id="queue_task_id"
    :run_active="queue_run_active"
    :run_id="queue_task_id"
    :run_status="queue_run_status"
    @restore-draft="on_queue_restore"
    @resume-flush="flush_outbox"
  />
</div>
```

新增计算量（Dashboard script，`session_latest` 已有）：

```ts
const queue_store = useMessageQueueStore()
const queue_task_id = computed(() => session_latest.value?.id ?? null)
const queue_run_active = computed(() => composer_send_blocked.value)
const queue_run_status = computed(() => session_latest.value?.status ?? null)
```

### 5.3 发送锁解锁精确改法草案

**目标**：运行中不再拦截输入，改为 enqueue；`waiting_input` 仍走原 `/input`；40001 竞态回落 enqueue。

1）`handle_submit` 顶部（现状 `if (composer_send_blocked.value || budget_stopped.value) return`）改为：

```ts
async function handle_submit(text: string): Promise<void> {
  if (budget_stopped.value) return
  if (composer_send_blocked.value) {
    enqueue_outbox(text)
    return
  }
  // …原有 waiting_input / sendSessionMessage 分支不动
}
```

2）新增 payload 构造与入队（字段与 SE-2 ComposerDraft 对齐；`mentions` 现状为空数组，@ 引用仍在 attachments）：

```ts
function build_outbox_payload(text: string): QueuePayload {
  return {
    text,
    attachments: composer_attachments.value.map((a) => ({ ...a })),
    mentions: [], // ComposerBar 现状把 @ 产出/技能并入 attachments（SE-2 §7.1）
    workspace: composer_workspace.value,
    model: composer_agent_id.value != null ? `agent:${composer_agent_id.value}` : '',
    mode: composer_mode.value,
    permission: 'default'
  }
}

function enqueue_outbox(text: string): void {
  const result = queue_store.enqueue(build_outbox_payload(text))
  if (!result.ok) {
    ElMessage.warning(result.reason || '入队失败')
    return
  }
  // 「发送被接受后清内容、留偏好」（SE-2 §5.4）；偏好仍是 Dashboard 的 composer_* 模型
  composer_text.value = ''
  composer_attachments.value = []
  ElMessage.success(
    result.duplicate
      ? '该消息已在队列中'
      : `已加入队列（第 ${result.item?.seq} 条），运行中可用 ∧ 提升为插话`
  )
}
```

3）模板：主 ComposerBar（`.wb__composer` 内）**删除** `:send_blocked="composer_send_blocked"`。ComposerBar 的 `submit()` 只在 `send_blocked` 为 true 时拦截；prop 缺省 false 后即解锁，**无需改 ComposerBar.vue**。空态 Composer 本来没有该 prop，不动。

4）`composer_hint` 的 blocked 分支（现状「发送暂不可用…」）改为：

```ts
if (composer_send_blocked.value) {
  return '当前轮次运行中：发送将加入队列；点队列项 ∧ 可在步骤边界插话'
}
```

5）40001 兼容：`handle_submit` 的 `sendSessionMessage` catch 中，`ApiError.code === 40001` 分支在提示后调用 `enqueue_outbox(text)`（`text` 是入参，ComposerBar 已清空输入但此处仍持有原文）。其余错误仍只提示，不入队。

### 5.4 composer 键盘 hookup（不改 ComposerBar）

Dashboard 的 `.wb__composer` 容器加捕获监听；QueueBar 暴露 `handle_keydown(event, composer_empty)`：

```vue
<div v-else class="wb__composer" @keydown.capture="on_composer_keydown">
```

```ts
const queue_bar_ref = ref<{
  handle_keydown?: (event: KeyboardEvent, composer_empty: boolean) => boolean
} | null>(null)

function on_composer_keydown(event: KeyboardEvent): void {
  if (event.isComposing) return // IME 选字期不抢键
  const target = event.target as HTMLElement | null
  if (!(target instanceof HTMLTextAreaElement)) return // 只接管 composer 输入框
  queue_bar_ref.value?.handle_keydown?.(event, composer_text.value.trim().length === 0)
}
```

映射：composer 空 + `↑` → 撤回最后一条 queued；`Esc` → 取消最新 steering；`Ctrl/⌘+↑/↓` → 移动选中项（queued 重排）。QueueBar 内部只在成功消费时 `preventDefault`。

### 5.5 撤回恢复 handler（全元数据）

```ts
function on_queue_restore(item: QueueItem): void {
  const current = {
    text: composer_text.value,
    cursor: { start: composer_text.value.length, end: composer_text.value.length },
    attachments: composer_attachments.value.map((a) => ({ ...a })),
    mentions: [],
    workspace: composer_workspace.value,
    model: composer_agent_id.value != null ? `agent:${composer_agent_id.value}` : '',
    mode: composer_mode.value,
    permission: 'default' as const
  }
  const merged = mergeIntoComposer(current, [item])
  composer_text.value = merged.text
  composer_attachments.value = merged.meta.attachments
  // 会话已锁定 Agent/工作区：以会话值为准（SE-2 §7.1 边界），仅新聊天区回填 payload 偏好
  if (chat_session_id.value == null) {
    composer_workspace.value = merged.meta.workspace
    composer_mode.value = merged.meta.mode
    const m = /^agent:(\d+)$/.exec(merged.meta.model)
    if (m) composer_agent_id.value = Number(m[1])
  }
  void nextTick(() => {
    const el = document.querySelector<HTMLTextAreaElement>('.wb__composer textarea')
    el?.focus()
    el?.setSelectionRange(merged.meta.cursor.start, merged.meta.cursor.end)
  })
}
```

- 空草稿 → `strategy='fill'` 全量恢复 + 光标末尾；非空 → `strategy='append'` 原草稿保留；`clientMessageId` 已在纯函数内去重。
- **禁止**把 recalled 项再 append 成消息；它只回 composer。

### 5.6 run 结束 / flush / 手动继续

```ts
watch(
  () => session_latest.value?.status,
  (status, prev) => {
    if (prev == null || status === prev) return
    const was_running = SESSION_BLOCKING.includes(String(prev))
    const now_running = SESSION_BLOCKING.includes(String(status))
    if (!was_running || now_running) return
    // fail/cancel/done 一律：steering 降级 queued（队列绝不清空）
    steer_bridge.on_run_end(session_latest.value?.id ?? null)
    // 只有正常 done 自动续发下一条；error/failed/cancelled 保留 queued 等用户「继续发送」
    if (String(status) === 'done' && queue_store.queued_count > 0) void flush_outbox()
  }
)

/** 一次只发一条：首条被受理后新 run 启动，其余保持 queued；下一次 done 再发 */
async function flush_outbox(): Promise<void> {
  if (!queue_store.can_flush) return // 拖拽中暂停
  const item = queue_store.flush_plan()[0]
  if (!item) return
  const payload = item.payload
  const attachments = merge_mentions_into_attachments(payload)
  submitting.value = true
  try {
    const sid = chat_session_id.value ?? new_session_id()
    const data = await sendSessionMessage(sid, {
      content: payload.text,
      input_type: 'text',
      agent_id: decode_agent_id(payload.model) ?? composer_agent_id.value,
      command_mode: payload.mode,
      workspace_path: payload.workspace || composer_workspace.value,
      attachments: attachments.length ? attachments : null
    })
    // CAS 用发送前的 version：期间被 recall/drop 则失败（V-4 语义），但不回滚已发送事实
    queue_store.mark_sent(item.queueId, item.version)
    await select_task(data.task_id)
  } catch (error) {
    if (error instanceof ApiError && error.code === 40001) {
      // run 仍活跃：保持 queued，等下一次 done 再 flush（不重试风暴）
    } else {
      ElMessage.error(error instanceof Error ? error.message : '队列发送失败')
    }
  } finally {
    submitting.value = false
  }
}

function decode_agent_id(model: string): number | null {
  const m = /^agent:(\d+)$/.exec(model)
  return m ? Number(m[1]) : null
}

function merge_mentions_into_attachments(p: QueuePayload): Attachment[] {
  const merged = [
    ...p.attachments,
    ...p.mentions.map((m) => ({ type: m.type, id: m.id, path: m.path ?? null, name: m.name ?? null }))
  ]
  const seen = new Set<string>()
  return merged.filter((a) => {
    const key = `${a.type}:${a.id ?? a.path}`
    if (seen.has(key)) return false
    seen.add(key)
    return true
  })
}
```

- run fail 后 QueueBar 显示「任务已停止，N 条待发送」+「继续发送」按钮 → `@resume-flush="flush_outbox"`（手动）。
- **严禁**在 run fail 分支调用 `queue_store.reset()` / 清空。

### 5.7 steered badge + APPLIED 感知 + sessionCards patch 通道

1）ConversationPanel 用户气泡（`m.role === 'user'` 分支，`<div class="bubble">` 后）加 badge：

```vue
<div class="bubble">{{ m.content }}</div>
<span
  v-if="m.metadata?.steered"
  class="se-steered-badge"
  data-se-steered-badge
>{{ steered_badge_text(m.metadata) }}</span>
```

```ts
import { steered_badge_text } from '@/utils/steerBridge'
```

样式 `.se-steered-badge` 已在 `queue.css`（随 QueueBar import 生效）。

2）APPLIED 感知（Dashboard，不新增 WS 事件；消息由后端 append、前端只读）：

```ts
watch(
  () => messages.value.length,
  () => {
    const last = messages.value[messages.value.length - 1]
    const meta = last?.metadata as Record<string, unknown> | undefined
    if (last?.role === 'user' && meta?.steered === true) {
      steer_bridge.on_conversation_message(meta)
    }
  }
)
```

- metadata 字段名按 `contracts/ws/events.md` §5.3 冻结：`steered / queueId / atStep`（camelCase）。
- 桥只在队列项仍是 steering/queued 时标 `injected + injectedAt=atStep`；已 injected 重复消息幂等。刷新后 steering 已降级 queued，若迟到 metadata 仍可按后端权威标 injected。

3）sessionCards patch 通道：**本卡不调用 sessionCards**（badge 是消息级，任务卡状态仍由 `reduceEvent/patchCard` 单一来源）。若 G3 未来需卡级标记，只能用它既有扩展通道：

```ts
useSessionCardsStore().patch_card(card_id_of(taskId), { /* 仅 CardPatch 字段 */ })
```

**禁止**在 queue/steer 路径 append 消息、重建 timeline 或改 metadata 语义。

### 5.8 层级与零位移注意

- `queue.css` 只样式化 `.se-queue-slot`（`position:relative; height:0`）与 `.se-queue-bar`（绝对浮层、`max-height:30vh`、`z-index:20`，低于 `menu-scrim` 79 / PET 浮窗；TaskDrawer 40 仍可覆盖）；**不触碰 `.wb__composer` 等共享类**。
- `.se-queue-slot` 恒 `height:0`；空队列 QueueBar `v-if` 不渲染 → 理论上 composer/chat 布局零变化。**真壳 delta=0 由 G3 用 CDP 实测**，本卡不冒充。
- G3 挂载后需移除挂载 div 的 `aria-hidden="true"`。

## 6. 白名单自查

### 6.1 本卡新增（全部未跟踪）

- `frontend/src/stores/messageQueue.ts`
- `frontend/src/components/workbench/QueueBar.vue`
- `frontend/src/utils/steerBridge.ts`
- `frontend/src/api/steer.ts`（卡面动作 4 明确列入；派发说明 §2 矩阵未单列，按任务书白名单执行）
- `frontend/src/styles/queue.css`
- `frontend/tests/se7f-message-queue.spec.ts`
- `frontend/tests/se7f-steer-bridge.spec.ts`
- `frontend/tests/se7f-queue-bar.spec.ts`
- `doc/电子规划/se/report/SE-7F-报告.md`

### 6.2 共享文件零改动

`Dashboard.vue` / `ComposerBar.vue` / `sessionCards.ts` / `ws/client.ts` / `api/task.ts` / `api/request.ts` / `package.json` / `vitest.config.ts` / `contracts/**` / ADR 均 `git diff` 空（§1.3）。

### 6.3 披露 · `frontend/src/components.d.ts` 自动改写（非手改）

运行中的 Vite（unplugin-vue-components）在新 SFC 出现后自动追加两行：

```diff
+    ClarifyCard: typeof import('./components/workbench/ClarifyCard.vue')['default']
+    QueueBar: typeof import('./components/workbench/QueueBar.vue')['default']
```

其中 `ClarifyCard` 属并行泳道 SE-6F；本卡只认领 `QueueBar` 一行。按派发要求**未手改、未还原**（禁 checkout），披露交主控 G3 统一处置。

### 6.4 并行泳道

`ai-python/app/core/clarify*.py`、`backend-java/.../clarify|Clarify*`、`frontend/src/{api/clarify.ts,stores/clarify.ts,utils/clarifyResume.ts,components/workbench/ClarifyCard.vue}`、`frontend/tests/se6f-*.spec.ts`、`SE-6F-报告.md`、`TaskController.java` 均属 SE-6F/6B，本卡零触碰、未计入白名单。

## 7. 未闭合项与风险

| # | 项 | 说明 / 处置 |
|---|---|---|
| U-1 | 真后端 E2E | V-1 flush 序 / V-2 边界注入 / V-3 临界区 / V-12 Redis maxSteer 均由 **G3 + SE-7B** 跑；本卡只交前端纯函数 |
| U-2 | 真壳零位移 / console / 双主题截图 | **未跑**（不起真壳、不重启服务）；V-13/V-15 真机项留 G3。代码侧绝对浮层 + 挂载位 0 高度，预期 delta=0 |
| U-3 | 真实浏览器 IndexedDB | 单测用 fake IDBFactory 验证端口契约；真实 WebView2 IDB 行为留 G3 |
| U-4 | 真机拖拽 FPS | V-14 的 fps 是由 200 次重排纯计算折算的**计算值**，不是渲染帧率；真机 fps 归 G3 |
| U-5 | 会话级队列隔离 | 卡面 QueueItem 字段未含 sessionId（payload 也不含）；当前 store 单队列。G3 在切换会话时需自行决定 flush/隐藏；若要持久隔离，后续卡应加 `sessionId` 客户端字段与 per-session 持久键（本卡不擅自扩字段） |
| U-6 | flush vs recall 网络竞态 | CAS 保证队列态不会既 sent 又 recalled；但请求已在途时用户撤回，后端可能已收到该消息（随后 mark_sent CAS 失败）。G3 应把该情形当「已发送事实」提示，不自动回队；无自动补偿接口 |
| U-7 | 前端 maxSteer 计数 | 按 bridge 实例/run 计数，刷新即重置；**后端 Redis 为权威**，前端只提前提示 |
| U-8 | QueueBar 挂载前的样式 | `.se-queue-slot`/`.se-queue-bar` 规则随 queue.css 生效；未挂载 QueueBar 前不渲染，不影响既有布局 |
| U-9 | `components.d.ts` | 自动改写两行（含并行泳道 ClarifyCard），非手改；交 G3 决定是否随提交保留 |
| U-10 | steer 请求 `version` 口径 | 送出的是 `begin_steer`（queued→steering CAS）**之后**的 queue item version；契约只定义「队列项版本」未细化取自哪一态。幂等键是 `client_message_id`，version 只作 CAS 上下文/回显；G3 联调时与 SE-7B 对一次口径即可，不改本卡幂等/状态机 |

## 8. 停手检查

| 条件 | 状态 |
|---|---|
| 需改 Dashboard/ComposerBar/sessionCards 共享文件 | **否**；只交 G3 规格 |
| 需 mid-token 发 steer / 撤回 injected / run fail 清队列 / 新增 WS 事件 | **否**；状态机与源码门禁双重约束 |
| 数组 index 当 queueId | **否**；全 Map 按稳定 queueId，`v-for :key="item.queueId"` |
| 队列增删改引起 chat scrollTop/composer 位移 | 代码侧绝对浮层 + 0 高度挂载位；**真机 delta 未测，留 G3** |
| 全元数据撤回与 SE-2 ComposerDraft 字段不一致 | **否**；payload 字段与 SE-2 §2/§7.1 逐字段对齐（去 cursor/updatedAt） |
| 新增依赖/LLM | **否**；`package.json` 零改动 |
| 读取/回显密钥、起服务/真壳、commit | **否** |

**未 commit。** 真后端与真壳 E2E 由主控 G3 执行；本卡不声称 V-1/2/3/12 真机通过，也不声称 V-13/15 真壳通过。