# H3B-F 报告（前端 Job UI：JobStore / JobOutput / WS）

> 卡：`doc/电子规划/ag/cards/H3B-F-FRONTEND-JOB-UI.md`
> 规划：`doc/电子规划/ag/design/R-Batch3B-规划.md`（B3B-1/2/3）
> 契约：`contracts/openapi/java-api.yaml` `/api/v1/jobs*`、`JobPublic/JobListData/JobOutputData/JobCancelData`；
> `contracts/ws/events.md` §5.12/§5.13
> 状态：**完成**；`npm run type-check`、`type-check:tests`、`test:run` 全绿（exit 0）。
> 边界：未改后端/契约/数据库/`.env`；未重启服务；未 commit/push。

## 0. 一句话

新增独立 JobStore 承接 Job 列表/详情/增量输出/取消状态机；WS 的 `job_status`/`job_output_available`
只做 upsert 与补拉提示，HTTP 游标 API 是输出真源；TaskDrawer 按 `task_id` 引用后台任务，
Job 不进入 TaskStore。

## 1. 改动文件

| 文件 | 类型 | 内容 |
|---|---|---|
| `frontend/src/api/job.ts` | 新增 | 手写 `JobState/JobPublic/JobListData/JobOutputData/JobCancelData` 与四个 API；公共 DTO 无内部字段；轮询请求 `silent`，取消沿用统一错误提示 |
| `frontend/src/stores/job.ts` | 新增 | `jobs` Map + `jobs_by_task` 索引 + `activeJobIds`；列表/详情/输出/取消；单飞轮询与退避；输出游标与 seq 去重；visibility 暂停/恢复；`dispose()` |
| `frontend/src/components/workbench/JobOutput.vue` | 新增 | stdout/stderr 页签、自动滚动、手动刷新、truncated/eof/410 标记；只渲染末尾窗口（200k 字符）防长文本卡死 |
| `frontend/src/components/workbench/TaskDrawer.vue` | 修改 | 新增「后台任务」区：按 `task_id` 拉取；状态徽标/字节数/exit code/错误码；取消按钮与状态机文案；点击展开 `JobOutput` |
| `frontend/src/components/workbench/ToolCallCard.vue` | 修改 | 真实拿到 `job_id`（显式 prop / 输出 JSON/文本 / 后台提交摘要 + JobStore 同任务同工具最新 Job）时显示「查看后台任务」，内嵌 `JobOutput` |
| `frontend/src/ws/client.ts` | 修改 | `WsEventType` 增加 `job_status`/`job_output_available`；新增事件 data 类型；dispatch 到 JobStore；新连接清空输出 seq 基线 |
| `frontend/tests/h3b-job-store.spec.ts` | 新增 | 27 条：单飞/退避/visibility/终态/dispose、seq 去重、游标缺口重载、追加/truncated/eof/410、取消状态机、WS/TaskDrawer/ToolCallCard 静态接线 |
| `frontend/tests/r02-plan-contract.spec.ts` | 修改 | 原断言「TaskDrawer 不引入 JobStore」被 H3B-F 显式取代；改为保留原意：计划状态不进 JobStore/对话框/TaskStore，抽屉可引用 JobStore 仅展示后台任务 |

## 2. 关键实现

### 2.1 轮询（B3B-1）

- `jobs: Map<job_id, JobPublic>`，`jobs_by_task: Map<task_id, job_id[]>`，`activeJobIds` 为非终态集合；
  列表/WS/工具卡入口统一 upsert 并维护索引。
- 每个 Job 一条 `setTimeout` 链：`JOB_POLL_DELAYS_MS = [1000, 2000, 4000, 8000]`，成功后进入下一档，
  到 8s 封顶；`refreshJob` 按 job_id 单飞（在途返回同一 Promise），`run_poll` 另有 in-flight 守卫。
- `document.visibilitychange`：hidden → 清空全部 timer；visible → 活动 Job 重置到 1s 重新排程。
  `pausePolling()/resumePolling()` 同时暴露给测试/组件。
- 终态（succeeded/failed/timed_out/cancelled/cancel_failed）立即 `stopPolling`，不再续排；
  404/40401 同样停止。`dispose()` 清 timer、in-flight 表、visibility 监听。

### 2.2 输出（B3B-2/B3B-3 数据面）

- 每 `(job_id, stream)` 保存 `text/cursor/eof/truncated/total_bytes/pending_seq/loading/error/expired`。
- 触发：WS 提示、列表/详情轮询发现字节数增长或 cursor 落后、终态补齐、组件手动刷新/切页签。
- 请求 `cursor=本地字节偏移`、`max_bytes=65536`；每 job+stream 单飞，在途时只记一次补跑。
- 追加前校验 `next_cursor === cursor + TextEncoder(chunk).byteLength`；不一致即判定缺口，
  重置该流（text/cursor/eof/truncated）后从 0 重载；一次调用仍不一致则报错，不猜测内容。
- `truncated` 一旦为 true 保持（契约：该流曾截断）；`eof` 一旦 true 保持；410 标记 `expired` 并停止。
- 内存只保留末尾 1,000,000 字符（`omitted_chars` 展示省略量），cursor 语义不受影响；
  JobOutput 再限制 DOM 文本为末尾 200,000 字符。

### 2.3 取消状态机（B3B-3）

- 本地状态：`idle → requesting → cancel_requested → cancelled/cancel_failed`；
  `requesting` 期间重复点击直接忽略；`cancel_failed` 允许重试。
- 只有响应 `state=cancelled && confirmed=true` 才进入 `cancelled`；`cancel_requested/false`
  显示「取消请求已提交，等待服务端确认停止（未确认前不代表已安全停止）」。
- 409 `JOB_UNKNOWN`、网络/业务错误、已终态但非 cancelled → `cancel_failed`，不假确认。
- 轮询/WS 观察到 `cancelled` 或 `cancel_failed` 时同步本地取消状态。

### 2.4 WS

- `job_status`：upsert 短元数据到 JobStore（终态不可被晚到事件回退），活动 Job 重置退避并补拉输出；
  权威状态仍由下一次 `GET /api/v1/jobs/{job_id}` 覆盖。
- `job_output_available`：按 `(job_id, stream, seq)` 去重，重复/乱序（`seq <= pending_seq`）丢弃；
  仅触发 HTTP 续拉，不缓存 offset/length 为内容。
- 新 WS 连接建立时 `resetOutputSeqBaselines()`，适配 Python 重启后 `seq` 从 1 重新开始。

### 2.5 工具卡入口的已知边界

3A Python 的 `TaskStep.output_result` 只存 `result.message`（后台提交为「命令已提交后台执行」），
`ToolResult.data.job_id` 并未进入任务步骤。因此工具卡入口按优先级：
显式 `job_id` prop → 输出 JSON/文本中的真实 job_id → 输出明确为后台提交且**同任务同工具 Job 唯一**时
回退到 JobStore 对应 Job；任何不确定（0 个或多个候选）都不显示入口，避免指错。TaskDrawer 的后台任务区
不依赖该回退，是主要入口。

### 2.6 契约边界

- 公共 DTO 只含 `JobPublic/JobListData/JobOutputData/JobCancelData` 字段；代码中不出现
  `worker_id/fencing_token/container_name/spool_ref/lease_expires_at`（测试按去注释后的代码校验）。
- TaskStore 未改语义，未引用 JobStore/job_status；TaskDrawer 仅按 `task_id` 从 JobStore 读取。

## 3. 测试（原始输出）

```text
$ cd frontend && npm run type-check
> verbot-frontend@0.1.0 type-check
> vue-tsc --noEmit
(exit 0)
```

```text
$ cd frontend && npm run type-check:tests
> verbot-frontend@0.1.0 type-check:tests
> vue-tsc --noEmit -p tsconfig.test.json
(exit 0)
```

```text
$ cd frontend && npm run test:run
> verbot-frontend@0.1.0 test:run
> vitest run

 RUN  v3.2.4 C:/Users/Lenovo/Desktop/Verbot/frontend

 ✓ tests/h3b-job-store.spec.ts (27 tests) 61ms
   （其余 44 个既有测试文件全部 ✓；含 r02-plan-contract 15 tests、se5-task-drawer 14 tests）

 Test Files  45 passed (45)
      Tests  712 passed (712)
   Start at  13:58:21
   Duration  3.80s (transform 4.20s, setup 0ms, collect 16.30s, tests 820ms, environment 1.31s, prepare 7.29s)
(exit 0)
```

新增用例覆盖：

- 单飞轮询（在途时推进时间不重复 `getJob`）；
- 退避严格 1s→2s→4s→8s 且 8s 封顶；
- visibility 暂停（60s 零请求）/恢复（1s 内拉取）；
- 终态停止、`dispose` 后不再请求；
- `job_output_available` 同 seq 去重、新 seq 从本地 cursor 续拉、新连接基线重置；
- 游标缺口时两次请求均从 cursor=0 重载，最终文本/cursor/eof 正确；
- 多页追加、truncated 保持、eof、410 过期；
- 取消：running→cancel_requested（confirmed=false 不显示安全停止）→WS cancelled；
  queued→cancelled+confirmed；409→cancel_failed；已终态幂等不假确认；重复点击只发一次；
- 组件/接线静态门禁：JobOutput 页签/自动滚动/刷新/标记、TaskDrawer 后台任务区、ToolCallCard 入口、
  ws/client dispatch 与 TaskStore 不含 Job。

说明：仓库 `vitest.config.ts` 明确规定测试进程不加载 `@vitejs/plugin-vue`、**不得 import 任何 `.vue`**，
因此 JobOutput/TaskDrawer/ToolCallCard 沿用仓库既有 `readFileSync + 断言` 的源码门禁风格；
组件的真实渲染/交互未在 Vitest 中挂载。

## 4. 未实测（交由 Gate 3B）

- 真实浏览器中的 JobOutput 页签切换、自动滚动、长文本渲染观感；
- 真实 Java + Python Job（`background=true`）创建、`job_status`/`job_output_available` 实时到达、
  HTTP 补拉与 WS 断线恢复；
- 真实取消时序（`cancel_requested` → Python kill → `cancelled`）及 `confirmed=false` 的持续时长；
- 真实 spool 到期后的 410、输出保留期展示；
- >50 条 Job 的列表分页/opaque cursor（本卡只按 `limit=50` 单页拉取，未做下一页翻页）；
- 真实浏览器 `visibilitychange` 与多标签页行为。

上述均由 Gate 3B 的真浏览器/真 Job E2E 判定，本报告不冒充 PASS。

## 5. 回滚

无后端/契约/DB 迁移，回滚仅前端：

1. 删除新增文件：
   `frontend/src/api/job.ts`、`frontend/src/stores/job.ts`、
   `frontend/src/components/workbench/JobOutput.vue`、`frontend/tests/h3b-job-store.spec.ts`；
2. 还原修改文件：
   `frontend/src/components/workbench/TaskDrawer.vue`、
   `frontend/src/components/workbench/ToolCallCard.vue`、
   `frontend/src/ws/client.ts`、`frontend/tests/r02-plan-contract.spec.ts`；
3. 重跑 `npm run type-check && npm run type-check:tests && npm run test:run`。

因未 commit，可直接用 `git checkout -- <上述路径>`（会丢弃这些文件的本工作树改动）或手动反向编辑。
未触碰 `.env`、未重启 8000/8082/5175 服务。