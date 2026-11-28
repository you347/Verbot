# H3B-F 前端 Job UI（JobStore/JobOutput/WS）

## 目标

把 3A 的 Job API 接到前端：后台任务列表、增量输出、取消状态机、WS 提示补拉。

## 允许修改

- 新增 `frontend/src/api/job.ts`、`frontend/src/stores/job.ts`、`frontend/src/components/workbench/JobOutput.vue`
- `frontend/src/ws/client.ts`（事件类型/接口/dispatch）
- `frontend/src/components/workbench/TaskDrawer.vue`（后台任务区/打开输出）
- `frontend/src/components/workbench/ToolCallCard.vue`（若结果含 job_id，提供入口；可最小）
- `frontend/tests/h3b-job-store.spec.ts`、必要的组件测试
- 报告 `doc/电子规划/ag/report/H3B-F-报告.md`

## 禁止修改

- 后端、契约、数据库、`.env`
- 不改 TaskStore 的任务状态语义；Job 不塞进 TaskStore
- 不新增 Settings 页/路由（除非现有入口完全不可达，先写决策请求）

## 契约

- `GET /api/v1/jobs?task_id=&state=&limit=&cursor=`
- `GET /api/v1/jobs/{job_id}`
- `GET /api/v1/jobs/{job_id}/output?stream=&cursor=&max_bytes=`
- `POST /api/v1/jobs/{job_id}/cancel`
- 公共 DTO 字段见 `contracts/openapi/java-api.yaml`；不出现内部字段。
- WS `job_status`/`job_output_available` 见 `contracts/ws/events.md` §5.12/5.13。

## 实现要求

1. `api/job.ts`：手写类型与 API；错误遵循现有 http 封装；取消返回 `{job_id,state,confirmed}`。
2. `stores/job.ts`：
   - `jobs` map + `byTask` 索引 + `activeJobIds`；
   - `fetchJobs(taskId)`、`refreshJob(jobId)`；
   - 单飞轮询：`setTimeout` 链，in-flight 防重，退避（1s→2s→4s→8s 上限），页面 `visibilitychange` 暂停/恢复，终态停止；
   - 输出：每 job/stream 保存 `text/cursor/eof/truncated/pendingSeq`；收到 WS 提示或轮询到 running 时拉取；按 cursor 追加，检测缺口（响应 `next_cursor` 与预期不一致）时重载该流；E2E 停止；
   - WS：`job_status` upsert；`job_output_available` 按 `seq` 去重并触发拉取；
   - 取消：`idle→requesting→cancel_requested→cancelled/cancel_failed`；`confirmed=false` 不得显示"已安全停止"；
   - `dispose()` 清理 timer/监听。
3. `JobOutput.vue`：stdout/stderr 页签、自动滚动开关、truncated/eof 标记、手动刷新；长文本虚拟化可省略但不得卡死。
4. `TaskDrawer.vue`：任务详情新增"后台任务"区，按 `task_id` 拉取；状态徽标/字节数/取消；点击打开 JobOutput。
5. 工具卡若结果 `data.job_id`，提供"查看后台任务"入口（最小）。
6. 测试：
   - store：单飞、退避、visibility 暂停、终态停止、WS seq 去重、游标缺口重载、取消状态机；
   - 组件：至少 JobOutput 渲染/切换流；
   - `npm run type-check`、`type-check:tests`、`test:run` 全绿。
7. 不打印 token/路径；输出只来自 API。

## 报告

改动、原始测试输出、未实测（真实浏览器/真实 Job 由 Gate）、回滚方式。