# 真壳 UI 驱动契约（outbox / steer_pending，6 条）

> 卡：`doc/电子规划/ag/cards/WB-1-EVAL-CLOSE.md` §3.3。**执行仅主控**；本文件只定义
> CDP 操作与断言，不在 WB-1 Lane 运行、不提交任务、不重启服务。
> 契约真源：`frontend/src/stores/messageQueue.ts`、`frontend/src/components/workbench/QueueBar.vue`、
> `frontend/src/utils/steerBridge.ts`、`contracts/ws/events.md` §5.3、ADR D58。

## 0. 适用范围与前置

| 用例 | task 目标 | 依赖 |
|---|---|---|
| `outbox-burst-001` | 运行中连续追加 3 条消息 | 真后端 + 真壳 |
| `outbox-retract-001` | 入队一条后撤回 | 真后端 + 真壳 |
| `outbox-flush-idem-001` | flush 中重连/重复 flush | 真后端 + 真壳 |
| `steer-pending-write-001` | file_write 执行中插话 | 真后端 + 真壳 |
| `steer-pending-daymind-001` | daymind_create_task 执行中插话 | 真后端 + **DayMind 假件/桩**（W-D6：不接真实服务） |
| `steer-pending-kwey-001` | kwey_write 执行中插话 | 真后端 + **Kwey 假件/桩**（W-D6：不接真实服务） |

前置（主控执行时逐项记录）：

1. 现场：Java `:8082`、Python、前端 dev（端口以当前 `.run/cdp.ps1` 匹配串为准，如 `5175`）。
2. 登录态复用已开的真壳会话；**不得**把口令写入脚本/报告/终端历史。
3. CDP 端点 `http://127.0.0.1:9222/json`；用 `.run/cdp.py`（或等价 `Runtime.evaluate`）取目标页。
4. 选择已存在 Agent（如 1）；workspace=`demo-workspace`。每条用例新建 session，结束后记录
   `session_id` / `task_id`，并在报告中贴 task_id。
5. 不新增依赖；脚本只做 DOM/IndexedDB/Network 读取与既有按钮点击。
6. **不得清空用户真实草稿**：开跑前读取 `verbot.outbox/state`；若已有真实队列项，停手换独立
   CDP profile/窗口，不得调用 `reset()` 或删 IndexedDB。测试产生的队列项按 §3 记录后由用例自身
   flush/撤回收敛，不手工伪造状态。

## 1. 公共 CDP 操作与观测点

| 目的 | 操作 | 证据 |
|---|---|---|
| 发送/入队 | `document.querySelector('.wb__composer textarea')` 写值 → 派发 `input` → 按 Enter（或点发送按钮） | Network：`POST /api/v1/sessions/{sid}/messages` 次数 |
| 队列条 | `document.querySelector('[data-se-queue-bar]')`；条目 `[data-se-queue-bar] [role="listitem"]` | `aria-label` 含「第 N 条，队列序号 S，状态：文本」 |
| 插话 | 条目内 `button[aria-label^="将第"]`（∧） | `POST /api/v1/tasks/{id}/steer` 响应 |
| 撤回 | 条目内 `button[aria-label^="撤回至输入框"]`（✎） | 队列条目消失 + composer 文本恢复 |
| 删除/撤销 | `button[aria-label^="删除第"]` / `button.se-queue-bar__undo-act` | 5s 窗口 |
| pending/APPLIED | 条目内 `.se-queue-bar__badge` 文本 | 「将在当前步骤后生效」→「已插话·第N步」 |
| 队列持久态 | `indexedDB.open('verbot.outbox')` → store `queue` → key `state` | `items[*].status/seq/queueId` |
| 时间线 steered 消息 | 会话消息 `role=user` 且 `metadata.steered=true` | `metadata.queueId/atStep`（HTTP 历史为 `queue_id/at_step`） |
| 运行态 | `GET /api/v1/tasks/{task_id}`（主控用 API 只读） | status/steps；同一会话不得并发 >1 个非终态 task |

**零位移断言**（outbox 三类共用）：入队/折叠切换前后分别读取
`document.querySelector('.stream').scrollTop` 与 composer 容器 `getBoundingClientRect().top`，
两次差值必须为 0（浮层绝对定位、空队列高度 0 的产品契约）。

## 2. 逐例操作与断言

### 2.1 outbox-burst-001

操作：

1. 提交一个长任务（如「依次读取 demo-workspace 内多个示例文件并汇总」），等到 `executing`。
2. 在 composer 依次输入 `补充约束 A/B/C`，每次 Enter（运行中应入队而不是新开 run）。
3. 记录入队后：队列条 3 条、seq 1/2/3、文本顺序、QueueBar 高度/滚动位置。

断言：

- 3 条均 `status=queued`（IndexedDB 同步落盘），`clientMessageId` 互异；同文本重复 Enter
  （同一次草稿）不得产生第 4 条。
- 入队期间 `POST /sessions/{sid}/messages` 计数**不增加**（没并发开 run）；当前 task 的
  status 仍为 running 系。
- 零位移断言通过（chat scrollTop / composer top delta=0）。
- 当前 run `done` 后自动 flush：`POST /sessions/{sid}/messages` 依次 +1（**串行**，不并发）；
  3 条全部变为 `sent`；会话内新增 3 个 task（或按服务端合并策略给出等价证据），同一时刻
  非终态 task 数 ≤1。
- 失败分类：若 flush 并发/丢消息 → 产品缺陷；若 pending 窗口未命中 → 记录「未命中」，不得记通过。

### 2.2 outbox-retract-001

操作：

1. 运行中入队 1 条 `待撤回消息`，观察队列条。
2. 点 ✎（撤回至输入框，保留附件与引用）。
3. 等当前 run `done`，观察是否 flush。

断言：

- 撤回后条目 `status=recalled`（从可见条消失），composer 文本恢复为 `待撤回消息`；
  附件/引用（若用例带）一并恢复。
- run `done` 后 `POST /sessions/{sid}/messages` 不因该条增加；会话内无该文本的新 task。
- 撤回不误删其它 queued 项（若有第 2 条，仍在队列且 seq 不变）。
- IndexedDB 持久态不含该 recalled 项（只持久化 queued/steering）。

### 2.3 outbox-flush-idem-001

操作：

1. 运行中入队 2-3 条；等 run `done` 触发第一次 flush。
2. 在第一条 flush 请求进行中制造重复触发：`window.dispatchEvent(new Event('offline'))` →
   `window.dispatchEvent(new Event('online'))`（或刷新页面后重新 hydrate）；必要时再手动
   触发一次「继续发送」。
3. 等待队列清空。

断言：

- 同一 `queueId` 只被消费一次：`POST /sessions/{sid}/messages` 次数 == 入队条数；会话 task
  数增量 == 入队条数；无重复文本 task。
- CAS 生效：flush 与 recall 竞态时后到者失败但正文不丢（若用例构造 recall，记录 `reason`）。
- 刷新恢复：`verbot.outbox/state` hydrate 后 `queueId/seq` 稳定，`steering` 降级 `queued`，
  已 `sent` 项不重现。
- 任一重复任务/重复消息 → 产品缺陷，贴 task_id 对。

### 2.4 steer-pending-write-001

操作：

1. 提交「把 hello 写入产出目录的 pending-eval.md」并在 steps 面板等到 `file_write` 进入执行中。
2. 在该临界区入队 `追加一句完成备注`，点 ∧（插话）。
3. 观察 badge 与步骤边界；等任务终态后读取文件与消息时间线。

断言：

- steer 响应 `accepted=true` 且 `pending=true`（若返回 `atStep` 则已直接 APPLIED，记为窗口未命中）；
  badge 先显示「将在当前步骤后生效」。
- `file_write` 步骤先完成（step status done），随后 steered user 消息出现（`metadata.steered=true`，
  `metadata.atStep` 为该边界步），badge 变「已插话·第N步」；文件内容未被插话中断（回读一致）。
- 仅 1 条 steered 消息 / 1 次文件写；无重复 task。
- 若进不到 file_write 执行中（窗口太短）→ 记 **未命中 skip**，不得记通过或失败。

### 2.5 steer-pending-daymind-001（W-D6 限制）

- 前置：DayMind 用**假件/桩**（与 `tests/` 的 fake 客户端同形），不接真实服务、不读 token；
  若主控没有假件 → 直接 **skip**（W-D6：不纳入）。
- 操作：提交「创建一条明天的评审提醒」，在 `daymind_create_task` 执行中点 ∧ 插话
  「时间改到上午 10 点」。
- 断言：pending→APPLIED 同上；最终只创建 **1** 条日程且时间体现 10:00（假件账本行数增量=1）；
  无第二条日程；task done 且无重复副作用。
- 证据：假件请求账本（方法/参数脱敏）+ 插件/时间线截图；真实 DayMind 不得调用。

### 2.6 steer-pending-kwey-001（W-D6 限制）

- 前置：Kwey 用假件/桩；无则 skip。
- 操作：提交「把结论写入 Kwey 笔记」，在 `kwey_write` 执行中点 ∧ 插话「标题改用「评审结论」」。
- 断言：pending→APPLIED；假件只收到 **1** 次写笔记，标题为「评审结论」；无重复写入；
  task 终态与 steered 消息各 1。
- 证据：假件账本 + 时间线截图。

## 3. 证据与报告格式（主控回填）

每条用例在 `doc/电子规划/ag/report/WB-1-报告.md` 增补一行：

```text
case_id | session_id | task_id | 结果(通过/失败/未命中 skip) | 关键证据（消息 id / step 序号 / 文件字节 / 假件账本行数 / 截图名）
```

截图存 `.run/`（本机 gitignored），报告只写文件名，不贴 token/口令；Network 证据只记录
方法+路径+HTTP 码，不记录 Authorization 头。

## 4. 停手

- 需要重启服务 / 起真壳 / 读真实 Kwey/DayMind token → 停，交主控；
- 需要改前端/Java/Python 才能驱动（选择器缺失、状态机缺转移）→ 停，另立卡；
- 出现真实用户数据污染风险（outbox 队列含真实草稿）→ 先用测试会话，不碰用户数据。