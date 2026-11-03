# P4-G · 回调回传 id + 预算口径核对（AG-JAVA-CB）

- 依据：`P4落地设计.md` §3（T48 后续波次）；问题清单 P0-4、P1-3；先例 `java-api.yaml` 的
  `/callback/memories`（2026-10-29 由 `ApiResponse<Void>` 改为 `ApiResponse<Long>`）
- 仓库：`c:\Users\Lenovo\Desktop\Verbot`
- 现状：`/callback/messages`、`/callback/reports` 均返回 `ApiResponse`（无 data）→ Python 拿不到
  `agent_messages.id` / `work_reports.id`，`agent_message` / `report_ready` 两个事件无法发射
- 可写路径：`backend-java/src/main/java/com/verbot/callback/**`、
  `backend-java/src/test/java/com/verbot/callback/**`、
  `contracts/openapi/java-api.yaml`（**仅** `callback/messages` 与 `callback/reports` 两处 200 响应）、
  `doc/电子规划/p4/report/P4-G-报告.md`
- 禁止：`task/**`（除只读核对）、`ai-python/**`、`frontend/**`、`database/**`、
  `contracts/**` 的其它段落、`common/**`（鉴权与异常处理不动）
- 交付物：`doc/电子规划/p4/report/P4-G-报告.md`

## 动作

1. `/callback/messages` 返回新建（或幂等命中）的 `agent_messages.id`；`/callback/reports` 返回
   `work_reports.id`。Java 侧 `CallbackService` 返回值由 `void` 改 `Long`，Controller 包成
   `ApiResponse<Long>`（**照 `callbackMemory` 的既有写法，不新造风格**）。
2. 契约同步两处 200 响应：用 `allOf: [ApiResponse, {properties: {data: integer(int64)}}]`，
   并在 description 写明「幂等分支返回首次落库的 id」。
3. 幂等分支必须返回**首次**落库的 id（不是 null、不是第二次插入的 id）。既有
   `request_id` 去重逻辑不改语义，只补返回值。
4. **预算口径核对（只诊断，先不改逻辑）**：
   - 取一个真实任务，比较 `GET /tasks/{id}` 的 `tokens_used` 与 `SELECT SUM(total_tokens) FROM llm_usage WHERE task_id=?`；
   - 复现「Java `status=done` + 助手消息称已达预算上限」这一现象：能复现 → 给出根因（哪一层算漏/算多），
     写进报告并**只修**明确的 bug；不能复现 → 判定为历史数据或已修复，**不要改代码**，在报告写明证据。
5. `mvn test` 全绿；新增用例覆盖：正常返回 id、幂等重复投递返回同一 id、id 为 null 时的容错。

## 验收（贴原始输出）

1. `mvn test` = 全绿（基线 159 + 新增），0 failures / 0 errors。
2. 真机 curl（带 `X-Internal-Key`）：
   - `POST /api/v1/callback/messages` → `{"code":200,...,"data":<id>}`；
   - 同一 `request_id` 再投一次 → **同一个 id**；
   - `POST /api/v1/callback/reports` → 同上。
3. `java-api.yaml` 校验：无悬空 `$ref`、无重复 `operationId`（可用既有校验脚本或 python yaml 解析）。
4. 预算结论附 SQL 与任务 id，**不写"应该"、只写实测**。

## 上报

- 需要改表结构（例如 `work_reports` 缺幂等键）→ 停，上报（属 L1 + DB 变更）。
- 发现 `request_id` 幂等分支实际未生效 → 停，上报（可能影响全部回调）。
- 预算结论与 `doc/前端重构/report/02-报告.md` §六-3 的描述冲突 → 停，把两份证据一起上报，不自行择一。
