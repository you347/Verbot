# WB-3c · 事件投影与只读查询（canonical event read side）

- 依赖：WB-3b 已合入（当前 HEAD `94c4155`，代码等同 `043d1ef`）；W-D3/WB-3a 已签；`task_events` canonical 列可用。
- 现状（现采）：`EventStore` 已能写 canonical 事件；`EventExportService.exportTask/exportSession` 已存在但只写 `Writer`（JSONL），**没有 Controller、分页游标、归属校验**；前端只能靠 WS 与任务详情，无法按 seq 回放。
- 定位：把“能写的事件日志”变成“可查询/可回放/可导出”的证据底座；**不改写侧、不新增 WS、不改 Python**。

## 1. 目标 / 非目标

### 目标

1. 新增两个只读查询端点（OpenAPI additive）：
   - `GET /api/v1/tasks/{task_id}/events`
   - `GET /api/v1/sessions/{session_id}/events`
2. 游标分页：`after` + `limit` + 可选 `types`；响应带 `events[]` 与 `next_cursor`；顺序稳定、无重复、无漏页。
3. 只返回 canonical 行：`schema_version >= 1 AND stream_seq IS NOT NULL`；legacy 行不进入 API/分页。
4. 归属校验：只能读当前用户自己的 task/session；不存在/越权统一 404，避免泄露存在性。
5. 导出：保留 `EventExportService` 的 JSONL 导出，字段/顺序与 API 对拍，供 `product_eval` 离线消费；不新增 Python 直读 MySQL。
6. 不改 `task_events` schema/索引；如果查询性能必须加索引，停手报主控走 DB 批准。

### 非目标

- 不做前端 UI（WB-5）；不新增 WS 事件/游标；不改事件类型/registry。
- 不做跨 stream 的全序合并；不把事件日志变成第二状态机。
- 不做写入/回填/投影修复；不暴露正文全文（payload 只含引用/摘要）。
- 不新增依赖；不做实时订阅/长轮询。

## 2. API 语义（OpenAPI additive，非 L1 真源）

### 2.1 列表

```http
GET /api/v1/tasks/{task_id}/events?after=<cursor>&limit=100&types=tool_call_started,permission_decided
GET /api/v1/sessions/{session_id}/events?after=<cursor>&limit=100&types=...
Authorization: Bearer <JWT>
```

- `after`：上一页 `next_cursor` 原样回传；空表示从头。
- `limit`：默认 100，范围 1..500；越界 400。
- `types`：逗号分隔的已登记事件类型；未登记类型 400；空/缺省=全部。
- **任务端点按 `task_id = ?` 过滤**（canonical 行）。注意 stream 由 Java 推导：有 session 时正常落在 `session:{session_id}`，legacy 无 session 才落 `task:{task_id}`；**不要假设任务事件一定在 task 流**。
- 会话端点按 `session_id = ?` 过滤（正常对应 `stream:{session_id}`）。
- 一个任务的事件通常在同一 session 流内，`stream_seq` 单调；若历史/legacy 导致跨 stream，跨 stream 的“时间线合并”由消费方按 `occurred_at` 展示，**不作为审计顺序**；API 只保证单 stream 的 `stream_seq` 单调。

### 2.2 响应

```json
{
  "events": [
    {
      "event_id": "evt-<32hex>",
      "stream_id": "task:123",
      "seq": 42,
      "type": "tool_call_started",
      "actor": "python",
      "task_id": 123,
      "session_id": "s-...",
      "run_id": "uuid",
      "agent_id": 7,
      "correlation_id": "tool-call-...",
      "occurred_at": "2026-11-22T12:00:00.000Z",
      "payload": {"step_order": 3, "tool": "file_write", "tool_call_id": "call-1"}
    }
  ],
  "next_cursor": "<opaque-cursor>"
}
```

- `next_cursor=null` 表示无更多；cursor 至少包含 `(stream_id, seq)`，不要假设 stream 前缀固定为 task。
- `payload` 原样嵌套（解析失败时降级为字符串，不丢事件），受 WB-3 的 ≤16KB/敏感度约束。
- 空结果 `200 {"events":[],"next_cursor":null}`。

### 2.3 游标

- 建议编码为不透明字符串（如 `base64(stream_id + ":" + seq)`）；服务端解码后校验 stream 属于查询结果集，非法/伪造 400。
- 查询条件：在查询过滤（task_id/session_id）内，按 `(stream_id, stream_seq)` 排序，取 `stream_seq > after_seq`（同一 stream）；多 stream 时以 `(stream_id, seq)` 元组推进；`limit+1` 探测下一页。
- 不允许同一页内重复 `event_id`；重试同一 cursor 必须返回同一窗口（无写侧并发改变历史时）。

### 2.4 导出

- `EventExportService.exportTask/exportSession` 保留；可新增一个内部 CLI/命令入口（如 Java 侧 runner），由主控/评测调用。
- JSONL 字段与 API 响应一致：`task_id/session_id/stream_id/seq/type/schema_version/event_id/actor/run_id/correlation_id/occurred_at/created_at/payload`。
- 导出排序与 API 一致：统一 `(stream_id, stream_seq, id)`；现有 `exportTask` 若只按 `stream_seq` 排序，本卡修正排序（不改字段/语义）。
- 不新增 HTTP 导出端点；如产品确需，另立小卡并做权限/审计。

## 3. 可写白名单

- `backend-java/src/main/java/com/verbot/event/**`（新增 query service/controller/DTO；复用现有 `JdbcTemplate`/鉴权组件）
- `backend-java/src/test/java/com/verbot/event/**`
- `contracts/openapi/java-api.yaml`（**仅 additive 两个 GET 路径与响应模型**；不改已有 schema/WS/事件 registry）
- `doc/电子规划/ag/report/WB-3c-报告.md`
- **不改** `database/**`、`contracts/events/**`、`contracts/ws/**`、`ai-python/**`、`frontend/**`、任务/权限/通知语义。

## 4. 验收

| # | 判据 | 证据 |
|---|---|---|
| V-1 | 只返回 canonical 行；legacy（schema_version=0）不出现 | DB 夹 legacy + API 输出 |
| V-2 | 游标分页无重复/无漏页；同 cursor 重试稳定；limit 边界；覆盖 session 流与 legacy task 流 | 单测 + 原始输出 |
| V-3 | 只能读自己的 task/session；越权/不存在 404，不泄露内容 | 鉴权测试 |
| V-4 | `types`/`limit`/`after` 非法输入 400；空结果 200 | 单测 |
| V-5 | JSONL 导出与 API 字段/顺序对拍一致 | 导出文件 + 查询输出 |
| V-6 | 零 DB/WS/Python/前端改动；OpenAPI 仅 additive | `git status` + 白名单 diff |

## 5. 停手

- 需要改 `task_events` 索引/schema（含新增列）→ 停，贴查询计划与影响面。
- 需要跨 stream 全序/新 WS 事件/长轮询 → 停，交 AG-ARCH。
- 需要写入业务表/回填/投影修复 → 停（事件日志不是第二状态机）。
- 现有 Controller 无法做用户归属校验 → 停，贴接口与鉴权缺口。
- 需要新增依赖/新服务 → 停。

## 6. 交付

- 代码 + 测试 + `doc/电子规划/ag/report/WB-3c-报告.md`：端点示例、游标语义、鉴权证据、原始测试输出、`git status --short`、白名单 diff、未实测项。**不 commit**。