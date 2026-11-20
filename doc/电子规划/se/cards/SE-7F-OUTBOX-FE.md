# SE-7F · 实现：运行中 outbox 队列 + steer/recall/delete 前端（Wave3 · FE）

- 依据：`doc/电子规划/se/SE-派发说明.md` §0 P8/P9 / §2 所有权 / §4 G3；用户 portfolio #7（Outbox+Steering）；**SE-0 动作 1/3（steer 走 metadata + POST /tasks/{id}/steer）+ D58**；SE-5（双仓 + queue-bar 挂载点）；SE-2（草稿分桶 store，撤回恢复全元数据）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 交付物：新模块 + 纯函数单测/源码门禁 + **15 项实测表（前端可测部分）** + 接线规格 + `doc/电子规划/se/report/SE-7F-报告.md`
- 相位：Wave3 FE 泳道。**只新建模块 + 单测**；`Dashboard.vue`/`ComposerBar.vue`/`sessionCards.ts` 接线由**主控 G3**（SE-5 已留 queue-bar 挂载点）。
- 技术栈：Vue3+TS+Pinia；纯函数零 IO 可 vitest；IndexedDB 持久；不新增依赖/LLM；颜色走 CSS 变量暗/亮。

---

## 0. 前置事实（先读）

1. **现状运行中锁输入**：`Dashboard.vue:371 composer_send_blocked`（planning/executing/retrying）+ `handle_submit:875` 拦截 + 后端 `sendSessionMessage` 返回 40001（`api/task.ts:283-330`）。**本卡解锁为 outbox**：运行中输入→session 级队列排队，run 结束按序 flush；运行中可提升任一排队项为 steer 插话。**解锁发送锁的接线由主控 G3 做**（本卡交规格 + 队列模块）。
2. **steer 承载通道（SE-0 冻结）**：`POST /api/v1/tasks/{id}/steer` body `{clientMessageId,queueId,version,payload}` → `{ok,accepted,reason?,atStep?,pending?}`。**无新 WS 事件**：插话生效 = 后端发 `conversation_message` role=user `metadata{steered:true,queueId,atStep}`（前端见 steered 渲染「已插话·第N步」badge）；临界区延迟 = 前端 pending 态（或后端可选 `metadata.steer_pending`）。
3. **双仓复用（SE-5）**：队列事件**只 patch**（queue store + 必要时 patchCard），**禁重建 timeline / 禁 append 任务消息**。steered user message 由后端 append（SE-7B），前端只渲染。
4. **草稿分桶（SE-2）**：撤回恢复**全元数据**（text/cursor/attachments/mentions/slashCommand/workspace/model/mode/permission）= SE-2 loadDraft 语义；payload 字段名与 ComposerDraft 对齐（SE-0 动作 6）。
5. **WS 非 SSE**：`ws/client.ts` 单连接重连全量恢复；steer APPLIED 经 conversation_message metadata 感知，非独立事件。
6. **测试禁 import .vue** → QueueBar 源码门禁；messageQueue reducer/CAS/merge 纯函数单测。
7. 密钥/服务/git 铁律同派发说明 §3。真壳验收主控 G3；浏览器态自测标非真壳。开工现采 git status；定位按符号名。

## 1. 可写路径（白名单）

- `frontend/src/stores/messageQueue.ts`（**新建**：状态机/reducer/CAS/merge 纯函数 + Pinia 包装 + IndexedDB 持久）
- `frontend/src/components/workbench/QueueBar.vue`（**新建**：队列 UI + 拖拽 + 3 按钮 + 键盘）
- `frontend/src/utils/steerBridge.ts`（**新建**：原子 drain + 边界协议客户端 + pending 标记 + /steer 调用）
- `frontend/src/api/steer.ts`（**新建**：`postSteer(taskId,body)` 调 SE-0 端点）
- `frontend/src/styles/queue.css`（**新建**：队列样式走 CSS 变量）
- `frontend/tests/se7f-message-queue.spec.ts`（**新建**：纯函数单测）
- `frontend/tests/se7f-queue-bar.spec.ts`、`se7f-steer-bridge.spec.ts`（**新建**：源码门禁）
- `doc/电子规划/se/report/SE-7F-报告.md`（新建，含**主控 G3 接线规格**：queue-bar 挂 SE-5 哪个挂载点 / 发送锁解锁改法 / composer 键盘 hookup / import 行）

## 2. 禁止

- 直接改 `Dashboard.vue`/`ComposerBar.vue`/`sessionCards.ts`（共享 = **主控 G3**；本卡交规格）。
- 流式 token 中途改上下文（steer 只在**步骤边界**，后端 SE-7B 强制）；撤回/删除**已 injected** 消息；run fail **清队列**（须保留 queued）；撤回只恢复纯文本（丢附件/引用/workspace）。
- 队列增删改 **chat scrollTop / composer 位置**（delta=0）；数组 index 当 queueId（须稳定 id）；队列事件 append 任务消息/重建 timeline。
- 新增 WS 事件（steer 走 metadata + /steer）；改 metadata 语义（SE-0）；新增依赖/LLM；测试 import .vue。
- 起 mock/伪造真壳/浏览器态冒充真机；重启/kill 服务、起真壳；commit/push/stash/checkout/reset/clean；读取/回显密钥；引用 L3；碰 PET 链/SE-6F 文件。

## 3. 动作

### 动作 1 · messageQueue.ts（纯函数状态机核心）
- **状态机**：`draft→queued→(steering→injected | sent | recalled→draft | dropped)`。
  - 只 **queued** 可 recall/drop/reorder；**steering** 可取消回 queued；**injected/sent/dropped 终态不可逆**。
  - **run fail/cancel → 队列保持 queued**（禁自动清/自动重发）。
- **队列项**：`{clientMessageId(幂等键), version(单调), seq(队列序), payload(全快照:text/attachments/mentions/slashCommand/workspace/model/mode/permission), status, injectedAt?}`。**seq 与 injectedAt 分离**（steer=乱序取，injectedAt 记实际注入步）。queueId=稳定 id（**禁数组 index**）。
- **`reduceQueueEvent(state,event)` 纯函数**：按 version 丢弃乱序（version<=current 丢）；clientMessageId 去重（同 id×3→1 项）。
- **`compareAndSet(state,queueId,expectedVersion,nextStatus)→{ok,reason}`**：flush vs recall/drop 竞态→后到者失败带**可读 reason**（CAS 乐观锁）。
- **`mergeIntoComposer(draft,recalledItems)` 纯函数**：
  - 空草稿→填充 + 恢复**全元数据** + 光标末尾。
  - 非空草稿→按 seq 用 `\n\n` append，返回 `{text,meta,strategy:'append'}`（**禁静默覆盖**，原草稿保留）。
  - clientMessageId 去重。
- Pinia 包装（state=items Map+seq 计数；actions=enqueue/reduceQueueEvent/CAS/recall/drop/reorder/flush；getters=queuedItems/steeringItems）。
- **IndexedDB 持久**：队列项+序持久；刷新恢复；**恢复时 steering→queued**（运行态不跨刷新保留插话中态）。
- 纯函数单测：空队列 / 乱序 version 丢弃 / CAS 竞态（flush+recall 100×无既 sent 又 recalled，给 reject 计数）/ 非空草稿 merge append 不覆盖 / 终态不可逆 / 同 clientMessageId×3 幂等 / run fail 保留 queued / 刷新恢复 steering→queued。

### 动作 2 · QueueBar.vue（composer 上方）
- 位置 composer 上方，**max-height 30vh 可滚**，>5 项折叠「还有 N 条」。
- 每项：`⠿`拖拽柄 + 单行截断文本 + `∧`steer `✎`recall `🗑`delete。
  - `∧` run idle 时 disabled + tooltip「当前无运行中任务」；steering 中→「取消插话」。
  - `✎` injected/sent 时 disabled + tooltip「撤回至输入框（保留附件与引用）」。
  - `🗑` 立即移除 + **5s undo toast**（无二次确认）；undo 恢复原 seq；5s 后不可恢复。
- **拖拽**：锁 isReordering **暂停 flush**，release 解锁按新序发。
- **键盘**：composer 空时 `↑` 撤回最后一条；`Esc` 取消最新 steering；`Ctrl+↑/↓` 移动选中项。
- **空队列高度→0**（不位移 composer）；队列增删/展开折叠 **chat scrollTop & composer 位置 delta=0**。
- **a11y**：role=list + aria-label 含 seq/status；3 按钮 Tab 可聚焦。
- 颜色走 CSS 变量暗/亮；源码门禁断言 30vh/>5 折叠/3 按钮 disabled+tooltip/5s undo/拖拽暂停 flush/键盘/空高度 0/零位移/role=list/Tab。

### 动作 3 · steerBridge.ts（原子 drain + 边界协议客户端）
- **`drain(runId)` 原子取**：取 queued 项→设 steering（防重复注入）；调 `api/steer.postSteer`。
- **只在步骤边界**（后端 SE-7B 强制；前端不 mid-token 发）。
- **临界区**：后端返回 pending → 前端标 pending，UI「将在当前步骤后生效」；**不标 APPLIED**，直到收到后端 steered user message（metadata.steered）才 APPLIED。
- **APPLIED 感知**：WS conversation_message role=user metadata{steered:true,queueId,atStep} → 标 injected + 渲染「已插话·第N步」badge（后端 append message，前端只渲染 + patch 队列态）。
- **maxSteerPerRun=5**：前端预检 + 后端权威；超限后端拒绝 `{accepted:false,reason:"建议新建任务"}` → 前端提示。
- **run 结束有 steering 项→降级 queued** 正常 flush。
- 源码门禁/纯函数单测：drain 原子性 / pending→APPLIED 时序 / maxSteer 预检 / run 结束降级。

### 动作 4 · api/steer.ts
- `postSteer(taskId,{clientMessageId,queueId,version,payload})` → `POST /api/v1/tasks/{id}/steer`（SE-0）；沿用 api/request 鉴权/错误码。

### 动作 5 · 主控 G3 接线规格（报告必含）
- QueueBar 挂 SE-5 composer 上方挂载点的确切位置（组件/props/import）。
- **发送锁解锁改法**：`Dashboard.vue composer_send_blocked:371` / `handle_submit:875` 运行中改为 enqueue 而非拦截（精确改法草案，主控据此改）；与 SE-6F clarify 非阻塞协同。
- composer 键盘 hookup（空↑撤回/Esc 取消 steering/Ctrl+↑↓移动）接 ComposerBar 的位置。
- steered message 渲染 badge + 队列 patch 通道接 sessionCards 的方式。
- import/挂载 diff 草案（本卡不直接改共享文件）。

## 4. 验收（15 项，前端可测贴原始输出；真后端 E2E 主控 G3）

| # | 判据 | 证据要求 |
|---|---|---|
| V-1 | 运行中连发 5→queue5 | 运行中 enqueue 5 → 队列 5 项；run 结束按 seq flush 序正确；贴单测真值（真后端 G3） |
| V-2 | 第 3 条 steer | ∧第 3 项→下一步边界生效，timeline「已插话·第N步」badge，其余 4 保持 queued，run 不中断；贴门禁+单测（边界注入权威 SE-7B/G3） |
| V-3 | 临界区 steer | 临界区→steering+「将在当前步骤后生效」，离开临界区才 APPLIED；贴 pending→APPLIED 时序单测 |
| V-4 | CAS 竞态 | flush+recall 100× → 无既 sent 又 recalled；贴 **CAS reject 计数**真值 |
| V-5 | clientMessageId 幂等 | 同 id×3 → 队列 1 项，timeline 1 条；贴单测真值 |
| V-6 | 全元数据撤回 | 2 附件+1@ref+workspace 项撤回→composer 全元数据恢复；贴 merge 单测真值 |
| V-7 | 非空草稿 append | composer 有草稿撤回→append 不覆盖，原草稿保留；贴单测（strategy:'append'） |
| V-8 | 删除 undo | 🗑 5s 内 undo→恢复原 seq；5s 后不可恢复；贴门禁+单测 |
| V-9 | run fail 保留 | run fail→队列保留 queued +「任务已停止，N 条待发送」+ 手动继续；贴单测 |
| V-10 | 刷新恢复 | 刷新→队列项+序恢复，steering→queued；贴 IndexedDB 单测 |
| V-11 | 拖拽暂停 flush | 拖拽中 flush 暂停，release 按新序发；贴门禁+单测 |
| V-12 | maxSteer5 | 5 steer 后第 6 拒绝 +「建议新建任务」提示；贴单测（权威 SE-7B/G3） |
| V-13 | 零位移 | 队列增删/展开折叠→chat scrollTop & composer 位置 **delta=0**；贴实测真值（真壳 G3 复核） |
| V-14 | 200 项压测 | reduceQueueEvent 单次时间 / 拖拽 fps / 内存增量 **三实测值**；贴真值 |
| V-15 | 零错+双主题+门禁 | console errors=0；暗+亮截图（浏览器态标非真壳，真壳 G3）；纯函数单测+源码门禁全绿；vue-tsc clean；既有不回归 |

## 5. 上报 / 停手

- 需直接改 Dashboard/ComposerBar/sessionCards（共享/发送锁）→ 停，交主控 G3（本卡交规格）。
- 需 mid-token 改上下文 / 撤回 injected / run fail 清队列 / 新增 WS 事件 → 停（越界/改契约）。
- 全元数据撤回与 SE-2 ComposerDraft 字段不一致 → 贴证据交主控对齐。
- 零位移（delta=0）实测不达成 → 停，贴布局证据交主控。
- 真后端 E2E（边界注入/临界区/maxSteer/flush 序真机）由**主控 G3** 跑；子智能体只交前端单测/门禁/浏览器态自测（标非真壳）。
- 与 SE-6F clarify 非阻塞 / SE-7B steer 协议冲突 → 贴证据交主控 G3 裁决。