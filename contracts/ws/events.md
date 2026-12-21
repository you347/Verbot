# WebSocket 事件契约（events.md）

> **唯一真源**：本文件是 Verbot 系统 WebSocket 事件的唯一定义来源（Single Source of Truth）。
> 前端（Vue）、Python（FastAPI）两侧实现必须与本文件一致；与其它文档冲突时，以本文件为准。
>
> **来源依据**
> - 《通信协议设计.docx》第三章「WebSocket 协议」（3.1 连接建立 / 3.2 消息格式 / 3.3 消息类型定义）
> - 《API接口文档.docx》第十三章「WebSocket 事件定义」事件速查表
> - 《架构决策记录.md》D3（WebSocket 端点归属）、D2 / R3（Java 直连 Redis 取状态）、D5（命名规范）

---

## 1. 端点与归属（硬约束）

| 项目 | 内容 |
|---|---|
| WebSocket **服务** | **唯一**：Python（FastAPI，端口 8000）。**Java 侧不提供任何 WebSocket 端点**；SpringBoot（端口 8082）只提供 HTTP REST |
| 端点 1 · 状态推送 | `ws://localhost:8000/ws/agent_status?ticket={ticket}`（V2-A6 起；旧 `?token={JWT}` 默认拒绝，见 §2） |
| 端点 2 · 流式音频（**P2 新增**；#2 起改票据） | `ws://localhost:8000/ws/voice_stream?ticket={ticket}` |
| 说明 | Java 与前端之间、Java 与 Python 之间全部走 HTTP REST |

> 依据《架构决策记录》**D3**：「WebSocket 端点只保留 Python 8000 一个，Java 不提供 WS。」
> 该决策的**本意是「只有 Python 提供 WS 服务，Java 不提供」**；经 **D42**（ADR v1.8）澄清为
> **「WS 服务唯一（Python:8000），其下可挂多个端点」**。
> 因此本节由「端点**只有一个**」修订为「**WS 服务只有一个，端点现有两个**」。
> **Java 侧仍不提供任何 WS 端点**，D3 的硬约束未被放宽。
>
> 端点 2 `ws/voice_stream` 的引入依据 **D31**（流式音频 WS 端点从 P1 移入 P2）。
> 路径段一律 snake_case（D5 / R11）。
>
> **本节修订记录**：2026-10-14（v1.8），由 `AG-ARCH` 批准，同步 ADR D42。

---

## 2. 连接与鉴权

> **V2-A6（2026-11-28，传输鉴权）**：`ws/agent_status` 不再把用户 JWT 放进 URL。
> 前端连接/重连前先调用 Java owner-only `POST /api/v1/ws-ticket`（需用户 JWT）换取
> **短期一次性 ticket**，WS URL 只带 `?ticket={ticket}`。用户 JWT 仍用于 HTTP
> `Authorization: Bearer`，不进入 WS URL。

| 项目 | 说明 |
|---|---|
| 连接 URL | `ws://localhost:8000/ws/agent_status?ticket={ticket}` |
| 鉴权方式 | `ticket` 通过**查询参数**传入。ticket 由 Java 用共享 `JWT_SECRET` 签发的 HS256 JWT，claims 含 `scope=ws`、`user_id`、`jti`、`iat`、`exp`（≤60s）与可选 `origin`；Python 验签 + 校验 scope/exp/时长/Origin 后，用 Redis `SET NX EX` **原子消费 `jti`**，同一 ticket 只能成功建立一次连接 |
| ticket 获取 | `POST /api/v1/ws-ticket`（owner-only，需用户 JWT）；响应 `{ ticket, expires_in }`；未登录 40101。Java 不把 ticket 写入日志 |
| 一次性与 TTL | ticket 有效期 **≤60 秒**（服务端硬钳制）；过期/重放/伪造/换用户/换 Origin → 1008。失败原因不向客户端区分细节 |
| 旧 `token` 迁移 | `?token={JWT}` **默认拒绝**（Python `WS_ALLOW_JWT_QUERY=false`）；仅当部署显式设置 `WS_ALLOW_JWT_QUERY=true`（前端构建期对应 `VITE_WS_ALLOW_JWT_QUERY=true`）时临时放行，属**迁移窗口降级**，不是常规路径 |
| 身份校验时机 | **连接建立前，Java 侧已完成用户身份校验并签发 ticket**；Python 侧信任 ticket 中的 `user_id`，仅校验 ticket 有效性，不重复做登录鉴权 |
| Origin 校验 | FastAPI **最先**校验 `Origin` 头，防止跨站 WebSocket 劫持（CSWSH）；ticket 不替代 Origin；ticket 绑定 Origin 时两者必须一致 |
| 日志 | 应用日志只记 `user_id`/结果/原因类别，不打印 ticket/JWT/完整 query |
| 心跳 | 30 秒，服务端发送 ping，客户端需回复 pong |
| 断线重连 | 指数退避：1s → 2s → 4s → 8s → 16s → 30s（最大），最多重试 10 次；**每次重连重新取 ticket**（不复用） |

> 依据《通信协议设计.docx》3.1 与第七章通信安全设计（WebSocket 劫持防护：Origin 头校验 + JWT Token 验证）；
> V2-A6 卡 `doc/电子规划/ag/cards/V2-A6-WS-TICKET-PRIVACY.md` §4.1/§4.2（ticket 替代 URL JWT，Origin 保持最先）。
> **安全修复 #2（2026-12-21）**：`ws/voice_stream` 改用**独立语音短票**——前端连接/重连前
> 调用 Java owner-only `POST /api/v1/voice-ticket`（响应同 `{ ticket, expires_in }`），
> ticket 的 `scope=voice_stream`（与 `ws` 不可互换），TTL ≤60s、可选 Origin 绑定、一次性 jti；
> URL 不再携带长期用户 JWT。旧 `?token={JWT}` 默认拒绝，仅 `VOICE_STREAM_ALLOW_JWT_QUERY=true`
> 迁移开关临时放行（并要求 JWT 含未过期 `exp` + Java 登录态回查通过）。

---

## 3. 消息通用格式

所有 WebSocket 消息使用 JSON 文本帧，统一包含 `type` 字段标识消息类型，`timestamp` 为 ISO 8601 时间，业务数据统一放在 `data` 中。

```json
{
  "type": "<事件名>",
  "timestamp": "2026-09-13T10:30:00.000Z",
  "data": { }
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `type` | String | 是 | 事件名（snake_case），取值见第 4 节事件总表 |
| `timestamp` | String | 是 | ISO 8601，格式 `yyyy-MM-ddTHH:mm:ss.SSSZ` |
| `data` | Object | 是 | 事件负载，字段名一律 snake_case |

> 命名规范：本文件所有 JSON 字段均使用 snake_case，与《API接口文档》命名规范及《架构决策记录》D5 保持一致。Java 类内部字段保持 camelCase，由 Jackson 全局映射（`spring.jackson.property-naming-strategy: SNAKE_CASE`）输出为 snake_case。

> **V2-A3 追加（additive，2026-11-28）**：`ws/agent_status` 的业务事件信封在旧三字段之外**可选**携带
> `event_id / seq / stream_id / run_id / task_id`（见 §8）。旧消费者可忽略；旧 Python 不发送时
> 前端按「无新字段的旧消息」处理。**`type/timestamp/data` 语义与 data 字段集合均未改动**；
> 心跳 `ping/pong` 控制帧仍只用旧三字段。`ws/voice_stream` 端点（§5.7）不适用本节扩展。

---

## 4. 事件总表

| # | 事件名（`type`） | 方向 | 触发时机 | 关键字段 |
|---|---|---|---|---|
| 1 | `agent_status` | Python → Vue | Agent 状态发生变更时 | `agent_id`, `agent_name`, `status`, `task_id`, `message` |
| 2 | `task_progress` | Python → Vue | 任务执行步骤/进度更新时 | `task_id`, `agent_id`, `step_order`, `total_steps`, `progress`, `step_description`, `tool_used`, `step_type`, `parent_step_id`, `tags` |
| 3 | `conversation_message` | Python → Vue | Agent 产生新的对话消息时 | `session_id`, `task_id`, `agent_id`, `role`, `content`, `metadata` |
| 4 | `notification` | Python → Vue | 系统通知（错误/完成/需输入等）时 | `notification_type`, `agent_id`, `agent_name`, `title`, `content`, `priority` |
| 5 | `plan_review` | Python → Vue | plan 模式下 Agent 生成执行计划，需用户确认时 | `task_id`, `agent_id`, `steps[]`, `plan_hash`, `plan_version` |
| 6 | `tts_request` | Python → Vue（可选） | Agent 主动要求前端播报时（如状态变为 `waiting_input` / `error` / `done`） | `agent_id`, `text`, `session_id`, `scene`（见 5.6） |
| 7 | `asr_partial` | Python → Vue | **流式音频端点** `ws/voice_stream` 产生增量识别文本时（P2 新增） | `session_id`, `text`, `seq`（见 5.7） |
| 8 | `asr_final` | Python → Vue | 一句话结束（silero-VAD 断句或前端 `commit`）时（P2 新增） | `session_id`, `text`, `is_fallback`（见 5.7） |
| 9 | `asr_error` | Python → Vue | 流式识别失败时（P2 新增） | `session_id`, `code`, `message`（见 5.7） |
| 10 | `agent_message` | Python → Vue | 多 Agent 通信中心产生/转发一条消息时（**M1 新增**） | `message_id`, `from`, `to`, `message_type`, `task_id`, `status`（见 5.8） |
| 11 | `report_ready` | Python → Vue | 业务 Agent 提交结构化工作报告后（**M1 新增**） | `report_id`, `agent_id`, `task_id`（见 5.9） |
| 12 | `tool_permission_request` | Python → Vue | 高风险工具（`shell_exec` / `code_exec`）执行前需用户许可时（2026-10-24 新增） | `request_id`, `task_id`, `agent_id`, `tool`, `args`, `workspace_path`, `risk`, `expires_in`, `reason`（见 5.10） |
| 13 | `plan_updated` | Python → Vue | 计划被修改/重规划后（edit/revise），刷新待确认计划（**R-02 新增**） | `task_id`, `agent_id`, `steps[]`, `plan_hash`, `plan_version`, `instruction?`（见 5.11） |
| 14 | `job_status` | Python → Vue | 后台 Harness Job 状态变更时（**H3A-C 新增**） | `job_id`, `task_id`, `state`, `exit_code?`, `error_code?`, `stdout_bytes`, `stderr_bytes`（见 5.12） |
| 15 | `job_output_available` | Python → Vue | Job 输出有新字节可读时（仅提示，非正文；**H3A-C 新增**） | `job_id`, `stream`, `offset`, `length`, `seq`, `final`（见 5.13） |
| 16 | `task_status` | Python → Vue | **契约预留：3A 不发；3B 接线**（H3A-C 登记） | 字段待 3B 冻结（见 5.14） |
| 17 | `assistant_delta` | Python → Vue | LLM 流式输出产生增量文本 / 收敛时（**流式输出新增**） | `task_id`, `agent_id`, `session_id`, `message_id`, `delta`, `done`, `discard`（见 5.15） |

> 事件 1-5 的完整字段定义来自《通信协议设计.docx》3.3；事件 6 `tts_request` 来自《API接口文档.docx》第十三章事件速查表（方向 `Python->Vue(可选)`，前端处理为「前端播放语音」），源文档原未给出其 payload 字段明细，已于 §5.6 按 ADR D31 与实际实现正式定义。
> 事件 **7-9 为 P2 新增**（依据 D31 / D42），仅出现在 `ws/voice_stream` 端点上，**不在** `ws/agent_status` 端点出现——两个端点的消息类型互不混用。
> 事件 **10-11 为 M1 新增**（依据 `doc/电子规划/p2/M1_最小闭环任务书.md` M1-D / M1-F 与 M1-G0），仅出现在 `ws/agent_status` 端点上，**不在** `ws/voice_stream` 端点出现。既有 6 类事件（1-6）字段未做任何改动。
> 事件 **13 `plan_updated` 为 R-02 新增**（2026-11-27，additive，见 5.11）；事件 5 `plan_review` 同时追加可选 `plan_hash`/`plan_version`，旧 Python 不发送时前端按旧计划处理。
> 事件 **14-16 为 H3A-C 新增**（Harness Job Phase 1 前半，2026-11-28，additive，见 5.12-5.14）：
> `job_status` / `job_output_available` 由 Python 唯一发出（D3 不变），字段只含短元数据，
> **不含输出正文、命令原文、宿主路径、容器名、worker/fencing/租约**；`task_status` 仅登记预留，
> **3A 一律不发**，3B 接线时再冻结字段。事件 1-13 的字段与语义未做任何改动。

---

## 5. 逐条事件定义

### 5.1 `agent_status` — Agent 状态变更

触发时机：Agent 运行时状态（idle / running / waiting_input / error / done）发生变更，实时推送前端更新状态面板。

```json
{
  "type": "agent_status",
  "timestamp": "2026-09-13T10:30:00.000Z",
  "data": {
    "agent_id": 1,
    "agent_name": "百炼助手",
    "status": "running",
    "task_id": 42,
    "message": "正在执行文件搜索..."
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `agent_id` | Long | Agent ID |
| `agent_name` | String | Agent 名称 |
| `status` | String | 状态枚举：`idle` / `running` / `waiting_input` / `error` / `done` |
| `task_id` | Long | 当前任务 ID（`idle` 时为 `null`） |
| `message` | String | 状态描述信息（显示在 UI 上） |

> **PET-19 扩展字段（2026-11-17，PET-19）**：`data` 另可携带**可选** `metadata` 对象，当前仅含
> `pet_state`（取值 `success` / `fail` / `idle`，与前端 `PetState` 词表一致）。
> 仅在这三种状态迁移时出现：任务成功（`status="done"`）、任务告警（`status="error"`；
> `PetState` 词表没有 `alert`，设计口径的「告警」即既有 `fail`）、Agent 就绪（`status="idle"`）。
> 其余 `agent_status`（`running` / `waiting_input` / 取消收口等）**不带**该字段。
> 本节只做追加说明：**信封 `{type,timestamp,data}` 与既有 5 个必填字段均未改动**，
> `ai-python/app/schemas/ws_events.py` 的必填字段结构零改动（`metadata` 由 orchestrator 在发送前追加）。
> 消费方：`frontend/src/composables/usePetTaskState.ts`。依据：PET-19 任务卡。

---

### 5.2 `task_progress` — 任务进度更新

触发时机：任务执行过程中步骤推进或进度变化时推送，用于驱动前端进度条（如 planning 阶段、执行中 50% → 100%）。

```json
{
  "type": "task_progress",
  "timestamp": "2026-09-13T10:30:05.000Z",
  "data": {
    "task_id": 42,
    "agent_id": 1,
    "step_order": 2,
    "total_steps": 5,
    "progress": 40,
    "step_description": "正在搜索指定路径下的文件...",
    "tool_used": "file_search",
    "step_type": "search",
    "parent_step_id": null,
    "tags": [{"icon": "ts", "label": "router.ts"}]
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | Long | 任务 ID |
| `agent_id` | Long | 执行 Agent ID |
| `step_order` | Integer | 当前步骤序号 |
| `total_steps` | Integer | 总步骤数 |
| `progress` | Integer | 进度百分比，0-100 |
| `step_description` | String | 当前步骤描述 |
| `tool_used` | String | 使用的工具名 |
| `step_type` | String | 步骤类型：`search`/`action`/`subaction`/`deadend`/`running`/`finish`（P2.7；缺省 `action`） |
| `parent_step_id` | Long | 父步骤 ID（分层/嵌套；P2.7，可为 `null`） |
| `tags` | Array | 步骤标签（文件/来源，元素 `{icon,label,color?}`；P2.7，可为 `null`） |

---

### 5.3 `conversation_message` — 实时对话消息

触发时机：Agent 产生新的对话消息（含工具调用等）时推送，前端在对话详情页追加消息气泡。

```json
{
  "type": "conversation_message",
  "timestamp": "2026-09-13T10:30:10.000Z",
  "data": {
    "session_id": "uuid-xxx",
    "task_id": 42,
    "agent_id": 1,
    "role": "assistant",
    "content": "我已找到3个匹配的文件，正在读取内容...",
    "metadata": {
      "tool_name": "file_read",
      "latency_ms": 1200
    }
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `session_id` | String | 会话 ID（P4.5）；前端按它过滤当前聊天与侧栏刷新 |
| `task_id` | Long | 任务 ID |
| `agent_id` | Long | Agent ID |
| `role` | String | 消息角色（如 `user` / `assistant` / `tool`） |
| `content` | String | 消息正文 |
| `metadata` | Object | 附加元数据，可选；示例含 `tool_name`（工具名）、`latency_ms`（耗时毫秒） |

> **PET-14 扩展字段（2026-11-16，Wave 4 Lane A）**：`metadata` 另可携带三个**可选**扩展字段
> `mode`（当前仅 `"chitchat"`）、`emotion`（取值白名单固定 6 个：`neutral` / `happy` / `excited` / `sad` / `worried` / `shy`，
> 未匹配一律 `neutral`）、`emotion_source`（`"rule"` = 后端规则分类；`"frontend_fallback"` 只可能出现在前端本地记账，**不会**经本事件下发）。
> 仅 `role == "assistant"` 且意图为闲聊时携带；**非闲聊消息不带 `emotion` 字段**（不是带 `neutral`）。
> 本节只是补白名单说明：**事件总表（§4）、字段必填性与信封 `{type,timestamp,data}` 均未改动**，
> `ai-python/app/schemas/ws_events.py` 的字段结构亦零改动。依据：`doc/电子规划/p4/cards/PET-14-EMOTION.md` 动作 2。

> **SE 扩展字段（2026-11-20，SE-0 契约冻结 / ADR D58）**：`metadata` 另可携带以下**可选**扩展字段，
> 仅特定 role/场景携带；**非 clarify / 非 steer / 非作废消息不带这些字段**（不是带默认值）：
> - `clarify`（Object，仅 `role == "assistant"` 且 evaluator 判定需澄清时）：
>   `{cardId:String, round:Int, slots:Array, questions:Array(≤3), resumeToken:String, allowOther:Bool(恒 true), defaultIfSkipped:Object, status:String("awaiting_input"|"resolved"|"superseded"|"expired"), assumptionNote:String?}`；
>   `questions` 元素结构 `{slot, question, options[], allowOther:true, defaultIfSkipped}`。前端见 `metadata.clarify` 渲染澄清卡（SE-6F）。
> - `steered`(Bool) / `queueId`(String) / `atStep`(Int)（仅 `role == "user"` 且运行中插话注入时；SE-7）。
> - `steer_pending`(Bool) / `reason`(String)（可选，仅 `role == "assistant"` 临界区延迟时；首选前端派生 pending，后端显式信号为可选 additive）。
> - `supersededBy`(Object `{newTaskId, newRound}`)（可选，作废提示；superseded 主判据是 `tasks.status`（cancelled/retrying/mandate-revoked）派生，本字段仅补充标记，**不新增 run_superseded 事件**）。
>
> 本节只是补白名单说明：**事件总表（§4）、字段必填性与信封 `{type,timestamp,data}` 均未改动**，
> `ai-python/app/schemas/ws_events.py` 的字段结构亦零改动。依据：`doc/电子规划/se/cards/SE-0-CONTRACT.md` 动作 1/2、ADR D58（`doc/架构决策记录.md` §16.8）。

---

### 5.4 `notification` — 系统通知

触发时机：Agent 报错、任务完成、需要用户输入等需要提醒用户的事件，前端消息中心未读 +1。

```json
{
  "type": "notification",
  "timestamp": "2026-09-13T10:30:15.000Z",
  "data": {
    "notification_type": "agent_error",
    "agent_id": 1,
    "agent_name": "百炼助手",
    "title": "Agent遇到错误",
    "content": "Agent在执行文件搜索时遇到权限不足错误",
    "priority": "high"
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `notification_type` | String | 通知类型（如 `agent_error`、`task_done`） |
| `agent_id` | Long | 关联 Agent ID |
| `agent_name` | String | 关联 Agent 名称 |
| `title` | String | 通知标题 |
| `content` | String | 通知正文 |
| `priority` | String | 优先级（如 `high` / `normal` / `low`） |

---

### 5.5 `plan_review` — 计划审核（plan 模式）

触发时机：plan 模式下 Agent 生成执行计划后推送，前端弹出计划确认界面。用户确认或修改后，通过 HTTP `POST /api/v1/tasks/{taskId}/confirm`（Java）提交。

```json
{
  "type": "plan_review",
  "timestamp": "2026-09-13T10:30:00.000Z",
  "data": {
    "task_id": 42,
    "agent_id": 1,
    "plan_hash": "9f2c...64位小写hex",
    "plan_version": 1,
    "steps": [
      {"order": 1, "description": "搜索Desktop目录下的PDF文件", "tool": "file_search"},
      {"order": 2, "description": "读取每个PDF的内容", "tool": "file_read"},
      {"order": 3, "description": "汇总信息生成报告", "tool": "code_exec"}
    ]
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | Long | 任务 ID |
| `agent_id` | Long | Agent ID |
| `steps` | Array | 计划步骤数组 |
| `steps[].order` | Integer | 步骤序号（从 1 开始） |
| `steps[].description` | String | 步骤描述 |
| `steps[].tool` | String | 该步骤使用的工具名 |
| `plan_hash` | String | **R-02 additive（可选）**：计划规范化 SHA-256（小写 hex）。旧 Python 不发送；前端确认时原样回传 `expected_plan_hash` |
| `plan_version` | Integer | **R-02 additive（可选）**：计划版本（每次生成/编辑 +1，与 hash 同源） |

> **R-02 契约冻结（additive，2026-11-27）**：`plan_hash` / `plan_version` 为可选扩展字段；
> 旧 Python 不发送时前端按「无 hash 的旧计划」处理（确认不携带 `expected_plan_hash`，
> 服务端对无 hash 的旧任务跳过校验）。
>
> **hash 口径（四方一致：OpenAPI/Pydantic/Java/TS）**：
> `plan_hash = sha256(UTF-8(JSON.stringify(steps)))`，小写 hex；
> `steps` 形如 `[{"order":1,"description":"...","tool":"..."}]`，键按 order/description/tool
> 顺序、无多余空白、不转义非 ASCII；`tool` 缺失按 `none`，`order` 重排为 1..N。
> 只改 `plan_steps` 不改 `plan_hash/plan_version` 视为协议违规（「内容变了 hash 没变」漏洞）。
>
> 补充流程：前端收到 `plan_review` 后展示计划列表；用户 approve / edit / reject 后通过 HTTP
> `POST /api/v1/tasks/{taskId}/confirm` 提交（`decision` + `expected_plan_hash`，
> 由 Java 转发至 Python `POST /api/v1/tasks/{task_id}/plan-decision`）。
> 陈旧 hash → HTTP 409 + `reason_code=plan_stale`，前端提示「计划已更新，请重新确认」。

### 5.6 `tts_request` — TTS 播报请求（可选）

触发时机：Agent 主动要求前端播报时（事件速查表中标注为「可选」；前端处理方式为「前端播放语音」），例如 Agent 状态变为 `waiting_input` / `error` / `done` 时的语音提示（《P1落地设计.md》§6.1）。

语义边界（依据 ADR D31）：本事件用于 **Agent 主动要求前端播报** 的场景，**不替代** HTTP `POST /api/v1/voice/tts` —— 后者才是「前端主动合成音频」的入口（D31）。前端收到本事件后，自行调用 `POST /api/v1/voice/tts` 合成并播放音频。二者语义不同，不可互相替代。

```json
{
  "type": "tts_request",
  "timestamp": "2026-09-13T10:30:00.000Z",
  "data": {
    "agent_id": 1,
    "text": "搜索完成",
    "session_id": "uuid-xxx",
    "scene": "done"
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `agent_id` | Long | 关联 Agent ID（与 `agent_status` / `notification` 同族约定一致） |
| `text` | String | 待播报文本（前端收到后调 `POST /api/v1/voice/tts` 合成并播放） |
| `session_id` | String | 播报会话 ID（P4.5 起使用真实会话 ID，不再随机生成） |
| `scene` | String | 播报场景：`error` / `waiting_input` / `done` / `status_change`（**保留值，当前不发射**）；前端按 `user_settings.tts_scenes[scene]` 过滤，缺省不阻断 |

> **正式定义说明（2026-10-05，2026-11-03 扩 scene）**：`tts_request` 原冻结为 `agent_id` + `text` + `session_id` 三字段；P4.5/T44-R1 追加 `scene`（`error` / `waiting_input` / `done` / `status_change`），用于前端按 `user_settings.tts_scenes` 过滤。`session_id` 改为真实会话 ID。后续若需继续扩展，在 `data` 内追加字段并同步本表、`ws_events.py` 与 `frontend/src/ws/client.ts`。
>
> **`status_change` 为保留值（2026-11-03 登记）**：Python 当前不发射该场景——状态变化已被 `error` / `waiting_input` / `done` 三类覆盖，额外发射会导致同一事件两次发声。前端因此**不得**把它渲染成可配置开关；若将来确需播报，先定义"哪些状态迁移值得开口"并同步本表、`ws_events.py`、`frontend/src/api/auth.ts`。

---

### 5.7 `asr_partial` / `asr_final` / `asr_error` — 流式语音识别（**P2 新增**）

> **所属端点**：`ws://localhost:8000/ws/voice_stream?ticket={ticket}`（**不是** `ws/agent_status`；ticket 由 `POST /api/v1/voice-ticket` 签发）。
> 引入依据：ADR **D31**（流式音频 WS 端点从 P1 移入 P2）、**D42**（WS 端点澄清）；
> 落地任务见 `doc/电子规划/p2/P2落地设计.md` §3.3 与 T23。

#### 5.7.1 上行（Vue → Python）

| 帧类型 | 内容 | 说明 |
|---|---|---|
| 二进制帧 | PCM 音频分片 | `pcm_16bit_16khz_mono`（与 P1 音频参数一致，D26）；**边录边传** |
| 文本帧 | `{"type":"commit"}` | 要求立即结束当前句并出终稿（push-to-talk 松键时发送；VAD 开启时由 VAD 自动触发） |
| 文本帧 | `{"type":"close"}` | 主动结束本次流式会话 |

#### 5.7.2 下行（Python → Vue）

事件 7 · `asr_partial`（增量文本）

```json
{
  "type": "asr_partial",
  "timestamp": "2026-10-14T10:30:00.000Z",
  "data": { "session_id": "uuid-xxx", "text": "你好今天", "seq": 3 }
}
```

事件 8 · `asr_final`（终稿）

```json
{
  "type": "asr_final",
  "timestamp": "2026-10-14T10:30:02.000Z",
  "data": { "session_id": "uuid-xxx", "text": "你好，今天天气怎么样？", "is_fallback": false }
}
```

事件 9 · `asr_error`（失败）

```json
{
  "type": "asr_error",
  "timestamp": "2026-10-14T10:30:03.000Z",
  "data": { "session_id": "uuid-xxx", "code": 50001, "message": "上游语音服务不可用" }
}
```

| data 字段 | 类型 | 适用事件 | 说明 |
|---|---|---|---|
| `session_id` | String | 全部 | 本次流式会话 ID，由前端在连接建立时生成或由服务端下发 |
| `text` | String | `asr_partial` / `asr_final` | 识别文本。`asr_partial` 为增量文本（按 `seq` 顺序拼接），`asr_final` 为该句终稿 |
| `seq` | Integer | `asr_partial` | 分片序号，从 1 递增；前端据此丢弃乱序包 |
| `is_fallback` | Boolean | `asr_final` | 是否走了本地兜底通道（与 `POST /api/v1/voice/asr` 的 `is_fallback` 语义一致） |
| `code` / `message` | Integer / String | `asr_error` | 复用 P1 冻结错误码表，**不得新增码值**（`P1落地设计.md` §9.1） |

#### 5.7.3 语义边界（不得混用）

1. 本组事件**只**在 `ws/voice_stream` 上出现；若在 `ws/agent_status` 上收到，视为协议违规。
2. 流式链路**不替代** `POST /api/v1/voice/asr`（整段上传，D31）：整段形态仍是 push-to-talk 的兜底路径。
3. 鉴权与 `ws/agent_status` **同一套** JWT 校验（含签名与 `exp`）；失败按 §2 拒绝握手。
4. VAD（silero-VAD）只影响**何时**触发 `commit`，不改变本组事件的字段定义。

> **本节为 P2 新增，2026-10-14 由 `AG-ARCH` 冻结**。实现前不得改动字段名；
> 如需扩展（如 `audio_format`），在 `data` 内追加字段并同步本表与 `app/schemas/ws_events.py`。

---

### 5.8 `agent_message` — 多 Agent 通信审计（**M1 新增**）

> **所属端点**：`ws://localhost:8000/ws/agent_status?token={JWT}`（**不是** `ws/voice_stream`）。
> 引入依据：M1-D 通信中心（`doc/电子规划/p2/M1_最小闭环任务书.md` M1-D 与 【G0 增量设计】C 节）。
> 本事件仅承载「某条 Agent 间通信已产生/转发/落库」的通知语义，**不替代** HTTP `GET /api/v1/messages` 的审计查询。

触发时机：通信中心（Hub）产生并转发一条 Agent 间消息、且完成落库（表 `agent_messages`）后推送，用于工作台实时展示通信流。

```json
{
  "type": "agent_message",
  "timestamp": "2026-10-14T10:30:00.000Z",
  "data": {
    "message_id": 1001,
    "from": 1,
    "to": 2,
    "message_type": "info_request",
    "task_id": 42,
    "status": "forwarded"
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `message_id` | Long | 通信消息 ID（表 `agent_messages.id`） |
| `from` | Long | 发送方 Agent ID |
| `to` | Long | 接收方 Agent ID |
| `message_type` | String | 消息类型（如 `info_request` / `info_response`） |
| `task_id` | Long | 关联任务 ID |
| `status` | String | 通信状态（如 `forwarded` / `approved` / `rejected` / `reused`） |

> **字段冻结（M1-G0）**：本事件 payload 冻结为上表 6 字段最小集；如需扩展，在 `data` 内追加字段并同步本表与 `app/schemas/ws_events.py`。

---

### 5.9 `report_ready` — 结构化工作报告就绪（**M1 新增**）

> **所属端点**：`ws://localhost:8000/ws/agent_status?token={JWT}`（**不是** `ws/voice_stream`）。
> 引入依据：M1-F 结构化工作报告与管理者汇总（`doc/电子规划/p2/M1_最小闭环任务书.md` M1-F 与 【G0 增量设计】C 节）。
> 本事件仅通知「某 Agent 已提交结构化报告」，报告正文由 HTTP 侧读取（表 `work_reports`）。

触发时机：业务 Agent 完成任务并提交结构化工作报告、且完成落库（表 `work_reports`）后推送，管理者据此触发汇总。

```json
{
  "type": "report_ready",
  "timestamp": "2026-10-14T10:30:05.000Z",
  "data": {
    "report_id": 501,
    "agent_id": 2,
    "task_id": 42
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `report_id` | Long | 工作报告 ID（表 `work_reports.id`） |
| `agent_id` | Long | 产出报告的 Agent ID |
| `task_id` | Long | 关联任务 ID |

> **字段冻结（M1-G0）**：本事件 payload 冻结为 `report_id` + `agent_id` + `task_id` 三字段最小集；如需扩展，在 `data` 内追加字段并同步本表与 `app/schemas/ws_events.py`。

---

### 5.10 `tool_permission_request` — 操作许可（高风险工具）

触发时机：ReAct 循环即将执行 `shell_exec` / `code_exec` 时。这两个工具能在用户本机执行任意命令，
**执行前必须由用户点头**；Python 会挂起该工具调用，等待前端回执。

> **Kwey 写入扩展（2026-11-19）**：`kwey_write` / `kwey_append` / `kwey_create` 也使用本事件，
> `risk="write"`，`reason` 为「写入 Kwey 知识库（Kwey 侧可回滚）」口径；`shell_exec` /
> `code_exec` 仍为 `risk="exec"`。事件字段、回执语义与前端「允许一次 / 本任务内允许 / 拒绝」
> 面板均不变。

```json
{
  "type": "tool_permission_request",
  "timestamp": "2026-10-24T02:10:00.000Z",
  "data": {
    "request_id": "9f3a1c22b7d4",
    "task_id": 42,
    "agent_id": 1,
    "tool": "shell_exec",
    "args": { "command": "rm -rf ./build && npm run build", "cwd": "C:/ws" },
    "workspace_path": "C:/Users/demo/workspace",
    "risk": "exec",
    "expires_in": 120,
    "reason": "shell_exec 可在本机执行任意命令，执行前需要你确认",
    "run_id": "run-20261126-9f3a1c22",
    "args_hash": "6d1b0f7c2a5e8d3b4c9f0a1e2d3c4b5a69788796a5b4c3d2e1f001122334455",
    "policy_version": "mandate-pv-20261126-01",
    "step_order": 3,
    "tool_call_id": "call_a1b2c3d4",
    "expires_at": "2026-10-24T02:12:00.000Z"
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `request_id` | String | 本次许可请求 ID，回执时原样带回 |
| `task_id` / `agent_id` | Long | 归属 |
| `tool` | String | `shell_exec` / `code_exec` |
| `args` | Object | 工具入参（含命令原文，前端应完整展示） |
| `workspace_path` | String | 当前工作区 |
| `risk` | String | 风险级别，当前固定 `exec` |
| `expires_in` | Int | 等待秒数；**超时按拒绝处理**（无人值守时默认"不做"） |
| `reason` | String | 给用户看的说明 |
| `run_id` | String? | **V2-A1 additive**：本次运行实例 ID（`task_runs.run_id`）；回执复核时参与绑定 |
| `args_hash` | String? | **V2-A1 additive**：规范化参数 SHA-256（键排序 / UTF-8 / 64 位小写十六进制）；回执时 Python 复核，不符即拒绝执行 |
| `policy_version` | String? | **V2-A1 additive**：发起审批时的 Mandate 策略版本；回执时复核，不符即拒绝执行 |
| `step_order` | Int? | **V2-A1 additive**：对应任务步骤序号；前端工具卡审批徽标映射键（映射不到不影响弹窗队列） |
| `tool_call_id` | String? | **V2-A1 additive**：LLM tool_call_id；工具卡审批徽标优先映射键（步骤未带该字段时退化用 `step_order`） |
| `expires_at` | String? | **V2-A1 additive**：过期时间（ISO 8601，含时区偏移）；前端按每条请求各自倒计时，缺失时退化用 `expires_in` |

> **V2-A1 注册与绑定（additive）**：Python 在推送本事件**之前**先调用 Java
> `POST /api/v1/internal/tool-permissions`（X-Internal-Key）注册；注册失败不发「可批准」事件，
> 按 deny（`approval_unavailable`）处理并审计。前端回执经 Java 持久化后转发 Python，
> Python 复核 `tool + args_hash + policy_version + run_id`，任一不符即拒绝执行（不静默降级）。
> 旧客户端可忽略新增字段；旧 Python 不发新增字段时前端按 `expires_in` 计时。

**回执**：前端调用 `POST /api/v1/tasks/{task_id}/permission`，body
`{ "request_id": "...", "decision": "allow_once | allow_task | deny" }`。
`allow_task` 表示本任务内同类工具不再询问；授权不跨任务继承。

> 拒绝后该工具不执行，Python 会把「用户拒绝」作为工具结果回灌给模型并继续循环
> （模型应说明它为什么需要这个命令，而不是重试同一命令）。

---

### 5.11 `plan_updated` — 计划已更新（**R-02 新增**）

触发时机：计划在挂起确认期间被修改或重规划后（`decision=edit` 或自由文本转 `revise`），
Python 用同结构事件刷新前端待确认计划，**不新增任务状态**（任务仍为 `waiting_input`）。

```json
{
  "type": "plan_updated",
  "timestamp": "2026-11-27T10:30:00.000Z",
  "data": {
    "task_id": 42,
    "agent_id": 1,
    "plan_hash": "c41d...64位小写hex",
    "plan_version": 2,
    "steps": [
      {"order": 1, "description": "只读搜索 Desktop 目录下的 PDF", "tool": "file_search"},
      {"order": 2, "description": "读取每个 PDF 的内容", "tool": "file_read"}
    ],
    "instruction": "改成只读"
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` / `agent_id` | Long | 同 `plan_review` |
| `steps[]` | Array | 更新后的完整计划（结构同 5.5） |
| `plan_hash` / `plan_version` | String / Integer | 更新后的 hash 与版本（必须同源变化） |
| `instruction` | String | 可选：触发本次更新的用户意见（拒绝原因/修改说明） |

> 前端处理：用本事件整体替换本地待确认计划，并显示「计划已更新，请重新确认」提示；
> 旧客户端的未知事件按既有 `default` 分支忽略（向前兼容）。
> 拒绝计划仍走既有 `task_status` / semantic event（`cancelled`），**不新造 UI 状态**。

---

### 5.12 `job_status` — 后台 Job 状态变更（**H3A-C 新增**）

> **所属端点**：`ws://localhost:8000/ws/agent_status?ticket={ticket}`（**不是** `ws/voice_stream`）。
> **producer**：Python（唯一；Java 只写 canonical event，不发 WS）。3A 契约冻结，发送侧由 H3A-P2
> Job Manager 实现；在实现落地前本事件不出现。
> 依据：`R-Batch3A-规划.md` §3.4；`Agent-Harness-执行面设计.md` §10.2。

触发时机：`harness_jobs.state` 发生变更时（`queued → running → succeeded/failed/timed_out/cancelled/cancel_failed`，
以及 `cancel_requested`、`unknown`）。仅推送短元数据，**不推送输出正文**。

```json
{
  "type": "job_status",
  "timestamp": "2026-11-28T10:30:00.000Z",
  "data": {
    "job_id": "3f2b8c1e-9d4a-4c6e-8b7a-1f0e2d3c4b5a",
    "task_id": 42,
    "state": "running",
    "exit_code": null,
    "error_code": null,
    "stdout_bytes": 1234,
    "stderr_bytes": 0
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `job_id` | String | Job ID（UUID，36 字符；公共唯一身份） |
| `task_id` | Long | 归属任务 ID |
| `state` | String | Job 状态：`queued` / `running` / `cancel_requested` / `succeeded` / `failed` / `timed_out` / `cancelled` / `cancel_failed` / `unknown`（与 `harness_jobs.state` 同词表；终态不可回退） |
| `exit_code` | Integer? | 进程退出码；未取到/非进程退出为 `null` |
| `error_code` | String? | 失败分类码（≤64）；无错误为 `null` |
| `stdout_bytes` | Long | 已落盘 stdout 字节数（非正文） |
| `stderr_bytes` | Long | 已落盘 stderr 字节数（非正文） |

> **字段边界（硬约束）**：本事件**不得**携带 stdout/stderr 正文、命令原文、宿主/spool 路径、
> 容器名、`worker_id` / `fencing_token` / `lease_expires_at` 等内部字段。
> 前端收到后以 `GET /api/v1/jobs/{job_id}` 拉取权威状态与计数；断线恢复不以本事件为准。
> 本事件不改变 §3 信封格式（可选扩展见 §8）。

---

### 5.13 `job_output_available` — Job 输出可读提示（**H3A-C 新增**）

> **所属端点**：`ws://localhost:8000/ws/agent_status?ticket={ticket}`。
> **producer**：Python（唯一）。3A 契约冻结，发送侧由 H3A-P2 实现。
> **语义**：只是「有新字节」的提示，**不是输出内容**；HTTP 输出游标 API
> `GET /api/v1/jobs/{job_id}/output` 才是恢复/读取真源。

触发时机：Job 的 stdout/stderr reader 写入新批次（或流收口）后推送。

```json
{
  "type": "job_output_available",
  "timestamp": "2026-11-28T10:30:01.000Z",
  "data": {
    "job_id": "3f2b8c1e-9d4a-4c6e-8b7a-1f0e2d3c4b5a",
    "stream": "stdout",
    "offset": 0,
    "length": 4096,
    "seq": 7,
    "final": false
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `job_id` | String | Job ID（UUID） |
| `stream` | String | 输出流：`stdout` / `stderr`（两条流独立游标） |
| `offset` | Long | 本批新增字节的起始字节偏移（写入前位置） |
| `length` | Integer | 本批新增字节数（>0；不携带内容） |
| `seq` | Long | **进程内**同一 `job_id`+`stream` 单调递增（1,2,3…）；Python 重启可重置，不得跨进程比较 |
| `final` | Boolean | `true` = 该流已收口（Job 终态且 reader 结束），之后不会再有新字节 |

> **消费约定**：前端按 `(job_id, stream)` 记录本地 `cursor`，收到提示后调用输出 API 从
> `cursor` 续拉；`offset/length` 只用于判断是否有新数据，**不得**当作内容缓存。
> 缺提示/丢提示不影响正确性（轮询输出 API 即可恢复）。`seq` 乱序/重复按 §8.2 的进程内口径丢弃。
> 本事件不得携带输出正文、命令原文或宿主路径。

---

### 5.14 `task_status` — 任务状态（**契约预留，3A 不发；3B 接线**）

> **状态**：H3A-C 仅登记事件名占位；**3A 阶段 Python 一律不发送**，前端/消费者不得依赖其出现。
> 3B 接线时在本节冻结 `data` 字段（预期为任务收口/阶段提示的短元数据），届时同步
> `ai-python/app/schemas/ws_events.py` 与前端 dispatch，再解除「不发」约束。
> 在 3B 冻结前，任何实现不得发送本事件，也不得据此事件做状态收口。

| data 字段 | 类型 | 说明 |
|---|---|---|
| （待 3B 冻结） | — | 3A 无 payload；本行仅为占位 |

---

### 5.15 `assistant_delta` — LLM 流式输出增量（**additive**）

> **所属端点**：`ws://localhost:8000/ws/agent_status?ticket={ticket}`。
> **producer**：Python（唯一）。**语义**：把 LLM 的流式 token 增量实时推给前端，
> 前端按 `message_id` 拼接为一条临时 assistant 气泡；最终权威消息仍由
> `conversation_message`（落库后）覆盖，本事件不替代对话消息。

触发时机：编排器调用 LLM（流式），每收到一段增量文本时推送一帧；流结束时推送
`done=true` 的收尾帧。当该轮流式文本属于工具调用中间轮（最终不展示）时，收尾帧
携带 `discard=true`，前端丢弃对应临时气泡。

```json
{
  "type": "assistant_delta",
  "timestamp": "2026-12-15T10:30:00.000Z",
  "data": {
    "task_id": 42,
    "agent_id": 1,
    "session_id": "uuid-xxx",
    "message_id": "d-9f3a1c22b7d4",
    "delta": "我已找到",
    "done": false,
    "discard": false
  }
}
```

| data 字段 | 类型 | 说明 |
|---|---|---|
| `task_id` | Long | 任务 ID |
| `agent_id` | Long | Agent ID |
| `session_id` | String | 会话 ID（前端按它过滤当前聊天） |
| `message_id` | String | 本次回复的流式消息标识（同一次回复内稳定） |
| `delta` | String | 本帧新增文本（`done=true` 时可为空串） |
| `done` | Boolean | 是否结束本流 |
| `discard` | Boolean | 是否丢弃该临时消息（工具调用中间轮）；`done=true` 时有效 |

> **兼容性**：additive 事件；旧前端按未知事件忽略即可。事件同样携带 §8 的可选
> 信封字段（`event_id/seq/stream_id/...`），重连时可按 §8.4 `resume` 协议回放。

---

## 6. 断线重连与状态恢复

WebSocket 属于增量推送通道，断线期间的状态变更会丢失，因此重连后必须做一次全量状态拉取。

1. **重连策略**：Vue 前端采用指数退避重连，退避序列 `[1000, 2000, 4000, 8000, 16000, 30000]`（毫秒），最多重试 10 次。

   ```js
   const reconnectStrategy = {
     retries: 0,
     maxRetries: 10,
     delays: [1000, 2000, 4000, 8000, 16000, 30000],
     getNextDelay() {
       return this.delays[Math.min(this.retries, this.delays.length - 1)];
     },
     shouldRetry() { return this.retries < this.maxRetries; },
     reset() { this.retries = 0; }
   };
   ```

2. **全量状态恢复**：重连成功后，前端通过 HTTP `GET /api/v1/agents/status` 恢复最新全量状态，避免断线期间遗漏的状态更新。
   - 该接口由 **Java 直连 Redis** 提供（Java 读取键 `agent:status:{user_id}:{agent_id}`），**不经过 Python**（《架构决策记录》D2 / R3）。
   - Redis 中 Agent 心跳 TTL 约 30 秒，可保证秒级恢复最新状态。
3. **恢复后**继续接收 `agent_status` 等增量事件，以增量覆盖全量。

---

## 7. MQTT 与 WebSocket 的分工

| 通道 | 通信对象 | 阶段 | 说明 |
|---|---|---|---|
| WebSocket | Python(FastAPI) → Vue 前端 | 当前（P0 起） | Agent 实时状态、任务进度、消息通知推送，延迟目标 < 500ms |
| MQTT | Python ↔ ESP32 硬件终端 | **P5 阶段** | Agent 状态显示、TTS 音频、语音输入、LED 控制 |

> **MQTT 归 P5 硬件阶段**：P0-P3 不部署 Mosquitto，不启动 1883 / 9001 端口（《架构决策记录》D7）。MQTT 协议与 Topic 规划仅保留在 `contracts/mqtt/topics.md`，不参与当前开发。P0-P4 使用「电脑桌面语音助手」平替 ESP32（D13 / D14）。
---

## 8. 信封可判漏字段与 seq 语义（V2-A3 additive）

> 适用范围：`ws/agent_status` 端点的业务事件（§4 事件 1-6、10-12）。心跳 `ping/pong` 与
> `ws/voice_stream`（§5.7）不适用。本节只**追加**可选字段与消费语义，
> 不改变 §3 旧字段、§5 事件 data 字段、§6 重连退避与恢复接口。

### 8.1 追加字段（全部可选）

```json
{
  "type": "task_progress",
  "timestamp": "2026-11-28T10:30:00.000Z",
  "data": { "task_id": 42, "agent_id": 1, "step_order": 2, "...": "..." },
  "event_id": "evt-4f1c2a9b8d7e6f504132435465768798",
  "seq": 17,
  "stream_id": "task:42",
  "run_id": "run-9",
  "task_id": 42
}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `event_id` | String | 否 | 发送侧唯一事件 ID（`evt-<32hex>`，uuid4）。前端据此幂等去重；每次发送唯一，不做稳定复用。 |
| `seq` | Integer | 否 | **进程内**按 `stream_id` 单调递增（1,2,3…），服务端加锁分配；**进程重启可重置**。分配失败时省略/null，不得伪造连续序号。 |
| `stream_id` | String | 否 | 事件流：`task:{task_id}`（优先）→ `session:{session_id}`（其次）→ `global`（兜底）。发给具体用户时，`global` 在发送前改写为 `user:{user_id}`。 |
| `run_id` | String | 否 | 运行 ID；服务端只从 `data` 提取（如 `tool_permission_request.run_id`），缺失为 `null`，**不伪造**。 |
| `task_id` | Long | 否 | 任务 ID；服务端只从 `data` 提取，缺失为 `null`，**不伪造**。 |

### 8.2 seq 口径（客户端硬约束）

1. `seq` 是**发送进程内**的流序号，不是数据库自增 ID，也不是 canonical `task_events.seq`；
   **不得跨进程/跨服务重启比较**，也不得与事件 API 的 `stream_id/seq` 混用。
2. 前端在**每次 WS 连接建立时清空每流基线**（服务端重启后 seq 从 1 重新开始），只把 `seq`
   用于**当前连接内**发现重复/乱序/缺口。
3. 判定规则（`frontend/src/ws/client.ts::WsStreamRegistry`）：
   - 无 `stream_id/seq` 的旧消息 → 照常处理；
   - `event_id` 已见（短 LRU，上限 512）→ 丢弃；
   - 首次见到该流 → 建立基线（不因从中间序号开始误报缺口）；
   - `seq === last_seq` → 重复丢弃；
   - `seq < last_seq` → 乱序/迟到丢弃，并触发一次权威恢复（避免双份消息）；
   - `seq === last_seq + 1` → 正常分发；
   - `seq > last_seq + 1` → 缺口：**当前事件照常分发**、标记 gap 并触发恢复，不阻塞后续事件。
4. 恢复触发：连接建立/重连成功、`visibilitychange` 变为可见、用户手动重试、检测到 gap。
   触发做去抖（300ms）与单飞（进行中只排队一次），避免请求风暴。

### 8.3 恢复合并（只读）

恢复调用既有 owner-only 只读接口，**不调用 execute/confirm/permission 等写接口**：

1. 任务详情 `GET /api/v1/tasks/{id}`：终态/步骤/`plan_steps` 的权威来源；终态不被旧 WS 事件回退。
2. 计划确认：任务详情仍 `planning/waiting_input`、尚无执行步骤且 canonical 事件里没有
   `plan_confirmed`、也没有未 `clarify_resumed` 的 `clarify_requested`（澄清挂起同样是
   `waiting_input`）且本地无弹窗 → 用 `plan_steps` 重新展示；已
   `executing/retrying/done/error/cancelled`（或有执行步骤/已确认事件）→ 清理同任务的
   残留 `plan_review`（其它任务不动），避免重弹已确认计划。
3. 会话消息 `GET /api/v1/sessions/{id}/messages`：以对话 API 为准，按 id 去重合并；
   user 实时回显沿用既有去重；assistant 实时行与落库行同 task 同文视为同一条；不覆盖清屏。
4. 待审批 `GET /api/v1/tasks/{id}/permissions?status=pending`（V2-A1）：只补 pending；
   已过期/已决定不复活。
5. canonical 事件 `GET /api/v1/tasks/{id}/events?after=...&limit=...`：从本地内存 cursor
   续拉（单次恢复最多 3 页，`next_cursor` 为 null 即停），合并进 EventTrace 投影。
6. 恢复成功记录 `last_sync_at`、清除 gap；失败保留旧数据并在顶栏显示「同步失败（重试）」，
   **不静默清空、不伪造完成**。localStorage 只可存 cursor/最近同步时间（当前实现为内存），
   不作权威真源。

### 8.4 重连 `resume` 服务端补发（additive）

前端在重连建连 URL 上追加 `resume` 查询参数，携带各事件流最后已处理的 `seq`：

```
ws://localhost:8000/ws/agent_status?ticket={ticket}&resume={urlencode("stream:seq,stream2:seq2")}
```

| 规则 | 说明 |
|---|---|
| 参数格式 | 逗号分隔的 `stream_id:seq` 列表，按**最后一个冒号**切分；最多 20 条，超长/空/负数/非法项忽略 |
| 补发口径 | 服务端按 `seq > last_seq` 补发，且只补发给 `stream_id` 归属本 `user_id` 的事件（owner 过滤）；按 `event_id` 去重 |
| seq 分配 | 多实例部署时通过 Redis `INCR` 为每个 `stream_id` 分配全局递增 `seq`；单实例降级为进程内加锁分配 |
| 事件日志 | 服务端按流保存最近事件（List，TTL 与最大条数可配置）；日志缺失或 Redis 不可用时降级为不补发，前端仍按 §8.3 做 HTTP 权威恢复 |
| 前端消费 | 补发事件按 §8.2 的 `event_id` / `seq` 去重规则处理；`seq` 小于等于本地基线的重复事件丢弃，缺口由 §8.3 恢复补齐 |
