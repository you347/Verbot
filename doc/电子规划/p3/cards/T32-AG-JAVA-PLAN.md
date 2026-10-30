# 任务卡 · T32 · 计划步骤可编辑（AG-JAVA-PLAN）

- 任务编号：P3-W2-D（对应 `P3落地设计.md` T32）
- 角色：**AG-JAVA-PLAN**（只做 Java）
- 仓库根：`c:\Users\Lenovo\Desktop\Verbot`
- 可写路径：**仅 `backend-java/**`**
- 交付物：`doc/电子规划/p3/report/T32-报告.md`

## 一、现状（开工前复核）

| 事实 | 证据 |
| --- | --- |
| 计划已落库、详情已返回 | `tasks.plan_steps` / `TaskDetail.planSteps` / `CallbackTaskPlanRequest` 均已存在 |
| `modifiedSteps` 是死字段 | `TaskConfirmRequest.java` 里是 `List<Object>`，`TaskServiceImpl.confirm()` 完全不读它 |
| 编辑入口缺失 | `TaskController` 没有 `PUT /tasks/{task_id}/plan-steps`（前端调用会 404） |
| 契约已冻结 | `contracts/openapi/java-api.yaml` 的 `PUT /tasks/{task_id}/plan-steps`（L1401 起）与 `TaskPlanStep` |
| 前端已就绪 | `PlanReviewDialog.vue` 已调用 PUT plan-steps 与 `confirm.modified_steps`，当前因后端 404 显示「尚未开放」 |

## 二、输入

1. `doc/电子规划/p3/P3落地设计.md` §4.2（三条行为约束：仅 planning、允许增删改、不拖拽重排）。
2. `contracts/openapi/java-api.yaml`：`PUT /tasks/{task_id}/plan-steps`、`TaskPlanStep`、`TaskConfirmRequest.modified_steps`。
3. `backend-java` 现有 `TaskServiceImpl.confirm()` / `TaskController` / `TaskConfirmRequest`。
4. `contracts/**` **只读**，本卡不改契约。

## 三、动作

1. `TaskConfirmRequest.modifiedSteps` 改为 `List<TaskPlanStep>`（可加 `@Valid`），保持字段名 `modified_steps`。
2. 新增一个**共用**服务方法 `updatePlanSteps(userId, taskId, List<TaskPlanStep>)`：
   - `findOwnedTask` 做归属校验（不存在 40401、越权 40301）；
   - **仅 `planning` 可改**，其余状态返回 HTTP 409；
   - 校验：非空、描述非空且不超契约上限；数组顺序即执行顺序，`order` 重排为 `1..N`；
   - 整体覆盖 `tasks.plan_steps`（JSON 序列化），**不新增第二份计划存储**；
   - 返回落库后的步骤。
3. `TaskController` 新增 `PUT /api/v1/tasks/{task_id}/plan-steps`，请求体 `{steps:[...]}`，
   响应 `{task_id, plan_steps}`（字段按契约）。
4. `confirm()`：
   - `modifiedSteps != null` → 先调用同一个 `updatePlanSteps()`，再走既有确认/取消逻辑；
   - `modifiedSteps == null` → **行为与改动前完全一致**（不得回归）；
   - `confirmed=false` 时若带 `modifiedSteps`，按参数错误处理（40001），不静默丢弃。
5. **409 的实现口径**：契约要求 HTTP 409，但冻结的 `ResultCode` 没有「任务状态冲突」码。
   - 不要新增业务码（`ResultCode` 已冻结）；
   - 新增一个专用异常（如 `PlanStateConflictException`），在 `GlobalExceptionHandler` 里映射为
     **HTTP 409 + body code 40001 + 可读 message**（「任务不在 planning 状态，计划已锁定」）；
   - 在报告里把这个契约/码表缺口写清楚。
6. 单测（服务层 + 控制器层）：
   - 正常保存（重排 order、整体替换）；
   - 非 planning → 409；任务不存在 → 404；越权 → 403；
   - 空数组 / 空描述 → 40001；
   - confirm 带 modified_steps 生效；不带时行为不变。

## 四、禁止

- 不改 `contracts/**`、`frontend/**`、`ai-python/**`、`database/**`。
- 不新增计划存储、不把 `plan_steps` 与 `task_steps` 强行 1:1。
- 不改变 `confirm()` 在 `modified_steps == null` 时的既有行为。
- 不碰 memory 模块（T31 的领地）与 Outputs。
- 不伪造成功、不在 409 时落库。

## 五、验收（贴原始输出）

```powershell
# 基线（先停 8082，避免 target/ 互相覆盖）
$old = Get-Content .\.run\java.pid; taskkill /PID $old /T /F
cd backend-java
mvn -q test
```

- 基线 141 例 0 failed（T31 报告口径）；新增后不回退。
- 测完用 `.\scripts\stack.ps1 start`（Docker 已在跑，会跳过已监听端口）拉起 Java。
- 真机闭环（demo / VerbotDemo2026!，agent_id=1）：
  1. `POST /api/v1/tasks`（command_mode=plan）创建任务，等到 `planning`；
  2. `PUT /tasks/{id}/plan-steps` 改描述/增删步骤 → 200，返回 order 已重排；
  3. `GET /tasks/{id}` 确认 `plan_steps` 已变；
  4. `POST /tasks/{id}/confirm` 带 `modified_steps` → 200，详情中的计划为修改后版本；
  5. 任务进入 executing 后再 `PUT plan-steps` → **HTTP 409**；
  6. 不带 `modified_steps` 的 confirm 回归验证一次。
- 贴 `mvn test` 汇总、6 条 curl 的状态码与响应、数据库 `tasks.plan_steps` 的采样。

## 六、风险

| 风险 | 说明 |
| --- | --- |
| 状态流转口径 | 确认弹窗出现时任务可能是 `waiting_input`；先读实际流转，状态校验只作用于「带 modified_steps 的写入」，不改无 modified 的确认路径 |
| 409 码表缺口 | 按 §3.5 实现并上报，不要擅自扩 `ResultCode` |
| JSON 序列化 | 沿用现有 `TaskPlanStep` record 与 Jackson 配置，不引入第二套 DTO |
