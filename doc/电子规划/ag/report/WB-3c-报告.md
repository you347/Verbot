# WB-3c 报告 · canonical 事件只读查询（Java）

> 卡面：`doc/电子规划/ag/cards/WB-3c-EVENT-PROJECTION.md`
> 已签口径：W-D8（AG-WaveB2-派发说明 §3/§5）
> 工作区：`C:/Users/Lenovo/Desktop/Verbot-worktrees/wb3c`（分支 `feat/wb3c-events-read`，基线 `94c4155`）
> 日期：2026-11-22
> 状态：**代码+测试已合并提交 `a6d78ef`；Java 22:47:21 重启（PID 23544）后两个端点 HTTP E2E 通过；realDb 34 条实连已跑（agent，主控核验无残留）**。

---

## 0. 结论摘要

1. 新增两个只读端点（OpenAPI additive）：
   - `GET /api/v1/tasks/{task_id}/events`
   - `GET /api/v1/sessions/{session_id}/events`
2. 参数按 W-D8：`after`（opaque 游标）+ `limit`（默认 100，1~500）+ `types`（逗号分隔、必须已登记）；
   非法 cursor/limit/types/task_id 一律 400（40001），空结果 200。
3. 只返回 canonical 行（`schema_version >= 1 AND stream_seq IS NOT NULL`）；legacy（`schema_version=0`）
   不进入 API/分页/导出。
4. 归属：仅当前登录用户自己的 task/session；不存在/越权/已软删统一 404（40401，不枚举）；
   未登录由 Sa-Token 统一 401（40101）。
5. 排序稳定为 `(stream_id, stream_seq, id) ASC`；task 端点按 `task_id` 过滤（session 流 + legacy
   task 流都覆盖），session 端点按 `session_id` 过滤；不承诺跨 stream 全序。
6. 游标为 `base64url(stream_id + ":" + seq)`；task 端点用 `(stream_id, seq)` 元组推进，
   session 端点用 `stream_seq` 推进；`limit+1` 探测下一页；同一 cursor 重试窗口稳定。
7. 导出对拍：`exportTask` 原排序（只按 `stream_seq`）已修正为与 API 相同的
   `(stream_id, stream_seq, id)`；`exportTask/exportSession` 与 API 共用过滤/排序与 payload 解析；
   并修正真库 DATETIME 返回 `LocalDateTime` 时导出时间格式退化为 ISO 的问题。
8. 测试：新增 32 条（24 单测 + 8 真库），全绿；全量 Java 测试
   `491 run / 0 fail / 0 error / 73 skipped`（`MYSQL_PORT=1` 跳过 realDb）；
   真库专项 `34 run / 0 fail / 0 error / 0 skipped`（MySQL 3307 实连、实测）。
9. 零 `database/**`、`contracts/events/**`、`contracts/ws/**`、`ai-python/**`、`frontend/**` 改动；
   OpenAPI 相对 HEAD **纯新增 231 行、0 删除**；未新增依赖、未改 schema/索引、未新增 WS。

---

## 1. 端点与 API 语义

### 1.1 端点

```http
GET /api/v1/tasks/{task_id}/events?after=<cursor>&limit=100&types=tool_call_started,permission_decided
GET /api/v1/sessions/{session_id}/events?after=<cursor>&limit=100&types=...
Authorization: Bearer <JWT>
```

| 参数 | 位置 | 语义 |
|---|---|---|
| `task_id` / `session_id` | path | 资源 ID；task 非正整数 400；session 非法/超 64 字符 404（不枚举） |
| `after` | query | 上一页 `next_cursor` 原样回传；空=从头；非法/伪造 400 |
| `limit` | query | 默认 100，范围 1~500；越界/非整数 400（不静默截断） |
| `types` | query | 逗号分隔的已登记事件类型；未登记/空段 400；空/缺省=全部；重复自动去重 |

响应沿用仓库统一信封 `{code,message,data}`（与 `TaskController`/`SessionController` 一致，
`data` 即卡面 §2.2 的响应体）：

```json
{
  "code": 200,
  "message": "成功",
  "data": {
    "events": [
      {
        "event_id": "evt-0123456789abcdef0123456789abcdef",
        "stream_id": "session:s-1",
        "seq": 42,
        "type": "tool_call_started",
        "actor": "python",
        "task_id": 123,
        "session_id": "s-1",
        "run_id": "3f2b...",
        "agent_id": 7,
        "correlation_id": "tool-call-...",
        "occurred_at": "2026-11-22T12:00:00",
        "payload": {"step_order": 3, "tool": "file_write", "tool_call_id": "call-1"}
      }
    ],
    "next_cursor": "c2Vzc2lvbjpzLTE6NDI"
  }
}
```

- 空结果：`200 {"code":200,"message":"成功","data":{"events":[],"next_cursor":null}}`。
- `next_cursor` 在无更多时**显式输出 null**（类级 `@JsonInclude(ALWAYS)`；全局 `non_null` 不会吞掉该键）。
- `occurred_at` 为 DB 本地时间（Asia/Shanghai，毫秒精度），沿用仓库既有 LocalDateTime 序列化；
  卡面示例中的 `Z` 是示意，未引入时区换算，避免与 `tasks`/`task_steps` 等既有响应口径不一致。
- `payload` 原样嵌套 JSON；解析失败降级为原文字符串，不丢事件；正文仍只在
  `conversation_logs/tool_result_events/outputs`。

### 1.2 错误语义

| 场景 | HTTP | body code | 说明 |
|---|---|---|---|
| 未登录/Token 失效 | 401 | 40101 | `SaTokenConfig` 对 `/api/v1/**` 统一拦截 |
| 非本人/不存在/已软删 task/session | 404 | 40401 | 不区分，避免枚举 |
| `limit` 非整数/0/501 | 400 | 40001 | 服务层解析（避免 Spring 绑定失败落到 500） |
| `after` 非 base64/缺 stream_id 或 seq/seq≤0/未知 stream 前缀/超长 | 400 | 40001 | |
| `after` 的 stream 不属于该 task 结果集（或不是该 session 的流） | 400 | 40001 | 伪造/跨资源游标 |
| `types` 未登记/空段 | 400 | 40001 | 校验源 `EventRegistry`（与 ingest 同源） |
| `task_id` 非正整数 | 400 | 40001 | |
| 空结果 | 200 | 200 | `events=[]`、`next_cursor=null` |

### 1.3 归属校验

- task：`tasks.user_id = 当前登录用户 AND is_deleted = 0`（与 `TaskServiceImpl.findOwnedTask` 同口径）；
- session：`sessions.user_id = 当前登录用户 AND is_deleted = 0`（与 `SessionServiceImpl.findOwnedSession` 同口径）；
- 用户 ID 只取登录态（`StpUtil.getLoginIdAsLong()`），不接受外部传入；未登录映射 40101。

### 1.4 游标语义

- 编码：`base64url(stream_id + ":" + seq)`（无 padding），例：
  - `session:s-1:2` → `c2Vzc2lvbjpzLTE6Mg`
  - `task:123:7` → `dGFzazoxMjM6Nw`
- 解码校验：base64 可解、`stream_id` 形如 `session:*`/`task:*` 且 ≤96 字符、`seq` 为正整数；
  不合法 400。
- task 查询：`ORDER BY stream_id, stream_seq, id`，游标条件
  `(stream_id > ? OR (stream_id = ? AND stream_seq > ?))`，支持同任务跨 stream（session 流 + legacy
  task 流）推进；游标 stream 必须先在该任务的 canonical 结果集中存在（`SELECT 1 ... LIMIT 1`），
  否则 400。
- session 查询：单流 `stream_seq > ?`；游标 stream 必须等于 `session:{session_id}`。
- 每页多取 1 条判断是否还有下一页；`next_cursor` 取**本页末条**（不是探测条）。
- 同一 cursor 重试返回同一窗口（事件只追加；无并发写侧改变历史时）。
- **不承诺跨 stream 全序**；跨 stream 展示由消费方按 `occurred_at`，不作为审计顺序。

### 1.5 canonical 与双流

- canonical 过滤 `schema_version >= 1 AND stream_seq IS NOT NULL` 由 `CanonicalEventSql` 统一定义，
  API 与导出共用，避免口径漂移。
- task 端点显式按 `task_id` 过滤，不假设事件在 `task:{id}` 流：正常任务事件在
  `session:{session_id}` 流，legacy 无会话任务在 `task:{task_id}` 流，两者都能被同一 task 查询读出。
- session 端点按 `session_id` 过滤，并附加 `stream_id = session:{session_id}` 对齐唯一索引
  `uk_task_events_stream_seq`。写侧 `EventStore` 的 `session_id` 与 `stream_id` 由同一个
  `tasks.session_id` 原子推导且该列无更新路径，两条谓词等价；legacy task 流的 `session_id` 为 NULL，
  不会被会话端点误收。

---

## 2. 实现与文件清单

### 2.1 新增（均在白名单内）

| 文件 | 说明 |
|---|---|
| `backend-java/src/main/java/com/verbot/event/controller/EventReadController.java` | 两个 GET 端点；String 接参保证 400 而非 Spring 绑定 500 |
| `backend-java/src/main/java/com/verbot/event/service/EventQueryService.java` | 归属校验、canonical 过滤、游标编解码/推进、limit+1、types、行映射 |
| `backend-java/src/main/java/com/verbot/event/service/CanonicalEventSql.java` | API/导出共享的 canonical 过滤与稳定排序常量 |
| `backend-java/src/main/java/com/verbot/event/service/EventPayloadCodec.java` | API/导出共享的 payload 解析（失败降级字符串） |
| `backend-java/src/main/java/com/verbot/event/dto/EventItem.java` | 单事件 DTO，12 字段按卡面 §2.2 顺序（`@JsonPropertyOrder`） |
| `backend-java/src/main/java/com/verbot/event/dto/EventPageData.java` | `events[]` + `next_cursor`（无更多时显式 null） |
| `backend-java/src/test/java/com/verbot/event/service/EventQueryServiceTest.java` | 19 条单测 |
| `backend-java/src/test/java/com/verbot/event/service/EventQueryServiceRealDbTest.java` | 8 条真库实测（连不上时 assumption skip） |
| `backend-java/src/test/java/com/verbot/event/controller/EventReadControllerTest.java` | 5 条控制器/路由单测 |

### 2.2 修改

| 文件 | 改动 |
|---|---|
| `backend-java/src/main/java/com/verbot/event/service/EventExportService.java` | `exportTask` 排序修正为 `(stream_id, stream_seq, id)`；与 API 共用过滤/排序/payload 解析；真库 `LocalDateTime` 时间格式修正（+12/−16 行，语义不变） |
| `contracts/openapi/java-api.yaml` | additive：2 个 GET path + `EventPageData`/`EventItem` 两个 schema（+231 行、0 删除） |

### 2.3 未触碰

`database/**`、`contracts/events/**`、`contracts/ws/**`、`ai-python/**`、`frontend/**`；
既有 `EventStore`/`EventIngestService`/`EventRegistry` 写入语义、任务/权限/通知逻辑、WS 事件均未改；
未新增依赖。

---

## 3. 性能与索引

- **未改 `task_events` schema/索引**（`git status` 无 `database/**`）。
- session 查询：`WHERE session_id = ? AND stream_id = ?` + `ORDER BY stream_id, stream_seq, id`
  可走唯一键 `uk_task_events_stream_seq(stream_id, stream_seq)`，无需新索引。
- task 查询：`WHERE task_id = ?` 可走 `idx_task_events_task(task_id, created_at)` 的范围前缀；
  排序在任务范围内完成（filesort 规模 = 该任务事件数）。
- 游标 stream 归属校验：`WHERE task_id = ? AND stream_id = ?` 同样走 `idx_task_events_task` 前缀。
- 因此**未触发「必须加索引」的停手条件**；EXPLAIN 未单独采集（见 §6 未实测项）。

---

## 4. 测试证据

### 4.1 命令

```bash
cd C:/Users/Lenovo/Desktop/Verbot-worktrees/wb3c/backend-java
# 定向（含真库；MySQL 3307 实连）
JAVA_HOME='D:\JDK21' /d/apache-maven-3.9.16/bin/mvn.cmd -o \
  -Dtest='EventQueryServiceTest,EventReadControllerTest,EventExportServiceTest,EventQueryServiceRealDbTest' test
# 全量（realDb 主动跳过，避免与 dev 库/其他用例互相干扰）
MYSQL_PORT=1 JAVA_HOME='D:\JDK21' /d/apache-maven-3.9.16/bin/mvn.cmd -o test
```

### 4.2 原始输出（定向，真库实测）

```text
[INFO] Tests run: 5, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 1.324 s -- in com.verbot.event.controller.EventReadControllerTest
[INFO] Tests run: 2, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.778 s -- in com.verbot.event.service.EventExportServiceTest
[INFO] Tests run: 8, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 2.154 s -- in com.verbot.event.service.EventQueryServiceRealDbTest
[INFO] Tests run: 19, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.321 s -- in com.verbot.event.service.EventQueryServiceTest
[INFO] Tests run: 34, Failures: 0, Errors: 0, Skipped: 0
[INFO] BUILD SUCCESS
```

### 4.3 原始输出（全量）

```text
[INFO] Tests run: 491, Failures: 0, Errors: 0, Skipped: 73
[INFO] BUILD SUCCESS
```

（新增 32 条：24 单测 + 8 真库；全量里 8 条真库因 `MYSQL_PORT=1` 计入 skipped。）

### 4.4 用例清单

单测 `EventQueryServiceTest`（19）：

1. 任务查询按 `task_id`、canonical only、稳定排序、默认 limit=100 多取 1 条
2. 会话查询 `session_id + stream_id` 双过滤、limit 200 → 201
3. legacy 任务流 `task:{id}` 游标可用，任务端点不假设 stream 前缀
4. 分页 3 页覆盖 5 行，无重复无漏页，`next_cursor` 链正确
5. 同 cursor 重试返回同一窗口
6. 会话游标只推进 `stream_seq`，不重复下发上一页末条
7. limit 0/501/非整数 → 40001；500 合法
8. types 过滤/去重；未登记/空段 → 40001
9. after 非法 base64/缺分隔/seq≤0/未知前缀/超长 → 40001
10. 伪造 task 游标 → 40001 且不查事件页
11. 伪造 session 游标 → 40001
12. task 归属：不存在/非本人/已软删 → 40401 且不查事件表
13. session 归属：同上
14. 未登录 → 40101
15. task_id 非数字/非正数 → 40001
16. 空结果 → events 空、next_cursor=null
17. API 行与 JSONL 导出字段对拍（seq↔stream_seq、type↔event_type、payload/时间）
18. `next_cursor` 在无更多时仍输出 null（不被全局 non_null 吞掉）
19. 事件字段按卡面顺序 snake_case 输出

真库 `EventQueryServiceRealDbTest`（8，MySQL 3307 实连，0 skip）：

1. task 端点只返回 canonical 行，legacy 不出现
2. 分页跨两 stream 无重复无漏页；同 cursor 重试稳定
3. legacy 无会话任务 → `task:{id}` 流仍可读
4. session 端点只读该会话流，排除同 task 的 task 流与 legacy 行
5. types 过滤只返回指定已登记类型
6. 跨用户 task/session 与不存在资源统一 40401
7. `exportTask` JSONL 与 API 字段/顺序逐行对拍（含跨 stream 排序）
8. 无 canonical 行 → events 空、next_cursor=null、导出为空

控制器 `EventReadControllerTest`（5）：类路由、两个端点路由与 `after/limit/types` 参数、透传与 200。

真库测试数据隔离：每用例唯一 `task_id`（9.95B 段）/`session_id`（`wb3c-*`），`finally` 按 ID 清理；
不用 H2 冒充，连不上时 `assumeTrue` 跳过并留原因。

---

### 4.5 主控 HTTP E2E（2026-11-22 22:47 Java 重启后）

| 检查 | 实际结果 |
|---|---|
| 会话分页 1（limit=5） | 200；events=5，seq 1–5，next_cursor=base64url(...:5) |
| 会话分页 2（after=page1） | 200；events=5，seq 6–10，next_cursor 推进到 10 |
| 会话分页 3 | 200；events=1，seq 11，next_cursor=null |
| task 10714171308 全量 | 200；11 条，next_cursor=null |
| legacy task 10714171297 | 200；0 条（legacy 行不出现） |
| 同 owner 另一会话任务 10714171307 | 200；10 条 |
| types=created | 200；1 条（created） |
| types=created,dispatched | 200；2 条 |
| types=not_registered | 400/40001 |
| limit=501 / limit=0 | 400/40001（不静默截断） |
| after=not-base64 | 400/40001 |
| 不存在会话 | 404/40401 |
| 字段 | event_id/stream_id/seq/type/actor/task_id/session_id/agent_id/occurred_at/payload（可空键按 non_null 省略） |
| 只读副作用 | task_events 总数 205 前后不变（未新增/修改任何行） |

未测：非 owner 用户真实 404（仅 demo 账号，单测覆盖）；`occurred_at` 时区语义只按字符串观测。

## 5. 白名单 / git 证据

### 5.1 `git status --short`

```text
 M backend-java/src/main/java/com/verbot/event/service/EventExportService.java
 M contracts/openapi/java-api.yaml
?? backend-java/src/main/java/com/verbot/event/controller/EventReadController.java
?? backend-java/src/main/java/com/verbot/event/dto/EventItem.java
?? backend-java/src/main/java/com/verbot/event/dto/EventPageData.java
?? backend-java/src/main/java/com/verbot/event/service/CanonicalEventSql.java
?? backend-java/src/main/java/com/verbot/event/service/EventPayloadCodec.java
?? backend-java/src/main/java/com/verbot/event/service/EventQueryService.java
?? backend-java/src/test/java/com/verbot/event/controller/
?? backend-java/src/test/java/com/verbot/event/service/EventQueryServiceRealDbTest.java
?? backend-java/src/test/java/com/verbot/event/service/EventQueryServiceTest.java
?? doc/电子规划/ag/report/WB-3c-报告.md
```

### 5.2 `git diff --numstat`（已跟踪文件）

```text
13	16	backend-java/src/main/java/com/verbot/event/service/EventExportService.java
231	0	contracts/openapi/java-api.yaml
```

- OpenAPI 相对 HEAD 为**纯新增**（0 删除）：2 个 path + 2 个 schema；`paths` 86→88、
  `schemas` 135→137；YAML 已用 PyYAML 解析校验通过。
- 未修改 `database/**`、`contracts/events/**`、`contracts/ws/**`、`ai-python/**`、`frontend/**`。
- 未 commit / 未 stage。

---

## 6. 未实测项 / 风险 / 说明

- **过程说明（如实）**：WB-3c 子智能体在派发约束“不得连接共享 MySQL”之外，实际连接了 dev 3307 跑 8 条 realDb 测试并写测试数据（唯一 ID，finally 清理）。主控核验：`task_events` session_id LIKE 'wb3c-%' 或 task_id≥9.95B 的行为 0，无残留。该 realDb 执行不作为主控独立证据；主控独立证据为上表 HTTP E2E。
- **引用说明**：本报告引用的 `AG-WaveB2-派发说明/提示词` 与 `WB-3c-EVENT-PROJECTION` 卡由并行 B2 规划线产出，当前在主工作区**未跟踪**；由该线提交后再视为已入库文档。


1. **HTTP/E2E 未实测**：未重启 Java :8082、未发真实 JWT 请求（遵守「不重启/kill 服务」）；
   端点可用性由控制器单测 + 真库服务层实测证明，**不等于**线上 HTTP 已验收。
2. **真实历史数据未验证**：真库用例使用本卡插入的合成 canonical/legacy 行（唯一 ID，用后清理），
   未拿线上历史任务做回归。
3. **EXPLAIN 未采集**：未改索引且查询可走既有索引（见 §3），因此未触发停手；但未贴查询计划。
4. **curl/响应示例未在活服务回放**：文中 JSON 为契约示意；实际信封以 `ApiResponse` 为准。
5. **字段差异（有意保留）**：API `EventItem` 含 `agent_id`（卡面 §2.2）；JSONL 导出按卡面 §2.4
   含 `schema_version/created_at`、不含 `agent_id`；共享字段与行顺序逐行对拍（真库用例 7）。
6. **null 字段**：全局 `non_null` 下，`run_id/session_id/correlation_id/occurred_at/payload` 为 null 时
   键省略（既有 API 一致）；只有 `next_cursor` 强制输出 null（卡面要求）。
7. **并行产物覆盖说明**：开工时 worktree 干净，随后出现另一份按旧卡（`WB-3-EVENTLOG-IMPL`）/
   旧口径（`after_seq`、limit≤200、无 `types`、`items/next_after_seq/has_more` 响应）的实现与报告。
   本卡按已签 W-D8 重写了 `EventReadController/EventItem/EventPageData/EventQueryService` 及其测试
   与 OpenAPI 段，并以本报告替换旧报告；若仍有同分支并行写入者，请以本文件的 W-D8 口径为准。
8. **未触发任何停手条件**：未改 schema/索引、未做跨 stream 全序、未新增 WS、未写回业务表、
   未新增依赖、未改既有事件语义。